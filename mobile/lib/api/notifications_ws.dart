import 'dart:async';
import 'dart:convert';

import 'package:web_socket_channel/web_socket_channel.dart';

import 'api_client.dart';

/// Dedicated WebSocket client for `WS /api/v1/notifications/ws?ticket=&after_id=`.
///
/// Decoupled from the Village 3D/2D WebSocket so reminders, timers, and alerts
/// arrive reliably with automatic `after_id` replay catch-up and reconnect.
class NotificationsWsClient {
  NotificationsWsClient(this._api);

  final AlbertoApiClient _api;
  WebSocketChannel? _channel;
  StreamSubscription<dynamic>? _sub;
  Timer? _reconnectTimer;
  Timer? _pingTimer;
  final _notifications = StreamController<Map<String, dynamic>>.broadcast();
  bool _disposed = false;
  bool _shouldConnect = false;
  int _lastId = 0;
  int _reconnectDelaySec = 2;

  Stream<Map<String, dynamic>> get notifications => _notifications.stream;

  Future<void> connect() async {
    if (_disposed) return;
    _shouldConnect = true;
    _reconnectTimer?.cancel();
    _reconnectTimer = null;
    await _closeSocket();

    try {
      final ticket = await _api.mintWsTicket();
      if (ticket.isEmpty || _disposed || !_shouldConnect) return;

      final httpUri = Uri.parse(_api.baseUrl);
      final wsScheme = httpUri.scheme == 'https' ? 'wss' : 'ws';
      final wsUri = httpUri.replace(
        scheme: wsScheme,
        path: '/api/v1/notifications/ws',
        queryParameters: {
          'ticket': ticket,
          if (_lastId > 0) 'after_id': '$_lastId',
        },
      );

      _channel = WebSocketChannel.connect(wsUri);
      await _channel!.ready;
      if (_disposed || !_shouldConnect) return;
      _pingTimer?.cancel();
      _pingTimer = Timer.periodic(const Duration(seconds: 25), (_) {
        try {
          _channel?.sink.add(jsonEncode({'type': 'ping'}));
        } catch (_) {}
      });

      _sub = _channel!.stream.listen(
        (raw) {
          final text = raw.toString();
          try {
            final decoded = jsonDecode(text);
            if (decoded is Map<String, dynamic>) {
              final type = decoded['type']?.toString() ?? '';
              if (type == 'pong' || type == 'ping' || type == 'connected') {
                if (type == 'connected') _reconnectDelaySec = 2;
                final latest = (decoded['latest_seq'] as num?)?.toInt();
                if (latest != null && latest > _lastId) {
                  _lastId = latest;
                }
                return;
              }
              if (type == 'notification') {
                final nid = (decoded['seq'] as num?)?.toInt();
                if (nid != null && nid > _lastId) {
                  _lastId = nid;
                }
                _notifications.add(decoded);
              }
            }
          } catch (_) {}
        },
        onError: (_) => _scheduleReconnect(),
        onDone: _scheduleReconnect,
      );
    } catch (_) {
      _scheduleReconnect();
    }
  }

  void _scheduleReconnect() {
    _pingTimer?.cancel();
    _pingTimer = null;
    if (_disposed || !_shouldConnect) return;
    if (_reconnectTimer?.isActive == true) return;
    final delay = _reconnectDelaySec;
    _reconnectDelaySec = (_reconnectDelaySec * 2).clamp(2, 30);
    _reconnectTimer = Timer(Duration(seconds: delay), () {
      if (!_disposed && _shouldConnect) {
        unawaited(connect());
      }
    });
  }

  Future<void> _closeSocket() async {
    _pingTimer?.cancel();
    _pingTimer = null;
    await _sub?.cancel();
    _sub = null;
    try {
      await _channel?.sink.close();
    } catch (_) {}
    _channel = null;
  }

  Future<void> disconnect() async {
    _shouldConnect = false;
    _reconnectTimer?.cancel();
    _reconnectTimer = null;
    await _closeSocket();
  }

  Future<void> dispose() async {
    _disposed = true;
    await disconnect();
    await _notifications.close();
  }
}

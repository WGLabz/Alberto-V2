import 'dart:async';
import 'dart:convert';

import 'package:web_socket_channel/web_socket_channel.dart';

import 'api_client.dart';

/// Resilient singleton WS client for `WS /api/v1/ws/village?ticket=&since_event_id=`.
class VillageWsClient {
  VillageWsClient(this._api);

  final AlbertoApiClient _api;
  WebSocketChannel? _channel;
  StreamSubscription<dynamic>? _sub;
  final _events = StreamController<Map<String, dynamic>>.broadcast();
  bool _disposed = false;
  int _lastEventId = 0;

  Stream<Map<String, dynamic>> get events => _events.stream;

  Future<void> connect({int? sinceEventId}) async {
    if (_disposed) return;
    if (sinceEventId != null && sinceEventId > _lastEventId) {
      _lastEventId = sinceEventId;
    }
    await disconnect();
    final ticket = await _api.mintWsTicket();
    if (ticket.isEmpty) return;

    final httpUri = Uri.parse(_api.baseUrl);
    final wsScheme = httpUri.scheme == 'https' ? 'wss' : 'ws';
    final wsUri = httpUri.replace(
      scheme: wsScheme,
      path: '/api/v1/ws/village',
      queryParameters: {
        'ticket': ticket,
        if (_lastEventId > 0) 'since_event_id': '$_lastEventId',
      },
    );

    _channel = WebSocketChannel.connect(wsUri);
    _sub = _channel!.stream.listen(
      (raw) {
        try {
          final decoded = jsonDecode(raw.toString());
          if (decoded is Map<String, dynamic>) {
            final evId = (decoded['event_id'] as num?)?.toInt();
            if (evId != null && evId > _lastEventId) {
              _lastEventId = evId;
            }
            _events.add(decoded);
          }
        } catch (_) {}
      },
      onError: (_) {},
      onDone: () {},
    );
  }

  Future<void> disconnect() async {
    await _sub?.cancel();
    _sub = null;
    await _channel?.sink.close();
    _channel = null;
  }

  Future<void> dispose() async {
    _disposed = true;
    await disconnect();
    await _events.close();
  }
}

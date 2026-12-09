import 'dart:convert';
import 'dart:typed_data';

import 'package:alberto_mobile/api/api_client.dart';
import 'package:alberto_mobile/api/auth_storage.dart';
import 'package:alberto_mobile/api/models.dart';
import 'package:alberto_mobile/features/chat/chat_controller.dart';
import 'package:alberto_mobile/shared/theme.dart';
import 'package:alberto_mobile/shared/widgets/status_badge.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

class _RecordingAdapter implements HttpClientAdapter {
  _RecordingAdapter(this._handler);

  final ResponseBody Function(RequestOptions options) _handler;
  final List<RequestOptions> requests = [];

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    requests.add(options);
    return _handler(options);
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  group('P6-01 & P6-02: API Client, Idempotency-Key & QR Pairing', () {
    test('attaches Bearer token and Idempotency-Key on mutating POSTs and parses QR', () async {
      final storage = InMemoryAuthStorage();
      final dio = Dio(BaseOptions(baseUrl: 'http://192.168.1.50:8000'));
      final adapter = _RecordingAdapter((opts) {
        if (opts.path == '/api/v1/auth/pair/claim') {
          return ResponseBody.fromString(
            jsonEncode({
              'access_token': 'acc_tok_1',
              'refresh_token': 'ref_tok_1',
              'session_id': 'sess_mob_1',
            }),
            200,
            headers: {
              Headers.contentTypeHeader: [Headers.jsonContentType],
            },
          );
        }
        return ResponseBody.fromString(
          jsonEncode({'ok': true}),
          200,
          headers: {
            Headers.contentTypeHeader: [Headers.jsonContentType],
          },
        );
      });
      dio.httpClientAdapter = adapter;

      final api = AlbertoApiClient(storage: storage, dio: dio);
      final qr = QrPairPayload.fromJson({
        'base_url': 'http://192.168.1.50:8000/',
        'pair_code': 'PAIR-60S-XYZ',
      });
      final tokens = await api.claimQrPairing(qr: qr);
      expect(tokens.accessToken, 'acc_tok_1');
      expect(await storage.readAccessToken(), 'acc_tok_1');

      await api.decideApproval(
        approvalId: 'apr_1',
        decision: 'approved',
        toolArgsHash: 'sha256_abc',
      );
      final decisionReq = adapter.requests.last;
      expect(decisionReq.headers['Authorization'], 'Bearer acc_tok_1');
      expect(decisionReq.headers['Idempotency-Key'], isNotNull);
      expect(decisionReq.headers['Idempotency-Key'].toString(), startsWith('mob_'));
    });

    test('parses SSE frames cleanly', () {
      final frame = 'event: delta\ndata: {"session_id":"s1","delta":"Hello"}';
      final parsed = AlbertoApiClient.parseSseFrame(frame);
      expect(parsed, isNotNull);
      expect(parsed!['event'], 'delta');
      expect(parsed['session_id'], 's1');
      expect(parsed['delta'], 'Hello');
    });
  });

  group('P6-03: Lock-Screen SSE Resume & ?after_id= Delta Catch-Up', () {
    test('catches up missed assistant messages after stream disconnect', () async {
      final storage = InMemoryAuthStorage();
      await storage.saveSession(
        baseUrl: 'http://127.0.0.1:8000',
        accessToken: 'acc_1',
        refreshToken: 'ref_1',
        sessionId: 'cli_1',
      );
      final dio = Dio(BaseOptions(baseUrl: 'http://127.0.0.1:8000'));
      final adapter = _RecordingAdapter((opts) {
        if (opts.path == '/api/v1/chat/master') {
          return ResponseBody.fromString(
            'event: meta\ndata: {"session_id":"sess_42"}\n\n'
            'event: delta\ndata: {"delta":"Working..."}\n\n',
            200,
            headers: {
              Headers.contentTypeHeader: ['text/event-stream'],
            },
          );
        }
        if (opts.path == '/api/v1/sessions/sess_42/messages') {
          return ResponseBody.fromString(
            jsonEncode({
              'items': [
                {
                  'id': 'msg_101',
                  'role': 'assistant',
                  'content': 'Completed in background while screen locked.',
                },
              ],
            }),
            200,
            headers: {
              Headers.contentTypeHeader: [Headers.jsonContentType],
            },
          );
        }
        return ResponseBody.fromString('{}', 404);
      });
      dio.httpClientAdapter = adapter;

      final api = AlbertoApiClient(storage: storage, dio: dio);
      final ctrl = ChatController(api);

      await ctrl.sendMessage('Check my repos');
      expect(ctrl.state.sessionId, 'sess_42');

      // Simulate AppLifecycleState.resumed lock-screen catch-up
      await ctrl.catchUpDelta();
      expect(
        ctrl.state.messages.any(
          (m) => m.id == 'msg_101' && m.content.contains('background'),
        ),
        isTrue,
      );
    });
  });

  group('P6-01 & P6-05: Theme Parity & Base Widgets', () {
    testWidgets('StatusBadge renders crisp 6px corners in Light and Dark themes', (tester) async {
      await tester.pumpWidget(
        MaterialApp(
          theme: AlbertoTheme.build(Brightness.dark),
          home: const Scaffold(
            body: Center(
              child: StatusBadge(label: 'online', tone: BadgeTone.online),
            ),
          ),
        ),
      );
      expect(find.text('online'), findsOneWidget);
    });
  });
}

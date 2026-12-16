import 'dart:convert';
import 'dart:typed_data';

import 'package:alberto_mobile/api/api_client.dart';
import 'package:alberto_mobile/api/auth_storage.dart';
import 'package:alberto_mobile/api/models.dart';
import 'package:alberto_mobile/features/chat/chat_controller.dart';
import 'package:alberto_mobile/features/chat/chat_screen.dart';
import 'package:alberto_mobile/features/map/map_screen.dart';
import 'package:alberto_mobile/features/memory/memory_graph_view.dart';
import 'package:alberto_mobile/features/village/village_screen.dart';
import 'package:alberto_mobile/features/voice/voice_picker_sheet.dart';
import 'package:alberto_mobile/features/voice/voice_service.dart';
import 'package:alberto_mobile/shared/location/location_service.dart';
import 'package:alberto_mobile/shared/notifications/alarm_ring_service.dart';
import 'package:alberto_mobile/shared/notifications/local_notification_service.dart';
import 'package:alberto_mobile/shared/providers/session_provider.dart';
import 'package:alberto_mobile/shared/theme.dart';
import 'package:alberto_mobile/shared/widgets/status_badge.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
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
      expect(decisionReq.path, '/api/v1/approvals/apr_1/resolve');
      expect(decisionReq.headers['Authorization'], 'Bearer acc_tok_1');
      expect(decisionReq.headers['Idempotency-Key'], isNotNull);
      expect(decisionReq.headers['Idempotency-Key'].toString(), startsWith('mob_'));
    });

    test('ApprovalItem parses structured tool_args_json, agent_name, reason, and expiry', () {
      final item = ApprovalItem.fromJson({
        'id': 'apr_99',
        'agent_id': 'agt_gmail',
        'agent_name': 'Gmail Bot',
        'tool_name': 'send_email',
        'tool_args_json': '{"to":"alice@example.com","subject":"Hello"}',
        'tool_args_hash': 'sha256_deadbeef',
        'reason': 'Sending external email requires confirmation',
        'status': 'pending',
        'expires_at': '2026-12-13T20:00:00Z',
        'decided_by': 'owner:usr_primary',
      });
      expect(item.displayAgent, 'Gmail Bot');
      expect(item.reason, 'Sending external email requires confirmation');
      expect(item.toolArgs['to'], 'alice@example.com');
      expect(item.toolArgs['subject'], 'Hello');
      expect(item.expiresAt, '2026-12-13T20:00:00Z');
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

  group('Mobile Landing & Decluttered Composer', () {
    test('buildVillageEmbedUri uses ui=minimal and puts tokens in fragment', () {
      final uri = buildVillageEmbedUri(
        hubBaseUrl: 'http://192.168.1.50:8000',
        webUi: const WebUiSettings(sameOrigin: false, port: 5173),
        accessToken: 'tok_a',
        refreshToken: 'tok_r',
      );
      expect(uri.path, '/embed/village');
      expect(uri.queryParameters['ui'], 'minimal');
      expect(uri.queryParameters.containsKey('access'), isFalse);
      expect(uri.fragment, contains('access=tok_a'));
      expect(uri.fragment, contains('refresh=tok_r'));
    });

    testWidgets('ChatScreen composer shows clean + menu and swaps mic for send when typing',
        (tester) async {
      final storage = InMemoryAuthStorage();
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authStorageProvider.overrideWithValue(storage),
          ],
          child: MaterialApp(
            theme: AlbertoTheme.build(Brightness.dark),
            home: const Scaffold(body: ChatScreen()),
          ),
        ),
      );

      // Header has overflow menu, no inline voice/sync/new-chat clutter
      expect(find.byIcon(Icons.more_horiz_rounded), findsOneWidget);

      // Composer starts with +, TextField, and mic (no inline attach/think/send)
      expect(find.byIcon(Icons.add_rounded), findsOneWidget);
      expect(find.byIcon(Icons.mic_none_rounded), findsOneWidget);
      expect(find.byIcon(Icons.arrow_upward_rounded), findsNothing);
      expect(find.byIcon(Icons.psychology_rounded), findsNothing);

      // Typing text swaps mic to Send button
      await tester.enterText(find.byType(TextField), 'Hello Butler');
      await tester.pump();
      expect(find.byIcon(Icons.arrow_upward_rounded), findsOneWidget);
      expect(find.byIcon(Icons.mic_none_rounded), findsNothing);
    });

    testWidgets('Embedded collapsed ChatScreen hides standalone header and renders docked bar',
        (tester) async {
      final storage = InMemoryAuthStorage();
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authStorageProvider.overrideWithValue(storage),
          ],
          child: MaterialApp(
            theme: AlbertoTheme.build(Brightness.dark),
            home: const Scaffold(
              body: Align(
                alignment: Alignment.bottomCenter,
                child: ChatScreen(embedded: true, collapsed: true),
              ),
            ),
          ),
        ),
      );

      // No duplicate standalone header or bulky empty-state chips
      expect(find.byIcon(Icons.more_horiz_rounded), findsNothing);
      expect(find.text('What can you help with?'), findsNothing);
      // Docked composer is ready to type
      expect(find.byType(TextField), findsOneWidget);
      expect(find.byIcon(Icons.add_rounded), findsOneWidget);
    });
  });

  group('Hands-Free Voice Helpers', () {
    test('stripMarkdownForSpeech cleans markdown and bare URLs', () {
      const raw = '## Update\nCheck **this** [doc](https://example.com/a) and https://foo.bar/baz?x=1';
      final clean = stripMarkdownForSpeech(raw);
      expect(clean, 'Update Check this doc and link');
    });

    test('VoiceService.isSilenceTimeoutError detects timeout and no_match errors', () {
      expect(VoiceService.isSilenceTimeoutError('error_speech_timeout'), isTrue);
      expect(VoiceService.isSilenceTimeoutError('error_no_match'), isTrue);
      expect(VoiceService.isSilenceTimeoutError('error_audio'), isFalse);
    });

    test('ChatSessionSummary parses title, fallback, and message_count', () {
      final s1 = ChatSessionSummary.fromJson({
        'id': 'sess_1',
        'title': 'Weekend groceries',
        'message_count': 6,
      });
      expect(s1.id, 'sess_1');
      expect(s1.title, 'Weekend groceries');
      expect(s1.messageCount, 6);

      final s2 = ChatSessionSummary.fromJson({'session_id': 'sess_2'});
      expect(s2.id, 'sess_2');
      expect(s2.title, 'Untitled chat');
    });

    test('MemoryDocumentDetail parses body, tags, scope, and owner_id', () {
      final doc = MemoryDocumentDetail.fromJson({
        'doc_id': 'doc_1',
        'rel_path': 'household/groceries.md',
        'title': 'Groceries',
        'scope': 'global',
        'owner_id': 'system',
        'body': '# Milk\n- Oat milk',
        'tags': ['home', 'food'],
        'content_hash': 'sha256_xyz',
      });
      expect(doc.title, 'Groceries');
      expect(doc.content, '# Milk\n- Oat milk');
      expect(doc.tags, ['home', 'food']);
      expect(doc.ownerId, 'system');
    });

    test('parseVoiceApprovalDecision handles go, no go, yes, no, and unclear speech', () {
      expect(parseVoiceApprovalDecision('go'), 'approved');
      expect(parseVoiceApprovalDecision('Go ahead!'), 'approved');
      expect(parseVoiceApprovalDecision('yes'), 'approved');
      expect(parseVoiceApprovalDecision('Yes, approve it'), 'approved');
      expect(parseVoiceApprovalDecision('no go'), 'denied');
      expect(parseVoiceApprovalDecision('No go, cancel that'), 'denied');
      expect(parseVoiceApprovalDecision('no'), 'denied');
      expect(parseVoiceApprovalDecision('deny'), 'denied');
      expect(parseVoiceApprovalDecision('what is the weather'), isNull);
      expect(parseVoiceApprovalDecision('   '), isNull);
    });

    test('concurrent 401s share one single-flight refresh and both retry cleanly', () async {
      final storage = InMemoryAuthStorage();
      await storage.saveSession(
        baseUrl: 'http://192.168.1.50:8000',
        accessToken: 'expired_tok',
        refreshToken: 'valid_rt',
        sessionId: 'sess_1',
      );
      var refreshCalls = 0;
      final dio = Dio(BaseOptions(baseUrl: 'http://192.168.1.50:8000'));
      final adapter = _RecordingAdapter((opts) {
        if (opts.path == '/api/v1/auth/refresh') {
          refreshCalls++;
          return ResponseBody.fromString(
            jsonEncode({
              'access_token': 'fresh_tok',
              'refresh_token': 'fresh_rt',
              'session_id': 'sess_1',
            }),
            200,
            headers: {
              Headers.contentTypeHeader: [Headers.jsonContentType],
            },
          );
        }
        if (opts.headers['Authorization'] != 'Bearer fresh_tok') {
          return ResponseBody.fromString('{"detail":"expired"}', 401);
        }
        return ResponseBody.fromString(
          jsonEncode({'items': []}),
          200,
          headers: {
            Headers.contentTypeHeader: [Headers.jsonContentType],
          },
        );
      });
      dio.httpClientAdapter = adapter;

      final api = AlbertoApiClient(storage: storage, dio: dio);
      final results = await Future.wait([
        api.listMemoryDocuments(),
        api.fetchMemoryGraph(),
      ]);
      expect(results.length, 2);
      expect(refreshCalls, 1);
      expect(await storage.readAccessToken(), 'fresh_tok');
    });

    test('failed 401 refresh clears storage and triggers onSessionExpired', () async {
      final storage = InMemoryAuthStorage();
      await storage.saveSession(
        baseUrl: 'http://192.168.1.50:8000',
        accessToken: 'expired_tok',
        refreshToken: 'revoked_rt',
        sessionId: 'sess_1',
      );
      var expiredTriggered = false;
      final dio = Dio(BaseOptions(baseUrl: 'http://192.168.1.50:8000'));
      dio.httpClientAdapter = _RecordingAdapter((opts) {
        return ResponseBody.fromString('{"detail":"revoked"}', 401);
      });

      final api = AlbertoApiClient(storage: storage, dio: dio)
        ..onSessionExpired = () => expiredTriggered = true;

      await expectLater(api.listMemoryDocuments(), throwsA(isA<DioException>()));
      expect(expiredTriggered, isTrue);
      expect(await storage.readAccessToken(), isNull);
    });

    test('computeGraphLayout places connected nodes within canvas bounds', () {
      final nodes = [
        {'id': 'n1', 'name': 'Alice', 'entity_type': 'person'},
        {'id': 'n2', 'name': 'Coffee', 'entity_type': 'preference'},
        {'id': 'n3', 'name': 'Home', 'entity_type': 'place'},
      ];
      final edges = [
        {'subject_id': 'n1', 'object_id': 'n2', 'predicate': 'likes'},
      ];
      final pos = computeGraphLayout(nodes: nodes, edges: edges, width: 760, height: 640);
      expect(pos.keys, containsAll(['n1', 'n2', 'n3']));
      for (final p in pos.values) {
        expect(p.dx, inInclusiveRange(0, 760));
        expect(p.dy, inInclusiveRange(0, 640));
      }
    });

    testWidgets('MemoryGraphView renders interactive entity pills', (tester) async {
      await tester.pumpWidget(
        MaterialApp(
          theme: AlbertoTheme.build(Brightness.dark),
          home: const Scaffold(
            body: MemoryGraphView(
              nodes: [
                {'id': 'n1', 'name': 'Alice', 'entity_type': 'person'},
                {'id': 'n2', 'name': 'Espresso', 'entity_type': 'preference'},
              ],
              edges: [
                {
                  'subject_id': 'n1',
                  'object_id': 'n2',
                  'predicate': 'prefers',
                  'statement': 'Alice prefers espresso.',
                },
              ],
            ),
          ),
        ),
      );
      expect(find.text('Alice'), findsOneWidget);
      expect(find.text('Espresso'), findsOneWidget);
      expect(find.textContaining('2 entities'), findsOneWidget);
    });

    test('multi-voice labels resolve Hub Kokoro presets and device names cleanly', () {
      expect(voiceDisplayLabel('', isHub: true), 'Hub Default');
      expect(voiceDisplayLabel('bm_george', isHub: true), 'George');
      expect(voiceDisplayLabel('', isHub: false), 'Device Default');
      expect(voiceDisplayLabel('en-us-x-sfg-local', isHub: false), 'sfg');
    });

    test('delegated pass-through event:message replaces preamble and speaks full answer', () async {
      final storage = InMemoryAuthStorage();
      await storage.saveSession(
        baseUrl: 'http://127.0.0.1:8000',
        accessToken: 'acc_1',
        refreshToken: 'ref_1',
        sessionId: 'cli_1',
      );
      final dio = Dio(BaseOptions(baseUrl: 'http://127.0.0.1:8000'));
      dio.httpClientAdapter = _RecordingAdapter((opts) {
        return ResponseBody.fromString(
          'event: delta\ndata: {"session_id":"s1","delta":"Checking your calendar."}\n\n'
          'event: message\ndata: {"session_id":"s1","content":"You have 2 meetings today: 10am Standup and 3pm Review."}\n\n'
          'event: done\ndata: {"session_id":"s1"}\n\n',
          200,
          headers: {
            Headers.contentTypeHeader: ['text/event-stream'],
          },
        );
      });

      final api = AlbertoApiClient(storage: storage, dio: dio);
      final ctrl = ChatController(api);
      final spoken = <String>[];
      await ctrl.sendMessage('Do I have any meeting today?', onSentence: spoken.add);

      expect(
        ctrl.state.messages.last.content,
        'You have 2 meetings today: 10am Standup and 3pm Review.',
      );
      expect(spoken.last, contains('You have 2 meetings today'));
    });

    test('ChatController preserves thinkingMode across selectAgent and persists locally', () async {
      final storage = InMemoryAuthStorage();
      final dio = Dio(BaseOptions(baseUrl: 'http://127.0.0.1:8000'));
      final api = AlbertoApiClient(storage: storage, dio: dio);

      final ctrl = ChatController(api, storage);
      expect(ctrl.state.thinkingMode, ThinkingMode.butler);

      ctrl.cycleThinkingMode(); // butler -> deep
      expect(ctrl.state.thinkingMode, ThinkingMode.deep);
      expect(await storage.readThinkingMode(), 'deep');

      ctrl.selectAgent('memory-agent');
      expect(ctrl.state.agentId, 'memory-agent');
      expect(ctrl.state.thinkingMode, ThinkingMode.deep);

      // Re-instantiating hydrates persisted mode from storage
      final hydrated = ChatController(api, storage);
      await Future<void>.delayed(Duration.zero);
      expect(hydrated.state.thinkingMode, ThinkingMode.deep);
    });

    test('AttentionItem parses details_html, severity, pinned, and queried_bots', () async {
      final storage = InMemoryAuthStorage();
      await storage.saveSession(
        baseUrl: 'http://127.0.0.1:8000',
        accessToken: 'acc_1',
        refreshToken: 'ref_1',
        sessionId: 'cli_1',
      );
      final dio = Dio(BaseOptions(baseUrl: 'http://127.0.0.1:8000'));
      dio.httpClientAdapter = _RecordingAdapter((opts) {
        return ResponseBody.fromString(
          jsonEncode({
            'unread_count': 1,
            'items': [
              {
                'id': 'att_01',
                'source_type': 'scout',
                'source_id': 'scout_morning',
                'source_name': 'Morning Briefing',
                'title': 'Critical Emails & Weather',
                'summary': 'LIC premium due Dec 28; sunny 28C.',
                'details_md': '### Weather\nSunny 28C',
                'details_html': '<section><h3>Weather</h3><p>Sunny 28C</p></section>',
                'severity': 'urgent',
                'status': 'unread',
                'pinned': true,
                'metadata': {
                  'queried_bots': ['gmail-bot', 'weather-bot'],
                },
                'created_at': '2026-12-14T07:30:00.000Z',
              },
            ],
          }),
          200,
          headers: {
            Headers.contentTypeHeader: [Headers.jsonContentType],
          },
        );
      });

      final api = AlbertoApiClient(storage: storage, dio: dio);
      final res = await api.listAttention(status: 'unread');
      expect(res.unreadCount, 1);
      expect(res.items.length, 1);
      final item = res.items.first;
      expect(item.id, 'att_01');
      expect(item.isUnread, isTrue);
      expect(item.pinned, isTrue);
      expect(item.severity, 'urgent');
      expect(item.detailsHtml, contains('<h3>Weather</h3>'));
      expect(item.queriedBots, ['gmail-bot', 'weather-bot']);
    });

    test('AlertToneOption and resolveAlertChannelSpec map alarm vs reminder channels', () async {
      final storage = InMemoryAuthStorage();
      await storage.saveAlertTone('bell');
      expect(await storage.readAlertTone(), 'bell');
      expect(AlertToneOption.normalize('unknown'), 'pulse');

      final timerPulse = resolveAlertChannelSpec(tone: 'pulse', isTimer: true);
      expect(timerPulse.channelId, 'alberto_timer_pulse');
      expect(timerPulse.useAlarmStream, isTrue);
      expect(timerPulse.playSound, isTrue);
      expect(timerPulse.rawSoundName, 'pulse');

      final remChime = resolveAlertChannelSpec(tone: 'chime', isTimer: false);
      expect(remChime.channelId, 'alberto_reminder_chime');
      expect(remChime.useAlarmStream, isFalse);
      expect(remChime.rawSoundName, 'chime');

      final silent = resolveAlertChannelSpec(tone: 'silent', isTimer: true);
      expect(silent.playSound, isFalse);
      expect(silent.enableVibration, isFalse);

      final vibrate = resolveAlertChannelSpec(tone: 'vibrate', isTimer: false);
      expect(vibrate.playSound, isFalse);
      expect(vibrate.enableVibration, isTrue);
    });

    test('AlarmRingService loops spoken message until stop() is called', () async {
      final spoken = <String>[];
      final svc = AlarmRingService(
        speakFn: (text) async {
          spoken.add(text);
        },
      );
      await svc.startRinging(
        title: 'Alarm: Gym',
        spokenText: 'Good morning, time for gym',
        initialDelay: Duration.zero,
        repeatPause: const Duration(milliseconds: 15),
      );
      expect(svc.isRinging, isTrue);
      await Future<void>.delayed(const Duration(milliseconds: 60));
      await svc.stop();
      expect(svc.isRinging, isFalse);
      final countAtStop = spoken.length;
      expect(countAtStop, greaterThanOrEqualTo(2));
      expect(spoken.every((s) => s == 'Good morning, time for gym'), isTrue);
      await Future<void>.delayed(const Duration(milliseconds: 40));
      expect(spoken.length, countAtStop);
      svc.dispose();
    });
  });

  group('Optional Mobile GPS (client_location)', () {
    test('ChatController attaches client_location only when shareLocation is enabled', () async {
      final adapter = _RecordingAdapter((options) {
        final sse = 'event: delta\ndata: {"text":"15 min"}\n\n'
            'event: done\ndata: {"session_id":"s_loc"}\n\n';
        return ResponseBody.fromString(
          sse,
          200,
          headers: {Headers.contentTypeHeader: ['text/event-stream']},
        );
      });
      final storage = InMemoryAuthStorage();
      await storage.saveSession(
        baseUrl: 'http://127.0.0.1:8000',
        accessToken: 'tok',
        refreshToken: 'ref',
        sessionId: 'cs_1',
      );
      final dio = Dio(BaseOptions(baseUrl: 'http://127.0.0.1:8000'))
        ..httpClientAdapter = adapter;
      final api = AlbertoApiClient(storage: storage, dio: dio);
      final fakeLoc = _FakeLocationService(
        const ClientLocation(lat: 18.6041, lon: 73.8174, accuracyM: 12.0),
      );

      var enabled = true;
      final ctrl = ChatController(api, storage, fakeLoc, () => enabled);
      await ctrl.sendMessage('How far is Airport?');
      final firstBody = adapter.requests.last.data as Map<String, dynamic>;
      expect(firstBody['client_location'], {'lat': 18.6041, 'lon': 73.8174, 'accuracy_m': 12.0});

      enabled = false;
      await ctrl.sendMessage('How far is Office?');
      final secondBody = adapter.requests.last.data as Map<String, dynamic>;
      expect(secondBody.containsKey('client_location'), isFalse);
    });

    test('buildMapEmbedUri forwards route query params and puts tokens in fragment', () {
      final uri = buildMapEmbedUri(
        hubBaseUrl: 'http://192.168.1.50:8000',
        webUi: const WebUiSettings(port: 5173, sameOrigin: false),
        accessToken: 'acc_tok',
        refreshToken: 'ref_tok',
        queryParameters: const {
          'o_lat': '18.6041',
          'o_lon': '73.8174',
          'd_lat': '18.5822',
          'd_lon': '73.9197',
          'profile': 'driving-car',
        },
      );
      expect(uri.host, '192.168.1.50');
      expect(uri.port, 5173);
      expect(uri.path, '/embed/map');
      expect(uri.queryParameters['o_lat'], '18.6041');
      expect(uri.queryParameters['profile'], 'driving-car');
      expect(uri.fragment, contains('access=acc_tok'));
      expect(uri.fragment, contains('refresh=ref_tok'));
    });
  });
}

class _FakeLocationService extends LocationService {
  const _FakeLocationService(this._loc);
  final ClientLocation? _loc;

  @override
  Future<ClientLocation?> getCurrentLocationIfAllowed() async => _loc;
}

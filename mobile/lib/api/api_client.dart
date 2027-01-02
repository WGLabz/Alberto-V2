import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';

import 'auth_storage.dart';
import 'models.dart';

String _detectClientPlatform() {
  if (defaultTargetPlatform == TargetPlatform.iOS) return 'ios';
  return 'android';
}

/// Generates a unique Idempotency-Key for mutating POST requests (Wi-Fi <-> VPN retry safety).
String generateIdempotencyKey() {
  final rng = Random.secure();
  final bytes = List<int>.generate(12, (_) => rng.nextInt(256));
  final hex = bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();
  return 'mob_${DateTime.now().millisecondsSinceEpoch}_$hex';
}

/// Shared `/api/v1` HTTP + SSE client with Bearer auth, 401 refresh rotation, and Idempotency-Key.
class AlbertoApiClient {
  AlbertoApiClient({
    required AuthCredentialStorage storage,
    Dio? dio,
    String? initialBaseUrl,
  })  : _storage = storage,
        _dio = dio ??
            Dio(
              BaseOptions(
                baseUrl: initialBaseUrl ?? 'http://127.0.0.1:8000',
                connectTimeout: const Duration(seconds: 6),
                receiveTimeout: const Duration(seconds: 30),
                headers: {'Accept': 'application/json'},
              ),
            ) {
    _dio.interceptors.add(_buildAuthAndIdempotencyInterceptor());
  }

  final AuthCredentialStorage _storage;
  final Dio _dio;
  Future<AuthTokens?>? _refreshFuture;
  VoidCallback? onSessionExpired;

  String get baseUrl => _dio.options.baseUrl;

  void setBaseUrl(String url) {
    _dio.options.baseUrl = url.trim().replaceAll(RegExp(r'/+$'), '');
  }

  InterceptorsWrapper _buildAuthAndIdempotencyInterceptor() {
    return InterceptorsWrapper(
      onRequest: (options, handler) async {
        final isAuthPublic = options.path.contains('/auth/refresh') ||
            options.path.contains('/auth/login') ||
            options.path.contains('/auth/pair/claim');
        if (!isAuthPublic) {
          final token = await _storage.readAccessToken();
          if (token != null &&
              token.isNotEmpty &&
              !options.headers.containsKey('Authorization')) {
            options.headers['Authorization'] = 'Bearer $token';
          }
        }
        // Attach Idempotency-Key on mutating POSTs unless already present
        if (options.method.toUpperCase() == 'POST' &&
            !options.headers.containsKey('Idempotency-Key')) {
          options.headers['Idempotency-Key'] = generateIdempotencyKey();
        }
        handler.next(options);
      },
      onError: (err, handler) async {
        final status = err.response?.statusCode;
        final opts = err.requestOptions;
        final isAuthPublic = opts.path.contains('/auth/refresh') ||
            opts.path.contains('/auth/login') ||
            opts.path.contains('/auth/pair/claim');
        final alreadyRetried = opts.extra['_auth_retried'] == true;
        if (status == 401 && !isAuthPublic && !alreadyRetried) {
          final refreshed = await _refreshSingleFlight();
          if (refreshed != null && refreshed.accessToken.isNotEmpty) {
            opts.extra['_auth_retried'] = true;
            opts.headers['Authorization'] = 'Bearer ${refreshed.accessToken}';
            try {
              final retryResp = await _dio.fetch<dynamic>(opts);
              handler.resolve(retryResp);
              return;
            } catch (retryErr) {
              if (retryErr is DioException) {
                handler.next(retryErr);
                return;
              }
            }
          }
        }
        handler.next(err);
      },
    );
  }

  /// Single-flight token refresh so concurrent 401 responses share one refresh rotation.
  Future<AuthTokens?> _refreshSingleFlight() {
    final existing = _refreshFuture;
    if (existing != null) return existing;
    final fut = refreshTokens();
    _refreshFuture = fut;
    fut.whenComplete(() {
      if (identical(_refreshFuture, fut)) {
        _refreshFuture = null;
      }
    });
    return fut;
  }

  // --- Auth & Pairing ---

  Future<bool> checkHealth() async {
    try {
      final resp = await _dio.get<Map<String, dynamic>>(
        '/api/v1/health',
        options: Options(receiveTimeout: const Duration(seconds: 2)),
      );
      return resp.statusCode == 200;
    } catch (_) {
      return false;
    }
  }

  Future<AuthTokens> login({
    required String baseUrl,
    required String username,
    required String password,
    String deviceName = 'Alberto Mobile',
    String? platform,
  }) async {
    setBaseUrl(baseUrl);
    final resolvedPlatform = platform ?? _detectClientPlatform();
    final resp = await _dio.post<Map<String, dynamic>>(
      '/api/v1/auth/login',
      data: {
        'username': username,
        'password': password,
        'device_name': deviceName,
        'platform': resolvedPlatform,
      },
    );
    final tokens = AuthTokens.fromJson(resp.data ?? const {});
    await _storage.saveSession(
      baseUrl: baseUrl,
      accessToken: tokens.accessToken,
      refreshToken: tokens.refreshToken,
      sessionId: tokens.sessionId,
    );
    return tokens;
  }

  Future<AuthTokens> claimQrPairing({
    required QrPairPayload qr,
    String deviceName = 'Alberto Mobile',
    String? platform,
  }) async {
    setBaseUrl(qr.baseUrl);
    final resolvedPlatform = platform ?? _detectClientPlatform();
    final resp = await _dio.post<Map<String, dynamic>>(
      '/api/v1/auth/pair/claim',
      data: {
        'pair_code': qr.pairCode,
        'device_name': deviceName,
        'platform': resolvedPlatform,
      },
    );
    final tokens = AuthTokens.fromJson(resp.data ?? const {});
    await _storage.saveSession(
      baseUrl: baseUrl,
      accessToken: tokens.accessToken,
      refreshToken: tokens.refreshToken,
      sessionId: tokens.sessionId,
    );
    return tokens;
  }

  Future<AuthTokens?> refreshTokens() async {
    final rt = await _storage.readRefreshToken();
    if (rt == null || rt.isEmpty) {
      await _storage.clearSession();
      onSessionExpired?.call();
      return null;
    }
    try {
      final resp = await _dio.post<Map<String, dynamic>>(
        '/api/v1/auth/refresh',
        data: {'refresh_token': rt},
      );
      final tokens = AuthTokens.fromJson(resp.data ?? const {});
      final existingSid = await _storage.readSessionId();
      await _storage.saveSession(
        baseUrl: baseUrl,
        accessToken: tokens.accessToken,
        refreshToken: tokens.refreshToken.isNotEmpty ? tokens.refreshToken : rt,
        sessionId: tokens.sessionId.isNotEmpty ? tokens.sessionId : (existingSid ?? ''),
      );
      return tokens;
    } on DioException catch (err) {
      final code = err.response?.statusCode;
      // Only clear credentials when the Hub explicitly rejects the refresh token.
      if (code == 401 || code == 403) {
        await _storage.clearSession();
        onSessionExpired?.call();
      }
      return null;
    } catch (_) {
      return null;
    }
  }

  Future<String> mintWsTicket() async {
    final resp = await _dio.post<Map<String, dynamic>>('/api/v1/auth/ws-ticket');
    return (resp.data?['ticket'] ?? '').toString();
  }

  Future<void> logout() async {
    final sid = await _storage.readSessionId();
    if (sid != null && sid.isNotEmpty) {
      try {
        await _dio.delete<void>('/api/v1/auth/sessions/$sid');
      } catch (_) {}
    }
    await _storage.clearSession();
  }

  // --- Bootstrap & Agents ---

  Future<BootstrapSnapshot> fetchBootstrap({int? sinceEventId}) async {
    final resp = await _dio.get<Map<String, dynamic>>(
      '/api/v1/bootstrap',
      queryParameters: sinceEventId != null ? {'since_event_id': sinceEventId} : null,
    );
    return BootstrapSnapshot.fromJson(resp.data ?? const {});
  }

  /// Full agent roster (master + bots + minions) with live status & active model_name.
  Future<List<AgentSummary>> fetchAgents() async {
    final resp = await _dio.get<Map<String, dynamic>>('/api/v1/agents');
    final items = (resp.data?['items'] as List<dynamic>? ?? const []);
    return items.whereType<Map<String, dynamic>>().map(AgentSummary.fromJson).toList();
  }

  Future<List<LlmEndpointItem>> listLlmEndpoints() async {
    final resp = await _dio.get<Map<String, dynamic>>('/api/v1/llm-endpoints');
    final items = (resp.data?['items'] as List<dynamic>? ?? const []);
    return items.whereType<Map<String, dynamic>>().map(LlmEndpointItem.fromJson).toList();
  }

  Future<void> patchAgentRuntime({
    required String agentId,
    required String llmEndpointId,
    required String modelName,
  }) async {
    await _dio.patch<Map<String, dynamic>>(
      '/api/v1/agents/$agentId/runtime',
      data: {'llm_endpoint_id': llmEndpointId, 'model_name': modelName},
    );
  }

  Future<void> agentLifecycleAction(String agentId, String action) async {
    await _dio.post<Map<String, dynamic>>(
      '/api/v1/agents/$agentId/lifecycle',
      data: {'action': action},
    );
  }

  Future<String> getAgentSoul(String agentId) async {
    final resp = await _dio.get<Map<String, dynamic>>('/api/v1/agents/$agentId/files');
    return (resp.data?['soul_md'] ?? '').toString();
  }

  Future<void> updateAgentSoul(String agentId, String soulMd) async {
    await _dio.put<Map<String, dynamic>>(
      '/api/v1/agents/$agentId/files',
      data: {'soul_md': soulMd},
    );
  }

  // --- Disconnect-Safe SSE Chat & Catch-up ---

  Stream<Map<String, dynamic>> streamChat({
    required String agentId,
    required String message,
    String? sessionId,
    List<String> attachmentIds = const [],
    bool enableThinking = true,
    bool enableSubagentThinking = false,
    bool voiceMode = false,
    String? idempotencyKey,
    Map<String, dynamic>? clientLocation,
  }) async* {
    final resp = await _dio.post<ResponseBody>(
      '/api/v1/chat/$agentId',
      data: {
        'message': message,
        if (sessionId != null) 'session_id': sessionId,
        'attachment_ids': attachmentIds,
        'enable_thinking': enableThinking,
        'enable_subagent_thinking': enableSubagentThinking,
        if (voiceMode) 'voice_mode': true,
        if (clientLocation != null) 'client_location': clientLocation,
      },
      options: Options(
        responseType: ResponseType.stream,
        headers: {
          'Accept': 'text/event-stream',
          if (idempotencyKey != null) 'Idempotency-Key': idempotencyKey,
        },
        receiveTimeout: const Duration(minutes: 5),
      ),
    );

    final stream = resp.data?.stream;
    if (stream == null) return;

    var buffer = '';
    await for (final chunk in stream) {
      buffer += utf8.decode(chunk, allowMalformed: true);
      final frames = buffer.split('\n\n');
      buffer = frames.removeLast();
      for (final frame in frames) {
        final parsed = parseSseFrame(frame);
        if (parsed != null) yield parsed;
      }
    }
    if (buffer.trim().isNotEmpty) {
      final parsed = parseSseFrame(buffer);
      if (parsed != null) yield parsed;
    }
  }

  /// Pure SSE frame parser (exported for contract unit tests).
  static Map<String, dynamic>? parseSseFrame(String frame) {
    String? eventName;
    final dataLines = <String>[];
    for (final rawLine in frame.split('\n')) {
      final line = rawLine.trimRight();
      if (line.startsWith('event:')) {
        eventName = line.substring(6).trim();
      } else if (line.startsWith('data:')) {
        dataLines.add(line.substring(5).trim());
      }
    }
    if (dataLines.isEmpty) return null;
    final joined = dataLines.join('\n');
    try {
      final decoded = jsonDecode(joined);
      if (decoded is Map<String, dynamic>) {
        return {'event': eventName ?? 'message', ...decoded};
      }
      return {'event': eventName ?? 'message', 'text': decoded.toString()};
    } catch (_) {
      return {'event': eventName ?? 'message', 'text': joined};
    }
  }

  Future<List<ChatSessionSummary>> listAgentSessions({
    required String agentId,
    int limit = 25,
  }) async {
    final resp = await _dio.get<Map<String, dynamic>>(
      '/api/v1/agents/$agentId/sessions',
      queryParameters: {'limit': limit},
    );
    final items = (resp.data?['items'] as List<dynamic>? ?? const []);
    return items.whereType<Map<String, dynamic>>().map(ChatSessionSummary.fromJson).toList();
  }

  Future<List<ChatMessageItem>> fetchSessionMessages({
    required String sessionId,
    String agentId = 'master',
    String? afterId,
    int limit = 50,
  }) async {
    final resp = await _dio.get<Map<String, dynamic>>(
      '/api/v1/sessions/$sessionId/messages',
      queryParameters: {
        'agent_id': agentId,
        'limit': limit,
        if (afterId != null && afterId.isNotEmpty) 'after_id': afterId,
      },
    );
    final items = (resp.data?['items'] as List<dynamic>? ?? const []);
    return items.whereType<Map<String, dynamic>>().map(ChatMessageItem.fromJson).toList();
  }

  Future<Map<String, dynamic>> compactSession({
    required String sessionId,
    String agentId = 'master',
  }) async {
    final resp = await _dio.post<Map<String, dynamic>>(
      '/api/v1/sessions/$sessionId/compact',
      queryParameters: {'agent_id': agentId},
    );
    return resp.data ?? const {};
  }

  Future<String> uploadFile({
    required List<int> bytes,
    required String filename,
    String purpose = 'chat_attachment',
  }) async {
    final form = FormData.fromMap({
      'file': MultipartFile.fromBytes(bytes, filename: filename),
      'purpose': purpose,
    });
    final resp = await _dio.post<Map<String, dynamic>>('/api/v1/files', data: form);
    return (resp.data?['file_id'] ?? '').toString();
  }

  // --- Approvals & Schedules ---

  Future<List<ApprovalItem>> listApprovals({String? status = 'pending'}) async {
    final resp = await _dio.get<Map<String, dynamic>>(
      '/api/v1/approvals',
      queryParameters: status != null ? {'status': status} : null,
    );
    final items = (resp.data?['items'] as List<dynamic>? ?? const []);
    return items.whereType<Map<String, dynamic>>().map(ApprovalItem.fromJson).toList();
  }

  Future<Map<String, dynamic>> decideApproval({
    required String approvalId,
    required String decision,
    required String toolArgsHash,
  }) async {
    final resp = await _dio.post<Map<String, dynamic>>(
      '/api/v1/approvals/$approvalId/resolve',
      data: {'decision': decision, 'tool_args_hash': toolArgsHash},
    );
    return resp.data ?? const {};
  }

  Future<List<ScheduleItem>> listSchedules() async {
    final resp = await _dio.get<Map<String, dynamic>>('/api/v1/schedules');
    final items = (resp.data?['items'] as List<dynamic>? ?? const []);
    return items.whereType<Map<String, dynamic>>().map(ScheduleItem.fromJson).toList();
  }

  Future<void> deleteSchedule(String scheduleId) async {
    await _dio.delete<void>('/api/v1/schedules/$scheduleId');
  }

  Future<List<int>> synthesizeSpeech({
    required String text,
    String? voice,
    String? responseFormat,
  }) async {
    final resp = await _dio.post<List<int>>(
      '/api/v1/audio/speech',
      data: {
        'text': text,
        if (responseFormat != null && responseFormat.isNotEmpty) 'response_format': responseFormat,
        if (voice != null && voice.isNotEmpty) 'voice': voice,
      },
      options: Options(
        responseType: ResponseType.bytes,
        receiveTimeout: const Duration(seconds: 45),
      ),
    );
    return resp.data ?? const [];
  }

  // --- Memory ---

  Future<Map<String, dynamic>> searchMemory(String query) async {
    final resp = await _dio.get<Map<String, dynamic>>(
      '/api/v1/memory/search',
      queryParameters: {'q': query},
    );
    return resp.data ?? const {};
  }

  Future<Map<String, dynamic>> fetchMemoryGraph({bool includeHistorical = false}) async {
    final resp = await _dio.get<Map<String, dynamic>>(
      '/api/v1/memory/graph',
      queryParameters: {'include_historical': includeHistorical},
    );
    return resp.data ?? const {};
  }

  Future<List<MemoryDocumentSummary>> listMemoryDocuments() async {
    final resp = await _dio.get<Map<String, dynamic>>('/api/v1/memory/documents');
    final items = (resp.data?['items'] as List<dynamic>? ?? const []);
    return items.whereType<Map<String, dynamic>>().map(MemoryDocumentSummary.fromJson).toList();
  }

  Future<MemoryDocumentDetail> fetchMemoryDocument(String relPath) async {
    final resp = await _dio.get<Map<String, dynamic>>('/api/v1/memory/documents/$relPath');
    return MemoryDocumentDetail.fromJson(resp.data ?? const {});
  }

  Future<Map<String, dynamic>> saveMemoryDocument({
    required String docId,
    required String relPath,
    required String title,
    required String scope,
    required String ownerId,
    required String body,
    List<String> tags = const [],
    String? ifMatchHash,
  }) async {
    final resp = await _dio.put<Map<String, dynamic>>(
      '/api/v1/memory/documents/$docId',
      data: {
        'rel_path': relPath,
        'title': title,
        'scope': scope,
        'owner_id': ownerId,
        'body': body,
        'tags': tags,
        if (ifMatchHash != null && ifMatchHash.isNotEmpty) 'if_match_hash': ifMatchHash,
      },
    );
    return resp.data ?? const {};
  }

  Future<Map<String, dynamic>> fetchPushStatus() async {
    final resp = await _dio.get<Map<String, dynamic>>('/api/v1/push/status');
    return resp.data ?? const {};
  }

  Future<Map<String, dynamic>> fetchAudioStatus() async {
    final resp = await _dio.get<Map<String, dynamic>>('/api/v1/audio/status');
    return resp.data ?? const {};
  }

  // --- Household Users (Owner-only) ---

  Future<List<UserInfo>> listUsers() async {
    final resp = await _dio.get<Map<String, dynamic>>('/api/v1/users');
    final items = (resp.data?['items'] as List<dynamic>? ?? const []);
    return items.whereType<Map<String, dynamic>>().map(UserInfo.fromJson).toList();
  }

  Future<UserInfo> createUser({
    required String username,
    required String displayName,
    required String password,
    String role = 'adult',
  }) async {
    final resp = await _dio.post<Map<String, dynamic>>(
      '/api/v1/users',
      data: {
        'username': username,
        'display_name': displayName,
        'password': password,
        'role': role,
      },
    );
    return UserInfo.fromJson(resp.data ?? const {});
  }

  Future<UserInfo> setUserActive({required String userId, required bool isActive}) async {
    final resp = await _dio.patch<Map<String, dynamic>>(
      '/api/v1/users/$userId',
      data: {'is_active': isActive},
    );
    return UserInfo.fromJson(resp.data ?? const {});
  }

  Future<UserInfo> updateMyProfile({
    String? displayName,
    String? email,
    String? dob,
    String? relationshipLabel,
    String? schoolOrWork,
    String? notes,
    String? avatarStyle,
    String? telegramUserId,
  }) async {
    final resp = await _dio.patch<Map<String, dynamic>>(
      '/api/v1/auth/me/profile',
      data: {
        if (displayName != null) 'display_name': displayName,
        if (email != null) 'email': email,
        if (dob != null) 'dob': dob,
        if (relationshipLabel != null) 'relationship_label': relationshipLabel,
        if (schoolOrWork != null) 'school_or_work': schoolOrWork,
        if (notes != null) 'notes': notes,
        if (avatarStyle != null) 'avatar_style': avatarStyle,
        if (telegramUserId != null) 'telegram_user_id': telegramUserId,
      },
    );
    return UserInfo.fromJson(resp.data ?? const {});
  }

  Future<String> fetchMyPersonality() async {
    final resp = await _dio.get<Map<String, dynamic>>('/api/v1/auth/me/personality');
    return (resp.data?['content'] ?? '').toString();
  }

  Future<void> saveMyPersonality(String content) async {
    await _dio.put<Map<String, dynamic>>(
      '/api/v1/auth/me/personality',
      data: {'content': content},
    );
  }

  Future<UserRelationshipInfo> addUserRelationship({
    required String userId,
    required String relatedUserId,
    required String relationType,
  }) async {
    final resp = await _dio.post<Map<String, dynamic>>(
      '/api/v1/users/$userId/relationships',
      data: {
        'related_user_id': relatedUserId,
        'relation_type': relationType,
      },
    );
    return UserRelationshipInfo.fromJson(resp.data ?? const {});
  }

  Future<void> deleteUserRelationship({
    required String userId,
    required String relId,
  }) async {
    await _dio.delete<void>('/api/v1/users/$userId/relationships/$relId');
  }

  Future<Map<String, dynamic>> createQrPair({String? targetUserId}) async {
    final resp = await _dio.post<Map<String, dynamic>>(
      '/api/v1/auth/pair/qr',
      data: targetUserId != null ? {'target_user_id': targetUserId} : null,
    );
    return resp.data ?? const {};
  }

  Future<List<Map<String, dynamic>>> listSessions() async {
    final resp = await _dio.get<Map<String, dynamic>>('/api/v1/auth/sessions');
    final items = (resp.data?['items'] as List<dynamic>? ?? const []);
    return items.whereType<Map<String, dynamic>>().toList();
  }

  Future<void> revokeSession(String sessionId) async {
    await _dio.delete<void>('/api/v1/auth/sessions/$sessionId');
  }

  Future<UserInfo> updateUser({
    required String userId,
    String? role,
    String? password,
  }) async {
    final resp = await _dio.patch<Map<String, dynamic>>(
      '/api/v1/users/$userId',
      data: {
        if (role != null) 'role': role,
        if (password != null && password.isNotEmpty) 'password': password,
      },
    );
    return UserInfo.fromJson(resp.data ?? const {});
  }

  Future<void> changeMyPassword({
    required String currentPassword,
    required String newPassword,
  }) async {
    await _dio.post<Map<String, dynamic>>(
      '/api/v1/auth/me/password',
      data: {
        'current_password': currentPassword,
        'new_password': newPassword,
      },
    );
  }

  // --- Attention Hub (/api/v1/attention) ---

  Future<AttentionListResponse> listAttention({
    String status = 'unread',
    int limit = 50,
  }) async {
    final resp = await _dio.get<Map<String, dynamic>>(
      '/api/v1/attention',
      queryParameters: {'status': status, 'limit': limit},
    );
    final data = resp.data ?? const {};
    final raw = data['items'] as List<dynamic>? ?? const [];
    return AttentionListResponse(
      items: raw
          .whereType<Map<String, dynamic>>()
          .map(AttentionItem.fromJson)
          .toList(),
      unreadCount: (data['unread_count'] as num?)?.toInt() ?? 0,
    );
  }

  Future<AttentionItem> markAttentionRead(String itemId) async {
    final resp = await _dio.post<Map<String, dynamic>>('/api/v1/attention/$itemId/read');
    return AttentionItem.fromJson(resp.data ?? const {});
  }

  Future<void> markAllAttentionRead() async {
    await _dio.post<Map<String, dynamic>>('/api/v1/attention/read-all');
  }

  Future<AttentionItem> archiveAttention(String itemId) async {
    final resp = await _dio.post<Map<String, dynamic>>('/api/v1/attention/$itemId/archive');
    return AttentionItem.fromJson(resp.data ?? const {});
  }

  Future<AttentionItem> pinAttention(String itemId, {required bool pinned}) async {
    final resp = await _dio.post<Map<String, dynamic>>(
      '/api/v1/attention/$itemId/pin',
      data: {'pinned': pinned},
    );
    return AttentionItem.fromJson(resp.data ?? const {});
  }

  Future<void> deleteAttention(String itemId) async {
    await _dio.delete<void>('/api/v1/attention/$itemId');
  }

  // --- Clock: Alarms, Timers & Reminders (/api/v1/clock -> clock.db) ---

  Future<List<ClockItem>> listClockItems({String? kind}) async {
    final resp = await _dio.get<Map<String, dynamic>>(
      '/api/v1/clock',
      queryParameters: kind != null ? {'kind': kind} : null,
    );
    final raw = resp.data?['items'] as List<dynamic>? ?? const [];
    return raw.whereType<Map<String, dynamic>>().map(ClockItem.fromJson).toList();
  }

  Future<ClockItem> createClockItem(Map<String, dynamic> body) async {
    final resp = await _dio.post<Map<String, dynamic>>('/api/v1/clock', data: body);
    return ClockItem.fromJson(resp.data ?? const {});
  }

  Future<ClockItem> patchClockItem(String itemId, Map<String, dynamic> body) async {
    final resp = await _dio.patch<Map<String, dynamic>>('/api/v1/clock/$itemId', data: body);
    return ClockItem.fromJson(resp.data ?? const {});
  }

  Future<void> deleteClockItem(String itemId) async {
    await _dio.delete<void>('/api/v1/clock/$itemId');
  }

  // --- Observability & Harvest (/api/v1/bootstrap, /api/v1/harvest/*) ---

  Future<Map<String, dynamic>> fetchBootstrapRaw({int? sinceEventId}) async {
    final resp = await _dio.get<Map<String, dynamic>>(
      '/api/v1/bootstrap',
      queryParameters: sinceEventId != null ? {'since_event_id': sinceEventId} : null,
    );
    return resp.data ?? const {};
  }

  Future<Map<String, dynamic>> fetchHarvestStatus() async {
    final resp = await _dio.get<Map<String, dynamic>>('/api/v1/harvest/status');
    return resp.data ?? const {};
  }

  Future<List<Map<String, dynamic>>> fetchHarvestRuns({int limit = 30}) async {
    final resp = await _dio.get<Map<String, dynamic>>(
      '/api/v1/harvest/runs',
      queryParameters: {'limit': limit},
    );
    final raw = resp.data?['items'] as List<dynamic>? ?? const [];
    return raw.whereType<Map<String, dynamic>>().toList();
  }

  Future<Map<String, dynamic>> fetchHarvestRunDetail(String runId) async {
    final resp = await _dio.get<Map<String, dynamic>>(
      '/api/v1/harvest/runs/${Uri.encodeComponent(runId)}',
    );
    return resp.data ?? const {};
  }

  Future<Map<String, dynamic>> triggerHarvestRun({bool dryRun = false}) async {
    final resp = await _dio.post<Map<String, dynamic>>(
      '/api/v1/harvest/run',
      data: {'dry_run': dryRun},
    );
    return resp.data ?? const {};
  }
}

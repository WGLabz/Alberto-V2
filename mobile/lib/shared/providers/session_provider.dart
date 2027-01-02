import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../api/api_client.dart';
import '../../api/auth_storage.dart';
import '../../api/models.dart';
import '../../api/notifications_ws.dart';
import '../../api/village_ws.dart';
import '../error_mapper.dart';
import '../notifications/alarm_ring_service.dart';
import '../notifications/local_notification_service.dart';

final authStorageProvider = Provider<AuthCredentialStorage>(
  (ref) => SecureAuthStorage(),
);

final apiClientProvider = Provider<AlbertoApiClient>(
  (ref) => AlbertoApiClient(storage: ref.watch(authStorageProvider)),
);

final villageWsProvider = Provider<VillageWsClient>((ref) {
  final ws = VillageWsClient(ref.watch(apiClientProvider));
  ref.onDispose(ws.dispose);
  return ws;
});

final notificationsWsProvider = Provider<NotificationsWsClient>((ref) {
  final ws = NotificationsWsClient(ref.watch(apiClientProvider));
  ref.onDispose(ws.dispose);
  return ws;
});

final localNotificationServiceProvider = Provider<LocalNotificationService>(
  (ref) => LocalNotificationService(),
);

final alarmRingServiceProvider = ChangeNotifierProvider<AlarmRingService>(
  (ref) => AlarmRingService(),
);

class ThemeModeNotifier extends StateNotifier<ThemeMode> {
  ThemeModeNotifier(this._storage) : super(ThemeMode.system) {
    _hydrate();
  }

  final AuthCredentialStorage _storage;

  Future<void> _hydrate() async {
    final saved = await _storage.readThemeMode();
    if (!mounted) return;
    switch (saved) {
      case 'light':
        state = ThemeMode.light;
      case 'dark':
        state = ThemeMode.dark;
      default:
        state = ThemeMode.system;
    }
  }

  Future<void> setThemeMode(ThemeMode mode) async {
    state = mode;
    final raw = switch (mode) {
      ThemeMode.light => 'light',
      ThemeMode.dark => 'dark',
      ThemeMode.system => 'system',
    };
    await _storage.saveThemeMode(raw);
  }
}

final themeModeProvider = StateNotifierProvider<ThemeModeNotifier, ThemeMode>(
  (ref) => ThemeModeNotifier(ref.watch(authStorageProvider)),
);

/// Persists preferred speech engine: `'device'` (default on-device STT/TTS) or `'hub'` (Whisper/Kokoro).
class VoiceEngineNotifier extends StateNotifier<String> {
  VoiceEngineNotifier(this._storage) : super('device') {
    _hydrate();
  }

  final AuthCredentialStorage _storage;
  bool _hasExplicitChoice = false;
  bool _hydrated = false;

  Future<void> _hydrate() async {
    final saved = await _storage.readVoiceEngine();
    _hydrated = true;
    if (!mounted) return;
    if (saved == 'hub' || saved == 'device') {
      _hasExplicitChoice = true;
      state = saved!;
    }
  }

  /// Auto-selects Hub (Kokoro) TTS when the server has a saved config and the user
  /// has not manually chosen an engine yet.
  Future<void> autoSelectIfUnset(Map<String, dynamic> audioStatus) async {
    if (!_hydrated) {
      await _hydrate();
    }
    if (!mounted || _hasExplicitChoice) return;
    if (audioStatus['source'] == 'settings' && state != 'hub') {
      state = 'hub';
    }
  }

  Future<void> setEngine(String engine) async {
    final clean = engine == 'hub' ? 'hub' : 'device';
    _hasExplicitChoice = true;
    state = clean;
    await _storage.saveVoiceEngine(clean);
  }
}

final voiceEngineProvider = StateNotifierProvider<VoiceEngineNotifier, String>(
  (ref) => VoiceEngineNotifier(ref.watch(authStorageProvider)),
);

/// Persists selected TTS voice ID (empty string = engine/OS default).
class VoiceIdNotifier extends StateNotifier<String> {
  VoiceIdNotifier(this._storage) : super('') {
    _hydrate();
  }

  final AuthCredentialStorage _storage;

  Future<void> _hydrate() async {
    final saved = await _storage.readVoiceId();
    if (!mounted) return;
    if (saved != null) state = saved;
  }

  Future<void> setVoiceId(String voiceId) async {
    state = voiceId;
    await _storage.saveVoiceId(voiceId);
  }
}

final voiceIdProvider = StateNotifierProvider<VoiceIdNotifier, String>(
  (ref) => VoiceIdNotifier(ref.watch(authStorageProvider)),
);

/// Persists selected TTS voice locale (e.g. 'en-GB', 'en-IN'; empty = default 'en-US').
class VoiceLocaleNotifier extends StateNotifier<String> {
  VoiceLocaleNotifier(this._storage) : super('') {
    _hydrate();
  }

  final AuthCredentialStorage _storage;

  Future<void> _hydrate() async {
    final saved = await _storage.readVoiceLocale();
    if (!mounted) return;
    if (saved != null) state = saved;
  }

  Future<void> setLocale(String locale) async {
    state = locale;
    await _storage.saveVoiceLocale(locale);
  }
}

final voiceLocaleProvider = StateNotifierProvider<VoiceLocaleNotifier, String>(
  (ref) => VoiceLocaleNotifier(ref.watch(authStorageProvider)),
);

/// Persists selected notification / alarm tone preset (e.g. 'pulse', 'bell', 'chime', 'alarm').
class AlertToneNotifier extends StateNotifier<String> {
  AlertToneNotifier(this._storage, this._notifs) : super('pulse') {
    _hydrate();
  }

  final AuthCredentialStorage _storage;
  final LocalNotificationService _notifs;

  Future<void> _hydrate() async {
    final saved = await _storage.readAlertTone();
    if (!mounted) return;
    final clean = AlertToneOption.normalize(saved);
    state = clean;
    _notifs.setTone(clean);
  }

  Future<void> setTone(String tone) async {
    final clean = AlertToneOption.normalize(tone);
    state = clean;
    _notifs.setTone(clean);
    await _storage.saveAlertTone(clean);
  }
}

final alertToneProvider = StateNotifierProvider<AlertToneNotifier, String>(
  (ref) => AlertToneNotifier(
    ref.watch(authStorageProvider),
    ref.watch(localNotificationServiceProvider),
  ),
);

class AppSessionState {
  const AppSessionState({
    this.initialized = false,
    this.authenticated = false,
    this.loading = false,
    this.baseUrl = 'http://192.168.1.50:8000',
    this.agents = const [],
    this.pendingApprovals = const [],
    this.unreadAttentionCount = 0,
    this.maintenanceStatus = 'clean',
    this.latestEventId = 0,
    this.currentUser,
    this.error,
  });

  final bool initialized;
  final bool authenticated;
  final bool loading;
  final String baseUrl;
  final List<AgentSummary> agents;
  final List<ApprovalItem> pendingApprovals;
  final int unreadAttentionCount;
  final String maintenanceStatus;
  final int latestEventId;
  final UserInfo? currentUser;
  final String? error;

  AppSessionState copyWith({
    bool? initialized,
    bool? authenticated,
    bool? loading,
    String? baseUrl,
    List<AgentSummary>? agents,
    List<ApprovalItem>? pendingApprovals,
    int? unreadAttentionCount,
    String? maintenanceStatus,
    int? latestEventId,
    UserInfo? currentUser,
    String? error,
    bool clearError = false,
    bool clearUser = false,
  }) {
    return AppSessionState(
      initialized: initialized ?? this.initialized,
      authenticated: authenticated ?? this.authenticated,
      loading: loading ?? this.loading,
      baseUrl: baseUrl ?? this.baseUrl,
      agents: agents ?? this.agents,
      pendingApprovals: pendingApprovals ?? this.pendingApprovals,
      unreadAttentionCount: unreadAttentionCount ?? this.unreadAttentionCount,
      maintenanceStatus: maintenanceStatus ?? this.maintenanceStatus,
      latestEventId: latestEventId ?? this.latestEventId,
      currentUser: clearUser ? null : (currentUser ?? this.currentUser),
      error: clearError ? null : (error ?? this.error),
    );
  }
}

class SessionController extends StateNotifier<AppSessionState> {
  SessionController(
    this._storage,
    this._api,
    this._ws,
    this._notifWs,
    this._localNotifs,
    this._alarmRing,
  ) : super(const AppSessionState()) {
    _api.onSessionExpired = _handleSessionExpired;
    _wsSub = _ws.events.listen(_onVillageEvent);
    _notifSub = _notifWs.notifications.listen(_onPushNotification);
    _localNotifs.onAlarmTap = (title, body) {
      unawaited(
        _alarmRing.startRinging(title: title, spokenText: body, kind: 'alarm'),
      );
    };
  }

  void _handleSessionExpired() {
    if (!mounted || !state.authenticated) return;
    unawaited(_ws.disconnect());
    unawaited(_notifWs.disconnect());
    state = state.copyWith(
      authenticated: false,
      agents: const [],
      pendingApprovals: const [],
      unreadAttentionCount: 0,
      latestEventId: 0,
      clearUser: true,
      error: 'Session expired — please sign in again.',
    );
  }

  final AuthCredentialStorage _storage;
  final AlbertoApiClient _api;
  final VillageWsClient _ws;
  final NotificationsWsClient _notifWs;
  final LocalNotificationService _localNotifs;
  final AlarmRingService _alarmRing;
  StreamSubscription<Map<String, dynamic>>? _wsSub;
  StreamSubscription<Map<String, dynamic>>? _notifSub;
  String? _lastNotifiedAttentionId;

  void _onPushNotification(Map<String, dynamic> frame) {
    final title = frame['title']?.toString() ?? 'Alberto';
    final body = frame['body']?.toString() ?? '';
    final severity = frame['severity']?.toString() ?? 'info';
    final kind = frame['kind']?.toString() ?? 'alert';
    final attentionId = frame['attention_id']?.toString();
    if (attentionId != null && attentionId.isNotEmpty) {
      if (_lastNotifiedAttentionId == attentionId) return;
      _lastNotifiedAttentionId = attentionId;
    }
    unawaited(
      _localNotifs.showNow(
        title: title,
        body: body,
        severity: severity,
        kind: kind,
        payload: attentionId,
      ),
    );
    final low = title.toLowerCase();
    final isAlarmOrTimer =
        kind == 'alarm' || kind == 'timer' || low.startsWith('alarm:') || low.startsWith('timer:');
    if (isAlarmOrTimer) {
      unawaited(
        _alarmRing.startRinging(
          title: title,
          spokenText: body.isNotEmpty ? body : title,
          kind: kind,
        ),
      );
    }
    state = state.copyWith(
      unreadAttentionCount: state.unreadAttentionCount + 1,
    );
  }

  void _onVillageEvent(Map<String, dynamic> ev) {
    final type = ev['type']?.toString() ?? ev['event']?.toString() ?? '';
    final payload = ev['payload'] is Map<String, dynamic>
        ? ev['payload'] as Map<String, dynamic>
        : ev;
    if (type == 'bot.status_changed') {
      final agentId = payload['agent_id']?.toString();
      final status = payload['status']?.toString();
      if (agentId != null && status != null) {
        state = state.copyWith(
          agents: [
            for (final a in state.agents)
              if (a.id == agentId) a.copyWith(status: status) else a,
          ],
        );
      }
    } else if (type == 'approval.created' || type == 'approval.resolved') {
      unawaited(syncBootstrap());
    } else if (type == 'attention.created') {
      final cnt = payload['unread_count'];
      final next = cnt is num ? cnt.toInt() : state.unreadAttentionCount + 1;
      state = state.copyWith(unreadAttentionCount: next < 0 ? 0 : next);
      final attId = payload['id']?.toString() ?? payload['attention_id']?.toString();
      final title = payload['title']?.toString();
      final summary = payload['summary']?.toString() ?? '';
      if (title != null &&
          title.isNotEmpty &&
          (attId == null || attId != _lastNotifiedAttentionId)) {
        if (attId != null && attId.isNotEmpty) _lastNotifiedAttentionId = attId;
        unawaited(
          _localNotifs.showNow(
            title: title,
            body: summary.isNotEmpty ? summary : title,
            severity: payload['severity']?.toString() ?? 'info',
            kind: 'alert',
            payload: attId,
          ),
        );
      }
    }
  }

  void setUnreadAttentionCount(int count) {
    final safe = count < 0 ? 0 : count;
    if (state.unreadAttentionCount != safe) {
      state = state.copyWith(unreadAttentionCount: safe);
    }
  }

  Future<void> initialize() async {
    final savedUrl = await _storage.readBaseUrl();
    var savedToken = await _storage.readAccessToken();
    final savedRefresh = await _storage.readRefreshToken();
    if (savedUrl != null && savedUrl.isNotEmpty) {
      _api.setBaseUrl(savedUrl);
    }
    if ((savedToken == null || savedToken.isEmpty) &&
        savedRefresh != null &&
        savedRefresh.isNotEmpty) {
      final refreshed = await _api.refreshTokens();
      savedToken = refreshed?.accessToken;
    }
    if (savedToken != null && savedToken.isNotEmpty) {
      state = state.copyWith(
        initialized: true,
        authenticated: true,
        baseUrl: savedUrl ?? state.baseUrl,
      );
      await syncBootstrap();
    } else {
      state = state.copyWith(
        initialized: true,
        authenticated: false,
        baseUrl: savedUrl ?? state.baseUrl,
      );
    }
  }

  Future<void> login({
    required String baseUrl,
    required String username,
    required String password,
  }) async {
    state = state.copyWith(loading: true, clearError: true);
    try {
      await _api.login(baseUrl: baseUrl, username: username, password: password);
      state = state.copyWith(
        authenticated: true,
        loading: false,
        baseUrl: _api.baseUrl,
      );
      await syncBootstrap();
    } catch (err) {
      state = state.copyWith(loading: false, error: mapApiError(err));
    }
  }

  Future<void> claimQr(QrPairPayload qr) async {
    state = state.copyWith(loading: true, clearError: true);
    try {
      await _api.claimQrPairing(qr: qr);
      state = state.copyWith(
        authenticated: true,
        loading: false,
        baseUrl: _api.baseUrl,
      );
      await syncBootstrap();
    } catch (err) {
      state = state.copyWith(loading: false, error: mapApiError(err));
    }
  }

  /// Change the Hub (backend) URL without re-pairing. Existing tokens are kept.
  Future<void> updateServerUrl(String baseUrl) async {
    final clean = baseUrl.trim().replaceAll(RegExp(r'/+$'), '');
    _api.setBaseUrl(clean);
    await _storage.saveBaseUrl(clean);
    state = state.copyWith(baseUrl: clean);
  }

  /// 1-RTT startup & AppLifecycleState.resumed sync + fresh Village WS reconnect.
  Future<void> syncBootstrap() async {
    if (!state.authenticated) return;
    try {
      final snap = await _api.fetchBootstrap(
        sinceEventId: state.latestEventId > 0 ? state.latestEventId : null,
      );
      List<AgentSummary> agents = snap.agents;
      try {
        final full = await _api.fetchAgents();
        if (full.isNotEmpty) agents = full;
      } catch (_) {
        // Fallback to bootstrap specialist list if /agents is unavailable.
      }
      int unreadAttention = snap.unreadAttentionCount;
      try {
        final att = await _api.listAttention(status: 'unread', limit: 1);
        unreadAttention = att.unreadCount;
        if (att.items.isNotEmpty) {
          final latest = att.items.first;
          if (latest.id != _lastNotifiedAttentionId) {
            _lastNotifiedAttentionId = latest.id;
            unawaited(
              _localNotifs.showNow(
                title: latest.title,
                body: latest.summary.isNotEmpty ? latest.summary : latest.title,
                severity: latest.severity,
                kind: 'alert',
                payload: latest.id,
              ),
            );
          }
        }
      } catch (_) {}
      if (!mounted || !state.authenticated) return;
      state = state.copyWith(
        agents: agents,
        pendingApprovals: snap.pendingApprovals,
        unreadAttentionCount: unreadAttention,
        maintenanceStatus: snap.maintenanceStatus,
        latestEventId: snap.latestEventId,
        currentUser: snap.user,
        clearError: true,
      );
      unawaited(_ws.connect(sinceEventId: snap.latestEventId));
      unawaited(_notifWs.connect());
      unawaited(_syncLocalScheduledAlarms());
    } catch (err) {
      if (!mounted || !state.authenticated) return;
      state = state.copyWith(error: mapApiError(err));
    }
  }

  Future<void> _syncLocalScheduledAlarms() async {
    try {
      await _localNotifs.initialize();
      final items = await _api.listClockItems();
      await _localNotifs.syncScheduledReminders(items);
    } catch (_) {}
  }

  Future<void> logout() async {
    await _ws.disconnect();
    await _notifWs.disconnect();
    await _localNotifs.cancelAllScheduled();
    await _api.logout();
    state = state.copyWith(
      authenticated: false,
      agents: const [],
      pendingApprovals: const [],
      unreadAttentionCount: 0,
      latestEventId: 0,
      clearError: true,
    );
  }

  @override
  void dispose() {
    unawaited(_wsSub?.cancel());
    unawaited(_notifSub?.cancel());
    super.dispose();
  }
}

final sessionProvider =
    StateNotifierProvider<SessionController, AppSessionState>((ref) {
  return SessionController(
    ref.watch(authStorageProvider),
    ref.watch(apiClientProvider),
    ref.watch(villageWsProvider),
    ref.watch(notificationsWsProvider),
    ref.watch(localNotificationServiceProvider),
    ref.watch(alarmRingServiceProvider),
  );
});

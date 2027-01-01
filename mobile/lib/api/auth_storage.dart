import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Where the web UI (Village WebView) lives relative to the Hub host.
class WebUiSettings {
  const WebUiSettings({this.port = defaultPort, this.sameOrigin = false});

  static const defaultPort = 5173;

  /// Web UI port on the Hub host (ignored when [sameOrigin]).
  final int port;

  /// True when the Hub itself serves the built web UI (same host:port as the API).
  final bool sameOrigin;

  /// Resolve the web UI origin from the Hub (backend) base URL.
  Uri originFor(String hubBaseUrl) {
    final hub = Uri.parse(hubBaseUrl);
    return Uri(
      scheme: hub.scheme,
      host: hub.host,
      port: sameOrigin ? (hub.hasPort ? hub.port : null) : port,
    );
  }
}

/// Abstract secure credential store (iOS Keychain / Android Keystore in prod; in-memory in tests).
abstract class AuthCredentialStorage {
  Future<String?> readBaseUrl();
  Future<String?> readAccessToken();
  Future<String?> readRefreshToken();
  Future<String?> readSessionId();
  Future<WebUiSettings> readWebUiSettings();
  Future<String?> readThemeMode();
  Future<String?> readVoiceEngine();
  Future<String?> readVoiceId();
  Future<String?> readVoiceLocale();
  Future<String?> readThinkingMode();
  Future<String?> readAlertTone();
  Future<bool?> readShareLocation();

  Future<void> saveBaseUrl(String baseUrl);
  Future<void> saveWebUiSettings(WebUiSettings settings);
  Future<void> saveThemeMode(String mode);
  Future<void> saveVoiceEngine(String engine);
  Future<void> saveVoiceId(String voiceId);
  Future<void> saveVoiceLocale(String locale);
  Future<void> saveThinkingMode(String mode);
  Future<void> saveAlertTone(String tone);
  Future<void> saveShareLocation(bool enabled);

  Future<void> saveSession({
    required String baseUrl,
    required String accessToken,
    required String refreshToken,
    required String sessionId,
  });

  Future<void> clearSession();
}

class SecureAuthStorage implements AuthCredentialStorage {
  SecureAuthStorage([FlutterSecureStorage? storage])
      : _storage = storage ??
            const FlutterSecureStorage(
              aOptions: AndroidOptions(encryptedSharedPreferences: true),
            );

  static const _kBaseUrl = 'alberto_base_url';
  static const _kAccess = 'alberto_access_token';
  static const _kRefresh = 'alberto_refresh_token';
  static const _kSessionId = 'alberto_session_id';
  static const _kWebUiPort = 'alberto_web_ui_port';
  static const _kWebUiSameOrigin = 'alberto_web_ui_same_origin';
  static const _kThemeMode = 'alberto_theme_mode';
  static const _kVoiceEngine = 'alberto_voice_engine';
  static const _kVoiceId = 'alberto_voice_id';
  static const _kVoiceLocale = 'alberto_voice_locale';
  static const _kThinkingMode = 'alberto_thinking_mode';
  static const _kAlertTone = 'alberto_alert_tone';
  static const _kShareLocation = 'alberto_share_location';

  final FlutterSecureStorage _storage;

  @override
  Future<String?> readBaseUrl() => _storage.read(key: _kBaseUrl);

  @override
  Future<String?> readAccessToken() => _storage.read(key: _kAccess);

  @override
  Future<String?> readRefreshToken() => _storage.read(key: _kRefresh);

  @override
  Future<String?> readSessionId() => _storage.read(key: _kSessionId);

  @override
  Future<WebUiSettings> readWebUiSettings() async {
    final port = int.tryParse(await _storage.read(key: _kWebUiPort) ?? '');
    final same = await _storage.read(key: _kWebUiSameOrigin) == 'true';
    return WebUiSettings(port: port ?? WebUiSettings.defaultPort, sameOrigin: same);
  }

  @override
  Future<String?> readThemeMode() => _storage.read(key: _kThemeMode);

  @override
  Future<String?> readVoiceEngine() => _storage.read(key: _kVoiceEngine);

  @override
  Future<String?> readVoiceId() => _storage.read(key: _kVoiceId);

  @override
  Future<String?> readVoiceLocale() => _storage.read(key: _kVoiceLocale);

  @override
  Future<String?> readThinkingMode() => _storage.read(key: _kThinkingMode);

  @override
  Future<String?> readAlertTone() => _storage.read(key: _kAlertTone);

  @override
  Future<bool?> readShareLocation() async {
    final raw = await _storage.read(key: _kShareLocation);
    if (raw == null) return null;
    return raw == 'true';
  }

  @override
  Future<void> saveBaseUrl(String baseUrl) => _storage.write(key: _kBaseUrl, value: baseUrl);

  @override
  Future<void> saveWebUiSettings(WebUiSettings settings) async {
    await Future.wait([
      _storage.write(key: _kWebUiPort, value: settings.port.toString()),
      _storage.write(key: _kWebUiSameOrigin, value: settings.sameOrigin.toString()),
    ]);
  }

  @override
  Future<void> saveThemeMode(String mode) => _storage.write(key: _kThemeMode, value: mode);

  @override
  Future<void> saveVoiceEngine(String engine) => _storage.write(key: _kVoiceEngine, value: engine);

  @override
  Future<void> saveVoiceId(String voiceId) => _storage.write(key: _kVoiceId, value: voiceId);

  @override
  Future<void> saveVoiceLocale(String locale) =>
      _storage.write(key: _kVoiceLocale, value: locale);

  @override
  Future<void> saveThinkingMode(String mode) =>
      _storage.write(key: _kThinkingMode, value: mode);

  @override
  Future<void> saveAlertTone(String tone) =>
      _storage.write(key: _kAlertTone, value: tone);

  @override
  Future<void> saveShareLocation(bool enabled) =>
      _storage.write(key: _kShareLocation, value: enabled ? 'true' : 'false');

  @override
  Future<void> saveSession({
    required String baseUrl,
    required String accessToken,
    required String refreshToken,
    required String sessionId,
  }) async {
    await Future.wait([
      _storage.write(key: _kBaseUrl, value: baseUrl),
      _storage.write(key: _kAccess, value: accessToken),
      _storage.write(key: _kRefresh, value: refreshToken),
      _storage.write(key: _kSessionId, value: sessionId),
    ]);
  }

  @override
  Future<void> clearSession() async {
    await Future.wait([
      _storage.delete(key: _kAccess),
      _storage.delete(key: _kRefresh),
      _storage.delete(key: _kSessionId),
    ]);
  }
}

class InMemoryAuthStorage implements AuthCredentialStorage {
  String? _baseUrl;
  String? _access;
  String? _refresh;
  String? _sessionId;
  WebUiSettings _webUi = const WebUiSettings();
  String? _themeMode;
  String? _voiceEngine;
  String? _voiceId;
  String? _voiceLocale;
  String? _thinkingMode;
  String? _alertTone;
  bool? _shareLocation;

  @override
  Future<String?> readBaseUrl() async => _baseUrl;

  @override
  Future<String?> readAccessToken() async => _access;

  @override
  Future<String?> readRefreshToken() async => _refresh;

  @override
  Future<String?> readSessionId() async => _sessionId;

  @override
  Future<WebUiSettings> readWebUiSettings() async => _webUi;

  @override
  Future<String?> readThemeMode() async => _themeMode;

  @override
  Future<String?> readVoiceEngine() async => _voiceEngine;

  @override
  Future<String?> readVoiceId() async => _voiceId;

  @override
  Future<String?> readVoiceLocale() async => _voiceLocale;

  @override
  Future<String?> readThinkingMode() async => _thinkingMode;

  @override
  Future<String?> readAlertTone() async => _alertTone;

  @override
  Future<bool?> readShareLocation() async => _shareLocation;

  @override
  Future<void> saveBaseUrl(String baseUrl) async => _baseUrl = baseUrl;

  @override
  Future<void> saveWebUiSettings(WebUiSettings settings) async => _webUi = settings;

  @override
  Future<void> saveThemeMode(String mode) async => _themeMode = mode;

  @override
  Future<void> saveVoiceEngine(String engine) async => _voiceEngine = engine;

  @override
  Future<void> saveVoiceId(String voiceId) async => _voiceId = voiceId;

  @override
  Future<void> saveVoiceLocale(String locale) async => _voiceLocale = locale;

  @override
  Future<void> saveThinkingMode(String mode) async => _thinkingMode = mode;

  @override
  Future<void> saveAlertTone(String tone) async => _alertTone = tone;

  @override
  Future<void> saveShareLocation(bool enabled) async => _shareLocation = enabled;

  @override
  Future<void> saveSession({
    required String baseUrl,
    required String accessToken,
    required String refreshToken,
    required String sessionId,
  }) async {
    _baseUrl = baseUrl;
    _access = accessToken;
    _refresh = refreshToken;
    _sessionId = sessionId;
  }

  @override
  Future<void> clearSession() async {
    _access = null;
    _refresh = null;
    _sessionId = null;
  }
}

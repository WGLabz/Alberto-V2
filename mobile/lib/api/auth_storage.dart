import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Abstract secure credential store (iOS Keychain / Android Keystore in prod; in-memory in tests).
abstract class AuthCredentialStorage {
  Future<String?> readBaseUrl();
  Future<String?> readAccessToken();
  Future<String?> readRefreshToken();
  Future<String?> readSessionId();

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

  @override
  Future<String?> readBaseUrl() async => _baseUrl;

  @override
  Future<String?> readAccessToken() async => _access;

  @override
  Future<String?> readRefreshToken() async => _refresh;

  @override
  Future<String?> readSessionId() async => _sessionId;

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

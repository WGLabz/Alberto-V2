import 'package:dio/dio.dart';

/// Deterministic user-facing error mapper (design system §6.3: never show raw stack traces).
String mapApiError(Object err) {
  if (err is DioException) {
    final data = err.response?.data;
    String? code;
    String? detail;
    if (data is Map) {
      code = (data['code'] ?? data['error_code'])?.toString();
      detail = (data['detail'] ?? data['message'] ?? data['error'])?.toString();
    }
    switch (code?.toUpperCase()) {
      case 'INFERENCE_UNREACHABLE':
        return 'Inference server is unreachable. Check LAN/power or switch this bot\'s LLM endpoint.';
      case 'AGENT_OFFLINE':
        return 'This specialist bot is offline. Wake or start it and try again.';
      case 'APPROVAL_EXPIRED':
      case 'APPROVAL_HASH_MISMATCH':
        return 'Approval expired or changed — ask Butler to retry if still needed.';
      case 'CONFLICT_HASH_MISMATCH':
        return 'File changed on disk while you were editing. Reload and try again.';
      case 'RATE_LIMITED':
        return 'Too many attempts. Wait a moment and try again.';
    }
    if (err.response?.statusCode == 401) {
      return detail?.isNotEmpty == true ? detail! : 'Invalid credentials or session expired.';
    }
    if (err.response?.statusCode == 429) {
      return 'Too many requests. Wait a moment and try again.';
    }
    if (detail != null && detail.isNotEmpty) {
      return detail;
    }
    switch (err.type) {
      case DioExceptionType.connectionTimeout:
      case DioExceptionType.sendTimeout:
      case DioExceptionType.receiveTimeout:
        return 'Connection timed out. Check your Hub URL or LAN/VPN connection.';
      case DioExceptionType.connectionError:
        return 'Cannot reach Alberto Hub. Verify the server is running and on the same LAN/VPN.';
      default:
        return 'Request failed (${err.response?.statusCode ?? 'network error'}). Please try again.';
    }
  }
  final raw = err.toString().replaceFirst(RegExp(r'^Exception:\s*'), '');
  return raw.length > 160 ? '${raw.substring(0, 157)}…' : raw;
}

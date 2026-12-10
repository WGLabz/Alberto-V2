import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../api/auth_storage.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';

/// Server connection settings: Hub (backend) URL + web UI location (Village WebView).
class ServerSettingsCard extends ConsumerStatefulWidget {
  const ServerSettingsCard({super.key});

  @override
  ConsumerState<ServerSettingsCard> createState() => _ServerSettingsCardState();
}

class _ServerSettingsCardState extends ConsumerState<ServerSettingsCard> {
  final _serverCtl = TextEditingController();
  final _uiPortCtl = TextEditingController();
  bool _sameOrigin = false;
  bool _testing = false;
  bool _saving = false;
  String? _backendResult;
  String? _uiResult;
  bool _loaded = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _serverCtl.dispose();
    _uiPortCtl.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    final webUi = await ref.read(authStorageProvider).readWebUiSettings();
    if (!mounted) return;
    setState(() {
      _serverCtl.text = ref.read(sessionProvider).baseUrl;
      _uiPortCtl.text = webUi.port.toString();
      _sameOrigin = webUi.sameOrigin;
      _loaded = true;
    });
  }

  String get _serverUrl => _serverCtl.text.trim().replaceAll(RegExp(r'/+$'), '');

  WebUiSettings get _webUi => WebUiSettings(
        port: int.tryParse(_uiPortCtl.text.trim()) ?? WebUiSettings.defaultPort,
        sameOrigin: _sameOrigin,
      );

  String? _validate() {
    final uri = Uri.tryParse(_serverUrl);
    if (uri == null || !uri.hasScheme || uri.host.isEmpty) {
      return 'Server URL must look like http://192.168.1.10:8000';
    }
    if (!_sameOrigin) {
      final p = int.tryParse(_uiPortCtl.text.trim());
      if (p == null || p < 1 || p > 65535) return 'Web UI port must be 1–65535';
    }
    return null;
  }

  Future<String> _probe(String url) async {
    try {
      final resp = await Dio(
        BaseOptions(
          connectTimeout: const Duration(seconds: 3),
          receiveTimeout: const Duration(seconds: 3),
          validateStatus: (_) => true,
        ),
      ).get<dynamic>(url);
      final code = resp.statusCode ?? 0;
      return code >= 200 && code < 400 ? 'OK' : 'HTTP $code';
    } on DioException catch (e) {
      return 'Unreachable (${e.type.name})';
    } catch (e) {
      return 'Failed';
    }
  }

  Future<void> _test() async {
    final err = _validate();
    if (err != null) {
      _toast(err);
      return;
    }
    setState(() {
      _testing = true;
      _backendResult = null;
      _uiResult = null;
    });
    final results = await Future.wait([
      _probe('$_serverUrl/api/v1/health'),
      _probe(_webUi.originFor(_serverUrl).toString()),
    ]);
    if (!mounted) return;
    setState(() {
      _testing = false;
      _backendResult = results[0];
      _uiResult = results[1];
    });
  }

  Future<void> _save() async {
    final err = _validate();
    if (err != null) {
      _toast(err);
      return;
    }
    setState(() => _saving = true);
    await ref.read(sessionProvider.notifier).updateServerUrl(_serverUrl);
    await ref.read(authStorageProvider).saveWebUiSettings(_webUi);
    if (!mounted) return;
    setState(() => _saving = false);
    _toast('Server settings saved');
  }

  void _toast(String msg) =>
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(msg)));

  Widget _probePill(String label, String value, AlbertoColors c) {
    final ok = value == 'OK';
    final color = ok ? c.statusOnline : c.statusDanger;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
        border: Border.all(color: color.withValues(alpha: 0.35)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(ok ? Icons.check_circle_outline : Icons.error_outline, size: 13, color: color),
          const SizedBox(width: 5),
          Text(
            '$label: $value',
            style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w500, color: color),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;
    if (!_loaded) return const SizedBox.shrink();
    final busy = _testing || _saving;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Container(
              width: 28,
              height: 28,
              decoration: BoxDecoration(
                color: c.accentPrimary.withValues(alpha: 0.14),
                borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
              ),
              child: Icon(Icons.dns_outlined, size: 16, color: c.accentPrimary),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    'Hub & Village Server',
                    style: TextStyle(fontWeight: FontWeight.w600, fontSize: 14),
                  ),
                  Text(
                    'API endpoint and 3D Village web host',
                    style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                  ),
                ],
              ),
            ),
          ],
        ),
        const SizedBox(height: AlbertoSpacing.s3),
        TextField(
          controller: _serverCtl,
          keyboardType: TextInputType.url,
          autocorrect: false,
          style: const TextStyle(fontFamily: 'monospace', fontSize: 13),
          decoration: const InputDecoration(
            labelText: 'Backend URL',
            hintText: 'http://192.168.1.10:8000',
            isDense: true,
          ),
        ),
        const SizedBox(height: AlbertoSpacing.s2),
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
          decoration: BoxDecoration(
            color: c.bgElevated.withValues(alpha: 0.55),
            borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
            border: Border.all(color: c.borderSubtle),
          ),
          child: Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      'Hub serves Web UI',
                      style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w500),
                    ),
                    Text(
                      _sameOrigin
                          ? 'Village loads from the Backend URL'
                          : 'Village loads from a separate port',
                      style: TextStyle(fontSize: 11, color: c.textSecondary),
                    ),
                  ],
                ),
              ),
              Switch.adaptive(
                value: _sameOrigin,
                onChanged: (v) => setState(() => _sameOrigin = v),
              ),
            ],
          ),
        ),
        if (!_sameOrigin) ...[
          const SizedBox(height: AlbertoSpacing.s2),
          TextField(
            controller: _uiPortCtl,
            keyboardType: TextInputType.number,
            style: const TextStyle(fontFamily: 'monospace', fontSize: 13),
            decoration: const InputDecoration(
              labelText: 'Web UI port',
              hintText: '5173',
              isDense: true,
            ),
          ),
        ],
        if (_backendResult != null || _uiResult != null) ...[
          const SizedBox(height: AlbertoSpacing.s2),
          Wrap(
            spacing: 8,
            runSpacing: 6,
            children: [
              if (_backendResult != null) _probePill('Backend', _backendResult!, c),
              if (_uiResult != null) _probePill('Web UI', _uiResult!, c),
            ],
          ),
        ],
        const SizedBox(height: AlbertoSpacing.s3),
        Row(
          children: [
            Expanded(
              child: OutlinedButton.icon(
                onPressed: busy ? null : _test,
                icon: _testing
                    ? SizedBox(
                        width: 14,
                        height: 14,
                        child: CircularProgressIndicator(strokeWidth: 2, color: c.textSecondary),
                      )
                    : const Icon(Icons.network_check_outlined, size: 16),
                label: Text(_testing ? 'Testing…' : 'Test'),
              ),
            ),
            const SizedBox(width: AlbertoSpacing.s2),
            Expanded(
              child: FilledButton.icon(
                onPressed: busy ? null : _save,
                icon: _saving
                    ? const SizedBox(
                        width: 14,
                        height: 14,
                        child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                      )
                    : const Icon(Icons.check, size: 16),
                label: const Text('Save'),
              ),
            ),
          ],
        ),
      ],
    );
  }
}

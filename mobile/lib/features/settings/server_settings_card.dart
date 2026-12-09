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
  bool _busy = false;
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
      if (p == null || p < 1 || p > 65535) return 'Web UI port must be 1-65535';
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
      return 'Failed: $e';
    }
  }

  Future<void> _test() async {
    final err = _validate();
    if (err != null) {
      _toast(err);
      return;
    }
    setState(() {
      _busy = true;
      _backendResult = null;
      _uiResult = null;
    });
    final backend = await _probe('$_serverUrl/api/v1/health');
    final ui = await _probe(_webUi.originFor(_serverUrl).toString());
    if (!mounted) return;
    setState(() {
      _busy = false;
      _backendResult = backend;
      _uiResult = ui;
    });
  }

  Future<void> _save() async {
    final err = _validate();
    if (err != null) {
      _toast(err);
      return;
    }
    setState(() => _busy = true);
    await ref.read(sessionProvider.notifier).updateServerUrl(_serverUrl);
    await ref.read(authStorageProvider).saveWebUiSettings(_webUi);
    if (!mounted) return;
    setState(() => _busy = false);
    _toast('Server settings saved');
  }

  void _toast(String msg) =>
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(msg)));

  Widget _result(String label, String? value, AlbertoColors c) {
    if (value == null) return const SizedBox.shrink();
    final ok = value == 'OK';
    return Padding(
      padding: const EdgeInsets.only(top: 4),
      child: Row(
        children: [
          Icon(ok ? Icons.check_circle : Icons.error,
              size: 14, color: ok ? c.statusOnline : c.statusDanger),
          const SizedBox(width: 6),
          Text('$label: $value', style: TextStyle(fontSize: 12, color: c.textSecondary)),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;
    if (!_loaded) return const SizedBox.shrink();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Text('Server', style: TextStyle(fontWeight: FontWeight.w600)),
        const SizedBox(height: AlbertoSpacing.s2),
        TextField(
          controller: _serverCtl,
          keyboardType: TextInputType.url,
          autocorrect: false,
          decoration: const InputDecoration(
            labelText: 'Backend URL (host and port)',
            hintText: 'http://192.168.1.10:8000',
            isDense: true,
          ),
        ),
        const SizedBox(height: AlbertoSpacing.s2),
        SwitchListTile(
          dense: true,
          contentPadding: EdgeInsets.zero,
          title: const Text('Hub serves the web UI', style: TextStyle(fontSize: 13)),
          subtitle: Text(
            'On: Village loads from the backend URL. Off: from a separate web UI port.',
            style: TextStyle(fontSize: 11, color: c.textSecondary),
          ),
          value: _sameOrigin,
          onChanged: (v) => setState(() => _sameOrigin = v),
        ),
        if (!_sameOrigin)
          TextField(
            controller: _uiPortCtl,
            keyboardType: TextInputType.number,
            decoration: const InputDecoration(
              labelText: 'Web UI port',
              hintText: '5173',
              isDense: true,
            ),
          ),
        _result('Backend', _backendResult, c),
        _result('Web UI', _uiResult, c),
        const SizedBox(height: AlbertoSpacing.s2),
        Row(
          children: [
            OutlinedButton(onPressed: _busy ? null : _test, child: const Text('Test connection')),
            const SizedBox(width: AlbertoSpacing.s2),
            FilledButton(onPressed: _busy ? null : _save, child: const Text('Save')),
          ],
        ),
      ],
    );
  }
}

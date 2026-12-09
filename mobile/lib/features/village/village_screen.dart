import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:webview_flutter/webview_flutter.dart';

import '../../api/auth_storage.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';

/// The Village is rendered by the web app (`ui/src/village3d`, Three.js) inside a WebView,
/// so mobile and web always show the exact same city with zero duplicated code.
///
/// Where the web UI lives is configured in Settings ([WebUiSettings]).

/// Builds `<web-ui-origin>/embed/village#access=...&refresh=...`.
/// Tokens go in the fragment so they are never sent to the server or logged.
Uri buildVillageEmbedUri({
  required String hubBaseUrl,
  required WebUiSettings webUi,
  required String accessToken,
  String? refreshToken,
}) {
  final fragment = Uri(queryParameters: {
    'access': accessToken,
    if (refreshToken != null && refreshToken.isNotEmpty) 'refresh': refreshToken,
  }).query;
  return webUi.originFor(hubBaseUrl).replace(path: '/embed/village', fragment: fragment);
}

class VillageScreen extends ConsumerStatefulWidget {
  const VillageScreen({super.key});

  @override
  ConsumerState<VillageScreen> createState() => _VillageScreenState();
}

class _VillageScreenState extends ConsumerState<VillageScreen> with WidgetsBindingObserver {
  WebViewController? _controller;
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _load();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    // Lock-screen resume: reload so the web app reconnects its Village WebSocket.
    if (state == AppLifecycleState.resumed && _controller != null) {
      _controller!.reload();
    }
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    final colors = Theme.of(context).extension<AlbertoColors>();
    final storage = ref.read(authStorageProvider);
    final base = await storage.readBaseUrl();
    final access = await storage.readAccessToken();
    final refresh = await storage.readRefreshToken();
    final webUi = await storage.readWebUiSettings();
    if (base == null || access == null) {
      setState(() {
        _loading = false;
        _error = 'Not signed in.';
      });
      return;
    }
    final controller = WebViewController()
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..setBackgroundColor(colors?.bgCanvas ?? Colors.black)
      ..setNavigationDelegate(
        NavigationDelegate(
          onPageFinished: (_) {
            if (mounted) setState(() => _loading = false);
          },
          onWebResourceError: (e) {
            if (e.isForMainFrame ?? true) {
              if (mounted) {
                setState(() {
                  _loading = false;
                  _error = 'Could not load the Village (${e.description}).\n'
                      'Check the Web UI port in Settings (currently ${webUi.sameOrigin ? 'same as server' : webUi.port}).';
                });
              }
            }
          },
        ),
      )
      ..loadRequest(
        buildVillageEmbedUri(
          hubBaseUrl: base,
          webUi: webUi,
          accessToken: access,
          refreshToken: refresh,
        ),
      );
    if (mounted) setState(() => _controller = controller);
  }

  @override
  Widget build(BuildContext context) {
    if (_error != null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(_error!, textAlign: TextAlign.center),
              const SizedBox(height: 16),
              FilledButton(onPressed: _load, child: const Text('Retry')),
            ],
          ),
        ),
      );
    }
    return Stack(
      children: [
        if (_controller != null) WebViewWidget(controller: _controller!),
        if (_loading) const Center(child: CircularProgressIndicator()),
      ],
    );
  }
}

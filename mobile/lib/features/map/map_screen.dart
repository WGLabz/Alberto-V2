import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:webview_flutter/webview_flutter.dart';

import '../../api/auth_storage.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';

/// Builds `<web-ui-origin>/embed/map?<query>#access=...&refresh=...` for mobile WebView hand-off.
/// Tokens go in the URL fragment so they are never sent to the server or logged.
Uri buildMapEmbedUri({
  required String hubBaseUrl,
  required WebUiSettings webUi,
  required String accessToken,
  String? refreshToken,
  Map<String, String> queryParameters = const {},
}) {
  final fragment = Uri(queryParameters: {
    'access': accessToken,
    if (refreshToken != null && refreshToken.isNotEmpty) 'refresh': refreshToken,
  }).query;
  return webUi.originFor(hubBaseUrl).replace(
        path: '/embed/map',
        queryParameters: queryParameters.isEmpty ? null : queryParameters,
        fragment: fragment,
      );
}

/// Interactive Places & Map screen backed by the Web Console's Leaflet `/embed/map` view.
class MapScreen extends ConsumerStatefulWidget {
  const MapScreen({super.key, this.queryParameters = const {}});

  final Map<String, String> queryParameters;

  @override
  ConsumerState<MapScreen> createState() => _MapScreenState();
}

class _MapScreenState extends ConsumerState<MapScreen> {
  WebViewController? _controller;
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _initWebView();
  }

  Future<void> _initWebView() async {
    final storage = ref.read(authStorageProvider);
    final baseUrl = await storage.readBaseUrl();
    final access = await storage.readAccessToken();
    final refresh = await storage.readRefreshToken();
    final webUi = await storage.readWebUiSettings();

    if (!mounted) return;
    if (baseUrl == null || baseUrl.isEmpty || access == null || access.isEmpty) {
      setState(() {
        _loading = false;
        _error = 'Sign in to view Saved Places & Map.';
      });
      return;
    }

    final uri = buildMapEmbedUri(
      hubBaseUrl: baseUrl,
      webUi: webUi,
      accessToken: access,
      refreshToken: refresh,
      queryParameters: widget.queryParameters,
    );

    final ctrl = WebViewController()
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..setNavigationDelegate(
        NavigationDelegate(
          onPageFinished: (_) {
            if (mounted) setState(() => _loading = false);
          },
          onWebResourceError: (err) {
            if (mounted && err.isForMainFrame == true) {
              setState(() {
                _loading = false;
                _error = 'Map failed to load (${err.description}). Check Hub & Web UI port.';
              });
            }
          },
        ),
      )
      ..loadRequest(uri);

    if (mounted) {
      setState(() => _controller = ctrl);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Places & Map'),
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh_rounded, size: 20),
            tooltip: 'Reload map',
            onPressed: () => _controller?.reload(),
          ),
        ],
      ),
      body: Stack(
        children: [
          if (_error != null)
            Center(
              child: Padding(
                padding: const EdgeInsets.all(24),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(Icons.map_outlined, size: 42, color: c.textSecondary),
                    const SizedBox(height: 12),
                    Text(
                      _error!,
                      textAlign: TextAlign.center,
                      style: TextStyle(color: c.textSecondary),
                    ),
                  ],
                ),
              ),
            )
          else if (_controller != null)
            WebViewWidget(controller: _controller!),
          if (_loading && _error == null)
            const Center(child: CircularProgressIndicator()),
        ],
      ),
    );
  }
}

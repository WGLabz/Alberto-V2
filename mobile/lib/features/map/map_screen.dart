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
  String? theme,
  Map<String, String> queryParameters = const {},
}) {
  final fragment = Uri(queryParameters: {
    'access': accessToken,
    if (refreshToken != null && refreshToken.isNotEmpty) 'refresh': refreshToken,
  }).query;
  final params = <String, String>{
    ...queryParameters,
    if (theme == 'light' || theme == 'dark') 'theme': theme!,
  };
  return webUi.originFor(hubBaseUrl).replace(
        path: '/embed/map',
        queryParameters: params.isEmpty ? null : params,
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
      theme: Theme.of(context).brightness == Brightness.dark ? 'dark' : 'light',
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
      backgroundColor: c.bgCanvas,
      body: SafeArea(
        child: Column(
          children: [
            Container(
              height: 44,
              padding: const EdgeInsets.symmetric(horizontal: AlbertoSpacing.s2),
              decoration: BoxDecoration(
                color: c.bgSurface,
                border: Border(bottom: BorderSide(color: c.borderSubtle, width: 1)),
              ),
              child: Row(
                children: [
                  IconButton(
                    tooltip: 'Back',
                    padding: EdgeInsets.zero,
                    constraints: const BoxConstraints(minWidth: 34, minHeight: 34),
                    icon: Icon(Icons.arrow_back_rounded, size: 18, color: c.textPrimary),
                    onPressed: () => Navigator.of(context).maybePop(),
                  ),
                  Icon(Icons.map_outlined, size: 16, color: c.accentPrimary),
                  const SizedBox(width: 6),
                  Text(
                    'Places & Map',
                    style: TextStyle(
                      fontSize: 14,
                      fontWeight: FontWeight.w600,
                      letterSpacing: -0.2,
                      color: c.textPrimary,
                    ),
                  ),
                  const Spacer(),
                  IconButton(
                    icon: Icon(Icons.refresh_rounded, size: 18, color: c.textSecondary),
                    tooltip: 'Reload map',
                    padding: EdgeInsets.zero,
                    constraints: const BoxConstraints(minWidth: 34, minHeight: 34),
                    onPressed: () {
                      if (_controller == null || _error != null) {
                        setState(() {
                          _loading = true;
                          _error = null;
                        });
                        _initWebView();
                      } else {
                        _controller?.reload();
                      }
                    },
                  ),
                ],
              ),
            ),
            Expanded(
              child: Stack(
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
                            const SizedBox(height: 12),
                            FilledButton.tonalIcon(
                              onPressed: () {
                                setState(() {
                                  _loading = true;
                                  _error = null;
                                });
                                _initWebView();
                              },
                              icon: const Icon(Icons.refresh_rounded, size: 16),
                              label: const Text('Retry'),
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
            ),
          ],
        ),
      ),
    );
  }
}

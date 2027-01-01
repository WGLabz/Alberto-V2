import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:webview_flutter/webview_flutter.dart';

import '../../api/auth_storage.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import 'memory_graph_view.dart';

/// Builds `<web-ui-origin>/embed/graph#access=...&refresh=...` for mobile WebView hand-off.
/// Tokens go in the URL fragment so they are never sent to the server or logged.
Uri buildGraphEmbedUri({
  required String hubBaseUrl,
  required WebUiSettings webUi,
  required String accessToken,
  String? refreshToken,
  String? theme,
}) {
  final fragment = Uri(queryParameters: {
    'access': accessToken,
    if (refreshToken != null && refreshToken.isNotEmpty) 'refresh': refreshToken,
  }).query;
  return webUi.originFor(hubBaseUrl).replace(
        path: '/embed/graph',
        queryParameters: (theme == 'light' || theme == 'dark') ? {'theme': theme!} : null,
        fragment: fragment,
      );
}

/// Renders the exact Web Vue Flow `KnowledgeGraphExplorer.vue` via `/embed/graph`,
/// with automatic fallback to the native `MemoryGraphView` if the Web UI isn't reachable.
class EmbeddedMemoryGraphView extends ConsumerStatefulWidget {
  const EmbeddedMemoryGraphView({
    super.key,
    required this.nodes,
    required this.edges,
    required this.facts,
    required this.filterQuery,
    this.onRefresh,
  });

  final List<Map<String, dynamic>> nodes;
  final List<Map<String, dynamic>> edges;
  final List<Map<String, dynamic>> facts;
  final String filterQuery;
  final Future<void> Function()? onRefresh;

  @override
  ConsumerState<EmbeddedMemoryGraphView> createState() => _EmbeddedMemoryGraphViewState();
}

class _EmbeddedMemoryGraphViewState extends ConsumerState<EmbeddedMemoryGraphView> {
  WebViewController? _controller;
  bool _loading = true;
  bool _useNativeFallback = false;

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
        _useNativeFallback = true;
      });
      return;
    }

    final uri = buildGraphEmbedUri(
      hubBaseUrl: baseUrl,
      webUi: webUi,
      accessToken: access,
      refreshToken: refresh,
      theme: Theme.of(context).brightness == Brightness.dark ? 'dark' : 'light',
    );

    final ctrl = WebViewController()
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..setBackgroundColor(Theme.of(context).extension<AlbertoColors>()?.bgCanvas ?? AlbertoColors.dark.bgCanvas)
      ..setNavigationDelegate(
        NavigationDelegate(
          onPageFinished: (_) {
            if (mounted) setState(() => _loading = false);
          },
          onWebResourceError: (err) {
            if (mounted && err.isForMainFrame == true) {
              setState(() {
                _loading = false;
                _useNativeFallback = true;
              });
            }
          },
        ),
      )
      ..loadRequest(uri);

    if (mounted) setState(() => _controller = ctrl);
  }

  @override
  Widget build(BuildContext context) {
    if (_useNativeFallback) {
      return MemoryGraphView(
        nodes: widget.nodes,
        edges: widget.edges,
        facts: widget.facts,
        filterQuery: widget.filterQuery,
        onRefresh: widget.onRefresh,
      );
    }

    final c = context.albertoColors;
    final activeTheme = Theme.of(context).brightness == Brightness.dark ? 'dark' : 'light';
    if (_controller != null && !_loading) {
      _controller!.runJavaScript("window.__albertoSetTheme?.('$activeTheme');").catchError((_) {});
    }
    return Stack(
      fit: StackFit.expand,
      children: [
        if (_controller != null) WebViewWidget(controller: _controller!),
        if (_loading)
          Center(
            child: SizedBox(
              width: 22,
              height: 22,
              child: CircularProgressIndicator(strokeWidth: 2, color: c.accentPrimary),
            ),
          ),
      ],
    );
  }
}

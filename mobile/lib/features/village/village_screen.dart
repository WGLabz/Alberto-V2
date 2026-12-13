import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:webview_flutter/webview_flutter.dart';

import '../../api/auth_storage.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../chat/chat_screen.dart';
import 'city_voice_screen.dart';

/// Persists whether the 3D Village top pane and bottom Chat pane are visible across tab switches.
final villageShow3dProvider = StateProvider<bool>((ref) => true);
final villageShowChatProvider = StateProvider<bool>((ref) => true);

/// The Village is rendered by the web app (`ui/src/village3d`, Three.js) inside a WebView,
/// so mobile and web always show the exact same city with zero duplicated code.
///
/// Where the web UI lives is configured in Settings ([WebUiSettings]).

/// Web controls the phone doesn't need (native bottom pane covers chat; the rest is clutter on a
/// small screen). Options: badge, legend, controls, camera, minimap, toolshed, chat.
/// See `ui/src/embed/useEmbedOptions.ts`.
const List<String> kVillageHiddenControls = [
  'chat',
  'badge',
  'camera',
  'minimap',
  'toolshed',
];

/// Builds `<web-ui-origin>/embed/village?hide=...#access=...&refresh=...`.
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
  return webUi.originFor(hubBaseUrl).replace(
        path: '/embed/village',
        queryParameters: {'hide': kVillageHiddenControls.join(',')},
        fragment: fragment,
      );
}

/// Split landing page: top half is the 3D Cyber City (collapsible/hideable to save GPU & space),
/// bottom half is the native Butler/Bot chat.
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
    // Theme.of(context) is not allowed inside initState; load after the first frame.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && ref.read(villageShow3dProvider)) _load();
    });
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    // Lock-screen resume: reload so the web app reconnects its Village WebSocket.
    if (state == AppLifecycleState.resumed &&
        ref.read(villageShow3dProvider) &&
        _controller != null) {
      _controller!.reload();
    }
  }

  void _toggle3d() {
    final next = !ref.read(villageShow3dProvider);
    ref.read(villageShow3dProvider.notifier).state = next;
    if (next) {
      _load();
    } else {
      // Never leave both panes hidden at once.
      if (!ref.read(villageShowChatProvider)) {
        ref.read(villageShowChatProvider.notifier).state = true;
      }
      setState(() {
        _controller = null;
        _loading = false;
        _error = null;
      });
    }
  }

  void _toggleChat() {
    final next = !ref.read(villageShowChatProvider);
    ref.read(villageShowChatProvider.notifier).state = next;
    // Never leave both panes hidden at once.
    if (!next && !ref.read(villageShow3dProvider)) {
      ref.read(villageShow3dProvider.notifier).state = true;
      _load();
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
    if (!mounted) return;
    if (base == null || access == null) {
      setState(() {
        _loading = false;
        _error = 'Not signed in.';
      });
      return;
    }
    final controller = WebViewController()
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..setBackgroundColor(colors?.bgCanvas ?? AlbertoColors.dark.bgCanvas)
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

  Widget _buildVillagePane(AlbertoColors c) {
    if (_error != null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                _error!,
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 12, color: c.textSecondary),
              ),
              const SizedBox(height: 10),
              FilledButton.tonal(onPressed: _load, child: const Text('Retry')),
            ],
          ),
        ),
      );
    }
    return Stack(
      children: [
        if (_controller != null) WebViewWidget(controller: _controller!),
        if (_loading)
          const Center(
            child: SizedBox(
              width: 22,
              height: 22,
              child: CircularProgressIndicator(strokeWidth: 2),
            ),
          ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final show3d = ref.watch(villageShow3dProvider);
    final showChat = ref.watch(villageShowChatProvider);
    final c = context.albertoColors;
    final keyboardOpen = MediaQuery.viewInsetsOf(context).bottom > 100;
    final effectiveShow3d = show3d && !(showChat && keyboardOpen);

    return Column(
      children: [
        Container(
          height: 44,
          padding: const EdgeInsets.symmetric(horizontal: AlbertoSpacing.s3),
          decoration: BoxDecoration(
            color: c.bgSurface,
            border: Border(bottom: BorderSide(color: c.borderSubtle, width: 1)),
          ),
          child: Row(
            children: [
              Icon(
                Icons.location_city_outlined,
                size: 16,
                color: c.accentPrimary,
              ),
              const SizedBox(width: 6),
              Expanded(
                child: Text(
                  'Alberto HQ',
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 14,
                    fontWeight: FontWeight.w600,
                    letterSpacing: -0.2,
                    color: c.textPrimary,
                  ),
                ),
              ),
              if (show3d) ...[
                IconButton(
                  tooltip: 'Full-screen Voice City',
                  padding: EdgeInsets.zero,
                  constraints: const BoxConstraints(minWidth: 36, minHeight: 36),
                  icon: Icon(
                    Icons.record_voice_over_outlined,
                    size: 18,
                    color: c.accentPrimary,
                  ),
                  onPressed: () {
                    Navigator.of(context).push(
                      MaterialPageRoute<void>(
                        builder: (_) => const CityVoiceScreen(),
                      ),
                    );
                  },
                ),
                IconButton(
                  tooltip: 'Reload 3D Village',
                  padding: EdgeInsets.zero,
                  constraints: const BoxConstraints(minWidth: 36, minHeight: 36),
                  icon: Icon(Icons.refresh, size: 18, color: c.textSecondary),
                  onPressed: _load,
                ),
              ],
              IconButton(
                tooltip: show3d ? 'Hide 3D Village' : 'Show 3D Village',
                padding: EdgeInsets.zero,
                constraints: const BoxConstraints(minWidth: 36, minHeight: 36),
                icon: Icon(
                  show3d
                      ? Icons.visibility_outlined
                      : Icons.visibility_off_outlined,
                  size: 18,
                  color: show3d ? c.accentPrimary : c.textSecondary,
                ),
                onPressed: _toggle3d,
              ),
              IconButton(
                tooltip: showChat ? 'Hide Chat' : 'Show Chat',
                padding: EdgeInsets.zero,
                constraints: const BoxConstraints(minWidth: 36, minHeight: 36),
                icon: Icon(
                  showChat ? Icons.chat_bubble : Icons.chat_bubble_outline,
                  size: 17,
                  color: showChat ? c.accentPrimary : c.textSecondary,
                ),
                onPressed: _toggleChat,
              ),
            ],
          ),
        ),
        if (effectiveShow3d)
          Expanded(
            flex: 1,
            child: _buildVillagePane(c),
          ),
        if (effectiveShow3d && showChat)
          Divider(height: 1, thickness: 1, color: c.borderSubtle),
        if (showChat)
          const Expanded(
            flex: 1,
            child: ChatScreen(),
          ),
      ],
    );
  }
}

import 'dart:async';
import 'dart:ui';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:webview_flutter/webview_flutter.dart';

import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../chat/chat_controller.dart';
import '../voice/voice_service.dart';
import 'village_screen.dart';

enum _CityVoicePhase { idle, listening, thinking, speaking }

/// Full-screen 3D Cyber City with voice-only interaction (live subtitles + streaming TTS).
class CityVoiceScreen extends ConsumerStatefulWidget {
  const CityVoiceScreen({super.key});

  @override
  ConsumerState<CityVoiceScreen> createState() => _CityVoiceScreenState();
}

class _CityVoiceScreenState extends ConsumerState<CityVoiceScreen> {
  WebViewController? _webController;
  bool _loading3d = true;
  String? _webError;

  _CityVoicePhase _phase = _CityVoicePhase.idle;
  bool _autoLoop = true;
  bool _disposed = false;
  String _caption = '';
  String? _voiceError;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _loadCity();
    });
  }

  @override
  void dispose() {
    _disposed = true;
    final voice = ref.read(voiceServiceProvider);
    unawaited(voice.cancelListening());
    unawaited(voice.stopSpeaking());
    super.dispose();
  }

  Future<void> _loadCity() async {
    setState(() {
      _loading3d = true;
      _webError = null;
    });
    final storage = ref.read(authStorageProvider);
    final hubBaseUrl = await storage.readBaseUrl();
    final access = await storage.readAccessToken();
    final refresh = await storage.readRefreshToken();
    final webUi = await storage.readWebUiSettings();
    if (!mounted) return;
    if (hubBaseUrl == null || access == null) {
      setState(() {
        _loading3d = false;
        _webError = 'Sign in to load the 3D City.';
      });
      return;
    }

    final uri = buildVillageEmbedUri(
      hubBaseUrl: hubBaseUrl,
      webUi: webUi,
      accessToken: access,
      refreshToken: refresh,
    );
    final bgColor = context.albertoColors.bgCanvas;

    final ctrl = WebViewController()
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..setBackgroundColor(bgColor)
      ..setNavigationDelegate(
        NavigationDelegate(
          onPageFinished: (_) {
            if (mounted) setState(() => _loading3d = false);
          },
          onWebResourceError: (err) {
            if (err.isForMainFrame == true && mounted) {
              setState(() {
                _loading3d = false;
                _webError = 'Could not load 3D City (${err.description}).';
              });
            }
          },
        ),
      )
      ..loadRequest(uri);

    setState(() => _webController = ctrl);
  }

  Future<void> _startListening() async {
    if (_disposed || !mounted) return;
    final voice = ref.read(voiceServiceProvider);
    await voice.stopSpeaking();
    setState(() {
      _phase = _CityVoicePhase.listening;
      _caption = '';
      _voiceError = null;
    });

    final ok = await voice.startListening(
      onResult: (text, isFinal) {
        if (_disposed || !mounted) return;
        setState(() => _caption = text);
        if (isFinal && text.trim().isNotEmpty) {
          unawaited(_submitUtterance(text));
        }
      },
      onError: (err) {
        if (_disposed || !mounted) return;
        setState(() {
          _phase = _CityVoicePhase.idle;
          _voiceError = err;
        });
      },
      onStatus: (status) {
        if (_disposed || !mounted) return;
        if ((status == 'notListening' || status == 'done') &&
            _phase == _CityVoicePhase.listening &&
            _caption.trim().isEmpty) {
          setState(() => _phase = _CityVoicePhase.idle);
        }
      },
    );

    if (!ok && mounted) {
      setState(() {
        _phase = _CityVoicePhase.idle;
        _voiceError = 'Microphone permission or speech recognition unavailable.';
      });
    }
  }

  Future<void> _submitUtterance(String rawText) async {
    final text = rawText.trim();
    if (text.isEmpty || _disposed || !mounted) {
      if (mounted) setState(() => _phase = _CityVoicePhase.idle);
      return;
    }

    final voice = ref.read(voiceServiceProvider);
    setState(() {
      _phase = _CityVoicePhase.thinking;
      _caption = text;
      _voiceError = null;
    });

    var startedSpeaking = false;
    var spokenBuffer = '';
    await ref.read(chatControllerProvider.notifier).sendMessage(
      text,
      onSentence: (sentence) {
        if (_disposed || !mounted) return;
        spokenBuffer = spokenBuffer.isEmpty ? sentence : '$spokenBuffer $sentence';
        if (!startedSpeaking) {
          startedSpeaking = true;
          setState(() {
            _phase = _CityVoicePhase.speaking;
            _caption = spokenBuffer;
          });
        } else {
          setState(() => _caption = spokenBuffer);
        }
        voice.enqueueSpeech(sentence);
      },
    );
    if (_disposed || !mounted) return;

    final chat = ref.read(chatControllerProvider);
    if (chat.error != null) {
      await voice.stopSpeaking();
      setState(() {
        _phase = _CityVoicePhase.idle;
        _voiceError = chat.error;
      });
      return;
    }

    final reply = chat.messages.isNotEmpty && chat.messages.last.role == 'assistant'
        ? chat.messages.last.content.trim()
        : '';

    if (startedSpeaking) {
      if (reply.isNotEmpty) setState(() => _caption = reply);
      await voice.waitUntilSpeechDone();
    } else if (reply.isNotEmpty) {
      setState(() {
        _phase = _CityVoicePhase.speaking;
        _caption = reply;
      });
      await voice.speak(reply);
    }

    if (_disposed || !mounted) return;
    if (_phase == _CityVoicePhase.speaking || _phase == _CityVoicePhase.thinking) {
      if (_autoLoop) {
        await Future<void>.delayed(const Duration(milliseconds: 350));
        if (!_disposed && mounted && _phase == _CityVoicePhase.speaking) {
          unawaited(_startListening());
        }
      } else {
        setState(() => _phase = _CityVoicePhase.idle);
      }
    }
  }

  Future<void> _onMicTap() async {
    final voice = ref.read(voiceServiceProvider);
    switch (_phase) {
      case _CityVoicePhase.idle:
        await _startListening();
        break;
      case _CityVoicePhase.listening:
        await voice.stopListening();
        final captured = _caption.trim();
        if (captured.isNotEmpty) {
          await _submitUtterance(captured);
        } else {
          setState(() => _phase = _CityVoicePhase.idle);
        }
        break;
      case _CityVoicePhase.thinking:
      case _CityVoicePhase.speaking:
        await voice.stopSpeaking();
        setState(() => _phase = _CityVoicePhase.idle);
        break;
    }
  }

  String get _statusLabel {
    switch (_phase) {
      case _CityVoicePhase.idle:
        return 'Tap mic to speak';
      case _CityVoicePhase.listening:
        return 'Listening…';
      case _CityVoicePhase.thinking:
        return 'Thinking…';
      case _CityVoicePhase.speaking:
        return 'Speaking… tap to interrupt';
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;
    final agentId = ref.watch(chatControllerProvider.select((s) => s.agentId));
    final isActive = _phase != _CityVoicePhase.idle;
    final micColor = switch (_phase) {
      _CityVoicePhase.idle => c.accentPrimary,
      _CityVoicePhase.listening => c.statusOnline,
      _CityVoicePhase.thinking => c.statusWorking,
      _CityVoicePhase.speaking => c.accentPrimary,
    };

    return Scaffold(
      backgroundColor: c.bgCanvas,
      body: Stack(
        fit: StackFit.expand,
        children: [
          // Edge-to-edge 3D Cyber City
          if (_webController != null && _webError == null)
            WebViewWidget(controller: _webController!)
          else if (_webError != null)
            Center(
              child: Padding(
                padding: const EdgeInsets.all(24),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(Icons.location_city_outlined, size: 36, color: c.textSecondary),
                    const SizedBox(height: 10),
                    Text(_webError!, textAlign: TextAlign.center, style: TextStyle(color: c.textSecondary)),
                    const SizedBox(height: 12),
                    FilledButton(onPressed: _loadCity, child: const Text('Retry')),
                  ],
                ),
              ),
            ),

          if (_loading3d)
            const Center(child: CircularProgressIndicator(strokeWidth: 2)),

          // Floating Top Controls
          Positioned(
            top: MediaQuery.of(context).padding.top + 10,
            left: 12,
            right: 12,
            child: Row(
              children: [
                _GlassPill(
                  child: InkWell(
                    borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                    onTap: () => Navigator.of(context).pop(),
                    child: const Padding(
                      padding: EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(Icons.arrow_back, size: 16),
                          SizedBox(width: 4),
                          Text('Back', style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600)),
                        ],
                      ),
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Center(
                    child: _GlassPill(
                      child: Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Icon(Icons.graphic_eq, size: 14, color: micColor),
                            const SizedBox(width: 6),
                            Flexible(
                              child: Text(
                                agentId == 'master' ? 'Butler Master' : agentId,
                                overflow: TextOverflow.ellipsis,
                                style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                _GlassPill(
                  child: InkWell(
                    borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                    onTap: () => setState(() => _autoLoop = !_autoLoop),
                    child: Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(
                            Icons.loop,
                            size: 14,
                            color: _autoLoop ? c.statusOnline : c.textSecondary,
                          ),
                          const SizedBox(width: 4),
                          Text(
                            _autoLoop ? 'Loop' : 'Once',
                            style: TextStyle(
                              fontSize: 12,
                              fontWeight: FontWeight.w600,
                              color: _autoLoop ? c.statusOnline : c.textSecondary,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),

          // Bottom Voice-Only Floating Dock
          Positioned(
            left: 16,
            right: 16,
            bottom: MediaQuery.of(context).padding.bottom + 20,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                if (_voiceError != null)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 10),
                    child: _GlassPill(
                      child: Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                        child: Text(
                          _voiceError!,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(fontSize: 12, color: c.statusDanger),
                        ),
                      ),
                    ),
                  ),
                if (_caption.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 12),
                    child: _GlassPill(
                      child: ConstrainedBox(
                        constraints: const BoxConstraints(maxHeight: 110),
                        child: SingleChildScrollView(
                          reverse: true,
                          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                          child: Text(
                            _caption,
                            textAlign: TextAlign.center,
                            style: TextStyle(
                              fontSize: 13.5,
                              height: 1.4,
                              color: c.textPrimary,
                            ),
                          ),
                        ),
                      ),
                    ),
                  ),
                GestureDetector(
                  onTap: _onMicTap,
                  child: AnimatedContainer(
                    duration: const Duration(milliseconds: 180),
                    width: isActive ? 72 : 64,
                    height: isActive ? 72 : 64,
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      color: micColor,
                      boxShadow: [
                        BoxShadow(
                          color: micColor.withValues(alpha: isActive ? 0.42 : 0.26),
                          blurRadius: isActive ? 18 : 10,
                          spreadRadius: 0,
                        ),
                      ],
                    ),
                    child: Icon(
                      switch (_phase) {
                        _CityVoicePhase.idle => Icons.mic,
                        _CityVoicePhase.listening => Icons.stop,
                        _CityVoicePhase.thinking => Icons.hourglass_top,
                        _CityVoicePhase.speaking => Icons.volume_up,
                      },
                      color: c.textOnAccent,
                      size: 26,
                    ),
                  ),
                ),
                const SizedBox(height: 8),
                _GlassPill(
                  child: Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                    child: Text(
                      _statusLabel,
                      style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _GlassPill extends StatelessWidget {
  const _GlassPill({required this.child});
  final Widget child;

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;
    return ClipRRect(
      borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
      child: BackdropFilter(
        filter: ImageFilter.blur(sigmaX: 12, sigmaY: 12),
        child: Container(
          decoration: BoxDecoration(
            color: c.bgSurface.withValues(alpha: 0.84),
            borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
            border: Border.all(color: c.borderSubtle, width: 1),
          ),
          child: child,
        ),
      ),
    );
  }
}

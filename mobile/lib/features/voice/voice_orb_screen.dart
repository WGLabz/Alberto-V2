import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../chat/chat_controller.dart';
import 'voice_service.dart';

enum _OrbPhase { idle, listening, thinking, speaking }

/// Full-screen hands-free Voice Orb mode with live mic-reactive waveform,
/// streaming reply preview, and auto-listen conversation loop.
class VoiceOrbScreen extends ConsumerStatefulWidget {
  const VoiceOrbScreen({super.key});

  @override
  ConsumerState<VoiceOrbScreen> createState() => _VoiceOrbScreenState();
}

class _VoiceOrbScreenState extends ConsumerState<VoiceOrbScreen>
    with SingleTickerProviderStateMixin {
  late final AnimationController _anim;
  _OrbPhase _phase = _OrbPhase.idle;
  bool _autoLoop = true;
  bool _disposed = false;
  bool _turnSubmitted = false;
  double _targetLevel = 0.0;
  double _smoothLevel = 0.0;
  String _transcript = '';
  String _replyPreview = '';
  String? _error;

  @override
  void initState() {
    super.initState();
    _anim = AnimationController(
      vsync: this,
      duration: const Duration(seconds: 4),
    )
      ..addListener(() {
        // Smooth mic level toward target each frame for fluid organic motion.
        _smoothLevel += (_targetLevel - _smoothLevel) * 0.22;
      })
      ..repeat();

    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _startListening();
    });
  }

  @override
  void dispose() {
    _disposed = true;
    _anim.dispose();
    final voice = ref.read(voiceServiceProvider);
    unawaited(voice.cancelListening());
    unawaited(voice.stopSpeaking());
    super.dispose();
  }

  Future<void> _startListening() async {
    if (_disposed || !mounted) return;
    final voice = ref.read(voiceServiceProvider);
    setState(() {
      _phase = _OrbPhase.listening;
      _turnSubmitted = false;
      _transcript = '';
      _error = null;
      _targetLevel = 0.08;
    });

    final ok = await voice.startListening(
      onResult: (text, isFinal) {
        if (_disposed || !mounted) return;
        setState(() => _transcript = text);
        if (isFinal && text.trim().isNotEmpty) {
          unawaited(_submitTranscript(text.trim()));
        }
      },
      onSoundLevel: (level) {
        if (_disposed) return;
        _targetLevel = level;
      },
      onError: (err) {
        if (_disposed || !mounted) return;
        // 'error_speech_timeout' / 'error_no_match' just means silence; return cleanly to idle.
        if (err.contains('no_match') || err.contains('timeout')) {
          if (_phase == _OrbPhase.listening) {
            setState(() {
              _phase = _OrbPhase.idle;
              _targetLevel = 0.0;
            });
          }
          return;
        }
        setState(() {
          _phase = _OrbPhase.idle;
          _targetLevel = 0.0;
          _error = err;
        });
      },
      onStatus: (status) {
        if (_disposed || !mounted) return;
        if ((status == 'notListening' || status == 'done') && _phase == _OrbPhase.listening) {
          final pending = _transcript.trim();
          if (pending.isNotEmpty) {
            unawaited(_submitTranscript(pending));
          } else {
            setState(() {
              _phase = _OrbPhase.idle;
              _targetLevel = 0.0;
            });
          }
        }
      },
    );

    if (!ok && mounted) {
      setState(() {
        _phase = _OrbPhase.idle;
        _targetLevel = 0.0;
        _error = 'Microphone or speech recognition unavailable on this device.';
      });
    }
  }

  Future<void> _submitTranscript(String text) async {
    if (_disposed || !mounted || _turnSubmitted || _phase == _OrbPhase.thinking) return;
    _turnSubmitted = true;
    final voice = ref.read(voiceServiceProvider);
    await voice.cancelListening();
    if (_disposed || !mounted) return;

    setState(() {
      _phase = _OrbPhase.thinking;
      _targetLevel = 0.25;
      _replyPreview = '';
      _error = null;
    });

    var startedSpeaking = false;
    await ref.read(chatControllerProvider.notifier).sendMessage(
      text,
      onSentence: (sentence) {
        if (_disposed || !mounted) return;
        if (!startedSpeaking) {
          startedSpeaking = true;
          setState(() {
            _phase = _OrbPhase.speaking;
            _targetLevel = 0.45;
          });
        }
        setState(() {
          _replyPreview = _replyPreview.isEmpty ? sentence : '$_replyPreview $sentence';
        });
        voice.enqueueSpeech(sentence);
      },
    );
    if (_disposed || !mounted) return;

    final chat = ref.read(chatControllerProvider);
    if (chat.error != null) {
      await voice.stopSpeaking();
      setState(() {
        _phase = _OrbPhase.idle;
        _targetLevel = 0.0;
        _error = chat.error;
      });
      return;
    }

    final reply = chat.messages.isNotEmpty && chat.messages.last.role == 'assistant'
        ? chat.messages.last.content.trim()
        : '';

    if (reply.isEmpty && !startedSpeaking) {
      setState(() {
        _phase = _OrbPhase.idle;
        _targetLevel = 0.0;
      });
      return;
    }

    if (startedSpeaking) {
      setState(() {
        if (reply.isNotEmpty) _replyPreview = reply;
      });
      await voice.waitUntilSpeechDone();
    } else {
      setState(() {
        _phase = _OrbPhase.speaking;
        _replyPreview = reply;
        _targetLevel = 0.45;
      });
      await voice.speak(reply);
    }
    if (_disposed || !mounted) return;

    // Only auto-continue if we weren't interrupted mid-sentence.
    if (_phase == _OrbPhase.speaking) {
      if (_autoLoop) {
        await Future<void>.delayed(const Duration(milliseconds: 350));
        if (!_disposed && mounted && _phase == _OrbPhase.speaking) {
          unawaited(_startListening());
        }
      } else {
        setState(() {
          _phase = _OrbPhase.idle;
          _targetLevel = 0.0;
        });
      }
    }
  }

  Future<void> _onOrbTap() async {
    final voice = ref.read(voiceServiceProvider);
    switch (_phase) {
      case _OrbPhase.idle:
        await _startListening();
      case _OrbPhase.listening:
        final pending = _transcript.trim();
        if (pending.isNotEmpty) {
          await _submitTranscript(pending);
        } else {
          await voice.cancelListening();
          if (mounted) {
            setState(() {
              _phase = _OrbPhase.idle;
              _targetLevel = 0.0;
            });
          }
        }
      case _OrbPhase.speaking:
        // Barge-in: stop speaking immediately and start listening.
        await voice.stopSpeaking();
        if (mounted) await _startListening();
      case _OrbPhase.thinking:
        break;
    }
  }

  Future<void> _stopAll() async {
    final voice = ref.read(voiceServiceProvider);
    await voice.cancelListening();
    await voice.stopSpeaking();
    if (mounted) {
      setState(() {
        _phase = _OrbPhase.idle;
        _targetLevel = 0.0;
      });
    }
  }

  String get _statusLabel => switch (_phase) {
        _OrbPhase.idle => 'Tap orb to speak',
        _OrbPhase.listening => 'Listening…',
        _OrbPhase.thinking => 'Thinking…',
        _OrbPhase.speaking => 'Speaking · tap to interrupt',
      };

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;
    final session = ref.watch(sessionProvider);
    final chat = ref.watch(chatControllerProvider);
    final voiceEngine = ref.watch(voiceEngineProvider);

    final activeAgent = session.agents.where((a) => a.id == chat.agentId).firstOrNull;
    final agentName = activeAgent?.name ?? 'Butler Master';

    // Show live streaming text while thinking.
    final liveReply = _phase == _OrbPhase.thinking &&
            chat.messages.isNotEmpty &&
            chat.messages.last.role == 'assistant'
        ? chat.messages.last.content
        : _replyPreview;

    final orbColor = switch (_phase) {
      _OrbPhase.listening => c.accentPrimary,
      _OrbPhase.thinking => c.statusWorking,
      _OrbPhase.speaking => c.statusOnline,
      _OrbPhase.idle => c.textSecondary,
    };

    return Scaffold(
      backgroundColor: c.bgCanvas,
      body: SafeArea(
        child: Column(
          children: [
            // Top bar
            Padding(
              padding: const EdgeInsets.symmetric(
                horizontal: AlbertoSpacing.s3,
                vertical: AlbertoSpacing.s2,
              ),
              child: Row(
                children: [
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                    decoration: BoxDecoration(
                      color: c.bgSurface,
                      borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                      border: Border.all(color: c.borderSubtle, width: 1),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Container(
                          width: 7,
                          height: 7,
                          decoration: BoxDecoration(color: orbColor, shape: BoxShape.circle),
                        ),
                        const SizedBox(width: 7),
                        Text(
                          agentName,
                          style: TextStyle(
                            fontSize: 12.5,
                            fontWeight: FontWeight.w600,
                            color: c.textPrimary,
                          ),
                        ),
                        const SizedBox(width: 6),
                        Text(
                          voiceEngine == 'hub' ? '· Hub' : '· On-Device',
                          style: TextStyle(fontSize: 11, color: c.textSecondary),
                        ),
                      ],
                    ),
                  ),
                  const Spacer(),
                  IconButton(
                    tooltip: 'Close Voice Mode',
                    icon: Icon(Icons.close_rounded, color: c.textPrimary),
                    onPressed: () => Navigator.of(context).pop(),
                  ),
                ],
              ),
            ),

            // Center reactive Voice Orb
            Expanded(
              flex: 5,
              child: LayoutBuilder(
                builder: (context, constraints) {
                  final orbDim = (constraints.maxHeight * 0.56).clamp(120.0, 210.0);
                  return Center(
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        GestureDetector(
                          onTap: _onOrbTap,
                          child: AnimatedBuilder(
                            animation: _anim,
                            builder: (_, __) => CustomPaint(
                              size: Size(orbDim, orbDim),
                              painter: _VoiceOrbPainter(
                                progress: _anim.value,
                                level: _smoothLevel,
                                phase: _phase,
                                primary: orbColor,
                                secondary: c.accentPrimary,
                              ),
                            ),
                          ),
                        ),
                        const SizedBox(height: 12),
                        Text(
                          _statusLabel,
                          style: TextStyle(
                            fontSize: 13.5,
                            fontWeight: FontWeight.w600,
                            color: orbColor,
                          ),
                        ),
                        const SizedBox(height: 8),
                        // Live mini equalizer bars reacting to mic volume
                        AnimatedBuilder(
                          animation: _anim,
                          builder: (_, __) => _WaveformBars(
                            active: _phase == _OrbPhase.listening || _phase == _OrbPhase.speaking,
                            level: _phase == _OrbPhase.speaking
                                ? 0.35 + 0.25 * math.sin(_anim.value * math.pi * 8).abs()
                                : _smoothLevel,
                            phase: _anim.value,
                            color: orbColor,
                          ),
                        ),
                      ],
                    ),
                  );
                },
              ),
            ),

            // Live transcript & reply caption area
            Expanded(
              flex: 3,
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: AlbertoSpacing.s4),
                child: SingleChildScrollView(
                  child: Column(
                    children: [
                      if (_error != null)
                        Container(
                          margin: const EdgeInsets.only(bottom: 10),
                          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                          decoration: BoxDecoration(
                            color: c.statusDanger.withValues(alpha: 0.12),
                            borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                            border: Border.all(color: c.statusDanger.withValues(alpha: 0.35)),
                          ),
                          child: Text(
                            _error!,
                            textAlign: TextAlign.center,
                            style: TextStyle(fontSize: 12, color: c.statusDanger),
                          ),
                        ),
                      if (_transcript.isNotEmpty)
                        Text(
                          '“$_transcript”',
                          textAlign: TextAlign.center,
                          style: TextStyle(
                            fontSize: 15,
                            fontWeight: FontWeight.w500,
                            color: c.textPrimary,
                            height: 1.35,
                          ),
                        ),
                      if (liveReply.isNotEmpty) ...[
                        const SizedBox(height: 10),
                        Text(
                          stripMarkdownForSpeech(liveReply),
                          textAlign: TextAlign.center,
                          maxLines: 5,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontSize: 13.5,
                            color: c.textSecondary,
                            height: 1.4,
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ),
            ),

            // Bottom action bar
            Padding(
              padding: const EdgeInsets.fromLTRB(
                AlbertoSpacing.s4,
                AlbertoSpacing.s2,
                AlbertoSpacing.s4,
                AlbertoSpacing.s4,
              ),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceEvenly,
                children: [
                  _CircleAction(
                    icon: _autoLoop ? Icons.loop_rounded : Icons.looks_one_outlined,
                    label: _autoLoop ? 'Hands-free' : 'Single turn',
                    active: _autoLoop,
                    colors: c,
                    onTap: () => setState(() => _autoLoop = !_autoLoop),
                  ),
                  _CircleAction(
                    icon: _phase == _OrbPhase.idle
                        ? Icons.mic_rounded
                        : Icons.stop_rounded,
                    label: _phase == _OrbPhase.idle ? 'Speak' : 'Stop',
                    active: _phase != _OrbPhase.idle,
                    danger: _phase != _OrbPhase.idle,
                    colors: c,
                    onTap: _phase == _OrbPhase.idle ? _startListening : _stopAll,
                  ),
                  _CircleAction(
                    icon: Icons.chat_bubble_outline_rounded,
                    label: 'Chat',
                    active: false,
                    colors: c,
                    onTap: () => Navigator.of(context).pop(),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _CircleAction extends StatelessWidget {
  const _CircleAction({
    required this.icon,
    required this.label,
    required this.active,
    required this.colors,
    required this.onTap,
    this.danger = false,
  });

  final IconData icon;
  final String label;
  final bool active;
  final bool danger;
  final AlbertoColors colors;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final accent = danger ? colors.statusDanger : colors.accentPrimary;
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Material(
          color: active ? accent.withValues(alpha: 0.18) : colors.bgSurface,
          shape: CircleBorder(
            side: BorderSide(
              color: active ? accent.withValues(alpha: 0.6) : colors.borderSubtle,
            ),
          ),
          child: InkWell(
            customBorder: const CircleBorder(),
            onTap: onTap,
            child: SizedBox(
              width: 52,
              height: 52,
              child: Icon(icon, size: 22, color: active ? accent : colors.textPrimary),
            ),
          ),
        ),
        const SizedBox(height: 6),
        Text(
          label,
          style: TextStyle(fontSize: 11, color: colors.textSecondary),
        ),
      ],
    );
  }
}

class _WaveformBars extends StatelessWidget {
  const _WaveformBars({
    required this.active,
    required this.level,
    required this.phase,
    required this.color,
  });

  final bool active;
  final double level;
  final double phase;
  final Color color;

  @override
  Widget build(BuildContext context) {
    const count = 9;
    return SizedBox(
      height: 26,
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: List.generate(count, (i) {
          final dist = (i - (count - 1) / 2).abs() / ((count - 1) / 2);
          final wave = active
              ? (0.25 +
                      0.75 *
                          level *
                          (1.0 - dist * 0.55) *
                          (0.6 + 0.4 * math.sin(phase * math.pi * 10 + i * 0.9)))
                  .clamp(0.15, 1.0)
              : 0.18;
          return Container(
            width: 3.5,
            height: 24 * wave,
            margin: const EdgeInsets.symmetric(horizontal: 2.5),
            decoration: BoxDecoration(
              color: color.withValues(alpha: active ? 0.85 : 0.3),
              borderRadius: BorderRadius.circular(99),
            ),
          );
        }),
      ),
    );
  }
}

class _VoiceOrbPainter extends CustomPainter {
  _VoiceOrbPainter({
    required this.progress,
    required this.level,
    required this.phase,
    required this.primary,
    required this.secondary,
  });

  final double progress;
  final double level;
  final _OrbPhase phase;
  final Color primary;
  final Color secondary;

  @override
  void paint(Canvas canvas, Size size) {
    final center = Offset(size.width / 2, size.height / 2);
    final t = progress * math.pi * 2;
    final breathe = math.sin(t * 2) * 3.5;
    final reactive = phase == _OrbPhase.listening
        ? level * 26.0
        : phase == _OrbPhase.speaking
            ? (0.5 + 0.5 * math.sin(t * 4)) * 14.0
            : 0.0;
    final baseRadius = 56.0 + breathe + reactive * 0.55;

    // Outer diffused glow
    final glowPaint = Paint()
      ..shader = RadialGradient(
        colors: [
          primary.withValues(alpha: 0.34),
          primary.withValues(alpha: 0.08),
          primary.withValues(alpha: 0.0),
        ],
        stops: const [0.25, 0.65, 1.0],
      ).createShader(Rect.fromCircle(center: center, radius: baseRadius + 44 + reactive));
    canvas.drawCircle(center, baseRadius + 44 + reactive, glowPaint);

    // 2 reactive wave rings
    for (var ring = 0; ring < 2; ring++) {
      final path = Path();
      final rBase = baseRadius + 10 + ring * 12 + reactive * (0.45 + ring * 0.25);
      final amp = (phase == _OrbPhase.idle ? 1.5 : 3.5 + level * 7.5);
      final freq = 3 + ring * 2;
      final dir = ring.isEven ? 1.0 : -1.0;

      for (var i = 0; i <= 72; i++) {
        final a = (i / 72) * math.pi * 2;
        final wobble = math.sin(a * freq + t * 2 * dir) * amp;
        final r = rBase + wobble;
        final p = Offset(center.dx + math.cos(a) * r, center.dy + math.sin(a) * r);
        if (i == 0) {
          path.moveTo(p.dx, p.dy);
        } else {
          path.lineTo(p.dx, p.dy);
        }
      }
      path.close();
      canvas.drawPath(
        path,
        Paint()
          ..style = PaintingStyle.stroke
          ..strokeWidth = ring == 0 ? 1.4 : 0.9
          ..color = primary.withValues(alpha: ring == 0 ? 0.55 : 0.28),
      );
    }

    // Thinking orbital arc
    if (phase == _OrbPhase.thinking) {
      final arcPaint = Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2.0
        ..strokeCap = StrokeCap.round
        ..color = primary;
      canvas.drawArc(
        Rect.fromCircle(center: center, radius: baseRadius + 16),
        t * 2,
        math.pi * 0.8,
        false,
        arcPaint,
      );
    }

    // Core orb gradient
    final corePaint = Paint()
      ..shader = RadialGradient(
        center: const Alignment(-0.3, -0.3),
        radius: 0.9,
        colors: [
          Colors.white.withValues(alpha: 0.92),
          primary,
          secondary.withValues(alpha: 0.85),
        ],
        stops: const [0.0, 0.45, 1.0],
      ).createShader(Rect.fromCircle(center: center, radius: baseRadius));
    canvas.drawCircle(center, baseRadius, corePaint);
  }

  @override
  bool shouldRepaint(covariant _VoiceOrbPainter oldDelegate) => true;
}

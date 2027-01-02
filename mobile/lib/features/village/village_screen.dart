import 'dart:async';
import 'dart:convert';
import 'dart:ui';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:wakelock_plus/wakelock_plus.dart';
import 'package:webview_flutter/webview_flutter.dart';

import '../../api/auth_storage.dart';
import '../../api/models.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../chat/chat_controller.dart';
import '../chat/chat_screen.dart';
import '../voice/voice_picker_sheet.dart';
import '../voice/voice_service.dart';

/// Persists whether the 3D Village WebView is active (can be paused to save GPU/battery).
final villageShow3dProvider = StateProvider<bool>((ref) => true);

/// Persists whether the docked bottom chat sheet on the Village landing page is expanded.
final villageChatExpandedProvider = StateProvider<bool>((ref) => false);

/// True when the Village is in full-screen Movie View (hides all chrome & bottom nav bar).
final villageMovieModeProvider = StateProvider<bool>((ref) => false);

/// All optional web overlays hidden on mobile so the 3D canvas stays unobstructed.
/// See `ui/src/embed/useEmbedOptions.ts`.
const List<String> kVillageHiddenControls = [
  'badge',
  'legend',
  'controls',
  'camera',
  'minimap',
  'toolshed',
  'chat',
];

/// Builds `<web-ui-origin>/embed/village?ui=minimal#access=...&refresh=...`.
/// Tokens go in the fragment so they are never sent to the server or logged.
Uri buildVillageEmbedUri({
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
        path: '/embed/village',
        queryParameters: {
          'ui': 'minimal',
          if (theme == 'light' || theme == 'dark') 'theme': theme!,
        },
        fragment: fragment,
      );
}

enum _VoicePhase { idle, listening, thinking, speaking }

/// Voice-first hands-free landing page over the full-screen 3D Cyber City.
/// Top bar hosts voice controls & Chat navigation; hovered response captions and spoken HITL
/// confirmations float cleanly above the docked expandable chat window.
class VillageScreen extends ConsumerStatefulWidget {
  const VillageScreen({super.key});

  @override
  ConsumerState<VillageScreen> createState() => _VillageScreenState();
}

class _VillageScreenState extends ConsumerState<VillageScreen> with WidgetsBindingObserver {
  static const _rateSteps = <(double rate, String label)>[
    (0.50, '1.0×'),
    (0.57, '1.15×'),
    (0.64, '1.3×'),
  ];
  static const _skyModes = <String>['auto', 'day', 'dusk', 'night', 'dawn', 'realtime'];
  static const _weatherModes = <String>['auto', 'clear', 'rain', 'snow'];
  static const _soulModes = <String>['live', 'events_only', 'off'];
  static const _qualityModes = <String>['low', 'balanced', 'high'];
  static const _maxSilentRelistens = 5;

  WebViewController? _controller;
  bool _loading3d = true;
  String? _webError;

  String _lastPushedTheme = '';

  // Cyber City 3D scene state (synced from Village3DMap.vue JS bridge)
  String _skyMode = 'auto';
  String _weatherMode = 'auto';
  bool _dramaticSeasons = false;
  String _soulMode = 'live';
  bool _soundEnabled = false;
  String _quality = 'balanced';
  bool _movieMode = false;
  String _movieShotTitle = '';
  String _movieShotSubtitle = '';
  String _movieShotKind = '';
  bool _scenePaused = false;
  bool _showMinimap = false;
  List<Map<String, dynamic>> _residents = const [];

  // Hands-free voice state
  _VoicePhase _phase = _VoicePhase.idle;
  bool _autoLoop = true;
  bool _muted = false;
  int _rateIndex = 1; // 1.15× default
  bool _disposed = false;
  bool _turnSubmitted = false;
  int _turnEpoch = 0;
  int _silentTimeouts = 0;
  String _transcript = '';
  String _hoveredReply = '';
  String? _statusHint;
  String? _voiceError;
  String? _topToast;
  Timer? _toastTimer;

  // Spoken HITL confirmation state
  String? _resolvingApprovalId;
  ApprovalItem? _activeApprovalPrompt;
  int _approvalAttempt = 0;
  final Set<String> _promptedApprovalIds = {};

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final voice = ref.read(voiceServiceProvider);
      unawaited(voice.setSpeechRate(_rateSteps[_rateIndex].$1));
      if (ref.read(villageShow3dProvider)) _load3d();
    });
  }

  @override
  void dispose() {
    _disposed = true;
    _toastTimer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    if (ref.read(villageMovieModeProvider)) {
      Future.microtask(() {
        try {
          ref.read(villageMovieModeProvider.notifier).state = false;
        } catch (_) {}
      });
    }
    unawaited(_setWakeLock(false));
    final voice = ref.read(voiceServiceProvider);
    unawaited(voice.cancelListening());
    unawaited(voice.stopSpeaking());
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.paused || state == AppLifecycleState.inactive) {
      unawaited(_stopVoice(clearCaptions: false));
      if (_controller != null) {
        unawaited(_controller!.runJavaScript('window.__albertoSetPaused?.(true);').catchError((_) {}));
      }
    } else if (state == AppLifecycleState.resumed &&
        ref.read(villageShow3dProvider) &&
        _controller != null) {
      // Resume RAF loop in place; fall back to full reload only if OS killed WebGL context
      unawaited(
        _controller!
            .runJavaScriptReturningResult('Boolean(window.__albertoIsContextLost?.())')
            .then((res) {
          final lost = res == true || res.toString() == 'true';
          if (lost) {
            _controller?.reload();
          } else {
            unawaited(
              _controller?.runJavaScript('window.__albertoSetPaused?.(false);').catchError((_) {}),
            );
          }
        }).catchError((_) {
          _controller?.reload();
        }),
      );
    }
  }

  Future<void> _setWakeLock(bool enabled) async {
    try {
      if (enabled) {
        await WakelockPlus.enable();
      } else {
        await WakelockPlus.disable();
      }
    } catch (_) {}
  }

  void _toast(String msg) {
    if (!mounted) return;
    _toastTimer?.cancel();
    setState(() => _topToast = msg);
    _toastTimer = Timer(const Duration(milliseconds: 1700), () {
      if (mounted) setState(() => _topToast = null);
    });
  }

  void _toggle3d() {
    final next = !ref.read(villageShow3dProvider);
    ref.read(villageShow3dProvider.notifier).state = next;
    _toast(next ? '3D Village resumed' : '3D Village paused');
    if (next) {
      _load3d();
    } else {
      setState(() {
        _controller = null;
        _loading3d = false;
        _webError = null;
      });
    }
  }

  void _followAgentIn3d(String? agentId) {
    final ctrl = _controller;
    if (ctrl == null) return;
    final arg = agentId == null ? 'null' : jsonEncode(agentId);
    unawaited(
      ctrl.runJavaScript('window.__albertoFollowAgent?.($arg);').catchError((_) {}),
    );
  }

  void _runVillageJs(String code) {
    final ctrl = _controller;
    if (ctrl == null) return;
    unawaited(ctrl.runJavaScript(code).catchError((_) {}));
  }

  Future<void> _syncSceneState() async {
    final ctrl = _controller;
    if (ctrl == null) return;
    try {
      final raw = await ctrl.runJavaScriptReturningResult(
        'JSON.stringify(window.__albertoGetSceneState?.() || null)',
      );
      if (!mounted) return;
      dynamic decoded = jsonDecode(raw.toString());
      if (decoded is String) decoded = jsonDecode(decoded);
      if (decoded is! Map) return;
      final residentsRaw = decoded['residents'];
      setState(() {
        _scenePaused = decoded['paused'] == true;
        _skyMode = (decoded['skyMode'] ?? _skyMode).toString();
        _weatherMode = (decoded['weatherMode'] ?? _weatherMode).toString();
        _dramaticSeasons = decoded['dramaticSeasons'] == true;
        _soulMode = (decoded['soulMode'] ?? _soulMode).toString();
        _soundEnabled = decoded['soundEnabled'] == true;
        _quality = (decoded['quality'] ?? _quality).toString();
        _movieMode = decoded['movieMode'] == true;
        ref.read(villageMovieModeProvider.notifier).state = _movieMode;
        _showMinimap = decoded['showMinimap'] == true;
        if (residentsRaw is List) {
          _residents = residentsRaw
              .whereType<Map>()
              .map((m) => Map<String, dynamic>.from(m))
              .toList();
        }
      });
    } catch (_) {}
  }

  String _skyLabel(String mode) => switch (mode) {
        'day' => 'Day',
        'dusk' => 'Dusk',
        'night' => 'Night',
        'dawn' => 'Dawn',
        'realtime' => 'Real',
        _ => 'Auto',
      };

  IconData _skyIcon(String mode) => switch (mode) {
        'day' => Icons.wb_sunny_outlined,
        'dusk' => Icons.wb_twilight_rounded,
        'night' => Icons.nights_stay_outlined,
        'dawn' => Icons.wb_sunny_rounded,
        'realtime' => Icons.schedule_rounded,
        _ => Icons.brightness_auto_outlined,
      };

  void _setSkyMode(String mode) {
    setState(() => _skyMode = mode);
    _runVillageJs('window.__albertoSetSkyMode?.(${jsonEncode(mode)});');
    _toast('Sky: ${_skyLabel(mode)}');
  }

  void _cycleSkyMode() {
    final idx = _skyModes.indexOf(_skyMode);
    final next = _skyModes[(idx + 1) % _skyModes.length];
    _setSkyMode(next);
  }

  void _setWeatherMode(String mode) {
    setState(() => _weatherMode = mode);
    _runVillageJs('window.__albertoSetWeatherMode?.(${jsonEncode(mode)});');
  }

  void _setDramaticSeasons(bool enabled) {
    setState(() => _dramaticSeasons = enabled);
    _runVillageJs('window.__albertoSetDramaticSeasons?.($enabled);');
  }

  void _setSoulMode(String mode) {
    setState(() => _soulMode = mode);
    _runVillageJs('window.__albertoSetSoulMode?.(${jsonEncode(mode)});');
  }

  void _setSoundEnabled(bool enabled) {
    setState(() => _soundEnabled = enabled);
    _runVillageJs('window.__albertoSetSoundEnabled?.($enabled);');
  }

  void _setQuality(String q) {
    setState(() => _quality = q);
    _runVillageJs('window.__albertoSetQuality?.(${jsonEncode(q)});');
  }

  void _setMinimap(bool visible) {
    setState(() => _showMinimap = visible);
    _runVillageJs('window.__albertoSetMinimap?.($visible);');
  }

  void _setMovieMode(bool enabled) {
    setState(() {
      _movieMode = enabled;
      if (!enabled) {
        _movieShotTitle = '';
        _movieShotSubtitle = '';
        _movieShotKind = '';
      }
    });
    ref.read(villageMovieModeProvider.notifier).state = enabled;
    _runVillageJs('window.__albertoSetMovieMode?.($enabled);');
    if (enabled && ref.read(villageChatExpandedProvider)) {
      ref.read(villageChatExpandedProvider.notifier).state = false;
    }
    if (!enabled) _toast('Movie mode OFF');
  }

  void _setScenePaused(bool paused) {
    setState(() => _scenePaused = paused);
    _runVillageJs('window.__albertoSetPaused?.($paused);');
  }

  void _triggerFireDrill() {
    _runVillageJs('window.__albertoTriggerFireDrill?.();');
    _toast('Fire drill triggered at HQ');
  }

  void _resetCamera() {
    setState(() => _movieMode = false);
    ref.read(villageMovieModeProvider.notifier).state = false;
    _runVillageJs('window.__albertoResetCamera?.();');
    _toast('Camera reset');
  }

  void _focusPreset(String preset, {String? label}) {
    setState(() => _movieMode = false);
    ref.read(villageMovieModeProvider.notifier).state = false;
    _runVillageJs('window.__albertoFocusPreset?.(${jsonEncode(preset)});');
    if (label != null) _toast('Camera: $label');
  }

  void _followResidentIn3d(String residentId, {String? label}) {
    setState(() => _movieMode = false);
    ref.read(villageMovieModeProvider.notifier).state = false;
    _runVillageJs('window.__albertoFollowResident?.(${jsonEncode(residentId)});');
    if (label != null) _toast('Following $label');
  }

  Future<void> _showZonesSheet() async {
    await _syncSceneState();
    if (!mounted) return;
    final c = context.albertoColors;

    Widget chip(BuildContext sheetCtx, String label, String preset) => ActionChip(
          label: Text(label, style: const TextStyle(fontSize: 12)),
          visualDensity: VisualDensity.compact,
          onPressed: () {
            Navigator.of(sheetCtx).pop();
            _focusPreset(preset, label: label);
          },
        );

    Widget section(String title, List<Widget> items) => Padding(
          padding: const EdgeInsets.only(top: 10),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                title.toUpperCase(),
                style: AlbertoTypography.mono(fontSize: 10, color: c.textSecondary),
              ),
              const SizedBox(height: 6),
              Wrap(spacing: 6, runSpacing: 6, children: items),
            ],
          ),
        );

    await showModalBottomSheet<void>(
      context: context,
      useRootNavigator: true,
      isScrollControlled: true,
      builder: (sheetCtx) => SafeArea(
        top: false,
        child: ConstrainedBox(
          constraints: BoxConstraints(maxHeight: MediaQuery.sizeOf(sheetCtx).height * 0.72),
          child: SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(
              AlbertoSpacing.s4,
              0,
              AlbertoSpacing.s4,
              AlbertoSpacing.s4,
            ),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        'Cyber City Zones',
                        style: TextStyle(
                          fontSize: 15,
                          fontWeight: FontWeight.w600,
                          color: c.textPrimary,
                        ),
                      ),
                    ),
                    TextButton.icon(
                      onPressed: () {
                        Navigator.of(sheetCtx).pop();
                        _resetCamera();
                      },
                      icon: const Icon(Icons.rotate_left_rounded, size: 16),
                      label: const Text('Reset'),
                    ),
                  ],
                ),
                Divider(height: 1, color: c.borderSubtle),
                section('Quick Views', [
                  chip(sheetCtx, 'City', 'overview'),
                  chip(sheetCtx, 'Office', 'office'),
                  chip(sheetCtx, 'Master', 'master'),
                ]),
                section('Central HQ', [
                  chip(sheetCtx, 'G', 'floor-0'),
                  chip(sheetCtx, '1F', 'floor-1'),
                  chip(sheetCtx, '2F', 'floor-2'),
                  chip(sheetCtx, '3F', 'floor-3'),
                  chip(sheetCtx, 'Tool Shed', 'tool-shed'),
                  chip(sheetCtx, 'Fire Station', 'fire-station'),
                  chip(sheetCtx, 'Post Office', 'post-office'),
                  chip(sheetCtx, 'Library', 'memory-library'),
                ]),
                section('Core Districts', [
                  chip(sheetCtx, 'Bots', 'bots'),
                  chip(sheetCtx, 'Minions', 'minions'),
                  chip(sheetCtx, 'Scouts', 'scout-town'),
                  chip(sheetCtx, 'Toolworks', 'toolworks'),
                  chip(sheetCtx, 'Riverside', 'riverside-bots'),
                ]),
                section('Parks & Leisure', [
                  chip(sheetCtx, 'Park', 'central-park'),
                  chip(sheetCtx, 'Zoo', 'zoo'),
                  chip(sheetCtx, 'Market', 'night-market'),
                  chip(sheetCtx, 'Coffee Lab', 'coffee-lab'),
                  chip(sheetCtx, 'Zen Garden', 'zen-garden'),
                  chip(sheetCtx, 'Observatory', 'observatory'),
                  chip(sheetCtx, 'Neon Dojo', 'neon-dojo'),
                  chip(sheetCtx, 'Neon Stage', 'neon-stage'),
                  chip(sheetCtx, 'River Pier', 'river-pier'),
                  chip(sheetCtx, 'Farmlands', 'farmlands'),
                ]),
                section('Residents', [
                  chip(sheetCtx, 'Homevale', 'homevale'),
                  for (final r in _residents)
                    ActionChip(
                      avatar: Container(
                        width: 8,
                        height: 8,
                        decoration: BoxDecoration(
                          color: _parseHexColor((r['avatar_color'] ?? '#38bdf8').toString()),
                          shape: BoxShape.circle,
                        ),
                      ),
                      label: Text(
                        (r['display_name'] ?? r['id'] ?? '').toString(),
                        style: const TextStyle(fontSize: 12),
                      ),
                      visualDensity: VisualDensity.compact,
                      onPressed: () {
                        Navigator.of(sheetCtx).pop();
                        _followResidentIn3d(
                          (r['id'] ?? '').toString(),
                          label: (r['display_name'] ?? '').toString(),
                        );
                      },
                    ),
                ]),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Color _parseHexColor(String hex) {
    final cleaned = hex.replaceAll('#', '').trim();
    final value = int.tryParse(cleaned.length == 6 ? 'FF$cleaned' : cleaned, radix: 16);
    return Color(value ?? 0xFF38BDF8);
  }

  Future<void> _showSceneSheet() async {
    await _syncSceneState();
    if (!mounted) return;
    final c = context.albertoColors;

    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (sheetCtx) => StatefulBuilder(
        builder: (sheetCtx, setSheetState) {
          Widget choiceRow(
            String label,
            List<String> options,
            String active,
            String Function(String) textOf,
            void Function(String) onPick,
          ) {
            return Padding(
              padding: const EdgeInsets.symmetric(vertical: 6),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    label,
                    style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: c.textSecondary),
                  ),
                  const SizedBox(height: 6),
                  Wrap(
                    spacing: 6,
                    runSpacing: 6,
                    children: [
                      for (final opt in options)
                        ChoiceChip(
                          label: Text(textOf(opt), style: const TextStyle(fontSize: 12)),
                          selected: active == opt,
                          visualDensity: VisualDensity.compact,
                          onSelected: (_) {
                            onPick(opt);
                            setSheetState(() {});
                          },
                        ),
                    ],
                  ),
                ],
              ),
            );
          }

          return SafeArea(
            top: false,
            child: ConstrainedBox(
              constraints: BoxConstraints(maxHeight: MediaQuery.sizeOf(sheetCtx).height * 0.78),
              child: SingleChildScrollView(
                padding: const EdgeInsets.fromLTRB(
                  AlbertoSpacing.s4,
                  0,
                  AlbertoSpacing.s4,
                  AlbertoSpacing.s4,
                ),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            'Scene & Simulation',
                            style: TextStyle(
                              fontSize: 15,
                              fontWeight: FontWeight.w600,
                              color: c.textPrimary,
                            ),
                          ),
                        ),
                        IconButton(
                          tooltip: 'Close',
                          padding: EdgeInsets.zero,
                          constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
                          icon: Icon(Icons.close_rounded, size: 19, color: c.textSecondary),
                          onPressed: () => Navigator.of(sheetCtx).pop(),
                        ),
                      ],
                    ),
                    Divider(height: 1, color: c.borderSubtle),
                    const SizedBox(height: 4),
                    choiceRow('Day / Sky Time', _skyModes, _skyMode, _skyLabel, _setSkyMode),
                    choiceRow(
                      'Weather',
                      _weatherModes,
                      _weatherMode,
                      (m) => m[0].toUpperCase() + m.substring(1),
                      _setWeatherMode,
                    ),
                    choiceRow(
                      'Soul Director',
                      _soulModes,
                      _soulMode,
                      (m) => m == 'events_only' ? 'Events' : (m[0].toUpperCase() + m.substring(1)),
                      _setSoulMode,
                    ),
                    choiceRow(
                      'Rendering Quality',
                      _qualityModes,
                      _quality,
                      (m) => m[0].toUpperCase() + m.substring(1),
                      _setQuality,
                    ),
                    Divider(height: 12, color: c.borderSubtle),
                    SwitchListTile.adaptive(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      secondary: Icon(Icons.movie_filter_outlined, size: 18, color: c.accentPrimary),
                      title: const Text('Movie Mode', style: TextStyle(fontSize: 13.5)),
                      subtitle: Text(
                        'Cinematic camera tour across active zones',
                        style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                      ),
                      value: _movieMode,
                      onChanged: (v) {
                        _setMovieMode(v);
                        setSheetState(() {});
                      },
                    ),
                    SwitchListTile.adaptive(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      secondary: Icon(Icons.wb_sunny_outlined, size: 18, color: c.textPrimary),
                      title: const Text('Dramatic Seasons', style: TextStyle(fontSize: 13.5)),
                      value: _dramaticSeasons,
                      onChanged: (v) {
                        _setDramaticSeasons(v);
                        setSheetState(() {});
                      },
                    ),
                    SwitchListTile.adaptive(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      secondary: Icon(
                        _soundEnabled ? Icons.volume_up_outlined : Icons.volume_off_outlined,
                        size: 18,
                        color: c.textPrimary,
                      ),
                      title: const Text('Ambient Sound', style: TextStyle(fontSize: 13.5)),
                      value: _soundEnabled,
                      onChanged: (v) {
                        _setSoundEnabled(v);
                        setSheetState(() {});
                      },
                    ),
                    SwitchListTile.adaptive(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      secondary: Icon(Icons.map_outlined, size: 18, color: c.textPrimary),
                      title: const Text('Radar Minimap', style: TextStyle(fontSize: 13.5)),
                      value: _showMinimap,
                      onChanged: (v) {
                        _setMinimap(v);
                        setSheetState(() {});
                      },
                    ),
                    SwitchListTile.adaptive(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      secondary: Icon(
                        _scenePaused ? Icons.play_arrow_rounded : Icons.pause_rounded,
                        size: 18,
                        color: c.textPrimary,
                      ),
                      title: const Text('Pause Simulation', style: TextStyle(fontSize: 13.5)),
                      value: _scenePaused,
                      onChanged: (v) {
                        _setScenePaused(v);
                        setSheetState(() {});
                      },
                    ),
                    const SizedBox(height: 6),
                    Row(
                      children: [
                        Expanded(
                          child: OutlinedButton.icon(
                            onPressed: () {
                              Navigator.of(sheetCtx).pop();
                              _triggerFireDrill();
                            },
                            icon: const Icon(Icons.local_fire_department_outlined, size: 16),
                            label: const Text('Fire Drill'),
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: OutlinedButton.icon(
                            onPressed: () {
                              Navigator.of(sheetCtx).pop();
                              _resetCamera();
                            },
                            icon: const Icon(Icons.rotate_left_rounded, size: 16),
                            label: const Text('Reset Cam'),
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ),
          );
        },
      ),
    );
  }

  void _onBridgeMessage(JavaScriptMessage msg) {
    if (!mounted) return;
    try {
      final decoded = jsonDecode(msg.message);
      if (decoded is! Map) return;
      final type = (decoded['type'] ?? '').toString();
      if (type == 'movie_mode') {
        final enabled = decoded['enabled'] == true;
        if (enabled != _movieMode) {
          setState(() {
            _movieMode = enabled;
            if (!enabled) {
              _movieShotTitle = '';
              _movieShotSubtitle = '';
              _movieShotKind = '';
            }
          });
          ref.read(villageMovieModeProvider.notifier).state = enabled;
        }
        return;
      }
      if (type == 'movie_shot') {
        final shot = decoded['shot'];
        setState(() {
          if (shot is Map) {
            _movieShotTitle = (shot['title'] ?? '').toString();
            _movieShotSubtitle = (shot['subtitle'] ?? '').toString();
            _movieShotKind = (shot['kind'] ?? '').toString();
          } else {
            _movieShotTitle = '';
            _movieShotSubtitle = '';
            _movieShotKind = '';
          }
        });
        return;
      }
      final agentId = (decoded['agent_id'] ?? '').toString();
      final category = (decoded['category'] ?? '').toString();
      if (agentId.isEmpty ||
          category == 'minion' ||
          category == 'scout' ||
          category == 'soul_planner') {
        return;
      }
      if (type == 'select_agent' || type == 'chat_agent') {
        final agents = ref.read(sessionProvider).agents;
        final match = agents.where((a) => a.id == agentId && a.isChattable).firstOrNull;
        if (match == null) return;
        ref.read(chatControllerProvider.notifier).selectAgent(match.id);
        _toast('Active agent: ${match.name}');
        if (type == 'chat_agent') {
          if (_phase != _VoicePhase.idle) unawaited(_stopVoice(clearCaptions: false));
          ref.read(villageChatExpandedProvider.notifier).state = true;
        }
      }
    } catch (_) {}
  }

  Future<void> _load3d() async {
    setState(() {
      _loading3d = true;
      _webError = null;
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
        _loading3d = false;
        _webError = 'Not signed in.';
      });
      return;
    }
    final controller = WebViewController()
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..addJavaScriptChannel('AlbertoBridge', onMessageReceived: _onBridgeMessage)
      ..setBackgroundColor(colors?.bgCanvas ?? AlbertoColors.dark.bgCanvas)
      ..setNavigationDelegate(
        NavigationDelegate(
          onPageFinished: (_) {
            if (mounted) {
              setState(() => _loading3d = false);
              unawaited(Future<void>.delayed(const Duration(milliseconds: 800), _syncSceneState));
            }
          },
          onWebResourceError: (e) {
            if (e.isForMainFrame ?? true) {
              if (mounted) {
                setState(() {
                  _loading3d = false;
                  _webError = 'Could not load the Village (${e.description}).\n'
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
          theme: Theme.of(context).brightness == Brightness.dark ? 'dark' : 'light',
        ),
      );
    if (mounted) setState(() => _controller = controller);
  }

  // --- Hands-Free Voice Loop ---

  Future<void> _cycleSpeechRate() async {
    final next = (_rateIndex + 1) % _rateSteps.length;
    setState(() => _rateIndex = next);
    await ref.read(voiceServiceProvider).setSpeechRate(_rateSteps[next].$1);
    _toast('Speech speed: ${_rateSteps[next].$2}');
  }

  Future<void> _toggleMute() async {
    final next = !_muted;
    setState(() => _muted = next);
    await ref.read(voiceServiceProvider).setMuted(next);
    _toast(next ? 'Voice muted' : 'Voice unmuted');
  }

  Future<void> _handleSilentTimeout(int epoch) async {
    if (_disposed || !mounted || epoch != _turnEpoch || _phase != _VoicePhase.listening) return;
    if (_autoLoop && _silentTimeouts < _maxSilentRelistens) {
      _silentTimeouts++;
      await Future<void>.delayed(const Duration(milliseconds: 550));
      if (!_disposed && mounted && epoch == _turnEpoch && _phase == _VoicePhase.listening) {
        await _startListening(resetSilentCount: false);
      }
      return;
    }
    unawaited(_setWakeLock(false));
    setState(() {
      _phase = _VoicePhase.idle;
      _statusHint = _autoLoop ? 'Voice paused after silence' : null;
    });
  }

  Future<void> _startListening({bool resetSilentCount = true}) async {
    if (_disposed || !mounted) return;
    // Collapse chat sheet so the hovered voice captions & 3D city are unobstructed.
    if (ref.read(villageChatExpandedProvider)) {
      ref.read(villageChatExpandedProvider.notifier).state = false;
    }
    final epoch = ++_turnEpoch;
    if (resetSilentCount) _silentTimeouts = 0;
    unawaited(_setWakeLock(true));

    final voice = ref.read(voiceServiceProvider);
    setState(() {
      _phase = _VoicePhase.listening;
      _turnSubmitted = false;
      _transcript = '';
      _statusHint = null;
      _voiceError = null;
    });

    final ok = await voice.startListening(
      onResult: (text, isFinal) {
        if (_disposed || !mounted || epoch != _turnEpoch) return;
        if (text.trim().isNotEmpty) _silentTimeouts = 0;
        setState(() => _transcript = text);
        if (isFinal && text.trim().isNotEmpty) {
          unawaited(_submitTranscript(text.trim(), epoch));
        }
      },
      onError: (err) {
        if (_disposed || !mounted || epoch != _turnEpoch) return;
        if (VoiceService.isSilenceTimeoutError(err)) {
          final pending = _transcript.trim();
          if (pending.isNotEmpty) {
            unawaited(_submitTranscript(pending, epoch));
          } else {
            unawaited(_handleSilentTimeout(epoch));
          }
          return;
        }
        if (VoiceService.isRecognizerBusyError(err) && _silentTimeouts < 2) {
          _silentTimeouts++;
          unawaited(
            Future<void>.delayed(const Duration(milliseconds: 450)).then((_) {
              if (!_disposed && mounted && epoch == _turnEpoch && _phase == _VoicePhase.listening) {
                unawaited(_startListening(resetSilentCount: false));
              }
            }),
          );
          return;
        }
        unawaited(_setWakeLock(false));
        setState(() {
          _phase = _VoicePhase.idle;
          _voiceError = err;
        });
      },
      onStatus: (status) {
        if (_disposed || !mounted || epoch != _turnEpoch) return;
        if ((status == 'notListening' || status == 'done') &&
            _phase == _VoicePhase.listening &&
            !_turnSubmitted) {
          final pending = _transcript.trim();
          if (pending.isNotEmpty) {
            unawaited(_submitTranscript(pending, epoch));
          } else {
            unawaited(_handleSilentTimeout(epoch));
          }
        }
      },
    );

    if (!ok && mounted && epoch == _turnEpoch) {
      unawaited(_setWakeLock(false));
      setState(() {
        _phase = _VoicePhase.idle;
        _voiceError = 'Microphone or speech recognition unavailable.';
      });
    }
  }

  Future<void> _submitTranscript(String text, int epoch) async {
    if (_disposed || !mounted || epoch != _turnEpoch || _turnSubmitted) return;
    if (_phase == _VoicePhase.thinking) return;
    _turnSubmitted = true;
    _silentTimeouts = 0;

    final voice = ref.read(voiceServiceProvider);
    await Future.wait([
      voice.cancelListening(),
      voice.stopSpeaking(),
    ]);
    if (_disposed || !mounted || epoch != _turnEpoch) return;

    setState(() {
      _phase = _VoicePhase.thinking;
      _hoveredReply = '';
      _statusHint = null;
      _voiceError = null;
    });

    const fillerCues = [
      'One moment, checking on that.',
      'Let me look into that.',
      'Checking now.',
    ];
    final normForFiller = text
        .toLowerCase()
        .replaceAll(RegExp(r'[^a-z0-9\s]'), ' ')
        .replaceAll(RegExp(r'\s+'), ' ')
        .trim();
    const skipFillerExact = {
      'hi',
      'hey',
      'hello',
      'yo',
      'sup',
      'thanks',
      'thank you',
      'thanks a lot',
      'thank you so much',
      'ok',
      'okay',
      'sure',
      'got it',
      'cool',
      'nice',
      'great',
      'awesome',
      'sounds good',
      'alright',
      'good morning',
      'good afternoon',
      'good evening',
      'good night',
      'bye',
      'goodbye',
      'see you',
      'yes',
      'yeah',
      'yep',
      'no',
      'nope',
      'never mind',
      'cancel',
      'stop',
    };
    final fillerWords = normForFiller.isEmpty ? const <String>[] : normForFiller.split(' ');
    final looksLikeLookup = RegExp(
      r'\b(what|whats|when|where|who|whom|which|how|why|check|find|list|count|show|tell|get|search|send|read|open|set|turn|create|add|delete|remind|schedule|weather|calendar|email|mail|drive|device|devices|online|light|lights|status|route|traffic|balance|expense)\b',
    ).hasMatch(normForFiller);
    final allowFiller = normForFiller.isNotEmpty &&
        !skipFillerExact.contains(normForFiller) &&
        (looksLikeLookup || fillerWords.length >= 4);

    var startedSpeaking = false;
    var fillerPlayed = false;
    final fillerTimer = allowFiller
        ? Timer(const Duration(milliseconds: 3500), () {
            if (_disposed || !mounted || epoch != _turnEpoch || startedSpeaking) return;
            if (_phase != _VoicePhase.thinking || _muted) return;
            fillerPlayed = true;
            final cue = fillerCues[epoch % fillerCues.length];
            setState(() => _statusHint = cue);
            voice.enqueueSpeech(cue);
          })
        : null;
    try {
      await ref.read(chatControllerProvider.notifier).sendMessage(
        text,
        voiceMode: true,
        onSentence: (sentence) {
          if (_disposed || !mounted || epoch != _turnEpoch) return;
          if (!startedSpeaking) {
            startedSpeaking = true;
            fillerTimer?.cancel();
            if (fillerPlayed) {
              unawaited(voice.stopSpeaking());
            }
            setState(() {
              _phase = _VoicePhase.speaking;
              _statusHint = null;
            });
          }
          setState(() {
            _hoveredReply = _hoveredReply.isEmpty ? sentence : '$_hoveredReply $sentence';
          });
          voice.enqueueSpeech(sentence);
        },
        onResetSpeech: () {
          if (_disposed || !mounted || epoch != _turnEpoch) return;
          unawaited(voice.stopSpeaking());
          setState(() => _hoveredReply = '');
        },
      );
    } finally {
      fillerTimer?.cancel();
    }
    if (_disposed || !mounted || epoch != _turnEpoch) return;

    final chat = ref.read(chatControllerProvider);
    if (chat.error != null) {
      await voice.stopSpeaking();
      unawaited(_setWakeLock(false));
      setState(() {
        _phase = _VoicePhase.idle;
        _voiceError = chat.error;
      });
      return;
    }

    final reply = chat.messages.isNotEmpty && chat.messages.last.role == 'assistant'
        ? chat.messages.last.content.trim()
        : '';

    if (reply.isEmpty && !startedSpeaking) {
      unawaited(_setWakeLock(false));
      setState(() => _phase = _VoicePhase.idle);
      return;
    }

    if (startedSpeaking) {
      if (reply.isNotEmpty) setState(() => _hoveredReply = reply);
      await voice.waitUntilSpeechDone();
    } else {
      setState(() {
        _phase = _VoicePhase.speaking;
        _hoveredReply = reply;
      });
      await voice.speak(reply);
    }
    if (_disposed || !mounted || epoch != _turnEpoch) return;

    if (_phase == _VoicePhase.speaking) {
      final sessionNow = ref.read(sessionProvider);
      final nextApproval = sessionNow.currentUser?.isChild == true
          ? null
          : sessionNow.pendingApprovals
              .where((a) => !_promptedApprovalIds.contains(a.id))
              .firstOrNull;
      if (nextApproval != null) {
        unawaited(_runVoiceApprovalPrompt(nextApproval));
        return;
      }
      if (_autoLoop) {
        await Future<void>.delayed(const Duration(milliseconds: 350));
        if (!_disposed && mounted && epoch == _turnEpoch && _phase == _VoicePhase.speaking) {
          unawaited(_startListening());
        }
      } else {
        unawaited(_setWakeLock(false));
        setState(() => _phase = _VoicePhase.idle);
      }
    }
  }

  Future<void> _onVoiceButtonTap() async {
    final voice = ref.read(voiceServiceProvider);
    switch (_phase) {
      case _VoicePhase.idle:
        final session = ref.read(sessionProvider);
        final pending = session.currentUser?.isChild == true
            ? null
            : session.pendingApprovals
                .where((a) => !_promptedApprovalIds.contains(a.id))
                .firstOrNull;
        if (pending != null) {
          await _runVoiceApprovalPrompt(pending);
        } else {
          await _startListening();
        }
      case _VoicePhase.listening:
        final pendingText = _transcript.trim();
        if (pendingText.isNotEmpty) {
          await _submitTranscript(pendingText, _turnEpoch);
        } else {
          await _stopVoice(clearCaptions: false);
        }
      case _VoicePhase.thinking:
        _turnEpoch++;
        ref.read(chatControllerProvider.notifier).cancelActiveTurn();
        await voice.stopSpeaking();
        if (mounted) await _startListening();
      case _VoicePhase.speaking:
        _turnEpoch++;
        await voice.stopSpeaking();
        if (mounted) await _startListening();
    }
  }

  Future<void> _stopVoice({bool clearCaptions = true}) async {
    _turnEpoch++;
    unawaited(_setWakeLock(false));
    final voice = ref.read(voiceServiceProvider);
    ref.read(chatControllerProvider.notifier).cancelActiveTurn();
    await Future.wait([
      voice.cancelListening(),
      voice.stopSpeaking(),
    ]);
    if (mounted) {
      setState(() {
        _phase = _VoicePhase.idle;
        _activeApprovalPrompt = null;
        _approvalAttempt = 0;
        if (clearCaptions) {
          _transcript = '';
          _hoveredReply = '';
          _statusHint = null;
          _voiceError = null;
        }
      });
    }
  }

  // --- Spoken HITL Confirmation (2 attempts, then exits hands-free mode) ---

  Future<void> _resolveVoiceApproval(
    ApprovalItem item,
    String decision, {
    bool speakConfirmation = false,
  }) async {
    _turnEpoch++;
    final voice = ref.read(voiceServiceProvider);
    await Future.wait([
      voice.cancelListening(),
      voice.stopSpeaking(),
    ]);
    if (!mounted) return;
    setState(() {
      _resolvingApprovalId = item.id;
      _activeApprovalPrompt = null;
      _approvalAttempt = 0;
    });
    try {
      final res = await ref.read(apiClientProvider).decideApproval(
            approvalId: item.id,
            decision: decision,
            toolArgsHash: item.toolArgsHash,
          );
      await ref.read(sessionProvider.notifier).syncBootstrap();
      if (!mounted) return;
      final reply = (res['reply'] ?? '').toString().trim();
      setState(() {
        _statusHint = decision == 'approved'
            ? 'Approved ${item.toolName}'
            : 'Denied ${item.toolName}';
        if (reply.isNotEmpty) _hoveredReply = reply;
      });
      if (speakConfirmation) {
        final spoken = reply.isNotEmpty
            ? reply
            : (decision == 'approved' ? 'Approved.' : 'Denied.');
        setState(() => _phase = _VoicePhase.speaking);
        await voice.speak(spoken);
        if (!_disposed && mounted && _autoLoop && _activeApprovalPrompt == null) {
          unawaited(_startListening());
        } else if (!_disposed && mounted) {
          unawaited(_setWakeLock(false));
          setState(() => _phase = _VoicePhase.idle);
        }
      }
    } catch (err) {
      if (mounted) {
        setState(() => _voiceError = 'Approval failed: $err');
      }
    } finally {
      if (mounted) setState(() => _resolvingApprovalId = null);
    }
  }

  Future<String?> _listenOnceForApproval(int epoch) async {
    final voice = ref.read(voiceServiceProvider);
    final completer = Completer<String?>();
    var latestWords = '';

    void finish(String? value) {
      if (!completer.isCompleted) completer.complete(value);
    }

    final ok = await voice.startListening(
      pauseFor: const Duration(seconds: 3),
      listenFor: const Duration(seconds: 10),
      onResult: (text, isFinal) {
        if (_disposed || epoch != _turnEpoch) {
          finish(null);
          return;
        }
        latestWords = text;
        if (mounted) setState(() => _transcript = text);
        if (isFinal) finish(parseVoiceApprovalDecision(text));
      },
      onError: (_) => finish(parseVoiceApprovalDecision(latestWords)),
      onStatus: (status) {
        if (status == 'notListening' || status == 'done') {
          finish(parseVoiceApprovalDecision(latestWords));
        }
      },
    );

    if (!ok) finish(null);

    final decision = await completer.future.timeout(
      const Duration(seconds: 12),
      onTimeout: () => parseVoiceApprovalDecision(latestWords),
    );
    await voice.cancelListening();
    return decision;
  }

  Future<void> _runVoiceApprovalPrompt(ApprovalItem item) async {
    if (_disposed || !mounted) return;
    if (_promptedApprovalIds.contains(item.id) || _activeApprovalPrompt != null) return;
    _promptedApprovalIds.add(item.id);
    final epoch = ++_turnEpoch;
    unawaited(_setWakeLock(true));
    final voice = ref.read(voiceServiceProvider);
    await Future.wait([
      voice.cancelListening(),
      voice.stopSpeaking(),
    ]);
    if (_disposed || !mounted || epoch != _turnEpoch) return;

    final readableTool = item.toolName.replaceAll('_', ' ');
    for (var attempt = 1; attempt <= 2; attempt++) {
      if (_disposed || !mounted || epoch != _turnEpoch) return;
      final prompt = attempt == 1
          ? 'Approval needed for ${item.displayAgent} to run $readableTool. '
              'Say go or yes to approve, or no go to deny.'
          : 'Repeating approval request for $readableTool. '
              'Say go to approve, or no go to deny.';

      setState(() {
        _activeApprovalPrompt = item;
        _approvalAttempt = attempt;
        _phase = _VoicePhase.speaking;
        _transcript = '';
        _hoveredReply = prompt;
        _statusHint = 'Approval ($attempt/2) · Say Go or No go';
        _voiceError = null;
      });

      await voice.speak(prompt);
      if (_disposed || !mounted || epoch != _turnEpoch) return;

      setState(() => _phase = _VoicePhase.listening);
      final decision = await _listenOnceForApproval(epoch);
      if (_disposed || !mounted || epoch != _turnEpoch) return;

      if (decision != null) {
        await _resolveVoiceApproval(item, decision, speakConfirmation: true);
        return;
      }
    }

    // No response after 2 attempts -> exit hands-free voice mode cleanly.
    if (_disposed || !mounted || epoch != _turnEpoch) return;
    setState(() {
      _activeApprovalPrompt = null;
      _approvalAttempt = 0;
      _phase = _VoicePhase.speaking;
      _statusHint = 'No response · voice mode stopped';
    });
    await voice.speak('No response. Leaving approval pending and stopping voice mode.');
    if (!_disposed && mounted) {
      await _stopVoice(clearCaptions: false);
    }
  }

  Color _statusColor(String status, AlbertoColors c) {
    switch (status) {
      case 'online':
        return c.statusOnline;
      case 'working':
        return c.statusWorking;
      case 'input_required':
      case 'approval':
        return c.statusApproval;
      default:
        return c.statusOffline;
    }
  }

  Future<void> _showAgentPicker(
    BuildContext context,
    List<AgentSummary> chattable,
    String activeAgentId,
  ) async {
    final c = context.albertoColors;
    await showModalBottomSheet<void>(
      context: context,
      useRootNavigator: true,
      builder: (sheetCtx) => SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(
            AlbertoSpacing.s3,
            0,
            AlbertoSpacing.s3,
            AlbertoSpacing.s3,
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Padding(
                padding: const EdgeInsets.only(left: 4, bottom: 8),
                child: Text(
                  'Active Agent',
                  style: TextStyle(
                    fontSize: 13,
                    fontWeight: FontWeight.w600,
                    color: c.textSecondary,
                  ),
                ),
              ),
              Flexible(
                child: ListView.separated(
                  shrinkWrap: true,
                  itemCount: chattable.length,
                  separatorBuilder: (_, __) => Divider(height: 1, color: c.borderSubtle),
                  itemBuilder: (_, idx) {
                    final agent = chattable[idx];
                    final selected = agent.id == activeAgentId;
                    return ListTile(
                      dense: true,
                      contentPadding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                      leading: Container(
                        width: 9,
                        height: 9,
                        decoration: BoxDecoration(
                          color: _statusColor(agent.status, c),
                          shape: BoxShape.circle,
                        ),
                      ),
                      title: Text(
                        agent.name,
                        style: TextStyle(
                          fontSize: 14,
                          fontWeight: selected ? FontWeight.w600 : FontWeight.w500,
                          color: selected ? c.accentPrimary : c.textPrimary,
                        ),
                      ),
                      subtitle: agent.summary.isNotEmpty
                          ? Text(
                              agent.summary,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                            )
                          : null,
                      trailing: Text(
                        agent.status == 'sleeping' ? 'zzz' : agent.status,
                        style: TextStyle(fontSize: 11, color: c.textSecondary),
                      ),
                      onTap: () {
                        ref.read(chatControllerProvider.notifier).selectAgent(agent.id);
                        Navigator.of(sheetCtx).pop();
                        _toast('Active agent: ${agent.name}');
                      },
                    );
                  },
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Future<void> _showOptionsSheet() async {
    final c = context.albertoColors;
    await showModalBottomSheet<void>(
      context: context,
      useRootNavigator: true,
      isScrollControlled: true,
      builder: (sheetCtx) => StatefulBuilder(
        builder: (sheetCtx, setSheetState) {
          final show3d = ref.watch(villageShow3dProvider);
          return SafeArea(
            top: false,
            child: ConstrainedBox(
              constraints: BoxConstraints(maxHeight: MediaQuery.sizeOf(sheetCtx).height * 0.78),
              child: SingleChildScrollView(
                padding: const EdgeInsets.fromLTRB(
                  AlbertoSpacing.s4,
                  0,
                  AlbertoSpacing.s4,
                  AlbertoSpacing.s3,
                ),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          'Voice & Village Options',
                          style: TextStyle(
                            fontSize: 14.5,
                            fontWeight: FontWeight.w600,
                            color: c.textPrimary,
                          ),
                        ),
                      ),
                      IconButton(
                        tooltip: 'Close',
                        padding: EdgeInsets.zero,
                        constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
                        icon: Icon(Icons.close_rounded, size: 19, color: c.textSecondary),
                        onPressed: () => Navigator.of(sheetCtx).pop(),
                      ),
                    ],
                  ),
                  const SizedBox(height: 4),
                  Divider(height: 1, color: c.borderSubtle),
                  if (show3d && _webError == null) ...[
                    const SizedBox(height: 10),
                    Text(
                      'CYBER CITY',
                      style: AlbertoTypography.mono(fontSize: 10.5, color: c.textSecondary),
                    ),
                    const SizedBox(height: 6),
                    SingleChildScrollView(
                      scrollDirection: Axis.horizontal,
                      child: Row(
                        children: [
                          ActionChip(
                            visualDensity: VisualDensity.compact,
                            avatar: Icon(_skyIcon(_skyMode), size: 14, color: c.accentPrimary),
                            label: Text(_skyLabel(_skyMode), style: const TextStyle(fontSize: 12)),
                            onPressed: () {
                              _cycleSkyMode();
                              setSheetState(() {});
                            },
                          ),
                          const SizedBox(width: 6),
                          ActionChip(
                            visualDensity: VisualDensity.compact,
                            avatar: Icon(Icons.movie_filter_outlined, size: 14, color: c.accentPrimary),
                            label: const Text('Movie', style: TextStyle(fontSize: 12)),
                            onPressed: () {
                              Navigator.of(sheetCtx).pop();
                              _setMovieMode(true);
                            },
                          ),
                          const SizedBox(width: 6),
                          ActionChip(
                            visualDensity: VisualDensity.compact,
                            avatar: Icon(Icons.explore_outlined, size: 14, color: c.textPrimary),
                            label: const Text('Zones', style: TextStyle(fontSize: 12)),
                            onPressed: () {
                              Navigator.of(sheetCtx).pop();
                              unawaited(_showZonesSheet());
                            },
                          ),
                          const SizedBox(width: 6),
                          ActionChip(
                            visualDensity: VisualDensity.compact,
                            avatar: Icon(Icons.tune_rounded, size: 14, color: c.textPrimary),
                            label: const Text('Scene', style: TextStyle(fontSize: 12)),
                            onPressed: () {
                              Navigator.of(sheetCtx).pop();
                              unawaited(_showSceneSheet());
                            },
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(height: 10),
                    Divider(height: 1, color: c.borderSubtle),
                  ],
                  SwitchListTile.adaptive(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    secondary: Icon(
                      Icons.loop_rounded,
                      size: 18,
                      color: _autoLoop ? c.statusOnline : c.textSecondary,
                    ),
                    title: const Text('Hands-free loop', style: TextStyle(fontSize: 13.5)),
                    subtitle: Text(
                      _autoLoop ? 'Automatically listen after each reply' : 'Single turn per tap',
                      style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                    ),
                    value: _autoLoop,
                    onChanged: (v) {
                      setState(() => _autoLoop = v);
                      setSheetState(() {});
                      _toast(v ? 'Hands-free loop: ON' : 'Single-turn voice mode');
                    },
                  ),
                  ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    leading: Icon(Icons.record_voice_over_outlined, size: 18, color: c.textPrimary),
                    title: const Text('Voice', style: TextStyle(fontSize: 13.5)),
                    subtitle: Text(
                      voiceDisplayLabel(
                        ref.watch(voiceIdProvider),
                        isHub: ref.watch(voiceEngineProvider) == 'hub',
                      ),
                      style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                    ),
                    trailing: Icon(Icons.chevron_right_rounded, size: 18, color: c.textSecondary),
                    onTap: () async {
                      Navigator.of(sheetCtx).pop();
                      await showVoicePickerSheet(context, ref);
                    },
                  ),
                  ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    leading: Icon(Icons.speed_rounded, size: 18, color: c.textPrimary),
                    title: const Text('Speech speed', style: TextStyle(fontSize: 13.5)),
                    trailing: OutlinedButton(
                      onPressed: () async {
                        await _cycleSpeechRate();
                        if (sheetCtx.mounted) setSheetState(() {});
                      },
                      child: Text(_rateSteps[_rateIndex].$2),
                    ),
                  ),
                  SwitchListTile.adaptive(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    secondary: Icon(
                      _muted ? Icons.volume_off_outlined : Icons.volume_up_outlined,
                      size: 18,
                      color: _muted ? c.statusDanger : c.textPrimary,
                    ),
                    title: const Text('Mute voice replies', style: TextStyle(fontSize: 13.5)),
                    value: _muted,
                    onChanged: (_) async {
                      await _toggleMute();
                      if (sheetCtx.mounted) setSheetState(() {});
                    },
                  ),
                  Divider(height: 1, color: c.borderSubtle),
                  if (show3d)
                    ListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      leading: Icon(Icons.refresh, size: 18, color: c.textPrimary),
                      title: const Text('Reload 3D Village', style: TextStyle(fontSize: 13.5)),
                      onTap: () {
                        Navigator.of(sheetCtx).pop();
                        _toast('Reloading 3D Village…');
                        _load3d();
                      },
                    ),
                  ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    leading: Icon(
                      show3d ? Icons.visibility_off_outlined : Icons.visibility_outlined,
                      size: 18,
                      color: c.textPrimary,
                    ),
                    title: Text(
                      show3d ? 'Pause 3D Village' : 'Resume 3D Village',
                      style: const TextStyle(fontSize: 13.5),
                    ),
                    onTap: () {
                      Navigator.of(sheetCtx).pop();
                      _toggle3d();
                    },
                  ),
                  ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    leading: Icon(Icons.sync, size: 18, color: c.textPrimary),
                    title: const Text('Sync missed messages', style: TextStyle(fontSize: 13.5)),
                    onTap: () {
                      Navigator.of(sheetCtx).pop();
                      _toast('Syncing missed messages…');
                      ref.read(chatControllerProvider.notifier).catchUpDelta();
                    },
                  ),
                  ],
                ),
              ),
            ),
          );
        },
      ),
    );
  }

  Widget _buildVillageCanvas(AlbertoColors c, bool show3d) {
    if (!show3d) {
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.location_city_outlined, size: 32, color: c.textSecondary),
            const SizedBox(height: 8),
            Text(
              '3D Village paused',
              style: TextStyle(fontSize: 13, color: c.textSecondary),
            ),
            const SizedBox(height: 10),
            OutlinedButton.icon(
              onPressed: _toggle3d,
              icon: const Icon(Icons.play_arrow_rounded, size: 17),
              label: const Text('Resume 3D'),
            ),
          ],
        ),
      );
    }
    if (_webError != null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                _webError!,
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 12.5, color: c.textSecondary),
              ),
              const SizedBox(height: 12),
              FilledButton.tonal(onPressed: _load3d, child: const Text('Retry')),
            ],
          ),
        ),
      );
    }
    return Stack(
      fit: StackFit.expand,
      children: [
        if (_controller != null) WebViewWidget(controller: _controller!),
        if (_loading3d)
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

  String get _voiceStatusText {
    if (_statusHint != null) return _statusHint!;
    return switch (_phase) {
      _VoicePhase.idle => '',
      _VoicePhase.listening => _transcript.isNotEmpty ? 'Listening · tap mic to send' : 'Listening…',
      _VoicePhase.thinking => 'Thinking · tap mic to cancel',
      _VoicePhase.speaking => _muted ? 'Captioning · tap mic to interrupt' : 'Speaking · tap mic to interrupt',
    };
  }

  void _showStatusGroupSheet(
    BuildContext context, {
    required String label,
    required Color dotColor,
    required List<AgentSummary> agents,
  }) {
    final c = context.albertoColors;
    final masterList = agents.where((a) => a.id == 'master' || a.role == 'master').toList();
    final minionList = agents.where((a) => a.isMinion).toList();
    final scoutList = agents.where((a) => a.isScout).toList();
    final botList = agents
        .where((a) => a.id != 'master' && a.role != 'master' && !a.isMinion && !a.isScout)
        .toList();
    final groups = <(String, List<AgentSummary>)>[
      if (masterList.isNotEmpty) ('Master', masterList),
      if (botList.isNotEmpty) ('Bots', botList),
      if (minionList.isNotEmpty) ('Minions', minionList),
      if (scoutList.isNotEmpty) ('Scouts', scoutList),
    ];
    showModalBottomSheet<void>(
      context: context,
      useRootNavigator: true,
      builder: (sheetCtx) => SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(
            AlbertoSpacing.s4,
            0,
            AlbertoSpacing.s4,
            AlbertoSpacing.s4,
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Container(
                    width: 8,
                    height: 8,
                    decoration: BoxDecoration(color: dotColor, shape: BoxShape.circle),
                  ),
                  const SizedBox(width: 8),
                  Text(
                    '${agents.length} $label',
                    style: TextStyle(
                      fontSize: 15,
                      fontWeight: FontWeight.w600,
                      color: c.textPrimary,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: AlbertoSpacing.s3),
              ConstrainedBox(
                constraints: BoxConstraints(
                  maxHeight: MediaQuery.sizeOf(sheetCtx).height * 0.45,
                ),
                child: ListView(
                  shrinkWrap: true,
                  children: [
                    for (final (groupLabel, groupAgents) in groups) ...[
                      Padding(
                        padding: const EdgeInsets.fromLTRB(4, 8, 4, 4),
                        child: Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            Text(
                              groupLabel.toUpperCase(),
                              style: AlbertoTypography.mono(
                                fontSize: 10.5,
                                color: c.textSecondary,
                              ),
                            ),
                            Text(
                              '${groupAgents.length}',
                              style: AlbertoTypography.mono(
                                fontSize: 10.5,
                                color: c.textSecondary,
                              ),
                            ),
                          ],
                        ),
                      ),
                      for (final a in groupAgents)
                        ListTile(
                          dense: true,
                          contentPadding: const EdgeInsets.symmetric(horizontal: 4),
                          leading: Container(
                            width: 8,
                            height: 8,
                            decoration: BoxDecoration(
                              color: _statusColor(a.status, c),
                              shape: BoxShape.circle,
                            ),
                          ),
                          title: Text(
                            a.name.isNotEmpty ? a.name : a.id,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              fontSize: 13.5,
                              fontWeight: FontWeight.w500,
                              color: c.textPrimary,
                            ),
                          ),
                          onTap: () {
                            Navigator.of(sheetCtx).pop();
                            _followAgentIn3d(a.id);
                            if (a.isChattable) {
                              ref.read(chatControllerProvider.notifier).selectAgent(a.id);
                            }
                            _toast('Following ${a.name.isNotEmpty ? a.name : a.id}');
                          },
                        ),
                    ],
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildStatusTelemetryStrip(
    BuildContext context,
    AlbertoColors c,
    List<AgentSummary> allAgents,
    Set<String> pendingAgentIds, {
    int unreadAttentionCount = 0,
    String maintenanceStatus = 'clean',
  }) {
    final online = <AgentSummary>[];
    final working = <AgentSummary>[];
    final sleeping = <AgentSummary>[];
    final offline = <AgentSummary>[];
    final hitl = <AgentSummary>[];
    for (final a in allAgents) {
      if (a.status == 'online') {
        online.add(a);
      } else if (a.status == 'working') {
        working.add(a);
      } else if (a.status == 'sleeping') {
        sleeping.add(a);
      } else {
        offline.add(a);
      }
      if (pendingAgentIds.contains(a.id)) hitl.add(a);
    }
    int byName(AgentSummary x, AgentSummary y) =>
        (x.name.isNotEmpty ? x.name : x.id).compareTo(y.name.isNotEmpty ? y.name : y.id);
    online.sort(byName);
    working.sort(byName);
    sleeping.sort(byName);
    offline.sort(byName);
    hitl.sort(byName);

    final chips = <(String label, Color dot, List<AgentSummary> list)>[
      ('online', c.statusOnline, online),
      if (working.isNotEmpty) ('office', c.statusWorking, working),
      if (hitl.isNotEmpty) ('HITL', c.statusApproval, hitl),
      if (sleeping.isNotEmpty) ('sleeping', c.statusOffline, sleeping),
      if (offline.isNotEmpty) ('offline', c.statusOffline, offline),
    ];

    return Align(
      alignment: Alignment.centerLeft,
      child: _FloatingPill(
        height: 26,
        child: SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          padding: const EdgeInsets.symmetric(horizontal: 6),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              for (var i = 0; i < chips.length; i++) ...[
                if (i > 0)
                  Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 3),
                    child: Text(
                      '·',
                      style: TextStyle(fontSize: 11, color: c.textSecondary),
                    ),
                  ),
                InkWell(
                  borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                  onTap: chips[i].$3.isEmpty
                      ? null
                      : () => _showStatusGroupSheet(
                            context,
                            label: chips[i].$1,
                            dotColor: chips[i].$2,
                            agents: chips[i].$3,
                          ),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 3),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Container(
                          width: 6,
                          height: 6,
                          decoration: BoxDecoration(
                            color: chips[i].$2,
                            shape: BoxShape.circle,
                          ),
                        ),
                        const SizedBox(width: 4),
                        Text(
                          '${chips[i].$3.length} ',
                          style: AlbertoTypography.mono(
                            fontSize: 11,
                            fontWeight: FontWeight.w600,
                            color: c.textPrimary,
                          ),
                        ),
                        Text(
                          chips[i].$1,
                          style: TextStyle(fontSize: 11, color: c.textSecondary),
                        ),
                      ],
                    ),
                  ),
                ),
              ],
              if (unreadAttentionCount > 0) ...[
                Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 3),
                  child: Text('·', style: TextStyle(fontSize: 11, color: c.textSecondary)),
                ),
                Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 3),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Container(
                        width: 6,
                        height: 6,
                        decoration: BoxDecoration(
                          color: c.statusDanger,
                          shape: BoxShape.circle,
                        ),
                      ),
                      const SizedBox(width: 4),
                      Text(
                        '$unreadAttentionCount ',
                        style: AlbertoTypography.mono(
                          fontSize: 11,
                          fontWeight: FontWeight.w600,
                          color: c.textPrimary,
                        ),
                      ),
                      Text('attn', style: TextStyle(fontSize: 11, color: c.textSecondary)),
                    ],
                  ),
                ),
              ],
              if (maintenanceStatus == 'error' || maintenanceStatus == 'drifted') ...[
                Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 3),
                  child: Text('·', style: TextStyle(fontSize: 11, color: c.textSecondary)),
                ),
                Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 3),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Container(
                        width: 6,
                        height: 6,
                        decoration: BoxDecoration(
                          color: maintenanceStatus == 'error'
                              ? c.statusDanger
                              : c.statusApproval,
                          shape: BoxShape.circle,
                        ),
                      ),
                      const SizedBox(width: 4),
                      Text(
                        maintenanceStatus == 'error' ? 'MCP err' : 'MCP drift',
                        style: TextStyle(fontSize: 11, color: c.textSecondary),
                      ),
                    ],
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final show3d = ref.watch(villageShow3dProvider);
    final chatExpanded = ref.watch(villageChatExpandedProvider);
    final session = ref.watch(sessionProvider);
    final chat = ref.watch(chatControllerProvider);
    final c = context.albertoColors;
    final activeTheme = Theme.of(context).brightness == Brightness.dark ? 'dark' : 'light';
    ref.listen<ThemeMode>(themeModeProvider, (_, __) {
      if (_controller != null && mounted) {
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (!mounted) return;
          final next = Theme.of(context).brightness == Brightness.dark ? 'dark' : 'light';
          unawaited(_controller!.runJavaScript("window.__albertoSetTheme?.('$next');").catchError((_) {}));
        });
      }
    });
    if (_controller != null && !_loading3d && _lastPushedTheme != activeTheme) {
      _lastPushedTheme = activeTheme;
      unawaited(_controller!.runJavaScript("window.__albertoSetTheme?.('$activeTheme');").catchError((_) {}));
    }

    // Auto-prompt spoken HITL confirmation when voice is active and a critical action pauses.
    ref.listen(sessionProvider, (prev, next) {
      if (_disposed || !mounted) return;
      if (next.currentUser?.isChild == true) return;
      if (_phase == _VoicePhase.idle || _phase == _VoicePhase.thinking) return;
      if (_activeApprovalPrompt != null) return;
      final unprompted = next.pendingApprovals
          .where((a) => !_promptedApprovalIds.contains(a.id))
          .firstOrNull;
      if (unprompted != null) {
        unawaited(_runVoiceApprovalPrompt(unprompted));
      }
    });

    final chattable = session.agents.where((a) => a.isChattable).toList()
      ..sort((a, b) {
        if (a.id == 'master') return -1;
        if (b.id == 'master') return 1;
        return a.name.compareTo(b.name);
      });
    final activeAgent = chattable.where((a) => a.id == chat.agentId).firstOrNull ??
        (chattable.isNotEmpty ? chattable.first : null);
    final agentName = activeAgent?.name ?? 'Butler Master';
    final agentStatus = activeAgent?.status ?? 'online';

    final isVoiceActive = _phase != _VoicePhase.idle;
    final voiceColor = switch (_phase) {
      _VoicePhase.listening => c.accentPrimary,
      _VoicePhase.thinking => c.statusWorking,
      _VoicePhase.speaking => c.statusOnline,
      _VoicePhase.idle => _statusColor(agentStatus, c),
    };

    final liveReply = (chat.streaming ||
                _phase == _VoicePhase.thinking ||
                _phase == _VoicePhase.speaking) &&
            chat.messages.isNotEmpty &&
            chat.messages.last.role == 'assistant' &&
            chat.messages.last.content.isNotEmpty
        ? chat.messages.last.content
        : _hoveredReply;

    final pendingApproval =
        session.currentUser?.isChild == true || session.pendingApprovals.isEmpty
            ? null
            : session.pendingApprovals.first;

    final showHoveredOverlay = !chatExpanded &&
        (isVoiceActive ||
            _transcript.isNotEmpty ||
            liveReply.isNotEmpty ||
            _voiceError != null ||
            _statusHint != null ||
            pendingApproval != null);

    return LayoutBuilder(
      builder: (context, constraints) {
        final maxH = constraints.maxHeight;
        final expandedListHeight = (maxH * 0.50).clamp(160.0, (maxH - 170.0).clamp(160.0, 520.0));

        return Container(
          color: c.bgCanvas,
          child: Stack(
            fit: StackFit.expand,
            children: [
              // Layer 1: Full-bleed 3D Cyber City canvas
              _buildVillageCanvas(c, show3d),

              // Dedicated full-screen Movie View: cinematic lower-third shot info + minimal audio overlay.
              if (_movieMode && show3d && _webError == null)
                Builder(
                  builder: (_) {
                    final isLandscape = constraints.maxWidth > constraints.maxHeight;
                    final hasVoiceCaption =
                        isVoiceActive || _transcript.isNotEmpty || liveReply.isNotEmpty;
                    final hasShotCaption = _movieShotTitle.isNotEmpty && !hasVoiceCaption;
                    final Widget? captionPill = hasShotCaption
                        ? AnimatedSwitcher(
                            duration: const Duration(milliseconds: 260),
                            child: _FloatingPill(
                              key: ValueKey('$_movieShotKind:$_movieShotTitle'),
                              child: Padding(
                                padding: EdgeInsets.symmetric(
                                  horizontal: isLandscape ? 10 : 14,
                                  vertical: isLandscape ? 5 : 8,
                                ),
                                child: Column(
                                  mainAxisSize: MainAxisSize.min,
                                  crossAxisAlignment: isLandscape
                                      ? CrossAxisAlignment.start
                                      : CrossAxisAlignment.center,
                                  children: [
                                    Row(
                                      mainAxisSize: MainAxisSize.min,
                                      children: [
                                        if (_movieShotKind == 'agent') ...[
                                          Container(
                                            width: isLandscape ? 6 : 7,
                                            height: isLandscape ? 6 : 7,
                                            decoration: BoxDecoration(
                                              color: c.statusOnline,
                                              shape: BoxShape.circle,
                                            ),
                                          ),
                                          const SizedBox(width: 6),
                                        ],
                                        Flexible(
                                          child: Text(
                                            _movieShotTitle,
                                            maxLines: 1,
                                            overflow: TextOverflow.ellipsis,
                                            style: TextStyle(
                                              fontSize: isLandscape ? 11.5 : 13,
                                              fontWeight: FontWeight.w600,
                                              color: c.textPrimary,
                                            ),
                                          ),
                                        ),
                                      ],
                                    ),
                                    if (_movieShotSubtitle.isNotEmpty) ...[
                                      const SizedBox(height: 1),
                                      Text(
                                        _movieShotSubtitle,
                                        maxLines: 1,
                                        overflow: TextOverflow.ellipsis,
                                        style: AlbertoTypography.mono(
                                          fontSize: isLandscape ? 9.5 : 10.5,
                                          color: c.textSecondary,
                                        ),
                                      ),
                                    ],
                                  ],
                                ),
                              ),
                            ),
                          )
                        : hasVoiceCaption
                            ? _FloatingPill(
                                child: Padding(
                                  padding: EdgeInsets.symmetric(
                                    horizontal: isLandscape ? 10 : 14,
                                    vertical: isLandscape ? 5 : 8,
                                  ),
                                  child: Column(
                                    mainAxisSize: MainAxisSize.min,
                                    crossAxisAlignment: isLandscape
                                        ? CrossAxisAlignment.start
                                        : CrossAxisAlignment.center,
                                    children: [
                                      if (_voiceStatusText.isNotEmpty)
                                        Text(
                                          _voiceStatusText,
                                          textAlign:
                                              isLandscape ? TextAlign.left : TextAlign.center,
                                          style: TextStyle(
                                            fontSize: isLandscape ? 10 : 11,
                                            fontWeight: FontWeight.w600,
                                            color: voiceColor,
                                          ),
                                        ),
                                      if (_transcript.isNotEmpty) ...[
                                        const SizedBox(height: 2),
                                        Text(
                                          '“$_transcript”',
                                          maxLines: isLandscape ? 1 : 2,
                                          overflow: TextOverflow.ellipsis,
                                          textAlign:
                                              isLandscape ? TextAlign.left : TextAlign.center,
                                          style: TextStyle(
                                            fontSize: isLandscape ? 11 : 12.5,
                                            fontWeight: FontWeight.w500,
                                            color: c.textPrimary,
                                          ),
                                        ),
                                      ],
                                      if (liveReply.isNotEmpty) ...[
                                        const SizedBox(height: 2),
                                        ConstrainedBox(
                                          constraints: BoxConstraints(
                                            maxHeight: isLandscape ? 44 : 80,
                                          ),
                                          child: SingleChildScrollView(
                                            reverse: true,
                                            child: Text(
                                              stripMarkdownForSpeech(liveReply),
                                              textAlign:
                                                  isLandscape ? TextAlign.left : TextAlign.center,
                                              style: TextStyle(
                                                fontSize: isLandscape ? 10.5 : 12,
                                                height: 1.3,
                                                color: c.textSecondary,
                                              ),
                                            ),
                                          ),
                                        ),
                                      ],
                                    ],
                                  ),
                                ),
                              )
                            : null;

                    final audioPill = _FloatingPill(
                      height: isLandscape ? 40 : 46,
                      child: Padding(
                        padding: EdgeInsets.symmetric(horizontal: isLandscape ? 6 : 8),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            InkWell(
                              borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                              onTap: _onVoiceButtonTap,
                              child: Container(
                                height: isLandscape ? 30 : 36,
                                padding: EdgeInsets.symmetric(horizontal: isLandscape ? 9 : 12),
                                decoration: BoxDecoration(
                                  color: isVoiceActive
                                      ? voiceColor.withValues(alpha: 0.20)
                                      : c.accentPrimary.withValues(alpha: 0.14),
                                  borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                                ),
                                child: Row(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    Icon(
                                          switch (_phase) {
                                            _VoicePhase.idle => Icons.mic_none_rounded,
                                            _VoicePhase.listening => Icons.mic_rounded,
                                            _VoicePhase.thinking => Icons.close_rounded,
                                            _VoicePhase.speaking => Icons.graphic_eq_rounded,
                                          },
                                          size: 18,
                                          color: isVoiceActive ? voiceColor : c.accentPrimary,
                                        ),
                                        const SizedBox(width: 6),
                                        Text(
                                          switch (_phase) {
                                            _VoicePhase.idle => 'Voice',
                                            _VoicePhase.listening => 'Listening',
                                            _VoicePhase.thinking => 'Cancel',
                                            _VoicePhase.speaking => 'Speaking',
                                          },
                                          style: TextStyle(
                                            fontSize: 12.5,
                                            fontWeight: FontWeight.w600,
                                            color: isVoiceActive ? voiceColor : c.accentPrimary,
                                          ),
                                        ),
                                      ],
                                    ),
                                  ),
                                ),
                                if (isVoiceActive) ...[
                                  const SizedBox(width: 4),
                                  IconButton(
                                    tooltip: 'Stop voice',
                                    padding: EdgeInsets.zero,
                                    constraints: const BoxConstraints(minWidth: 36, minHeight: 36),
                                    icon: Icon(Icons.stop_rounded, size: 19, color: c.statusDanger),
                                    onPressed: _stopVoice,
                                  ),
                                ],
                                Container(
                                  width: 1,
                                  height: 20,
                                  margin: const EdgeInsets.symmetric(horizontal: 6),
                                  color: c.borderSubtle,
                                ),
                                IconButton(
                                  tooltip: _muted ? 'Unmute voice' : 'Mute voice',
                                  padding: EdgeInsets.zero,
                                  constraints: const BoxConstraints(minWidth: 36, minHeight: 36),
                                  icon: Icon(
                                    _muted ? Icons.volume_off_outlined : Icons.volume_up_outlined,
                                    size: 18,
                                    color: _muted ? c.statusDanger : c.textPrimary,
                                  ),
                                  onPressed: _toggleMute,
                                ),
                                IconButton(
                                  tooltip: _soundEnabled
                                      ? 'Mute city ambient sound'
                                      : 'Enable city ambient sound',
                                  padding: EdgeInsets.zero,
                                  constraints: const BoxConstraints(minWidth: 36, minHeight: 36),
                                  icon: Icon(
                                    _soundEnabled ? Icons.surround_sound_rounded : Icons.music_off_outlined,
                                    size: 18,
                                    color: _soundEnabled ? c.accentPrimary : c.textSecondary,
                                  ),
                                  onPressed: () => _setSoundEnabled(!_soundEnabled),
                                ),
                                Container(
                                  width: 1,
                                  height: 20,
                                  margin: const EdgeInsets.symmetric(horizontal: 6),
                                  color: c.borderSubtle,
                                ),
                                IconButton(
                                  tooltip: 'Exit movie view',
                                  padding: EdgeInsets.zero,
                                  constraints: const BoxConstraints(minWidth: 36, minHeight: 36),
                                  icon: Icon(Icons.fullscreen_exit_rounded, size: 20, color: c.textPrimary),
                                  onPressed: () => _setMovieMode(false),
                                ),
                              ],
                            ),
                          ),
                        );

                    return Positioned(
                      left: 16,
                      right: 16,
                      bottom: isLandscape ? 12 : 24,
                      child: SafeArea(
                        top: false,
                        child: isLandscape
                            ? Row(
                                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                                crossAxisAlignment: CrossAxisAlignment.end,
                                children: [
                                  Flexible(
                                    child: captionPill ?? const SizedBox.shrink(),
                                  ),
                                  const SizedBox(width: 12),
                                  audioPill,
                                ],
                              )
                            : Column(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  if (captionPill != null)
                                    Padding(
                                      padding: const EdgeInsets.only(bottom: 10),
                                      child: captionPill,
                                    ),
                                  audioPill,
                                ],
                              ),
                      ),
                    );
                  },
                ),

              // Layer 2: Top Floating Voice & Navigation Bar
              if (!_movieMode)
                Positioned(
                top: 10,
                left: 12,
                right: 12,
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  crossAxisAlignment: CrossAxisAlignment.center,
                  children: [
                    Flexible(
                      child: _FloatingPill(
                        height: 36,
                        child: InkWell(
                          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
                          onTap: chattable.length > 1
                              ? () => _showAgentPicker(
                                    context,
                                    chattable,
                                    activeAgent?.id ?? chat.agentId,
                                  )
                              : null,
                          child: Padding(
                            padding: const EdgeInsets.symmetric(horizontal: 10),
                            child: Row(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                Container(
                                  width: 8,
                                  height: 8,
                                  decoration: BoxDecoration(
                                    color: voiceColor,
                                    shape: BoxShape.circle,
                                  ),
                                ),
                                const SizedBox(width: 8),
                                Flexible(
                                  child: Text(
                                    agentName,
                                    overflow: TextOverflow.ellipsis,
                                    style: TextStyle(
                                      fontSize: 13,
                                      fontWeight: FontWeight.w600,
                                      color: c.textPrimary,
                                    ),
                                  ),
                                ),
                                if (chattable.length > 1) ...[
                                  const SizedBox(width: 2),
                                  Icon(
                                    Icons.expand_more_rounded,
                                    size: 16,
                                    color: c.textSecondary,
                                  ),
                                ],
                              ],
                            ),
                          ),
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    _FloatingPill(
                      height: 36,
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          // Primary Hands-Free Voice Control
                          InkWell(
                            borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                            onTap: _onVoiceButtonTap,
                            child: Container(
                              height: 34,
                              padding: const EdgeInsets.symmetric(horizontal: 9),
                              alignment: Alignment.center,
                              decoration: BoxDecoration(
                                color: isVoiceActive
                                    ? voiceColor.withValues(alpha: 0.18)
                                    : Colors.transparent,
                                borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                              ),
                              child: Row(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  Icon(
                                    switch (_phase) {
                                      _VoicePhase.idle => Icons.mic_none_rounded,
                                      _VoicePhase.listening => Icons.mic_rounded,
                                      _VoicePhase.thinking => Icons.close_rounded,
                                      _VoicePhase.speaking => Icons.graphic_eq_rounded,
                                    },
                                    size: 17,
                                    color: isVoiceActive ? voiceColor : c.accentPrimary,
                                  ),
                                  if (isVoiceActive) ...[
                                    const SizedBox(width: 4),
                                    Text(
                                      switch (_phase) {
                                        _VoicePhase.listening => 'Live',
                                        _VoicePhase.thinking => 'Cancel',
                                        _VoicePhase.speaking => 'Speak',
                                        _VoicePhase.idle => '',
                                      },
                                      style: TextStyle(
                                        fontSize: 11.5,
                                        fontWeight: FontWeight.w600,
                                        color: voiceColor,
                                      ),
                                    ),
                                  ],
                                ],
                              ),
                            ),
                          ),
                          if (isVoiceActive) ...[
                            Container(width: 1, height: 16, color: c.borderSubtle),
                            IconButton(
                              tooltip: 'Stop hands-free voice',
                              padding: EdgeInsets.zero,
                              constraints: const BoxConstraints(minWidth: 32, minHeight: 34),
                              icon: Icon(Icons.stop_rounded, size: 17, color: c.statusDanger),
                              onPressed: () {
                                _stopVoice();
                                _toast('Hands-free voice stopped');
                              },
                            ),
                          ],
                          Container(width: 1, height: 16, color: c.borderSubtle),
                          // 3-level Thinking Mode toggle (Fast -> Butler -> Deep)
                          IconButton(
                            tooltip: switch (chat.thinkingMode) {
                              ThinkingMode.fast => 'Thinking: Fast (tap for Butler)',
                              ThinkingMode.butler => 'Thinking: Butler only (tap for Deep)',
                              ThinkingMode.deep => 'Thinking: Deep (tap for Fast)',
                            },
                            padding: EdgeInsets.zero,
                            constraints: const BoxConstraints(minWidth: 32, minHeight: 34),
                            icon: Icon(
                              switch (chat.thinkingMode) {
                                ThinkingMode.fast => Icons.bolt_rounded,
                                ThinkingMode.butler => Icons.psychology_outlined,
                                ThinkingMode.deep => Icons.psychology_rounded,
                              },
                              size: 17,
                              color: switch (chat.thinkingMode) {
                                ThinkingMode.fast => c.statusOnline,
                                ThinkingMode.butler => c.statusApproval,
                                ThinkingMode.deep => c.accentPrimary,
                              },
                            ),
                            onPressed: () {
                              ref.read(chatControllerProvider.notifier).cycleThinkingMode();
                              final mode = ref.read(chatControllerProvider).thinkingMode;
                              _toast(
                                switch (mode) {
                                  ThinkingMode.fast => 'Thinking: Fast (low latency)',
                                  ThinkingMode.butler => 'Thinking: Butler only',
                                  ThinkingMode.deep => 'Thinking: Deep (Butler + Bots)',
                                },
                              );
                            },
                          ),
                          Container(width: 1, height: 16, color: c.borderSubtle),
                          // Open Dedicated Chat Page
                          IconButton(
                            tooltip: 'Open full Chat',
                            padding: EdgeInsets.zero,
                            constraints: const BoxConstraints(minWidth: 34, minHeight: 34),
                            icon: Icon(
                              Icons.chat_bubble_outline_rounded,
                              size: 17,
                              color: c.textPrimary,
                            ),
                            onPressed: () async {
                              if (isVoiceActive) await _stopVoice(clearCaptions: false);
                              if (context.mounted) context.push('/chat');
                            },
                          ),
                          Container(width: 1, height: 16, color: c.borderSubtle),
                          // Voice & 3D Options Sheet (explicit Close button + drag handle)
                          IconButton(
                            tooltip: 'Voice & Village options',
                            padding: EdgeInsets.zero,
                            constraints: const BoxConstraints(minWidth: 32, minHeight: 34),
                            icon: Icon(
                              Icons.more_horiz_rounded,
                              size: 18,
                              color: c.textSecondary,
                            ),
                            onPressed: _showOptionsSheet,
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),

              // Layer 2.5: Top-anchored toast pill (never obscured by floating bottom chat bar)
              if (!_movieMode)
                Positioned(
                  top: 56,
                  left: 16,
                  right: 16,
                  child: IgnorePointer(
                    child: Center(
                      child: AnimatedSwitcher(
                        duration: const Duration(milliseconds: 180),
                        child: _topToast == null
                            ? const SizedBox.shrink()
                            : _FloatingPill(
                                key: ValueKey(_topToast),
                                child: Padding(
                                  padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                                  child: Text(
                                    _topToast!,
                                    textAlign: TextAlign.center,
                                    style: TextStyle(
                                      fontSize: 12,
                                      fontWeight: FontWeight.w500,
                                      color: c.textPrimary,
                                    ),
                                  ),
                                ),
                              ),
                      ),
                    ),
                  ),
                ),

              // Layer 3: Floating Hovered Response + Spoken HITL Card + Docked Floating Chat Window
              if (!_movieMode)
                Positioned(
                left: chatExpanded ? 0 : 12,
                right: chatExpanded ? 0 : 12,
                bottom: chatExpanded ? 0 : 12,
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    if (showHoveredOverlay) ...[
                      if (pendingApproval != null)
                        Padding(
                          padding: const EdgeInsets.only(bottom: 8),
                          child: _FloatingPill(
                            child: Padding(
                              padding: const EdgeInsets.all(10),
                              child: Column(
                                mainAxisSize: MainAxisSize.min,
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Row(
                                    children: [
                                      Icon(
                                        Icons.shield_outlined,
                                        size: 15,
                                        color: c.statusApproval,
                                      ),
                                      const SizedBox(width: 6),
                                      Expanded(
                                        child: Text(
                                          _approvalAttempt > 0
                                              ? 'Approval ($_approvalAttempt/2) · ${pendingApproval.toolName}'
                                              : 'Approval · ${pendingApproval.toolName}',
                                          overflow: TextOverflow.ellipsis,
                                          style: TextStyle(
                                            fontSize: 12,
                                            fontWeight: FontWeight.w600,
                                            color: c.textPrimary,
                                          ),
                                        ),
                                      ),
                                    ],
                                  ),
                                  const SizedBox(height: 8),
                                  Row(
                                    children: [
                                      Expanded(
                                        child: OutlinedButton(
                                          style: OutlinedButton.styleFrom(
                                            minimumSize: const Size(0, 30),
                                            side: BorderSide(
                                              color: c.statusDanger.withValues(alpha: 0.5),
                                            ),
                                            foregroundColor: c.statusDanger,
                                          ),
                                          onPressed: _resolvingApprovalId == pendingApproval.id
                                              ? null
                                              : () =>
                                                  _resolveVoiceApproval(pendingApproval, 'denied'),
                                          child: const Text('Deny', style: TextStyle(fontSize: 12)),
                                        ),
                                      ),
                                      const SizedBox(width: 8),
                                      Expanded(
                                        child: FilledButton(
                                          style: FilledButton.styleFrom(
                                            minimumSize: const Size(0, 30),
                                          ),
                                          onPressed: _resolvingApprovalId == pendingApproval.id
                                              ? null
                                              : () => _resolveVoiceApproval(
                                                    pendingApproval,
                                                    'approved',
                                                  ),
                                          child:
                                              const Text('Approve', style: TextStyle(fontSize: 12)),
                                        ),
                                      ),
                                    ],
                                  ),
                                ],
                              ),
                            ),
                          ),
                        ),
                      if (_voiceError != null)
                        Padding(
                          padding: const EdgeInsets.only(bottom: 8),
                          child: _FloatingPill(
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
                      if (isVoiceActive ||
                          _transcript.isNotEmpty ||
                          liveReply.isNotEmpty ||
                          _statusHint != null)
                        Padding(
                          padding: const EdgeInsets.only(bottom: 8),
                          child: _FloatingPill(
                            child: Padding(
                              padding: const EdgeInsets.fromLTRB(12, 8, 8, 9),
                              child: Column(
                                mainAxisSize: MainAxisSize.min,
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Row(
                                    children: [
                                      Icon(
                                        isVoiceActive
                                            ? Icons.graphic_eq_rounded
                                            : Icons.auto_awesome_outlined,
                                        size: 13,
                                        color: voiceColor,
                                      ),
                                      const SizedBox(width: 6),
                                      Expanded(
                                        child: Text(
                                          _voiceStatusText.isNotEmpty
                                              ? _voiceStatusText
                                              : agentName,
                                          overflow: TextOverflow.ellipsis,
                                          style: TextStyle(
                                            fontSize: 11,
                                            fontWeight: FontWeight.w600,
                                            color: voiceColor,
                                          ),
                                        ),
                                      ),
                                      if (!isVoiceActive)
                                        InkWell(
                                          borderRadius:
                                              BorderRadius.circular(AlbertoSpacing.radiusSm),
                                          onTap: () => setState(() {
                                            _transcript = '';
                                            _hoveredReply = '';
                                            _statusHint = null;
                                            _voiceError = null;
                                          }),
                                          child: Padding(
                                            padding: const EdgeInsets.all(2),
                                            child: Icon(
                                              Icons.close_rounded,
                                              size: 15,
                                              color: c.textSecondary,
                                            ),
                                          ),
                                        ),
                                    ],
                                  ),
                                  if (_transcript.isNotEmpty) ...[
                                    const SizedBox(height: 4),
                                    Text(
                                      '“$_transcript”',
                                      maxLines: 2,
                                      overflow: TextOverflow.ellipsis,
                                      style: TextStyle(
                                        fontSize: 12.5,
                                        fontWeight: FontWeight.w500,
                                        color: c.textPrimary,
                                      ),
                                    ),
                                  ],
                                  if (liveReply.isNotEmpty) ...[
                                    const SizedBox(height: 4),
                                    ConstrainedBox(
                                      constraints: const BoxConstraints(maxHeight: 110),
                                      child: SingleChildScrollView(
                                        reverse: true,
                                        child: Text(
                                          stripMarkdownForSpeech(liveReply),
                                          style: TextStyle(
                                            fontSize: 12.5,
                                            height: 1.4,
                                            color: c.textSecondary,
                                          ),
                                        ),
                                      ),
                                    ),
                                  ],
                                ],
                              ),
                            ),
                          ),
                        ),
                    ],
                    if (!chatExpanded && session.agents.isNotEmpty)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 8),
                        child: _buildStatusTelemetryStrip(
                          context,
                          c,
                          session.agents,
                          {for (final p in session.pendingApprovals) p.agentId},
                          unreadAttentionCount: session.unreadAttentionCount,
                          maintenanceStatus: session.maintenanceStatus,
                        ),
                      ),
                    ChatScreen(
                      embedded: true,
                      collapsed: !chatExpanded,
                      hideCollapsedPreview: showHoveredOverlay,
                      expandedHeight: expandedListHeight,
                      onRequestExpand: () {
                        if (isVoiceActive) unawaited(_stopVoice(clearCaptions: false));
                        ref.read(villageChatExpandedProvider.notifier).state = true;
                      },
                      onRequestCollapse: () {
                        ref.read(villageChatExpandedProvider.notifier).state = false;
                      },
                    ),
                  ],
                ),
              ),
            ],
          ),
        );
      },
    );
  }
}

class _FloatingPill extends StatelessWidget {
  const _FloatingPill({super.key, required this.child, this.height});

  final Widget child;
  final double? height;

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;
    return ClipRRect(
      borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
      child: BackdropFilter(
        filter: ImageFilter.blur(sigmaX: 12, sigmaY: 12),
        child: Container(
          height: height,
          decoration: BoxDecoration(
            color: c.bgSurface.withValues(alpha: 0.84),
            borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
            border: Border.all(color: c.borderSubtle, width: 1),
          ),
          child: child,
        ),
      ),
    );
  }
}

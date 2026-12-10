import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../../shared/widgets/segmented_control.dart';
import '../../shared/widgets/status_badge.dart';
import '../../shared/widgets/surface_card.dart';
import 'server_settings_card.dart';

class SettingsScreen extends ConsumerStatefulWidget {
  const SettingsScreen({super.key});

  @override
  ConsumerState<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends ConsumerState<SettingsScreen> {
  Map<String, dynamic> _pushStatus = const {};
  Map<String, dynamic> _audioStatus = const {};

  @override
  void initState() {
    super.initState();
    _loadMeta();
  }

  Future<void> _loadMeta() async {
    try {
      final api = ref.read(apiClientProvider);
      final results = await Future.wait([api.fetchPushStatus(), api.fetchAudioStatus()]);
      if (mounted) {
        setState(() {
          _pushStatus = results[0];
          _audioStatus = results[1];
        });
      }
    } catch (_) {}
  }

  Future<void> _confirmSignOut() async {
    final c = context.albertoColors;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Sign out?'),
        content: const Text(
          'This will revoke this device session on the Hub. You will need to sign in or scan a QR code again.',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: c.statusDanger),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Sign out'),
          ),
        ],
      ),
    );
    if (confirmed == true && mounted) {
      await ref.read(sessionProvider.notifier).logout();
    }
  }

  Widget _sectionLabel(String text, AlbertoColors c) {
    return Padding(
      padding: const EdgeInsets.only(left: 2, bottom: 6),
      child: Text(
        text.toUpperCase(),
        style: TextStyle(
          fontSize: 11,
          fontWeight: FontWeight.w600,
          letterSpacing: 0.7,
          color: c.textSecondary,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final themeMode = ref.watch(themeModeProvider);
    final voiceEngine = ref.watch(voiceEngineProvider);
    final c = context.albertoColors;
    final pushProvider = (_pushStatus['provider'] ?? 'none').toString();
    final pushEnabled = _pushStatus['enabled'] == true;
    final sttModel = (_audioStatus['stt_model'] ?? 'whisper').toString();
    final ttsModel = (_audioStatus['tts_model'] ?? 'kokoro').toString();

    return Container(
      color: c.bgCanvas,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(
          AlbertoSpacing.s3,
          AlbertoSpacing.s3,
          AlbertoSpacing.s3,
          AlbertoSpacing.s6,
        ),
        children: [
          _sectionLabel('Connection', c),
          const SurfaceCard(child: ServerSettingsCard()),
          const SizedBox(height: AlbertoSpacing.s4),
          _sectionLabel('Appearance', c),
          SurfaceCard(
            child: Column(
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
                      child: Icon(Icons.palette_outlined, size: 16, color: c.accentPrimary),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Text(
                            'Theme',
                            style: TextStyle(fontWeight: FontWeight.w600, fontSize: 14),
                          ),
                          Text(
                            'Follow device setting or choose Light / Dark',
                            style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: AlbertoSpacing.s3),
                AlbertoSegmentedControl<ThemeMode>(
                  value: themeMode,
                  onChanged: (v) => ref.read(themeModeProvider.notifier).setThemeMode(v),
                  options: const [
                    SegmentOption(
                      value: ThemeMode.system,
                      label: 'System',
                      icon: Icons.brightness_auto_outlined,
                    ),
                    SegmentOption(
                      value: ThemeMode.light,
                      label: 'Light',
                      icon: Icons.light_mode_outlined,
                    ),
                    SegmentOption(
                      value: ThemeMode.dark,
                      label: 'Dark',
                      icon: Icons.dark_mode_outlined,
                    ),
                  ],
                ),
              ],
            ),
          ),
          const SizedBox(height: AlbertoSpacing.s4),
          _sectionLabel('Hub Capabilities', c),
          SurfaceCard(
            padding: EdgeInsets.zero,
            child: Column(
              children: [
                Padding(
                  padding: const EdgeInsets.all(AlbertoSpacing.s3),
                  child: Row(
                    children: [
                      Container(
                        width: 28,
                        height: 28,
                        decoration: BoxDecoration(
                          color: (pushEnabled ? c.statusOnline : c.statusOffline)
                              .withValues(alpha: 0.14),
                          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                        ),
                        child: Icon(
                          Icons.notifications_outlined,
                          size: 16,
                          color: pushEnabled ? c.statusOnline : c.textSecondary,
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            const Text(
                              'Push Alerts',
                              style: TextStyle(fontWeight: FontWeight.w600, fontSize: 13.5),
                            ),
                            Text(
                              'ntfy / FCM delivery',
                              style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                            ),
                          ],
                        ),
                      ),
                      StatusBadge(
                        label: pushProvider,
                        tone: pushEnabled ? BadgeTone.online : BadgeTone.offline,
                      ),
                    ],
                  ),
                ),
                Divider(height: 1, color: c.borderSubtle),
                Padding(
                  padding: const EdgeInsets.all(AlbertoSpacing.s3),
                  child: Column(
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
                            child: Icon(Icons.mic_none_outlined, size: 16, color: c.accentPrimary),
                          ),
                          const SizedBox(width: 10),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                const Text(
                                  'Voice Engine',
                                  style: TextStyle(fontWeight: FontWeight.w600, fontSize: 13.5),
                                ),
                                Text(
                                  voiceEngine == 'device'
                                      ? 'On-device STT & TTS (instant)'
                                      : 'Hub STT & TTS ($sttModel · $ttsModel)',
                                  style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                                ),
                              ],
                            ),
                          ),
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                            decoration: BoxDecoration(
                              color: c.bgElevated,
                              borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                              border: Border.all(color: c.borderSubtle),
                            ),
                            child: Text(
                              '$sttModel · $ttsModel',
                              style: TextStyle(
                                fontFamily: 'monospace',
                                fontSize: 10.5,
                                color: c.textSecondary,
                              ),
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: AlbertoSpacing.s3),
                      AlbertoSegmentedControl<String>(
                        value: voiceEngine,
                        onChanged: (v) => ref.read(voiceEngineProvider.notifier).setEngine(v),
                        options: const [
                          SegmentOption(
                            value: 'device',
                            label: 'On-Device',
                            icon: Icons.smartphone_outlined,
                          ),
                          SegmentOption(
                            value: 'hub',
                            label: 'Hub (Whisper/Kokoro)',
                            icon: Icons.dns_outlined,
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: AlbertoSpacing.s4),
          _sectionLabel('Session', c),
          SizedBox(
            width: double.infinity,
            child: OutlinedButton.icon(
              style: OutlinedButton.styleFrom(
                padding: const EdgeInsets.symmetric(vertical: 12),
                side: BorderSide(color: c.statusDanger.withValues(alpha: 0.45)),
                foregroundColor: c.statusDanger,
              ),
              onPressed: _confirmSignOut,
              icon: const Icon(Icons.logout, size: 17),
              label: const Text('Sign Out & Revoke Device Session'),
            ),
          ),
          const SizedBox(height: AlbertoSpacing.s4),
          Center(
            child: Text(
              'Alberto v2 · Mobile Client',
              style: TextStyle(fontSize: 11, color: c.textSecondary),
            ),
          ),
        ],
      ),
    );
  }
}

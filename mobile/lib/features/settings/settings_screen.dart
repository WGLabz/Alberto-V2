import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../../shared/widgets/status_badge.dart';
import '../../shared/widgets/surface_card.dart';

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

  @override
  Widget build(BuildContext context) {
    final session = ref.watch(sessionProvider);
    final themeMode = ref.watch(themeModeProvider);
    final c = context.albertoColors;

    return ListView(
      padding: const EdgeInsets.all(AlbertoSpacing.s3),
      children: [
        SurfaceCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('Connected Hub', style: TextStyle(fontWeight: FontWeight.w600)),
              const SizedBox(height: 4),
              Text(session.baseUrl, style: TextStyle(fontSize: 12, color: c.textSecondary)),
            ],
          ),
        ),
        const SizedBox(height: AlbertoSpacing.s2),
        SurfaceCard(
          child: Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              const Text('Appearance', style: TextStyle(fontWeight: FontWeight.w600)),
              SegmentedButton<ThemeMode>(
                segments: const [
                  ButtonSegment(value: ThemeMode.dark, label: Text('Dark')),
                  ButtonSegment(value: ThemeMode.light, label: Text('Light')),
                ],
                selected: {themeMode},
                onSelectionChanged: (v) => ref.read(themeModeProvider.notifier).state = v.first,
              ),
            ],
          ),
        ),
        const SizedBox(height: AlbertoSpacing.s2),
        SurfaceCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  const Text('Push Alerts (ntfy / FCM)', style: TextStyle(fontWeight: FontWeight.w600)),
                  StatusBadge(
                    label: (_pushStatus['provider'] ?? 'none').toString(),
                    tone: _pushStatus['enabled'] == true ? BadgeTone.online : BadgeTone.offline,
                  ),
                ],
              ),
              const SizedBox(height: AlbertoSpacing.s2),
              Text(
                'STT: ${_audioStatus['stt_model'] ?? 'whisper'} · TTS: ${_audioStatus['tts_model'] ?? 'kokoro'}',
                style: TextStyle(fontSize: 12, color: c.textSecondary),
              ),
            ],
          ),
        ),
        const SizedBox(height: AlbertoSpacing.s4),
        OutlinedButton.icon(
          onPressed: () => ref.read(sessionProvider.notifier).logout(),
          icon: Icon(Icons.logout, size: 18, color: c.statusDanger),
          label: Text('Sign Out & Revoke Device Session', style: TextStyle(color: c.statusDanger)),
        ),
      ],
    );
  }
}

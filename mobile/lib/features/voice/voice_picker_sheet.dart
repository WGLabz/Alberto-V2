import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import 'voice_service.dart';

/// Returns a short readable label for the currently selected voice ID.
String voiceDisplayLabel(String voiceId, {required bool isHub}) {
  if (voiceId.isEmpty) return isHub ? 'Hub Default' : 'Device Default';
  if (isHub) {
    final match = kHubKokoroVoices.where((v) => v.id == voiceId).firstOrNull;
    if (match != null) return match.label;
  }
  return voiceId
      .replaceAll(RegExp(r'^en-[a-z]{2}-x-', caseSensitive: false), '')
      .replaceAll('-local', '')
      .replaceAll('-network', ' (HD)')
      .replaceAll('_', ' ');
}

/// Opens a clean bottom sheet listing selectable TTS voices with instant audio preview.
Future<void> showVoicePickerSheet(BuildContext context, WidgetRef ref) async {
  final c = context.albertoColors;
  final engine = ref.read(voiceEngineProvider);
  final isHub = engine == 'hub';
  final voiceSvc = ref.read(voiceServiceProvider);
  final voices = await voiceSvc.listAvailableVoices(isHub: isHub);
  if (!context.mounted) return;

  var selectedId = ref.read(voiceIdProvider);
  String? previewingId;

  await showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    builder: (sheetCtx) => StatefulBuilder(
      builder: (sheetCtx, setSheetState) => SafeArea(
        child: ConstrainedBox(
          constraints: BoxConstraints(
            maxHeight: MediaQuery.sizeOf(sheetCtx).height * 0.68,
          ),
          child: Padding(
            padding: const EdgeInsets.fromLTRB(
              AlbertoSpacing.s4,
              0,
              AlbertoSpacing.s4,
              AlbertoSpacing.s4,
            ),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        isHub ? 'Hub Voices (Kokoro)' : 'On-Device Voices',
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
                      onPressed: () {
                        unawaited(voiceSvc.stopSpeaking());
                        Navigator.of(sheetCtx).pop();
                      },
                    ),
                  ],
                ),
                const SizedBox(height: 6),
                Divider(height: 1, color: c.borderSubtle),
                Flexible(
                  child: ListView.separated(
                    shrinkWrap: true,
                    padding: const EdgeInsets.symmetric(vertical: 4),
                    itemCount: voices.length,
                    separatorBuilder: (_, __) => Divider(height: 1, color: c.borderSubtle),
                    itemBuilder: (_, idx) {
                      final opt = voices[idx];
                      final isSelected = opt.id == selectedId;
                      final isPreviewing = opt.id == previewingId;
                      return ListTile(
                        dense: true,
                        contentPadding: const EdgeInsets.symmetric(horizontal: 4, vertical: 2),
                        leading: Icon(
                          isSelected ? Icons.radio_button_checked : Icons.radio_button_off,
                          size: 18,
                          color: isSelected ? c.accentPrimary : c.textSecondary,
                        ),
                        title: Text(
                          opt.label,
                          style: TextStyle(
                            fontSize: 13.5,
                            fontWeight: isSelected ? FontWeight.w600 : FontWeight.w500,
                            color: isSelected ? c.accentPrimary : c.textPrimary,
                          ),
                        ),
                        subtitle: Text(
                          opt.subtitle,
                          style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                        ),
                        trailing: IconButton(
                          tooltip: 'Preview voice',
                          padding: EdgeInsets.zero,
                          constraints: const BoxConstraints(minWidth: 34, minHeight: 34),
                          icon: Icon(
                            isPreviewing ? Icons.stop_circle_outlined : Icons.play_circle_outline,
                            size: 20,
                            color: isPreviewing ? c.accentPrimary : c.textSecondary,
                          ),
                          onPressed: () async {
                            if (isPreviewing) {
                              await voiceSvc.stopSpeaking();
                              if (sheetCtx.mounted) setSheetState(() => previewingId = null);
                              return;
                            }
                            setSheetState(() {
                              selectedId = opt.id;
                              previewingId = opt.id;
                            });
                            await ref.read(voiceLocaleProvider.notifier).setLocale(opt.locale);
                            await ref.read(voiceIdProvider.notifier).setVoiceId(opt.id);
                            await voiceSvc.setVoice(opt.id, locale: opt.locale);
                            await voiceSvc.speak(
                              "Hello, I'm Alberto. How can I help you today?",
                              onComplete: () {
                                if (sheetCtx.mounted && previewingId == opt.id) {
                                  setSheetState(() => previewingId = null);
                                }
                              },
                            );
                          },
                        ),
                        onTap: () async {
                          setSheetState(() => selectedId = opt.id);
                          await ref.read(voiceLocaleProvider.notifier).setLocale(opt.locale);
                          await ref.read(voiceIdProvider.notifier).setVoiceId(opt.id);
                          await voiceSvc.setVoice(opt.id, locale: opt.locale);
                          if (context.mounted) {
                            ScaffoldMessenger.of(context)
                              ..clearSnackBars()
                              ..showSnackBar(
                                SnackBar(
                                  content: Text('Voice set to ${opt.label}'),
                                  duration: const Duration(milliseconds: 1400),
                                ),
                              );
                          }
                        },
                      );
                    },
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    ),
  );
  unawaited(voiceSvc.stopSpeaking());
}

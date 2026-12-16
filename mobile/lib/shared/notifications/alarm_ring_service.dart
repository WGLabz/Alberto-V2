import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_tts/flutter_tts.dart';

/// Active ringing alarm/timer state exposed to the global in-app overlay.
class ActiveAlarmRing {
  const ActiveAlarmRing({
    required this.title,
    required this.spokenText,
    this.kind = 'alarm',
  });

  final String title;
  final String spokenText;
  final String kind;
}

/// Speaks an alarm/timer message repeatedly via on-device TTS after the ring
/// until the user explicitly dismisses/cancels it.
class AlarmRingService extends ChangeNotifier {
  AlarmRingService({Future<void> Function(String text)? speakFn})
      : _speakOverride = speakFn;

  final Future<void> Function(String text)? _speakOverride;
  FlutterTts? _tts;
  bool _ttsReady = false;
  ActiveAlarmRing? _active;
  bool _looping = false;
  int _generation = 0;

  ActiveAlarmRing? get active => _active;
  bool get isRinging => _active != null;

  Future<void> _ensureTts() async {
    if (_speakOverride != null || _ttsReady || kIsWeb) return;
    try {
      final tts = FlutterTts();
      await tts.awaitSpeakCompletion(true);
      await tts.setSpeechRate(0.48);
      await tts.setVolume(1.0);
      _tts = tts;
      _ttsReady = true;
    } catch (_) {
      // Safe no-op in headless widget tests.
    }
  }

  /// Start speaking [spokenText] in a loop after [initialDelay] until [stop] is called.
  Future<void> startRinging({
    required String title,
    required String spokenText,
    String kind = 'alarm',
    Duration initialDelay = const Duration(milliseconds: 1200),
    Duration repeatPause = const Duration(milliseconds: 2400),
  }) async {
    final cleanText = spokenText.trim().isNotEmpty ? spokenText.trim() : title.trim();
    if (cleanText.isEmpty) return;

    _generation += 1;
    final myGen = _generation;
    _active = ActiveAlarmRing(title: title, spokenText: cleanText, kind: kind);
    _looping = true;
    notifyListeners();

    await _ensureTts();
    unawaited(_runLoop(myGen, cleanText, initialDelay, repeatPause));
  }

  Future<void> _runLoop(
    int gen,
    String text,
    Duration initialDelay,
    Duration repeatPause,
  ) async {
    if (initialDelay > Duration.zero) {
      await Future<void>.delayed(initialDelay);
    }
    while (_looping && gen == _generation) {
      try {
        if (_speakOverride != null) {
          await _speakOverride(text);
        } else if (_tts != null) {
          await _tts!.speak(text);
        }
      } catch (_) {}
      if (!_looping || gen != _generation) break;
      await Future<void>.delayed(repeatPause);
    }
  }

  /// Immediately cancel the ringing TTS loop and hide the overlay.
  Future<void> stop() async {
    _generation += 1;
    _looping = false;
    final hadActive = _active != null;
    _active = null;
    if (hadActive) {
      notifyListeners();
    }
    try {
      await _tts?.stop();
    } catch (_) {}
  }

  @override
  void dispose() {
    _looping = false;
    _generation += 1;
    unawaited(_tts?.stop());
    super.dispose();
  }
}

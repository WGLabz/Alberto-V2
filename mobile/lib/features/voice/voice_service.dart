import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'package:speech_to_text/speech_to_text.dart';

/// Strips Markdown formatting so TTS reads natural prose instead of punctuation/code fences.
String stripMarkdownForSpeech(String raw) {
  var text = raw;
  // Remove fenced code blocks (keep a brief spoken cue).
  text = text.replaceAll(RegExp(r'```[\s\S]*?```'), ' code block ');
  // Inline code backticks.
  text = text.replaceAll('`', '');
  // Markdown links [label](url) -> label.
  text = text.replaceAllMapped(RegExp(r'\[([^\]]+)\]\([^\)]+\)'), (m) => m.group(1) ?? '');
  // Headings, bold, italic, strikethrough, blockquotes, list markers.
  text = text.replaceAll(RegExp(r'^\s{0,3}(#{1,6}\s+|>\s+|[-*+]\s+)', multiLine: true), '');
  text = text.replaceAll(RegExp(r'[*_~]{1,3}'), '');
  // Collapse excessive whitespace.
  text = text.replaceAll(RegExp(r'\s+'), ' ').trim();
  return text;
}

/// On-device Speech-to-Text + Text-to-Speech controller with normalized mic level feedback.
class VoiceService {
  VoiceService()
      : _stt = SpeechToText(),
        _tts = FlutterTts();

  final SpeechToText _stt;
  final FlutterTts _tts;

  bool _sttInitialized = false;
  bool _ttsInitialized = false;
  bool _speaking = false;
  int _listenGen = 0;

  // Dynamic callbacks so every new startListening() session receives its own events
  // (SpeechToText.initialize only binds its callbacks once per app lifetime).
  void Function(String)? _activeOnError;
  void Function(String)? _activeOnStatus;

  bool get isListening => _stt.isListening;
  bool get isSpeaking => _speaking;

  Future<bool> _ensureSttReady() async {
    if (_sttInitialized) return true;
    try {
      _sttInitialized = await _stt.initialize(
        onError: (e) => _activeOnError?.call(e.errorMsg),
        onStatus: (s) => _activeOnStatus?.call(s),
      );
      return _sttInitialized;
    } catch (e) {
      _activeOnError?.call(e.toString());
      return false;
    }
  }

  Future<void> _ensureTtsReady() async {
    if (_ttsInitialized) return;
    _ttsInitialized = true;
    try {
      await _tts.setLanguage('en-US');
      await _tts.setSpeechRate(0.5);
      await _tts.setPitch(1.0);
      await _tts.awaitSpeakCompletion(true);
    } catch (e) {
      debugPrint('VoiceService TTS init warning: $e');
    }
  }

  /// Starts on-device speech recognition and emits partial/final transcripts + 0..1 mic level.
  Future<bool> startListening({
    required void Function(String text, bool isFinal) onResult,
    void Function(double level)? onSoundLevel,
    void Function(String error)? onError,
    void Function(String status)? onStatus,
    Duration pauseFor = const Duration(seconds: 3),
    Duration listenFor = const Duration(seconds: 45),
  }) async {
    final gen = ++_listenGen;
    final wasSpeaking = _speaking;
    await stopSpeaking();

    // Always clear any lingering Android SpeechRecognizer session before starting a new one.
    if (_sttInitialized) {
      try {
        await _stt.cancel();
      } catch (_) {}
    }

    // Give Android audio routing a brief beat to release TTS / previous recognizer focus.
    await Future<void>.delayed(Duration(milliseconds: wasSpeaking ? 300 : 120));
    if (gen != _listenGen) return false;

    _activeOnError = (err) {
      if (gen == _listenGen) onError?.call(err);
    };
    _activeOnStatus = (status) {
      if (gen == _listenGen) onStatus?.call(status);
    };

    final ok = await _ensureSttReady();
    if (!ok || gen != _listenGen) return false;

    try {
      await _stt.listen(
        onResult: (res) {
          if (gen == _listenGen) onResult(res.recognizedWords, res.finalResult);
        },
        onSoundLevelChange: (db) {
          if (gen != _listenGen) return;
          // Android/iOS sound level typically ranges ~ -2..10 dB; normalize smoothly to 0..1.
          final norm = ((db + 2.0) / 12.0).clamp(0.0, 1.0);
          onSoundLevel?.call(norm);
        },
        pauseFor: pauseFor,
        listenFor: listenFor,
        listenOptions: SpeechListenOptions(
          partialResults: true,
          cancelOnError: true,
          listenMode: ListenMode.dictation,
        ),
      );
      return true;
    } catch (e) {
      if (gen == _listenGen) onError?.call(e.toString());
      return false;
    }
  }

  Future<void> stopListening() async {
    _listenGen++;
    _activeOnError = null;
    _activeOnStatus = null;
    if (_sttInitialized) {
      try {
        await _stt.stop();
      } catch (_) {}
    }
  }

  Future<void> cancelListening() async {
    _listenGen++;
    _activeOnError = null;
    _activeOnStatus = null;
    if (_sttInitialized) {
      try {
        await _stt.cancel();
      } catch (_) {}
    }
  }

  final List<String> _speechQueue = [];
  Future<void>? _drainFuture;
  int _speechGen = 0;

  /// Enqueues a streaming sentence chunk for immediate sequential TTS playback.
  void enqueueSpeech(String markdownChunk) {
    final clean = stripMarkdownForSpeech(markdownChunk);
    if (clean.isEmpty) return;
    _speechQueue.add(clean);
    _drainFuture ??= _drainSpeechQueue(_speechGen);
  }

  Future<void> _drainSpeechQueue(int gen) async {
    await _ensureTtsReady();
    _speaking = true;
    try {
      while (_speechQueue.isNotEmpty && gen == _speechGen) {
        final next = _speechQueue.removeAt(0);
        try {
          await _tts.speak(next);
        } catch (e) {
          debugPrint('VoiceService queued TTS error: $e');
        }
      }
    } finally {
      if (gen == _speechGen) {
        _speaking = false;
        _drainFuture = null;
      }
    }
  }

  /// Waits until all queued streaming speech chunks finish playing (or are stopped).
  Future<void> waitUntilSpeechDone() async {
    while (_drainFuture != null) {
      await _drainFuture;
    }
  }

  /// Speaks [markdownText] using on-device TTS and resolves when playback completes or is stopped.
  Future<void> speak(String markdownText, {VoidCallback? onComplete}) async {
    final clean = stripMarkdownForSpeech(markdownText);
    if (clean.isEmpty) {
      onComplete?.call();
      return;
    }
    await _ensureTtsReady();
    await stopSpeaking();
    _speaking = true;
    try {
      await _tts.speak(clean);
    } catch (e) {
      debugPrint('VoiceService TTS speak error: $e');
    } finally {
      _speaking = false;
      onComplete?.call();
    }
  }

  Future<void> stopSpeaking() async {
    _speechGen++;
    _speechQueue.clear();
    _drainFuture = null;
    if (_speaking) {
      _speaking = false;
      try {
        await _tts.stop();
      } catch (_) {}
    }
  }

  Future<void> dispose() async {
    await cancelListening();
    await stopSpeaking();
  }
}

final voiceServiceProvider = Provider<VoiceService>((ref) {
  final svc = VoiceService();
  ref.onDispose(() {
    unawaited(svc.dispose());
  });
  return svc;
});

import 'dart:async';

import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'package:speech_to_text/speech_to_text.dart';

import '../../api/api_client.dart';
import '../../shared/providers/session_provider.dart';

/// Strips Markdown formatting so TTS reads natural prose instead of punctuation/code fences.
String stripMarkdownForSpeech(String raw) {
  var text = raw;
  // Remove fenced code blocks (keep a brief spoken cue).
  text = text.replaceAll(RegExp(r'```[\s\S]*?```'), ' code block ');
  // Remove Markdown table divider rows (e.g. | --- | --- |).
  text = text.replaceAll(RegExp(r'^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*$', multiLine: true), ' ');
  // Replace table pipes with brief natural pauses (dropping outer border pipes).
  text = text.replaceAll(RegExp(r'^\s*\|\s*|\s*\|\s*$', multiLine: true), '');
  text = text.replaceAll('|', ', ');
  // Inline code backticks.
  text = text.replaceAll('`', '');
  // Markdown links [label](url) -> label.
  text = text.replaceAllMapped(RegExp(r'\[([^\]]+)\]\([^\)]+\)'), (m) => m.group(1) ?? '');
  // Bare URLs -> "link" so TTS doesn't spell out raw query strings.
  text = text.replaceAll(RegExp(r'https?://\S+'), 'link');
  // Strip noisy ISO timestamps down to natural date/time when speaking.
  text = text.replaceAllMapped(
    RegExp(r'\b(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(?::\d{2}(?:\.\d+)?)?Z?\b'),
    (m) => '${m.group(1)} at ${m.group(2)}',
  );
  // Headings, bold, italic, strikethrough, blockquotes, list markers.
  text = text.replaceAll(RegExp(r'^\s{0,3}(#{1,6}\s+|>\s+|[-*+]\s+)', multiLine: true), '');
  text = text.replaceAll(RegExp(r'[*_~]{1,3}'), '');
  // Collapse excessive punctuation/whitespace from stripped tables or symbols.
  text = text.replaceAll(RegExp(r'(?:,\s*){2,}'), ', ');
  text = text.replaceAll(RegExp(r'\s+'), ' ').trim();
  return text;
}

/// Parses spoken HITL approval responses into `'approved'`, `'denied'`, or `null` if unclear.
/// Checks deny phrases first so `"no go"` never matches `"go"`.
String? parseVoiceApprovalDecision(String raw) {
  final normalized = raw
      .toLowerCase()
      .replaceAll(RegExp(r"[^a-z0-9'\s]"), ' ')
      .replaceAll(RegExp(r'\s+'), ' ')
      .trim();
  if (normalized.isEmpty) return null;

  const denyPhrases = [
    'no go',
    'nogo',
    'do not',
    "don't",
    'deny',
    'denied',
    'cancel',
    'reject',
    'abort',
    'stop',
    'nope',
    'nah',
    'no',
  ];
  for (final phrase in denyPhrases) {
    if (normalized == phrase ||
        normalized.startsWith('$phrase ') ||
        normalized.endsWith(' $phrase') ||
        normalized.contains(' $phrase ')) {
      return 'denied';
    }
  }

  const approvePhrases = [
    'go ahead',
    'approve',
    'approved',
    'confirm',
    'proceed',
    'do it',
    'yes',
    'yeah',
    'yep',
    'okay',
    'ok',
    'sure',
    'go',
  ];
  for (final phrase in approvePhrases) {
    if (normalized == phrase ||
        normalized.startsWith('$phrase ') ||
        normalized.endsWith(' $phrase') ||
        normalized.contains(' $phrase ')) {
      return 'approved';
    }
  }

  return null;
}

/// Selectable TTS voice metadata (Hub Kokoro preset or on-device OS voice).
class VoiceOption {
  const VoiceOption({
    required this.id,
    required this.label,
    required this.subtitle,
    this.locale = 'en-US',
  });

  final String id;
  final String label;
  final String subtitle;
  final String locale;
}

/// Curated Kokoro Hub TTS voices supported by `/api/v1/audio/speech`.
const List<VoiceOption> kHubKokoroVoices = [
  VoiceOption(id: '', label: 'Hub Default', subtitle: 'Server configured voice'),
  VoiceOption(id: 'af_heart', label: 'Heart', subtitle: 'Warm · American Female'),
  VoiceOption(id: 'af_bella', label: 'Bella', subtitle: 'Clear · American Female'),
  VoiceOption(id: 'af_nicole', label: 'Nicole', subtitle: 'Soft · American Female'),
  VoiceOption(id: 'af_sky', label: 'Sky', subtitle: 'Bright · American Female'),
  VoiceOption(id: 'am_adam', label: 'Adam', subtitle: 'Calm · American Male'),
  VoiceOption(id: 'am_michael', label: 'Michael', subtitle: 'Natural · American Male'),
  VoiceOption(id: 'bf_emma', label: 'Emma', subtitle: 'Crisp · British Female', locale: 'en-GB'),
  VoiceOption(id: 'bm_george', label: 'George', subtitle: 'Butler · British Male', locale: 'en-GB'),
];

/// On-device Speech-to-Text + Text-to-Speech controller with optional Hub TTS (Kokoro)
/// streaming playback, multi-voice selection, and automatic on-device fallback.
class VoiceService {
  VoiceService({AlbertoApiClient? api})
      : _stt = SpeechToText(),
        _tts = FlutterTts(),
        _player = AudioPlayer(),
        _api = api;

  final SpeechToText _stt;
  final FlutterTts _tts;
  final AudioPlayer _player;
  AlbertoApiClient? _api;
  bool _useHubTts = false;
  String _voiceId = '';
  String _voiceLocale = 'en-US';
  String _hubTtsFormat = 'mp3';
  String _hubTtsModel = '';
  String _hubDefaultVoice = '';
  bool _hubConfigLoaded = false;

  void configureHubTts({AlbertoApiClient? api, required bool enabled}) {
    if (api != null && !identical(api, _api)) {
      _api = api;
      _hubConfigLoaded = false;
    }
    _useHubTts = enabled;
    if (enabled && _api != null && !_hubConfigLoaded) {
      unawaited(refreshHubAudioConfig());
    }
  }

  /// Auto-detects server-configured TTS model, default voice, and format from `/api/v1/audio/status`.
  void applyServerAudioStatus(Map<String, dynamic> status) {
    final fmt = (status['tts_format'] ?? '').toString().trim().toLowerCase();
    if (fmt == 'mp3' || fmt == 'wav' || fmt == 'opus' || fmt == 'aac') {
      _hubTtsFormat = fmt;
    }
    _hubTtsModel = (status['tts_model'] ?? '').toString().trim();
    _hubDefaultVoice = (status['tts_voice'] ?? '').toString().trim();
    _hubConfigLoaded = true;
  }

  Future<Map<String, dynamic>?> refreshHubAudioConfig() async {
    final api = _api;
    if (api == null) return null;
    try {
      final status = await api.fetchAudioStatus();
      applyServerAudioStatus(status);
      return status;
    } catch (e) {
      debugPrint('VoiceService audio status auto-detect warning: $e');
      return null;
    }
  }

  static String _mimeForAudioFormat(String format) {
    switch (format) {
      case 'wav':
        return 'audio/wav';
      case 'opus':
        return 'audio/opus';
      case 'aac':
        return 'audio/aac';
      default:
        return 'audio/mpeg';
    }
  }

  bool get useHubTts => _useHubTts;
  String get voiceId => _voiceId;
  String get hubTtsFormat => _hubTtsFormat;
  String get hubTtsModel => _hubTtsModel;
  String get hubDefaultVoice => _hubDefaultVoice;

  Future<void> setVoice(String voiceId, {String? locale}) async {
    _voiceId = voiceId;
    _voiceLocale = (locale != null && locale.isNotEmpty) ? locale : 'en-US';
    if (!_useHubTts && _ttsInitialized) {
      try {
        if (voiceId.isNotEmpty) {
          await _tts.setVoice({'name': voiceId, 'locale': _voiceLocale});
        } else {
          await _tts.setLanguage('en-US');
        }
      } catch (e) {
        debugPrint('VoiceService setVoice warning: $e');
      }
    }
  }

  /// Returns selectable voices for the active engine (Kokoro presets for Hub; OS voices for device).
  Future<List<VoiceOption>> listAvailableVoices({required bool isHub}) async {
    if (isHub) return kHubKokoroVoices;
    final options = <VoiceOption>[
      const VoiceOption(id: '', label: 'Device Default', subtitle: 'System TTS voice'),
    ];
    try {
      final raw = await _tts.getVoices;
      if (raw is List) {
        final seen = <String>{};
        for (final item in raw) {
          if (item is! Map) continue;
          final name = (item['name'] ?? '').toString().trim();
          final locale = (item['locale'] ?? '').toString().trim();
          if (name.isEmpty || !locale.toLowerCase().startsWith('en')) continue;
          if (!seen.add(name)) continue;
          final pretty = name
              .replaceAll(RegExp(r'^en-[a-z]{2}-x-', caseSensitive: false), '')
              .replaceAll('-local', '')
              .replaceAll('-network', ' (HD)')
              .replaceAll('_', ' ');
          options.add(
            VoiceOption(
              id: name,
              label: pretty.isNotEmpty ? pretty : name,
              subtitle: locale,
              locale: locale,
            ),
          );
          if (options.length >= 16) break;
        }
      }
    } catch (e) {
      debugPrint('VoiceService getVoices warning: $e');
    }
    return options;
  }

  bool _sttInitialized = false;
  bool _ttsInitialized = false;
  bool _speaking = false;
  bool _muted = false;
  double _speechRate = 0.54;
  int _listenGen = 0;
  DateTime? _lastSpeechEndedAt;

  /// Returns true when the platform STT error simply indicates silence / end-of-speech timeout.
  static bool isSilenceTimeoutError(String err) {
    final lower = err.toLowerCase();
    return lower.contains('no_match') ||
        lower.contains('timeout') ||
        lower.contains('error_client') && lower.contains('empty');
  }

  /// Returns true when Android SpeechRecognizer is briefly busy tearing down a prior session.
  static bool isRecognizerBusyError(String err) {
    final lower = err.toLowerCase();
    return lower.contains('recognizer_busy') || lower.contains('error_busy');
  }

  // Dynamic callbacks so every new startListening() session receives its own events
  // (SpeechToText.initialize only binds its callbacks once per app lifetime).
  void Function(String)? _activeOnError;
  void Function(String)? _activeOnStatus;

  bool get isListening => _stt.isListening;
  bool get isSpeaking => _speaking;
  bool get isMuted => _muted;
  double get speechRate => _speechRate;

  Future<void> setSpeechRate(double rate) async {
    _speechRate = rate.clamp(0.35, 0.80);
    if (_ttsInitialized) {
      try {
        await _tts.setSpeechRate(_speechRate);
      } catch (_) {}
    }
  }

  Future<void> setMuted(bool muted) async {
    _muted = muted;
    if (muted) {
      await stopSpeaking();
    }
  }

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
    try {
      _tts.setErrorHandler((msg) {
        debugPrint('VoiceService TTS error: $msg');
      });
      await _tts.setLanguage(_voiceLocale);
      await _tts.setVolume(1.0);
      await _tts.setSpeechRate(_speechRate);
      await _tts.setPitch(1.0);
      if (_voiceId.isNotEmpty && !_useHubTts) {
        try {
          await _tts.setVoice({'name': _voiceId, 'locale': _voiceLocale});
        } catch (e) {
          debugPrint('VoiceService TTS setVoice warning: $e');
        }
      }
      await _tts.awaitSpeakCompletion(true);
      _ttsInitialized = true;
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
    final wasSpeaking = _speaking ||
        (_lastSpeechEndedAt != null &&
            DateTime.now().difference(_lastSpeechEndedAt!) < const Duration(milliseconds: 500));
    await stopSpeaking();

    // Clear callbacks before cancelling any lingering Android SpeechRecognizer session
    // so stale `notListening`/`done` events from the previous session cannot cancel the new one.
    _activeOnError = null;
    _activeOnStatus = null;
    if (_sttInitialized) {
      try {
        await _stt.cancel();
      } catch (_) {}
    }

    // Give Android audio routing time to release TTS / previous recognizer focus.
    await Future<void>.delayed(Duration(milliseconds: wasSpeaking ? 300 : 150));
    if (gen != _listenGen) return false;

    final ok = await _ensureSttReady();
    if (!ok || gen != _listenGen) return false;

    var sawListeningStatus = false;
    final listenStartedAt = DateTime.now();

    _activeOnError = (err) {
      debugPrint('VoiceService STT error: $err');
      if (gen == _listenGen) onError?.call(err);
    };
    _activeOnStatus = (status) {
      debugPrint('VoiceService STT status: $status');
      if (gen != _listenGen) return;
      if (status == 'listening') {
        sawListeningStatus = true;
      } else if ((status == 'notListening' || status == 'done') &&
          !sawListeningStatus &&
          DateTime.now().difference(listenStartedAt) < const Duration(milliseconds: 400)) {
        // Ignore stale teardown status from the just-cancelled session.
        return;
      }
      onStatus?.call(status);
    };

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
      debugPrint('VoiceService STT listen exception: $e');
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

  final List<({String text, Future<List<int>>? audioFuture})> _speechQueue = [];
  Future<void>? _drainFuture;
  Completer<void>? _activePlayerDone;
  int _speechGen = 0;

  Future<List<int>>? _prefetchHubTts(String clean) {
    if (!_useHubTts || _api == null) return null;
    final fut = _api!.synthesizeSpeech(
      text: clean,
      voice: _voiceId.isNotEmpty ? _voiceId : null,
      responseFormat: _hubConfigLoaded ? _hubTtsFormat : null,
    );
    // Attach no-op error handler so an unused/canceled prefetch never logs unhandled errors.
    unawaited(fut.catchError((_) => const <int>[]));
    return fut;
  }

  /// Enqueues a streaming sentence chunk for immediate sequential TTS playback.
  /// When Hub TTS is active, synthesis of the chunk starts immediately in parallel
  /// so sentence N+1 is already downloaded while sentence N plays.
  void enqueueSpeech(String markdownChunk) {
    if (_muted) return;
    final clean = stripMarkdownForSpeech(markdownChunk);
    if (clean.isEmpty) return;
    _speechQueue.add((text: clean, audioFuture: _prefetchHubTts(clean)));
    _drainFuture ??= _drainSpeechQueue(_speechGen);
  }

  Future<void> _speakSingle(
    String clean,
    int gen, {
    Future<List<int>>? prefetchedAudio,
  }) async {
    if (_useHubTts && _api != null) {
      if (!_hubConfigLoaded) {
        await refreshHubAudioConfig();
      }
      try {
        final bytes = await (prefetchedAudio ??
            _api!.synthesizeSpeech(
              text: clean,
              voice: _voiceId.isNotEmpty ? _voiceId : null,
              responseFormat: _hubConfigLoaded ? _hubTtsFormat : null,
            ));
        if (gen != _speechGen || _muted) return;
        if (bytes.isNotEmpty) {
          final done = Completer<void>();
          _activePlayerDone = done;
          late final StreamSubscription<void> sub;
          sub = _player.onPlayerComplete.listen((_) {
            if (!done.isCompleted) done.complete();
          });
          try {
            await _player.play(
              BytesSource(
                Uint8List.fromList(bytes),
                mimeType: _mimeForAudioFormat(_hubTtsFormat),
              ),
            );
            try {
              await _player.setPlaybackRate((_speechRate / 0.50).clamp(0.75, 1.5));
            } catch (e) {
              debugPrint('VoiceService Hub TTS setPlaybackRate warning: $e');
            }
            await done.future.timeout(const Duration(seconds: 60), onTimeout: () {});
            return;
          } finally {
            await sub.cancel();
            if (identical(_activePlayerDone, done)) {
              _activePlayerDone = null;
            }
          }
        }
      } catch (e) {
        debugPrint('VoiceService Hub TTS fallback to on-device: $e');
      }
    }
    if (gen != _speechGen || _muted) return;
    await _ensureTtsReady();
    final res = await _tts.speak(clean);
    if (res != null && res != 1) {
      debugPrint('VoiceService TTS speak returned non-success code: $res');
    }
  }

  Future<void> _drainSpeechQueue(int gen) async {
    _speaking = true;
    try {
      while (_speechQueue.isNotEmpty && gen == _speechGen) {
        final next = _speechQueue.removeAt(0);
        try {
          await _speakSingle(next.text, gen, prefetchedAudio: next.audioFuture);
        } catch (e) {
          debugPrint('VoiceService queued TTS error: $e');
        }
      }
    } finally {
      if (gen == _speechGen) {
        _speaking = false;
        _drainFuture = null;
        _lastSpeechEndedAt = DateTime.now();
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
    if (_muted) {
      onComplete?.call();
      return;
    }
    final clean = stripMarkdownForSpeech(markdownText);
    if (clean.isEmpty) {
      onComplete?.call();
      return;
    }
    await stopSpeaking();
    final gen = _speechGen;
    _speaking = true;
    try {
      await _speakSingle(clean, gen);
    } catch (e) {
      debugPrint('VoiceService TTS speak error: $e');
    } finally {
      if (gen == _speechGen) {
        _speaking = false;
        _lastSpeechEndedAt = DateTime.now();
      }
      onComplete?.call();
    }
  }

  Future<void> stopSpeaking() async {
    _speechGen++;
    _speechQueue.clear();
    _drainFuture = null;
    final activeDone = _activePlayerDone;
    _activePlayerDone = null;
    if (activeDone != null && !activeDone.isCompleted) {
      activeDone.complete();
    }
    if (_speaking) {
      _speaking = false;
      _lastSpeechEndedAt = DateTime.now();
    }
    try {
      await _tts.stop();
    } catch (_) {}
    try {
      await _player.stop();
    } catch (_) {}
  }

  Future<void> dispose() async {
    await cancelListening();
    await stopSpeaking();
    try {
      await _player.dispose();
    } catch (_) {}
  }
}

final voiceServiceProvider = Provider<VoiceService>((ref) {
  final svc = VoiceService(api: ref.read(apiClientProvider))
    ..configureHubTts(
      api: ref.read(apiClientProvider),
      enabled: ref.read(voiceEngineProvider) == 'hub',
    );
  unawaited(
    svc.refreshHubAudioConfig().then((status) {
      if (status != null) {
        return ref.read(voiceEngineProvider.notifier).autoSelectIfUnset(status);
      }
      return null;
    }),
  );
  unawaited(
    svc.setVoice(
      ref.read(voiceIdProvider),
      locale: ref.read(voiceLocaleProvider),
    ),
  );

  // Keep a single stable VoiceService instance so changing voice/engine never
  // disposes AudioPlayer or wipes speech rate / mute / STT initialization.
  ref.listen<AlbertoApiClient>(apiClientProvider, (_, nextApi) {
    svc.configureHubTts(api: nextApi, enabled: ref.read(voiceEngineProvider) == 'hub');
  });
  ref.listen<String>(voiceEngineProvider, (_, nextEngine) {
    svc.configureHubTts(api: ref.read(apiClientProvider), enabled: nextEngine == 'hub');
  });
  ref.listen<String>(voiceIdProvider, (_, nextVoiceId) {
    unawaited(svc.setVoice(nextVoiceId, locale: ref.read(voiceLocaleProvider)));
  });
  ref.listen<String>(voiceLocaleProvider, (_, nextLocale) {
    unawaited(svc.setVoice(ref.read(voiceIdProvider), locale: nextLocale));
  });

  ref.onDispose(() {
    unawaited(svc.dispose());
  });
  return svc;
});

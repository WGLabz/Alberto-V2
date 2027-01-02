import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../api/api_client.dart';
import '../../api/auth_storage.dart';
import '../../api/models.dart';
import '../../shared/error_mapper.dart';
import '../../shared/location/location_service.dart';
import '../../shared/providers/session_provider.dart';

enum ThinkingMode { fast, butler, deep }

class ChatState {
  const ChatState({
    this.agentId = 'master',
    this.sessionId,
    this.messages = const [],
    this.queuedMessages = const [],
    this.streaming = false,
    this.thinkingMode = ThinkingMode.butler,
    this.compacting = false,
    this.compactedTokensAfter,
    this.error,
  });

  final String agentId;
  final String? sessionId;
  final List<ChatMessageItem> messages;
  final List<String> queuedMessages;
  final bool streaming;
  final ThinkingMode thinkingMode;
  final bool compacting;
  final int? compactedTokensAfter;
  final String? error;

  bool get enableThinking => thinkingMode != ThinkingMode.fast;
  bool get enableSubagentThinking => thinkingMode == ThinkingMode.deep;

  String? get lastConfirmedMessageId {
    for (var i = messages.length - 1; i >= 0; i--) {
      if (!messages[i].streaming && !messages[i].id.startsWith('local_')) {
        return messages[i].id;
      }
    }
    return null;
  }

  ChatState copyWith({
    String? agentId,
    String? sessionId,
    List<ChatMessageItem>? messages,
    List<String>? queuedMessages,
    bool? streaming,
    ThinkingMode? thinkingMode,
    bool? compacting,
    int? compactedTokensAfter,
    bool clearCompactedTokens = false,
    String? error,
    bool clearError = false,
  }) {
    return ChatState(
      agentId: agentId ?? this.agentId,
      sessionId: sessionId ?? this.sessionId,
      messages: messages ?? this.messages,
      queuedMessages: queuedMessages ?? this.queuedMessages,
      streaming: streaming ?? this.streaming,
      thinkingMode: thinkingMode ?? this.thinkingMode,
      compacting: compacting ?? this.compacting,
      compactedTokensAfter: clearCompactedTokens
          ? null
          : (compactedTokensAfter ?? this.compactedTokensAfter),
      error: clearError ? null : (error ?? this.error),
    );
  }
}

/// Disconnect-safe SSE chat controller with lock-screen `?after_id=` catch-up (P6-03).
class ChatController extends StateNotifier<ChatState> {
  ChatController(
    this._api, [
    this._storage,
    this._locationService,
    this._isShareLocationEnabled,
  ]) : super(const ChatState()) {
    if (_storage != null) {
      unawaited(_hydrateThinkingMode());
    }
  }

  final AlbertoApiClient _api;
  final AuthCredentialStorage? _storage;
  final LocationService? _locationService;
  final bool Function()? _isShareLocationEnabled;
  int _turnGen = 0;
  bool _thinkingModeUserSet = false;

  Future<void> _hydrateThinkingMode() async {
    try {
      final raw = await _storage?.readThinkingMode();
      if (_thinkingModeUserSet || !mounted || raw == null) return;
      final parsed = switch (raw) {
        'fast' => ThinkingMode.fast,
        'butler' => ThinkingMode.butler,
        'deep' => ThinkingMode.deep,
        _ => null,
      };
      if (parsed != null && parsed != state.thinkingMode) {
        state = state.copyWith(thinkingMode: parsed);
      }
    } catch (_) {}
  }

  void selectAgent(String agentId) {
    if (state.agentId == agentId) return;
    _turnGen++;
    state = ChatState(agentId: agentId, thinkingMode: state.thinkingMode);
  }

  /// Cancels any active streaming turn locally (used by hands-free voice barge-in/cancel).
  void cancelActiveTurn() {
    if (!state.streaming) return;
    _turnGen++;
    state = state.copyWith(
      streaming: false,
      messages: [
        for (final m in state.messages)
          if (m.streaming) m.copyWith(streaming: false) else m,
      ],
    );
  }

  void newChat() {
    if (state.streaming) return;
    state = ChatState(agentId: state.agentId, thinkingMode: state.thinkingMode);
  }

  void cycleThinkingMode() {
    _thinkingModeUserSet = true;
    final next = switch (state.thinkingMode) {
      ThinkingMode.fast => ThinkingMode.butler,
      ThinkingMode.butler => ThinkingMode.deep,
      ThinkingMode.deep => ThinkingMode.fast,
    };
    state = state.copyWith(thinkingMode: next);
    if (_storage != null) {
      unawaited(_storage.saveThinkingMode(next.name));
    }
  }

  void toggleThinking() => cycleThinkingMode();

  Future<Map<String, dynamic>?> compactSession() async {
    final sid = state.sessionId;
    if (sid == null || sid.isEmpty || state.streaming || state.compacting) {
      return null;
    }
    state = state.copyWith(compacting: true, clearError: true);
    try {
      final res = await _api.compactSession(
        sessionId: sid,
        agentId: state.agentId,
      );
      final after = res['tokens_after'];
      state = state.copyWith(
        compacting: false,
        compactedTokensAfter: (res['compacted'] == true && after is num)
            ? after.round()
            : state.compactedTokensAfter,
      );
      return res;
    } catch (err) {
      state = state.copyWith(compacting: false, error: mapApiError(err));
      return null;
    }
  }

  void removeQueuedMessage(int index) {
    if (index < 0 || index >= state.queuedMessages.length) return;
    final next = [...state.queuedMessages]..removeAt(index);
    state = state.copyWith(queuedMessages: next);
  }

  /// Loads a previous session's messages for the currently selected agent.
  Future<void> loadSession(String sessionId) async {
    if (state.streaming) return;
    _turnGen++;
    try {
      final msgs = await _api.fetchSessionMessages(
        sessionId: sessionId,
        agentId: state.agentId,
        limit: 80,
      );
      state = ChatState(
        agentId: state.agentId,
        sessionId: sessionId,
        messages: msgs,
        thinkingMode: state.thinkingMode,
      );
    } catch (err) {
      state = state.copyWith(error: mapApiError(err));
    }
  }

  Future<void> sendMessage(
    String text, {
    List<String> attachmentIds = const [],
    void Function(String sentence)? onSentence,
    void Function()? onResetSpeech,
    bool voiceMode = false,
    bool? enableThinkingOverride,
  }) async {
    final trimmed = text.trim();
    if (trimmed.isEmpty) return;
    if (state.streaming) {
      if (onSentence == null) {
        state = state.copyWith(queuedMessages: [...state.queuedMessages, trimmed]);
      }
      return;
    }
    final turnGen = ++_turnGen;

    final now = DateTime.now();
    final userMsg = ChatMessageItem(
      id: 'local_u_${now.millisecondsSinceEpoch}',
      role: 'user',
      content: trimmed,
      createdAt: now.toIso8601String(),
    );
    final assistantId = 'local_a_${now.millisecondsSinceEpoch}';
    final placeholder = ChatMessageItem(
      id: assistantId,
      role: 'assistant',
      content: '',
      createdAt: now.toIso8601String(),
      streaming: true,
    );

    state = state.copyWith(
      messages: [...state.messages, userMsg, placeholder],
      streaming: true,
      clearCompactedTokens: true,
      clearError: true,
    );

    final idemKey = generateIdempotencyKey();
    var acc = '';
    var spokenCursor = 0;
    final sentenceBoundary = RegExp(r'[.!?]+(?:\s+|$)|\n+');
    final clauseBoundary = RegExp(r'(?:[,;:]|\s—|\s-)\s+');
    String? discoveredSessionId = state.sessionId;

    void emitReadySentences({bool flush = false}) {
      if (onSentence == null) return;
      final cleaned =
          acc.replaceFirst(RegExp(r'^\s*\[Speaker:[^\]]*\]\s*\n?', caseSensitive: false), '');
      if (spokenCursor >= cleaned.length) return;
      final remaining = cleaned.substring(spokenCursor);
      if (flush) {
        final tail = remaining.trim();
        spokenCursor = cleaned.length;
        if (tail.isNotEmpty) onSentence(tail);
        return;
      }
      final matches = sentenceBoundary.allMatches(remaining).toList();
      if (matches.isNotEmpty) {
        final lastEnd = matches.last.end;
        final chunk = remaining.substring(0, lastEnd).trim();
        spokenCursor += lastEnd;
        if (chunk.isNotEmpty) onSentence(chunk);
        return;
      }
      // First chunk: flush aggressively so TTS starts speaking right away.
      if (spokenCursor == 0) {
        if (remaining.length >= 24) {
          final clauseMatches = clauseBoundary.allMatches(remaining).toList();
          if (clauseMatches.isNotEmpty) {
            final lastEnd = clauseMatches.last.end;
            if (lastEnd >= 12) {
              final chunk = remaining.substring(0, lastEnd).trim();
              spokenCursor += lastEnd;
              if (chunk.isNotEmpty) onSentence(chunk);
              return;
            }
          }
        }
        if (remaining.length >= 36) {
          final wsMatches = RegExp(r'\s+').allMatches(remaining).toList();
          if (wsMatches.isNotEmpty) {
            final lastEnd = wsMatches.last.end;
            if (lastEnd >= 20) {
              final chunk = remaining.substring(0, lastEnd).trim();
              spokenCursor += lastEnd;
              if (chunk.isNotEmpty) onSentence(chunk);
              return;
            }
          }
        }
      }
      // Subsequent chunks: flush on a natural clause break once >= 45 chars for smooth cadence.
      if (remaining.length >= 45) {
        final clauseMatches = clauseBoundary.allMatches(remaining).toList();
        if (clauseMatches.isNotEmpty) {
          final lastEnd = clauseMatches.last.end;
          if (lastEnd >= 28) {
            final chunk = remaining.substring(0, lastEnd).trim();
            spokenCursor += lastEnd;
            if (chunk.isNotEmpty) onSentence(chunk);
          }
        }
      }
    }
    final sendStart = DateTime.now();
    DateTime? firstTokenAt;

    int estimateTokens(String s, Map<String, dynamic> ev) {
      final raw = ev['completion_tokens'] ?? ev['tokens'];
      if (raw is num && raw > 0) return raw.round();
      return (s.trim().length / 4).round().clamp(1, 100000);
    }

    double computeTps(int tok) {
      final ref = firstTokenAt ?? sendStart;
      final sec = (DateTime.now().difference(ref).inMilliseconds / 1000.0).clamp(0.05, 3600.0);
      return double.parse((tok / sec).toStringAsFixed(1));
    }

    try {
      final effThinking = enableThinkingOverride ?? state.enableThinking;
      final effSubagentThinking = enableThinkingOverride != null
          ? enableThinkingOverride && state.enableSubagentThinking
          : state.enableSubagentThinking;
      Map<String, dynamic>? clientLocation;
      if (_locationService != null && (_isShareLocationEnabled?.call() ?? false)) {
        final loc = await _locationService.getCurrentLocationIfAllowed();
        clientLocation = loc?.toJson();
      }
      await for (final ev in _api.streamChat(
        agentId: state.agentId,
        message: trimmed,
        sessionId: state.sessionId,
        attachmentIds: attachmentIds,
        enableThinking: effThinking,
        enableSubagentThinking: effSubagentThinking,
        voiceMode: voiceMode,
        idempotencyKey: idemKey,
        clientLocation: clientLocation,
      )) {
        if (turnGen != _turnGen) return;
        if (ev['session_id'] != null) {
          discoveredSessionId = ev['session_id'].toString();
        }
        final delta = (ev['delta'] ?? ev['text'] ?? '').toString();
        final fullContent = (ev['content'] ?? '').toString();
        final usageObj = ev['usage'] is Map ? Map<String, dynamic>.from(ev['usage'] as Map) : null;
        final rawCompletion = usageObj?['completion_tokens'];
        final exactCompletion = rawCompletion is num ? rawCompletion.round() : null;
        final rawPrompt = usageObj?['prompt_tokens'];
        final exactPrompt = rawPrompt is num ? rawPrompt.round() : null;
        final rawTps = usageObj?['tokens_per_sec'];
        final exactTps = rawTps is num ? double.parse(rawTps.toStringAsFixed(1)) : null;
        final rawTtft = usageObj?['ttft_ms'];
        final exactTtft = rawTtft is num && rawTtft > 0
            ? double.parse((rawTtft / 1000.0).toStringAsFixed(2))
            : null;

        if (delta.isNotEmpty) {
          firstTokenAt ??= DateTime.now();
          final ttft = double.parse(
            (firstTokenAt.difference(sendStart).inMilliseconds / 1000.0).toStringAsFixed(2),
          );
          acc += delta;
          emitReadySentences();
          final tok = estimateTokens(acc, ev);
          state = state.copyWith(
            sessionId: discoveredSessionId,
            messages: [
              for (final m in state.messages)
                if (m.id == assistantId)
                  m.copyWith(
                    content: acc,
                    ttftSec: ttft,
                    tokens: tok,
                    tokensPerSec: computeTps(tok),
                  )
                else
                  m,
            ],
          );
        } else if (fullContent.isNotEmpty || usageObj != null) {
          if (fullContent.isNotEmpty) {
            // If a delegated specialist pass-through replaces an earlier routing preamble,
            // reset spokenCursor so the final delegated answer is spoken cleanly.
            final prevClean = acc
                .replaceFirst(RegExp(r'^\s*\[Speaker:[^\]]*\]\s*\n?', caseSensitive: false), '')
                .trimLeft();
            final nextClean = fullContent
                .replaceFirst(RegExp(r'^\s*\[Speaker:[^\]]*\]\s*\n?', caseSensitive: false), '')
                .trimLeft();
            final alreadySpoken =
                prevClean.substring(0, spokenCursor.clamp(0, prevClean.length));
            if (alreadySpoken.isNotEmpty && !nextClean.startsWith(alreadySpoken)) {
              spokenCursor = 0;
              onResetSpeech?.call();
            }
            acc = fullContent;
          }
          final tok = (exactCompletion != null && exactCompletion > 0)
              ? exactCompletion
              : estimateTokens(acc, ev);
          state = state.copyWith(
            sessionId: discoveredSessionId,
            messages: [
              for (final m in state.messages)
                if (m.id == assistantId)
                  m.copyWith(
                    content: acc.isNotEmpty ? acc : m.content,
                    ttftSec: exactTtft ?? m.ttftSec,
                    tokens: tok,
                    promptTokens: (exactPrompt != null && exactPrompt > 0) ? exactPrompt : m.promptTokens,
                    tokensExact: (exactCompletion != null && exactCompletion > 0) || m.tokensExact,
                    tokensPerSec: (exactTps != null && exactTps > 0) ? exactTps : computeTps(tok),
                  )
                else
                  m,
            ],
          );
        }
      }
      if (turnGen != _turnGen) return;
      emitReadySentences(flush: true);
      state = state.copyWith(
        sessionId: discoveredSessionId,
        streaming: false,
        messages: [
          for (final m in state.messages)
            if (m.id == assistantId) m.copyWith(streaming: false) else m,
        ],
      );
      // Automatically drain the next queued follow-up message if any.
      if (state.queuedMessages.isNotEmpty) {
        final nextMsg = state.queuedMessages.first;
        final rest = state.queuedMessages.sublist(1);
        state = state.copyWith(queuedMessages: rest);
        await sendMessage(nextMsg);
      }
    } catch (err) {
      if (turnGen != _turnGen) return;
      // Disconnect-safe: keep sessionId so lock-screen resume can catch up via ?after_id=
      state = state.copyWith(
        sessionId: discoveredSessionId,
        streaming: false,
        error: mapApiError(err),
      );
    }
  }

  /// Lock-screen resume delta catch-up (`GET /api/v1/sessions/{id}/messages?after_id=`).
  Future<void> catchUpDelta() async {
    final sid = state.sessionId;
    if (sid == null || sid.isEmpty || state.streaming) return;
    try {
      final afterId = state.lastConfirmedMessageId;
      final delta = await _api.fetchSessionMessages(
        sessionId: sid,
        agentId: state.agentId,
        afterId: afterId,
      );
      if (delta.isEmpty) return;
      // Full catch-up (no confirmed server IDs yet): replace local_* optimistic placeholders cleanly
      if (afterId == null) {
        state = state.copyWith(messages: delta, streaming: false, clearError: true);
        return;
      }
      final serverKeys = delta.map((m) => '${m.role}::${m.content.trim()}').toSet();
      final existingIds = state.messages.map((m) => m.id).toSet();
      final merged = [
        for (final m in state.messages)
          if (!m.streaming &&
              !(m.id.startsWith('local_') && serverKeys.contains('${m.role}::${m.content.trim()}')))
            m,
        for (final m in delta)
          if (!existingIds.contains(m.id)) m,
      ];
      state = state.copyWith(messages: merged, streaming: false, clearError: true);
    } catch (_) {}
  }
}

final chatControllerProvider = StateNotifierProvider<ChatController, ChatState>(
  (ref) => ChatController(
    ref.watch(apiClientProvider),
    ref.watch(authStorageProvider),
    ref.watch(locationServiceProvider),
    () => ref.read(shareLocationProvider),
  ),
);

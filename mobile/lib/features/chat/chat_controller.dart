import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../api/api_client.dart';
import '../../api/models.dart';
import '../../shared/providers/session_provider.dart';

class ChatState {
  const ChatState({
    this.agentId = 'master',
    this.sessionId,
    this.messages = const [],
    this.streaming = false,
    this.error,
  });

  final String agentId;
  final String? sessionId;
  final List<ChatMessageItem> messages;
  final bool streaming;
  final String? error;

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
    bool? streaming,
    String? error,
    bool clearError = false,
  }) {
    return ChatState(
      agentId: agentId ?? this.agentId,
      sessionId: sessionId ?? this.sessionId,
      messages: messages ?? this.messages,
      streaming: streaming ?? this.streaming,
      error: clearError ? null : (error ?? this.error),
    );
  }
}

/// Disconnect-safe SSE chat controller with lock-screen `?after_id=` catch-up (P6-03).
class ChatController extends StateNotifier<ChatState> {
  ChatController(this._api) : super(const ChatState());

  final AlbertoApiClient _api;

  void selectAgent(String agentId) {
    if (state.agentId == agentId) return;
    state = ChatState(agentId: agentId);
  }

  void newChat() {
    if (state.streaming) return;
    state = ChatState(agentId: state.agentId);
  }

  Future<void> sendMessage(
    String text, {
    List<String> attachmentIds = const [],
  }) async {
    final trimmed = text.trim();
    if (trimmed.isEmpty || state.streaming) return;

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
      clearError: true,
    );

    final idemKey = generateIdempotencyKey();
    var acc = '';
    String? discoveredSessionId = state.sessionId;

    try {
      await for (final ev in _api.streamChat(
        agentId: state.agentId,
        message: trimmed,
        sessionId: state.sessionId,
        attachmentIds: attachmentIds,
        idempotencyKey: idemKey,
      )) {
        if (ev['session_id'] != null) {
          discoveredSessionId = ev['session_id'].toString();
        }
        final delta = (ev['delta'] ?? ev['text'] ?? '').toString();
        final fullContent = (ev['content'] ?? '').toString();
        if (delta.isNotEmpty) {
          acc += delta;
          state = state.copyWith(
            sessionId: discoveredSessionId,
            messages: [
              for (final m in state.messages)
                if (m.id == assistantId) m.copyWith(content: acc) else m,
            ],
          );
        } else if (fullContent.isNotEmpty) {
          acc = fullContent;
          state = state.copyWith(
            sessionId: discoveredSessionId,
            messages: [
              for (final m in state.messages)
                if (m.id == assistantId) m.copyWith(content: acc) else m,
            ],
          );
        }
      }
      state = state.copyWith(
        sessionId: discoveredSessionId,
        streaming: false,
        messages: [
          for (final m in state.messages)
            if (m.id == assistantId) m.copyWith(streaming: false) else m,
        ],
      );
    } catch (err) {
      // Disconnect-safe: keep sessionId so lock-screen resume can catch up via ?after_id=
      state = state.copyWith(
        sessionId: discoveredSessionId,
        streaming: false,
        error: err.toString(),
      );
    }
  }

  /// Lock-screen resume delta catch-up (`GET /api/v1/sessions/{id}/messages?after_id=`).
  Future<void> catchUpDelta() async {
    final sid = state.sessionId;
    if (sid == null || sid.isEmpty) return;
    try {
      final delta = await _api.fetchSessionMessages(
        sessionId: sid,
        afterId: state.lastConfirmedMessageId,
      );
      if (delta.isEmpty) return;
      final existingIds = state.messages.map((m) => m.id).toSet();
      final merged = [
        ...state.messages.where((m) => !m.streaming),
        for (final m in delta)
          if (!existingIds.contains(m.id)) m,
      ];
      state = state.copyWith(messages: merged, streaming: false, clearError: true);
    } catch (_) {}
  }
}

final chatControllerProvider = StateNotifierProvider<ChatController, ChatState>(
  (ref) => ChatController(ref.watch(apiClientProvider)),
);

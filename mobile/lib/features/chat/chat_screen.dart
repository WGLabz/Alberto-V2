import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_markdown/flutter_markdown.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import '../../api/models.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../voice/voice_orb_screen.dart';
import '../voice/voice_service.dart';
import 'chat_controller.dart';

class _PendingFile {
  const _PendingFile({required this.id, required this.name});

  final String id;
  final String name;
}

/// Butler & direct-bot SSE chat screen with file upload & native OS dictation input (P6-03).
class ChatScreen extends ConsumerStatefulWidget {
  const ChatScreen({super.key, this.initialAgentId});

  final String? initialAgentId;

  @override
  ConsumerState<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends ConsumerState<ChatScreen> {
  final _inputCtrl = TextEditingController();
  final _scrollCtrl = ScrollController();
  final _pendingAttachments = <_PendingFile>[];
  bool _hasText = false;
  bool _uploading = false;
  bool _dictating = false;
  String? _speakingMsgId;

  @override
  void initState() {
    super.initState();
    _inputCtrl.addListener(_onInputChanged);
    if (widget.initialAgentId != null && widget.initialAgentId!.isNotEmpty) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        ref.read(chatControllerProvider.notifier).selectAgent(widget.initialAgentId!);
      });
    }
  }

  @override
  void dispose() {
    _inputCtrl.removeListener(_onInputChanged);
    _inputCtrl.dispose();
    _scrollCtrl.dispose();
    if (_dictating) {
      ref.read(voiceServiceProvider).cancelListening();
    }
    if (_speakingMsgId != null) {
      ref.read(voiceServiceProvider).stopSpeaking();
    }
    super.dispose();
  }

  Future<void> _toggleDictation() async {
    final voice = ref.read(voiceServiceProvider);
    if (_dictating) {
      await voice.stopListening();
      if (mounted) setState(() => _dictating = false);
      return;
    }
    final prefix = _inputCtrl.text.trim();
    setState(() => _dictating = true);
    final ok = await voice.startListening(
      onResult: (text, isFinal) {
        if (!mounted) return;
        final combined = prefix.isEmpty ? text : '$prefix $text';
        _inputCtrl.value = TextEditingValue(
          text: combined,
          selection: TextSelection.collapsed(offset: combined.length),
        );
        if (isFinal) setState(() => _dictating = false);
      },
      onError: (err) {
        if (!mounted) return;
        setState(() => _dictating = false);
        if (!err.contains('no_match') && !err.contains('timeout')) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text('Voice input error: $err')),
          );
        }
      },
      onStatus: (status) {
        if (mounted && (status == 'notListening' || status == 'done')) {
          setState(() => _dictating = false);
        }
      },
    );
    if (!ok && mounted) {
      setState(() => _dictating = false);
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Speech recognition unavailable on this device')),
      );
    }
  }

  Future<void> _toggleSpeakMessage(ChatMessageItem msg) async {
    final voice = ref.read(voiceServiceProvider);
    if (_speakingMsgId == msg.id) {
      await voice.stopSpeaking();
      if (mounted) setState(() => _speakingMsgId = null);
      return;
    }
    setState(() => _speakingMsgId = msg.id);
    await voice.speak(
      msg.content,
      onComplete: () {
        if (mounted && _speakingMsgId == msg.id) {
          setState(() => _speakingMsgId = null);
        }
      },
    );
  }

  Future<void> _openVoiceOrb() async {
    final voice = ref.read(voiceServiceProvider);
    if (_dictating) {
      await voice.cancelListening();
      if (mounted) setState(() => _dictating = false);
    }
    if (_speakingMsgId != null) {
      await voice.stopSpeaking();
      if (mounted) setState(() => _speakingMsgId = null);
    }
    if (!mounted) return;
    await Navigator.of(context, rootNavigator: true).push(
      MaterialPageRoute<void>(
        fullscreenDialog: true,
        builder: (_) => const VoiceOrbScreen(),
      ),
    );
  }

  void _onInputChanged() {
    final next = _inputCtrl.text.trim().isNotEmpty;
    if (next != _hasText) setState(() => _hasText = next);
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_scrollCtrl.hasClients) return;
      _scrollCtrl.animateTo(
        _scrollCtrl.position.maxScrollExtent,
        duration: const Duration(milliseconds: 180),
        curve: Curves.easeOut,
      );
    });
  }

  Future<void> _pickAndUpload() async {
    setState(() => _uploading = true);
    try {
      final result = await FilePicker.platform.pickFiles(withData: true);
      final file = result?.files.firstOrNull;
      if (file == null || file.bytes == null) return;
      final fileId = await ref.read(apiClientProvider).uploadFile(
            bytes: file.bytes!,
            filename: file.name,
          );
      if (fileId.isNotEmpty && mounted) {
        setState(() => _pendingAttachments.add(_PendingFile(id: fileId, name: file.name)));
      }
    } catch (err) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Upload failed: $err')),
        );
      }
    } finally {
      if (mounted) setState(() => _uploading = false);
    }
  }

  Future<void> _send([String? overrideText]) async {
    final text = overrideText ?? _inputCtrl.text;
    if (text.trim().isEmpty) return;
    final attachmentIds = _pendingAttachments.map((f) => f.id).toList();
    if (overrideText == null) _inputCtrl.clear();
    if (_pendingAttachments.isNotEmpty) {
      setState(() => _pendingAttachments.clear());
    }
    _scrollToBottom();
    await ref
        .read(chatControllerProvider.notifier)
        .sendMessage(text, attachmentIds: attachmentIds);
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

  String _formatTime(String iso) {
    if (iso.isEmpty) return '';
    final dt = DateTime.tryParse(iso)?.toLocal();
    if (dt == null) return '';
    return DateFormat.Hm().format(dt);
  }

  MarkdownStyleSheet _markdownStyle(AlbertoColors c, ThemeData theme) {
    final base = theme.textTheme.bodyMedium?.copyWith(
          color: c.textPrimary,
          fontSize: 13.5,
          height: 1.42,
        ) ??
        TextStyle(color: c.textPrimary, fontSize: 13.5, height: 1.42);
    return MarkdownStyleSheet.fromTheme(theme).copyWith(
      p: base,
      pPadding: EdgeInsets.zero,
      blockSpacing: 6,
      h1: base.copyWith(fontSize: 16, fontWeight: FontWeight.w700),
      h2: base.copyWith(fontSize: 15, fontWeight: FontWeight.w700),
      h3: base.copyWith(fontSize: 14, fontWeight: FontWeight.w600),
      listBullet: base.copyWith(color: c.textSecondary),
      code: AlbertoTypography.mono(
        fontSize: 12,
        color: c.textPrimary,
      ).copyWith(backgroundColor: c.bgElevated),
      codeblockPadding: const EdgeInsets.all(10),
      codeblockDecoration: BoxDecoration(
        color: c.bgElevated,
        borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
        border: Border.all(color: c.borderSubtle, width: 1),
      ),
      blockquoteDecoration: BoxDecoration(
        color: c.bgElevated.withValues(alpha: 0.5),
        border: Border(
          left: BorderSide(
            color: c.accentPrimary.withValues(alpha: 0.7),
            width: 2,
          ),
        ),
      ),
      blockquotePadding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
    );
  }

  @override
  Widget build(BuildContext context) {
    final session = ref.watch(sessionProvider);
    final chat = ref.watch(chatControllerProvider);
    final c = context.albertoColors;
    final theme = Theme.of(context);

    ref.listen<ChatState>(chatControllerProvider, (prev, next) {
      final prevLen = prev?.messages.length ?? 0;
      final nextLen = next.messages.length;
      final prevLast = prev != null && prev.messages.isNotEmpty ? prev.messages.last.content : '';
      final nextLast = next.messages.isNotEmpty ? next.messages.last.content : '';
      if (nextLen != prevLen) {
        _scrollToBottom();
      } else if (nextLast != prevLast) {
        if (!_scrollCtrl.hasClients ||
            (_scrollCtrl.position.maxScrollExtent - _scrollCtrl.offset) < 90) {
          _scrollToBottom();
        }
      }
    });

    final chattable = session.agents.where((a) => !a.isMinion).toList()
      ..sort((a, b) {
        if (a.id == 'master') return -1;
        if (b.id == 'master') return 1;
        return a.name.compareTo(b.name);
      });
    final activeAgent = chattable.where((a) => a.id == chat.agentId).firstOrNull ??
        (chattable.isNotEmpty ? chattable.first : null);
    final agentName = activeAgent?.name ?? 'Butler Master';
    final agentStatus = activeAgent?.status ?? 'online';

    return Container(
      color: c.bgCanvas,
      child: Column(
        children: [
          _buildHeader(chattable, chat, activeAgent, agentName, agentStatus, c),
          if (chat.error != null) _buildErrorBanner(chat.error!, c),
          Expanded(
            child: chat.messages.isEmpty
                ? _buildEmptyState(activeAgent, agentName, c)
                : ListView.builder(
                    controller: _scrollCtrl,
                    keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
                    padding: const EdgeInsets.fromLTRB(
                      AlbertoSpacing.s3,
                      AlbertoSpacing.s2,
                      AlbertoSpacing.s3,
                      AlbertoSpacing.s2,
                    ),
                    itemCount: chat.messages.length,
                    itemBuilder: (context, idx) => _buildMessage(
                      context,
                      chat.messages[idx],
                      agentName,
                      c,
                      theme,
                    ),
                  ),
          ),
          if (_pendingAttachments.isNotEmpty) _buildAttachmentChips(c),
          _buildComposer(chat, agentName, c),
        ],
      ),
    );
  }

  Widget _buildHeader(
    List<AgentSummary> chattable,
    ChatState chat,
    AgentSummary? activeAgent,
    String agentName,
    String agentStatus,
    AlbertoColors c,
  ) {
    final statusColor = _statusColor(agentStatus, c);
    return Container(
      height: 42,
      padding: const EdgeInsets.symmetric(horizontal: AlbertoSpacing.s3),
      decoration: BoxDecoration(
        color: c.bgSurface,
        border: Border(bottom: BorderSide(color: c.borderSubtle)),
      ),
      child: Row(
        children: [
          Expanded(
            flex: 3,
            child: DropdownButtonHideUnderline(
              child: DropdownButton<String>(
                isDense: true,
                isExpanded: true,
                dropdownColor: c.bgElevated,
                style: TextStyle(
                  fontSize: 13.5,
                  fontWeight: FontWeight.w600,
                  color: c.textPrimary,
                ),
                value: chattable.any((a) => a.id == chat.agentId)
                    ? chat.agentId
                    : (chattable.isNotEmpty ? chattable.first.id : null),
                hint: Row(
                  children: [
                    Container(
                      width: 8,
                      height: 8,
                      decoration: BoxDecoration(color: statusColor, shape: BoxShape.circle),
                    ),
                    const SizedBox(width: 8),
                    Expanded(child: Text(agentName, overflow: TextOverflow.ellipsis)),
                  ],
                ),
                selectedItemBuilder: (context) => [
                  for (final a in chattable)
                    Row(
                      children: [
                        Container(
                          width: 8,
                          height: 8,
                          decoration: BoxDecoration(
                            color: _statusColor(a.status, c),
                            shape: BoxShape.circle,
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Text(a.name, overflow: TextOverflow.ellipsis),
                        ),
                      ],
                    ),
                ],
                items: [
                  for (final a in chattable)
                    DropdownMenuItem(
                      value: a.id,
                      child: Row(
                        children: [
                          Container(
                            width: 7,
                            height: 7,
                            decoration: BoxDecoration(
                              color: _statusColor(a.status, c),
                              shape: BoxShape.circle,
                            ),
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(a.name, overflow: TextOverflow.ellipsis),
                          ),
                          const SizedBox(width: 6),
                          Text(
                            a.status == 'sleeping' ? 'zzz' : a.status,
                            style: TextStyle(
                              fontSize: 11,
                              fontWeight: FontWeight.w400,
                              color: c.textSecondary,
                            ),
                          ),
                        ],
                      ),
                    ),
                ],
                onChanged: (v) {
                  if (v != null) {
                    ref.read(chatControllerProvider.notifier).selectAgent(v);
                  }
                },
              ),
            ),
          ),
          if (activeAgent?.modelName != null && activeAgent!.modelName!.isNotEmpty) ...[
            const SizedBox(width: 6),
            Flexible(
              flex: 2,
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                decoration: BoxDecoration(
                  color: c.bgElevated,
                  borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                  border: Border.all(color: c.borderSubtle),
                ),
                child: Text(
                  activeAgent.modelName!.split('/').last,
                  overflow: TextOverflow.ellipsis,
                  style: AlbertoTypography.mono(
                    fontSize: 10.5,
                    color: c.textSecondary,
                  ),
                ),
              ),
            ),
          ],
          const SizedBox(width: 2),
          IconButton(
            tooltip: 'Hands-free Voice Mode',
            padding: EdgeInsets.zero,
            constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
            icon: Icon(Icons.graphic_eq_rounded, size: 18, color: c.accentPrimary),
            onPressed: _openVoiceOrb,
          ),
          IconButton(
            tooltip: 'New chat',
            padding: EdgeInsets.zero,
            constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
            icon: Icon(Icons.add_comment_outlined, size: 17, color: c.textSecondary),
            onPressed: chat.streaming || chat.messages.isEmpty
                ? null
                : () => ref.read(chatControllerProvider.notifier).newChat(),
          ),
          IconButton(
            tooltip: 'Sync missed messages',
            padding: EdgeInsets.zero,
            constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
            icon: Icon(Icons.sync, size: 17, color: c.textSecondary),
            onPressed: () => ref.read(chatControllerProvider.notifier).catchUpDelta(),
          ),
        ],
      ),
    );
  }

  Widget _buildErrorBanner(String error, AlbertoColors c) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(horizontal: AlbertoSpacing.s3, vertical: 6),
      decoration: BoxDecoration(
        color: c.statusDanger.withValues(alpha: 0.12),
        border: Border(bottom: BorderSide(color: c.statusDanger.withValues(alpha: 0.35))),
      ),
      child: Row(
        children: [
          Icon(Icons.error_outline, size: 15, color: c.statusDanger),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              error,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(fontSize: 12, color: c.statusDanger),
            ),
          ),
          TextButton(
            style: TextButton.styleFrom(
              padding: const EdgeInsets.symmetric(horizontal: 8),
              minimumSize: const Size(0, 26),
              tapTargetSize: MaterialTapTargetSize.shrinkWrap,
            ),
            onPressed: () => ref.read(chatControllerProvider.notifier).catchUpDelta(),
            child: const Text('Sync', style: TextStyle(fontSize: 12)),
          ),
        ],
      ),
    );
  }

  Widget _buildEmptyState(AgentSummary? agent, String agentName, AlbertoColors c) {
    const prompts = [
      'What can you help with?',
      'Check system status',
      'Summarize recent memory',
    ];
    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(AlbertoSpacing.s4),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Container(
              width: 40,
              height: 40,
              decoration: BoxDecoration(
                color: c.accentPrimary.withValues(alpha: 0.14),
                shape: BoxShape.circle,
                border: Border.all(color: c.accentPrimary.withValues(alpha: 0.35)),
              ),
              child: Icon(Icons.smart_toy_outlined, size: 20, color: c.accentPrimary),
            ),
            const SizedBox(height: 10),
            Text(
              agentName,
              style: TextStyle(
                fontSize: 15,
                fontWeight: FontWeight.w600,
                color: c.textPrimary,
              ),
            ),
            if (agent != null && agent.summary.isNotEmpty) ...[
              const SizedBox(height: 4),
              Text(
                agent.summary,
                textAlign: TextAlign.center,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(fontSize: 12, color: c.textSecondary),
              ),
            ],
            const SizedBox(height: 14),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              alignment: WrapAlignment.center,
              children: [
                for (final p in prompts)
                  ActionChip(
                    visualDensity: VisualDensity.compact,
                    materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
                    label: Text(p, style: TextStyle(fontSize: 12, color: c.textPrimary)),
                    backgroundColor: c.bgSurface,
                    side: BorderSide(color: c.borderSubtle, width: 1),
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                    ),
                    onPressed: () => _send(p),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildMessage(
    BuildContext context,
    ChatMessageItem msg,
    String agentName,
    AlbertoColors c,
    ThemeData theme,
  ) {
    final isUser = msg.role == 'user';
    final time = _formatTime(msg.createdAt);
    final maxBubbleWidth = MediaQuery.sizeOf(context).width * 0.84;

    if (isUser) {
      return Padding(
        padding: const EdgeInsets.only(bottom: AlbertoSpacing.s2),
        child: Align(
          alignment: Alignment.centerRight,
          child: ConstrainedBox(
            constraints: BoxConstraints(maxWidth: maxBubbleWidth),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.end,
              children: [
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                  decoration: BoxDecoration(
                    color: c.accentPrimary,
                    borderRadius: const BorderRadius.only(
                      topLeft: Radius.circular(AlbertoSpacing.radiusMd),
                      topRight: Radius.circular(AlbertoSpacing.radiusMd),
                      bottomLeft: Radius.circular(AlbertoSpacing.radiusMd),
                      bottomRight: Radius.circular(2),
                    ),
                  ),
                  child: SelectableText(
                    msg.content,
                    style: TextStyle(
                      color: c.textOnAccent,
                      fontSize: 13.5,
                      height: 1.4,
                    ),
                  ),
                ),
                if (time.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 3, right: 2),
                    child: Text(
                      time,
                      style: TextStyle(fontSize: 10.5, color: c.textSecondary),
                    ),
                  ),
              ],
            ),
          ),
        ),
      );
    }

    final telemetryText = [
      if (msg.ttftSec != null) 'TTFT ${msg.ttftSec}s',
      if (msg.promptTokens != null) '${msg.promptTokens} in',
      if (msg.tokens != null) '${msg.tokensExact ? '' : '~'}${msg.tokens} out',
      if (msg.tokensPerSec != null) '${msg.tokensPerSec} tok/s',
    ].join(' · ');

    return Padding(
      padding: const EdgeInsets.only(bottom: AlbertoSpacing.s2),
      child: Align(
        alignment: Alignment.centerLeft,
        child: ConstrainedBox(
          constraints: BoxConstraints(maxWidth: maxBubbleWidth),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Padding(
                padding: const EdgeInsets.only(bottom: 4, left: 2),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Container(
                      width: 18,
                      height: 18,
                      decoration: BoxDecoration(
                        color: c.accentSoft,
                        shape: BoxShape.circle,
                      ),
                      child: Icon(Icons.smart_toy_outlined, size: 11, color: c.accentPrimary),
                    ),
                    const SizedBox(width: 6),
                    Flexible(
                      child: Text(
                        agentName,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          fontSize: 11.5,
                          fontWeight: FontWeight.w600,
                          color: c.textSecondary,
                        ),
                      ),
                    ),
                    if (msg.streaming) ...[
                      const SizedBox(width: 6),
                      Flexible(
                        child: Text(
                          msg.content.isEmpty
                              ? 'thinking…'
                              : 'typing…${msg.tokensPerSec != null ? ' · ${msg.tokensPerSec} tok/s' : ''}',
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(fontSize: 10.5, color: c.accentPrimary),
                        ),
                      ),
                    ] else if (time.isNotEmpty) ...[
                      const SizedBox(width: 6),
                      Text(
                        time,
                        style: TextStyle(fontSize: 10.5, color: c.textSecondary),
                      ),
                    ],
                  ],
                ),
              ),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
                decoration: BoxDecoration(
                  color: c.bgSurface,
                  borderRadius: const BorderRadius.only(
                    topLeft: Radius.circular(2),
                    topRight: Radius.circular(AlbertoSpacing.radiusMd),
                    bottomLeft: Radius.circular(AlbertoSpacing.radiusMd),
                    bottomRight: Radius.circular(AlbertoSpacing.radiusMd),
                  ),
                  border: Border.all(color: c.borderSubtle, width: 1),
                ),
                child: msg.content.isEmpty && msg.streaming
                    ? _TypingDots(color: c.textSecondary)
                    : MarkdownBody(
                        data: msg.content,
                        selectable: true,
                        styleSheet: _markdownStyle(c, theme),
                      ),
              ),
              if (!msg.streaming && msg.content.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 2, left: 2),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      InkWell(
                        borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                        onTap: () => _toggleSpeakMessage(msg),
                        child: Padding(
                          padding: const EdgeInsets.all(6),
                          child: Icon(
                            _speakingMsgId == msg.id
                                ? Icons.stop_circle_outlined
                                : Icons.volume_up_outlined,
                            size: 15,
                            color: _speakingMsgId == msg.id ? c.accentPrimary : c.textSecondary,
                          ),
                        ),
                      ),
                      InkWell(
                        borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                        onTap: () {
                          Clipboard.setData(ClipboardData(text: msg.content));
                          ScaffoldMessenger.of(context).showSnackBar(
                            const SnackBar(
                              content: Text('Copied to clipboard'),
                              duration: Duration(seconds: 1),
                            ),
                          );
                        },
                        child: Padding(
                          padding: const EdgeInsets.all(6),
                          child: Icon(Icons.copy_rounded, size: 14, color: c.textSecondary),
                        ),
                      ),
                      if (telemetryText.isNotEmpty) ...[
                        const SizedBox(width: 4),
                        Flexible(
                          child: Text(
                            telemetryText,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              fontSize: 10,
                              color: c.textSecondary,
                              fontFeatures: const [FontFeature.tabularFigures()],
                            ),
                          ),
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

  Widget _buildAttachmentChips(AlbertoColors c) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.fromLTRB(AlbertoSpacing.s3, 6, AlbertoSpacing.s3, 0),
      color: c.bgSurface,
      child: Wrap(
        spacing: 6,
        runSpacing: 6,
        children: [
          for (var i = 0; i < _pendingAttachments.length; i++)
            InputChip(
              visualDensity: VisualDensity.compact,
              avatar: Icon(Icons.insert_drive_file_outlined, size: 14, color: c.textSecondary),
              label: Text(
                _pendingAttachments[i].name,
                style: TextStyle(fontSize: 11.5, color: c.textPrimary),
              ),
              backgroundColor: c.bgElevated,
              side: BorderSide(color: c.borderSubtle),
              onDeleted: () => setState(() => _pendingAttachments.removeAt(i)),
            ),
        ],
      ),
    );
  }

  int _contextFillPercent(ChatState chat) {
    const maxTokens = 32768;
    var used = chat.compactedTokensAfter ?? 0;
    if (used == 0) {
      for (var i = chat.messages.length - 1; i >= 0; i--) {
        final m = chat.messages[i];
        if (m.role == 'assistant' && m.promptTokens != null && m.promptTokens! > 0) {
          used = m.promptTokens! + (m.tokens ?? 0);
          for (var j = i + 1; j < chat.messages.length; j++) {
            used += (chat.messages[j].content.length / 4).ceil().clamp(1, 100000);
          }
          break;
        }
      }
    }
    if (used == 0 && chat.messages.isNotEmpty) {
      for (final m in chat.messages) {
        used += (m.content.length / 4).ceil().clamp(1, 100000);
      }
    }
    return ((used / maxTokens) * 100).round().clamp(0, 100);
  }

  Future<void> _compactChat() async {
    final res = await ref.read(chatControllerProvider.notifier).compactSession();
    if (!mounted || res == null) return;
    final compacted = res['compacted'] == true;
    final saved = res['saved_tokens'];
    final msg = compacted
        ? (saved is num && saved > 0
            ? 'Compacted · saved ~${saved.round()} tok'
            : 'Conversation compacted')
        : (res['message']?.toString() ?? 'Conversation is already compact');
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(msg), duration: const Duration(seconds: 2)),
    );
  }

  Widget _buildComposer(ChatState chat, String agentName, AlbertoColors c) {
    final canSend = _hasText && !chat.streaming;
    final ctxPct = _contextFillPercent(chat);
    final ctxColor = ctxPct >= 80
        ? c.statusDanger
        : ctxPct >= 60
            ? c.statusApproval
            : c.textSecondary;
    return Container(
      padding: const EdgeInsets.fromLTRB(
        AlbertoSpacing.s3,
        6,
        AlbertoSpacing.s3,
        AlbertoSpacing.s2,
      ),
      color: c.bgSurface,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 3),
        decoration: BoxDecoration(
          color: c.bgInput,
          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
          border: Border.all(color: c.borderSubtle, width: 0.75),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.end,
          children: [
            IconButton(
              tooltip: 'Attach file',
              padding: EdgeInsets.zero,
              constraints: const BoxConstraints(minWidth: 34, minHeight: 34),
              icon: _uploading
                  ? SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2, color: c.textSecondary),
                    )
                  : Icon(Icons.attach_file_rounded, size: 19, color: c.textSecondary),
              onPressed: chat.streaming || _uploading ? null : _pickAndUpload,
            ),
            IconButton(
              tooltip: chat.enableThinking
                  ? 'Thinking: ON (deeper reasoning)'
                  : 'Thinking: OFF (fast mode)',
              padding: EdgeInsets.zero,
              constraints: const BoxConstraints(minWidth: 32, minHeight: 34),
              icon: Icon(
                Icons.psychology_rounded,
                size: 19,
                color: chat.enableThinking ? c.accentPrimary : c.textSecondary,
              ),
              onPressed: () => ref.read(chatControllerProvider.notifier).toggleThinking(),
            ),
            if (chat.messages.isNotEmpty)
              Tooltip(
                message: chat.messages.length > 4 && !chat.streaming
                    ? 'Context fill ($ctxPct%) — tap to compact'
                    : 'Context fill ($ctxPct%)',
                child: InkWell(
                  borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                  onTap: chat.messages.length > 4 && !chat.streaming && !chat.compacting
                      ? _compactChat
                      : null,
                  child: Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 8),
                    child: chat.compacting
                        ? SizedBox(
                            width: 12,
                            height: 12,
                            child: CircularProgressIndicator(
                              strokeWidth: 1.8,
                              color: c.accentPrimary,
                            ),
                          )
                        : Text(
                            '$ctxPct%',
                            style: AlbertoTypography.mono(fontSize: 10, color: ctxColor),
                          ),
                  ),
                ),
              ),
            Expanded(
              child: TextField(
                controller: _inputCtrl,
                minLines: 1,
                maxLines: 4,
                textInputAction: TextInputAction.send,
                style: TextStyle(fontSize: 14, color: c.textPrimary),
                decoration: InputDecoration(
                  hintText: 'Message $agentName…',
                  hintStyle: TextStyle(color: c.textSecondary, fontSize: 13.5),
                  border: InputBorder.none,
                  enabledBorder: InputBorder.none,
                  focusedBorder: InputBorder.none,
                  filled: false,
                  isDense: true,
                  contentPadding: const EdgeInsets.symmetric(horizontal: 6, vertical: 8),
                ),
                onSubmitted: (_) => _send(),
              ),
            ),
            const SizedBox(width: 2),
            IconButton(
              tooltip: _dictating ? 'Stop dictation' : 'Voice dictation',
              padding: EdgeInsets.zero,
              constraints: const BoxConstraints(minWidth: 34, minHeight: 34),
              icon: Icon(
                _dictating ? Icons.mic_rounded : Icons.mic_none_rounded,
                size: 19,
                color: _dictating ? c.statusDanger : c.textSecondary,
              ),
              onPressed: chat.streaming ? null : _toggleDictation,
            ),
            const SizedBox(width: 2),
            SizedBox(
              width: 34,
              height: 34,
              child: Material(
                color: canSend ? c.accentPrimary : c.borderSubtle.withValues(alpha: 0.5),
                borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                child: InkWell(
                  borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                  onTap: canSend ? _send : null,
                  child: Center(
                    child: chat.streaming
                        ? SizedBox(
                            width: 15,
                            height: 15,
                            child: CircularProgressIndicator(
                              strokeWidth: 2,
                              color: c.textOnAccent,
                            ),
                          )
                        : Icon(
                            Icons.arrow_upward_rounded,
                            size: 18,
                            color: canSend ? c.textOnAccent : c.textSecondary,
                          ),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _TypingDots extends StatefulWidget {
  const _TypingDots({required this.color});

  final Color color;

  @override
  State<_TypingDots> createState() => _TypingDotsState();
}

class _TypingDotsState extends State<_TypingDots> with SingleTickerProviderStateMixin {
  late final AnimationController _ctrl;

  @override
  void initState() {
    super.initState();
    _ctrl = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 900),
    )..repeat();
  }

  @override
  void dispose() {
    _ctrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: _ctrl,
      builder: (_, __) {
        return Row(
          mainAxisSize: MainAxisSize.min,
          children: List.generate(3, (i) {
            final phase = (_ctrl.value - i * 0.2) % 1.0;
            final opacity = phase < 0.5 ? 0.3 + phase * 1.4 : 1.0 - (phase - 0.5) * 1.4;
            return Container(
              width: 6,
              height: 6,
              margin: EdgeInsets.only(right: i < 2 ? 4 : 0),
              decoration: BoxDecoration(
                color: widget.color.withValues(alpha: opacity.clamp(0.25, 1.0)),
                shape: BoxShape.circle,
              ),
            );
          }),
        );
      },
    );
  }
}

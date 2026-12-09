import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_markdown/flutter_markdown.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import 'chat_controller.dart';

/// Butler & direct-bot SSE chat screen with file upload & native OS dictation input (P6-03).
class ChatScreen extends ConsumerStatefulWidget {
  const ChatScreen({super.key, this.initialAgentId});

  final String? initialAgentId;

  @override
  ConsumerState<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends ConsumerState<ChatScreen> {
  final _inputCtrl = TextEditingController();
  final _pendingAttachments = <String>[];

  @override
  void initState() {
    super.initState();
    if (widget.initialAgentId != null && widget.initialAgentId!.isNotEmpty) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        ref.read(chatControllerProvider.notifier).selectAgent(widget.initialAgentId!);
      });
    }
  }

  @override
  void dispose() {
    _inputCtrl.dispose();
    super.dispose();
  }

  Future<void> _pickAndUpload() async {
    final result = await FilePicker.platform.pickFiles(withData: true);
    final file = result?.files.firstOrNull;
    if (file == null || file.bytes == null) return;
    final fileId = await ref.read(apiClientProvider).uploadFile(
          bytes: file.bytes!,
          filename: file.name,
        );
    if (fileId.isNotEmpty && mounted) {
      setState(() => _pendingAttachments.add(fileId));
    }
  }

  Future<void> _send() async {
    final text = _inputCtrl.text;
    if (text.trim().isEmpty) return;
    final attachments = List<String>.from(_pendingAttachments);
    _inputCtrl.clear();
    setState(() => _pendingAttachments.clear());
    await ref
        .read(chatControllerProvider.notifier)
        .sendMessage(text, attachmentIds: attachments);
  }

  @override
  Widget build(BuildContext context) {
    final session = ref.watch(sessionProvider);
    final chat = ref.watch(chatControllerProvider);
    final c = context.albertoColors;

    final chattable = session.agents.where((a) => !a.isMinion).toList();

    return Column(
      children: [
        Container(
          padding: const EdgeInsets.symmetric(
            horizontal: AlbertoSpacing.s3,
            vertical: AlbertoSpacing.s2,
          ),
          decoration: BoxDecoration(
            color: c.bgSurface,
            border: Border(bottom: BorderSide(color: c.borderSubtle)),
          ),
          child: Row(
            children: [
              Expanded(
                child: DropdownButtonHideUnderline(
                  child: DropdownButton<String>(
                    isDense: true,
                    value: chattable.any((a) => a.id == chat.agentId)
                        ? chat.agentId
                        : (chattable.isNotEmpty ? chattable.first.id : null),
                    hint: const Text('Butler Master'),
                    items: [
                      for (final a in chattable)
                        DropdownMenuItem(value: a.id, child: Text(a.name)),
                    ],
                    onChanged: (v) {
                      if (v != null) {
                        ref.read(chatControllerProvider.notifier).selectAgent(v);
                      }
                    },
                  ),
                ),
              ),
              IconButton(
                tooltip: 'Catch up missed messages',
                icon: const Icon(Icons.sync, size: 18),
                onPressed: () => ref.read(chatControllerProvider.notifier).catchUpDelta(),
              ),
            ],
          ),
        ),
        Expanded(
          child: ListView.builder(
            padding: const EdgeInsets.all(AlbertoSpacing.s3),
            itemCount: chat.messages.length,
            itemBuilder: (context, idx) {
              final msg = chat.messages[idx];
              final isUser = msg.role == 'user';
              return Align(
                alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
                child: Container(
                  margin: const EdgeInsets.only(bottom: AlbertoSpacing.s2),
                  padding: const EdgeInsets.all(AlbertoSpacing.s3),
                  constraints: const BoxConstraints(maxWidth: 320),
                  decoration: BoxDecoration(
                    color: isUser ? c.accentPrimary : c.bgSurface,
                    borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
                    border: isUser ? null : Border.all(color: c.borderSubtle),
                  ),
                  child: isUser
                      ? Text(msg.content, style: const TextStyle(color: Colors.white))
                      : MarkdownBody(
                          data: msg.content.isEmpty && msg.streaming ? '...' : msg.content,
                          selectable: true,
                        ),
                ),
              );
            },
          ),
        ),
        if (_pendingAttachments.isNotEmpty)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: AlbertoSpacing.s3),
            child: Align(
              alignment: Alignment.centerLeft,
              child: Text(
                '${_pendingAttachments.length} attachment(s) queued',
                style: TextStyle(fontSize: 11, color: c.textSecondary),
              ),
            ),
          ),
        Container(
          padding: const EdgeInsets.all(AlbertoSpacing.s2),
          decoration: BoxDecoration(
            color: c.bgSurface,
            border: Border(top: BorderSide(color: c.borderSubtle)),
          ),
          child: Row(
            children: [
              IconButton(
                tooltip: 'Attach file',
                icon: const Icon(Icons.attach_file, size: 20),
                onPressed: chat.streaming ? null : _pickAndUpload,
              ),
              Expanded(
                child: TextField(
                  controller: _inputCtrl,
                  minLines: 1,
                  maxLines: 4,
                  textInputAction: TextInputAction.send,
                  decoration: const InputDecoration(
                    hintText: 'Message or dictate to Butler...',
                  ),
                  onSubmitted: (_) => _send(),
                ),
              ),
              const SizedBox(width: AlbertoSpacing.s2),
              FilledButton(
                onPressed: chat.streaming ? null : _send,
                child: const Icon(Icons.send, size: 18),
              ),
            ],
          ),
        ),
      ],
    );
  }
}

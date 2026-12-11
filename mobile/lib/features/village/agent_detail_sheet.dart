import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../api/models.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../../shared/widgets/status_badge.dart';

/// Bottom sheet for 0-hop chat, per-bot LLM model picker, and restart (P6-04).
class AgentDetailSheet extends ConsumerStatefulWidget {
  const AgentDetailSheet({super.key, required this.agent});

  final AgentSummary agent;

  @override
  ConsumerState<AgentDetailSheet> createState() => _AgentDetailSheetState();
}

class _AgentDetailSheetState extends ConsumerState<AgentDetailSheet> {
  List<LlmEndpointItem> _endpoints = const [];
  String? _selectedEndpointId;
  late final TextEditingController _modelCtrl;
  late final TextEditingController _soulCtrl;
  bool _saving = false;
  bool _savingSoul = false;

  @override
  void initState() {
    super.initState();
    _selectedEndpointId = widget.agent.llmEndpointId;
    _modelCtrl = TextEditingController(text: widget.agent.modelName ?? '');
    _soulCtrl = TextEditingController();
    _loadEndpoints();
    _loadSoul();
  }

  @override
  void dispose() {
    _modelCtrl.dispose();
    _soulCtrl.dispose();
    super.dispose();
  }

  Future<void> _loadSoul() async {
    try {
      final text = await ref.read(apiClientProvider).getAgentSoul(widget.agent.id);
      if (!mounted) return;
      _soulCtrl.text = text;
    } catch (_) {}
  }

  Future<void> _saveSoul() async {
    setState(() => _savingSoul = true);
    try {
      await ref.read(apiClientProvider).updateAgentSoul(widget.agent.id, _soulCtrl.text);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Saved soul.md'), duration: Duration(seconds: 1)),
        );
      }
    } finally {
      if (mounted) setState(() => _savingSoul = false);
    }
  }

  Future<void> _loadEndpoints() async {
    try {
      final list = await ref.read(apiClientProvider).listLlmEndpoints();
      if (!mounted) return;
      setState(() {
        _endpoints = list;
        _selectedEndpointId ??= list.isNotEmpty ? list.first.id : null;
      });
    } catch (_) {}
  }

  Future<void> _saveRuntime() async {
    final ep = _selectedEndpointId;
    final model = _modelCtrl.text.trim();
    if (ep == null || model.isEmpty) return;
    setState(() => _saving = true);
    try {
      await ref.read(apiClientProvider).patchAgentRuntime(
            agentId: widget.agent.id,
            llmEndpointId: ep,
            modelName: model,
          );
      await ref.read(sessionProvider.notifier).syncBootstrap();
      if (mounted) Navigator.of(context).pop();
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _restart() async {
    setState(() => _saving = true);
    try {
      await ref.read(apiClientProvider).agentLifecycleAction(widget.agent.id, 'restart');
      await ref.read(sessionProvider.notifier).syncBootstrap();
      if (mounted) Navigator.of(context).pop();
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;
    return Padding(
      padding: EdgeInsets.only(
        left: AlbertoSpacing.s4,
        right: AlbertoSpacing.s4,
        top: AlbertoSpacing.s4,
        bottom: MediaQuery.of(context).viewInsets.bottom + AlbertoSpacing.s4,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(
                widget.agent.name,
                style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700),
              ),
              StatusBadge(
                label: widget.agent.status,
                tone: StatusBadge.toneFromAgentStatus(widget.agent.status),
              ),
            ],
          ),
          if (widget.agent.summary.isNotEmpty) ...[
            const SizedBox(height: AlbertoSpacing.s1),
            Text(widget.agent.summary, style: TextStyle(fontSize: 12, color: c.textSecondary)),
          ],
          const SizedBox(height: AlbertoSpacing.s4),
          if (_endpoints.isNotEmpty)
            DropdownButtonFormField<String>(
              initialValue: _endpoints.any((e) => e.id == _selectedEndpointId)
                  ? _selectedEndpointId
                  : _endpoints.first.id,
              decoration: const InputDecoration(labelText: 'LLM Endpoint'),
              items: [
                for (final ep in _endpoints)
                  DropdownMenuItem(value: ep.id, child: Text(ep.displayName)),
              ],
              onChanged: (v) => setState(() => _selectedEndpointId = v),
            ),
          const SizedBox(height: AlbertoSpacing.s3),
          TextField(
            controller: _modelCtrl,
            decoration: const InputDecoration(labelText: 'Model Name'),
          ),
          const SizedBox(height: AlbertoSpacing.s3),
          ExpansionTile(
            tilePadding: EdgeInsets.zero,
            title: const Text('Soul (soul.md)', style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
            children: [
              TextField(
                controller: _soulCtrl,
                maxLines: 6,
                style: const TextStyle(fontFamily: 'monospace', fontSize: 11.5),
                decoration: const InputDecoration(
                  hintText: 'YAML traits + Markdown personality…',
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: AlbertoSpacing.s2),
              Align(
                alignment: Alignment.centerRight,
                child: FilledButton.tonal(
                  onPressed: _savingSoul ? null : _saveSoul,
                  child: Text(_savingSoul ? 'Saving…' : 'Save soul.md'),
                ),
              ),
            ],
          ),
          const SizedBox(height: AlbertoSpacing.s4),
          Row(
            children: [
              if (!widget.agent.isMinion)
                Expanded(
                  child: FilledButton(
                    onPressed: () {
                      Navigator.of(context).pop();
                      context.go('/chat?agent=${widget.agent.id}');
                    },
                    child: const Text('Open Chat'),
                  ),
                ),
              if (!widget.agent.isMinion) const SizedBox(width: AlbertoSpacing.s2),
              Expanded(
                child: OutlinedButton(
                  onPressed: _saving ? null : _saveRuntime,
                  child: const Text('Save Model'),
                ),
              ),
              const SizedBox(width: AlbertoSpacing.s2),
              IconButton(
                tooltip: 'Restart Worker',
                onPressed: _saving ? null : _restart,
                icon: const Icon(Icons.refresh),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../api/models.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../../shared/widgets/status_badge.dart';
import '../../shared/widgets/surface_card.dart';

/// 1-Tap HITL Approvals (with anti-TOCTOU tool_args_hash) & Conversational Schedules (P6-04).
class ApprovalsScreen extends ConsumerStatefulWidget {
  const ApprovalsScreen({super.key});

  @override
  ConsumerState<ApprovalsScreen> createState() => _ApprovalsScreenState();
}

class _ApprovalsScreenState extends ConsumerState<ApprovalsScreen> {
  int _tab = 0;
  List<ScheduleItem> _schedules = const [];
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _loadSchedules();
  }

  Future<void> _loadSchedules() async {
    try {
      final list = await ref.read(apiClientProvider).listSchedules();
      if (mounted) setState(() => _schedules = list);
    } catch (_) {}
  }

  Future<void> _decide(ApprovalItem item, String decision) async {
    setState(() => _busy = true);
    try {
      await ref.read(apiClientProvider).decideApproval(
            approvalId: item.id,
            decision: decision,
            toolArgsHash: item.toolArgsHash,
          );
      await ref.read(sessionProvider.notifier).syncBootstrap();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final session = ref.watch(sessionProvider);
    final c = context.albertoColors;

    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.all(AlbertoSpacing.s3),
          child: SegmentedButton<int>(
            segments: [
              ButtonSegment(
                value: 0,
                label: Text('Approvals (${session.pendingApprovals.length})'),
              ),
              ButtonSegment(
                value: 1,
                label: Text('Schedules (${_schedules.length})'),
              ),
            ],
            selected: {_tab},
            onSelectionChanged: (v) => setState(() => _tab = v.first),
          ),
        ),
        Expanded(
          child: RefreshIndicator(
            onRefresh: () async {
              await ref.read(sessionProvider.notifier).syncBootstrap();
              await _loadSchedules();
            },
            child: _tab == 0
                ? _buildApprovalsList(session.pendingApprovals, c)
                : _buildSchedulesList(_schedules, c),
          ),
        ),
      ],
    );
  }

  Widget _buildApprovalsList(List<ApprovalItem> items, AlbertoColors c) {
    if (items.isEmpty) {
      return ListView(
        padding: const EdgeInsets.all(AlbertoSpacing.s3),
        children: [
          SurfaceCard(
            child: Text(
              'No pending HITL approvals.',
              style: TextStyle(fontSize: 13, color: c.textSecondary),
            ),
          ),
        ],
      );
    }
    return ListView.separated(
      padding: const EdgeInsets.all(AlbertoSpacing.s3),
      itemCount: items.length,
      separatorBuilder: (_, __) => const SizedBox(height: AlbertoSpacing.s2),
      itemBuilder: (context, i) {
        final item = items[i];
        return SurfaceCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Text(
                    item.toolName,
                    style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14),
                  ),
                  StatusBadge(label: item.agentId, tone: BadgeTone.approval),
                ],
              ),
              const SizedBox(height: AlbertoSpacing.s1),
              Text(item.summary, style: TextStyle(fontSize: 12, color: c.textSecondary)),
              const SizedBox(height: AlbertoSpacing.s3),
              Row(
                children: [
                  Expanded(
                    child: FilledButton(
                      onPressed: _busy ? null : () => _decide(item, 'approved'),
                      child: const Text('Approve'),
                    ),
                  ),
                  const SizedBox(width: AlbertoSpacing.s2),
                  Expanded(
                    child: OutlinedButton(
                      onPressed: _busy ? null : () => _decide(item, 'denied'),
                      child: Text('Deny', style: TextStyle(color: c.statusDanger)),
                    ),
                  ),
                ],
              ),
            ],
          ),
        );
      },
    );
  }

  Widget _buildSchedulesList(List<ScheduleItem> items, AlbertoColors c) {
    if (items.isEmpty) {
      return ListView(
        padding: const EdgeInsets.all(AlbertoSpacing.s3),
        children: [
          SurfaceCard(
            child: Text(
              'No active schedules — ask Butler Master in Chat to create reminders.',
              style: TextStyle(fontSize: 13, color: c.textSecondary),
            ),
          ),
        ],
      );
    }
    return ListView.separated(
      padding: const EdgeInsets.all(AlbertoSpacing.s3),
      itemCount: items.length,
      separatorBuilder: (_, __) => const SizedBox(height: AlbertoSpacing.s2),
      itemBuilder: (context, i) {
        final s = items[i];
        return SurfaceCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Expanded(
                    child: Text(
                      s.title,
                      style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14),
                    ),
                  ),
                  StatusBadge(
                    label: s.status,
                    tone: s.status == 'active' ? BadgeTone.online : BadgeTone.offline,
                  ),
                ],
              ),
              const SizedBox(height: 4),
              Text(
                s.cronExpr ?? s.runAt ?? s.scheduleKind,
                style: TextStyle(fontSize: 11, color: c.textSecondary),
              ),
              const SizedBox(height: 4),
              Text(s.promptOrMessage, style: const TextStyle(fontSize: 12)),
            ],
          ),
        );
      },
    );
  }
}

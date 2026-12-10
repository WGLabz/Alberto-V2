import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import '../../api/models.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../../shared/widgets/segmented_control.dart';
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
  bool _loadingSchedules = true;
  String? _decidingId;

  @override
  void initState() {
    super.initState();
    _loadSchedules();
  }

  Future<void> _loadSchedules() async {
    try {
      final list = await ref.read(apiClientProvider).listSchedules();
      if (mounted) {
        setState(() {
          _schedules = list;
          _loadingSchedules = false;
        });
      }
    } catch (_) {
      if (mounted) setState(() => _loadingSchedules = false);
    }
  }

  Future<void> _refresh() async {
    await Future.wait([
      ref.read(sessionProvider.notifier).syncBootstrap(),
      _loadSchedules(),
    ]);
  }

  Future<void> _decide(ApprovalItem item, String decision) async {
    setState(() => _decidingId = item.id);
    try {
      await ref.read(apiClientProvider).decideApproval(
            approvalId: item.id,
            decision: decision,
            toolArgsHash: item.toolArgsHash,
          );
      await ref.read(sessionProvider.notifier).syncBootstrap();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              decision == 'approved'
                  ? 'Approved ${item.toolName}'
                  : 'Denied ${item.toolName}',
            ),
            duration: const Duration(seconds: 2),
          ),
        );
      }
    } catch (err) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Failed to submit decision: $err')),
        );
      }
    } finally {
      if (mounted) setState(() => _decidingId = null);
    }
  }

  String _formatTimestamp(String iso) {
    if (iso.isEmpty) return '';
    final dt = DateTime.tryParse(iso)?.toLocal();
    if (dt == null) return '';
    return DateFormat('MMM d, HH:mm').format(dt);
  }

  @override
  Widget build(BuildContext context) {
    final session = ref.watch(sessionProvider);
    final c = context.albertoColors;

    return Container(
      color: c.bgCanvas,
      child: Column(
        children: [
          Container(
            padding: const EdgeInsets.fromLTRB(
              AlbertoSpacing.s3,
              AlbertoSpacing.s2,
              AlbertoSpacing.s3,
              AlbertoSpacing.s2,
            ),
            decoration: BoxDecoration(
              color: c.bgSurface,
              border: Border(bottom: BorderSide(color: c.borderSubtle)),
            ),
            child: AlbertoSegmentedControl<int>(
              value: _tab,
              onChanged: (v) => setState(() => _tab = v),
              options: [
                SegmentOption(
                  value: 0,
                  label: 'Approvals',
                  icon: Icons.verified_user_outlined,
                  count: session.pendingApprovals.length,
                ),
                SegmentOption(
                  value: 1,
                  label: 'Schedules',
                  icon: Icons.schedule_outlined,
                  count: _schedules.length,
                ),
              ],
            ),
          ),
          Expanded(
            child: RefreshIndicator(
              onRefresh: _refresh,
              child: _tab == 0
                  ? _buildApprovalsList(session.pendingApprovals, c)
                  : _buildSchedulesList(_schedules, c),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildEmptyState({
    required IconData icon,
    required Color iconColor,
    required String title,
    required String subtitle,
    required AlbertoColors c,
  }) {
    return LayoutBuilder(
      builder: (context, constraints) => SingleChildScrollView(
        physics: const AlwaysScrollableScrollPhysics(),
        child: ConstrainedBox(
          constraints: BoxConstraints(minHeight: constraints.maxHeight),
          child: Center(
            child: Padding(
              padding: const EdgeInsets.all(AlbertoSpacing.s6),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Container(
                    width: 48,
                    height: 48,
                    decoration: BoxDecoration(
                      color: iconColor.withValues(alpha: 0.14),
                      shape: BoxShape.circle,
                      border: Border.all(color: iconColor.withValues(alpha: 0.35)),
                    ),
                    child: Icon(icon, size: 22, color: iconColor),
                  ),
                  const SizedBox(height: AlbertoSpacing.s3),
                  Text(
                    title,
                    style: TextStyle(
                      fontSize: 15,
                      fontWeight: FontWeight.w600,
                      color: c.textPrimary,
                    ),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    subtitle,
                    textAlign: TextAlign.center,
                    style: TextStyle(
                      fontSize: 12.5,
                      height: 1.4,
                      color: c.textSecondary,
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildApprovalsList(List<ApprovalItem> items, AlbertoColors c) {
    if (items.isEmpty) {
      return _buildEmptyState(
        icon: Icons.check_circle_outline,
        iconColor: c.statusOnline,
        title: 'All clear',
        subtitle: 'No pending approvals. High-risk tool actions will pause here for your review.',
        c: c,
      );
    }
    return ListView.separated(
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.all(AlbertoSpacing.s3),
      itemCount: items.length,
      separatorBuilder: (_, __) => const SizedBox(height: AlbertoSpacing.s3),
      itemBuilder: (context, i) {
        final item = items[i];
        final busy = _decidingId == item.id;
        final time = _formatTimestamp(item.createdAt);

        return SurfaceCard(
          padding: EdgeInsets.zero,
          child: ClipRRect(
            borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
            child: Container(
              decoration: BoxDecoration(
                border: Border(left: BorderSide(color: c.statusApproval, width: 3)),
              ),
              padding: const EdgeInsets.all(AlbertoSpacing.s3),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Icon(Icons.shield_outlined, size: 16, color: c.statusApproval),
                      const SizedBox(width: 6),
                      Expanded(
                        child: Text(
                          item.toolName,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(
                            fontFamily: 'monospace',
                            fontWeight: FontWeight.w600,
                            fontSize: 13.5,
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      StatusBadge(label: item.agentId, tone: BadgeTone.approval),
                    ],
                  ),
                  if (time.isNotEmpty) ...[
                    const SizedBox(height: 4),
                    Text(
                      'Requested $time',
                      style: TextStyle(fontSize: 11, color: c.textSecondary),
                    ),
                  ],
                  if (item.summary.isNotEmpty) ...[
                    const SizedBox(height: AlbertoSpacing.s2),
                    Container(
                      width: double.infinity,
                      padding: const EdgeInsets.all(10),
                      decoration: BoxDecoration(
                        color: c.bgElevated,
                        borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                        border: Border.all(color: c.borderSubtle),
                      ),
                      child: SelectableText(
                        item.summary,
                        style: TextStyle(
                          fontFamily: 'monospace',
                          fontSize: 12,
                          height: 1.4,
                          color: c.textPrimary,
                        ),
                      ),
                    ),
                  ],
                  const SizedBox(height: AlbertoSpacing.s3),
                  Row(
                    children: [
                      Expanded(
                        child: OutlinedButton.icon(
                          style: OutlinedButton.styleFrom(
                            side: BorderSide(color: c.statusDanger.withValues(alpha: 0.5)),
                            foregroundColor: c.statusDanger,
                          ),
                          onPressed: busy ? null : () => _decide(item, 'denied'),
                          icon: const Icon(Icons.close, size: 16),
                          label: const Text('Deny'),
                        ),
                      ),
                      const SizedBox(width: AlbertoSpacing.s2),
                      Expanded(
                        child: FilledButton.icon(
                          onPressed: busy ? null : () => _decide(item, 'approved'),
                          icon: busy
                              ? const SizedBox(
                                  width: 14,
                                  height: 14,
                                  child: CircularProgressIndicator(
                                    strokeWidth: 2,
                                    color: Colors.white,
                                  ),
                                )
                              : const Icon(Icons.check, size: 16),
                          label: const Text('Approve'),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
        );
      },
    );
  }

  Widget _buildSchedulesList(List<ScheduleItem> items, AlbertoColors c) {
    if (_loadingSchedules && items.isEmpty) {
      return const Center(child: CircularProgressIndicator());
    }
    if (items.isEmpty) {
      return _buildEmptyState(
        icon: Icons.schedule_outlined,
        iconColor: c.accentPrimary,
        title: 'No active schedules',
        subtitle: 'Ask Butler Master in Chat to create reminders or recurring tasks.',
        c: c,
      );
    }
    return ListView.separated(
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.all(AlbertoSpacing.s3),
      itemCount: items.length,
      separatorBuilder: (_, __) => const SizedBox(height: AlbertoSpacing.s2),
      itemBuilder: (context, i) {
        final s = items[i];
        final scheduleLabel = s.cronExpr ??
            (s.runAt != null && s.runAt!.isNotEmpty ? _formatTimestamp(s.runAt!) : s.scheduleKind);

        return SurfaceCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      s.title,
                      style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14),
                    ),
                  ),
                  const SizedBox(width: 8),
                  StatusBadge(
                    label: s.status,
                    tone: s.status == 'active' ? BadgeTone.online : BadgeTone.offline,
                  ),
                ],
              ),
              const SizedBox(height: 6),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                decoration: BoxDecoration(
                  color: c.bgElevated,
                  borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                  border: Border.all(color: c.borderSubtle),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(Icons.access_time, size: 12, color: c.textSecondary),
                    const SizedBox(width: 5),
                    Text(
                      scheduleLabel,
                      style: TextStyle(
                        fontFamily: 'monospace',
                        fontSize: 11,
                        color: c.textSecondary,
                      ),
                    ),
                  ],
                ),
              ),
              if (s.promptOrMessage.isNotEmpty) ...[
                const SizedBox(height: 8),
                Text(
                  s.promptOrMessage,
                  style: TextStyle(
                    fontSize: 12.5,
                    height: 1.4,
                    color: c.textPrimary,
                  ),
                ),
              ],
            ],
          ),
        );
      },
    );
  }
}

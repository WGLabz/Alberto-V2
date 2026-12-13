import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import '../../api/models.dart';
import '../../shared/error_mapper.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../../shared/widgets/segmented_control.dart';
import '../../shared/widgets/status_badge.dart';
import '../../shared/widgets/surface_card.dart';

/// Dedicated Human-in-the-Loop (HITL) Approval Center with Pending & History views,
/// structured argument inspection, live TTL countdown, and anti-TOCTOU SHA-256 verification.
class ApprovalsScreen extends ConsumerStatefulWidget {
  const ApprovalsScreen({super.key});

  @override
  ConsumerState<ApprovalsScreen> createState() => _ApprovalsScreenState();
}

class _ApprovalsScreenState extends ConsumerState<ApprovalsScreen> {
  int _tab = 0; // 0 = Pending, 1 = History
  List<ApprovalItem> _allApprovals = const [];
  bool _loading = true;
  String? _decidingId;
  Timer? _tickTimer;

  @override
  void initState() {
    super.initState();
    _loadApprovals();
    // Tick every 30s so pending TTL countdowns stay accurate.
    _tickTimer = Timer.periodic(const Duration(seconds: 30), (_) {
      if (mounted && _tab == 0) setState(() {});
    });
  }

  @override
  void dispose() {
    _tickTimer?.cancel();
    super.dispose();
  }

  Future<void> _loadApprovals() async {
    try {
      final list = await ref.read(apiClientProvider).listApprovals(status: null);
      if (mounted) {
        setState(() {
          _allApprovals = list;
          _loading = false;
        });
      }
    } catch (_) {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _refresh() async {
    await Future.wait([
      ref.read(sessionProvider.notifier).syncBootstrap(),
      _loadApprovals(),
    ]);
  }

  Future<void> _decide(ApprovalItem item, String decision) async {
    setState(() => _decidingId = item.id);
    try {
      final res = await ref.read(apiClientProvider).decideApproval(
            approvalId: item.id,
            decision: decision,
            toolArgsHash: item.toolArgsHash,
          );
      await _refresh();
      if (!mounted) return;
      final resumeErr = (res['resume_error'] ?? '').toString().trim();
      final reply = (res['reply'] ?? '').toString().trim();
      String message;
      if (resumeErr.isNotEmpty) {
        message = decision == 'approved'
            ? 'Approved ${item.toolName}, but resume failed: $resumeErr'
            : 'Denied ${item.toolName}';
      } else if (reply.isNotEmpty) {
        message = decision == 'approved'
            ? 'Approved ${item.toolName} · Agent resumed'
            : 'Denied ${item.toolName} · Agent notified';
      } else {
        message = decision == 'approved'
            ? 'Approved ${item.toolName}'
            : 'Denied ${item.toolName}';
      }
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(message), duration: const Duration(seconds: 3)),
      );
    } catch (err) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(mapApiError(err))),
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
    final now = DateTime.now();
    if (dt.year == now.year && dt.month == now.month && dt.day == now.day) {
      return DateFormat('HH:mm').format(dt);
    }
    return DateFormat('MMM d, HH:mm').format(dt);
  }

  ({String label, bool urgent})? _expiryInfo(String iso) {
    if (iso.isEmpty) return null;
    final exp = DateTime.tryParse(iso)?.toLocal();
    if (exp == null) return null;
    final diff = exp.difference(DateTime.now());
    if (diff.isNegative) return (label: 'Expired', urgent: true);
    if (diff.inMinutes < 1) return (label: 'Expires <1m', urgent: true);
    if (diff.inMinutes < 60) {
      return (label: 'Expires in ${diff.inMinutes}m', urgent: diff.inMinutes <= 2);
    }
    return (label: 'Expires in ${diff.inHours}h', urgent: false);
  }

  String _formatArgValue(dynamic value) {
    if (value == null) return 'null';
    if (value is String) return value;
    if (value is num || value is bool) return value.toString();
    try {
      return jsonEncode(value);
    } catch (_) {
      return value.toString();
    }
  }

  void _showPayloadSheet(ApprovalItem item) {
    final c = context.albertoColors;
    final prettyPayload = item.toolArgs.isNotEmpty
        ? const JsonEncoder.withIndent('  ').convert(item.toolArgs)
        : (item.summary.isNotEmpty ? item.summary : '(no arguments)');

    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (ctx) => SafeArea(
        child: ConstrainedBox(
          constraints: BoxConstraints(
            maxHeight: MediaQuery.sizeOf(ctx).height * 0.72,
          ),
          child: Padding(
            padding: const EdgeInsets.fromLTRB(
              AlbertoSpacing.s4,
              0,
              AlbertoSpacing.s4,
              AlbertoSpacing.s4,
            ),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  item.toolName,
                  style: AlbertoTypography.mono(
                    fontSize: 14,
                    fontWeight: FontWeight.w600,
                    color: c.textPrimary,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  '${item.displayAgent} · SHA-256 ${_shortHash(item.toolArgsHash)}',
                  style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                ),
                const SizedBox(height: AlbertoSpacing.s3),
                Flexible(
                  child: SingleChildScrollView(
                    child: Container(
                      width: double.infinity,
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: c.bgElevated,
                        borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                        border: Border.all(color: c.borderSubtle),
                      ),
                      child: SelectableText(
                        prettyPayload,
                        style: AlbertoTypography.mono(
                          fontSize: 12,
                          height: 1.45,
                          color: c.textPrimary,
                        ),
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  String _shortHash(String hash) {
    if (hash.isEmpty) return '—';
    return hash.length > 10 ? '${hash.substring(0, 10)}…' : hash;
  }

  String _decidedByLabel(String raw) {
    if (raw.isEmpty) return '';
    return raw.split(':').first;
  }

  @override
  Widget build(BuildContext context) {
    final session = ref.watch(sessionProvider);
    final c = context.albertoColors;

    // Prefer detailed items from /api/v1/approvals, falling back to live bootstrap pending list.
    final pendingFromApi = _allApprovals.where((a) => a.status == 'pending').toList();
    final pendingItems = pendingFromApi.isNotEmpty || !_loading
        ? pendingFromApi
        : session.pendingApprovals;
    final historyItems = _allApprovals.where((a) => a.status != 'pending').toList();

    return Container(
      color: c.bgCanvas,
      child: Column(
        children: [
          Container(
            height: 44,
            padding: const EdgeInsets.symmetric(horizontal: AlbertoSpacing.s3),
            decoration: BoxDecoration(
              color: c.bgSurface,
              border: Border(bottom: BorderSide(color: c.borderSubtle, width: 1)),
            ),
            child: Row(
              children: [
                Icon(Icons.verified_user_outlined, size: 16, color: c.statusApproval),
                const SizedBox(width: 6),
                Expanded(
                  child: Text(
                    'HITL Approvals',
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: 14,
                      fontWeight: FontWeight.w600,
                      letterSpacing: -0.2,
                      color: c.textPrimary,
                    ),
                  ),
                ),
              ],
            ),
          ),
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
                  label: 'Pending',
                  icon: Icons.pending_actions_outlined,
                  count: pendingItems.length,
                ),
                SegmentOption(
                  value: 1,
                  label: 'History',
                  icon: Icons.history_rounded,
                  count: historyItems.length,
                ),
              ],
            ),
          ),
          Expanded(
            child: RefreshIndicator(
              onRefresh: _refresh,
              child: _tab == 0
                  ? _buildPendingList(pendingItems, c)
                  : _buildHistoryList(historyItems, c),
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

  Widget _buildArgsPreview(ApprovalItem item, AlbertoColors c) {
    if (item.toolArgs.isNotEmpty) {
      final entries = item.toolArgs.entries.toList();
      final visible = entries.take(4).toList();
      final hasMore = entries.length > 4 ||
          visible.any((e) => _formatArgValue(e.value).length > 80);

      return Container(
        width: double.infinity,
        padding: const EdgeInsets.all(10),
        decoration: BoxDecoration(
          color: c.bgElevated,
          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
          border: Border.all(color: c.borderSubtle),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            for (var i = 0; i < visible.length; i++) ...[
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  SizedBox(
                    width: 86,
                    child: Text(
                      visible[i].key,
                      overflow: TextOverflow.ellipsis,
                      style: AlbertoTypography.mono(
                        fontSize: 11,
                        color: c.textSecondary,
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      _formatArgValue(visible[i].value),
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: AlbertoTypography.mono(
                        fontSize: 11.5,
                        color: c.textPrimary,
                      ),
                    ),
                  ),
                ],
              ),
              if (i < visible.length - 1) const SizedBox(height: 5),
            ],
            if (hasMore) ...[
              const SizedBox(height: 6),
              InkWell(
                onTap: () => _showPayloadSheet(item),
                child: Text(
                  entries.length > 4
                      ? 'View all ${entries.length} parameters…'
                      : 'Inspect full payload…',
                  style: TextStyle(
                    fontSize: 11.5,
                    fontWeight: FontWeight.w500,
                    color: c.accentPrimary,
                  ),
                ),
              ),
            ],
          ],
        ),
      );
    }

    if (item.summary.isNotEmpty) {
      return Container(
        width: double.infinity,
        padding: const EdgeInsets.all(10),
        decoration: BoxDecoration(
          color: c.bgElevated,
          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
          border: Border.all(color: c.borderSubtle),
        ),
        child: SelectableText(
          item.summary,
          style: AlbertoTypography.mono(
            fontSize: 11.5,
            height: 1.4,
            color: c.textPrimary,
          ),
        ),
      );
    }

    return const SizedBox.shrink();
  }

  Widget _buildPendingList(List<ApprovalItem> items, AlbertoColors c) {
    if (_loading && items.isEmpty) {
      return const Center(
        child: SizedBox(
          width: 22,
          height: 22,
          child: CircularProgressIndicator(strokeWidth: 2),
        ),
      );
    }
    if (items.isEmpty) {
      return _buildEmptyState(
        icon: Icons.verified_user_outlined,
        iconColor: c.statusOnline,
        title: 'All clear',
        subtitle:
            'No pending HITL approvals. High-risk or write tool actions pause here for your review before executing.',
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
        final expiry = _expiryInfo(item.expiresAt);

        return SurfaceCard(
          accentLeftColor: c.statusApproval,
          padding: const EdgeInsets.all(AlbertoSpacing.s3),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Icon(Icons.shield_outlined, size: 15, color: c.statusApproval),
                  const SizedBox(width: 6),
                  Expanded(
                    child: Text(
                      item.toolName,
                      overflow: TextOverflow.ellipsis,
                      style: AlbertoTypography.mono(
                        fontSize: 13,
                        fontWeight: FontWeight.w600,
                        color: c.textPrimary,
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  StatusBadge(label: item.displayAgent, tone: BadgeTone.approval),
                ],
              ),
              const SizedBox(height: 6),
              Wrap(
                spacing: 8,
                runSpacing: 4,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  if (time.isNotEmpty)
                    Text(
                      'Requested $time',
                      style: TextStyle(fontSize: 11, color: c.textSecondary),
                    ),
                  if (expiry != null)
                    Container(
                      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                      decoration: BoxDecoration(
                        color: (expiry.urgent ? c.statusDanger : c.statusApproval)
                            .withValues(alpha: 0.12),
                        borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                      ),
                      child: Text(
                        expiry.label,
                        style: TextStyle(
                          fontSize: 10.5,
                          fontWeight: FontWeight.w600,
                          color: expiry.urgent ? c.statusDanger : c.statusApproval,
                        ),
                      ),
                    ),
                ],
              ),
              if (item.reason.isNotEmpty) ...[
                const SizedBox(height: AlbertoSpacing.s2),
                Text(
                  item.reason,
                  style: TextStyle(fontSize: 12.5, height: 1.4, color: c.textPrimary),
                ),
              ],
              if (item.toolArgs.isNotEmpty || item.summary.isNotEmpty) ...[
                const SizedBox(height: AlbertoSpacing.s2),
                _buildArgsPreview(item, c),
              ],
              const SizedBox(height: AlbertoSpacing.s3),
              Row(
                children: [
                  Expanded(
                    child: OutlinedButton.icon(
                      style: OutlinedButton.styleFrom(
                        side: BorderSide(color: c.statusDanger.withValues(alpha: 0.45)),
                        foregroundColor: c.statusDanger,
                      ),
                      onPressed: busy ? null : () => _decide(item, 'denied'),
                      icon: const Icon(Icons.close, size: 15),
                      label: const Text('Deny'),
                    ),
                  ),
                  const SizedBox(width: AlbertoSpacing.s2),
                  Expanded(
                    child: FilledButton.icon(
                      onPressed: busy ? null : () => _decide(item, 'approved'),
                      icon: busy
                          ? SizedBox(
                              width: 14,
                              height: 14,
                              child: CircularProgressIndicator(
                                strokeWidth: 2,
                                color: c.textOnAccent,
                              ),
                            )
                          : const Icon(Icons.check, size: 15),
                      label: const Text('Approve'),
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

  Widget _buildHistoryList(List<ApprovalItem> items, AlbertoColors c) {
    if (_loading && items.isEmpty) {
      return const Center(
        child: SizedBox(
          width: 22,
          height: 22,
          child: CircularProgressIndicator(strokeWidth: 2),
        ),
      );
    }
    if (items.isEmpty) {
      return _buildEmptyState(
        icon: Icons.history_rounded,
        iconColor: c.textSecondary,
        title: 'No approval history yet',
        subtitle: 'Past approved, denied, and expired HITL requests will be logged here.',
        c: c,
      );
    }
    return ListView.separated(
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.all(AlbertoSpacing.s3),
      itemCount: items.length,
      separatorBuilder: (_, __) => const SizedBox(height: AlbertoSpacing.s2),
      itemBuilder: (context, i) {
        final item = items[i];
        final tone = switch (item.status) {
          'approved' => BadgeTone.online,
          'denied' => BadgeTone.danger,
          _ => BadgeTone.offline,
        };
        final resolvedTime = _formatTimestamp(
          item.resolvedAt.isNotEmpty ? item.resolvedAt : item.createdAt,
        );
        final actor = _decidedByLabel(item.decidedBy);
        final meta = [
          item.displayAgent,
          if (resolvedTime.isNotEmpty) resolvedTime,
          if (actor.isNotEmpty) 'by $actor',
        ].join(' · ');

        return SurfaceCard(
          padding: EdgeInsets.zero,
          child: InkWell(
            borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
            onTap: () => _showPayloadSheet(item),
            child: Padding(
              padding: const EdgeInsets.all(AlbertoSpacing.s3),
              child: Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          item.toolName,
                          overflow: TextOverflow.ellipsis,
                          style: AlbertoTypography.mono(
                            fontSize: 12.5,
                            fontWeight: FontWeight.w600,
                            color: c.textPrimary,
                          ),
                        ),
                        const SizedBox(height: 3),
                        Text(
                          meta,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 8),
                  StatusBadge(label: item.status.toUpperCase(), tone: tone),
                ],
              ),
            ),
          ),
        );
      },
    );
  }
}

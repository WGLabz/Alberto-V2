import 'package:flutter/material.dart';

import '../theme.dart';

enum BadgeTone { online, working, approval, offline, danger, neutral }

/// Crisp 6px-corner status badge matching Web UI BaseBadge (never 9999px pill).
class StatusBadge extends StatelessWidget {
  const StatusBadge({
    super.key,
    required this.label,
    this.tone = BadgeTone.neutral,
  });

  final String label;
  final BadgeTone tone;

  static BadgeTone toneFromAgentStatus(String status) {
    switch (status.toLowerCase()) {
      case 'online':
      case 'active':
        return BadgeTone.online;
      case 'working':
      case 'starting':
        return BadgeTone.working;
      case 'pending_review':
      case 'pending':
      case 'approval':
        return BadgeTone.approval;
      case 'crashed':
      case 'error':
        return BadgeTone.danger;
      default:
        return BadgeTone.offline;
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;
    final Color color = switch (tone) {
      BadgeTone.online => c.statusOnline,
      BadgeTone.working => c.statusWorking,
      BadgeTone.approval => c.statusApproval,
      BadgeTone.danger => c.statusDanger,
      BadgeTone.offline => c.statusOffline,
      BadgeTone.neutral => c.textSecondary,
    };

    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: c.bgElevated,
        borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
        border: Border.all(color: tone == BadgeTone.neutral ? c.borderSubtle : color),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            width: 6,
            height: 6,
            decoration: BoxDecoration(color: color, shape: BoxShape.circle),
          ),
          const SizedBox(width: 5),
          Text(
            label,
            style: TextStyle(
              fontSize: 11,
              fontWeight: FontWeight.w500,
              color: color,
            ),
          ),
        ],
      ),
    );
  }
}

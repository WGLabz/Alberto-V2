import 'package:flutter/material.dart';

import '../theme.dart';

enum BadgeTone { online, working, approval, offline, danger, neutral }

/// Crisp 6px-corner status badge matching Web UI BaseBadge (never 9999px pill).
/// Alpha-tinted fill + subtle 32% alpha border; dot-free for neutral/offline tones.
class StatusBadge extends StatelessWidget {
  const StatusBadge({
    super.key,
    required this.label,
    this.tone = BadgeTone.neutral,
    this.showDot,
  });

  final String label;
  final BadgeTone tone;
  final bool? showDot;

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
    final bool isSemantic = tone == BadgeTone.online ||
        tone == BadgeTone.working ||
        tone == BadgeTone.approval ||
        tone == BadgeTone.danger;
    final bool renderDot = showDot ?? isSemantic;

    final Color color = switch (tone) {
      BadgeTone.online => c.statusOnline,
      BadgeTone.working => c.statusWorking,
      BadgeTone.approval => c.statusApproval,
      BadgeTone.danger => c.statusDanger,
      BadgeTone.offline => c.statusOffline,
      BadgeTone.neutral => c.textSecondary,
    };

    final Color bg = isSemantic ? color.withValues(alpha: 0.12) : c.bgElevated;
    final Color border =
        isSemantic ? color.withValues(alpha: 0.32) : c.borderSubtle;

    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
        border: Border.all(color: border, width: 1),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (renderDot) ...[
            Container(
              width: 6,
              height: 6,
              decoration: BoxDecoration(color: color, shape: BoxShape.circle),
            ),
            const SizedBox(width: 5),
          ],
          Text(
            label,
            style: TextStyle(
              fontSize: 11,
              fontWeight: FontWeight.w500,
              color: color,
              fontFeatures: const [FontFeature.tabularFigures()],
            ),
          ),
        ],
      ),
    );
  }
}

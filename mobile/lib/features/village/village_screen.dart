import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_svg/flutter_svg.dart';
import 'package:go_router/go_router.dart';

import '../../api/models.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../../shared/widgets/status_badge.dart';
import '../../shared/widgets/surface_card.dart';
import 'agent_detail_sheet.dart';

/// Compact pinch-zoomable 2D SVG Village header + live Agent Status Cards (P6-03).
class VillageScreen extends ConsumerWidget {
  const VillageScreen({super.key});

  String _buildVillageSvg(List<AgentSummary> agents, AlbertoColors c) {
    final bg = _hex(c.bgCanvas);
    final road = _hex(c.borderSubtle);
    final text = _hex(c.textPrimary);
    final accent = _hex(c.accentPrimary);

    final children = agents.where((a) => a.id != 'master').toList();
    final buf = StringBuffer()
      ..writeln('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 180">')
      ..writeln('<rect width="360" height="180" rx="8" fill="$bg"/>');

    for (var i = 0; i < children.length; i++) {
      final a = children[i];
      final col = i % 3;
      final row = i ~/ 3;
      final x = 55 + col * 125;
      final y = row == 0 ? 34 : 146;
      final stroke = _hex(_statusColor(a.status, c));
      buf
        ..writeln('<line x1="180" y1="90" x2="$x" y2="$y" stroke="$road" stroke-width="1.5" stroke-dasharray="4 3"/>')
        ..writeln('<rect x="${x - 42}" y="${y - 16}" width="84" height="32" rx="6" fill="${_hex(c.bgSurface)}" stroke="$stroke" stroke-width="1.5"/>')
        ..writeln('<text x="$x" y="${y + 4}" text-anchor="middle" font-size="9" fill="$text">${_esc(a.name)}</text>');
    }

    // Center Town Square (Butler Master)
    buf
      ..writeln('<rect x="132" y="72" width="96" height="36" rx="6" fill="${_hex(c.bgElevated)}" stroke="$accent" stroke-width="2"/>')
      ..writeln('<text x="180" y="94" text-anchor="middle" font-size="11" font-weight="600" fill="$text">Butler Master</text>')
      ..writeln('</svg>');
    return buf.toString();
  }

  static Color _statusColor(String status, AlbertoColors c) {
    return switch (StatusBadge.toneFromAgentStatus(status)) {
      BadgeTone.online => c.statusOnline,
      BadgeTone.working => c.statusWorking,
      BadgeTone.approval => c.statusApproval,
      BadgeTone.danger => c.statusDanger,
      _ => c.statusOffline,
    };
  }

  static String _hex(Color color) {
    final rgb = color.toARGB32() & 0x00FFFFFF;
    return '#${rgb.toRadixString(16).padLeft(6, '0')}';
  }

  static String _esc(String s) {
    final short = s.length > 13 ? '${s.substring(0, 12)}…' : s;
    return short.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final session = ref.watch(sessionProvider);
    final c = context.albertoColors;

    return RefreshIndicator(
      onRefresh: () => ref.read(sessionProvider.notifier).syncBootstrap(),
      child: ListView(
        padding: const EdgeInsets.all(AlbertoSpacing.s3),
        children: [
          SurfaceCard(
            padding: const EdgeInsets.all(AlbertoSpacing.s2),
            child: SizedBox(
              height: 170,
              child: InteractiveViewer(
                minScale: 0.8,
                maxScale: 3.0,
                child: SvgPicture.string(
                  _buildVillageSvg(session.agents, c),
                  fit: BoxFit.contain,
                ),
              ),
            ),
          ),
          const SizedBox(height: AlbertoSpacing.s3),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(
                'Village Roster (${session.agents.length})',
                style: Theme.of(context).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w600),
              ),
              Text(
                'Event #${session.latestEventId}',
                style: TextStyle(fontSize: 11, color: c.textSecondary),
              ),
            ],
          ),
          const SizedBox(height: AlbertoSpacing.s2),
          if (session.agents.isEmpty)
            SurfaceCard(
              child: Text(
                'No agents loaded yet — pull down to sync with Butler Hub.',
                style: TextStyle(fontSize: 13, color: c.textSecondary),
              ),
            ),
          for (final agent in session.agents) ...[
            SurfaceCard(
              onTap: () => showModalBottomSheet<void>(
                context: context,
                isScrollControlled: true,
                builder: (_) => AgentDetailSheet(agent: agent),
              ),
              child: Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Flexible(
                              child: Text(
                                agent.name,
                                style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14),
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                            const SizedBox(width: AlbertoSpacing.s2),
                            StatusBadge(
                              label: agent.status,
                              tone: StatusBadge.toneFromAgentStatus(agent.status),
                            ),
                          ],
                        ),
                        const SizedBox(height: 4),
                        Text(
                          agent.modelName != null
                              ? '${agent.category} · ${agent.modelName}'
                              : agent.category,
                          style: TextStyle(fontSize: 12, color: c.textSecondary),
                        ),
                      ],
                    ),
                  ),
                  if (!agent.isMinion)
                    IconButton(
                      tooltip: 'Chat with ${agent.name}',
                      icon: const Icon(Icons.chat_bubble_outline, size: 18),
                      onPressed: () => context.go('/chat?agent=${agent.id}'),
                    ),
                ],
              ),
            ),
            const SizedBox(height: AlbertoSpacing.s2),
          ],
        ],
      ),
    );
  }
}

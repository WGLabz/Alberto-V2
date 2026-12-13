import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../../shared/theme.dart';
import '../../shared/widgets/status_badge.dart';

/// Pure deterministic force-directed layout for Memory Knowledge Graph nodes.
/// Returns a map of `nodeId -> Offset` within a `[canvasWidth x canvasHeight]` plane.
Map<String, Offset> computeGraphLayout({
  required List<Map<String, dynamic>> nodes,
  required List<Map<String, dynamic>> edges,
  double width = 920,
  double height = 760,
}) {
  if (nodes.isEmpty) return const {};
  final cx = width / 2;
  final cy = height / 2;
  final ids = <String>[
    for (final n in nodes) (n['id'] ?? '').toString(),
  ].where((id) => id.isNotEmpty).toList();
  if (ids.isEmpty) return const {};

  // Compute node degrees so high-degree hub nodes start closer to the center.
  final degree = <String, int>{for (final id in ids) id: 0};
  final edgePairs = <(String, String)>[];
  for (final e in edges) {
    final s = (e['subject_id'] ?? e['source'] ?? '').toString();
    final o = (e['object_id'] ?? e['target'] ?? '').toString();
    if (s.isNotEmpty && o.isNotEmpty && s != o && degree.containsKey(s) && degree.containsKey(o)) {
      edgePairs.add((s, o));
      degree[s] = degree[s]! + 1;
      degree[o] = degree[o]! + 1;
    }
  }

  final sortedIds = [...ids]..sort((a, b) => degree[b]!.compareTo(degree[a]!));
  final pos = <String, Offset>{};
  final baseRadius = math.min(width, height) * 0.31;
  for (var i = 0; i < sortedIds.length; i++) {
    final id = sortedIds[i];
    if (i == 0 && degree[id]! > 0) {
      pos[id] = Offset(cx, cy);
      continue;
    }
    final angle = (2 * math.pi * i) / math.max(1, sortedIds.length - 1);
    final ring = i <= 6 ? 0.56 : (i.isEven ? 0.96 : 1.18);
    pos[id] = Offset(
      cx + math.cos(angle) * baseRadius * ring,
      cy + math.sin(angle) * baseRadius * ring,
    );
  }

  if (ids.length == 1) {
    pos[ids.first] = Offset(cx, cy);
    return pos;
  }

  const iterations = 90;
  const repulsion = 9800.0;
  const springLen = 152.0;
  const springK = 0.042;
  const gravity = 0.022;

  for (var iter = 0; iter < iterations; iter++) {
    final disp = <String, Offset>{for (final id in ids) id: Offset.zero};
    for (var i = 0; i < ids.length; i++) {
      for (var j = i + 1; j < ids.length; j++) {
        final a = ids[i];
        final b = ids[j];
        final delta = pos[a]! - pos[b]!;
        final dist = math.max(28.0, delta.distance);
        final force = repulsion / (dist * dist);
        final dir = delta / dist;
        disp[a] = disp[a]! + dir * force;
        disp[b] = disp[b]! - dir * force;
      }
    }
    for (final (a, b) in edgePairs) {
      final delta = pos[b]! - pos[a]!;
      final dist = math.max(1.0, delta.distance);
      final force = (dist - springLen) * springK;
      final dir = delta / dist;
      disp[a] = disp[a]! + dir * force;
      disp[b] = disp[b]! - dir * force;
    }
    final temp = 1.0 - (iter / iterations) * 0.76;
    for (final id in ids) {
      final toCenter = Offset(cx, cy) - pos[id]!;
      final step = (disp[id]! + toCenter * gravity) * temp;
      final clamped = step.distance > 30.0 ? (step / step.distance) * 30.0 : step;
      final next = pos[id]! + clamped;
      pos[id] = Offset(
        next.dx.clamp(84.0, width - 84.0),
        next.dy.clamp(74.0, height - 74.0),
      );
    }
  }
  return pos;
}

/// Professional interactive Knowledge Graph viewer with dot-grid canvas, smooth Bezier edges,
/// degree-scaled glowing entity nodes, ego-network focus dimming, and category filter chips.
class MemoryGraphView extends StatefulWidget {
  const MemoryGraphView({
    super.key,
    required this.nodes,
    required this.edges,
  });

  final List<Map<String, dynamic>> nodes;
  final List<Map<String, dynamic>> edges;

  @override
  State<MemoryGraphView> createState() => _MemoryGraphViewState();
}

class _MemoryGraphViewState extends State<MemoryGraphView> {
  static const double _canvasW = 920;
  static const double _canvasH = 760;

  final _transformCtrl = TransformationController();
  late Map<String, Offset> _positions;
  late Map<String, int> _degrees;
  late Map<String, Set<String>> _neighbors;
  String? _selectedNodeId;
  String? _activeTypeFilter;
  bool _centered = false;

  @override
  void initState() {
    super.initState();
    _rebuildMetrics();
  }

  @override
  void didUpdateWidget(covariant MemoryGraphView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.nodes != widget.nodes || oldWidget.edges != widget.edges) {
      _rebuildMetrics();
    }
  }

  void _rebuildMetrics() {
    _positions = computeGraphLayout(
      nodes: widget.nodes,
      edges: widget.edges,
      width: _canvasW,
      height: _canvasH,
    );
    final deg = <String, int>{};
    final adj = <String, Set<String>>{};
    for (final n in widget.nodes) {
      final id = (n['id'] ?? '').toString();
      if (id.isNotEmpty) {
        deg[id] = 0;
        adj[id] = <String>{};
      }
    }
    for (final e in widget.edges) {
      final s = (e['subject_id'] ?? e['source'] ?? '').toString();
      final o = (e['object_id'] ?? e['target'] ?? '').toString();
      if (deg.containsKey(s)) deg[s] = deg[s]! + 1;
      if (deg.containsKey(o) && o != s) deg[o] = deg[o]! + 1;
      if (s.isNotEmpty && o.isNotEmpty && s != o) {
        adj[s]?.add(o);
        adj[o]?.add(s);
      }
    }
    _degrees = deg;
    _neighbors = adj;
  }

  @override
  void dispose() {
    _transformCtrl.dispose();
    super.dispose();
  }

  void _fitToViewport(Size viewport) {
    if (_positions.isEmpty || viewport.width <= 0 || viewport.height <= 0) return;
    var minX = double.infinity;
    var maxX = -double.infinity;
    var minY = double.infinity;
    var maxY = -double.infinity;
    for (final p in _positions.values) {
      if (p.dx < minX) minX = p.dx;
      if (p.dx > maxX) maxX = p.dx;
      if (p.dy < minY) minY = p.dy;
      if (p.dy > maxY) maxY = p.dy;
    }
    final graphW = math.max(220.0, (maxX - minX) + 180.0);
    final graphH = math.max(200.0, (maxY - minY) + 200.0);
    final scale = math.min(viewport.width / graphW, viewport.height / graphH).clamp(0.5, 1.25);
    final midX = (minX + maxX) / 2;
    final midY = (minY + maxY) / 2;
    final tx = viewport.width / 2 - midX * scale;
    final ty = viewport.height / 2 - midY * scale;
    final m = Matrix4.identity();
    m.setEntry(0, 0, scale);
    m.setEntry(1, 1, scale);
    m.setEntry(0, 3, tx);
    m.setEntry(1, 3, ty);
    _transformCtrl.value = m;
  }

  Color _typeColor(String type, AlbertoColors c) {
    final t = type.toLowerCase();
    if (t.contains('person') || t.contains('user') || t.contains('family')) {
      return c.accentPrimary;
    }
    if (t.contains('place') || t.contains('location') || t.contains('home') || t.contains('city')) {
      return c.statusOnline;
    }
    if (t.contains('pref') || t.contains('interest') || t.contains('food') || t.contains('habit')) {
      return c.statusApproval;
    }
    if (t.contains('project') || t.contains('task') || t.contains('work') || t.contains('device')) {
      return c.statusWorking;
    }
    return c.textSecondary;
  }

  IconData _typeIcon(String type) {
    final t = type.toLowerCase();
    if (t.contains('person') || t.contains('user') || t.contains('family')) {
      return Icons.person_outline_rounded;
    }
    if (t.contains('place') || t.contains('location') || t.contains('home') || t.contains('city')) {
      return Icons.place_outlined;
    }
    if (t.contains('pref') || t.contains('interest') || t.contains('food') || t.contains('habit')) {
      return Icons.favorite_border_rounded;
    }
    if (t.contains('project') || t.contains('task') || t.contains('work')) {
      return Icons.work_outline_rounded;
    }
    if (t.contains('device') || t.contains('tool') || t.contains('app')) {
      return Icons.devices_outlined;
    }
    if (t.contains('event') || t.contains('date') || t.contains('schedule')) {
      return Icons.event_outlined;
    }
    return Icons.auto_awesome_outlined;
  }

  double _nodeRadius(String id) {
    final deg = _degrees[id] ?? 0;
    return (16.5 + math.min(deg, 8) * 1.45).clamp(16.5, 27.0);
  }

  bool _isNodeHighlighted(String id, String type) {
    if (_activeTypeFilter != null && type.toLowerCase() != _activeTypeFilter) {
      return false;
    }
    if (_selectedNodeId == null) return true;
    return id == _selectedNodeId || (_neighbors[_selectedNodeId]?.contains(id) ?? false);
  }

  void _openEntitySheet(Map<String, dynamic> node) {
    final c = context.albertoColors;
    final id = (node['id'] ?? '').toString();
    final name = (node['name'] ?? node['label'] ?? id).toString();
    final type = (node['entity_type'] ?? node['type'] ?? 'entity').toString();
    final color = _typeColor(type, c);
    final relatedEdges = widget.edges.where((e) {
      final s = (e['subject_id'] ?? e['source'] ?? '').toString();
      final o = (e['object_id'] ?? e['target'] ?? '').toString();
      return s == id || o == id;
    }).toList();

    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (ctx) => SafeArea(
        child: ConstrainedBox(
          constraints: BoxConstraints(maxHeight: MediaQuery.sizeOf(ctx).height * 0.62),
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
                Row(
                  children: [
                    Container(
                      width: 32,
                      height: 32,
                      decoration: BoxDecoration(
                        color: color.withValues(alpha: 0.16),
                        shape: BoxShape.circle,
                        border: Border.all(color: color.withValues(alpha: 0.45)),
                      ),
                      child: Icon(_typeIcon(type), size: 16, color: color),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            name,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              fontSize: 15,
                              fontWeight: FontWeight.w600,
                              color: c.textPrimary,
                            ),
                          ),
                          Text(
                            '${relatedEdges.length} connected ${relatedEdges.length == 1 ? 'fact' : 'facts'}',
                            style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                          ),
                        ],
                      ),
                    ),
                    StatusBadge(label: type, tone: BadgeTone.neutral),
                  ],
                ),
                const SizedBox(height: 10),
                Divider(height: 1, color: c.borderSubtle),
                if (relatedEdges.isEmpty)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 20),
                    child: Text(
                      'No connected facts yet.',
                      style: TextStyle(fontSize: 12.5, color: c.textSecondary),
                    ),
                  )
                else
                  Flexible(
                    child: ListView.separated(
                      shrinkWrap: true,
                      padding: const EdgeInsets.symmetric(vertical: 8),
                      itemCount: relatedEdges.length,
                      separatorBuilder: (_, __) => Divider(height: 1, color: c.borderSubtle),
                      itemBuilder: (_, idx) {
                        final e = relatedEdges[idx];
                        final pred = (e['predicate'] ?? e['label'] ?? '').toString();
                        final stmt = (e['statement'] ?? '').toString().trim();
                        return Padding(
                          padding: const EdgeInsets.symmetric(vertical: 7),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              if (pred.isNotEmpty)
                                Text(
                                  pred,
                                  style: AlbertoTypography.mono(
                                    fontSize: 11,
                                    fontWeight: FontWeight.w600,
                                    color: color,
                                  ),
                                ),
                              if (stmt.isNotEmpty) ...[
                                const SizedBox(height: 2),
                                Text(
                                  stmt,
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
                    ),
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;
    final types = <String>{
      for (final n in widget.nodes)
        if ((n['entity_type'] ?? n['type'] ?? '').toString().trim().isNotEmpty)
          (n['entity_type'] ?? n['type']).toString().trim().toLowerCase(),
    }.toList()
      ..sort();

    return LayoutBuilder(
      builder: (context, constraints) {
        final viewport = Size(constraints.maxWidth, constraints.maxHeight);
        if (!_centered && viewport.width > 0 && viewport.height > 0) {
          _centered = true;
          WidgetsBinding.instance.addPostFrameCallback((_) {
            if (mounted) _fitToViewport(viewport);
          });
        }

        return Stack(
          children: [
            // Interactive spatial canvas with dot-grid + curved Bezier edges + glowing nodes
            GestureDetector(
              onTap: () {
                if (_selectedNodeId != null) setState(() => _selectedNodeId = null);
              },
              child: InteractiveViewer(
                transformationController: _transformCtrl,
                constrained: false,
                boundaryMargin: const EdgeInsets.all(200),
                minScale: 0.42,
                maxScale: 2.8,
                child: SizedBox(
                  width: _canvasW,
                  height: _canvasH,
                  child: Stack(
                    clipBehavior: Clip.none,
                    children: [
                      CustomPaint(
                        size: const Size(_canvasW, _canvasH),
                        painter: _GraphCanvasPainter(
                          positions: _positions,
                          edges: widget.edges,
                          selectedNodeId: _selectedNodeId,
                          nodeRadius: _nodeRadius,
                          colors: c,
                        ),
                      ),
                      for (final node in widget.nodes)
                        if (_positions.containsKey((node['id'] ?? '').toString()))
                          _buildNodeWidget(
                            node,
                            _positions[(node['id'] ?? '').toString()]!,
                            c,
                          ),
                    ],
                  ),
                ),
              ),
            ),

            // Top category filter bar
            if (types.length > 1)
              Positioned(
                top: 10,
                left: 12,
                right: 12,
                child: SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(
                    children: [
                      _FilterChipPill(
                        label: 'All',
                        selected: _activeTypeFilter == null,
                        dotColor: c.accentPrimary,
                        colors: c,
                        onTap: () => setState(() => _activeTypeFilter = null),
                      ),
                      for (final t in types) ...[
                        const SizedBox(width: 6),
                        _FilterChipPill(
                          label: t[0].toUpperCase() + t.substring(1),
                          selected: _activeTypeFilter == t,
                          dotColor: _typeColor(t, c),
                          colors: c,
                          onTap: () => setState(
                            () => _activeTypeFilter = _activeTypeFilter == t ? null : t,
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ),

            // Bottom-left stats pill
            Positioned(
              left: 12,
              bottom: 12,
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                decoration: BoxDecoration(
                  color: c.bgSurface.withValues(alpha: 0.90),
                  borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
                  border: Border.all(color: c.borderSubtle),
                ),
                child: Text(
                  '${widget.nodes.length} entities · ${widget.edges.length} facts',
                  style: TextStyle(fontSize: 11, color: c.textSecondary),
                ),
              ),
            ),

            // Bottom-right zoom-to-fit control
            Positioned(
              right: 12,
              bottom: 12,
              child: Material(
                color: c.bgSurface.withValues(alpha: 0.92),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
                  side: BorderSide(color: c.borderSubtle),
                ),
                child: IconButton(
                  tooltip: 'Fit graph to screen',
                  padding: EdgeInsets.zero,
                  constraints: const BoxConstraints(minWidth: 36, minHeight: 36),
                  icon: Icon(Icons.center_focus_strong_outlined, size: 18, color: c.textPrimary),
                  onPressed: () {
                    setState(() {
                      _selectedNodeId = null;
                      _activeTypeFilter = null;
                    });
                    _fitToViewport(viewport);
                  },
                ),
              ),
            ),
          ],
        );
      },
    );
  }

  Widget _buildNodeWidget(Map<String, dynamic> node, Offset pos, AlbertoColors c) {
    final id = (node['id'] ?? '').toString();
    final name = (node['name'] ?? node['label'] ?? id).toString();
    final type = (node['entity_type'] ?? node['type'] ?? '').toString();
    final radius = _nodeRadius(id);
    final color = _typeColor(type, c);
    final selected = _selectedNodeId == id;
    final highlighted = _isNodeHighlighted(id, type);
    final deg = _degrees[id] ?? 0;

    return Positioned(
      left: pos.dx - 54,
      top: pos.dy - radius - 4,
      width: 108,
      child: AnimatedOpacity(
        duration: const Duration(milliseconds: 180),
        opacity: highlighted ? 1.0 : 0.22,
        child: GestureDetector(
          onTap: () {
            setState(() => _selectedNodeId = id);
            _openEntitySheet(node);
          },
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Container(
                width: (radius + 4) * 2,
                height: (radius + 4) * 2,
                alignment: Alignment.center,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  border: selected || deg >= 3
                      ? Border.all(
                          color: color.withValues(alpha: selected ? 0.7 : 0.24),
                          width: selected ? 1.5 : 1,
                        )
                      : null,
                  boxShadow: [
                    BoxShadow(
                      color: color.withValues(alpha: selected ? 0.36 : 0.16),
                      blurRadius: selected ? 16 : 9,
                      spreadRadius: selected ? 1 : 0,
                    ),
                  ],
                ),
                child: Container(
                  width: radius * 2,
                  height: radius * 2,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    gradient: RadialGradient(
                      center: const Alignment(-0.3, -0.35),
                      radius: 0.95,
                      colors: [
                        Color.lerp(c.bgElevated, color, selected ? 0.42 : 0.24)!,
                        c.bgSurface,
                      ],
                    ),
                    border: Border.all(
                      color: selected ? color : color.withValues(alpha: 0.65),
                      width: selected ? 1.8 : 1.2,
                    ),
                  ),
                  child: Icon(
                    _typeIcon(type),
                    size: (radius * 0.85).clamp(14.0, 20.0),
                    color: selected ? c.textPrimary : color,
                  ),
                ),
              ),
              const SizedBox(height: 4),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                decoration: BoxDecoration(
                  color: c.bgCanvas.withValues(alpha: 0.86),
                  borderRadius: BorderRadius.circular(4),
                  border: selected
                      ? Border.all(color: color.withValues(alpha: 0.5), width: 0.8)
                      : null,
                ),
                child: Text(
                  name,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  textAlign: TextAlign.center,
                  style: TextStyle(
                    fontSize: 10.5,
                    fontWeight: selected || deg >= 3 ? FontWeight.w600 : FontWeight.w500,
                    color: c.textPrimary,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _FilterChipPill extends StatelessWidget {
  const _FilterChipPill({
    required this.label,
    required this.selected,
    required this.dotColor,
    required this.colors,
    required this.onTap,
  });

  final String label;
  final bool selected;
  final Color dotColor;
  final AlbertoColors colors;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
        decoration: BoxDecoration(
          color: selected ? colors.accentSoft : colors.bgSurface.withValues(alpha: 0.92),
          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
          border: Border.all(
            color: selected ? colors.accentPrimary : colors.borderSubtle,
            width: 1,
          ),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Container(
              width: 6,
              height: 6,
              decoration: BoxDecoration(color: dotColor, shape: BoxShape.circle),
            ),
            const SizedBox(width: 5),
            Text(
              label,
              style: TextStyle(
                fontSize: 11,
                fontWeight: selected ? FontWeight.w600 : FontWeight.w500,
                color: selected ? colors.accentPrimary : colors.textPrimary,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _GraphCanvasPainter extends CustomPainter {
  _GraphCanvasPainter({
    required this.positions,
    required this.edges,
    required this.selectedNodeId,
    required this.nodeRadius,
    required this.colors,
  });

  final Map<String, Offset> positions;
  final List<Map<String, dynamic>> edges;
  final String? selectedNodeId;
  final double Function(String id) nodeRadius;
  final AlbertoColors colors;

  @override
  void paint(Canvas canvas, Size size) {
    // 1. Subtle architectural dot grid
    final dotPaint = Paint()..color = colors.borderSubtle.withValues(alpha: 0.85);
    const spacing = 28.0;
    for (var x = spacing; x < size.width; x += spacing) {
      for (var y = spacing; y < size.height; y += spacing) {
        canvas.drawCircle(Offset(x, y), 1.0, dotPaint);
      }
    }

    // 2. Group parallel edges so multiple facts between the same pair fan out cleanly
    final pairCounts = <String, int>{};
    final pairSeen = <String, int>{};
    for (final e in edges) {
      final s = (e['subject_id'] ?? e['source'] ?? '').toString();
      final o = (e['object_id'] ?? e['target'] ?? '').toString();
      if (s.isEmpty || o.isEmpty || s == o) continue;
      final key = s.compareTo(o) < 0 ? '$s|$o' : '$o|$s';
      pairCounts[key] = (pairCounts[key] ?? 0) + 1;
    }

    // 3. Draw smooth quadratic Bezier edges with arrowheads
    for (final e in edges) {
      final s = (e['subject_id'] ?? e['source'] ?? '').toString();
      final o = (e['object_id'] ?? e['target'] ?? '').toString();
      final p1 = positions[s];
      final p2 = positions[o];
      if (p1 == null || p2 == null || s == o) continue;

      final key = s.compareTo(o) < 0 ? '$s|$o' : '$o|$s';
      final idx = pairSeen[key] ?? 0;
      pairSeen[key] = idx + 1;
      final total = pairCounts[key] ?? 1;

      final delta = p2 - p1;
      final dist = delta.distance;
      if (dist < 1) continue;
      final unit = delta / dist;
      final perp = Offset(-unit.dy, unit.dx);

      final r1 = nodeRadius(s) + 4;
      final r2 = nodeRadius(o) + 6;
      final start = p1 + unit * r1;
      final end = p2 - unit * r2;

      final curveOffset = total == 1
          ? 18.0
          : ((idx - (total - 1) / 2.0) * 34.0);
      final control = Offset((start.dx + end.dx) / 2, (start.dy + end.dy) / 2) + perp * curveOffset;

      final isConnected =
          selectedNodeId != null && (s == selectedNodeId || o == selectedNodeId);
      final dimmed = selectedNodeId != null && !isConnected;

      final edgeColor = isConnected
          ? colors.accentPrimary.withValues(alpha: 0.9)
          : colors.borderStrong.withValues(alpha: dimmed ? 0.16 : 0.55);

      final paint = Paint()
        ..color = edgeColor
        ..strokeWidth = isConnected ? 1.8 : 1.15
        ..style = PaintingStyle.stroke
        ..strokeCap = StrokeCap.round;

      final path = Path()
        ..moveTo(start.dx, start.dy)
        ..quadraticBezierTo(control.dx, control.dy, end.dx, end.dy);
      canvas.drawPath(path, paint);

      // Directional arrowhead near target node
      final tangent = end - control;
      final tLen = tangent.distance;
      if (tLen > 0.5) {
        final tDir = tangent / tLen;
        final tPerp = Offset(-tDir.dy, tDir.dx);
        const arrowLen = 7.0;
        const arrowHalfW = 3.2;
        final arrowPath = Path()
          ..moveTo(end.dx, end.dy)
          ..lineTo(
            end.dx - tDir.dx * arrowLen + tPerp.dx * arrowHalfW,
            end.dy - tDir.dy * arrowLen + tPerp.dy * arrowHalfW,
          )
          ..lineTo(
            end.dx - tDir.dx * arrowLen - tPerp.dx * arrowHalfW,
            end.dy - tDir.dy * arrowLen - tPerp.dy * arrowHalfW,
          )
          ..close();
        canvas.drawPath(arrowPath, Paint()..color = edgeColor);
      }

      // Predicate label on highlighted edges
      if (isConnected) {
        final pred = (e['predicate'] ?? e['label'] ?? '').toString();
        if (pred.isNotEmpty) {
          // Point on quadratic Bezier at t = 0.5
          final mid = Offset(
            0.25 * start.dx + 0.5 * control.dx + 0.25 * end.dx,
            0.25 * start.dy + 0.5 * control.dy + 0.25 * end.dy,
          );
          final tp = TextPainter(
            text: TextSpan(
              text: ' $pred ',
              style: TextStyle(
                fontSize: 9.5,
                fontWeight: FontWeight.w600,
                color: colors.accentPrimary,
                backgroundColor: colors.bgCanvas.withValues(alpha: 0.92),
              ),
            ),
            textDirection: TextDirection.ltr,
          )..layout(maxWidth: 120);
          tp.paint(canvas, mid - Offset(tp.width / 2, tp.height / 2));
        }
      }
    }
  }

  @override
  bool shouldRepaint(covariant _GraphCanvasPainter oldDelegate) =>
      oldDelegate.selectedNodeId != selectedNodeId ||
      oldDelegate.positions != positions ||
      oldDelegate.edges != edges;
}

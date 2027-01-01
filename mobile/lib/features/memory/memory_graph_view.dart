import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:graphview/GraphView.dart';

import '../../shared/theme.dart';
import '../../shared/widgets/status_badge.dart';

/// Pure deterministic force-directed layout helper (kept for layout tests & callers).
/// Returns a map of `nodeId -> Offset` within a `[width x height]` plane.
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

  if (ids.length == 1) return pos;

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

enum _GraphLayoutMode { layered, force }

/// Interactive native Knowledge Graph viewer powered by `graphview` (`Sugiyama` layered
/// layout + optional `FruchtermanReingold` force layout), crisp card nodes with zero label
/// overlap, ego-network highlighting, category filters, and entity fact detail sheets.
class MemoryGraphView extends StatefulWidget {
  const MemoryGraphView({
    super.key,
    required this.nodes,
    required this.edges,
    this.facts = const [],
    this.filterQuery = '',
    this.onRefresh,
  });

  final List<Map<String, dynamic>> nodes;
  final List<Map<String, dynamic>> edges;
  final List<Map<String, dynamic>> facts;
  final String filterQuery;
  final Future<void> Function()? onRefresh;

  @override
  State<MemoryGraphView> createState() => _MemoryGraphViewState();
}

class _MemoryGraphViewState extends State<MemoryGraphView> {
  static const int _topHubLimit = 40;

  final _transformCtrl = TransformationController();
  late Graph _graph;
  late Algorithm _algorithm;
  late Map<String, Map<String, dynamic>> _nodeById;
  late Map<String, String> _nodeNames;
  late Map<String, int> _degrees;
  late Map<String, Set<String>> _neighbors;
  late List<Map<String, dynamic>> _visibleNodes;

  _GraphLayoutMode _layoutMode = _GraphLayoutMode.layered;
  String? _selectedNodeId;
  String? _activeTypeFilter;
  bool _topHubsOnly = true;
  bool _refreshing = false;
  int _graphVersion = 0;

  @override
  void initState() {
    super.initState();
    _topHubsOnly = widget.nodes.length > 48;
    _rebuildGraph();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _applySmartZoom();
    });
  }

  @override
  void didUpdateWidget(covariant MemoryGraphView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.nodes != widget.nodes ||
        oldWidget.edges != widget.edges ||
        oldWidget.filterQuery != widget.filterQuery) {
      if (oldWidget.nodes.length <= 48 && widget.nodes.length > 48) {
        _topHubsOnly = true;
      }
      _rebuildGraph();
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _applySmartZoom();
      });
    }
  }

  @override
  void dispose() {
    _transformCtrl.dispose();
    super.dispose();
  }

  void _rebuildGraph() {
    final fullDeg = <String, int>{};
    final fullNames = <String, String>{};
    final byId = <String, Map<String, dynamic>>{};
    for (final n in widget.nodes) {
      final id = (n['id'] ?? '').toString();
      if (id.isNotEmpty) {
        byId[id] = n;
        fullDeg[id] = 0;
        fullNames[id] = (n['name'] ?? n['label'] ?? id).toString();
      }
    }
    for (final e in widget.edges) {
      final s = (e['subject_id'] ?? e['source'] ?? '').toString();
      final o = (e['object_id'] ?? e['target'] ?? '').toString();
      if (fullDeg.containsKey(s)) fullDeg[s] = fullDeg[s]! + 1;
      if (fullDeg.containsKey(o) && o != s) fullDeg[o] = fullDeg[o]! + 1;
    }

    final q = widget.filterQuery.trim().toLowerCase();
    List<Map<String, dynamic>> activeNodes = widget.nodes;
    if (q.isNotEmpty) {
      activeNodes = widget.nodes.where((n) {
        final name = (n['name'] ?? n['label'] ?? n['id'] ?? '').toString().toLowerCase();
        final type = (n['entity_type'] ?? n['type'] ?? '').toString().toLowerCase();
        return name.contains(q) || type.contains(q);
      }).toList();
    } else if (_activeTypeFilter != null) {
      activeNodes = widget.nodes
          .where((n) =>
              (n['entity_type'] ?? n['type'] ?? '').toString().trim().toLowerCase() ==
              _activeTypeFilter)
          .toList();
    } else if (_topHubsOnly && widget.nodes.length > _topHubLimit) {
      final sorted = [...widget.nodes]..sort((a, b) {
          final da = fullDeg[(a['id'] ?? '').toString()] ?? 0;
          final db = fullDeg[(b['id'] ?? '').toString()] ?? 0;
          return db.compareTo(da);
        });
      activeNodes = sorted.take(_topHubLimit).toList();
    }

    final g = Graph();
    final nodeObjs = <String, Node>{};
    final adj = <String, Set<String>>{};
    for (final n in activeNodes) {
      final id = (n['id'] ?? '').toString();
      if (id.isEmpty) continue;
      final nodeObj = Node.Id(id);
      nodeObjs[id] = nodeObj;
      g.addNode(nodeObj);
      adj[id] = <String>{};
    }

    // Deduplicate parallel edges so Sugiyama layout stays fast & readable.
    final seenEdges = <String>{};
    for (final e in widget.edges) {
      final s = (e['subject_id'] ?? e['source'] ?? '').toString();
      final o = (e['object_id'] ?? e['target'] ?? '').toString();
      final srcNode = nodeObjs[s];
      final dstNode = nodeObjs[o];
      if (srcNode == null || dstNode == null || s == o) continue;
      adj[s]?.add(o);
      adj[o]?.add(s);
      final key = '$s->$o';
      if (seenEdges.add(key)) {
        g.addEdge(srcNode, dstNode);
      }
    }

    if (_layoutMode == _GraphLayoutMode.layered) {
      final cfg = SugiyamaConfiguration()
        ..nodeSeparation = 22
        ..levelSeparation = 48
        ..orientation = SugiyamaConfiguration.ORIENTATION_TOP_BOTTOM;
      _algorithm = SugiyamaAlgorithm(cfg);
    } else {
      final cfg = FruchtermanReingoldConfiguration()
        ..iterations = 140
        ..repulsionRate = 0.25
        ..attractionRate = 0.12
        ..clusterPadding = 24;
      _algorithm = FruchtermanReingoldAlgorithm(cfg);
    }

    _graph = g;
    _nodeById = byId;
    _nodeNames = fullNames;
    _degrees = fullDeg;
    _neighbors = adj;
    _visibleNodes = activeNodes;
    _graphVersion++;
  }

  void _resetZoom() {
    _applySmartZoom();
  }

  void _applySmartZoom() {
    final count = _visibleNodes.length;
    final scale = count > 60
        ? 0.42
        : (count > 20 ? 0.62 : (count > 8 ? 0.82 : 1.0));
    final m = Matrix4.identity();
    m.setEntry(0, 0, scale);
    m.setEntry(1, 1, scale);
    _transformCtrl.value = m;
  }

  Color _typeColor(String type, AlbertoColors c) {
    final t = type.toLowerCase();
    if (t.contains('person') || t.contains('user') || t.contains('family')) {
      return c.accentPrimary;
    }
    if (t.contains('place') || t.contains('location') || t.contains('home') || t.contains('area')) {
      return c.statusOnline;
    }
    if (t.contains('pref') || t.contains('interest') || t.contains('food') || t.contains('goal')) {
      return c.statusApproval;
    }
    if (t.contains('project') || t.contains('device') || t.contains('integration')) {
      return c.statusWorking;
    }
    return c.textSecondary;
  }

  String _prettyTypeLabel(String raw) {
    final lower = raw.trim().toLowerCase();
    const known = <String, String>{
      'financialgoal': 'Financial Goal',
      'integrationaccount': 'Account',
      'integrationinstance': 'Integration',
      'recurringbill': 'Recurring Bill',
      'bankaccount': 'Bank Account',
      'networkdevice': 'Network Device',
    };
    if (known.containsKey(lower)) return known[lower]!;
    final spaced = lower.replaceAll('_', ' ').replaceAll('-', ' ');
    return spaced
        .split(' ')
        .where((w) => w.isNotEmpty)
        .map((w) => w[0].toUpperCase() + w.substring(1))
        .join(' ');
  }

  IconData _typeIcon(String type) {
    final t = type.toLowerCase();
    if (t.contains('person') || t.contains('user') || t.contains('family')) {
      return Icons.person_outline_rounded;
    }
    if (t.contains('place') || t.contains('location') || t.contains('home') || t.contains('area')) {
      return Icons.place_outlined;
    }
    if (t.contains('goal') || t.contains('pref') || t.contains('interest')) {
      return Icons.flag_outlined;
    }
    if (t.contains('device') || t.contains('tool') || t.contains('integration')) {
      return Icons.devices_outlined;
    }
    if (t.contains('project') || t.contains('work')) {
      return Icons.work_outline_rounded;
    }
    return Icons.hub_outlined;
  }

  List<Map<String, dynamic>> _factsForNode(String id) {
    final source = widget.facts.isNotEmpty ? widget.facts : widget.edges;
    return source.where((e) {
      final s = (e['subject_id'] ?? e['source'] ?? '').toString();
      final o = (e['object_id'] ?? e['target'] ?? '').toString();
      return s == id || o == id;
    }).toList();
  }

  void _openEntitySheet(Map<String, dynamic> node) {
    final c = context.albertoColors;
    final id = (node['id'] ?? '').toString();
    final name = (node['name'] ?? node['label'] ?? id).toString();
    final type = (node['entity_type'] ?? node['type'] ?? 'entity').toString();
    final summary = (node['summary'] ?? '').toString().trim();
    final rawProps = node['properties'];
    final props = rawProps is Map
        ? rawProps.entries
            .where((e) => e.value != null && e.value.toString().trim().isNotEmpty)
            .toList()
        : const <MapEntry<dynamic, dynamic>>[];
    final color = _typeColor(type, c);
    final relatedFacts = _factsForNode(id);

    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (ctx) => SafeArea(
        child: ConstrainedBox(
          constraints: BoxConstraints(maxHeight: MediaQuery.sizeOf(ctx).height * 0.72),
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
                            '${relatedFacts.length} connected ${relatedFacts.length == 1 ? 'fact' : 'facts'}',
                            style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                          ),
                        ],
                      ),
                    ),
                    StatusBadge(label: type, tone: BadgeTone.neutral),
                  ],
                ),
                if (summary.isNotEmpty) ...[
                  const SizedBox(height: 8),
                  Text(
                    summary,
                    style: TextStyle(fontSize: 12.5, height: 1.4, color: c.textSecondary),
                  ),
                ],
                if (props.isNotEmpty) ...[
                  const SizedBox(height: 8),
                  Wrap(
                    spacing: 6,
                    runSpacing: 6,
                    children: [
                      for (final p in props.take(12))
                        Container(
                          padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                          decoration: BoxDecoration(
                            color: c.bgCanvas,
                            borderRadius: BorderRadius.circular(4),
                            border: Border.all(color: c.borderSubtle),
                          ),
                          child: Text(
                            '${p.key}: ${p.value}',
                            style: AlbertoTypography.mono(fontSize: 10.5, color: c.textPrimary),
                          ),
                        ),
                    ],
                  ),
                ],
                const SizedBox(height: 10),
                Divider(height: 1, color: c.borderSubtle),
                if (relatedFacts.isEmpty)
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
                      itemCount: relatedFacts.length,
                      separatorBuilder: (_, __) => Divider(height: 1, color: c.borderSubtle),
                      itemBuilder: (_, idx) {
                        final e = relatedFacts[idx];
                        final sId = (e['subject_id'] ?? e['source'] ?? '').toString();
                        final oId = (e['object_id'] ?? e['target'] ?? '').toString();
                        final otherId = sId == id ? oId : sId;
                        final otherName = _nodeNames[otherId] ?? otherId;
                        final pred = (e['predicate'] ?? e['label'] ?? '').toString();
                        final stmt = (e['statement'] ?? '').toString().trim();
                        final conf = (e['confidence'] as num?)?.toDouble();
                        return Padding(
                          padding: const EdgeInsets.symmetric(vertical: 7),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                children: [
                                  if (pred.isNotEmpty)
                                    Expanded(
                                      child: Text(
                                        otherName.isNotEmpty ? '$pred · $otherName' : pred,
                                        overflow: TextOverflow.ellipsis,
                                        style: AlbertoTypography.mono(
                                          fontSize: 11,
                                          fontWeight: FontWeight.w600,
                                          color: color,
                                        ),
                                      ),
                                    ),
                                  if (conf != null && conf > 0)
                                    Text(
                                      '${(conf * 100).round()}%',
                                      style: AlbertoTypography.mono(
                                        fontSize: 10,
                                        color: c.textSecondary,
                                      ),
                                    ),
                                ],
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

  Widget _buildNodeCard(Node node, AlbertoColors c) {
    final id = (node.key?.value ?? '').toString();
    final data = _nodeById[id];
    final name = (data?['name'] ?? data?['label'] ?? id).toString();
    final type = (data?['entity_type'] ?? data?['type'] ?? '').toString();
    final color = _typeColor(type, c);
    final deg = _degrees[id] ?? 0;
    final selected = _selectedNodeId == id;
    final highlighted = _selectedNodeId == null ||
        selected ||
        (_neighbors[_selectedNodeId]?.contains(id) ?? false);

    return AnimatedOpacity(
      duration: const Duration(milliseconds: 160),
      opacity: highlighted ? 1.0 : 0.24,
      child: GestureDetector(
        onTap: () {
          if (data == null) return;
          if (_selectedNodeId == id) {
            _openEntitySheet(data);
          } else {
            setState(() => _selectedNodeId = id);
          }
        },
        child: Container(
          constraints: const BoxConstraints(minWidth: 108, maxWidth: 168),
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
          decoration: BoxDecoration(
            color: selected
                ? Color.lerp(c.bgSurface, color, 0.14)
                : c.bgSurface,
            borderRadius: BorderRadius.circular(8),
            border: Border.all(
              color: selected ? color : color.withValues(alpha: 0.48),
              width: selected ? 1.6 : 1.0,
            ),
            boxShadow: [
              BoxShadow(
                color: color.withValues(alpha: selected ? 0.24 : 0.08),
                blurRadius: selected ? 10 : 4,
                offset: const Offset(0, 1),
              ),
            ],
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Container(
                width: 22,
                height: 22,
                decoration: BoxDecoration(
                  color: color.withValues(alpha: 0.15),
                  borderRadius: BorderRadius.circular(6),
                ),
                child: Icon(_typeIcon(type), size: 13, color: color),
              ),
              const SizedBox(width: 7),
              Flexible(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      name,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        fontSize: 11.5,
                        fontWeight: FontWeight.w600,
                        color: c.textPrimary,
                      ),
                    ),
                    Text(
                      deg > 0 ? '$type · $deg' : type,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: AlbertoTypography.mono(
                        fontSize: 9.5,
                        color: c.textSecondary,
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildBottomPill(AlbertoColors c) {
    final selectedNode = _selectedNodeId == null ? null : _nodeById[_selectedNodeId!];
    if (selectedNode != null) {
      final id = (selectedNode['id'] ?? '').toString();
      final name = (selectedNode['name'] ?? selectedNode['label'] ?? id).toString();
      final count = _factsForNode(id).length;
      return Align(
        alignment: Alignment.centerLeft,
        child: Container(
          padding: const EdgeInsets.fromLTRB(10, 4, 4, 4),
          decoration: BoxDecoration(
            color: c.bgSurface.withValues(alpha: 0.96),
            borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
            border: Border.all(color: c.accentPrimary.withValues(alpha: 0.55)),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Flexible(
                child: Text(
                  '$name · $count ${count == 1 ? 'fact' : 'facts'}',
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 11.5,
                    fontWeight: FontWeight.w600,
                    color: c.textPrimary,
                  ),
                ),
              ),
              const SizedBox(width: 6),
              TextButton(
                style: TextButton.styleFrom(
                  visualDensity: VisualDensity.compact,
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                  minimumSize: const Size(0, 26),
                ),
                onPressed: () => _openEntitySheet(selectedNode),
                child: const Text('Details', style: TextStyle(fontSize: 11.5)),
              ),
              IconButton(
                tooltip: 'Clear selection',
                padding: EdgeInsets.zero,
                constraints: const BoxConstraints(minWidth: 26, minHeight: 26),
                icon: Icon(Icons.close_rounded, size: 15, color: c.textSecondary),
                onPressed: () => setState(() => _selectedNodeId = null),
              ),
            ],
          ),
        ),
      );
    }

    final statsText = widget.facts.isNotEmpty
        ? '${widget.nodes.length} entities · ${widget.facts.length} facts · ${_visibleNodes.length} shown'
        : '${widget.nodes.length} entities · ${widget.edges.length} links';

    return Align(
      alignment: Alignment.centerLeft,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
        decoration: BoxDecoration(
          color: c.bgSurface.withValues(alpha: 0.92),
          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
          border: Border.all(color: c.borderSubtle),
        ),
        child: Text(
          statsText,
          style: TextStyle(fontSize: 11, color: c.textSecondary),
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

    final edgePaint = Paint()
      ..color = c.borderStrong.withValues(alpha: 0.72)
      ..strokeWidth = 1.25
      ..style = PaintingStyle.stroke;

    return Stack(
      children: [
        // Subtle architectural dot grid behind InteractiveViewer
        Positioned.fill(
          child: CustomPaint(painter: _DotGridPainter(color: c.borderSubtle)),
        ),

        // Native graphview pan/zoom canvas
        GestureDetector(
          behavior: HitTestBehavior.translucent,
          onTap: () {
            if (_selectedNodeId != null) setState(() => _selectedNodeId = null);
          },
          child: InteractiveViewer(
            transformationController: _transformCtrl,
            constrained: false,
            boundaryMargin: const EdgeInsets.all(240),
            minScale: 0.25,
            maxScale: 2.5,
            child: Padding(
              padding: const EdgeInsets.fromLTRB(28, 64, 28, 72),
              child: _graph.nodeCount() == 0
                  ? const SizedBox.shrink()
                  : GraphView(
                      key: ValueKey('gv-$_graphVersion'),
                      graph: _graph,
                      algorithm: _algorithm,
                      paint: edgePaint,
                      animated: false,
                      centerGraph: true,
                      builder: (Node node) => _buildNodeCard(node, c),
                    ),
            ),
          ),
        ),

        // Top filter & layout chips
        Positioned(
          top: 10,
          left: 12,
          right: 12,
          child: SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: [
                _FilterChipPill(
                  label: _layoutMode == _GraphLayoutMode.layered ? 'Layered' : 'Force',
                  selected: true,
                  dotColor: c.accentPrimary,
                  colors: c,
                  icon: _layoutMode == _GraphLayoutMode.layered
                      ? Icons.account_tree_outlined
                      : Icons.bubble_chart_outlined,
                  onTap: () {
                    setState(() {
                      _layoutMode = _layoutMode == _GraphLayoutMode.layered
                          ? _GraphLayoutMode.force
                          : _GraphLayoutMode.layered;
                      _rebuildGraph();
                    });
                    _resetZoom();
                  },
                ),
                const SizedBox(width: 6),
                if (widget.nodes.length > _topHubLimit) ...[
                  _FilterChipPill(
                    label: 'Top $_topHubLimit',
                    selected: _activeTypeFilter == null && _topHubsOnly,
                    dotColor: c.accentPrimary,
                    colors: c,
                    onTap: () {
                      setState(() {
                        _activeTypeFilter = null;
                        _topHubsOnly = true;
                        _selectedNodeId = null;
                        _rebuildGraph();
                      });
                      _resetZoom();
                    },
                  ),
                  const SizedBox(width: 6),
                ],
                _FilterChipPill(
                  label: 'All (${widget.nodes.length})',
                  selected: _activeTypeFilter == null &&
                      (!_topHubsOnly || widget.nodes.length <= _topHubLimit),
                  dotColor: c.textSecondary,
                  colors: c,
                  onTap: () {
                    setState(() {
                      _activeTypeFilter = null;
                      _topHubsOnly = false;
                      _selectedNodeId = null;
                      _rebuildGraph();
                    });
                    _resetZoom();
                  },
                ),
                for (final t in types) ...[
                  const SizedBox(width: 6),
                  _FilterChipPill(
                    label: _prettyTypeLabel(t),
                    selected: _activeTypeFilter == t,
                    dotColor: _typeColor(t, c),
                    colors: c,
                    onTap: () {
                      setState(() {
                        _activeTypeFilter = _activeTypeFilter == t ? null : t;
                        _selectedNodeId = null;
                        _rebuildGraph();
                      });
                      _resetZoom();
                    },
                  ),
                ],
              ],
            ),
          ),
        ),

        // Bottom-left stats / focused node bar
        Positioned(
          left: 12,
          right: 98,
          bottom: 12,
          child: _buildBottomPill(c),
        ),

        // Bottom-right refresh + reset zoom controls
        Positioned(
          right: 12,
          bottom: 12,
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (widget.onRefresh != null) ...[
                Material(
                  color: c.bgSurface.withValues(alpha: 0.94),
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
                    side: BorderSide(color: c.borderSubtle),
                  ),
                  child: IconButton(
                    tooltip: 'Refresh graph',
                    padding: EdgeInsets.zero,
                    constraints: const BoxConstraints(minWidth: 36, minHeight: 36),
                    icon: _refreshing
                        ? const SizedBox(
                            width: 14,
                            height: 14,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : Icon(Icons.refresh_rounded, size: 18, color: c.textPrimary),
                    onPressed: _refreshing
                        ? null
                        : () async {
                            setState(() => _refreshing = true);
                            try {
                              await widget.onRefresh!();
                            } finally {
                              if (mounted) setState(() => _refreshing = false);
                            }
                          },
                  ),
                ),
                const SizedBox(width: 6),
              ],
              Material(
                color: c.bgSurface.withValues(alpha: 0.94),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
                  side: BorderSide(color: c.borderSubtle),
                ),
                child: IconButton(
                  tooltip: 'Reset zoom',
                  padding: EdgeInsets.zero,
                  constraints: const BoxConstraints(minWidth: 36, minHeight: 36),
                  icon: Icon(Icons.center_focus_strong_outlined, size: 18, color: c.textPrimary),
                  onPressed: () {
                    setState(() => _selectedNodeId = null);
                    _resetZoom();
                  },
                ),
              ),
            ],
          ),
        ),
      ],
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
    this.icon,
  });

  final String label;
  final bool selected;
  final Color dotColor;
  final AlbertoColors colors;
  final VoidCallback onTap;
  final IconData? icon;

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
        decoration: BoxDecoration(
          color: selected ? colors.accentSoft : colors.bgSurface.withValues(alpha: 0.94),
          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
          border: Border.all(
            color: selected ? colors.accentPrimary : colors.borderSubtle,
            width: 1,
          ),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            if (icon != null)
              Icon(icon, size: 12, color: selected ? colors.accentPrimary : colors.textSecondary)
            else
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

class _DotGridPainter extends CustomPainter {
  _DotGridPainter({required this.color});

  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()..color = color.withValues(alpha: 0.75);
    const spacing = 24.0;
    for (var x = spacing; x < size.width; x += spacing) {
      for (var y = spacing; y < size.height; y += spacing) {
        canvas.drawCircle(Offset(x, y), 1.0, paint);
      }
    }
  }

  @override
  bool shouldRepaint(covariant _DotGridPainter oldDelegate) => oldDelegate.color != color;
}

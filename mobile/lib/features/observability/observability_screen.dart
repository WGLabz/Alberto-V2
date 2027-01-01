import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../shared/error_mapper.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../../shared/widgets/segmented_control.dart';
import '../../shared/widgets/status_badge.dart';
import '../../shared/widgets/surface_card.dart';

enum _ObsTab { events, harvest }

class _UnifiedEvent {
  const _UnifiedEvent({
    required this.id,
    required this.type,
    required this.summary,
    required this.ts,
    required this.source,
    required this.raw,
  });

  final String id;
  final String type;
  final String summary;
  final String ts;
  final String source; // 'live' | 'audit'
  final Map<String, dynamic> raw;
}

/// Compact Mobile Observability view: live WS + audit event timeline, MCP drift
/// status, and deterministic Memory Harvest status / run history.
class ObservabilityScreen extends ConsumerStatefulWidget {
  const ObservabilityScreen({super.key});

  @override
  ConsumerState<ObservabilityScreen> createState() => _ObservabilityScreenState();
}

class _ObservabilityScreenState extends ConsumerState<ObservabilityScreen> {
  static const _categories = <(String id, String label)>[
    ('all', 'All'),
    ('mesh', 'Mesh'),
    ('scout', 'Scout'),
    ('memory', 'Memory'),
    ('approval', 'Approval'),
    ('maintenance', 'MCP'),
    ('error', 'Error'),
  ];

  _ObsTab _tab = _ObsTab.events;
  String _category = 'all';
  String _harvestFilter = 'all'; // all | completed | failed
  String _search = '';
  bool _loading = true;
  bool _triggeringHarvest = false;
  String? _error;

  final List<_UnifiedEvent> _liveEvents = [];
  List<_UnifiedEvent> _auditEvents = const [];
  Map<String, dynamic> _mcpDrift = const {};
  Map<String, dynamic> _harvestStatus = const {};
  List<Map<String, dynamic>> _harvestRuns = const [];
  StreamSubscription<Map<String, dynamic>>? _wsSub;
  int _liveSeq = 0;

  @override
  void initState() {
    super.initState();
    _wsSub = ref.read(villageWsProvider).events.listen(_onLiveEvent);
    unawaited(_loadAll());
  }

  @override
  void dispose() {
    unawaited(_wsSub?.cancel());
    super.dispose();
  }

  void _onLiveEvent(Map<String, dynamic> ev) {
    if (!mounted) return;
    final type = (ev['type'] ?? ev['event'] ?? 'event').toString();
    final data = ev['data'] is Map
        ? Map<String, dynamic>.from(ev['data'] as Map)
        : (ev['payload'] is Map ? Map<String, dynamic>.from(ev['payload'] as Map) : ev);
    final summary =
        (data['summary'] ?? data['agent_id'] ?? data['tool_name'] ?? type).toString();
    final ts = (ev['ts'] ?? DateTime.now().toIso8601String()).toString();
    final id = 'ws-${ev['event_id'] ?? (++_liveSeq)}';
    setState(() {
      _liveEvents.insert(
        0,
        _UnifiedEvent(
          id: id,
          type: type,
          summary: summary,
          ts: ts,
          source: 'live',
          raw: ev,
        ),
      );
      if (_liveEvents.length > 80) _liveEvents.removeLast();
    });
  }

  Future<void> _loadAll() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    final api = ref.read(apiClientProvider);
    try {
      final results = await Future.wait([
        api.fetchBootstrapRaw(),
        api.fetchHarvestStatus().catchError((_) => <String, dynamic>{}),
        api.fetchHarvestRuns(limit: 30).catchError((_) => <Map<String, dynamic>>[]),
      ]);
      final boot = results[0] as Map<String, dynamic>;
      final deltaRaw = boot['delta_events'] as List<dynamic>? ?? const [];
      final audit = deltaRaw
          .whereType<Map>()
          .map((m) => Map<String, dynamic>.from(m))
          .toList()
          .reversed
          .take(60)
          .map(
            (row) => _UnifiedEvent(
              id: 'audit-${row['id'] ?? ''}',
              type: (row['event_type'] ?? row['type'] ?? 'event').toString(),
              summary: (row['summary'] ?? row['event_type'] ?? 'Activity recorded').toString(),
              ts: (row['created_at'] ?? '').toString(),
              source: 'audit',
              raw: row,
            ),
          )
          .toList();
      final maint = boot['maintenance'];
      final drift = (maint is Map && maint['mcp_drift'] is Map)
          ? Map<String, dynamic>.from(maint['mcp_drift'] as Map)
          : <String, dynamic>{};

      if (mounted) {
        setState(() {
          _auditEvents = audit;
          _mcpDrift = drift;
          _harvestStatus = results[1] as Map<String, dynamic>;
          _harvestRuns = results[2] as List<Map<String, dynamic>>;
          _loading = false;
        });
      }
    } catch (err) {
      if (mounted) {
        setState(() {
          _loading = false;
          _error = mapApiError(err);
        });
      }
    }
  }

  Future<void> _triggerHarvest() async {
    if (_triggeringHarvest) return;
    setState(() => _triggeringHarvest = true);
    try {
      await ref.read(apiClientProvider).triggerHarvestRun(dryRun: false);
      if (mounted) {
        ScaffoldMessenger.of(context)
          ..clearSnackBars()
          ..showSnackBar(const SnackBar(content: Text('Harvest run started')));
      }
      await Future<void>.delayed(const Duration(milliseconds: 600));
      await _loadAll();
    } catch (err) {
      if (mounted) {
        ScaffoldMessenger.of(context)
          ..clearSnackBars()
          ..showSnackBar(SnackBar(content: Text('Harvest failed: ${mapApiError(err)}')));
      }
    } finally {
      if (mounted) setState(() => _triggeringHarvest = false);
    }
  }

  BadgeTone _eventTone(String type) {
    final t = type.toLowerCase();
    if (t.contains('fail') || t.contains('error') || t.contains('alert') || t.contains('unreachable')) {
      return BadgeTone.danger;
    }
    if (t.contains('approval') || t.contains('drift_detected')) return BadgeTone.approval;
    if (t.contains('mesh') || t.contains('working')) return BadgeTone.working;
    if (t.contains('online') || t.contains('completed')) return BadgeTone.online;
    return BadgeTone.neutral;
  }

  BadgeTone _runTone(String status) {
    final s = status.toLowerCase();
    if (s == 'completed' || s == 'ok' || s == 'success') return BadgeTone.online;
    if (s == 'running' || s == 'pending') return BadgeTone.working;
    if (s == 'failed' || s == 'error') return BadgeTone.danger;
    return BadgeTone.neutral;
  }

  String _formatTs(String raw) {
    if (raw.isEmpty) return '';
    final dt = DateTime.tryParse(raw)?.toLocal();
    if (dt == null) return raw;
    String two(int n) => n.toString().padLeft(2, '0');
    return '${two(dt.month)}-${two(dt.day)} ${two(dt.hour)}:${two(dt.minute)}:${two(dt.second)}';
  }

  String _formatDuration(dynamic ms) {
    final n = ms is num ? ms.toDouble() : double.tryParse('$ms');
    if (n == null || n <= 0) return '';
    return n >= 1000 ? '${(n / 1000).toStringAsFixed(1)}s' : '${n.round()}ms';
  }

  List<_UnifiedEvent> get _filteredEvents {
    final seen = <String>{};
    final combined = <_UnifiedEvent>[];
    for (final e in [..._liveEvents, ..._auditEvents]) {
      if (seen.add(e.id)) combined.add(e);
    }
    final q = _search.trim().toLowerCase();
    return combined.where((ev) {
      if (_category == 'mesh' && !ev.type.contains('mesh') && !ev.type.contains('agent')) {
        return false;
      }
      if (_category == 'scout' && !ev.type.startsWith('scout.')) return false;
      if (_category == 'memory' && !ev.type.contains('memory')) return false;
      if (_category == 'approval' && !ev.type.contains('approval')) return false;
      if (_category == 'maintenance' && !ev.type.startsWith('mcp.')) return false;
      if (_category == 'error' &&
          !ev.type.contains('fail') &&
          !ev.type.contains('error') &&
          !ev.type.contains('alert') &&
          !ev.type.contains('unreachable')) {
        return false;
      }
      if (q.isEmpty) return true;
      return ev.type.toLowerCase().contains(q) || ev.summary.toLowerCase().contains(q);
    }).toList();
  }

  String _telemetryChip(_UnifiedEvent ev) {
    Map<String, dynamic>? meta;
    final rawMeta = ev.raw['metadata_json'];
    if (rawMeta is String && rawMeta.trim().isNotEmpty) {
      try {
        final d = jsonDecode(rawMeta);
        if (d is Map) meta = Map<String, dynamic>.from(d);
      } catch (_) {}
    } else if (ev.raw['metadata'] is Map) {
      meta = Map<String, dynamic>.from(ev.raw['metadata'] as Map);
    }
    final parts = <String>[];
    final tel = meta?['telemetry'];
    if (tel is Map) {
      final tok = (tel['total_tokens'] as num?)?.toInt() ?? 0;
      final tps = (tel['tokens_per_sec'] as num?)?.toDouble() ?? 0;
      if (tok > 0) parts.add('$tok tok');
      if (tps > 0) parts.add('${tps.toStringAsFixed(1)} tok/s');
    }
    final dur = _formatDuration(ev.raw['duration_ms']);
    if (dur.isNotEmpty) parts.add(dur);
    return parts.join(' · ');
  }

  Future<void> _showEventDetail(_UnifiedEvent ev) async {
    final c = context.albertoColors;
    final encoder = const JsonEncoder.withIndent('  ');
    String pretty = '';
    try {
      pretty = encoder.convert(ev.raw);
    } catch (_) {
      pretty = ev.raw.toString();
    }

    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (sheetCtx) => SafeArea(
        child: ConstrainedBox(
          constraints: BoxConstraints(maxHeight: MediaQuery.sizeOf(sheetCtx).height * 0.78),
          child: SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(
              AlbertoSpacing.s4,
              0,
              AlbertoSpacing.s4,
              AlbertoSpacing.s4,
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                Row(
                  children: [
                    StatusBadge(label: ev.type, tone: _eventTone(ev.type)),
                    const SizedBox(width: 6),
                    StatusBadge(label: ev.source, tone: BadgeTone.neutral),
                    const Spacer(),
                    IconButton(
                      padding: EdgeInsets.zero,
                      constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
                      icon: Icon(Icons.close_rounded, size: 18, color: c.textSecondary),
                      onPressed: () => Navigator.of(sheetCtx).pop(),
                    ),
                  ],
                ),
                const SizedBox(height: 6),
                Text(
                  ev.summary,
                  style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: c.textPrimary),
                ),
                if (ev.ts.isNotEmpty) ...[
                  const SizedBox(height: 3),
                  Text(
                    _formatTs(ev.ts),
                    style: AlbertoTypography.mono(fontSize: 11, color: c.textSecondary),
                  ),
                ],
                const SizedBox(height: 10),
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: c.bgCanvas,
                    borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
                    border: Border.all(color: c.borderSubtle),
                  ),
                  child: SelectableText(
                    pretty,
                    style: AlbertoTypography.mono(fontSize: 11, color: c.textSecondary),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Future<void> _showHarvestRunDetail(Map<String, dynamic> run) async {
    final c = context.albertoColors;
    final runId = (run['run_id'] ?? '').toString();
    List<Map<String, dynamic>> steps = const [];
    if (runId.isNotEmpty) {
      try {
        final detail = await ref.read(apiClientProvider).fetchHarvestRunDetail(runId);
        final rawSteps = detail['steps'] as List<dynamic>? ?? const [];
        steps = rawSteps
            .whereType<Map>()
            .map((m) => Map<String, dynamic>.from(m))
            .toList();
      } catch (_) {}
    }
    if (!mounted) return;

    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (sheetCtx) => SafeArea(
        child: ConstrainedBox(
          constraints: BoxConstraints(maxHeight: MediaQuery.sizeOf(sheetCtx).height * 0.78),
          child: SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(
              AlbertoSpacing.s4,
              0,
              AlbertoSpacing.s4,
              AlbertoSpacing.s4,
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                Row(
                  children: [
                    StatusBadge(
                      label: (run['status'] ?? 'unknown').toString(),
                      tone: _runTone((run['status'] ?? '').toString()),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        runId.isNotEmpty ? runId : 'Harvest Run',
                        overflow: TextOverflow.ellipsis,
                        style: AlbertoTypography.mono(fontSize: 12, color: c.textPrimary),
                      ),
                    ),
                    IconButton(
                      padding: EdgeInsets.zero,
                      constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
                      icon: Icon(Icons.close_rounded, size: 18, color: c.textSecondary),
                      onPressed: () => Navigator.of(sheetCtx).pop(),
                    ),
                  ],
                ),
                const SizedBox(height: 6),
                Text(
                  'Trigger: ${run['trigger'] ?? 'manual'} · ${_formatDuration(run['duration_ms'])}',
                  style: TextStyle(fontSize: 12, color: c.textSecondary),
                ),
                const SizedBox(height: 8),
                Wrap(
                  spacing: 6,
                  runSpacing: 6,
                  children: [
                    StatusBadge(label: '+${run['added'] ?? 0} added', tone: BadgeTone.online),
                    StatusBadge(label: '~${run['changed'] ?? 0} changed', tone: BadgeTone.neutral),
                    StatusBadge(label: '${run['entities_saved'] ?? 0} entities', tone: BadgeTone.neutral),
                    StatusBadge(label: '${run['facts_saved'] ?? 0} facts', tone: BadgeTone.neutral),
                    if (((run['conflicts'] as num?)?.toInt() ?? 0) > 0)
                      StatusBadge(label: '${run['conflicts']} conflicts', tone: BadgeTone.approval),
                  ],
                ),
                if ((run['error'] ?? '').toString().isNotEmpty) ...[
                  const SizedBox(height: 8),
                  Text(
                    run['error'].toString(),
                    style: TextStyle(fontSize: 12, color: c.statusDanger),
                  ),
                ],
                if (steps.isNotEmpty) ...[
                  const SizedBox(height: 12),
                  Divider(height: 1, color: c.borderSubtle),
                  const SizedBox(height: 8),
                  Text(
                    'STEPS (${steps.length})',
                    style: AlbertoTypography.mono(fontSize: 10.5, color: c.textSecondary),
                  ),
                  const SizedBox(height: 6),
                  for (final s in steps)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 4),
                      child: Row(
                        children: [
                          StatusBadge(
                            label: (s['status'] ?? '').toString(),
                            tone: _runTone((s['status'] ?? '').toString()),
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              '${s['stage'] ?? ''}${s['tool_name'] != null ? ' · ${s['tool_name']}' : ''}',
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(fontSize: 12, color: c.textPrimary),
                            ),
                          ),
                          Text(
                            _formatDuration(s['duration_ms']),
                            style: AlbertoTypography.mono(fontSize: 11, color: c.textSecondary),
                          ),
                        ],
                      ),
                    ),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _kpiTile(AlbertoColors c, String label, String value, {Color? valueColor}) {
    return Expanded(
      child: SurfaceCard(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              label,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(fontSize: 10.5, color: c.textSecondary),
            ),
            const SizedBox(height: 2),
            Text(
              value,
              style: AlbertoTypography.mono(
                fontSize: 14,
                fontWeight: FontWeight.w700,
                color: valueColor ?? c.textPrimary,
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildEventsTab(AlbertoColors c) {
    final agents = ref.watch(sessionProvider).agents;
    final onlineCount = agents.where((a) => a.status == 'online' || a.status == 'working').length;
    final sleepingCount =
        agents.where((a) => a.status == 'sleeping' || a.status == 'offline').length;
    final driftCount = (_mcpDrift['last_drifted'] as num?)?.toInt() ?? 0;
    final driftErrors = (_mcpDrift['last_errors'] as List<dynamic>?)?.length ?? 0;
    final driftLabel = driftErrors > 0 ? '$driftErrors err' : (driftCount > 0 ? '$driftCount drift' : 'Clean');
    final filtered = _filteredEvents;

    return ListView(
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.fromLTRB(
        AlbertoSpacing.s3,
        AlbertoSpacing.s2,
        AlbertoSpacing.s3,
        AlbertoSpacing.s6,
      ),
      children: [
        Row(
          children: [
            _kpiTile(c, 'Active Agents', '$onlineCount', valueColor: c.statusOnline),
            const SizedBox(width: 8),
            _kpiTile(c, 'Sleeping', '$sleepingCount'),
            const SizedBox(width: 8),
            _kpiTile(c, 'Events', '${_liveEvents.length + _auditEvents.length}'),
            const SizedBox(width: 8),
            _kpiTile(
              c,
              'MCP Drift',
              driftLabel,
              valueColor: driftErrors > 0
                  ? c.statusDanger
                  : (driftCount > 0 ? c.statusApproval : c.statusOnline),
            ),
          ],
        ),
        const SizedBox(height: AlbertoSpacing.s3),
        TextField(
          onChanged: (v) => setState(() => _search = v),
          decoration: InputDecoration(
            isDense: true,
            hintText: 'Filter events…',
            prefixIcon: const Icon(Icons.search, size: 17),
            contentPadding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
            border: OutlineInputBorder(
              borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
              borderSide: BorderSide(color: c.borderSubtle),
            ),
          ),
        ),
        const SizedBox(height: AlbertoSpacing.s2),
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: Row(
            children: [
              for (final (id, label) in _categories)
                Padding(
                  padding: const EdgeInsets.only(right: 6),
                  child: ChoiceChip(
                    label: Text(label, style: const TextStyle(fontSize: 11.5)),
                    selected: _category == id,
                    visualDensity: VisualDensity.compact,
                    onSelected: (_) => setState(() => _category = id),
                  ),
                ),
            ],
          ),
        ),
        const SizedBox(height: AlbertoSpacing.s2),
        if (filtered.isEmpty)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 28),
            child: Center(
              child: Text(
                'No matching events.',
                style: TextStyle(fontSize: 12.5, color: c.textSecondary),
              ),
            ),
          )
        else
          SurfaceCard(
            padding: EdgeInsets.zero,
            child: ListView.separated(
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              itemCount: filtered.length,
              separatorBuilder: (_, __) => Divider(height: 1, color: c.borderSubtle),
              itemBuilder: (_, idx) {
                final ev = filtered[idx];
                final tel = _telemetryChip(ev);
                return InkWell(
                  onTap: () => _showEventDetail(ev),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            StatusBadge(label: ev.type, tone: _eventTone(ev.type)),
                            const SizedBox(width: 6),
                            if (ev.source == 'live')
                              const StatusBadge(label: 'LIVE', tone: BadgeTone.online),
                            const Spacer(),
                            Text(
                              _formatTs(ev.ts),
                              style: AlbertoTypography.mono(fontSize: 10.5, color: c.textSecondary),
                            ),
                          ],
                        ),
                        const SizedBox(height: 4),
                        Text(
                          ev.summary,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(fontSize: 12.5, color: c.textPrimary),
                        ),
                        if (tel.isNotEmpty) ...[
                          const SizedBox(height: 3),
                          Text(
                            tel,
                            style: AlbertoTypography.mono(fontSize: 10.5, color: c.textSecondary),
                          ),
                        ],
                      ],
                    ),
                  ),
                );
              },
            ),
          ),
      ],
    );
  }

  Widget _buildHarvestTab(AlbertoColors c) {
    final totals = _harvestStatus['totals_24h'] is Map
        ? Map<String, dynamic>.from(_harvestStatus['totals_24h'] as Map)
        : const <String, dynamic>{};
    final recall = _harvestStatus['recall_kpi'] is Map
        ? Map<String, dynamic>.from(_harvestStatus['recall_kpi'] as Map)
        : const <String, dynamic>{};
    final failing = (_harvestStatus['failing_recipes'] as List<dynamic>? ?? const [])
        .whereType<Map>()
        .toList();
    final isRunning = _harvestStatus['is_running'] == true;
    final hitRate = ((recall['hit_rate'] as num?)?.toDouble() ?? 0) * 100;

    return ListView(
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.fromLTRB(
        AlbertoSpacing.s3,
        AlbertoSpacing.s2,
        AlbertoSpacing.s3,
        AlbertoSpacing.s6,
      ),
      children: [
        Row(
          children: [
            _kpiTile(c, '24h Runs', '${totals['runs'] ?? 0}'),
            const SizedBox(width: 8),
            _kpiTile(c, 'Entities', '${totals['entities_saved'] ?? 0}', valueColor: c.statusOnline),
            const SizedBox(width: 8),
            _kpiTile(c, 'Facts', '${totals['facts_saved'] ?? 0}'),
            const SizedBox(width: 8),
            _kpiTile(c, 'Recall Hit', '${hitRate.round()}%'),
          ],
        ),
        const SizedBox(height: AlbertoSpacing.s3),
        SurfaceCard(
          child: Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        const Text(
                          'Memory Harvest',
                          style: TextStyle(fontSize: 13.5, fontWeight: FontWeight.w600),
                        ),
                        const SizedBox(width: 6),
                        StatusBadge(
                          label: isRunning ? 'RUNNING' : (_harvestStatus['enabled'] == true ? 'IDLE' : 'OFF'),
                          tone: isRunning
                              ? BadgeTone.working
                              : (_harvestStatus['enabled'] == true ? BadgeTone.online : BadgeTone.offline),
                        ),
                      ],
                    ),
                    const SizedBox(height: 2),
                    Text(
                      '+${totals['added'] ?? 0} added · ~${totals['changed'] ?? 0} changed · ${totals['conflicts'] ?? 0} conflicts (24h)',
                      style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                    ),
                  ],
                ),
              ),
              FilledButton.tonalIcon(
                onPressed: _triggeringHarvest || isRunning ? null : _triggerHarvest,
                icon: const Icon(Icons.play_arrow_rounded, size: 16),
                label: Text(_triggeringHarvest ? 'Starting…' : 'Run Now'),
              ),
            ],
          ),
        ),
        if (failing.isNotEmpty) ...[
          const SizedBox(height: AlbertoSpacing.s2),
          SurfaceCard(
            child: Row(
              children: [
                Icon(Icons.warning_amber_rounded, size: 17, color: c.statusApproval),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    '${failing.length} failing harvest ${failing.length == 1 ? 'recipe' : 'recipes'}',
                    style: TextStyle(fontSize: 12.5, color: c.statusApproval, fontWeight: FontWeight.w600),
                  ),
                ),
              ],
            ),
          ),
        ],
        const SizedBox(height: AlbertoSpacing.s2),
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: Row(
            children: [
              for (final (id, label) in const [
                ('all', 'All'),
                ('completed', 'Completed'),
                ('failed', 'Failed'),
              ])
                Padding(
                  padding: const EdgeInsets.only(right: 6),
                  child: ChoiceChip(
                    label: Text(label, style: const TextStyle(fontSize: 11.5)),
                    selected: _harvestFilter == id,
                    visualDensity: VisualDensity.compact,
                    onSelected: (_) => setState(() => _harvestFilter = id),
                  ),
                ),
            ],
          ),
        ),
        const SizedBox(height: AlbertoSpacing.s2),
        Builder(
          builder: (_) {
            final visibleRuns = _harvestRuns.where((run) {
              if (_harvestFilter == 'all') return true;
              final s = (run['status'] ?? '').toString().toLowerCase();
              if (_harvestFilter == 'completed') {
                return s == 'completed' || s == 'ok' || s == 'success';
              }
              return s == 'failed' || s == 'error';
            }).toList();
            if (visibleRuns.isEmpty) {
              return Padding(
                padding: const EdgeInsets.symmetric(vertical: 28),
                child: Center(
                  child: Text(
                    _harvestFilter == 'all'
                        ? 'No harvest runs recorded yet.'
                        : 'No $_harvestFilter harvest runs.',
                    style: TextStyle(fontSize: 12.5, color: c.textSecondary),
                  ),
                ),
              );
            }
            return SurfaceCard(
              padding: EdgeInsets.zero,
              child: ListView.separated(
                shrinkWrap: true,
                physics: const NeverScrollableScrollPhysics(),
                itemCount: visibleRuns.length,
                separatorBuilder: (_, __) => Divider(height: 1, color: c.borderSubtle),
                itemBuilder: (_, idx) {
                  final run = visibleRuns[idx];
                  final status = (run['status'] ?? 'unknown').toString();
                  return InkWell(
                    onTap: () => _showHarvestRunDetail(run),
                    child: Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              StatusBadge(label: status, tone: _runTone(status)),
                              const SizedBox(width: 6),
                              Text(
                                (run['trigger'] ?? '').toString(),
                                style: TextStyle(fontSize: 11.5, color: c.textSecondary),
                              ),
                              const Spacer(),
                              Text(
                                _formatTs((run['started_at'] ?? '').toString()),
                                style: AlbertoTypography.mono(fontSize: 10.5, color: c.textSecondary),
                              ),
                            ],
                          ),
                          const SizedBox(height: 4),
                          Text(
                            '+${run['added'] ?? 0} added · ~${run['changed'] ?? 0} changed · ${run['entities_saved'] ?? 0} entities · ${run['facts_saved'] ?? 0} facts',
                            style: AlbertoTypography.mono(fontSize: 11, color: c.textPrimary),
                          ),
                          if ((run['error'] ?? '').toString().isNotEmpty) ...[
                            const SizedBox(height: 2),
                            Text(
                              run['error'].toString(),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(fontSize: 11, color: c.statusDanger),
                            ),
                          ],
                        ],
                      ),
                    ),
                  );
                },
              ),
            );
          },
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;
    return Scaffold(
      backgroundColor: c.bgCanvas,
      body: SafeArea(
        child: Column(
          children: [
            Container(
              height: 44,
              padding: const EdgeInsets.symmetric(horizontal: AlbertoSpacing.s2),
              decoration: BoxDecoration(
                color: c.bgSurface,
                border: Border(bottom: BorderSide(color: c.borderSubtle, width: 1)),
              ),
              child: Row(
                children: [
                  IconButton(
                    tooltip: 'Back',
                    padding: EdgeInsets.zero,
                    constraints: const BoxConstraints(minWidth: 34, minHeight: 34),
                    icon: Icon(Icons.arrow_back_rounded, size: 18, color: c.textPrimary),
                    onPressed: () => context.pop(),
                  ),
                  Icon(Icons.monitor_heart_outlined, size: 16, color: c.accentPrimary),
                  const SizedBox(width: 6),
                  Text(
                    'Observability',
                    style: TextStyle(
                      fontSize: 14,
                      fontWeight: FontWeight.w600,
                      letterSpacing: -0.2,
                      color: c.textPrimary,
                    ),
                  ),
                  const Spacer(),
                  StatusBadge(
                    label: _liveEvents.isNotEmpty ? 'LIVE' : 'SYNC',
                    tone: _liveEvents.isNotEmpty ? BadgeTone.online : BadgeTone.neutral,
                  ),
                  const SizedBox(width: 4),
                  IconButton(
                    tooltip: 'Refresh',
                    padding: EdgeInsets.zero,
                    constraints: const BoxConstraints(minWidth: 34, minHeight: 34),
                    icon: Icon(Icons.refresh_rounded, size: 18, color: c.textSecondary),
                    onPressed: _loadAll,
                  ),
                ],
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(
                AlbertoSpacing.s3,
                AlbertoSpacing.s2,
                AlbertoSpacing.s3,
                AlbertoSpacing.s1,
              ),
              child: AlbertoSegmentedControl<_ObsTab>(
                value: _tab,
                onChanged: (v) => setState(() => _tab = v),
                options: const [
                  SegmentOption(
                    value: _ObsTab.events,
                    label: 'Events',
                    icon: Icons.bolt_outlined,
                  ),
                  SegmentOption(
                    value: _ObsTab.harvest,
                    label: 'Harvest',
                    icon: Icons.inventory_2_outlined,
                  ),
                ],
              ),
            ),
            if (_error != null)
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: AlbertoSpacing.s3, vertical: 6),
                child: Text(_error!, style: TextStyle(fontSize: 12, color: c.statusDanger)),
              ),
            Expanded(
              child: _loading
                  ? const Center(child: CircularProgressIndicator(strokeWidth: 2))
                  : RefreshIndicator(
                      onRefresh: _loadAll,
                      child: _tab == _ObsTab.events
                          ? _buildEventsTab(c)
                          : _buildHarvestTab(c),
                    ),
            ),
          ],
        ),
      ),
    );
  }
}

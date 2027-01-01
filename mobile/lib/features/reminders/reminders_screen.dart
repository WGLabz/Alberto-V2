import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import '../../api/models.dart';
import '../../shared/error_mapper.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../../shared/widgets/segmented_control.dart';

/// Unified Clock & Reminders screen: Alarms, Timers & Reminders, and Stopwatch with Laps.
class RemindersScreen extends ConsumerStatefulWidget {
  const RemindersScreen({super.key});

  @override
  ConsumerState<RemindersScreen> createState() => _RemindersScreenState();
}

class _RemindersScreenState extends ConsumerState<RemindersScreen>
    with SingleTickerProviderStateMixin {
  late final TabController _tabCtrl;
  bool _loading = true;
  String? _error;
  List<ClockItem> _jobs = const [];
  Timer? _ticker;
  DateTime _now = DateTime.now().toUtc();

  // Stopwatch state
  final Stopwatch _sw = Stopwatch();
  Timer? _swTicker;
  final List<_StopwatchLap> _laps = [];

  @override
  void initState() {
    super.initState();
    _tabCtrl = TabController(length: 3, vsync: this);
    _tabCtrl.addListener(() {
      if (mounted) setState(() {});
    });
    unawaited(_load());
    _ticker = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted) setState(() => _now = DateTime.now().toUtc());
    });
  }

  @override
  void dispose() {
    _ticker?.cancel();
    _swTicker?.cancel();
    _tabCtrl.dispose();
    super.dispose();
  }

  List<ClockItem> get _alarmJobs => _jobs.where((j) => j.isAlarm).toList();

  List<ClockItem> get _reminderJobs => _jobs.where((j) => !j.isAlarm).toList();

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final items = await ref.read(apiClientProvider).listClockItems();
      if (!mounted) return;
      setState(() {
        _jobs = items;
        _loading = false;
      });
      unawaited(
        ref.read(localNotificationServiceProvider).syncScheduledReminders(items),
      );
    } catch (err) {
      if (!mounted) return;
      setState(() {
        _error = mapApiError(err);
        _loading = false;
      });
    }
  }

  Future<void> _quickTimer(int minutes) async {
    try {
      await ref.read(apiClientProvider).createClockItem({
        'kind': 'timer',
        'title': '${minutes}m Timer',
        'spoken_message': '$minutes minute timer finished',
        'schedule_kind': 'once',
        'delay_seconds': minutes * 60,
      });
      await _load();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('${minutes}m timer started')),
        );
      }
    } catch (err) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(mapApiError(err))));
      }
    }
  }

  Future<void> _snooze(ClockItem job, int minutes) async {
    if (job.id.isEmpty) return;
    try {
      await ref.read(apiClientProvider).patchClockItem(job.id, {
        'delay_seconds': minutes * 60,
        'status': 'active',
      });
      await _load();
    } catch (err) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(mapApiError(err))));
      }
    }
  }

  Future<void> _toggleEnabled(ClockItem job) async {
    if (job.id.isEmpty) return;
    final nextStatus = job.isActive ? 'paused' : 'active';
    try {
      await ref.read(apiClientProvider).patchClockItem(job.id, {'status': nextStatus});
      await _load();
    } catch (err) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(mapApiError(err))));
      }
    }
  }

  Future<void> _deleteJob(ClockItem job) async {
    if (job.id.isEmpty) return;
    try {
      await ref.read(apiClientProvider).deleteClockItem(job.id);
      await _load();
    } catch (err) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(mapApiError(err))));
      }
    }
  }

  // --- Stopwatch controls ---
  void _swStartPause() {
    if (_sw.isRunning) {
      _sw.stop();
      _swTicker?.cancel();
      _swTicker = null;
    } else {
      _sw.start();
      _swTicker?.cancel();
      _swTicker = Timer.periodic(const Duration(milliseconds: 30), (_) {
        if (mounted) setState(() {});
      });
    }
    setState(() {});
  }

  void _swLap() {
    if (!_sw.isRunning && _sw.elapsedMilliseconds == 0) return;
    final total = _sw.elapsed;
    final prev = _laps.isNotEmpty ? _laps.first.total : Duration.zero;
    final split = total - prev;
    setState(() {
      _laps.insert(
        0,
        _StopwatchLap(
          index: _laps.length + 1,
          split: split.isNegative ? Duration.zero : split,
          total: total,
        ),
      );
    });
  }

  void _swReset() {
    _sw.stop();
    _sw.reset();
    _swTicker?.cancel();
    _swTicker = null;
    setState(() => _laps.clear());
  }

  String _formatDuration(Duration d) {
    final cs = (d.inMilliseconds ~/ 10) % 100;
    final sec = d.inSeconds % 60;
    final min = d.inMinutes % 60;
    final hrs = d.inHours;
    final core =
        '${min.toString().padLeft(2, '0')}:${sec.toString().padLeft(2, '0')}.${cs.toString().padLeft(2, '0')}';
    return hrs > 0 ? '${hrs.toString().padLeft(2, '0')}:$core' : core;
  }

  String _countdown(ClockItem job) {
    final raw = job.nextRunAt ?? job.runAt;
    if (raw == null || raw.isEmpty) return '';
    final dt = DateTime.tryParse(raw)?.toUtc();
    if (dt == null) return '';
    final diff = dt.difference(_now);
    if (diff.isNegative) return 'Due';
    final totalSec = diff.inSeconds;
    final h = totalSec ~/ 3600;
    final m = (totalSec % 3600) ~/ 60;
    final s = totalSec % 60;
    if (h > 0) return '${h}h ${m.toString().padLeft(2, '0')}m';
    if (m > 0) return '${m}m ${s.toString().padLeft(2, '0')}s';
    return '${s}s';
  }

  String _formatLocalTime(String? iso) {
    if (iso == null || iso.isEmpty) return '—';
    final dt = DateTime.tryParse(iso)?.toLocal();
    if (dt == null) return iso;
    return DateFormat('MMM d, HH:mm').format(dt);
  }

  String _formatAlarmClock(ClockItem job) {
    if (job.scheduleKind == 'cron' && job.cronExpr != null) {
      final parts = job.cronExpr!.trim().split(RegExp(r'\s+'));
      if (parts.length >= 2) {
        final m = int.tryParse(parts[0]);
        final h = int.tryParse(parts[1]);
        if (h != null && m != null) {
          return '${h.toString().padLeft(2, '0')}:${m.toString().padLeft(2, '0')}';
        }
      }
    }
    final raw = job.nextRunAt ?? job.runAt;
    if (raw != null && raw.isNotEmpty) {
      final dt = DateTime.tryParse(raw)?.toLocal();
      if (dt != null) {
        return DateFormat('HH:mm').format(dt);
      }
    }
    return '--:--';
  }

  String _formatAlarmRepeat(ClockItem job) {
    if (job.scheduleKind != 'cron' || job.cronExpr == null) return 'One-time';
    final parts = job.cronExpr!.trim().split(RegExp(r'\s+'));
    final dow = parts.length >= 5 ? parts[4] : '*';
    if (dow == '*') return 'Every day';
    if (dow == '1-5' || dow == '1,2,3,4,5') return 'Weekdays';
    if (dow == '0,6' || dow == '6,0') return 'Weekends';
    const names = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
    return dow
        .split(',')
        .map((d) {
          final i = int.tryParse(d);
          return (i != null && i >= 0 && i < 7) ? names[i] : d;
        })
        .join(', ');
  }

  Future<void> _openCreateReminderSheet() async {
    final created = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      builder: (ctx) => _CreateReminderSheet(
        onSubmit: (payload) async {
          await ref.read(apiClientProvider).createClockItem(payload);
        },
      ),
    );
    if (created == true && mounted) {
      await _load();
    }
  }

  Future<void> _openCreateAlarmSheet() async {
    final created = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      builder: (ctx) => _CreateAlarmSheet(
        onSubmit: (payload) async {
          await ref.read(apiClientProvider).createClockItem(payload);
        },
      ),
    );
    if (created == true && mounted) {
      await _load();
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;
    final tabIdx = _tabCtrl.index;

    return Scaffold(
      backgroundColor: c.bgCanvas,
      floatingActionButton: tabIdx == 2
          ? null
          : FloatingActionButton.extended(
              onPressed: tabIdx == 0 ? _openCreateAlarmSheet : _openCreateReminderSheet,
              icon: Icon(tabIdx == 0 ? Icons.add_alarm_rounded : Icons.add_rounded),
              label: Text(tabIdx == 0 ? 'New Alarm' : 'New Reminder'),
            ),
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
                    onPressed: () => Navigator.of(context).maybePop(),
                  ),
                  Icon(Icons.alarm_outlined, size: 16, color: c.accentPrimary),
                  const SizedBox(width: 6),
                  Text(
                    'Clock & Reminders',
                    style: TextStyle(
                      fontSize: 14,
                      fontWeight: FontWeight.w600,
                      letterSpacing: -0.2,
                      color: c.textPrimary,
                    ),
                  ),
                  const Spacer(),
                  IconButton(
                    tooltip: 'Refresh',
                    padding: EdgeInsets.zero,
                    constraints: const BoxConstraints(minWidth: 34, minHeight: 34),
                    icon: Icon(Icons.refresh_rounded, size: 18, color: c.textSecondary),
                    onPressed: _load,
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
              child: AlbertoSegmentedControl<int>(
                value: tabIdx,
                onChanged: (idx) => _tabCtrl.animateTo(idx),
                options: [
                  SegmentOption(
                    value: 0,
                    label: 'Alarms',
                    count: _alarmJobs.isNotEmpty ? _alarmJobs.length : null,
                    icon: Icons.alarm_outlined,
                  ),
                  SegmentOption(
                    value: 1,
                    label: 'Reminders',
                    count: _reminderJobs.isNotEmpty ? _reminderJobs.length : null,
                    icon: Icons.notifications_active_outlined,
                  ),
                  const SegmentOption(
                    value: 2,
                    label: 'Stopwatch',
                    icon: Icons.timer_outlined,
                  ),
                ],
              ),
            ),
            Expanded(
              child: TabBarView(
                controller: _tabCtrl,
                children: [
                  _buildAlarmsTab(c),
                  _buildRemindersTab(c),
                  _buildStopwatchTab(c),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildAlarmsTab(AlbertoColors c) {
    if (_loading) return const Center(child: CircularProgressIndicator());
    if (_error != null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(20),
          child: Text(_error!, style: TextStyle(color: c.statusDanger)),
        ),
      );
    }
    final alarms = _alarmJobs;
    if (alarms.isEmpty) {
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.alarm_off_rounded, size: 42, color: c.textSecondary),
            const SizedBox(height: 10),
            Text('No alarms set', style: TextStyle(color: c.textPrimary, fontSize: 15, fontWeight: FontWeight.w600)),
            const SizedBox(height: 4),
            Text('Tap New Alarm to schedule a looping alarm.', style: TextStyle(color: c.textSecondary, fontSize: 12)),
          ],
        ),
      );
    }
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView.separated(
        padding: const EdgeInsets.fromLTRB(14, 12, 14, 88),
        itemCount: alarms.length,
        separatorBuilder: (_, __) => const SizedBox(height: 8),
        itemBuilder: (context, idx) {
          final a = alarms[idx];
          final label = a.title;
          return Container(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
            decoration: BoxDecoration(
              color: c.bgSurface,
              borderRadius: BorderRadius.circular(12),
              border: Border.all(color: c.borderSubtle),
            ),
            child: Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        _formatAlarmClock(a),
                        style: TextStyle(
                          fontFamily: 'JetBrainsMono',
                          fontSize: 28,
                          fontWeight: FontWeight.w700,
                          color: a.isActive ? c.textPrimary : c.textSecondary,
                        ),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        '${label.isNotEmpty ? label : 'Alarm'} · ${_formatAlarmRepeat(a)}',
                        style: TextStyle(fontSize: 12.5, color: c.textSecondary),
                      ),
                    ],
                  ),
                ),
                Switch(
                  value: a.isActive,
                  onChanged: (_) => _toggleEnabled(a),
                ),
                IconButton(
                  tooltip: 'Delete alarm',
                  icon: Icon(Icons.delete_outline, size: 19, color: c.statusDanger),
                  onPressed: () => _deleteJob(a),
                ),
              ],
            ),
          );
        },
      ),
    );
  }

  Widget _buildRemindersTab(AlbertoColors c) {
    final jobs = _reminderJobs;
    return Column(
      children: [
        Container(
          width: double.infinity,
          padding: const EdgeInsets.fromLTRB(14, 10, 14, 10),
          decoration: BoxDecoration(
            color: c.bgSurface,
            border: Border(bottom: BorderSide(color: c.borderSubtle)),
          ),
          child: SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: [
                Text('Quick timer:', style: TextStyle(fontSize: 12, color: c.textSecondary)),
                const SizedBox(width: 8),
                for (final mins in const [5, 10, 15, 30, 60]) ...[
                  ActionChip(
                    label: Text(mins == 60 ? '1h' : '${mins}m'),
                    visualDensity: VisualDensity.compact,
                    onPressed: () => _quickTimer(mins),
                  ),
                  const SizedBox(width: 6),
                ],
              ],
            ),
          ),
        ),
        Expanded(
          child: _loading
              ? const Center(child: CircularProgressIndicator())
              : _error != null
                  ? Center(
                      child: Padding(
                        padding: const EdgeInsets.all(20),
                        child: Text(_error!, style: TextStyle(color: c.statusDanger)),
                      ),
                    )
                  : jobs.isEmpty
                      ? Center(
                          child: Column(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Icon(Icons.notifications_off_outlined, size: 40, color: c.textSecondary),
                              const SizedBox(height: 10),
                              Text('No timers or reminders yet', style: TextStyle(color: c.textPrimary, fontSize: 14)),
                              const SizedBox(height: 4),
                              Text('Tap a quick timer above or New Reminder.', style: TextStyle(color: c.textSecondary, fontSize: 12)),
                            ],
                          ),
                        )
                      : RefreshIndicator(
                          onRefresh: _load,
                          child: ListView.separated(
                            padding: const EdgeInsets.fromLTRB(14, 12, 14, 88),
                            itemCount: jobs.length,
                            separatorBuilder: (_, __) => const SizedBox(height: 8),
                            itemBuilder: (context, idx) {
                              final job = jobs[idx];
                              final enabled = job.isActive;
                              final isOnce = job.scheduleKind == 'once';
                              final cd = isOnce && enabled ? _countdown(job) : '';

                              return Container(
                                padding: const EdgeInsets.all(12),
                                decoration: BoxDecoration(
                                  color: c.bgSurface,
                                  borderRadius: BorderRadius.circular(10),
                                  border: Border.all(color: c.borderSubtle),
                                ),
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Row(
                                      children: [
                                        Icon(
                                          isOnce ? Icons.timer_outlined : Icons.repeat_rounded,
                                          size: 16,
                                          color: enabled ? c.accentPrimary : c.textSecondary,
                                        ),
                                        const SizedBox(width: 8),
                                        Expanded(
                                          child: Text(
                                            job.title.isNotEmpty ? job.title : 'Reminder',
                                            style: TextStyle(
                                              fontSize: 14,
                                              fontWeight: FontWeight.w600,
                                              color: enabled ? c.textPrimary : c.textSecondary,
                                            ),
                                          ),
                                        ),
                                        if (cd.isNotEmpty)
                                          Container(
                                            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                                            decoration: BoxDecoration(
                                              color: c.accentSoft,
                                              borderRadius: BorderRadius.circular(6),
                                            ),
                                            child: Text(
                                              cd,
                                              style: TextStyle(
                                                fontFamily: 'JetBrainsMono',
                                                fontSize: 12,
                                                fontWeight: FontWeight.w600,
                                                color: c.accentPrimary,
                                              ),
                                            ),
                                          ),
                                      ],
                                    ),
                                    if (job.spokenMessage.isNotEmpty &&
                                        job.spokenMessage != job.title) ...[
                                      const SizedBox(height: 4),
                                      Text(
                                        job.spokenMessage,
                                        style: TextStyle(fontSize: 12, color: c.textSecondary),
                                      ),
                                    ],
                                    const SizedBox(height: 6),
                                    Row(
                                      children: [
                                        Expanded(
                                          child: Text(
                                            isOnce
                                                ? 'Next: ${_formatLocalTime(job.nextRunAt ?? job.runAt)}'
                                                : 'Cron: ${job.cronExpr ?? '—'} · Next: ${_formatLocalTime(job.nextRunAt ?? job.runAt)}',
                                            style: TextStyle(fontSize: 11, color: c.textSecondary),
                                            overflow: TextOverflow.ellipsis,
                                          ),
                                        ),
                                        if (isOnce)
                                          TextButton(
                                            onPressed: () => _snooze(job, 5),
                                            style: TextButton.styleFrom(
                                              visualDensity: VisualDensity.compact,
                                              padding: const EdgeInsets.symmetric(horizontal: 8),
                                            ),
                                            child: const Text('+5m', style: TextStyle(fontSize: 12)),
                                          ),
                                        IconButton(
                                          tooltip: enabled ? 'Pause' : 'Resume',
                                          visualDensity: VisualDensity.compact,
                                          icon: Icon(
                                            enabled ? Icons.pause_circle_outline : Icons.play_circle_outline,
                                            size: 18,
                                            color: c.textSecondary,
                                          ),
                                          onPressed: () => _toggleEnabled(job),
                                        ),
                                        IconButton(
                                          tooltip: 'Delete',
                                          visualDensity: VisualDensity.compact,
                                          icon: Icon(Icons.delete_outline, size: 18, color: c.statusDanger),
                                          onPressed: () => _deleteJob(job),
                                        ),
                                      ],
                                    ),
                                  ],
                                ),
                              );
                            },
                          ),
                        ),
        ),
      ],
    );
  }

  Widget _buildStopwatchTab(AlbertoColors c) {
    int? fastestIdx;
    int? slowestIdx;
    if (_laps.length >= 2) {
      var best = _laps.first;
      var worst = _laps.first;
      for (final l in _laps) {
        if (l.split < best.split) best = l;
        if (l.split > worst.split) worst = l;
      }
      fastestIdx = best.index;
      slowestIdx = worst.index;
    }

    return Column(
      children: [
        Container(
          width: double.infinity,
          padding: const EdgeInsets.symmetric(vertical: 28, horizontal: 16),
          decoration: BoxDecoration(
            color: c.bgSurface,
            border: Border(bottom: BorderSide(color: c.borderSubtle)),
          ),
          child: Column(
            children: [
              Text(
                _formatDuration(_sw.elapsed),
                style: TextStyle(
                  fontFamily: 'JetBrainsMono',
                  fontSize: 44,
                  fontWeight: FontWeight.w700,
                  color: c.textPrimary,
                ),
              ),
              const SizedBox(height: 20),
              Row(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  OutlinedButton.icon(
                    onPressed: (_sw.isRunning || _sw.elapsedMilliseconds > 0) ? _swLap : null,
                    icon: const Icon(Icons.flag_outlined, size: 16),
                    label: const Text('Lap'),
                  ),
                  const SizedBox(width: 12),
                  FilledButton.icon(
                    onPressed: _swStartPause,
                    icon: Icon(_sw.isRunning ? Icons.pause_rounded : Icons.play_arrow_rounded),
                    label: Text(_sw.isRunning
                        ? 'Pause'
                        : (_sw.elapsedMilliseconds > 0 ? 'Resume' : 'Start')),
                  ),
                  const SizedBox(width: 12),
                  TextButton.icon(
                    onPressed: (_sw.elapsedMilliseconds > 0 || _laps.isNotEmpty) ? _swReset : null,
                    icon: const Icon(Icons.refresh_rounded, size: 16),
                    label: const Text('Reset'),
                  ),
                ],
              ),
            ],
          ),
        ),
        Expanded(
          child: _laps.isEmpty
              ? Center(
                  child: Text(
                    'Tap Lap while running to record splits.',
                    style: TextStyle(color: c.textSecondary, fontSize: 13),
                  ),
                )
              : ListView.separated(
                  padding: const EdgeInsets.all(14),
                  itemCount: _laps.length,
                  separatorBuilder: (_, __) => Divider(height: 1, color: c.borderSubtle),
                  itemBuilder: (context, idx) {
                    final lap = _laps[idx];
                    final isFast = lap.index == fastestIdx;
                    final isSlow = lap.index == slowestIdx;
                    final accent = isFast
                        ? c.statusOnline
                        : (isSlow ? c.statusDanger : c.textPrimary);
                    return Padding(
                      padding: const EdgeInsets.symmetric(vertical: 10, horizontal: 4),
                      child: Row(
                        children: [
                          SizedBox(
                            width: 64,
                            child: Text(
                              'Lap ${lap.index}',
                              style: TextStyle(
                                fontWeight: FontWeight.w600,
                                fontSize: 13,
                                color: accent,
                              ),
                            ),
                          ),
                          Expanded(
                            child: Text(
                              _formatDuration(lap.split),
                              style: TextStyle(
                                fontFamily: 'JetBrainsMono',
                                fontSize: 14,
                                fontWeight: FontWeight.w600,
                                color: accent,
                              ),
                            ),
                          ),
                          Text(
                            _formatDuration(lap.total),
                            style: TextStyle(
                              fontFamily: 'JetBrainsMono',
                              fontSize: 13,
                              color: c.textSecondary,
                            ),
                          ),
                        ],
                      ),
                    );
                  },
                ),
        ),
      ],
    );
  }
}

class _StopwatchLap {
  const _StopwatchLap({
    required this.index,
    required this.split,
    required this.total,
  });

  final int index;
  final Duration split;
  final Duration total;
}

class _CreateAlarmSheet extends StatefulWidget {
  const _CreateAlarmSheet({required this.onSubmit});

  final Future<void> Function(Map<String, dynamic> payload) onSubmit;

  @override
  State<_CreateAlarmSheet> createState() => _CreateAlarmSheetState();
}

class _CreateAlarmSheetState extends State<_CreateAlarmSheet> {
  TimeOfDay _time = const TimeOfDay(hour: 7, minute: 0);
  final _labelCtrl = TextEditingController(text: 'Wake up');
  final _spokenCtrl = TextEditingController();
  final Set<int> _days = {1, 2, 3, 4, 5}; // 0=Sun..6=Sat
  bool _saving = false;
  String? _error;

  static const _dayDefs = [
    (1, 'M'),
    (2, 'T'),
    (3, 'W'),
    (4, 'T'),
    (5, 'F'),
    (6, 'S'),
    (0, 'S'),
  ];

  @override
  void dispose() {
    _labelCtrl.dispose();
    _spokenCtrl.dispose();
    super.dispose();
  }

  Future<void> _pickTime() async {
    final picked = await showTimePicker(context: context, initialTime: _time);
    if (picked != null && mounted) {
      setState(() => _time = picked);
    }
  }

  Future<void> _submit() async {
    final cleanLabel = _labelCtrl.text.trim().isEmpty ? 'Alarm' : _labelCtrl.text.trim();
    final hh = _time.hour.toString().padLeft(2, '0');
    final mm = _time.minute.toString().padLeft(2, '0');
    final spoken = _spokenCtrl.text.trim();
    final Map<String, dynamic> body = {
      'kind': 'alarm',
      'title': cleanLabel,
      'spoken_message': spoken.isNotEmpty ? spoken : '$cleanLabel ($hh:$mm)',
    };
    if (_days.isNotEmpty) {
      final sorted = _days.toList()..sort();
      final dow = sorted.length == 7 ? '*' : sorted.join(',');
      body['schedule_kind'] = 'cron';
      body['cron_expr'] = '${_time.minute} ${_time.hour} * * $dow';
    } else {
      final now = DateTime.now();
      var target = DateTime(now.year, now.month, now.day, _time.hour, _time.minute);
      if (!target.isAfter(now)) {
        target = target.add(const Duration(days: 1));
      }
      body['schedule_kind'] = 'once';
      body['run_at'] = target.toUtc().toIso8601String();
    }

    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      await widget.onSubmit(body);
      if (mounted) Navigator.of(context).pop(true);
    } catch (err) {
      if (mounted) {
        setState(() {
          _saving = false;
          _error = mapApiError(err);
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final bottom = MediaQuery.of(context).viewInsets.bottom;
    final hh = _time.hour.toString().padLeft(2, '0');
    final mm = _time.minute.toString().padLeft(2, '0');
    return Padding(
      padding: EdgeInsets.fromLTRB(16, 16, 16, bottom + 16),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Text('New Alarm', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
          const SizedBox(height: 12),
          OutlinedButton.icon(
            onPressed: _pickTime,
            icon: const Icon(Icons.access_time_rounded),
            label: Text(
              '$hh:$mm',
              style: const TextStyle(fontFamily: 'JetBrainsMono', fontSize: 24, fontWeight: FontWeight.w700),
            ),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _labelCtrl,
            decoration: const InputDecoration(
              labelText: 'Label',
              border: OutlineInputBorder(),
              isDense: true,
            ),
          ),
          const SizedBox(height: 10),
          TextField(
            controller: _spokenCtrl,
            decoration: const InputDecoration(
              labelText: 'Spoken Message (optional)',
              hintText: 'Spoken aloud in a loop after the ring until dismissed',
              border: OutlineInputBorder(),
              isDense: true,
            ),
          ),
          const SizedBox(height: 12),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: [
              for (final (dayNum, short) in _dayDefs)
                FilterChip(
                  label: Text(short),
                  selected: _days.contains(dayNum),
                  visualDensity: VisualDensity.compact,
                  onSelected: (sel) {
                    setState(() {
                      if (sel) {
                        _days.add(dayNum);
                      } else {
                        _days.remove(dayNum);
                      }
                    });
                  },
                ),
            ],
          ),
          const SizedBox(height: 6),
          Text(
            'Recurring alarms use Hub household timezone; one-time alarms use your phone time.',
            style: TextStyle(fontSize: 11, color: Theme.of(context).colorScheme.onSurfaceVariant),
          ),
          if (_error != null) ...[
            const SizedBox(height: 8),
            Text(_error!, style: const TextStyle(color: Colors.red, fontSize: 12)),
          ],
          const SizedBox(height: 14),
          FilledButton(
            onPressed: _saving ? null : _submit,
            child: _saving
                ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                : const Text('Save Alarm'),
          ),
        ],
      ),
    );
  }
}

class _CreateReminderSheet extends StatefulWidget {
  const _CreateReminderSheet({required this.onSubmit});

  final Future<void> Function(Map<String, dynamic> payload) onSubmit;

  @override
  State<_CreateReminderSheet> createState() => _CreateReminderSheetState();
}

class _CreateReminderSheetState extends State<_CreateReminderSheet> {
  String _mode = 'timer'; // timer | once | cron
  final _nameCtrl = TextEditingController();
  final _msgCtrl = TextEditingController();
  final _minsCtrl = TextEditingController(text: '10');
  final _cronCtrl = TextEditingController(text: '0 8 * * *');
  DateTime _pickedDateTime = DateTime.now().add(const Duration(hours: 1));
  bool _saving = false;
  String? _error;

  @override
  void dispose() {
    _nameCtrl.dispose();
    _msgCtrl.dispose();
    _minsCtrl.dispose();
    _cronCtrl.dispose();
    super.dispose();
  }

  Future<void> _pickDateTime() async {
    final d = await showDatePicker(
      context: context,
      initialDate: _pickedDateTime,
      firstDate: DateTime.now(),
      lastDate: DateTime.now().add(const Duration(days: 365 * 2)),
    );
    if (d == null || !mounted) return;
    final t = await showTimePicker(
      context: context,
      initialTime: TimeOfDay.fromDateTime(_pickedDateTime),
    );
    if (t == null || !mounted) return;
    setState(() {
      _pickedDateTime = DateTime(d.year, d.month, d.day, t.hour, t.minute);
    });
  }

  Future<void> _submit() async {
    final title = _nameCtrl.text.trim();
    if (title.isEmpty) {
      setState(() => _error = 'Title is required');
      return;
    }
    final msg = _msgCtrl.text.trim().isEmpty ? title : _msgCtrl.text.trim();
    final Map<String, dynamic> body = {
      'kind': _mode == 'timer' ? 'timer' : 'reminder',
      'title': title,
      'spoken_message': msg,
    };

    if (_mode == 'timer') {
      final mins = int.tryParse(_minsCtrl.text.trim()) ?? 0;
      if (mins <= 0) {
        setState(() => _error = 'Enter a valid duration in minutes');
        return;
      }
      body['schedule_kind'] = 'once';
      body['delay_seconds'] = mins * 60;
    } else if (_mode == 'once') {
      body['schedule_kind'] = 'once';
      body['run_at'] = _pickedDateTime.toUtc().toIso8601String();
    } else {
      final cron = _cronCtrl.text.trim();
      if (cron.split(RegExp(r'\s+')).length != 5) {
        setState(() => _error = 'Cron expression must have 5 fields');
        return;
      }
      body['schedule_kind'] = 'cron';
      body['cron_expr'] = cron;
    }

    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      await widget.onSubmit(body);
      if (mounted) Navigator.of(context).pop(true);
    } catch (err) {
      if (mounted) {
        setState(() {
          _saving = false;
          _error = mapApiError(err);
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final bottom = MediaQuery.of(context).viewInsets.bottom;
    return Padding(
      padding: EdgeInsets.fromLTRB(16, 16, 16, bottom + 16),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Text(
            'New Timer / Reminder',
            style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600),
          ),
          const SizedBox(height: 12),
          AlbertoSegmentedControl<String>(
            value: _mode,
            onChanged: (v) => setState(() => _mode = v),
            options: const [
              SegmentOption(value: 'timer', label: 'Timer'),
              SegmentOption(value: 'once', label: 'One-Shot'),
              SegmentOption(value: 'cron', label: 'Recurring'),
            ],
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _nameCtrl,
            decoration: const InputDecoration(
              labelText: 'Title',
              hintText: 'e.g. Check oven / Take medicine',
              border: OutlineInputBorder(),
              isDense: true,
            ),
          ),
          const SizedBox(height: 10),
          TextField(
            controller: _msgCtrl,
            decoration: const InputDecoration(
              labelText: 'Spoken Message / Note (optional)',
              hintText: 'Spoken aloud after the ring until dismissed',
              border: OutlineInputBorder(),
              isDense: true,
            ),
          ),
          const SizedBox(height: 10),
          if (_mode == 'timer')
            TextField(
              controller: _minsCtrl,
              keyboardType: TextInputType.number,
              decoration: const InputDecoration(
                labelText: 'Minutes from now',
                border: OutlineInputBorder(),
                isDense: true,
              ),
            )
          else if (_mode == 'once')
            OutlinedButton.icon(
              onPressed: _pickDateTime,
              icon: const Icon(Icons.event_outlined, size: 18),
              label: Text(DateFormat('EEE, MMM d · HH:mm').format(_pickedDateTime)),
            )
          else
            TextField(
              controller: _cronCtrl,
              decoration: const InputDecoration(
                labelText: 'Cron (5 fields, UTC)',
                hintText: '0 8 * * *',
                border: OutlineInputBorder(),
                isDense: true,
              ),
            ),
          const SizedBox(height: 6),
          Text(
            'Recurring alarms use Hub household timezone; one-time alarms use your phone time.',
            style: TextStyle(fontSize: 11, color: Theme.of(context).colorScheme.onSurfaceVariant),
          ),
          if (_error != null) ...[
            const SizedBox(height: 8),
            Text(_error!, style: const TextStyle(color: Colors.red, fontSize: 12)),
          ],
          const SizedBox(height: 14),
          FilledButton(
            onPressed: _saving ? null : _submit,
            child: _saving
                ? const SizedBox(
                    width: 16,
                    height: 16,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Text('Save'),
          ),
        ],
      ),
    );
  }
}

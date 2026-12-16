import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import '../../api/models.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';

/// Manual Timers & Reminders screen backed by `/api/v1/schedules`.
/// Also syncs active one-shot reminders into OS scheduled local notifications.
class RemindersScreen extends ConsumerStatefulWidget {
  const RemindersScreen({super.key});

  @override
  ConsumerState<RemindersScreen> createState() => _RemindersScreenState();
}

class _RemindersScreenState extends ConsumerState<RemindersScreen> {
  bool _loading = true;
  String? _error;
  List<ScheduleItem> _jobs = const [];
  Timer? _ticker;
  DateTime _now = DateTime.now().toUtc();

  @override
  void initState() {
    super.initState();
    unawaited(_load());
    _ticker = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted) setState(() => _now = DateTime.now().toUtc());
    });
  }

  @override
  void dispose() {
    _ticker?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final all = await ref.read(apiClientProvider).listSchedules();
      final reminders = all
          .where((j) => !j.targetAgentId.startsWith('scout_'))
          .toList();
      if (!mounted) return;
      setState(() {
        _jobs = reminders;
        _loading = false;
      });
      unawaited(
        ref.read(localNotificationServiceProvider).syncScheduledReminders(reminders),
      );
    } catch (err) {
      if (!mounted) return;
      setState(() {
        _error = err.toString();
        _loading = false;
      });
    }
  }

  Future<void> _quickTimer(int minutes) async {
    try {
      await ref.read(apiClientProvider).createSchedule({
        'title': 'Timer: ${minutes}m',
        'schedule_kind': 'once',
        'delay_seconds': minutes * 60,
        'action_mode': 'deterministic_notify',
        'prompt_or_message': '$minutes minute timer finished',
      });
      await _load();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('${minutes}m timer started')),
        );
      }
    } catch (err) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$err')));
      }
    }
  }

  Future<void> _snooze(ScheduleItem job, int minutes) async {
    if (job.id.isEmpty) return;
    try {
      await ref.read(apiClientProvider).patchSchedule(job.id, {
        'delay_seconds': minutes * 60,
        'status': 'active',
      });
      await _load();
    } catch (err) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$err')));
      }
    }
  }

  Future<void> _toggleEnabled(ScheduleItem job) async {
    if (job.id.isEmpty) return;
    final nextStatus = job.isActive ? 'paused' : 'active';
    try {
      await ref.read(apiClientProvider).patchSchedule(job.id, {'status': nextStatus});
      await _load();
    } catch (err) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$err')));
      }
    }
  }

  Future<void> _deleteJob(ScheduleItem job) async {
    if (job.id.isEmpty) return;
    try {
      await ref.read(apiClientProvider).deleteSchedule(job.id);
      await _load();
    } catch (err) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$err')));
      }
    }
  }

  String _countdown(ScheduleItem job) {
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

  Future<void> _openCreateSheet() async {
    final created = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      builder: (ctx) => _CreateReminderSheet(
        onSubmit: (payload) async {
          await ref.read(apiClientProvider).createSchedule(payload);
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

    return Scaffold(
      backgroundColor: c.bgCanvas,
      appBar: AppBar(
        title: const Text('Timers & Reminders'),
        backgroundColor: c.bgSurface,
        elevation: 0,
        actions: [
          IconButton(
            tooltip: 'Refresh',
            icon: const Icon(Icons.refresh_rounded, size: 20),
            onPressed: _load,
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _openCreateSheet,
        icon: const Icon(Icons.add_alarm_rounded),
        label: const Text('New'),
      ),
      body: Column(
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
                  Text(
                    'Quick timer:',
                    style: TextStyle(fontSize: 12, color: c.textSecondary),
                  ),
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
                    : _jobs.isEmpty
                        ? Center(
                            child: Column(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                Icon(Icons.alarm_off_rounded, size: 40, color: c.textSecondary),
                                const SizedBox(height: 10),
                                Text(
                                  'No timers or reminders yet',
                                  style: TextStyle(color: c.textPrimary, fontSize: 14),
                                ),
                                const SizedBox(height: 4),
                                Text(
                                  'Tap a quick timer above or New to add one.',
                                  style: TextStyle(color: c.textSecondary, fontSize: 12),
                                ),
                              ],
                            ),
                          )
                        : RefreshIndicator(
                            onRefresh: _load,
                            child: ListView.separated(
                              padding: const EdgeInsets.fromLTRB(14, 12, 14, 88),
                              itemCount: _jobs.length,
                              separatorBuilder: (_, __) => const SizedBox(height: 8),
                              itemBuilder: (context, idx) {
                                final job = _jobs[idx];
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
                                            isOnce
                                                ? Icons.timer_outlined
                                                : Icons.repeat_rounded,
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
                                                color: enabled
                                                    ? c.textPrimary
                                                    : c.textSecondary,
                                              ),
                                            ),
                                          ),
                                          if (cd.isNotEmpty)
                                            Container(
                                              padding: const EdgeInsets.symmetric(
                                                horizontal: 8,
                                                vertical: 3,
                                              ),
                                              decoration: BoxDecoration(
                                                color: c.accentSoft,
                                                borderRadius: BorderRadius.circular(6),
                                              ),
                                              child: Text(
                                                cd,
                                                style: TextStyle(
                                                  fontSize: 12,
                                                  fontWeight: FontWeight.w600,
                                                  color: c.accentPrimary,
                                                ),
                                              ),
                                            ),
                                        ],
                                      ),
                                      if (job.promptOrMessage.isNotEmpty) ...[
                                        const SizedBox(height: 4),
                                        Text(
                                          job.promptOrMessage,
                                          style: TextStyle(
                                            fontSize: 12,
                                            color: c.textSecondary,
                                          ),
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
                                              style: TextStyle(
                                                fontSize: 11,
                                                color: c.textSecondary,
                                              ),
                                              overflow: TextOverflow.ellipsis,
                                            ),
                                          ),
                                          if (isOnce)
                                            TextButton(
                                              onPressed: () => _snooze(job, 5),
                                              style: TextButton.styleFrom(
                                                visualDensity: VisualDensity.compact,
                                                padding: const EdgeInsets.symmetric(
                                                  horizontal: 8,
                                                ),
                                              ),
                                              child: const Text(
                                                '+5m',
                                                style: TextStyle(fontSize: 12),
                                              ),
                                            ),
                                          IconButton(
                                            tooltip: enabled ? 'Pause' : 'Resume',
                                            visualDensity: VisualDensity.compact,
                                            icon: Icon(
                                              enabled
                                                  ? Icons.pause_circle_outline
                                                  : Icons.play_circle_outline,
                                              size: 18,
                                              color: c.textSecondary,
                                            ),
                                            onPressed: () => _toggleEnabled(job),
                                          ),
                                          IconButton(
                                            tooltip: 'Delete',
                                            visualDensity: VisualDensity.compact,
                                            icon: Icon(
                                              Icons.delete_outline,
                                              size: 18,
                                              color: c.statusDanger,
                                            ),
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
    final effectiveTitle = _mode == 'timer' && !title.toLowerCase().startsWith('timer:')
        ? 'Timer: $title'
        : title;
    final Map<String, dynamic> body = {
      'title': effectiveTitle,
      'action_mode': 'deterministic_notify',
      'prompt_or_message': msg,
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
          _error = err.toString();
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
          SegmentedButton<String>(
            segments: const [
              ButtonSegment(value: 'timer', label: Text('Timer')),
              ButtonSegment(value: 'once', label: Text('One-Shot')),
              ButtonSegment(value: 'cron', label: Text('Recurring')),
            ],
            selected: {_mode},
            onSelectionChanged: (sel) => setState(() => _mode = sel.first),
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
              labelText: 'Message (optional)',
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

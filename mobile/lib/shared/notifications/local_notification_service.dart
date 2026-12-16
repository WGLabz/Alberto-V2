import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:timezone/data/latest_all.dart' as tzdata;
import 'package:timezone/timezone.dart' as tz;

import '../../api/models.dart';

/// Native OS notification & local scheduled alarm service (zero Firebase).
///
/// Live notifications arrive over `/api/v1/notifications/ws` and call [showNow].
/// Active one-shot timers/reminders are mirrored into OS scheduled alarms via
/// [syncScheduledReminders] so they still ring when the app is closed or locked.
class LocalNotificationService {
  LocalNotificationService();

  static const _channelId = 'alberto_alerts';
  static const _channelName = 'Alberto Alerts & Reminders';
  static const _channelDesc = 'Timers, reminders, and Attention Hub notifications.';

  final FlutterLocalNotificationsPlugin _plugin = FlutterLocalNotificationsPlugin();
  bool _initialized = false;
  bool _tzInitialized = false;
  final Set<int> _scheduledIds = <int>{};
  int _nextLiveId = 1;

  Future<void> initialize() async {
    if (_initialized) return;
    if (kIsWeb) return;
    try {
      if (!_tzInitialized) {
        tzdata.initializeTimeZones();
        _tzInitialized = true;
      }
      const androidInit = AndroidInitializationSettings('@mipmap/ic_launcher');
      const darwinInit = DarwinInitializationSettings(
        requestAlertPermission: true,
        requestBadgePermission: true,
        requestSoundPermission: true,
      );
      const settings = InitializationSettings(
        android: androidInit,
        iOS: darwinInit,
        macOS: darwinInit,
      );
      await _plugin.initialize(settings);

      final android = _plugin.resolvePlatformSpecificImplementation<
          AndroidFlutterLocalNotificationsPlugin>();
      await android?.requestNotificationsPermission();
      _initialized = true;
    } catch (_) {
      // Safe no-op in headless widget tests or unsupported platforms.
    }
  }

  Future<void> showNow({
    required String title,
    required String body,
    String severity = 'info',
    String? payload,
  }) async {
    if (!_initialized) {
      await initialize();
    }
    if (!_initialized) return;
    try {
      final isHigh = severity == 'urgent' || severity == 'warning';
      final details = NotificationDetails(
        android: AndroidNotificationDetails(
          _channelId,
          _channelName,
          channelDescription: _channelDesc,
          importance: isHigh ? Importance.max : Importance.high,
          priority: isHigh ? Priority.max : Priority.high,
          playSound: true,
        ),
        iOS: const DarwinNotificationDetails(
          presentAlert: true,
          presentBadge: true,
          presentSound: true,
        ),
      );
      final id = _nextLiveId;
      _nextLiveId = (_nextLiveId % 90000) + 1;
      await _plugin.show(id, title, body, details, payload: payload);
    } catch (_) {}
  }

  /// Sync active future one-shot timers/reminders into OS scheduled alarms.
  Future<void> syncScheduledReminders(List<ScheduleItem> schedules) async {
    if (!_initialized) {
      await initialize();
    }
    if (!_initialized || !_tzInitialized) return;
    try {
      final desired = <int, Map<String, dynamic>>{};
      final nowUtc = DateTime.now().toUtc();

      for (final job in schedules) {
        if (!job.isActive) continue;
        if (job.scheduleKind != 'once') continue;
        final rawNext = job.nextRunAt ?? job.runAt;
        if (rawNext == null || rawNext.isEmpty) continue;
        final parsed = DateTime.tryParse(rawNext)?.toUtc();
        if (parsed == null || !parsed.isAfter(nowUtc.add(const Duration(seconds: 1)))) {
          continue;
        }
        if (job.id.isEmpty) continue;
        final notifId = _stableScheduleId(job.id);
        desired[notifId] = {
          'title': job.title.isNotEmpty ? job.title : 'Reminder',
          'body': job.promptOrMessage.isNotEmpty
              ? job.promptOrMessage
              : 'Scheduled timer/reminder',
          'when': parsed,
          'jobId': job.id,
        };
      }

      // Cancel alarms for removed/completed/disabled jobs.
      for (final oldId in _scheduledIds.difference(desired.keys.toSet()).toList()) {
        try {
          await _plugin.cancel(oldId);
        } catch (_) {}
        _scheduledIds.remove(oldId);
      }

      const details = NotificationDetails(
        android: AndroidNotificationDetails(
          _channelId,
          _channelName,
          channelDescription: _channelDesc,
          importance: Importance.max,
          priority: Priority.max,
          playSound: true,
        ),
        iOS: DarwinNotificationDetails(
          presentAlert: true,
          presentBadge: true,
          presentSound: true,
        ),
      );

      for (final entry in desired.entries) {
        final whenUtc = entry.value['when'] as DateTime;
        final scheduledDate = tz.TZDateTime.from(whenUtc, tz.UTC);
        try {
          await _plugin.zonedSchedule(
            entry.key,
            entry.value['title'] as String,
            entry.value['body'] as String,
            scheduledDate,
            details,
            androidScheduleMode: AndroidScheduleMode.exactAllowWhileIdle,
            uiLocalNotificationDateInterpretation:
                UILocalNotificationDateInterpretation.absoluteTime,
            payload: 'reminder:${entry.value['jobId']}',
          );
        } catch (_) {
          // Fallback to inexact alarm if exact alarm permission is denied on Android 14+.
          try {
            await _plugin.zonedSchedule(
              entry.key,
              entry.value['title'] as String,
              entry.value['body'] as String,
              scheduledDate,
              details,
              androidScheduleMode: AndroidScheduleMode.inexactAllowWhileIdle,
              uiLocalNotificationDateInterpretation:
                  UILocalNotificationDateInterpretation.absoluteTime,
              payload: 'reminder:${entry.value['jobId']}',
            );
          } catch (_) {}
        }
        _scheduledIds.add(entry.key);
      }
    } catch (_) {}
  }

  Future<void> cancelAllScheduled() async {
    if (!_initialized) return;
    for (final id in _scheduledIds.toList()) {
      try {
        await _plugin.cancel(id);
      } catch (_) {}
    }
    _scheduledIds.clear();
  }

  int _stableScheduleId(String jobId) {
    var hash = 0;
    for (final code in jobId.codeUnits) {
      hash = ((hash * 31) + code) & 0x7fffffff;
    }
    return 100000 + (hash % 800000);
  }
}

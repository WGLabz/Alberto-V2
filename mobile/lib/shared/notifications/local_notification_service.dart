import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:timezone/data/latest_all.dart' as tzdata;
import 'package:timezone/timezone.dart' as tz;

import '../../api/models.dart';

/// Supported alert tone presets for reminders, timers, and push alerts.
class AlertToneOption {
  const AlertToneOption({
    required this.id,
    required this.label,
    required this.subtitle,
  });

  final String id;
  final String label;
  final String subtitle;

  static const List<AlertToneOption> all = [
    AlertToneOption(id: 'alarm', label: 'OS Alarm', subtitle: 'Alarm volume stream'),
    AlertToneOption(id: 'pulse', label: 'Pulse', subtitle: 'Crisp timer beeps'),
    AlertToneOption(id: 'bell', label: 'Bell', subtitle: 'Warm resonant bell'),
    AlertToneOption(id: 'chime', label: 'Chime', subtitle: 'Gentle two-note chime'),
    AlertToneOption(id: 'default', label: 'Default', subtitle: 'OS notification sound'),
    AlertToneOption(id: 'vibrate', label: 'Vibrate', subtitle: 'No sound, vibration only'),
    AlertToneOption(id: 'silent', label: 'Silent', subtitle: 'Visual banner only'),
  ];

  static String normalize(String? raw) {
    final clean = (raw ?? '').trim().toLowerCase();
    for (final opt in all) {
      if (opt.id == clean) return opt.id;
    }
    return 'pulse';
  }

  static String labelFor(String id) {
    for (final opt in all) {
      if (opt.id == id) return opt.label;
    }
    return 'Pulse';
  }
}

/// Pure channel resolution metadata (unit-testable without platform channels).
class AlertChannelSpec {
  const AlertChannelSpec({
    required this.channelId,
    required this.channelName,
    required this.useAlarmStream,
    required this.playSound,
    required this.enableVibration,
    this.rawSoundName,
  });

  final String channelId;
  final String channelName;
  final bool useAlarmStream;
  final bool playSound;
  final bool enableVibration;
  final String? rawSoundName;
}

AlertChannelSpec resolveAlertChannelSpec({
  required String tone,
  required bool isTimer,
}) {
  final t = AlertToneOption.normalize(tone);
  final category = isTimer ? 'timer' : 'reminder';
  final isBundled = t == 'chime' || t == 'bell' || t == 'pulse';
  final useAlarm = isTimer || t == 'alarm' || t == 'bell' || t == 'pulse';
  final playSound = t != 'vibrate' && t != 'silent';
  final vibrate = t != 'silent';
  final toneLabel = AlertToneOption.labelFor(t);
  return AlertChannelSpec(
    channelId: 'alberto_${category}_$t',
    channelName: isTimer ? 'Alberto Timers ($toneLabel)' : 'Alberto Reminders ($toneLabel)',
    useAlarmStream: useAlarm,
    playSound: playSound,
    enableVibration: vibrate,
    rawSoundName: isBundled ? t : null,
  );
}

/// Native OS notification & local scheduled alarm service (zero Firebase).
///
/// Live notifications arrive over `/api/v1/notifications/ws` and call [showNow].
/// Active one-shot timers/reminders are mirrored into OS scheduled alarms via
/// [syncScheduledReminders] so they still ring when the app is closed or locked.
class LocalNotificationService {
  LocalNotificationService();

  static final Int64List _alarmVibration = Int64List.fromList([0, 350, 180, 350, 180, 500]);
  // Android Notification.FLAG_INSISTENT (0x04): loops alarm sound until dismissed.
  static final Int32List _insistentFlag = Int32List.fromList(<int>[4]);

  final FlutterLocalNotificationsPlugin _plugin = FlutterLocalNotificationsPlugin();
  bool _initialized = false;
  bool _tzInitialized = false;
  String _tone = 'pulse';
  final Set<int> _scheduledIds = <int>{};
  int _nextLiveId = 1;
  int? _lastLiveId;
  void Function(String title, String body)? onAlarmTap;

  String get tone => _tone;

  void setTone(String tone) {
    _tone = AlertToneOption.normalize(tone);
  }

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
      await _plugin.initialize(
        settings,
        onDidReceiveNotificationResponse: _handleNotificationResponse,
      );

      final android = _plugin.resolvePlatformSpecificImplementation<
          AndroidFlutterLocalNotificationsPlugin>();
      await android?.requestNotificationsPermission();
      _initialized = true;
    } catch (_) {
      // Safe no-op in headless widget tests or unsupported platforms.
    }
  }

  void _handleNotificationResponse(NotificationResponse response) {
    if (response.actionId == 'dismiss') return;
    final raw = response.payload;
    if (raw == null || raw.isEmpty) return;
    try {
      final decoded = jsonDecode(raw);
      if (decoded is Map<String, dynamic> && decoded['type'] == 'alarm') {
        final title = decoded['title']?.toString() ?? 'Alarm';
        final body = decoded['body']?.toString() ?? title;
        onAlarmTap?.call(title, body);
      }
    } catch (_) {}
  }

  NotificationDetails _buildDetails({
    required bool isTimer,
    required bool isHigh,
    bool insistLoop = false,
    String? overrideTone,
  }) {
    final spec = resolveAlertChannelSpec(
      tone: overrideTone ?? _tone,
      isTimer: isTimer,
    );
    final androidSound = spec.rawSoundName != null
        ? RawResourceAndroidNotificationSound(spec.rawSoundName!)
        : null;

    return NotificationDetails(
      android: AndroidNotificationDetails(
        spec.channelId,
        spec.channelName,
        channelDescription: isTimer
            ? 'Countdown timers and alarms.'
            : 'Scheduled reminders and Attention Hub alerts.',
        importance: (isTimer || isHigh) ? Importance.max : Importance.high,
        priority: (isTimer || isHigh) ? Priority.max : Priority.high,
        playSound: spec.playSound,
        sound: spec.playSound ? androidSound : null,
        audioAttributesUsage: spec.useAlarmStream
            ? AudioAttributesUsage.alarm
            : AudioAttributesUsage.notification,
        enableVibration: spec.enableVibration,
        vibrationPattern: (spec.enableVibration && spec.useAlarmStream)
            ? _alarmVibration
            : null,
        category: spec.useAlarmStream
            ? AndroidNotificationCategory.alarm
            : AndroidNotificationCategory.reminder,
        fullScreenIntent: isTimer,
        additionalFlags: (insistLoop && spec.playSound) ? _insistentFlag : null,
        actions: isTimer
            ? const <AndroidNotificationAction>[
                AndroidNotificationAction(
                  'dismiss',
                  'Dismiss',
                  cancelNotification: true,
                ),
              ]
            : null,
      ),
      iOS: DarwinNotificationDetails(
        presentAlert: true,
        presentBadge: true,
        presentSound: spec.playSound,
        sound: spec.playSound && spec.rawSoundName != null
            ? '${spec.rawSoundName}.wav'
            : null,
      ),
    );
  }

  Future<void> showNow({
    required String title,
    required String body,
    String severity = 'info',
    String kind = 'alert',
    String? payload,
  }) async {
    if (!_initialized) {
      await initialize();
    }
    if (!_initialized) return;
    try {
      final low = title.toLowerCase();
      final isTimer = kind == 'alarm' ||
          kind == 'timer' ||
          low.startsWith('alarm:') ||
          low.startsWith('timer:');
      final isHigh = isTimer || severity == 'urgent' || severity == 'warning';
      final details = _buildDetails(
        isTimer: isTimer,
        isHigh: isHigh,
        insistLoop: isTimer,
      );
      final id = _nextLiveId;
      _nextLiveId = (_nextLiveId % 90000) + 1;
      _lastLiveId = id;
      await _plugin.show(id, title, body, details, payload: payload);
    } catch (_) {}
  }

  /// Play an immediate preview notification with [tone] so the user can test it in Settings.
  Future<void> testTone(String tone) async {
    if (!_initialized) {
      await initialize();
    }
    if (!_initialized) return;
    try {
      final clean = AlertToneOption.normalize(tone);
      final label = AlertToneOption.labelFor(clean);
      final details = _buildDetails(
        isTimer: true,
        isHigh: true,
        overrideTone: clean,
      );
      await _plugin.show(
        99991,
        'Alberto · $label',
        'Preview of your timer & reminder alert tone.',
        details,
      );
    } catch (_) {}
  }

  /// Sync active future alarms, timers, and reminders into OS scheduled alarms.
  Future<void> syncScheduledReminders(List<ClockItem> items) async {
    if (!_initialized) {
      await initialize();
    }
    if (!_initialized || !_tzInitialized) return;
    try {
      final desired = <int, Map<String, dynamic>>{};
      final nowUtc = DateTime.now().toUtc();

      for (final item in items) {
        if (!item.isActive) continue;
        if (item.scheduleKind != 'once' && !item.isAlarm) continue;
        final rawNext = item.nextRunAt ?? item.runAt;
        if (rawNext == null || rawNext.isEmpty) continue;
        final parsed = DateTime.tryParse(rawNext)?.toUtc();
        if (parsed == null || !parsed.isAfter(nowUtc.add(const Duration(seconds: 1)))) {
          continue;
        }
        if (item.id.isEmpty) continue;
        final notifId = _stableScheduleId(item.id);
        final title = item.title.isNotEmpty ? item.title : item.kind;
        desired[notifId] = {
          'title': title,
          'body': item.spokenMessage.isNotEmpty ? item.spokenMessage : title,
          'when': parsed,
          'jobId': item.id,
          'isTimer': item.isAlarm || item.isTimer,
        };
      }

      // Cancel alarms for removed/completed/disabled jobs.
      for (final oldId in _scheduledIds.difference(desired.keys.toSet()).toList()) {
        try {
          await _plugin.cancel(oldId);
        } catch (_) {}
        _scheduledIds.remove(oldId);
      }

      for (final entry in desired.entries) {
        final whenUtc = entry.value['when'] as DateTime;
        final isTimer = entry.value['isTimer'] == true;
        final details = _buildDetails(
          isTimer: isTimer,
          isHigh: true,
          insistLoop: isTimer,
        );
        final scheduledDate = tz.TZDateTime.from(whenUtc, tz.UTC);
        final alarmPayload = isTimer
            ? jsonEncode({
                'type': 'alarm',
                'title': entry.value['title'] as String,
                'body': entry.value['body'] as String,
              })
            : 'reminder:${entry.value['jobId']}';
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
            payload: alarmPayload,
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
              payload: alarmPayload,
            );
          } catch (_) {}
        }
        _scheduledIds.add(entry.key);
      }
    } catch (_) {}
  }

  Future<void> cancelActiveLive() async {
    if (!_initialized) return;
    final id = _lastLiveId;
    if (id != null) {
      try {
        await _plugin.cancel(id);
      } catch (_) {}
      _lastLiveId = null;
    }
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

import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'features/chat/chat_controller.dart';
import 'router.dart';
import 'shared/providers/session_provider.dart';
import 'shared/theme.dart';

/// Root Alberto v2 Mobile widget with AppLifecycleState.resumed sync + delta catch-up (P6-02).
class AlbertoMobileApp extends ConsumerStatefulWidget {
  const AlbertoMobileApp({super.key});

  @override
  ConsumerState<AlbertoMobileApp> createState() => _AlbertoMobileAppState();
}

class _AlbertoMobileAppState extends ConsumerState<AlbertoMobileApp>
    with WidgetsBindingObserver {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      unawaited(ref.read(sessionProvider.notifier).initialize());
    });
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      unawaited(ref.read(sessionProvider.notifier).syncBootstrap());
      unawaited(ref.read(chatControllerProvider.notifier).catchUpDelta());
    }
  }

  @override
  Widget build(BuildContext context) {
    final router = ref.watch(routerProvider);
    final themeMode = ref.watch(themeModeProvider);
    final activeAlarm = ref.watch(alarmRingServiceProvider).active;

    return MaterialApp.router(
      title: 'Alberto v2',
      debugShowCheckedModeBanner: false,
      themeMode: themeMode,
      theme: AlbertoTheme.build(Brightness.light),
      darkTheme: AlbertoTheme.build(Brightness.dark),
      routerConfig: router,
      builder: (context, child) {
        if (activeAlarm == null) return child ?? const SizedBox.shrink();
        final c = context.albertoColors;
        return Stack(
          children: [
            if (child != null) child,
            Positioned.fill(
              child: Material(
                color: Colors.black.withValues(alpha: 0.72),
                child: SafeArea(
                  child: Center(
                    child: Container(
                      margin: const EdgeInsets.symmetric(horizontal: 24),
                      padding: const EdgeInsets.all(22),
                      decoration: BoxDecoration(
                        color: c.bgSurface,
                        borderRadius: BorderRadius.circular(18),
                        border: Border.all(color: c.accentPrimary, width: 1.5),
                      ),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(Icons.alarm_on_rounded, size: 48, color: c.accentPrimary),
                          const SizedBox(height: 12),
                          Text(
                            activeAlarm.title,
                            textAlign: TextAlign.center,
                            style: TextStyle(
                              fontSize: 18,
                              fontWeight: FontWeight.w700,
                              color: c.textPrimary,
                            ),
                          ),
                          const SizedBox(height: 8),
                          Text(
                            activeAlarm.spokenText,
                            textAlign: TextAlign.center,
                            style: TextStyle(fontSize: 14, color: c.textSecondary),
                          ),
                          const SizedBox(height: 20),
                          Row(
                            children: [
                              Expanded(
                                child: OutlinedButton.icon(
                                  onPressed: () {
                                    final snoozeTitle = activeAlarm.title;
                                    final snoozeText = activeAlarm.spokenText;
                                    unawaited(ref.read(alarmRingServiceProvider).stop());
                                    unawaited(
                                      ref
                                          .read(localNotificationServiceProvider)
                                          .cancelActiveLive(),
                                    );
                                    unawaited(
                                      ref.read(apiClientProvider).createClockItem({
                                        'kind': 'alarm',
                                        'title': snoozeTitle,
                                        'spoken_message': snoozeText,
                                        'schedule_kind': 'once',
                                        'delay_seconds': 300,
                                      }).then((_) async {
                                        final items =
                                            await ref.read(apiClientProvider).listClockItems();
                                        await ref
                                            .read(localNotificationServiceProvider)
                                            .syncScheduledReminders(items);
                                      }).catchError((_) {}),
                                    );
                                  },
                                  icon: const Icon(Icons.snooze_rounded, size: 18),
                                  label: const Text('Snooze +5m'),
                                ),
                              ),
                              const SizedBox(width: 10),
                              Expanded(
                                child: FilledButton.icon(
                                  onPressed: () {
                                    unawaited(ref.read(alarmRingServiceProvider).stop());
                                    unawaited(
                                      ref
                                          .read(localNotificationServiceProvider)
                                          .cancelActiveLive(),
                                    );
                                  },
                                  icon: const Icon(Icons.stop_circle_outlined, size: 18),
                                  label: const Text('Dismiss'),
                                ),
                              ),
                            ],
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ],
        );
      },
    );
  }
}

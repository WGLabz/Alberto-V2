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

    return MaterialApp.router(
      title: 'Alberto v2',
      debugShowCheckedModeBanner: false,
      themeMode: themeMode,
      theme: AlbertoTheme.build(Brightness.light),
      darkTheme: AlbertoTheme.build(Brightness.dark),
      routerConfig: router,
    );
  }
}

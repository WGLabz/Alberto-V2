import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../providers/session_provider.dart';
import '../theme.dart';

/// Compact Mobile Shell: 48px Top App Bar + 5-tab Bottom Navigation (Village, Chat, Approvals, Memory, Settings).
class AppShell extends ConsumerWidget {
  const AppShell({super.key, required this.child, required this.location});

  final Widget child;
  final String location;

  int get _currentIndex {
    if (location.startsWith('/chat')) return 1;
    if (location.startsWith('/approvals')) return 2;
    if (location.startsWith('/memory')) return 3;
    if (location.startsWith('/settings')) return 4;
    return 0;
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final session = ref.watch(sessionProvider);
    final themeMode = ref.watch(themeModeProvider);
    final c = context.albertoColors;
    final pendingCount = session.pendingApprovals.length;

    return Scaffold(
      appBar: AppBar(
        title: const Text(
          'Alberto v2',
          style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700),
        ),
        actions: [
          IconButton(
            tooltip: 'Toggle Light/Dark theme',
            icon: Icon(
              themeMode == ThemeMode.dark ? Icons.light_mode_outlined : Icons.dark_mode_outlined,
              size: 19,
            ),
            onPressed: () {
              ref.read(themeModeProvider.notifier).state =
                  themeMode == ThemeMode.dark ? ThemeMode.light : ThemeMode.dark;
            },
          ),
        ],
      ),
      body: child,
      bottomNavigationBar: NavigationBar(
        selectedIndex: _currentIndex,
        backgroundColor: c.bgSurface,
        indicatorColor: c.accentPrimary.withValues(alpha: 0.18),
        height: 60,
        onDestinationSelected: (idx) {
          switch (idx) {
            case 0:
              context.go('/village');
            case 1:
              context.go('/chat');
            case 2:
              context.go('/approvals');
            case 3:
              context.go('/memory');
            case 4:
              context.go('/settings');
          }
        },
        destinations: [
          const NavigationDestination(
            icon: Icon(Icons.location_city_outlined),
            label: 'Village',
          ),
          const NavigationDestination(
            icon: Icon(Icons.chat_bubble_outline),
            label: 'Chat',
          ),
          NavigationDestination(
            icon: Badge(
              isLabelVisible: pendingCount > 0,
              label: Text('$pendingCount'),
              child: const Icon(Icons.verified_user_outlined),
            ),
            label: 'Approvals',
          ),
          const NavigationDestination(
            icon: Icon(Icons.memory_outlined),
            label: 'Memory',
          ),
          const NavigationDestination(
            icon: Icon(Icons.settings_outlined),
            label: 'Settings',
          ),
        ],
      ),
    );
  }
}

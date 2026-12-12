import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../providers/session_provider.dart';
import '../theme.dart';

/// Compact Mobile Shell: 48px Top App Bar + 4-tab Bottom Navigation (Village, Chat, Approvals, Settings).
class AppShell extends ConsumerWidget {
  const AppShell({super.key, required this.child, required this.location});

  final Widget child;
  final String location;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final session = ref.watch(sessionProvider);
    final isChild = session.currentUser?.isChild == true;
    final c = context.albertoColors;
    final pendingCount = session.pendingApprovals.length;

    final routes = isChild
        ? const ['/village', '/chat', '/settings']
        : const ['/village', '/chat', '/approvals', '/settings'];
    var selectedIdx = 0;
    for (var i = 0; i < routes.length; i++) {
      if (location.startsWith(routes[i])) {
        selectedIdx = i;
        break;
      }
    }

    return Scaffold(
      appBar: AppBar(
        title: const Text(
          'Alberto v2',
          style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700),
        ),
      ),
      body: child,
      bottomNavigationBar: NavigationBar(
        selectedIndex: selectedIdx,
        backgroundColor: c.bgSurface,
        indicatorColor: c.accentPrimary.withValues(alpha: 0.18),
        height: 60,
        onDestinationSelected: (idx) {
          if (idx >= 0 && idx < routes.length) {
            context.go(routes[idx]);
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
          if (!isChild)
            NavigationDestination(
              icon: Badge(
                isLabelVisible: pendingCount > 0,
                label: Text('$pendingCount'),
                child: const Icon(Icons.verified_user_outlined),
              ),
              label: 'Approvals',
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

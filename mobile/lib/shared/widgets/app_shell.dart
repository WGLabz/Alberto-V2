import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../providers/session_provider.dart';
import '../theme.dart';
import '../../features/village/village_screen.dart' show villageMovieModeProvider;

/// Compact Mobile Shell: no redundant static AppBar (each tab owns its contextual 44-48px header)
/// + crisp 54px bottom NavigationBar with 1px top hairline border.
class AppShell extends ConsumerWidget {
  const AppShell({super.key, required this.child, required this.location});

  final Widget child;
  final String location;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final session = ref.watch(sessionProvider);
    final isChild = session.currentUser?.isChild == true;
    final movieMode = location.startsWith('/village') && ref.watch(villageMovieModeProvider);
    final c = context.albertoColors;
    final pendingCount = session.pendingApprovals.length;
    final attentionUnread = session.unreadAttentionCount;

    final routes = isChild
        ? const ['/village', '/attention', '/memory', '/settings']
        : const ['/village', '/attention', '/memory', '/approvals', '/settings'];
    var selectedIdx = 0;
    for (var i = 0; i < routes.length; i++) {
      if (location.startsWith(routes[i])) {
        selectedIdx = i;
        break;
      }
    }

    return Scaffold(
      body: SafeArea(bottom: !movieMode, top: !movieMode, child: child),
      bottomNavigationBar: movieMode
          ? null
          : DecoratedBox(
        decoration: BoxDecoration(
          border: Border(top: BorderSide(color: c.borderSubtle, width: 1)),
        ),
        child: NavigationBar(
          selectedIndex: selectedIdx,
          height: 54,
          backgroundColor: c.bgSurface,
          surfaceTintColor: Colors.transparent,
          indicatorColor: c.accentSoft,
          onDestinationSelected: (idx) {
            if (idx >= 0 && idx < routes.length) {
              context.go(routes[idx]);
            }
          },
          destinations: [
            const NavigationDestination(
              icon: Icon(Icons.location_city_outlined),
              selectedIcon: Icon(Icons.location_city),
              label: 'Village',
            ),
            NavigationDestination(
              icon: Badge(
                isLabelVisible: attentionUnread > 0,
                backgroundColor: c.accentPrimary,
                textColor: Colors.white,
                label: Text('$attentionUnread'),
                child: const Icon(Icons.notifications_outlined),
              ),
              selectedIcon: Badge(
                isLabelVisible: attentionUnread > 0,
                backgroundColor: c.accentPrimary,
                textColor: Colors.white,
                label: Text('$attentionUnread'),
                child: const Icon(Icons.notifications),
              ),
              label: 'Attention',
            ),
            const NavigationDestination(
              icon: Icon(Icons.auto_stories_outlined),
              selectedIcon: Icon(Icons.auto_stories),
              label: 'Memory',
            ),
            if (!isChild)
              NavigationDestination(
                icon: Badge(
                  isLabelVisible: pendingCount > 0,
                  backgroundColor: c.statusApproval,
                  textColor: c.textOnApproval,
                  label: Text('$pendingCount'),
                  child: const Icon(Icons.verified_user_outlined),
                ),
                selectedIcon: Badge(
                  isLabelVisible: pendingCount > 0,
                  backgroundColor: c.statusApproval,
                  textColor: c.textOnApproval,
                  label: Text('$pendingCount'),
                  child: const Icon(Icons.verified_user),
                ),
                label: 'Approvals',
              ),
            const NavigationDestination(
              icon: Icon(Icons.settings_outlined),
              selectedIcon: Icon(Icons.settings),
              label: 'Settings',
            ),
          ],
        ),
      ),
    );
  }
}

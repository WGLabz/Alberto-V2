import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'features/approvals/approvals_screen.dart';
import 'features/attention/attention_screen.dart';
import 'features/auth/login_screen.dart';
import 'features/auth/qr_pair_screen.dart';
import 'features/chat/chat_screen.dart';
import 'features/map/map_screen.dart';
import 'features/memory/memory_screen.dart';
import 'features/observability/observability_screen.dart';
import 'features/reminders/reminders_screen.dart';
import 'features/settings/settings_screen.dart';
import 'features/village/village_screen.dart';
import 'shared/providers/session_provider.dart';
import 'shared/widgets/app_shell.dart';

final routerProvider = Provider<GoRouter>((ref) {
  final session = ref.watch(sessionProvider);

  return GoRouter(
    initialLocation: '/village',
    redirect: (context, state) {
      final loc = state.matchedLocation;
      final isAuthRoute = loc == '/login' || loc == '/pair';
      if (!session.authenticated && !isAuthRoute) {
        return '/login';
      }
      if (session.authenticated && isAuthRoute) {
        return '/village';
      }
      return null;
    },
    routes: [
      GoRoute(path: '/login', builder: (_, __) => const LoginScreen()),
      GoRoute(path: '/pair', builder: (_, __) => const QrPairScreen()),
      GoRoute(
        path: '/chat',
        builder: (_, state) => ChatScreen(
          initialAgentId: state.uri.queryParameters['agent'],
        ),
      ),
      GoRoute(
        path: '/reminders',
        builder: (_, __) => const RemindersScreen(),
      ),
      GoRoute(
        path: '/map',
        builder: (_, state) => MapScreen(
          queryParameters: state.uri.queryParameters,
        ),
      ),
      GoRoute(
        path: '/observability',
        builder: (_, __) => const ObservabilityScreen(),
      ),
      StatefulShellRoute.indexedStack(
        builder: (context, state, navigationShell) => AppShell(
          location: state.uri.path,
          child: navigationShell,
        ),
        branches: [
          StatefulShellBranch(
            routes: [GoRoute(path: '/village', builder: (_, __) => const VillageScreen())],
          ),
          StatefulShellBranch(
            routes: [GoRoute(path: '/attention', builder: (_, __) => const AttentionScreen())],
          ),
          StatefulShellBranch(
            routes: [GoRoute(path: '/memory', builder: (_, __) => const MemoryScreen())],
          ),
          StatefulShellBranch(
            routes: [GoRoute(path: '/approvals', builder: (_, __) => const ApprovalsScreen())],
          ),
          StatefulShellBranch(
            routes: [GoRoute(path: '/settings', builder: (_, __) => const SettingsScreen())],
          ),
        ],
      ),
    ],
  );
});

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../../shared/widgets/surface_card.dart';

/// Household login + 1-scan QR pairing entry.
class LoginScreen extends ConsumerStatefulWidget {
  const LoginScreen({super.key});

  @override
  ConsumerState<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  late final TextEditingController _urlCtrl;
  final _userCtrl = TextEditingController();
  final _passCtrl = TextEditingController();
  bool _obscurePassword = true;

  @override
  void initState() {
    super.initState();
    _urlCtrl = TextEditingController(text: ref.read(sessionProvider).baseUrl);
  }

  @override
  void dispose() {
    _urlCtrl.dispose();
    _userCtrl.dispose();
    _passCtrl.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    await ref.read(sessionProvider.notifier).login(
          baseUrl: _urlCtrl.text.trim(),
          username: _userCtrl.text.trim(),
          password: _passCtrl.text,
        );
  }

  @override
  Widget build(BuildContext context) {
    final session = ref.watch(sessionProvider);
    final themeMode = ref.watch(themeModeProvider);
    final isDark = themeMode == ThemeMode.dark ||
        (themeMode == ThemeMode.system &&
            MediaQuery.platformBrightnessOf(context) == Brightness.dark);
    final c = context.albertoColors;

    return Scaffold(
      body: SafeArea(
        child: Stack(
          children: [
            Positioned(
              top: 8,
              right: 8,
              child: IconButton(
                tooltip: isDark ? 'Switch to light theme' : 'Switch to dark theme',
                onPressed: () => ref.read(themeModeProvider.notifier).setThemeMode(
                    isDark ? ThemeMode.light : ThemeMode.dark),
                icon: Icon(
                  isDark ? Icons.light_mode_outlined : Icons.dark_mode_outlined,
                  size: 18,
                  color: c.textSecondary,
                ),
              ),
            ),
            Center(
              child: SingleChildScrollView(
                padding: const EdgeInsets.all(AlbertoSpacing.s3),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 360),
                  child: SurfaceCard(
                    padding: const EdgeInsets.all(AlbertoSpacing.s4),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Text(
                          'Alberto v2',
                          style: Theme.of(context).textTheme.headlineSmall,
                        ),
                        const SizedBox(height: AlbertoSpacing.s1),
                        Text(
                          'Pair with Web Console QR or sign in with your household account.',
                          style: TextStyle(fontSize: 12.5, color: c.textSecondary),
                        ),
                        const SizedBox(height: AlbertoSpacing.s3),
                        FilledButton.icon(
                          onPressed: session.loading ? null : () => context.push('/pair'),
                          icon: const Icon(Icons.qr_code_scanner, size: 17),
                          label: const Text('1-Scan QR Pairing'),
                        ),
                        const SizedBox(height: AlbertoSpacing.s3),
                        Divider(height: 1, color: c.borderSubtle),
                        const SizedBox(height: AlbertoSpacing.s3),
                        TextField(
                          controller: _urlCtrl,
                          decoration: const InputDecoration(
                            labelText: 'Butler Hub URL (LAN / Home VPN)',
                            hintText: 'http://192.168.1.50:8000',
                          ),
                          keyboardType: TextInputType.url,
                          textInputAction: TextInputAction.next,
                        ),
                        const SizedBox(height: 10),
                        TextField(
                          controller: _userCtrl,
                          decoration: const InputDecoration(labelText: 'Username'),
                          textInputAction: TextInputAction.next,
                        ),
                        const SizedBox(height: 10),
                        TextField(
                          controller: _passCtrl,
                          obscureText: _obscurePassword,
                          textInputAction: TextInputAction.done,
                          decoration: InputDecoration(
                            labelText: 'Password',
                            suffixIcon: IconButton(
                              tooltip: _obscurePassword ? 'Show password' : 'Hide password',
                              icon: Icon(
                                _obscurePassword
                                    ? Icons.visibility_outlined
                                    : Icons.visibility_off_outlined,
                                size: 18,
                                color: c.textSecondary,
                              ),
                              onPressed: () =>
                                  setState(() => _obscurePassword = !_obscurePassword),
                            ),
                          ),
                          onSubmitted: (_) => _submit(),
                        ),
                        if (session.error != null) ...[
                          const SizedBox(height: 10),
                          Text(
                            session.error!,
                            style: TextStyle(fontSize: 12, color: c.statusDanger),
                          ),
                        ],
                        const SizedBox(height: AlbertoSpacing.s3),
                        OutlinedButton(
                          onPressed: session.loading ? null : _submit,
                          child: session.loading
                              ? const SizedBox(
                                  width: 15,
                                  height: 15,
                                  child: CircularProgressIndicator(strokeWidth: 2),
                                )
                              : const Text('Sign In'),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

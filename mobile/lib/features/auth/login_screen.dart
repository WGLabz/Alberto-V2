import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';
import '../../shared/widgets/surface_card.dart';

/// Single-owner .env login + 1-scan QR pairing entry (no user registration).
class LoginScreen extends ConsumerStatefulWidget {
  const LoginScreen({super.key});

  @override
  ConsumerState<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  late final TextEditingController _urlCtrl;
  final _userCtrl = TextEditingController(text: 'admin');
  final _passCtrl = TextEditingController();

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
    final c = context.albertoColors;

    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(AlbertoSpacing.s4),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 400),
              child: SurfaceCard(
                padding: const EdgeInsets.all(AlbertoSpacing.s6),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text(
                      'Alberto v2',
                      style: Theme.of(context).textTheme.headlineSmall?.copyWith(
                            fontWeight: FontWeight.w700,
                          ),
                    ),
                    const SizedBox(height: AlbertoSpacing.s1),
                    Text(
                      'Pair with Web Console QR or sign in with owner credentials.',
                      style: TextStyle(fontSize: 13, color: c.textSecondary),
                    ),
                    const SizedBox(height: AlbertoSpacing.s4),
                    FilledButton.icon(
                      onPressed: session.loading ? null : () => context.push('/pair'),
                      icon: const Icon(Icons.qr_code_scanner, size: 18),
                      label: const Text('1-Scan QR Pairing'),
                    ),
                    const SizedBox(height: AlbertoSpacing.s4),
                    Divider(color: c.borderSubtle),
                    const SizedBox(height: AlbertoSpacing.s3),
                    TextField(
                      controller: _urlCtrl,
                      decoration: const InputDecoration(
                        labelText: 'Butler Hub URL (LAN / Home VPN)',
                        hintText: 'http://192.168.1.50:8000',
                      ),
                      keyboardType: TextInputType.url,
                    ),
                    const SizedBox(height: AlbertoSpacing.s3),
                    TextField(
                      controller: _userCtrl,
                      decoration: const InputDecoration(labelText: 'Owner Username'),
                    ),
                    const SizedBox(height: AlbertoSpacing.s3),
                    TextField(
                      controller: _passCtrl,
                      obscureText: true,
                      decoration: const InputDecoration(labelText: 'Owner Password'),
                      onSubmitted: (_) => _submit(),
                    ),
                    if (session.error != null) ...[
                      const SizedBox(height: AlbertoSpacing.s3),
                      Text(
                        session.error!,
                        style: TextStyle(fontSize: 12, color: c.statusDanger),
                      ),
                    ],
                    const SizedBox(height: AlbertoSpacing.s4),
                    OutlinedButton(
                      onPressed: session.loading ? null : _submit,
                      child: session.loading
                          ? const SizedBox(
                              width: 16,
                              height: 16,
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
      ),
    );
  }
}

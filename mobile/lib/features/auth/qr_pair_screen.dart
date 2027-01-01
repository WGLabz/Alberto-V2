import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import '../../api/models.dart';
import '../../shared/error_mapper.dart';
import '../../shared/providers/session_provider.dart';
import '../../shared/theme.dart';

/// 1-Scan QR Pairing screen (`POST /api/v1/auth/pair/claim`).
class QrPairScreen extends ConsumerStatefulWidget {
  const QrPairScreen({super.key});

  @override
  ConsumerState<QrPairScreen> createState() => _QrPairScreenState();
}

class _QrPairScreenState extends ConsumerState<QrPairScreen> {
  bool _claiming = false;
  String? _error;

  Future<void> _handleCode(String raw) async {
    if (_claiming) return;
    setState(() {
      _claiming = true;
      _error = null;
    });
    try {
      final decoded = jsonDecode(raw) as Map<String, dynamic>;
      final qr = QrPairPayload.fromJson(decoded);
      await ref.read(sessionProvider.notifier).claimQr(qr);
      if (mounted && ref.read(sessionProvider).authenticated) {
        context.go('/village');
      }
    } catch (err) {
      if (mounted) {
        setState(() {
          _claiming = false;
          _error = 'Invalid or expired QR code: ${mapApiError(err)}';
        });
      }
    }
  }

  Future<void> _showManualCodeDialog() async {
    final urlCtrl = TextEditingController(text: ref.read(sessionProvider).baseUrl);
    final codeCtrl = TextEditingController();
    final submitted = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Enter Pair Code Manually'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              controller: urlCtrl,
              decoration: const InputDecoration(
                labelText: 'Hub URL',
                hintText: 'http://192.168.1.50:8000',
              ),
              keyboardType: TextInputType.url,
            ),
            const SizedBox(height: 8),
            TextField(
              controller: codeCtrl,
              decoration: const InputDecoration(
                labelText: 'Pair Code (or JSON payload)',
              ),
            ),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Pair'),
          ),
        ],
      ),
    );
    if (submitted != true) return;
    final rawInput = codeCtrl.text.trim();
    if (rawInput.isEmpty) return;
    if (rawInput.startsWith('{')) {
      await _handleCode(rawInput);
    } else {
      await _handleCode(
        jsonEncode({'base_url': urlCtrl.text.trim(), 'pair_code': rawInput}),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;
    return Scaffold(
      backgroundColor: c.bgCanvas,
      body: SafeArea(
        child: Column(
          children: [
            Container(
              height: 44,
              padding: const EdgeInsets.symmetric(horizontal: AlbertoSpacing.s2),
              decoration: BoxDecoration(
                color: c.bgSurface,
                border: Border(bottom: BorderSide(color: c.borderSubtle, width: 1)),
              ),
              child: Row(
                children: [
                  IconButton(
                    tooltip: 'Back',
                    padding: EdgeInsets.zero,
                    constraints: const BoxConstraints(minWidth: 34, minHeight: 34),
                    icon: Icon(Icons.arrow_back_rounded, size: 18, color: c.textPrimary),
                    onPressed: () => Navigator.of(context).maybePop(),
                  ),
                  Icon(Icons.qr_code_scanner_rounded, size: 16, color: c.accentPrimary),
                  const SizedBox(width: 6),
                  Expanded(
                    child: Text(
                      'Scan Web Console QR',
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        fontSize: 14,
                        fontWeight: FontWeight.w600,
                        letterSpacing: -0.2,
                        color: c.textPrimary,
                      ),
                    ),
                  ),
                  TextButton(
                    onPressed: _claiming ? null : _showManualCodeDialog,
                    child: const Text('Manual Code', style: TextStyle(fontSize: 12.5)),
                  ),
                ],
              ),
            ),
            Expanded(
              child: MobileScanner(
                onDetect: (capture) {
                  for (final barcode in capture.barcodes) {
                    final val = barcode.rawValue;
                    if (val != null && val.isNotEmpty) {
                      _handleCode(val);
                      break;
                    }
                  }
                },
              ),
            ),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(AlbertoSpacing.s4),
              color: c.bgSurface,
              child: Text(
                _error ??
                    (_claiming
                        ? 'Claiming 60-second pairing token...'
                        : 'Open Alberto Web Console -> Top Bar -> Pair Mobile QR.'),
                style: TextStyle(
                  fontSize: 13,
                  color: _error != null ? c.statusDanger : c.textSecondary,
                ),
                textAlign: TextAlign.center,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

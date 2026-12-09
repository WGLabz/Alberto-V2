import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import '../../api/models.dart';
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
          _error = 'Invalid or expired QR code: $err';
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;
    return Scaffold(
      appBar: AppBar(title: const Text('Scan Web Console QR')),
      body: Column(
        children: [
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
    );
  }
}

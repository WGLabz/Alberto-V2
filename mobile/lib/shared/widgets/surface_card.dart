import 'package:flutter/material.dart';

import '../theme.dart';

/// Reusable surface card mirroring Web UI BaseCard tokens.
class SurfaceCard extends StatelessWidget {
  const SurfaceCard({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(AlbertoSpacing.s3),
    this.onTap,
  });

  final Widget child;
  final EdgeInsetsGeometry padding;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;
    final card = Container(
      decoration: BoxDecoration(
        color: c.bgSurface,
        borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
        border: Border.all(color: c.borderSubtle),
      ),
      child: Padding(padding: padding, child: child),
    );
    if (onTap == null) return card;
    return InkWell(
      borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
      onTap: onTap,
      child: card,
    );
  }
}

import 'package:flutter/material.dart';

import '../theme.dart';

/// Reusable surface card mirroring Web UI BaseCard tokens.
/// Uses Material + InkWell so tap/hover feedback renders cleanly above the surface,
/// with optional 2px left accent stripe (no stacked borders).
class SurfaceCard extends StatelessWidget {
  const SurfaceCard({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(AlbertoSpacing.s3),
    this.onTap,
    this.accentLeftColor,
    this.elevated = false,
  });

  final Widget child;
  final EdgeInsetsGeometry padding;
  final VoidCallback? onTap;
  final Color? accentLeftColor;
  final bool elevated;

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;
    final radius = BorderRadius.circular(AlbertoSpacing.radiusMd);

    Widget content = Padding(padding: padding, child: child);
    if (accentLeftColor != null) {
      content = Stack(
        children: [
          Positioned(
            left: 0,
            top: 0,
            bottom: 0,
            width: 2,
            child: ColoredBox(color: accentLeftColor!),
          ),
          Padding(
            padding: const EdgeInsets.only(left: 2),
            child: content,
          ),
        ],
      );
    }

    return Material(
      color: elevated ? c.bgElevated : c.bgSurface,
      shape: RoundedRectangleBorder(
        borderRadius: radius,
        side: BorderSide(color: c.borderSubtle, width: 1),
      ),
      clipBehavior: Clip.antiAlias,
      child: onTap == null
          ? content
          : InkWell(
              onTap: onTap,
              splashColor: c.bgHover,
              highlightColor: c.bgHover,
              hoverColor: c.bgHover,
              child: content,
            ),
    );
  }
}

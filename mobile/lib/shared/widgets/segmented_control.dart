import 'package:flutter/material.dart';

import '../theme.dart';

class SegmentOption<T> {
  const SegmentOption({
    required this.value,
    required this.label,
    this.icon,
    this.count,
  });

  final T value;
  final String label;
  final IconData? icon;
  final int? count;
}

/// Sleek, compact segmented control matching Alberto v2 crisp 6px/8px design tokens.
class AlbertoSegmentedControl<T> extends StatelessWidget {
  const AlbertoSegmentedControl({
    super.key,
    required this.options,
    required this.value,
    required this.onChanged,
  });

  final List<SegmentOption<T>> options;
  final T value;
  final ValueChanged<T> onChanged;

  @override
  Widget build(BuildContext context) {
    final c = context.albertoColors;
    final isDark = Theme.of(context).brightness == Brightness.dark;

    return Container(
      height: 36,
      padding: const EdgeInsets.all(3),
      decoration: BoxDecoration(
        color: isDark ? c.bgCanvas : c.bgElevated,
        borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
        border: Border.all(color: c.borderSubtle),
      ),
      child: Row(
        children: [
          for (final opt in options)
            Expanded(
              child: _SegmentTab<T>(
                option: opt,
                selected: opt.value == value,
                isDark: isDark,
                colors: c,
                onTap: () => onChanged(opt.value),
              ),
            ),
        ],
      ),
    );
  }
}

class _SegmentTab<T> extends StatelessWidget {
  const _SegmentTab({
    required this.option,
    required this.selected,
    required this.isDark,
    required this.colors,
    required this.onTap,
  });

  final SegmentOption<T> option;
  final bool selected;
  final bool isDark;
  final AlbertoColors colors;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final fg = selected ? colors.textPrimary : colors.textSecondary;

    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: onTap,
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 160),
        curve: Curves.easeOut,
        decoration: BoxDecoration(
          color: selected ? (isDark ? colors.bgElevated : colors.bgSurface) : Colors.transparent,
          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
          border: selected
              ? Border.all(color: colors.borderSubtle.withValues(alpha: isDark ? 0.9 : 0.7))
              : null,
          boxShadow: selected && !isDark
              ? [
                  BoxShadow(
                    color: Colors.black.withValues(alpha: 0.06),
                    blurRadius: 3,
                    offset: const Offset(0, 1),
                  ),
                ]
              : null,
        ),
        child: Center(
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (option.icon != null) ...[
                Icon(
                  option.icon,
                  size: 14,
                  color: selected ? colors.accentPrimary : colors.textSecondary,
                ),
                const SizedBox(width: 5),
              ],
              Flexible(
                child: Text(
                  option.label,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 12.5,
                    fontWeight: selected ? FontWeight.w600 : FontWeight.w500,
                    color: fg,
                  ),
                ),
              ),
              if (option.count != null) ...[
                const SizedBox(width: 5),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 1),
                  decoration: BoxDecoration(
                    color: selected
                        ? colors.accentPrimary.withValues(alpha: 0.16)
                        : colors.borderSubtle.withValues(alpha: 0.45),
                    borderRadius: BorderRadius.circular(999),
                  ),
                  child: Text(
                    '${option.count}',
                    style: TextStyle(
                      fontSize: 10.5,
                      fontWeight: FontWeight.w600,
                      color: selected ? colors.accentPrimary : colors.textSecondary,
                    ),
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

import 'package:flutter/material.dart';

/// Canonical Alberto v2 Design Tokens mirrored 1:1 from ui/src/styles/variables.css.
/// Sleek Espresso (Dark default) & Light Paper parity, alpha hairline borders,
/// crisp 6px/8px corners; circular radius strictly reserved for status dots/avatars.
@immutable
class AlbertoColors extends ThemeExtension<AlbertoColors> {
  const AlbertoColors({
    required this.bgCanvas,
    required this.bgSurface,
    required this.bgElevated,
    required this.bgInput,
    required this.bgHover,
    required this.borderSubtle,
    required this.borderStrong,
    required this.textPrimary,
    required this.textSecondary,
    required this.accentPrimary,
    required this.accentPrimaryHover,
    required this.accentSoft,
    required this.statusOnline,
    required this.statusWorking,
    required this.statusApproval,
    required this.statusOffline,
    required this.statusDanger,
    required this.textOnAccent,
    required this.textOnApproval,
  });

  final Color bgCanvas;
  final Color bgSurface;
  final Color bgElevated;
  final Color bgInput;
  final Color bgHover;
  final Color borderSubtle;
  final Color borderStrong;
  final Color textPrimary;
  final Color textSecondary;
  final Color accentPrimary;
  final Color accentPrimaryHover;
  final Color accentSoft;
  final Color statusOnline;
  final Color statusWorking;
  final Color statusApproval;
  final Color statusOffline;
  final Color statusDanger;
  final Color textOnAccent;
  final Color textOnApproval;

  /// Sleek Espresso (Dark Default — mirrors ui/src/styles/variables.css)
  static const dark = AlbertoColors(
    bgCanvas: Color(0xFF141210),
    bgSurface: Color(0xFF1B1917),
    bgElevated: Color(0xFF24211E),
    bgInput: Color(0x3D000000),
    bgHover: Color(0x0AFFF8F0),
    borderSubtle: Color(0x14FFF5EB), // rgba(255, 245, 235, 0.08)
    borderStrong: Color(0x29FFF5EB), // rgba(255, 245, 235, 0.16)
    textPrimary: Color(0xFFF2EDE7),
    textSecondary: Color(0xFF9E968E),
    accentPrimary: Color(0xFFD97757),
    accentPrimaryHover: Color(0xFFE4896B),
    accentSoft: Color(0x24D97757), // rgba(217, 119, 87, 0.14)
    statusOnline: Color(0xFF5FA878),
    statusWorking: Color(0xFF6BA4D9),
    statusApproval: Color(0xFFE5A93B),
    statusOffline: Color(0xFF7E766E),
    statusDanger: Color(0xFFE06C65),
    textOnAccent: Color(0xFFFFFFFF),
    textOnApproval: Color(0xFF1A1408),
  );

  /// Light Paper (mirrors [data-theme="light"] in ui/src/styles/variables.css)
  static const light = AlbertoColors(
    bgCanvas: Color(0xFFF8F6F3),
    bgSurface: Color(0xFFFFFFFF),
    bgElevated: Color(0xFFF2EFEA),
    bgInput: Color(0xFFFAF8F5),
    bgHover: Color(0x09231F1D),
    borderSubtle: Color(0x17231F1D), // rgba(35, 31, 29, 0.09)
    borderStrong: Color(0x2E231F1D), // rgba(35, 31, 29, 0.18)
    textPrimary: Color(0xFF1F1C1A),
    textSecondary: Color(0xFF6B635B),
    accentPrimary: Color(0xFFC45B38),
    accentPrimaryHover: Color(0xFFA8492A),
    accentSoft: Color(0x1AC45B38), // rgba(196, 91, 56, 0.10)
    statusOnline: Color(0xFF2F7A4D),
    statusWorking: Color(0xFF2B6CB0),
    statusApproval: Color(0xFFC27803),
    statusOffline: Color(0xFF8C8278),
    statusDanger: Color(0xFFC53030),
    textOnAccent: Color(0xFFFFFFFF),
    textOnApproval: Color(0xFF1A1408),
  );

  @override
  AlbertoColors copyWith({
    Color? bgCanvas,
    Color? bgSurface,
    Color? bgElevated,
    Color? bgInput,
    Color? bgHover,
    Color? borderSubtle,
    Color? borderStrong,
    Color? textPrimary,
    Color? textSecondary,
    Color? accentPrimary,
    Color? accentPrimaryHover,
    Color? accentSoft,
    Color? statusOnline,
    Color? statusWorking,
    Color? statusApproval,
    Color? statusOffline,
    Color? statusDanger,
    Color? textOnAccent,
    Color? textOnApproval,
  }) {
    return AlbertoColors(
      bgCanvas: bgCanvas ?? this.bgCanvas,
      bgSurface: bgSurface ?? this.bgSurface,
      bgElevated: bgElevated ?? this.bgElevated,
      bgInput: bgInput ?? this.bgInput,
      bgHover: bgHover ?? this.bgHover,
      borderSubtle: borderSubtle ?? this.borderSubtle,
      borderStrong: borderStrong ?? this.borderStrong,
      textPrimary: textPrimary ?? this.textPrimary,
      textSecondary: textSecondary ?? this.textSecondary,
      accentPrimary: accentPrimary ?? this.accentPrimary,
      accentPrimaryHover: accentPrimaryHover ?? this.accentPrimaryHover,
      accentSoft: accentSoft ?? this.accentSoft,
      statusOnline: statusOnline ?? this.statusOnline,
      statusWorking: statusWorking ?? this.statusWorking,
      statusApproval: statusApproval ?? this.statusApproval,
      statusOffline: statusOffline ?? this.statusOffline,
      statusDanger: statusDanger ?? this.statusDanger,
      textOnAccent: textOnAccent ?? this.textOnAccent,
      textOnApproval: textOnApproval ?? this.textOnApproval,
    );
  }

  @override
  AlbertoColors lerp(ThemeExtension<AlbertoColors>? other, double t) {
    if (other is! AlbertoColors) return this;
    return AlbertoColors(
      bgCanvas: Color.lerp(bgCanvas, other.bgCanvas, t)!,
      bgSurface: Color.lerp(bgSurface, other.bgSurface, t)!,
      bgElevated: Color.lerp(bgElevated, other.bgElevated, t)!,
      bgInput: Color.lerp(bgInput, other.bgInput, t)!,
      bgHover: Color.lerp(bgHover, other.bgHover, t)!,
      borderSubtle: Color.lerp(borderSubtle, other.borderSubtle, t)!,
      borderStrong: Color.lerp(borderStrong, other.borderStrong, t)!,
      textPrimary: Color.lerp(textPrimary, other.textPrimary, t)!,
      textSecondary: Color.lerp(textSecondary, other.textSecondary, t)!,
      accentPrimary: Color.lerp(accentPrimary, other.accentPrimary, t)!,
      accentPrimaryHover:
          Color.lerp(accentPrimaryHover, other.accentPrimaryHover, t)!,
      accentSoft: Color.lerp(accentSoft, other.accentSoft, t)!,
      statusOnline: Color.lerp(statusOnline, other.statusOnline, t)!,
      statusWorking: Color.lerp(statusWorking, other.statusWorking, t)!,
      statusApproval: Color.lerp(statusApproval, other.statusApproval, t)!,
      statusOffline: Color.lerp(statusOffline, other.statusOffline, t)!,
      statusDanger: Color.lerp(statusDanger, other.statusDanger, t)!,
      textOnAccent: Color.lerp(textOnAccent, other.textOnAccent, t)!,
      textOnApproval: Color.lerp(textOnApproval, other.textOnApproval, t)!,
    );
  }
}

class AlbertoSpacing {
  static const double s1 = 4;
  static const double s2 = 8;
  static const double s3 = 12;
  static const double s4 = 16;
  static const double s6 = 24;
  static const double s8 = 32;

  static const double radiusSm = 4;
  static const double radiusMd = 6;
  static const double radiusLg = 8;
}

class AlbertoTypography {
  static const String sansFamily = 'PlusJakartaSans';
  static const String monoFamily = 'JetBrainsMono';

  static TextStyle mono({
    double fontSize = 12,
    FontWeight fontWeight = FontWeight.w400,
    Color? color,
    double? height,
  }) {
    return TextStyle(
      fontFamily: monoFamily,
      fontSize: fontSize,
      fontWeight: fontWeight,
      color: color,
      height: height,
      fontFeatures: const [FontFeature.tabularFigures()],
    );
  }
}

class AlbertoTheme {
  static ThemeData build(Brightness brightness) {
    final isDark = brightness == Brightness.dark;
    final c = isDark ? AlbertoColors.dark : AlbertoColors.light;

    final baseTextTheme = TextTheme(
      headlineSmall: TextStyle(
        fontFamily: AlbertoTypography.sansFamily,
        fontSize: 20,
        fontWeight: FontWeight.w600,
        letterSpacing: -0.3,
        color: c.textPrimary,
      ),
      titleLarge: TextStyle(
        fontFamily: AlbertoTypography.sansFamily,
        fontSize: 16,
        fontWeight: FontWeight.w600,
        letterSpacing: -0.2,
        color: c.textPrimary,
      ),
      titleMedium: TextStyle(
        fontFamily: AlbertoTypography.sansFamily,
        fontSize: 14,
        fontWeight: FontWeight.w600,
        letterSpacing: -0.1,
        color: c.textPrimary,
      ),
      titleSmall: TextStyle(
        fontFamily: AlbertoTypography.sansFamily,
        fontSize: 13,
        fontWeight: FontWeight.w600,
        color: c.textPrimary,
      ),
      bodyLarge: TextStyle(
        fontFamily: AlbertoTypography.sansFamily,
        fontSize: 14,
        fontWeight: FontWeight.w400,
        color: c.textPrimary,
        height: 1.45,
      ),
      bodyMedium: TextStyle(
        fontFamily: AlbertoTypography.sansFamily,
        fontSize: 13,
        fontWeight: FontWeight.w400,
        color: c.textPrimary,
        height: 1.45,
      ),
      bodySmall: TextStyle(
        fontFamily: AlbertoTypography.sansFamily,
        fontSize: 12,
        fontWeight: FontWeight.w400,
        color: c.textSecondary,
        height: 1.4,
      ),
      labelLarge: TextStyle(
        fontFamily: AlbertoTypography.sansFamily,
        fontSize: 13,
        fontWeight: FontWeight.w500,
        color: c.textPrimary,
      ),
      labelMedium: TextStyle(
        fontFamily: AlbertoTypography.sansFamily,
        fontSize: 12,
        fontWeight: FontWeight.w500,
        color: c.textSecondary,
      ),
      labelSmall: TextStyle(
        fontFamily: AlbertoTypography.sansFamily,
        fontSize: 11,
        fontWeight: FontWeight.w500,
        color: c.textSecondary,
      ),
    );

    OutlineInputBorder inputBorder(Color color) => OutlineInputBorder(
          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
          borderSide: BorderSide(color: color, width: 1.0),
        );

    return ThemeData(
      useMaterial3: true,
      brightness: brightness,
      fontFamily: AlbertoTypography.sansFamily,
      textTheme: baseTextTheme,
      scaffoldBackgroundColor: c.bgCanvas,
      colorScheme: ColorScheme(
        brightness: brightness,
        primary: c.accentPrimary,
        onPrimary: c.textOnAccent,
        primaryContainer: c.accentSoft,
        onPrimaryContainer: c.accentPrimary,
        secondary: c.statusWorking,
        onSecondary: c.textOnAccent,
        secondaryContainer: c.bgElevated,
        onSecondaryContainer: c.textPrimary,
        error: c.statusDanger,
        onError: c.textOnAccent,
        surface: c.bgSurface,
        onSurface: c.textPrimary,
        surfaceContainerLowest: c.bgCanvas,
        surfaceContainerLow: c.bgSurface,
        surfaceContainer: c.bgSurface,
        surfaceContainerHigh: c.bgElevated,
        surfaceContainerHighest: c.bgElevated,
        outline: c.borderStrong,
        outlineVariant: c.borderSubtle,
      ),
      dividerColor: c.borderSubtle,
      dividerTheme: DividerThemeData(
        color: c.borderSubtle,
        thickness: 1,
        space: 1,
      ),
      appBarTheme: AppBarTheme(
        backgroundColor: c.bgSurface,
        foregroundColor: c.textPrimary,
        elevation: 0,
        scrolledUnderElevation: 0,
        toolbarHeight: 46,
        titleSpacing: 12,
        surfaceTintColor: Colors.transparent,
        titleTextStyle: TextStyle(
          fontFamily: AlbertoTypography.sansFamily,
          fontSize: 15,
          fontWeight: FontWeight.w600,
          letterSpacing: -0.2,
          color: c.textPrimary,
        ),
        shape: Border(bottom: BorderSide(color: c.borderSubtle, width: 1)),
      ),
      cardTheme: CardThemeData(
        color: c.bgSurface,
        surfaceTintColor: Colors.transparent,
        elevation: 0,
        margin: EdgeInsets.zero,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
          side: BorderSide(color: c.borderSubtle, width: 1),
        ),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: c.bgInput,
        isDense: true,
        contentPadding: const EdgeInsets.symmetric(
          horizontal: AlbertoSpacing.s3,
          vertical: 9,
        ),
        hintStyle: TextStyle(fontSize: 13, color: c.textSecondary),
        labelStyle: TextStyle(fontSize: 12.5, color: c.textSecondary),
        border: inputBorder(c.borderSubtle),
        enabledBorder: inputBorder(c.borderSubtle),
        focusedBorder: inputBorder(c.accentPrimary),
        errorBorder: inputBorder(c.statusDanger),
        focusedErrorBorder: inputBorder(c.statusDanger),
        disabledBorder: inputBorder(c.borderSubtle.withValues(alpha: 0.5)),
      ),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          backgroundColor: c.accentPrimary,
          foregroundColor: c.textOnAccent,
          minimumSize: const Size(0, 36),
          tapTargetSize: MaterialTapTargetSize.shrinkWrap,
          visualDensity: VisualDensity.compact,
          textStyle: const TextStyle(
            fontFamily: AlbertoTypography.sansFamily,
            fontSize: 13,
            fontWeight: FontWeight.w500,
          ),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
          ),
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: ButtonStyle(
          foregroundColor: WidgetStateProperty.resolveWith((states) {
            if (states.contains(WidgetState.disabled)) {
              return c.textSecondary.withValues(alpha: 0.5);
            }
            return c.textPrimary;
          }),
          backgroundColor: WidgetStateProperty.resolveWith((states) {
            if (states.contains(WidgetState.pressed) ||
                states.contains(WidgetState.hovered)) {
              return c.bgHover;
            }
            return Colors.transparent;
          }),
          side: WidgetStateProperty.resolveWith((states) {
            if (states.contains(WidgetState.disabled)) {
              return BorderSide(
                color: c.borderSubtle.withValues(alpha: 0.5),
                width: 1,
              );
            }
            if (states.contains(WidgetState.pressed) ||
                states.contains(WidgetState.hovered)) {
              return BorderSide(color: c.borderStrong, width: 1);
            }
            return BorderSide(color: c.borderSubtle, width: 1);
          }),
          minimumSize: const WidgetStatePropertyAll(Size(0, 36)),
          tapTargetSize: MaterialTapTargetSize.shrinkWrap,
          visualDensity: VisualDensity.compact,
          textStyle: const WidgetStatePropertyAll(
            TextStyle(
              fontFamily: AlbertoTypography.sansFamily,
              fontSize: 13,
              fontWeight: FontWeight.w500,
            ),
          ),
          shape: WidgetStatePropertyAll(
            RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
            ),
          ),
          padding: const WidgetStatePropertyAll(
            EdgeInsets.symmetric(horizontal: 12, vertical: 8),
          ),
        ),
      ),
      textButtonTheme: TextButtonThemeData(
        style: TextButton.styleFrom(
          foregroundColor: c.accentPrimary,
          minimumSize: const Size(0, 34),
          tapTargetSize: MaterialTapTargetSize.shrinkWrap,
          visualDensity: VisualDensity.compact,
          textStyle: const TextStyle(
            fontFamily: AlbertoTypography.sansFamily,
            fontSize: 13,
            fontWeight: FontWeight.w500,
          ),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
          ),
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
        ),
      ),
      dialogTheme: DialogThemeData(
        backgroundColor: c.bgSurface,
        surfaceTintColor: Colors.transparent,
        elevation: 0,
        insetPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 20),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusLg),
          side: BorderSide(color: c.borderSubtle, width: 1),
        ),
        titleTextStyle: TextStyle(
          fontFamily: AlbertoTypography.sansFamily,
          fontSize: 15,
          fontWeight: FontWeight.w600,
          color: c.textPrimary,
        ),
        contentTextStyle: TextStyle(
          fontFamily: AlbertoTypography.sansFamily,
          fontSize: 13,
          color: c.textSecondary,
        ),
      ),
      bottomSheetTheme: BottomSheetThemeData(
        backgroundColor: c.bgSurface,
        surfaceTintColor: Colors.transparent,
        elevation: 0,
        showDragHandle: true,
        dragHandleColor: c.borderStrong,
        dragHandleSize: const Size(36, 4),
        shape: RoundedRectangleBorder(
          borderRadius: const BorderRadius.vertical(
            top: Radius.circular(AlbertoSpacing.radiusLg),
          ),
          side: BorderSide(color: c.borderSubtle, width: 1),
        ),
      ),
      navigationBarTheme: NavigationBarThemeData(
        height: 54,
        backgroundColor: c.bgSurface,
        surfaceTintColor: Colors.transparent,
        indicatorColor: c.accentSoft,
        indicatorShape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
        ),
        labelBehavior: NavigationDestinationLabelBehavior.alwaysShow,
        iconTheme: WidgetStateProperty.resolveWith((states) {
          final selected = states.contains(WidgetState.selected);
          return IconThemeData(
            size: 20,
            color: selected ? c.accentPrimary : c.textSecondary,
          );
        }),
        labelTextStyle: WidgetStateProperty.resolveWith((states) {
          final selected = states.contains(WidgetState.selected);
          return TextStyle(
            fontFamily: AlbertoTypography.sansFamily,
            fontSize: 11,
            fontWeight: selected ? FontWeight.w600 : FontWeight.w500,
            color: selected ? c.accentPrimary : c.textSecondary,
          );
        }),
      ),
      chipTheme: ChipThemeData(
        backgroundColor: c.bgElevated,
        selectedColor: c.accentSoft,
        disabledColor: c.bgElevated.withValues(alpha: 0.5),
        side: BorderSide(color: c.borderSubtle, width: 1),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
        ),
        labelStyle: TextStyle(
          fontFamily: AlbertoTypography.sansFamily,
          fontSize: 12,
          color: c.textPrimary,
        ),
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
      ),
      switchTheme: SwitchThemeData(
        trackOutlineWidth: const WidgetStatePropertyAll(1.0),
        trackOutlineColor: WidgetStateProperty.resolveWith((states) {
          if (states.contains(WidgetState.selected)) {
            return Colors.transparent;
          }
          return c.borderStrong;
        }),
        trackColor: WidgetStateProperty.resolveWith((states) {
          if (states.contains(WidgetState.selected)) {
            return c.accentPrimary;
          }
          return c.bgElevated;
        }),
        thumbColor: WidgetStateProperty.resolveWith((states) {
          if (states.contains(WidgetState.selected)) {
            return c.textOnAccent;
          }
          return c.textSecondary;
        }),
      ),
      expansionTileTheme: ExpansionTileThemeData(
        shape: const Border(),
        collapsedShape: const Border(),
        iconColor: c.textSecondary,
        collapsedIconColor: c.textSecondary,
        tilePadding: EdgeInsets.zero,
        childrenPadding: const EdgeInsets.only(bottom: 8),
      ),
      popupMenuTheme: PopupMenuThemeData(
        color: c.bgSurface,
        surfaceTintColor: Colors.transparent,
        elevation: 2,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
          side: BorderSide(color: c.borderSubtle, width: 1),
        ),
        textStyle: TextStyle(
          fontFamily: AlbertoTypography.sansFamily,
          fontSize: 13,
          color: c.textPrimary,
        ),
      ),
      snackBarTheme: SnackBarThemeData(
        backgroundColor: c.bgElevated,
        contentTextStyle: TextStyle(
          fontFamily: AlbertoTypography.sansFamily,
          fontSize: 13,
          color: c.textPrimary,
        ),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
          side: BorderSide(color: c.borderSubtle, width: 1),
        ),
        behavior: SnackBarBehavior.floating,
      ),
      extensions: <ThemeExtension<dynamic>>[c],
    );
  }
}

extension AlbertoThemeContext on BuildContext {
  AlbertoColors get albertoColors =>
      Theme.of(this).extension<AlbertoColors>() ?? AlbertoColors.dark;
}

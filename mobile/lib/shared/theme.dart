import 'package:flutter/material.dart';

/// Canonical Alberto v2 Design Tokens mirrored 1:1 from ui/src/styles/variables.css.
/// Crisp 6px/8px corners; circular radius strictly reserved for status dots/avatars.
@immutable
class AlbertoColors extends ThemeExtension<AlbertoColors> {
  const AlbertoColors({
    required this.bgCanvas,
    required this.bgSurface,
    required this.bgElevated,
    required this.borderSubtle,
    required this.textPrimary,
    required this.textSecondary,
    required this.accentPrimary,
    required this.accentPrimaryHover,
    required this.statusOnline,
    required this.statusWorking,
    required this.statusApproval,
    required this.statusOffline,
    required this.statusDanger,
  });

  final Color bgCanvas;
  final Color bgSurface;
  final Color bgElevated;
  final Color borderSubtle;
  final Color textPrimary;
  final Color textSecondary;
  final Color accentPrimary;
  final Color accentPrimaryHover;
  final Color statusOnline;
  final Color statusWorking;
  final Color statusApproval;
  final Color statusOffline;
  final Color statusDanger;

  static const dark = AlbertoColors(
    bgCanvas: Color(0xFF0E1116),
    bgSurface: Color(0xFF161B22),
    bgElevated: Color(0xFF1F2630),
    borderSubtle: Color(0xFF2B3440),
    textPrimary: Color(0xFFE6EDF3),
    textSecondary: Color(0xFF8B949E),
    accentPrimary: Color(0xFF4F8CFF),
    accentPrimaryHover: Color(0xFF6BA0FF),
    statusOnline: Color(0xFF2EA043),
    statusWorking: Color(0xFF38BDF8),
    statusApproval: Color(0xFFF59E0B),
    statusOffline: Color(0xFF6E7681),
    statusDanger: Color(0xFFF85149),
  );

  static const light = AlbertoColors(
    bgCanvas: Color(0xFFF6F8FA),
    bgSurface: Color(0xFFFFFFFF),
    bgElevated: Color(0xFFF0F3F6),
    borderSubtle: Color(0xFFD8DEE4),
    textPrimary: Color(0xFF1F2328),
    textSecondary: Color(0xFF59636E),
    accentPrimary: Color(0xFF2563EB),
    accentPrimaryHover: Color(0xFF1D4ED8),
    statusOnline: Color(0xFF1A7F37),
    statusWorking: Color(0xFF0284C7),
    statusApproval: Color(0xFFD97706),
    statusOffline: Color(0xFF8C959F),
    statusDanger: Color(0xFFCF222E),
  );

  @override
  AlbertoColors copyWith({
    Color? bgCanvas,
    Color? bgSurface,
    Color? bgElevated,
    Color? borderSubtle,
    Color? textPrimary,
    Color? textSecondary,
    Color? accentPrimary,
    Color? accentPrimaryHover,
    Color? statusOnline,
    Color? statusWorking,
    Color? statusApproval,
    Color? statusOffline,
    Color? statusDanger,
  }) {
    return AlbertoColors(
      bgCanvas: bgCanvas ?? this.bgCanvas,
      bgSurface: bgSurface ?? this.bgSurface,
      bgElevated: bgElevated ?? this.bgElevated,
      borderSubtle: borderSubtle ?? this.borderSubtle,
      textPrimary: textPrimary ?? this.textPrimary,
      textSecondary: textSecondary ?? this.textSecondary,
      accentPrimary: accentPrimary ?? this.accentPrimary,
      accentPrimaryHover: accentPrimaryHover ?? this.accentPrimaryHover,
      statusOnline: statusOnline ?? this.statusOnline,
      statusWorking: statusWorking ?? this.statusWorking,
      statusApproval: statusApproval ?? this.statusApproval,
      statusOffline: statusOffline ?? this.statusOffline,
      statusDanger: statusDanger ?? this.statusDanger,
    );
  }

  @override
  AlbertoColors lerp(ThemeExtension<AlbertoColors>? other, double t) {
    if (other is! AlbertoColors) return this;
    return AlbertoColors(
      bgCanvas: Color.lerp(bgCanvas, other.bgCanvas, t)!,
      bgSurface: Color.lerp(bgSurface, other.bgSurface, t)!,
      bgElevated: Color.lerp(bgElevated, other.bgElevated, t)!,
      borderSubtle: Color.lerp(borderSubtle, other.borderSubtle, t)!,
      textPrimary: Color.lerp(textPrimary, other.textPrimary, t)!,
      textSecondary: Color.lerp(textSecondary, other.textSecondary, t)!,
      accentPrimary: Color.lerp(accentPrimary, other.accentPrimary, t)!,
      accentPrimaryHover: Color.lerp(accentPrimaryHover, other.accentPrimaryHover, t)!,
      statusOnline: Color.lerp(statusOnline, other.statusOnline, t)!,
      statusWorking: Color.lerp(statusWorking, other.statusWorking, t)!,
      statusApproval: Color.lerp(statusApproval, other.statusApproval, t)!,
      statusOffline: Color.lerp(statusOffline, other.statusOffline, t)!,
      statusDanger: Color.lerp(statusDanger, other.statusDanger, t)!,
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

  static const double radiusSm = 6;
  static const double radiusMd = 8;
  static const double radiusLg = 12;
}

class AlbertoTheme {
  static ThemeData build(Brightness brightness) {
    final isDark = brightness == Brightness.dark;
    final c = isDark ? AlbertoColors.dark : AlbertoColors.light;

    return ThemeData(
      useMaterial3: true,
      brightness: brightness,
      scaffoldBackgroundColor: c.bgCanvas,
      colorScheme: ColorScheme(
        brightness: brightness,
        primary: c.accentPrimary,
        onPrimary: Colors.white,
        secondary: c.statusWorking,
        onSecondary: Colors.white,
        error: c.statusDanger,
        onError: Colors.white,
        surface: c.bgSurface,
        onSurface: c.textPrimary,
      ),
      dividerColor: c.borderSubtle,
      appBarTheme: AppBarTheme(
        backgroundColor: c.bgSurface,
        foregroundColor: c.textPrimary,
        elevation: 0,
        toolbarHeight: 48,
        surfaceTintColor: Colors.transparent,
        shape: Border(bottom: BorderSide(color: c.borderSubtle)),
      ),
      cardTheme: CardThemeData(
        color: c.bgSurface,
        elevation: 0,
        margin: EdgeInsets.zero,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusMd),
          side: BorderSide(color: c.borderSubtle),
        ),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: c.bgCanvas,
        isDense: true,
        contentPadding: const EdgeInsets.symmetric(
          horizontal: AlbertoSpacing.s3,
          vertical: AlbertoSpacing.s2 + 2,
        ),
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
          borderSide: BorderSide(color: c.borderSubtle),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
          borderSide: BorderSide(color: c.borderSubtle),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
          borderSide: BorderSide(color: c.accentPrimary, width: 1.5),
        ),
      ),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          backgroundColor: c.accentPrimary,
          foregroundColor: Colors.white,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
          ),
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          foregroundColor: c.textPrimary,
          side: BorderSide(color: c.borderSubtle),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(AlbertoSpacing.radiusSm),
          ),
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
        ),
      ),
      extensions: <ThemeExtension<dynamic>>[c],
    );
  }
}

extension AlbertoThemeContext on BuildContext {
  AlbertoColors get albertoColors =>
      Theme.of(this).extension<AlbertoColors>() ?? AlbertoColors.dark;
}

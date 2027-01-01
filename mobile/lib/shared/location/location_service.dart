import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:geolocator/geolocator.dart';

import '../../api/auth_storage.dart';
import '../providers/session_provider.dart';

/// Ephemeral device GPS snapshot sent per-turn on `/api/v1/chat` (never stored server-side).
class ClientLocation {
  const ClientLocation({
    required this.lat,
    required this.lon,
    this.accuracyM,
  });

  final double lat;
  final double lon;
  final double? accuracyM;

  Map<String, dynamic> toJson() => {
        'lat': lat,
        'lon': lon,
        if (accuracyM != null) 'accuracy_m': accuracyM,
      };
}

/// Optional on-device GPS reader using `geolocator` with tight latency bounds.
class LocationService {
  const LocationService();

  /// Explicitly request OS "when in use" location permission (called when user enables setting).
  Future<bool> requestPermission() async {
    try {
      final serviceEnabled = await Geolocator.isLocationServiceEnabled();
      if (!serviceEnabled) return false;
      var perm = await Geolocator.checkPermission();
      if (perm == LocationPermission.denied) {
        perm = await Geolocator.requestPermission();
      }
      return perm == LocationPermission.whileInUse || perm == LocationPermission.always;
    } catch (_) {
      return false;
    }
  }

  /// Return current (or fresh last-known) coordinates if OS permission is already granted.
  /// Never prompts for permission and never blocks longer than ~2s.
  Future<ClientLocation?> getCurrentLocationIfAllowed() async {
    try {
      final serviceEnabled = await Geolocator.isLocationServiceEnabled();
      if (!serviceEnabled) return null;
      final perm = await Geolocator.checkPermission();
      if (perm != LocationPermission.whileInUse && perm != LocationPermission.always) {
        return null;
      }

      final last = await Geolocator.getLastKnownPosition();
      if (last != null) {
        final age = DateTime.now().difference(last.timestamp);
        if (age.abs() > const Duration(minutes: 5)) {
          // Return cached fix immediately so chat turns never stall; refresh in background.
          Geolocator.getCurrentPosition(
            locationSettings: const LocationSettings(
              accuracy: LocationAccuracy.medium,
              timeLimit: Duration(seconds: 4),
            ),
          ).then((_) {}, onError: (_) {});
        }
        return ClientLocation(
          lat: last.latitude,
          lon: last.longitude,
          accuracyM: last.accuracy,
        );
      }

      final pos = await Geolocator.getCurrentPosition(
        locationSettings: const LocationSettings(
          accuracy: LocationAccuracy.medium,
          timeLimit: Duration(milliseconds: 500),
        ),
      );
      return ClientLocation(
        lat: pos.latitude,
        lon: pos.longitude,
        accuracyM: pos.accuracy,
      );
    } catch (_) {
      return null;
    }
  }
}

final locationServiceProvider = Provider<LocationService>((_) => const LocationService());

/// Persisted user preference: whether mobile attaches ephemeral GPS on chat turns.
class ShareLocationNotifier extends StateNotifier<bool> {
  ShareLocationNotifier(this._storage, this._locationService) : super(false) {
    _hydrate();
  }

  final AuthCredentialStorage _storage;
  final LocationService _locationService;

  Future<void> _hydrate() async {
    try {
      final saved = await _storage.readShareLocation();
      if (mounted && saved != null) {
        state = saved;
      }
    } catch (_) {}
  }

  Future<bool> setEnabled(bool enabled) async {
    if (enabled) {
      final granted = await _locationService.requestPermission();
      if (!granted) {
        state = false;
        await _storage.saveShareLocation(false);
        return false;
      }
    }
    state = enabled;
    await _storage.saveShareLocation(enabled);
    return enabled;
  }
}

final shareLocationProvider = StateNotifierProvider<ShareLocationNotifier, bool>(
  (ref) => ShareLocationNotifier(
    ref.watch(authStorageProvider),
    ref.watch(locationServiceProvider),
  ),
);

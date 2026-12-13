import type { CityClockState, SeasonKind, SkyMode, TimeOfDayPhase } from '../types';

export const DEFAULT_CYCLE_DURATION_SEC = 600; // 10 minutes = 1 full in-city day

export interface CityClockOptions {
  /** Total real seconds per full 24h in-city day (default 600s = 5m day / 5m night at equinox). */
  cycleDurationSec?: number;
  /** Optional explicit latitude (-65..65). If omitted, estimated from browser timezone. */
  latitudeDeg?: number | null;
  /** Amplify seasonal daylight swing for users near the equator. */
  dramaticSeasons?: boolean;
}

const TIMEZONE_LATITUDE_HINTS: Array<[RegExp, number]> = [
  [/Reykjavik|Oslo|Stockholm|Helsinki/i, 60],
  [/London|Dublin|Berlin|Paris|Amsterdam|Warsaw|Moscow|Vancouver|Calgary/i, 50],
  [/New_York|Toronto|Chicago|Denver|Seattle|Tokyo|Seoul|Beijing|Madrid|Rome|Istanbul/i, 40],
  [/Los_Angeles|Phoenix|Cairo|Shanghai|Sydney|Melbourne|Auckland|Buenos_Aires/i, 34],
  [/Kolkata|Mumbai|Delhi|Dubai|Riyadh|Hong_Kong|Taipei|Mexico_City|Miami|Honolulu/i, 22],
  [/Bangkok|Manila|Ho_Chi_Minh|Lagos|Bogota|Singapore|Jakarta|Nairobi/i, 8],
  [/Sao_Paulo|Johannesburg|Santiago|Perth/i, -30],
];

const SOUTHERN_TZ_RE =
  /Australia|Auckland|Buenos_Aires|Santiago|Sao_Paulo|Johannesburg|Cape_Town|Lima|Montevideo|Antarctica/i;

let cachedTimezoneLat: number | null = null;
let cachedTimezoneName: string | null = null;

export function estimateLatitudeFromTimezone(): number {
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || '';
    if (cachedTimezoneLat !== null && cachedTimezoneName === tz) {
      return cachedTimezoneLat;
    }
    let resolved = 38;
    let matched = false;
    for (const [pattern, lat] of TIMEZONE_LATITUDE_HINTS) {
      if (pattern.test(tz)) {
        resolved = SOUTHERN_TZ_RE.test(tz) ? -Math.abs(lat) : lat;
        matched = true;
        break;
      }
    }
    if (!matched && SOUTHERN_TZ_RE.test(tz)) resolved = -34;
    cachedTimezoneName = tz;
    cachedTimezoneLat = resolved;
    return resolved;
  } catch {
    // Fallback when Intl timezone is unavailable
  }
  return 38;
}

export function dayOfYear(date: Date): number {
  const start = new Date(date.getFullYear(), 0, 0);
  const diff = date.getTime() - start.getTime();
  return Math.max(1, Math.min(366, Math.floor(diff / 86_400_000)));
}

export function resolveSeason(date: Date, latitudeDeg: number): SeasonKind {
  const m = date.getMonth() + 1; // 1..12
  const southern = latitudeDeg < 0;
  if (m >= 3 && m <= 5) return southern ? 'autumn' : 'spring';
  if (m >= 6 && m <= 8) return southern ? 'winter' : 'summer';
  if (m >= 9 && m <= 11) return southern ? 'spring' : 'autumn';
  return southern ? 'summer' : 'winter';
}

/**
 * Compute daylight fraction of a 24h day using solar declination for the given date & latitude.
 * Returns a fraction in [0.30, 0.70] (0.50 = 5m day / 5m night at equinox on a 10m cycle).
 */
export function computeSeasonalDaylightFraction(
  date: Date,
  latitudeDeg: number,
  dramaticSeasons = false,
): number {
  let effectiveLat = Math.max(-64, Math.min(64, latitudeDeg));
  if (dramaticSeasons && Math.abs(effectiveLat) < 46) {
    effectiveLat = effectiveLat < 0 ? -46 : 46;
  }

  const doy = dayOfYear(date);
  const declRad = (23.44 * Math.PI / 180) * Math.sin((2 * Math.PI * (doy - 81)) / 365);
  const latRad = (effectiveLat * Math.PI) / 180;
  const cosH0 = Math.max(-0.98, Math.min(0.98, -Math.tan(latRad) * Math.tan(declRad)));
  const daylightFrac = Math.acos(cosH0) / Math.PI;
  return Math.max(0.30, Math.min(0.70, daylightFrac));
}

export function formatCityHour(hour: number): string {
  const wrapped = ((hour % 24) + 24) % 24;
  const hh = Math.floor(wrapped);
  const mm = Math.floor((wrapped - hh) * 60);
  return `${String(hh).padStart(2, '0')}:${String(mm).padStart(2, '0')}`;
}

export function resolveCityClock(
  mode: SkyMode,
  now: Date = new Date(),
  options: CityClockOptions = {},
): CityClockState {
  const cycleSec = options.cycleDurationSec ?? DEFAULT_CYCLE_DURATION_SEC;
  const lat =
    options.latitudeDeg !== undefined && options.latitudeDeg !== null
      ? options.latitudeDeg
      : estimateLatitudeFromTimezone();
  const season = resolveSeason(now, lat);
  const daylightFrac = computeSeasonalDaylightFraction(now, lat, Boolean(options.dramaticSeasons));

  // Center daylight around solar noon (12:00)
  const daylightHours = daylightFrac * 24;
  const sunriseHour = Math.max(3.5, Math.min(8.5, 12 - daylightHours / 2));
  const sunsetHour = Math.max(15.5, Math.min(20.5, 12 + daylightHours / 2));
  const twilightHours = 1.15;

  const daylightMinutes = Number(((daylightFrac * cycleSec) / 60).toFixed(1));
  const nightMinutes = Number((((1 - daylightFrac) * cycleSec) / 60).toFixed(1));

  if (mode !== 'auto' && mode !== 'realtime') {
    const presetHours: Record<TimeOfDayPhase, number> = {
      dawn: sunriseHour + 0.15,
      day: 13.0,
      dusk: sunsetHour - 0.15,
      night: 22.5,
    };
    const hour = presetHours[mode];
    return {
      phase: mode,
      hour,
      season,
      daylightMinutes,
      nightMinutes,
      sunriseHour,
      sunsetHour,
      formattedTime: formatCityHour(hour),
    };
  }

  let hour: number;
  if (mode === 'realtime') {
    hour = now.getHours() + now.getMinutes() / 60 + now.getSeconds() / 3600;
  } else {
    const epochSec = now.getTime() / 1000;
    const cycleFrac = ((epochSec % cycleSec) + cycleSec) % cycleSec / cycleSec;
    hour = cycleFrac * 24;
  }

  let phase: TimeOfDayPhase;
  if (hour >= sunriseHour - 0.5 && hour < sunriseHour + twilightHours) {
    phase = 'dawn';
  } else if (hour >= sunriseHour + twilightHours && hour < sunsetHour - twilightHours) {
    phase = 'day';
  } else if (hour >= sunsetHour - twilightHours && hour < sunsetHour + 0.65) {
    phase = 'dusk';
  } else {
    phase = 'night';
  }

  return {
    phase,
    hour,
    season,
    daylightMinutes,
    nightMinutes,
    sunriseHour,
    sunsetHour,
    formattedTime: formatCityHour(hour),
  };
}

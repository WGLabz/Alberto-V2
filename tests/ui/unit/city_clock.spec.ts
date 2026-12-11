import { describe, expect, it } from 'vitest';
import {
  computeSeasonalDaylightFraction,
  resolveCityClock,
  resolveSeason,
} from '../../../ui/src/village3d/engine/CityClock';

describe('CityClock — 10-Minute Seasonal Day/Night Cycle', () => {
  it('computes balanced ~5m day / ~5m night around the equinox', () => {
    const equinox = new Date('2026-03-21T12:00:00Z');
    const frac = computeSeasonalDaylightFraction(equinox, 40, false);
    expect(frac).toBeGreaterThan(0.47);
    expect(frac).toBeLessThan(0.53);

    const state = resolveCityClock('auto', equinox, { latitudeDeg: 40 });
    expect(state.season).toBe('spring');
    expect(state.daylightMinutes).toBeGreaterThanOrEqual(4.7);
    expect(state.daylightMinutes).toBeLessThanOrEqual(5.3);
    expect(state.nightMinutes).toBeGreaterThanOrEqual(4.7);
    expect(state.nightMinutes).toBeLessThanOrEqual(5.3);
  });

  it('expands daylight in summer and extends night in winter', () => {
    const summer = new Date('2026-06-21T12:00:00Z');
    const winter = new Date('2026-12-21T12:00:00Z');

    const summerState = resolveCityClock('auto', summer, { latitudeDeg: 45 });
    const winterState = resolveCityClock('auto', winter, { latitudeDeg: 45 });

    expect(summerState.season).toBe('summer');
    expect(winterState.season).toBe('winter');
    expect(summerState.daylightMinutes).toBeGreaterThan(6.0);
    expect(winterState.nightMinutes).toBeGreaterThan(6.0);
    expect(summerState.daylightMinutes).toBeGreaterThan(winterState.daylightMinutes);
  });

  it('amplifies seasonal swing near the equator when dramaticSeasons is enabled', () => {
    const winter = new Date('2026-12-21T12:00:00Z');
    const normal = computeSeasonalDaylightFraction(winter, 10, false);
    const dramatic = computeSeasonalDaylightFraction(winter, 10, true);
    expect(dramatic).toBeLessThan(normal);
  });

  it('inverts seasons for Southern Hemisphere latitudes', () => {
    const dec = new Date('2026-12-15T12:00:00Z');
    expect(resolveSeason(dec, 40)).toBe('winter');
    expect(resolveSeason(dec, -34)).toBe('summer');
  });

  it('cycles a full 24h in-city day over 10 real minutes (600s)', () => {
    const t0 = new Date(0);
    const t5min = new Date(300_000);
    const s0 = resolveCityClock('auto', t0, { latitudeDeg: 40 });
    const s5 = resolveCityClock('auto', t5min, { latitudeDeg: 40 });
    expect(s0.hour).toBeCloseTo(0, 2);
    expect(s5.hour).toBeCloseTo(12, 2);
    expect(s5.phase).toBe('day');
    expect(s0.phase).toBe('night');
  });
});

import { describe, expect, it } from 'vitest';
import {
  MOVIE_SCENES,
  WORLD_MAX_X,
  WORLD_MAX_Z,
  WORLD_MIN_X,
  WORLD_MIN_Z,
  pickSoulDirectedShot,
  type SoulMovieCandidate,
} from '../../../ui/src/village3d/engine/VillageEngine';

describe('CyberCity Movie Mode & District SSOT', () => {
  it('defines unique IDs and titles with positive framing params for every scene', () => {
    const ids = new Set<string>();
    const titles = new Set<string>();
    for (const s of MOVIE_SCENES) {
      expect(ids.has(s.id)).toBe(false);
      expect(titles.has(s.title)).toBe(false);
      ids.add(s.id);
      titles.add(s.title);
      expect(s.radius).toBeGreaterThan(0);
      expect(s.height).toBeGreaterThan(0);
      expect(Math.abs(s.sweepAngle)).toBeGreaterThan(0);
    }
    expect(ids.has('farmlands')).toBe(true);
    expect(ids.has('office')).toBe(true);
    expect(ids.has('overview')).toBe(true);
  });

  it('keeps every MOVIE_SCENES target inside world bounds', () => {
    for (const s of MOVIE_SCENES) {
      const [x, y, z] = s.target;
      expect(x).toBeGreaterThanOrEqual(WORLD_MIN_X);
      expect(x).toBeLessThanOrEqual(WORLD_MAX_X);
      expect(z).toBeGreaterThanOrEqual(WORLD_MIN_Z);
      expect(z).toBeLessThanOrEqual(WORLD_MAX_Z);
      expect(y).toBeGreaterThanOrEqual(0);
    }
  });

  it('keeps consecutive district hops coherent without cross-map whip-pans', () => {
    const districtOnly = MOVIE_SCENES.filter((s) => s.kind === 'district');
    for (let i = 1; i < districtOnly.length; i++) {
      const prev = districtOnly[i - 1].target;
      const cur = districtOnly[i].target;
      const dist = Math.hypot(cur[0] - prev[0], cur[2] - prev[2]);
      expect(dist).toBeLessThan(140);
    }
  });

  it('Soul Director never repeats the immediately preceding shot and favors nearby live mood picks', () => {
    const candidates: SoulMovieCandidate[] = [
      { key: 'district:office', kind: 'district', x: 24, z: -4, baseWeight: 1.0 },
      { key: 'district:night-market', kind: 'district', x: 18, z: -6, baseWeight: 1.0 },
      { key: 'district:farmlands', kind: 'district', x: 190, z: 60, baseWeight: 1.0 },
      { key: 'agent:master', kind: 'agent', x: 22, z: -3, baseWeight: 2.0 },
    ];
    const recent = ['district:office'];
    const pick = pickSoulDirectedShot(candidates, { x: 24, z: -4 }, recent, 'night', () => 0.01);
    expect(pick).not.toBeNull();
    expect(pick?.key).not.toBe('district:office');
    // At night with working master nearby, Soul Director prioritizes live agent over distant farmland
    expect(pick?.key).toBe('agent:master');

    // Different RNG draws produce organic variety (not locked to a rigid index)
    const keys = new Set<string>();
    for (let i = 0; i < 10; i++) {
      const r = i / 10;
      const p = pickSoulDirectedShot(candidates, { x: 24, z: -4 }, recent, 'night', () => r);
      if (p) keys.add(p.key);
    }
    expect(keys.size).toBeGreaterThanOrEqual(2);
  });

  it('skips inactive/sleeping zones (liveActivity === 0) whenever active areas exist', () => {
    const candidates: SoulMovieCandidate[] = [
      { key: 'district:bots', kind: 'district', x: 56, z: 22, baseWeight: 1.0, liveActivity: 0 },
      { key: 'district:neon-stage', kind: 'district', x: 132, z: 20, baseWeight: 1.0, liveActivity: 0 },
      { key: 'district:office', kind: 'district', x: 24, z: -4, baseWeight: 1.0, liveActivity: 3 },
      { key: 'district:central-park', kind: 'district', x: 18, z: 16, baseWeight: 1.0, liveActivity: 1 },
    ];
    for (let i = 0; i < 10; i++) {
      const r = i / 10;
      const pick = pickSoulDirectedShot(candidates, { x: 56, z: 22 }, [], 'day', () => r);
      expect(pick).not.toBeNull();
      expect(pick?.key).not.toBe('district:bots');
      expect(pick?.key).not.toBe('district:neon-stage');
    }

    // Fallback: if entire city is quiet (all liveActivity === 0), still returns a valid shot
    const allQuiet = candidates.map((c) => ({ ...c, liveActivity: 0 }));
    expect(pickSoulDirectedShot(allQuiet, { x: 24, z: -4 }, [], 'night', () => 0.2)).not.toBeNull();
  });
});

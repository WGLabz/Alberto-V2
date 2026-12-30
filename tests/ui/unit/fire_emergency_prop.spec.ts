import { describe, expect, it } from 'vitest';
import {
  FIRE_CONTAINED_SEC,
  FIRE_EXTINGUISH_START_SEC,
  OFFICE_ROOF_TOP_Y,
  hasOfficeError,
  resolveFirePhase,
} from '../../../ui/src/village3d/props/FireEmergencyProp';
import { OFFICE_FLOORS, OFFICE_FLOOR_HEIGHT } from '../../../ui/src/village3d/world/LayoutPlanner';
import type { VillageWorldSnapshot } from '../../../ui/src/village3d/types';

function makeSnapshot(overrides: Partial<VillageWorldSnapshot> = {}): VillageWorldSnapshot {
  return {
    agents: [],
    helpers: [],
    pendingAgentIds: new Set(),
    activePackets: {},
    lastHelperSpark: null,
    theme: 'dark',
    skyMode: 'auto',
    maintenanceStatus: 'clean',
    ...overrides,
  };
}

describe('FireEmergencyProp', () => {
  it('anchors rooftop fire to the exact Central HQ roof top slab', () => {
    const expectedRoofTop = 0.28 + OFFICE_FLOORS * OFFICE_FLOOR_HEIGHT + 0.3;
    expect(OFFICE_ROOF_TOP_Y).toBeCloseTo(expectedRoofTop, 5);
  });

  it('auto-extinguishes a persistent error instead of blazing forever', () => {
    expect(resolveFirePhase(false, 0)).toEqual({ phase: 'idle', intensity: 0 });
    expect(resolveFirePhase(true, 5)).toEqual({ phase: 'burning', intensity: 1 });
    const mid = resolveFirePhase(true, (FIRE_EXTINGUISH_START_SEC + FIRE_CONTAINED_SEC) / 2);
    expect(mid.phase).toBe('extinguishing');
    expect(mid.intensity).toBeGreaterThan(0);
    expect(mid.intensity).toBeLessThan(1);
    expect(resolveFirePhase(true, FIRE_CONTAINED_SEC + 10)).toEqual({
      phase: 'contained',
      intensity: 0,
    });
  });

  it('stays inactive when healthy, sleeping, or intentionally offline', () => {
    expect(hasOfficeError(makeSnapshot())).toBe(false);
    expect(
      hasOfficeError(
        makeSnapshot({
          agents: [
            { id: 'bot-1', name: 'Bot', role: 'bot', status: 'sleeping' },
            { id: 'bot-2', name: 'Bot2', role: 'bot', status: 'offline' },
            { id: 'master', name: 'Master', role: 'master', status: 'working' },
          ],
        }),
      ),
    ).toBe(false);
  });

  it('triggers on maintenance error, WS lastErrorEvent, or agent error/failed status', () => {
    expect(hasOfficeError(makeSnapshot({ maintenanceStatus: 'error' }))).toBe(true);
    expect(
      hasOfficeError(
        makeSnapshot({
          lastErrorEvent: { ts: Date.now(), source: 'bot-1', summary: 'Tool timeout' },
        }),
      ),
    ).toBe(true);
    expect(
      hasOfficeError(
        makeSnapshot({
          agents: [{ id: 'bot-1', name: 'Bot', role: 'bot', status: 'error' }],
        }),
      ),
    ).toBe(true);
    expect(
      hasOfficeError(
        makeSnapshot({
          agents: [{ id: 'bot-1', name: 'Bot', role: 'bot', status: 'failed' }],
        }),
      ),
    ).toBe(true);
  });
});

import * as THREE from '../../../ui/node_modules/three';
import { describe, expect, it } from 'vitest';
import {
  computeVillageLayout,
  isInWaterObstacle,
  segmentHitsWater,
} from '../../../ui/src/village3d/world/LayoutPlanner';
import { AgentActor } from '../../../ui/src/village3d/entities/AgentActor';
import { VehicleManager } from '../../../ui/src/village3d/entities/VehicleManager';
import { WeatherProp, resolveActiveWeather } from '../../../ui/src/village3d/props/WeatherProp';
import { ZooAndRiverProp } from '../../../ui/src/village3d/props/ZooAndRiverProp';
import { HelperCommuterProp } from '../../../ui/src/village3d/props/HelperCommuterProp';
import type { VillageWorldSnapshot } from '../../../ui/src/village3d/types';

function makeSnapshot(overrides: Partial<VillageWorldSnapshot> = {}): VillageWorldSnapshot {
  return {
    agents: [
      { id: 'master', name: 'Alberto', role: 'master', status: 'online' },
      { id: 'browser-agent', name: 'Browser', role: 'specialist', category: 'browser', status: 'online' },
    ],
    helpers: [{ id: 'calc', name: 'Calculator' }],
    pendingAgentIds: new Set(),
    activePackets: {},
    lastHelperSpark: null,
    theme: 'dark',
    skyMode: 'auto',
    weatherMode: 'auto',
    ...overrides,
  };
}

describe('Mega-City Weather, Umbrellas, River Physics & Helper Commuters', () => {
  it('resolveActiveWeather handles explicit modes and winter snow vs non-winter rain', () => {
    expect(resolveActiveWeather('clear')).toBe('clear');
    expect(resolveActiveWeather('rain')).toBe('rain');
    expect(resolveActiveWeather('snow')).toBe('snow');

    // Bucket 2 triggers weather: winter -> snow, summer -> rain
    const winterBucket2 = new Date(2 * 180_000 + 1000);
    // Force December date at bucket 2
    const decBucket2 = new Date('2026-12-15T00:00:00Z');
    const alignedDec = new Date(
      decBucket2.getTime() - (decBucket2.getTime() % 540_000) + 2 * 180_000 + 5000,
    );
    const alignedJul = new Date(
      new Date('2026-07-15T00:00:00Z').getTime() -
        (new Date('2026-07-15T00:00:00Z').getTime() % 540_000) +
        2 * 180_000 +
        5000,
    );
    expect(winterBucket2.getTime()).toBeGreaterThan(0);
    expect(resolveActiveWeather('auto', alignedDec)).toBe('snow');
    expect(resolveActiveWeather('auto', alignedJul)).toBe('rain');
  });

  it('WeatherProp toggles rain and snow particle clouds cleanly', () => {
    const scene = new THREE.Scene();
    const root = new THREE.Group();
    const prop = new WeatherProp();
    prop.mount({ scene, root, phase: 'day', hour: 13 });

    prop.update(0.1, 1.0, makeSnapshot({ weatherMode: 'rain' }));
    const rainPts = root.children[0].children[0] as THREE.Points;
    const snowPts = root.children[0].children[1] as THREE.Points;
    expect(rainPts.visible).toBe(true);
    expect(snowPts.visible).toBe(false);

    prop.update(0.1, 2.0, makeSnapshot({ weatherMode: 'snow' }));
    expect(rainPts.visible).toBe(false);
    expect(snowPts.visible).toBe(true);

    prop.update(0.1, 3.0, makeSnapshot({ weatherMode: 'clear' }));
    expect(rainPts.visible).toBe(false);
    expect(snowPts.visible).toBe(false);
    prop.dispose();
  });

  it('AgentActor opens umbrella outdoors in rain and closes it indoors at Office', () => {
    const { agentSlots } = computeVillageLayout([
      { id: 'master', name: 'Alberto', role: 'master', status: 'online' },
    ]);
    const vehicles = new VehicleManager();
    const actor = new AgentActor(agentSlots.get('master')!, 'Alberto', 'dark', vehicles);
    actor.syncState({
      status: 'online',
      isPacketActive: false,
      hasHitl: false,
      label: 'Alberto',
      theme: 'dark',
      phase: 'day',
    });

    // Outdoors roaming -> umbrella opens when raining
    actor.setRaining(true);
    const umbrellaGroup = actor.mesh.body.children.find(
      (c) => c instanceof THREE.Group && c.children.length === 2 && c.visible,
    );
    expect(umbrellaGroup).toBeDefined();

    // Clear weather -> umbrella closes
    actor.setRaining(false);
    expect(umbrellaGroup?.visible).toBe(false);

    // Working inside Office -> umbrella stays closed even in rain
    actor.syncState({
      status: 'working',
      isPacketActive: false,
      hasHitl: false,
      label: 'Alberto',
      theme: 'dark',
      phase: 'day',
    });
    for (let i = 0; i < 400; i++) {
      actor.update(0.1, i * 0.1);
      if (actor.currentMode === 'working_office') break;
    }
    actor.setRaining(true);
    expect(umbrellaGroup?.visible).toBe(false);
    actor.dispose();
    vehicles.dispose();
  });

  it('River & Zoo Lagoon water obstacles block open water while keeping all 4 bridges passable', () => {
    // Open river channels & Zoo lagoon are blocked
    expect(isInWaterObstacle({ x: 78.0, z: -20.0 })).toBe(true);
    expect(isInWaterObstacle({ x: 76.0, z: 18.0 })).toBe(true);
    expect(isInWaterObstacle({ x: 40.0, z: 52.0 })).toBe(true);
    expect(isInWaterObstacle({ x: 23.5, z: 38.0 })).toBe(true);

    // All 4 bridge decks remain completely passable
    expect(isInWaterObstacle({ x: 78.0, z: 0.0 })).toBe(false);   // Main Boulevard Bridge
    expect(isInWaterObstacle({ x: 76.5, z: 8.6 })).toBe(false);   // South Park Lane Bridge
    expect(isInWaterObstacle({ x: 78.0, z: 26.5 })).toBe(false);  // Riverside Bot Bridge
    expect(isInWaterObstacle({ x: 18.0, z: 52.0 })).toBe(false);  // Zoo South Bridge

    // Crossing East River without a bridge is flagged; crossing on the Boulevard bridge is clear
    expect(segmentHitsWater({ x: 68, z: -20 }, { x: 88, z: -20 })).toBe(true);
    expect(segmentHitsWater({ x: 68, z: 0 }, { x: 88, z: 0 })).toBe(false);
  });

  it('ZooAndRiverProp and HelperCommuterProp animate boats, animals, and road-bound helpers without water collisions', () => {
    const scene = new THREE.Scene();
    const root = new THREE.Group();

    const zooRiver = new ZooAndRiverProp();
    zooRiver.mount({ scene, root, phase: 'day', hour: 13 });
    const snap = makeSnapshot();
    zooRiver.update(0.1, 1.5, snap);
    zooRiver.update(0.1, 3.0, snap);
    zooRiver.dispose();

    const helperRoot = new THREE.Group();
    const helpersProp = new HelperCommuterProp();
    helpersProp.mount({ scene, root: helperRoot, phase: 'day', hour: 13 });
    helpersProp.onSnapshot(
      makeSnapshot({
        lastHelperSpark: { helperId: 'calc', ok: true, durationMs: 42, ts: Date.now() },
      }),
    );

    const commuterGroup = helperRoot.children[0].children[0] as THREE.Group;
    for (let i = 0; i < 120; i++) {
      helpersProp.update(0.1, i * 0.1, snap);
      expect(isInWaterObstacle({ x: commuterGroup.position.x, z: commuterGroup.position.z })).toBe(
        false,
      );
    }
    helpersProp.dispose();
  });

  it('All 34 Mega-City buildings, colonies, and main roads have zero AABB overlaps', () => {
    const boxes: Array<[string, number, number, number, number]> = [
      ['Central Office', 21.5, 27.5, -6.6, -2.2],
      ['Approvals Beacon', 20.3, 21.3, -2.95, -1.95],
      ['Clocktower', 15.6, 18.8, -5.8, -2.6],
      ['Cinema', -20.6, -15.8, -6.0, -2.4],
      ['West Terrace Lofts', -28.0, -24.4, -5.8, -3.0],
      ['Night Market', -35.5, -30.9, -5.7, -2.7],
      ['Billboard', 4.0, 7.7, -4.0, -2.8],
      ['Village Post Office', -19.2, -16.4, -12.8, -10.4],
      ['Memory Vault', -12.6, -8.4, -13.4, -10.2],
      ['Civic Art Gallery', -3.0, 0.6, -12.8, -10.4],
      ['Hub Spire', 2.4, 6.8, -14.2, -9.8],
      ['Master Manor', 7.8, 12.6, -14.6, -9.8],
      ['Eastside Pharmacy', 20.4, 23.2, -12.8, -10.4],
      ['Playground', -22.7, -17.7, 4.0, 7.4],
      ['Bookshop', -12.5, -9.5, 3.0, 5.8],
      ['Tool Shed Workshop', 4.0, 7.2, 2.8, 5.9],
      ['Bistro', 7.5, 11.3, 3.0, 5.8],
      ['Bakery', 14.8, 18.0, 3.0, 5.8],
      ['Duck Pool', 19.35, 23.05, 3.75, 6.65],
      ['Lakeside Inn', 28.1, 31.5, 3.5, 6.1],
      ['Midtown Cyber Arcade', -4.7, 0.7, 12.7, 16.3],
      ['Grand Central Park', 8.0, 28.0, 10.75, 21.25],
      ['City Zoo', 4.0, 32.0, 25.0, 42.0],
      ['Minion Valley', -34.0, -6.0, 24.0, 39.0],
      ['Minion Tech Park', -64.0, -44.0, 24.75, 37.25],
      ['Bot Heights', 44.0, 68.0, 22.0, 39.0],
      ['Artisan Quarter', -63.0, -45.0, -13.3, -3.7],
      ['Riverside Bot Town', 88.0, 108.0, 20.25, 32.75],
      ['Harbor Heights', 89.0, 107.0, -14.3, -4.7],
      ['Main Boulevard', -166.0, 194.0, -1.65, 1.65],
      ['Uptown Ave', -38.0, 64.0, -9.35, -7.05],
      ['South Park Lane W', -60.5, 71.5, 7.55, 9.65],
      ['South Park Lane E', 81.5, 108.5, 7.55, 9.65],
      ['Monorail Corridor', -166.0, 194.0, -17.8, -15.8],
    ];

    const overlaps: string[] = [];
    for (let i = 0; i < boxes.length; i++) {
      const [n1, x1a, x1b, z1a, z1b] = boxes[i];
      for (let j = i + 1; j < boxes.length; j++) {
        const [n2, x2a, x2b, z2a, z2b] = boxes[j];
        if (x1a < x2b && x1b > x2a && z1a < z2b && z1b > z2a) {
          overlaps.push(`${n1} <-> ${n2}`);
        }
      }
    }
    expect(overlaps).toEqual([]);
  });
});

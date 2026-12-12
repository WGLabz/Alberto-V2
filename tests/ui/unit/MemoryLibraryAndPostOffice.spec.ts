import * as THREE from '../../../ui/node_modules/three';
import { describe, expect, it } from 'vitest';
import {
  MEMORY_LIBRARY_POS,
  MemoryLibraryAndPostOfficeProp,
  POST_OFFICE_POS,
} from '../../../ui/src/village3d/props/MemoryLibraryAndPostOfficeProp';
import {
  buildRoadRoute,
  clampOutOfSolids,
  segmentHitsWater,
  SOLID_BUILDING_OBSTACLES,
  WATER_OBSTACLES,
} from '../../../ui/src/village3d/world/LayoutPlanner';
import { FAMILY_APARTMENT_DOOR } from '../../../ui/src/village3d/engine/ResidentsProp';
import { HIGHWAY_TUNNEL_XS } from '../../../ui/src/village3d/props/NatureProp';
import type { VillageWorldSnapshot } from '../../../ui/src/village3d/types';

function makeSnapshot(overrides: Partial<VillageWorldSnapshot> = {}): VillageWorldSnapshot {
  return {
    agents: [],
    helpers: [],
    residents: [],
    pendingAgentIds: new Set(),
    activePackets: {},
    lastHelperSpark: null,
    theme: 'dark',
    skyMode: 'day',
    ...overrides,
  };
}

describe('MemoryLibraryAndPostOfficeProp (Outer Memory Library & Telegram Post Office Courier)', () => {
  it('mounts Grand Memory Library outside downtown and dispatches Telegram courier on inbound packet', () => {
    const scene = new THREE.Scene();
    const root = new THREE.Group();
    scene.add(root);

    const prop = new MemoryLibraryAndPostOfficeProp({
      getMasterPos: () => ({ x: 5.0, y: 0, z: 0 }),
    });
    prop.mount({ scene, root, phase: 'day', hour: 14 });

    // Grand Memory Library sits cleanly outside Cyber City Downtown, Skyline & Colonies (Far-West Meadow)
    expect(MEMORY_LIBRARY_POS.x).toBeLessThan(-65);
    expect(POST_OFFICE_POS.x).toBeCloseTo(-27.5, 1);

    expect(root.getObjectByName('grand-memory-library')).toBeTruthy();
    expect(root.getObjectByName('telegram-post-office')).toBeTruthy();
    expect(root.getObjectByName('telegram-courier')).toBeTruthy();
    expect(prop.getCourierPhase()).toBe('idle_at_post');

    // Inbound Telegram packet + live stats update 3D book stacks & mail crates
    const mailSnap = makeSnapshot({
      memoryStats: { docs: 8, facts: 14, entities: 6, vectors: 22 },
      postOfficeStats: { inbound: 5, outbound: 4 },
      activePackets: {
        'tg-1': {
          id: 'tg-1',
          from: 'telegram-post',
          to: 'master',
          ts: Date.now(),
        },
      },
    });
    prop.onSnapshot(mailSnap);
    expect(prop.getBookCount()).toBeGreaterThanOrEqual(10);
    expect(prop.getMailCount()).toBeGreaterThanOrEqual(8);
    expect(prop.getCourierPhase()).toBe('delivering_to_master');

    // Simulate courier running to Master, handing off, and returning to Post Office
    for (let i = 0; i < 160; i++) {
      prop.update(0.1, i * 0.1, mailSnap);
    }
    expect(['handing_off', 'returning_to_post', 'idle_at_post']).toContain(prop.getCourierPhase());

    // Outbound Telegram reply packet triggers live reply courier run (walks to pick up if idle, then returns to Post Office)
    const replySnap = makeSnapshot({
      postOfficeStats: { inbound: 5, outbound: 5 },
      activePackets: {
        'tg-reply-1': {
          id: 'tg-reply-1',
          from: 'master',
          to: 'telegram-post',
          ts: Date.now(),
        },
      },
    });
    prop.onSnapshot(replySnap);
    expect(['fetching_reply', 'delivering_reply_to_post']).toContain(prop.getCourierPhase());
    for (let i = 0; i < 400; i++) {
      prop.update(0.1, i * 0.1, replySnap);
    }
    expect(prop.getCourierPhase()).toBe('idle_at_post');

    // Staying idle for 60s with no new Telegram packets must NOT trigger any fake auto-delivery
    const idleSnap = makeSnapshot({ postOfficeStats: { inbound: 5, outbound: 5 }, activePackets: {} });
    for (let i = 0; i < 600; i++) {
      prop.update(0.1, i * 0.1, idleSnap);
    }
    expect(prop.getCourierPhase()).toBe('idle_at_post');
    prop.dispose();
  });

  it('enforces zero building/water AABB overlaps and bridge-only East River routing', () => {
    // 1. No two solid buildings overlap each other
    for (let i = 0; i < SOLID_BUILDING_OBSTACLES.length; i++) {
      for (let j = i + 1; j < SOLID_BUILDING_OBSTACLES.length; j++) {
        const a = SOLID_BUILDING_OBSTACLES[i];
        const b = SOLID_BUILDING_OBSTACLES[j];
        const overlapX = a.minX < b.maxX && a.maxX > b.minX;
        const overlapZ = a.minZ < b.maxZ && a.maxZ > b.minZ;
        expect(overlapX && overlapZ, `${a.id} overlaps ${b.id}`).toBe(false);
      }
      // 2. No solid building overlaps any water basin / river channel
      const a = SOLID_BUILDING_OBSTACLES[i];
      for (const w of WATER_OBSTACLES) {
        const overlapX = a.minX < w.maxX && a.maxX > w.minX;
        const overlapZ = a.minZ < w.maxZ && a.maxZ > w.minZ;
        expect(overlapX && overlapZ, `${a.id} overlaps water ${w.id}`).toBe(false);
      }
      // 2b. No solid building overlaps either Highway Tunnel (including flanking hills ±5.94 X, ±10.06 Z)
      for (const tx of HIGHWAY_TUNNEL_XS) {
        const overlapX = a.minX < tx + 5.94 && a.maxX > tx - 5.94;
        const overlapZ = a.minZ < 10.06 && a.maxZ > -10.06;
        expect(overlapX && overlapZ, `${a.id} overlaps highway tunnel at x=${tx}`).toBe(false);
      }
      // 2c. No solid building overlaps Main Boulevard (z ∈ [-1.73, 1.73]) or South Park Lane (z ∈ [7.55, 9.65])
      expect(a.minZ < 1.73 && a.maxZ > -1.73, `${a.id} overlaps Main Boulevard`).toBe(false);
      const hitsSouthLaneWest = a.minX < 71.5 && a.maxX > -60.5 && a.minZ < 9.65 && a.maxZ > 7.55;
      const hitsSouthLaneEast = a.minX < 108.5 && a.maxX > 81.5 && a.minZ < 9.65 && a.maxZ > 7.55;
      expect(hitsSouthLaneWest || hitsSouthLaneEast, `${a.id} overlaps South Park Lane`).toBe(false);
    }

    // 3. Butler's route from Master Manor -> Homevale Family Residence crosses East River via bridge (0 water hits)
    const start = { x: 10.2, y: 0, z: -9.8 };
    const route = buildRoadRoute(start, FAMILY_APARTMENT_DOOR);
    let prev = start;
    for (const wp of route) {
      expect(segmentHitsWater(prev, wp)).toBe(false);
      prev = wp;
    }

    // 4. clampOutOfSolids pushes characters cleanly outside solid building cores
    const clamped = clampOutOfSolids({ x: -27.5, y: 0, z: 4.8 });
    expect(clamped.x < -30.2 || clamped.x > -24.8 || clamped.z < 2.7 || clamped.z > 6.8).toBe(true);
  });
});

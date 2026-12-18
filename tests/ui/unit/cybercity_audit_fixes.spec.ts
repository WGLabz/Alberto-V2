import * as THREE from '../../../ui/node_modules/three';
import { describe, expect, it } from 'vitest';
import {
  OFFICE_CENTER,
  clampOutOfSolids,
  computeVillageLayout,
  isInWaterObstacle,
  segmentHitsWater,
  buildRoadRoute,
} from '../../../ui/src/village3d/world/LayoutPlanner';
import { getRiverProfileSamples, sampleTerrainHeight } from '../../../ui/src/village3d/world/RiverAndTerrain';
import { batchStaticMeshes } from '../../../ui/src/village3d/engine/StaticBatcher';
import { VehicleManager } from '../../../ui/src/village3d/entities/VehicleManager';
import { VENUE_DESTINATIONS } from '../../../ui/src/village3d/world/VenueRegistry';
import { BillboardProp } from '../../../ui/src/village3d/props/BillboardProp';
import { CyberCityLandmarksProp } from '../../../ui/src/village3d/props/CyberCityLandmarksProp';
import { createCivicSignTexture } from '../../../ui/src/village3d/engine/LightingTheme';
import { createCentralOffice } from '../../../ui/src/village3d/world/OfficeBuilder';
import type { VillageAgent } from '../../../ui/src/composables/useVillageWs';

describe('CyberCity Audit Regression Tests', () => {
  it('clampOutOfSolids pushes ground-level outdoor coordinates out of Central Office HQ unless allowOffice=true', () => {
    const inside = { x: OFFICE_CENTER.x, y: 0, z: OFFICE_CENTER.z };
    const pushed = clampOutOfSolids(inside);
    const stillInside =
      pushed.x >= 21.8 && pushed.x <= 27.2 && pushed.z >= -6.4 && pushed.z <= -2.4;
    expect(stillInside).toBe(false);

    const allowed = clampOutOfSolids(inside, { allowOffice: true });
    expect(allowed.x).toBe(inside.x);
    expect(allowed.z).toBe(inside.z);
  });

  it('detourAroundWater detours around the actual hit water box (e.g. zoo-lagoon)', () => {
    const path = buildRoadRoute({ x: 19.0, y: 0, z: 38.0 }, { x: 28.0, y: 0, z: 38.0 });
    let prev = { x: 19.0, y: 0, z: 38.0 };
    for (const wp of path) {
      expect(segmentHitsWater(prev, wp)).toBe(false);
      prev = wp;
    }
  });

  it('places >24 bots and >24 minions outside South Valley River and >48 scouts without stacking', () => {
    const agents: VillageAgent[] = [
      { id: 'master', name: 'Master', role: 'master', status: 'online' },
    ];
    for (let i = 0; i < 30; i++) {
      agents.push({ id: `bot-${i}`, name: `Bot ${i}`, role: 'specialist', category: 'bot', status: 'online' });
    }
    for (let i = 0; i < 30; i++) {
      agents.push({ id: `minion-${i}`, name: `Minion ${i}`, role: 'specialist', category: 'minion', status: 'online' });
    }
    for (let i = 0; i < 54; i++) {
      agents.push({ id: `scout-${i}`, name: `Scout ${i}`, role: 'specialist', category: 'scout', status: 'online' });
    }

    const { agentSlots } = computeVillageLayout(agents, []);

    for (let i = 0; i < 30; i++) {
      const botSlot = agentSlots.get(`bot-${i}`)!;
      expect(isInWaterObstacle(botSlot.homePos)).toBe(false);
      expect(sampleTerrainHeight(botSlot.homePos.x, botSlot.homePos.z)).toBe(0);
      const minionSlot = agentSlots.get(`minion-${i}`)!;
      expect(isInWaterObstacle(minionSlot.homePos)).toBe(false);
      expect(sampleTerrainHeight(minionSlot.homePos.x, minionSlot.homePos.z)).toBe(0);
    }

    const scoutCoords = new Set<string>();
    for (let i = 0; i < 54; i++) {
      const s = agentSlots.get(`scout-${i}`)!;
      const key = `${s.homePos.x.toFixed(2)},${s.homePos.z.toFixed(2)}`;
      expect(scoutCoords.has(key)).toBe(false);
      scoutCoords.add(key);
    }
  });

  it('caches river profile samples independently per count without thrashing', () => {
    const s220 = getRiverProfileSamples(220);
    const s260 = getRiverProfileSamples(260);
    expect(s220.length).toBe(221);
    expect(s260.length).toBe(261);
    expect(getRiverProfileSamples(220)).toBe(s220);
    expect(getRiverProfileSamples(260)).toBe(s260);
  });

  it('StaticBatcher batches inline BoxGeometry meshes with identical dimensions & material', () => {
    const root = new THREE.Group();
    const mat = new THREE.MeshLambertMaterial({ color: 0xf59e0b });
    for (let i = 0; i < 5; i++) {
      // Inline new BoxGeometry every iteration (distinct geometry UUIDs!)
      const m = new THREE.Mesh(new THREE.BoxGeometry(0.4, 1.2, 0.4), mat);
      m.position.set(i * 1.5, 0.6, 0);
      root.add(m);
    }
    const res = batchStaticMeshes(root);
    expect(res.batchedMeshes).toBe(5);
    expect(res.instancedGroups).toBe(1);
    for (const inst of res.instancedMeshes) {
      inst.geometry.dispose();
      inst.dispose();
    }
    mat.dispose();
  });

  it('VehicleManager distributes overflow parking without stacking and reserves getParkingTarget', () => {
    const vm = new VehicleManager();
    const targetA = vm.getParkingTarget('zen_garden', { x: 123, y: 0, z: -6 }, 'bike-1');
    const targetB = vm.getParkingTarget('zen_garden', { x: 123, y: 0, z: -6 }, 'bike-2');
    const targetC = vm.getParkingTarget('zen_garden', { x: 123, y: 0, z: -6 }, 'bike-3');
    const targetD = vm.getParkingTarget('zen_garden', { x: 123, y: 0, z: -6 }, 'bike-4');

    const coords = new Set(
      [targetA, targetB, targetC, targetD].map((p) => `${p.x.toFixed(2)},${p.z.toFixed(2)}`),
    );
    expect(coords.size).toBe(4);
    vm.dispose();
  });

  it('VenueRegistry exposes canonical coordinates for core venues', () => {
    expect(VENUE_DESTINATIONS.bistro).toBeDefined();
    expect(VENUE_DESTINATIONS.zoo).toBeDefined();
    expect(VENUE_DESTINATIONS.river_pier?.offsetAxis).toBe('z');
    expect(VENUE_DESTINATIONS.scout_town).toBeDefined();
  });

  it('BillboardProp defers canvas allocation until mount and OfficeBuilder batches static meshes', () => {
    const bb = new BillboardProp();
    bb.dispose(); // Safe even if never mounted

    const office = createCentralOffice('day');
    let staticBatches = 0;
    office.group.traverse((obj) => {
      if (obj instanceof THREE.InstancedMesh && obj.name === 'static-batch') staticBatches++;
    });
    expect(staticBatches).toBeGreaterThan(0);
    office.dispose();
  });

  it('createCivicSignTexture and CyberCityLandmarksProp mount Star-Topology conduits and district totems cleanly', () => {
    const tex = createCivicSignTexture('CENTRAL HQ', 'MESH HUB', '#38BDF8');
    expect(tex).toBeInstanceOf(THREE.CanvasTexture);
    expect(tex.colorSpace).toBe(THREE.SRGBColorSpace);
    tex.dispose();

    const root = new THREE.Group();
    const landmarks = new CyberCityLandmarksProp();
    landmarks.mount({
      root,
      phase: 'night',
      hour: 22,
      dramaticSeasons: false,
    });
    expect(root.getObjectByName('star-topology-conduits')).toBeDefined();
    expect(root.getObjectByName('district-totems')).toBeDefined();
    expect(root.getObjectByName('transit-stations')).toBeDefined();
    expect(root.getObjectByName('transit-commuters')).toBeDefined();

    landmarks.update(0.016, 1.0, {
      agents: [],
      pendingAgentIds: new Set<string>(),
      activePackets: {
        p1: { id: 'p1', from: 'master', to: 'memory-agent', event: 'dispatch', ts: Date.now() },
      },
      helpers: [],
      skyMode: 'night',
      theme: 'dark',
    });
    landmarks.dispose();
  });
});

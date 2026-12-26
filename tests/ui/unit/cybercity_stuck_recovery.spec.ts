import * as THREE from '../../../ui/node_modules/three';
import { describe, expect, it } from 'vitest';
import { AgentActor } from '../../../ui/src/village3d/entities/AgentActor';
import {
  APARTMENT_PC_SEATS,
  FAMILY_APARTMENT_DOOR,
  FAMILY_APARTMENT_POS,
  ResidentsProp,
} from '../../../ui/src/village3d/engine/ResidentsProp';
import { MemoryLibraryAndPostOfficeProp } from '../../../ui/src/village3d/props/MemoryLibraryAndPostOfficeProp';
import { OFFICE_CENTER } from '../../../ui/src/village3d/world/LayoutPlanner';
import type { BuildingSlot, VillageWorldSnapshot } from '../../../ui/src/village3d/types';

function baseSnapshot(): VillageWorldSnapshot {
  return {
    agents: [],
    helpers: [],
    residents: [
      { id: 'owner-1', display_name: 'Owner', role: 'owner', avatar_style: 'male' },
    ],
    chattingUserId: null,
    pendingAgentIds: new Set(),
    activePackets: {},
    lastHelperSpark: null,
    theme: 'dark',
    skyMode: 'day',
  };
}

describe('CyberCity Stuck & Resume Regression Tests', () => {
  it('lets residents walk cleanly through Family Residence front door to indoor PC desk without getting blocked', () => {
    const root = new THREE.Group();
    const prop = new ResidentsProp();
    prop.mount({
      scene: new THREE.Scene(),
      root,
      phase: 'day',
      hour: 12,
    });

    const snap = baseSnapshot();
    prop.onSnapshot(snap);
    // Start chatting so resident walks from FAMILY_APARTMENT_DOOR (y=0, z=2.55) to APARTMENT_PC_SEATS[0] (y=0.08)
    snap.chattingUserId = 'owner-1';

    let elapsed = 0;
    for (let i = 0; i < 180; i++) {
      elapsed += 0.05;
      prop.update(0.05, elapsed, snap);
    }

    const pos = prop.getResidentPosition('owner-1')!;
    expect(pos).not.toBeNull();
    // Must actually reach the indoor PC desk inside Family Residence (z >= 2.7)
    expect(pos.x).toBeCloseTo(APARTMENT_PC_SEATS[0].pos.x, 0);
    expect(pos.z).toBeCloseTo(APARTMENT_PC_SEATS[0].pos.z, 0);
    expect(pos.z).toBeGreaterThan(FAMILY_APARTMENT_DOOR.z);
    expect(Math.abs(pos.x - FAMILY_APARTMENT_POS.x)).toBeLessThan(4);
    prop.dispose();
  });

  it('keeps commuting_to_office agents inside Central Office ground floor during applySeparation', () => {
    const slot: BuildingSlot = {
      id: 'minion-test',
      kind: 'minion',
      homePos: { x: -20, y: 0, z: 25 },
      porchPos: { x: -20, y: 0, z: 26.8 },
      facingAngle: 0,
      officeDeskPos: { x: OFFICE_CENTER.x, y: 0.28, z: OFFICE_CENTER.z - 0.75 },
    };
    const peerSlot: BuildingSlot = {
      id: 'minion-peer',
      kind: 'minion',
      homePos: { x: -22, y: 0, z: 25 },
      porchPos: { x: -22, y: 0, z: 26.8 },
      facingAngle: 0,
      officeDeskPos: { x: OFFICE_CENTER.x + 0.5, y: 0.28, z: OFFICE_CENTER.z - 0.75 },
    };

    const actor = new AgentActor(slot, 'Minion', 'dark');
    const peer = new AgentActor(peerSlot, 'Peer', 'dark');

    actor.syncState({
      status: 'working',
      isPacketActive: false,
      hasHitl: false,
      label: 'Minion',
      theme: 'dark',
      phase: 'day',
    });
    // Place actor right inside the ground-floor Central Office HQ near peer
    actor.currentPosition.set(OFFICE_CENTER.x, 0.28, OFFICE_CENTER.z);
    peer.currentPosition.set(OFFICE_CENTER.x + 0.25, 0.28, OFFICE_CENTER.z);
    peer.mesh.group.visible = true;

    for (let i = 0; i < 20; i++) {
      actor.applySeparation([actor, peer], 0.05);
    }

    // Must remain inside Central Office footprint (not ejected outside x in [21.8, 27.2], z in [-6.4, -2.4])
    expect(actor.currentPosition.x).toBeGreaterThanOrEqual(21.8);
    expect(actor.currentPosition.x).toBeLessThanOrEqual(27.2);
    expect(actor.currentPosition.z).toBeGreaterThanOrEqual(-6.4);
    expect(actor.currentPosition.z).toBeLessThanOrEqual(-2.4);

    actor.dispose();
    peer.dispose();
  });

  it('recovers AgentActor from empty waypoints in heading_to_venue and commuting_home instead of freezing', () => {
    const slot: BuildingSlot = {
      id: 'bot-recover',
      kind: 'bot',
      homePos: { x: 52.2, y: 0, z: 23.5 },
      porchPos: { x: 52.2, y: 0, z: 25.0 },
      facingAngle: 0,
      officeDeskPos: { x: OFFICE_CENTER.x, y: 2.73, z: OFFICE_CENTER.z },
    };
    const actor = new AgentActor(slot, 'Bot', 'dark');
    actor.syncState({
      status: 'online',
      isPacketActive: false,
      hasHitl: false,
      label: 'Bot',
      theme: 'dark',
      phase: 'day',
    });

    // Simulate corrupt/empty waypoint state in commuting_home
    (actor as unknown as { mode: string }).mode = 'commuting_home';
    (actor as unknown as { waypoints: THREE.Vector3[] }).waypoints = [];
    (actor as unknown as { pendingPostPark: unknown }).pendingPostPark = null;
    actor.update(0.05, 1.0);
    expect(actor.currentMode).toBe('roaming');

    // Simulate corrupt/empty waypoint state in heading_to_venue with no activeSpot
    (actor as unknown as { mode: string }).mode = 'heading_to_venue';
    (actor as unknown as { waypoints: THREE.Vector3[] }).waypoints = [];
    (actor as unknown as { activeSpot: unknown }).activeSpot = null;
    (actor as unknown as { pendingPostPark: unknown }).pendingPostPark = null;
    (actor as unknown as { pendingPostPickup: unknown }).pendingPostPickup = null;
    actor.update(0.05, 1.1);
    expect(actor.currentMode).toBe('roaming');

    actor.dispose();
  });

  it('Telegram Courier recovers and finishes delivery instead of hanging forever when blocked by a solid wall', () => {
    const root = new THREE.Group();
    const prop = new MemoryLibraryAndPostOfficeProp({
      getMasterPos: () => ({ x: 10.2, y: 0, z: -9.8 }),
    });
    prop.mount({
      scene: new THREE.Scene(),
      root,
      phase: 'day',
      hour: 12,
    });

    const snap = baseSnapshot();
    prop.dispatchDelivery('Test msg', 'master');
    expect(prop.getCourierPhase()).toBe('delivering_to_master');

    // Force a single direct waypoint across the solid central-office-hq box to exercise stuck recovery
    const internal = prop as unknown as {
      courierPos: { x: number; y: number; z: number };
      courierWaypoints: Array<{ x: number; y: number; z: number }>;
    };
    internal.courierPos = { x: 21.7, y: 0, z: -4.4 };
    internal.courierWaypoints = [{ x: 24.5, y: 0, z: -4.4 }];

    let elapsed = 0;
    for (let i = 0; i < 240; i++) {
      elapsed += 0.05;
      prop.update(0.05, elapsed, snap);
    }

    // Should have escaped the wall and progressed past delivering_to_master
    expect(prop.getCourierPhase()).not.toBe('delivering_to_master');
    prop.dispose();
  });
});

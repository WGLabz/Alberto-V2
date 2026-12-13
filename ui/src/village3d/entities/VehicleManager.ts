import * as THREE from 'three';
import { createVehicleMesh, type VehicleKind, type VehicleRig } from './VehicleFactory';
import { clampOutOfWater } from '../world/LayoutPlanner';
import type { Vec3Tuple } from '../types';

export type ParkingZone =
  | 'dock'
  | 'office'
  | 'bistro'
  | 'bakery'
  | 'bookshop'
  | 'playground'
  | 'pool'
  | 'cinema'
  | 'night_market'
  | 'zoo'
  | 'arcade'
  | 'home'
  | 'in_use';

export interface ParkingSlotSpec {
  x: number;
  y: number;
  z: number;
  rotationY: number;
}

export const PARKING_ZONES: Record<Exclude<ParkingZone, 'in_use' | 'home'>, readonly ParkingSlotSpec[]> = {
  // Mobility Dock bays: Downtown (-2.5, 2.25) + Bot Heights Gate (54.5, 25.2) + Minion Valley Gate (-18.5, 27.2)
  dock: [
    { x: -3.35, y: 0.08, z: 2.27, rotationY: 0 },
    { x: -2.75, y: 0.08, z: 2.27, rotationY: 0 },
    { x: -2.15, y: 0.08, z: 2.27, rotationY: 0 },
    { x: -1.65, y: 0.08, z: 2.27, rotationY: 0 },
    { x: 54.4, y: 0.06, z: 25.2, rotationY: Math.PI },
    { x: 55.1, y: 0.06, z: 25.2, rotationY: Math.PI },
    { x: -18.4, y: 0.06, z: 27.2, rotationY: Math.PI },
    { x: -19.1, y: 0.06, z: 27.2, rotationY: Math.PI },
  ],
  // East Outskirts Office Campus front-gate bike/scooter racks (OFFICE_CENTER = (24.5, 0, -4.4))
  office: [
    { x: 22.28, y: 0.06, z: -1.45, rotationY: Math.PI },
    { x: 22.72, y: 0.06, z: -1.45, rotationY: Math.PI },
    { x: 26.28, y: 0.06, z: -1.45, rotationY: Math.PI },
    { x: 26.72, y: 0.06, z: -1.45, rotationY: Math.PI },
  ],
  // Bistro curb parking outside the front path (BISTRO_POS.x = 9.4)
  bistro: [
    { x: 7.6, y: 0.02, z: 2.0, rotationY: Math.PI },
    { x: 8.05, y: 0.02, z: 2.0, rotationY: Math.PI },
    { x: 10.85, y: 0.02, z: 2.0, rotationY: Math.PI },
    { x: 11.3, y: 0.02, z: 2.0, rotationY: Math.PI },
  ],
  // Bakery curb parking (BAKERY_POS.x = 16.4)
  bakery: [
    { x: 14.7, y: 0.02, z: 2.0, rotationY: Math.PI },
    { x: 15.15, y: 0.02, z: 2.0, rotationY: Math.PI },
    { x: 17.65, y: 0.02, z: 2.0, rotationY: Math.PI },
    { x: 18.1, y: 0.02, z: 2.0, rotationY: Math.PI },
  ],
  // Bookshop curb parking (BOOKSHOP_POS.x = -11.0)
  bookshop: [
    { x: -9.3, y: 0.02, z: 2.0, rotationY: Math.PI },
    { x: -9.75, y: 0.02, z: 2.0, rotationY: Math.PI },
    { x: -12.25, y: 0.02, z: 2.0, rotationY: Math.PI },
    { x: -12.7, y: 0.02, z: 2.0, rotationY: Math.PI },
  ],
  // Playground north footpath edge in West Outskirts (PLAYGROUND_POS.x = -20.2)
  playground: [
    { x: -21.75, y: 0.02, z: 3.85, rotationY: 0 },
    { x: -21.2, y: 0.02, z: 3.85, rotationY: 0 },
    { x: -19.2, y: 0.02, z: 3.85, rotationY: 0 },
    { x: -18.65, y: 0.02, z: 3.85, rotationY: 0 },
  ],
  // East Outskirts Lakeside Pool parking (POOL_POS.x = 21.2)
  pool: [
    { x: 19.45, y: 0.02, z: 2.15, rotationY: Math.PI },
    { x: 19.95, y: 0.02, z: 2.15, rotationY: Math.PI },
    { x: 22.45, y: 0.02, z: 2.15, rotationY: Math.PI },
    { x: 22.95, y: 0.02, z: 2.15, rotationY: Math.PI },
  ],
  // North-West Cinema curb parking (CINEMA_POS.x = -18.2)
  cinema: [
    { x: -20.25, y: 0.02, z: -1.9, rotationY: 0 },
    { x: -19.75, y: 0.02, z: -1.9, rotationY: 0 },
    { x: -16.65, y: 0.02, z: -1.9, rotationY: 0 },
    { x: -16.15, y: 0.02, z: -1.9, rotationY: 0 },
  ],
  // North-West Cyber Night Market curb parking (NIGHT_MARKET_POS.x = -33.2)
  night_market: [
    { x: -35.1, y: 0.02, z: -1.9, rotationY: 0 },
    { x: -34.6, y: 0.02, z: -1.9, rotationY: 0 },
    { x: -31.8, y: 0.02, z: -1.9, rotationY: 0 },
    { x: -31.3, y: 0.02, z: -1.9, rotationY: 0 },
  ],
  // City Zoo North Gate parking (ZOO_GATE_POS = (18.0, 0, 24.5))
  zoo: [
    { x: 16.3, y: 0.02, z: 24.3, rotationY: Math.PI },
    { x: 16.8, y: 0.02, z: 24.3, rotationY: Math.PI },
    { x: 19.2, y: 0.02, z: 24.3, rotationY: Math.PI },
    { x: 19.7, y: 0.02, z: 24.3, rotationY: Math.PI },
  ],
  // Midtown Cyber Arcade South Park Lane curb parking (CYBER_ARCADE_POS.x = -2.0)
  arcade: [
    { x: -3.5, y: 0.02, z: 9.8, rotationY: Math.PI },
    { x: -3.0, y: 0.02, z: 9.8, rotationY: Math.PI },
    { x: -1.0, y: 0.02, z: 9.8, rotationY: Math.PI },
    { x: -0.5, y: 0.02, z: 9.8, rotationY: Math.PI },
  ],
};

export interface ManagedVehicle {
  readonly id: string;
  readonly kind: VehicleKind;
  readonly colorHex: number;
  readonly rig: VehicleRig;
  zone: ParkingZone;
  slotIndex: number;
  pos: Vec3Tuple;
  rotationY: number;
  riderId: string | null;
  ownerAgentId: string | null;
  idleSec: number;
}

export interface VehicleStorySnapshot {
  id: string;
  zone: ParkingZone;
  slotIndex: number;
  pos: Vec3Tuple;
  rotationY: number;
  ownerAgentId: string | null;
}

const DEFAULT_FLEET: ReadonlyArray<{ id: string; kind: VehicleKind; colorHex: number; dockSlot: number }> = [
  { id: 'bike-1', kind: 'bicycle', colorHex: 0x14b8a6, dockSlot: 0 },
  { id: 'bike-2', kind: 'bicycle', colorHex: 0xef4444, dockSlot: 1 },
  { id: 'scooter-1', kind: 'scooter', colorHex: 0xfacc15, dockSlot: 2 },
  { id: 'scooter-2', kind: 'scooter', colorHex: 0x38bdf8, dockSlot: 3 },
  { id: 'bike-3', kind: 'bicycle', colorHex: 0xa855f7, dockSlot: 4 },
  { id: 'scooter-3', kind: 'scooter', colorHex: 0x10b981, dockSlot: 5 },
  { id: 'bike-4', kind: 'bicycle', colorHex: 0xf472b6, dockSlot: 6 },
  { id: 'scooter-4', kind: 'scooter', colorHex: 0xf59e0b, dockSlot: 7 },
];

export class VehicleManager {
  readonly group = new THREE.Group();
  private vehicles = new Map<string, ManagedVehicle>();

  constructor() {
    this.group.name = 'village-vehicles';
    for (const spec of DEFAULT_FLEET) {
      const dockBay = PARKING_ZONES.dock[spec.dockSlot];
      const rig = createVehicleMesh(spec.kind, spec.colorHex);
      rig.group.position.set(dockBay.x, dockBay.y, dockBay.z);
      rig.group.rotation.y = dockBay.rotationY;
      this.group.add(rig.group);

      this.vehicles.set(spec.id, {
        id: spec.id,
        kind: spec.kind,
        colorHex: spec.colorHex,
        rig,
        zone: 'dock',
        slotIndex: spec.dockSlot,
        pos: { x: dockBay.x, y: dockBay.y, z: dockBay.z },
        rotationY: dockBay.rotationY,
        riderId: null,
        ownerAgentId: null,
        idleSec: 0,
      });
    }
  }

  getAll(): ManagedVehicle[] {
    return Array.from(this.vehicles.values());
  }

  getVehicle(id: string | null | undefined): ManagedVehicle | null {
    if (!id) return null;
    return this.vehicles.get(id) ?? null;
  }

  getOwnedVehicle(agentId: string): ManagedVehicle | null {
    for (const v of this.vehicles.values()) {
      if (v.ownerAgentId === agentId) return v;
    }
    return null;
  }

  /**
   * Finds the best physical vehicle for an agent's trip:
   * 1. If the agent already owns a parked vehicle (e.g., parked right outside the office or cafe), reuse it.
   * 2. Otherwise find the closest unowned, un-ridden vehicle of preferredKind whose pickup detour is worthwhile.
   */
  findVehicleForAgent(
    agentId: string,
    preferredKind: VehicleKind,
    fromPos: Vec3Tuple,
    tripDist: number,
  ): ManagedVehicle | null {
    const owned = this.getOwnedVehicle(agentId);
    if (owned && (owned.riderId === null || owned.riderId === agentId)) {
      const distToOwned = Math.hypot(owned.pos.x - fromPos.x, owned.pos.z - fromPos.z);
      if (distToOwned <= Math.max(5.5, tripDist * 0.75)) {
        return owned;
      }
    }

    let best: ManagedVehicle | null = null;
    let bestDist = Infinity;
    for (const v of this.vehicles.values()) {
      if (v.kind !== preferredKind) continue;
      if (v.riderId !== null) continue;
      if (v.ownerAgentId !== null && v.ownerAgentId !== agentId) continue;
      const d = Math.hypot(v.pos.x - fromPos.x, v.pos.z - fromPos.z);
      // Only walk to pick up a vehicle if it saves effort or is nearby
      if (d + 2.2 < tripDist && d < bestDist) {
        best = v;
        bestDist = d;
      }
    }
    return best;
  }

  reserve(vehicleId: string, agentId: string): boolean {
    const v = this.vehicles.get(vehicleId);
    if (!v) return false;
    if (v.riderId !== null && v.riderId !== agentId) return false;
    if (v.ownerAgentId !== null && v.ownerAgentId !== agentId) return false;
    // Release any other parked vehicle previously owned by this agent so one agent never hoards two vehicles
    for (const other of this.vehicles.values()) {
      if (other.id !== vehicleId && other.ownerAgentId === agentId && other.riderId === null) {
        other.ownerAgentId = null;
      }
    }
    v.ownerAgentId = agentId;
    return true;
  }

  releaseReservation(vehicleId: string, agentId: string) {
    const v = this.vehicles.get(vehicleId);
    if (!v) return;
    if (v.riderId === null && v.ownerAgentId === agentId) {
      v.ownerAgentId = null;
    }
  }

  /** Dismounts an active rider cleanly without stranding riderId (e.g., on roster rebuild/dispose). */
  releaseRider(vehicleId: string, agentId: string) {
    const v = this.vehicles.get(vehicleId);
    if (!v || v.riderId !== agentId) return;
    v.riderId = null;
    if (v.zone === 'in_use') {
      v.zone = 'home';
      v.slotIndex = -1;
    }
  }

  mount(vehicleId: string, agentId: string): boolean {
    const v = this.vehicles.get(vehicleId);
    if (!v) return false;
    if (v.riderId !== null && v.riderId !== agentId) return false;
    if (v.ownerAgentId !== null && v.ownerAgentId !== agentId) return false;
    v.riderId = agentId;
    v.ownerAgentId = agentId;
    v.zone = 'in_use';
    v.slotIndex = -1;
    v.idleSec = 0;
    return true;
  }

  syncMounted(vehicleId: string, pos: Vec3Tuple, rotationY: number, dt: number, speed: number) {
    const v = this.vehicles.get(vehicleId);
    if (!v || v.zone !== 'in_use') return;
    v.pos = { x: pos.x, y: pos.y, z: pos.z };
    v.rotationY = rotationY;
    v.rig.group.position.set(pos.x, pos.y, pos.z);
    v.rig.group.rotation.y = rotationY;
    v.rig.spinWheels(dt, speed);
  }

  private pickFreeSlot(
    zone: Exclude<ParkingZone, 'in_use' | 'home'>,
    ignoreVehicleId?: string,
  ): { slotIndex: number; spec: ParkingSlotSpec } {
    const slots = PARKING_ZONES[zone];
    const used = new Set<number>();
    for (const v of this.vehicles.values()) {
      if (v.id === ignoreVehicleId) continue;
      if (v.zone === zone && v.slotIndex >= 0) used.add(v.slotIndex);
    }
    for (let i = 0; i < slots.length; i++) {
      if (!used.has(i)) return { slotIndex: i, spec: slots[i] };
    }
    // Offset overflow vehicle slightly beside slot 0 so it never stacks at identical coordinates
    const base = slots[0];
    return {
      slotIndex: slots.length,
      spec: { ...base, x: base.x + 0.72, z: base.z + 0.45 },
    };
  }

  getParkingTarget(
    zone: Exclude<ParkingZone, 'in_use'>,
    fallbackPos: Vec3Tuple,
    vehicleId?: string,
  ): Vec3Tuple {
    if (zone === 'home') {
      return { x: fallbackPos.x + 0.85, y: 0.02, z: fallbackPos.z };
    }
    const { spec } = this.pickFreeSlot(zone, vehicleId);
    return { x: spec.x, y: spec.y, z: spec.z };
  }

  park(
    vehicleId: string,
    zone: Exclude<ParkingZone, 'in_use'>,
    fallbackPos: Vec3Tuple,
    keepOwner: boolean,
  ) {
    const v = this.vehicles.get(vehicleId);
    if (!v) return;

    v.riderId = null;
    v.idleSec = 0;
    if (!keepOwner) {
      v.ownerAgentId = null;
    }

    if (zone === 'home') {
      v.zone = 'home';
      v.slotIndex = -1;
      const safe = clampOutOfWater({ x: fallbackPos.x + 0.85, y: 0.02, z: fallbackPos.z });
      v.pos = { x: safe.x, y: 0.02, z: safe.z };
      v.rotationY = Math.PI / 2;
    } else {
      const { slotIndex, spec } = this.pickFreeSlot(zone, v.id);
      v.zone = zone;
      v.slotIndex = slotIndex;
      v.pos = { x: spec.x, y: spec.y, z: spec.z };
      v.rotationY = spec.rotationY;
    }

    v.rig.group.position.set(v.pos.x, v.pos.y, v.pos.z);
    v.rig.group.rotation.y = v.rotationY;
  }

  releaseAgent(agentId: string, fallbackZone: Exclude<ParkingZone, 'in_use'>, fallbackPos: Vec3Tuple) {
    for (const v of this.vehicles.values()) {
      if (v.riderId === agentId) {
        this.park(v.id, fallbackZone, fallbackPos, false);
      } else if (v.ownerAgentId === agentId) {
        v.ownerAgentId = null;
      }
    }
  }

  /** Clears stale ownership/rider locks if a bot was removed from the village roster. */
  pruneUnknownOwners(validAgentIds: ReadonlySet<string>) {
    for (const v of this.vehicles.values()) {
      if (v.riderId !== null && !validAgentIds.has(v.riderId)) {
        v.riderId = null;
        v.ownerAgentId = null;
        if (v.zone === 'in_use') {
          this.park(v.id, 'dock', v.pos, false);
        }
      } else if (v.ownerAgentId !== null && !validAgentIds.has(v.ownerAgentId)) {
        v.ownerAgentId = null;
      }
    }
  }

  /**
   * Periodically returns long-idle, unowned vehicles left at homes/venues back to open Mobility Dock bays
   * so the shared fleet never strands permanently away from the dock.
   */
  rebalanceIdleVehicles(dt: number, idleThresholdSec = 45) {
    for (const v of this.vehicles.values()) {
      if (v.zone === 'dock' || v.zone === 'in_use' || v.riderId !== null || v.ownerAgentId !== null) {
        v.idleSec = 0;
        continue;
      }
      v.idleSec += dt;
      if (v.idleSec >= idleThresholdSec) {
        this.park(v.id, 'dock', v.pos, false);
      }
    }
  }

  serialize(): VehicleStorySnapshot[] {
    return Array.from(this.vehicles.values()).map((v) => ({
      id: v.id,
      zone: v.zone,
      slotIndex: v.slotIndex,
      pos: { x: v.pos.x, y: v.pos.y, z: v.pos.z },
      rotationY: v.rotationY,
      ownerAgentId: v.ownerAgentId,
    }));
  }

  hydrate(saved: VehicleStorySnapshot[] | undefined) {
    if (!Array.isArray(saved)) return;
    for (const item of saved) {
      const v = this.vehicles.get(item.id);
      if (!v) continue;
      if (
        !item.pos ||
        !Number.isFinite(item.pos.x) ||
        !Number.isFinite(item.pos.y) ||
        !Number.isFinite(item.pos.z)
      ) {
        continue;
      }
      // If a vehicle was mid-ride on reload, safely park it at its last spot (or dock)
      if (item.zone === 'in_use') {
        v.zone = 'home';
        v.slotIndex = -1;
        v.riderId = null;
        v.ownerAgentId = item.ownerAgentId ?? null;
        v.pos = { x: item.pos.x, y: Math.max(0.02, item.pos.y), z: item.pos.z };
        v.rotationY = Number.isFinite(item.rotationY) ? item.rotationY : 0;
      } else {
        v.zone = item.zone;
        v.slotIndex = Number.isInteger(item.slotIndex) ? item.slotIndex : -1;
        v.riderId = null;
        v.ownerAgentId = item.ownerAgentId ?? null;
        v.pos = { x: item.pos.x, y: item.pos.y, z: item.pos.z };
        v.rotationY = Number.isFinite(item.rotationY) ? item.rotationY : 0;
      }
      v.rig.group.position.set(v.pos.x, v.pos.y, v.pos.z);
      v.rig.group.rotation.y = v.rotationY;
    }
  }

  dispose() {
    for (const v of this.vehicles.values()) {
      v.rig.dispose();
    }
    this.vehicles.clear();
    this.group.clear();
  }
}

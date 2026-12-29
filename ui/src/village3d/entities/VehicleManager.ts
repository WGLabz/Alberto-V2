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
  | 'central_park'
  | 'memory_library'
  | 'art_gallery'
  | 'artisan_quarter'
  | 'rooftop_observatory'
  | 'cyber_gym'
  | 'zen_garden'
  | 'music_plaza'
  | 'river_pier'
  | 'tech_coffee_lab'
  | 'home'
  | 'in_use';

export interface ParkingSlotSpec {
  x: number;
  y: number;
  z: number;
  rotationY: number;
}

export const PARKING_ZONES: Record<Exclude<ParkingZone, 'in_use' | 'home'>, readonly ParkingSlotSpec[]> = {
  // Mobility Dock bays: Downtown (-2.5, 2.92, behind South Footpath) + Bot Heights Gate + Minion Valley Gate
  dock: [
    { x: -3.35, y: 0.08, z: 2.92, rotationY: 0 },
    { x: -2.75, y: 0.08, z: 2.92, rotationY: 0 },
    { x: -2.15, y: 0.08, z: 2.92, rotationY: 0 },
    { x: -1.65, y: 0.08, z: 2.92, rotationY: 0 },
    { x: 57.6, y: 0.06, z: 22.0, rotationY: Math.PI },
    { x: 58.3, y: 0.06, z: 22.0, rotationY: Math.PI },
    { x: -18.0, y: 0.06, z: 23.6, rotationY: Math.PI },
    { x: -18.7, y: 0.06, z: 23.6, rotationY: Math.PI },
  ],
  // East Outskirts Office Campus flanking bike/scooter racks (outer edge of North Footpath, clear of Office solid box)
  office: [
    { x: 20.5, y: 0.06, z: -2.68, rotationY: Math.PI },
    { x: 20.9, y: 0.06, z: -2.68, rotationY: Math.PI },
    { x: 28.2, y: 0.06, z: -2.68, rotationY: Math.PI },
    { x: 28.6, y: 0.06, z: -2.68, rotationY: Math.PI },
  ],
  // Bistro outer-footpath parking (clear of patio chairs & Lamp)
  bistro: [
    { x: 7.15, y: 0.02, z: 2.68, rotationY: Math.PI },
    { x: 7.55, y: 0.02, z: 2.68, rotationY: Math.PI },
    { x: 11.35, y: 0.02, z: 2.68, rotationY: Math.PI },
    { x: 11.75, y: 0.02, z: 2.68, rotationY: Math.PI },
  ],
  // Bakery outer-footpath parking (BAKERY_POS.x = 16.4, clear of Lamp at 18.7)
  bakery: [
    { x: 14.7, y: 0.02, z: 2.68, rotationY: Math.PI },
    { x: 15.15, y: 0.02, z: 2.68, rotationY: Math.PI },
    { x: 17.55, y: 0.02, z: 2.68, rotationY: Math.PI },
    { x: 17.95, y: 0.02, z: 2.68, rotationY: Math.PI },
  ],
  // Bookshop outer-footpath parking (BOOKSHOP_POS.x = -11.0)
  bookshop: [
    { x: -9.3, y: 0.02, z: 2.68, rotationY: Math.PI },
    { x: -9.75, y: 0.02, z: 2.68, rotationY: Math.PI },
    { x: -12.25, y: 0.02, z: 2.68, rotationY: Math.PI },
    { x: -12.7, y: 0.02, z: 2.68, rotationY: Math.PI },
  ],
  // Playground north footpath edge in West Outskirts (PLAYGROUND_POS.x = -20.2)
  playground: [
    { x: -21.75, y: 0.02, z: 3.85, rotationY: 0 },
    { x: -21.2, y: 0.02, z: 3.85, rotationY: 0 },
    { x: -19.2, y: 0.02, z: 3.85, rotationY: 0 },
    { x: -18.65, y: 0.02, z: 3.85, rotationY: 0 },
  ],
  // Central Park Reflecting Basin north-edge parking along South Park Lane (POOL_POS = 26.5, 16.0)
  pool: [
    { x: 24.8, y: 0.02, z: 10.1, rotationY: 0 },
    { x: 25.3, y: 0.02, z: 10.1, rotationY: 0 },
    { x: 27.7, y: 0.02, z: 10.1, rotationY: 0 },
    { x: 28.2, y: 0.02, z: 10.1, rotationY: 0 },
  ],
  // North-West Cinema flanking outer-footpath parking (clear of Cinema solid box, RB-0 & Lamp)
  cinema: [
    { x: -21.1, y: 0.02, z: -2.68, rotationY: 0 },
    { x: -20.7, y: 0.02, z: -2.68, rotationY: 0 },
    { x: -15.6, y: 0.02, z: -2.68, rotationY: 0 },
    { x: -15.2, y: 0.02, z: -2.68, rotationY: 0 },
  ],
  // North-West Cyber Night Market flanking outer-footpath parking (clear of stalls)
  night_market: [
    { x: -36.1, y: 0.02, z: -2.68, rotationY: 0 },
    { x: -35.7, y: 0.02, z: -2.68, rotationY: 0 },
    { x: -30.5, y: 0.02, z: -2.68, rotationY: 0 },
    { x: -30.1, y: 0.02, z: -2.68, rotationY: 0 },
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
  central_park: [
    { x: 16.0, y: 0.02, z: 9.8, rotationY: Math.PI },
    { x: 20.0, y: 0.02, z: 9.8, rotationY: Math.PI },
  ],
  memory_library: [
    { x: -89.2, y: 0.02, z: 2.68, rotationY: Math.PI },
    { x: -66.8, y: 0.02, z: 2.68, rotationY: Math.PI },
  ],
  art_gallery: [
    { x: -2.4, y: 0.02, z: -9.5, rotationY: 0 },
    { x: 0.1, y: 0.02, z: -9.5, rotationY: 0 },
  ],
  artisan_quarter: [
    { x: -56.2, y: 0.02, z: -2.68, rotationY: 0 },
    { x: -51.8, y: 0.02, z: -2.68, rotationY: 0 },
  ],
  tech_coffee_lab: [
    { x: -80.4, y: 0.02, z: -2.68, rotationY: 0 },
    { x: -75.6, y: 0.02, z: -2.68, rotationY: 0 },
  ],
  zen_garden: [
    { x: 121.8, y: 0.02, z: -5.4, rotationY: 0 },
    { x: 126.2, y: 0.02, z: -5.4, rotationY: 0 },
  ],
  rooftop_observatory: [
    { x: 143.2, y: 0.02, z: -5.4, rotationY: 0 },
    { x: 146.8, y: 0.02, z: -5.4, rotationY: 0 },
  ],
  cyber_gym: [
    { x: 134.8, y: 0.02, z: 2.68, rotationY: Math.PI },
    { x: 139.2, y: 0.02, z: 2.68, rotationY: Math.PI },
  ],
  music_plaza: [
    { x: 129.6, y: 0.02, z: 9.8, rotationY: Math.PI },
    { x: 134.4, y: 0.02, z: 9.8, rotationY: Math.PI },
  ],
  river_pier: [
    { x: 83.2, y: 0.02, z: 9.8, rotationY: Math.PI },
    { x: 86.4, y: 0.02, z: 9.8, rotationY: Math.PI },
  ],
};

const PARKED_KICKSTAND_LEAN = 0.12;

function lerpAngle(current: number, target: number, alpha: number): number {
  let diff = target - current;
  while (diff > Math.PI) diff -= Math.PI * 2;
  while (diff < -Math.PI) diff += Math.PI * 2;
  return current + diff * alpha;
}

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
  settling?: boolean;
  rebalancePhase?: 'out' | 'in' | null;
  rebalanceT?: number;
  pendingDockPos?: Vec3Tuple;
  pendingDockRotY?: number;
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
  private lastUpdateElapsed = -1;

  constructor() {
    this.group.name = 'village-vehicles';
    for (const spec of DEFAULT_FLEET) {
      const dockBay = PARKING_ZONES.dock[spec.dockSlot];
      const rig = createVehicleMesh(spec.kind, spec.colorHex);
      rig.group.position.set(dockBay.x, dockBay.y, dockBay.z);
      rig.group.rotation.y = dockBay.rotationY;
      rig.group.rotation.z = PARKED_KICKSTAND_LEAN;
      rig.setActive(false);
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
        settling: false,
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
    v.settling = false;
    v.rig.setActive(true);
    return true;
  }

  syncMounted(vehicleId: string, pos: Vec3Tuple, rotationY: number, dt: number, speed: number) {
    const v = this.vehicles.get(vehicleId);
    if (!v || v.zone !== 'in_use') return;
    v.pos = { x: pos.x, y: pos.y, z: pos.z };
    v.rotationY = rotationY;
    v.rig.group.position.set(pos.x, pos.y, pos.z);
    v.rig.group.rotation.y = rotationY;
    v.rig.group.rotation.z = 0;
    v.rig.spinWheels(dt, speed);
  }

  /** Smoothly eases recently-parked vehicles into their resting slot & kickstand lean. */
  update(dt: number, elapsed?: number) {
    if (elapsed !== undefined) {
      if (elapsed === this.lastUpdateElapsed) return;
      this.lastUpdateElapsed = elapsed;
    }
    const safeDt = Math.min(Math.max(dt, 0.001), 0.1);
    const blend = 1 - Math.exp(-9 * safeDt);
    for (const v of this.vehicles.values()) {
      if (v.zone === 'in_use') {
        if (v.rebalancePhase) {
          v.rebalancePhase = null;
          v.rig.group.scale.setScalar(1);
        }
        continue;
      }
      if (v.rebalancePhase === 'out' && v.pendingDockPos) {
        v.rebalanceT = Math.min(1, (v.rebalanceT ?? 0) + safeDt * 3.0);
        const s = Math.max(0.01, 1 - v.rebalanceT);
        v.rig.group.scale.setScalar(s);
        if (v.rebalanceT >= 1) {
          v.pos = { ...v.pendingDockPos };
          v.rotationY = v.pendingDockRotY ?? 0;
          v.rig.group.position.set(v.pos.x, v.pos.y, v.pos.z);
          v.rig.group.rotation.y = v.rotationY;
          v.rig.group.rotation.z = PARKED_KICKSTAND_LEAN;
          v.pendingDockPos = undefined;
          v.rebalancePhase = 'in';
          v.rebalanceT = 0;
        }
        continue;
      }
      if (v.rebalancePhase === 'in') {
        v.rebalanceT = Math.min(1, (v.rebalanceT ?? 0) + safeDt * 3.0);
        const easeOut = 1 - Math.pow(1 - v.rebalanceT, 3);
        v.rig.group.scale.setScalar(Math.max(0.01, easeOut));
        if (v.rebalanceT >= 1) {
          v.rig.group.scale.setScalar(1);
          v.rebalancePhase = null;
          v.rebalanceT = 0;
        }
        continue;
      }
      if (!v.settling) continue;
      const g = v.rig.group;
      g.position.x += (v.pos.x - g.position.x) * blend;
      g.position.y += (v.pos.y - g.position.y) * blend;
      g.position.z += (v.pos.z - g.position.z) * blend;
      g.rotation.y = lerpAngle(g.rotation.y, v.rotationY, blend);
      g.rotation.z += (PARKED_KICKSTAND_LEAN - g.rotation.z) * blend;

      const posDone =
        Math.abs(v.pos.x - g.position.x) < 0.008 &&
        Math.abs(v.pos.y - g.position.y) < 0.008 &&
        Math.abs(v.pos.z - g.position.z) < 0.008;
      const rotDone = Math.abs(PARKED_KICKSTAND_LEAN - g.rotation.z) < 0.005;
      if (posDone && rotDone) {
        g.position.set(v.pos.x, v.pos.y, v.pos.z);
        g.rotation.y = v.rotationY;
        g.rotation.z = PARKED_KICKSTAND_LEAN;
        v.settling = false;
      }
    }
  }

  private reservedParkSlots = new Map<string, { zone: string; slotIndex: number }>();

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
    for (const [vid, res] of this.reservedParkSlots.entries()) {
      if (vid === ignoreVehicleId) continue;
      if (res.zone === zone && res.slotIndex >= 0) used.add(res.slotIndex);
    }
    for (let i = 0; i < slots.length; i++) {
      if (!used.has(i)) return { slotIndex: i, spec: slots[i] };
    }
    // Distribute overflow vehicles in a neat grid beside slot 0 so they never stack identically
    let overflowIdx = 0;
    while (used.has(slots.length + overflowIdx)) overflowIdx++;
    const base = slots[0];
    const col = (overflowIdx % 3) + 1;
    const row = Math.floor(overflowIdx / 3) + 1;
    return {
      slotIndex: slots.length + overflowIdx,
      spec: { ...base, x: base.x + 0.72 * col, z: base.z + 0.45 * row },
    };
  }

  getParkingTarget(
    zone: Exclude<ParkingZone, 'in_use'>,
    fallbackPos: Vec3Tuple,
    vehicleId?: string,
  ): Vec3Tuple {
    if (zone === 'home') {
      if (vehicleId) this.reservedParkSlots.delete(vehicleId);
      return { x: fallbackPos.x + 0.85, y: 0.02, z: fallbackPos.z };
    }
    const { slotIndex, spec } = this.pickFreeSlot(zone, vehicleId);
    if (vehicleId) {
      this.reservedParkSlots.set(vehicleId, { zone, slotIndex });
    }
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
    this.reservedParkSlots.delete(vehicleId);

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

    v.rig.setActive(false);
    const visualDist = Math.hypot(
      v.rig.group.position.x - v.pos.x,
      v.rig.group.position.z - v.pos.z,
    );
    if (visualDist <= 4.0) {
      // Smoothly ease into resting slot & kickstand lean instead of a harsh snap
      v.settling = true;
    } else {
      v.settling = false;
      v.rig.group.position.set(v.pos.x, v.pos.y, v.pos.z);
      v.rig.group.rotation.y = v.rotationY;
      v.rig.group.rotation.z = PARKED_KICKSTAND_LEAN;
    }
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
      if (v.idleSec >= idleThresholdSec && !v.rebalancePhase) {
        const { slotIndex, spec } = this.pickFreeSlot('dock', v.id);
        v.zone = 'dock';
        v.slotIndex = slotIndex;
        v.idleSec = 0;
        v.settling = false;
        const dist = Math.hypot(v.rig.group.position.x - spec.x, v.rig.group.position.z - spec.z);
        if (dist <= 4.0) {
          v.pos = { x: spec.x, y: spec.y, z: spec.z };
          v.rotationY = spec.rotationY;
          v.settling = true;
        } else {
          // Graceful shrink-out -> relocate -> ease-in at Mobility Dock bay
          v.pendingDockPos = { x: spec.x, y: spec.y, z: spec.z };
          v.pendingDockRotY = spec.rotationY;
          v.rebalancePhase = 'out';
          v.rebalanceT = 0;
        }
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
      v.settling = false;
      v.rig.setActive(false);
      v.rig.group.position.set(v.pos.x, v.pos.y, v.pos.z);
      v.rig.group.rotation.y = v.rotationY;
      v.rig.group.rotation.z = PARKED_KICKSTAND_LEAN;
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

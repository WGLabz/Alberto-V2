import type { VillageAgent } from '@/composables/useVillageWs';
import type { AgentKind, BuildingSlot, HelperSummary, Vec3Tuple } from '../types';

// Linear Boulevard coordinates: Main Avenue runs East-West along z = 0
export const BOULEVARD_Z = 0;
export const OFFICE_CENTER: Vec3Tuple = { x: 0, y: 0, z: -3.4 };
export const OFFICE_DOOR_POS: Vec3Tuple = { x: 0, y: 0, z: -0.9 };
export const NORTH_PROMENADE_Z = -6.2;
export const OFFICE_WEST_WALK_X = -3.8;
export const OFFICE_EAST_WALK_X = 3.8;
export const PLAYGROUND_PATH_X = -0.65;

export interface WorldObstacleBox {
  id: string;
  minX: number;
  maxX: number;
  minZ: number;
  maxZ: number;
}

// Solid water basins + safety wire fence clearance zones (characters must NEVER walk over water!)
export const WATER_OBSTACLES: ReadonlyArray<WorldObstacleBox> = [
  { id: 'duck-pool', minX: 0.05, maxX: 3.75, minZ: 3.65, maxZ: 6.55 },
  { id: 'plaza-fountain', minX: -6.9, maxX: -4.3, minZ: -4.7, maxZ: -2.1 },
];

export function isInWaterObstacle(p: Pick<Vec3Tuple, 'x' | 'z'>): boolean {
  for (const box of WATER_OBSTACLES) {
    if (p.x >= box.minX && p.x <= box.maxX && p.z >= box.minZ && p.z <= box.maxZ) {
      return true;
    }
  }
  return false;
}

/** Exact 2D slab-method segment vs AABB check for water collision verification. */
export function segmentHitsWater(
  a: Pick<Vec3Tuple, 'x' | 'z'>,
  b: Pick<Vec3Tuple, 'x' | 'z'>,
): boolean {
  const dx = b.x - a.x;
  const dz = b.z - a.z;
  for (const box of WATER_OBSTACLES) {
    let tMin = 0;
    let tMax = 1;
    if (Math.abs(dx) < 1e-6) {
      if (a.x < box.minX || a.x > box.maxX) continue;
    } else {
      let t1 = (box.minX - a.x) / dx;
      let t2 = (box.maxX - a.x) / dx;
      if (t1 > t2) [t1, t2] = [t2, t1];
      tMin = Math.max(tMin, t1);
      tMax = Math.min(tMax, t2);
      if (tMin > tMax) continue;
    }
    if (Math.abs(dz) < 1e-6) {
      if (a.z < box.minZ || a.z > box.maxZ) continue;
    } else {
      let t1 = (box.minZ - a.z) / dz;
      let t2 = (box.maxZ - a.z) / dz;
      if (t1 > t2) [t1, t2] = [t2, t1];
      tMin = Math.max(tMin, t1);
      tMax = Math.min(tMax, t2);
      if (tMin > tMax) continue;
    }
    if (tMin <= tMax && tMax >= 0 && tMin <= 1) return true;
  }
  return false;
}

/** Hard physics guard: pushes any coordinate cleanly outside water/fence boundaries. */
export function clampOutOfWater(p: Vec3Tuple): Vec3Tuple {
  let { x, y, z } = p;
  for (const box of WATER_OBSTACLES) {
    if (x >= box.minX && x <= box.maxX && z >= box.minZ && z <= box.maxZ) {
      const dLeft = Math.abs(x - box.minX);
      const dRight = Math.abs(box.maxX - x);
      const dTop = Math.abs(z - box.minZ);
      const dBottom = Math.abs(box.maxZ - z);
      const m = Math.min(dLeft, dRight, dTop, dBottom);
      if (m === dLeft) x = box.minX - 0.08;
      else if (m === dRight) x = box.maxX + 0.08;
      else if (m === dTop) z = box.minZ - 0.08;
      else z = box.maxZ + 0.08;
    }
  }
  return { x, y, z };
}

export function isInsideOffice(p: Pick<Vec3Tuple, 'x' | 'z'>): boolean {
  return Math.abs(p.x) <= 2.75 && p.z <= -1.4 && p.z >= -5.4;
}

export function isInsideBistro(p: Pick<Vec3Tuple, 'x' | 'z'>): boolean {
  return p.x >= 8.95 && p.x <= 12.65 && p.z >= 3.1 && p.z <= 5.75;
}

export function isInsidePlayground(p: Pick<Vec3Tuple, 'x' | 'z'>): boolean {
  return p.x >= -3.5 && p.x <= 1.2 && p.z >= 6.3 && p.z <= 9.6;
}

/**
 * Computes a boundary-respecting, road-following waypoint path between any two points
 * in the 3D Village. Guarantees characters:
 * - Enter/exit Central Office HQ strictly through OFFICE_DOOR_POS (never through glass walls)
 * - Route around Central Office via the paved North/West/East Perimeter Walkways
 * - Enter/exit Village Bistro strictly through its front doorway (10.8, 2.95)
 * - Travel East-West along Main Boulevard instead of cutting diagonally across grass.
 */
export function buildRoadRoute(
  from: Vec3Tuple,
  to: Vec3Tuple,
  laneZ = BOULEVARD_Z,
): Vec3Tuple[] {
  const raw: Vec3Tuple[] = [];
  const push = (x: number, y: number, z: number) => {
    const prev = raw.length > 0 ? raw[raw.length - 1] : from;
    if (Math.hypot(x - prev.x, y - prev.y, z - prev.z) > 0.15) {
      raw.push({ x, y, z });
    }
  };

  let cur: Vec3Tuple = { ...from };
  const fromInOffice = isInsideOffice(from);
  const toInOffice = isInsideOffice(to);
  const fromInBistro = isInsideBistro(from);
  const toInBistro = isInsideBistro(to);
  const fromInPlayground = isInsidePlayground(from);
  const toInPlayground = isInsidePlayground(to);

  // Fast path: staying inside the same interior
  if ((fromInOffice && toInOffice) || (fromInBistro && toInBistro) || (fromInPlayground && toInPlayground)) {
    push(to.x, to.y, to.z);
    return raw;
  }

  // 1. Exit interior through its real doorway
  if (fromInOffice) {
    push(OFFICE_DOOR_POS.x, 0, OFFICE_DOOR_POS.z);
    cur = { ...OFFICE_DOOR_POS };
  } else if (fromInBistro) {
    push(10.8, 0, 2.95);
    cur = { x: 10.8, y: 0, z: 2.95 };
  } else if (fromInPlayground) {
    push(PLAYGROUND_PATH_X, 0, 6.2);
    cur = { x: PLAYGROUND_PATH_X, y: 0, z: 6.2 };
  }

  const fromNorth = cur.z <= -5.5;
  const toNorth = to.z <= -5.5;

  // 2. Both north of Office -> stay on North Promenade / Royal Avenue
  if (fromNorth && toNorth) {
    if (Math.abs(cur.x - to.x) > 0.4) {
      push(cur.x, 0, NORTH_PROMENADE_Z);
      push(to.x, 0, NORTH_PROMENADE_Z);
    }
    push(to.x, to.y, to.z);
    return raw;
  }

  // 3. Determine paved Boulevard entry X for destination
  const destAccessX = toInOffice
    ? OFFICE_DOOR_POS.x
    : toInBistro
      ? 10.8
      : toInPlayground
        ? PLAYGROUND_PATH_X
        : to.x;

  // 4. Leaving North of Office -> wrap cleanly around West or East Office Perimeter Walkway
  if (fromNorth) {
    const walkX = destAccessX < 0 ? OFFICE_WEST_WALK_X : OFFICE_EAST_WALK_X;
    push(cur.x, 0, NORTH_PROMENADE_Z);
    push(walkX, 0, NORTH_PROMENADE_Z);
    push(walkX, 0, laneZ);
    cur = { x: walkX, y: 0, z: laneZ };
  } else {
    // Same-side very short move on the Boulevard or right outside the Office door
    const bothNearBoulevard = Math.abs(cur.z - laneZ) <= 1.3 && Math.abs(to.z - laneZ) <= 1.3;
    const sameFootpath = Math.abs(cur.x - destAccessX) <= 0.65 && Math.sign(cur.z) === Math.sign(to.z);
    if (!bothNearBoulevard && !sameFootpath) {
      push(cur.x, 0, laneZ);
      cur = { x: cur.x, y: 0, z: laneZ };
    }
  }

  // 5. Heading North of Office -> wrap cleanly around West or East Office Perimeter Walkway
  if (toNorth) {
    const walkX = cur.x < 0 ? OFFICE_WEST_WALK_X : OFFICE_EAST_WALK_X;
    push(walkX, 0, laneZ);
    push(walkX, 0, NORTH_PROMENADE_Z);
    push(to.x, 0, NORTH_PROMENADE_Z);
    push(to.x, to.y, to.z);
    return raw;
  }

  // 6. Travel East-West along Main Boulevard to destination's paved footpath
  if (Math.abs(cur.x - destAccessX) > 0.35) {
    push(destAccessX, 0, laneZ);
  }

  // 7. Enter destination through its doorway / footpath
  if (toInOffice) {
    push(OFFICE_DOOR_POS.x, 0, OFFICE_DOOR_POS.z);
  } else if (toInBistro) {
    push(10.8, 0, 2.95);
  } else if (toInPlayground) {
    push(PLAYGROUND_PATH_X, 0, 6.2);
  }

  push(to.x, to.y, to.z);
  return raw;
}

export function classifyAgentKind(agent: Pick<VillageAgent, 'id' | 'role' | 'category'>): AgentKind {
  if (agent.id === 'master' || agent.role === 'master') return 'master';
  if (agent.category === 'minion') return 'minion';
  if (agent.id.includes('browser') || agent.category === 'browser') return 'browser';
  if (agent.id.includes('memory') || agent.category === 'memory') return 'memory';
  return 'bot';
}

// Desk positions inside the glass Central Office HQ (relative to world coordinates)
const OFFICE_DESK_SLOTS: Vec3Tuple[] = [
  { x: 0, y: 0.28, z: OFFICE_CENTER.z - 0.75 },
  { x: -1.55, y: 0.28, z: OFFICE_CENTER.z - 0.6 },
  { x: 1.55, y: 0.28, z: OFFICE_CENTER.z - 0.6 },
  { x: -1.55, y: 0.28, z: OFFICE_CENTER.z + 0.65 },
  { x: 1.55, y: 0.28, z: OFFICE_CENTER.z + 0.65 },
  { x: -0.65, y: 0.28, z: OFFICE_CENTER.z + 0.85 },
  { x: 0.65, y: 0.28, z: OFFICE_CENTER.z + 0.85 },
  { x: -2.2, y: 0.28, z: OFFICE_CENTER.z + 0.05 },
  { x: 2.2, y: 0.28, z: OFFICE_CENTER.z + 0.05 },
];

export interface VillageLayoutResult {
  agentSlots: Map<string, BuildingSlot>;
  workshopSlot: BuildingSlot;
  halfWidthX: number;
}

export function computeVillageLayout(
  agents: VillageAgent[],
  _helpers: HelperSummary[] = [],
): VillageLayoutResult {
  const agentSlots = new Map<string, BuildingSlot>();

  const master =
    agents.find((a) => a.id === 'master' || a.role === 'master') ?? null;
  const bots = agents.filter(
    (a) => a.id !== 'master' && a.role !== 'master' && a.category !== 'minion',
  );
  const minions = agents.filter((a) => a.category === 'minion');

  let maxAbsX = 12;

  // 1. Master Manor — Grand North Estate overlooking Central Office
  if (master) {
    const homePos: Vec3Tuple = { x: 0, y: 0, z: -10.8 };
    agentSlots.set(master.id, {
      id: master.id,
      kind: 'master',
      homePos,
      porchPos: { x: 0, y: 0, z: -8.3 },
      facingAngle: 0, // Facing South toward Office & Boulevard
      officeDeskPos: OFFICE_DESK_SLOTS[0],
    });
  }

  // 2. Bots — Linear North Boulevard Row expanding symmetrically East & West
  bots.forEach((bot, idx) => {
    const side = idx % 2 === 0 ? -1 : 1; // Alternate West / East
    const tier = Math.floor(idx / 2);
    const x = side * (8.6 + tier * 3.5);
    maxAbsX = Math.max(maxAbsX, Math.abs(x));
    const homePos: Vec3Tuple = { x, y: 0, z: -3.6 };
    agentSlots.set(bot.id, {
      id: bot.id,
      kind: classifyAgentKind(bot),
      homePos,
      porchPos: { x, y: 0, z: -1.65 },
      facingAngle: 0, // Facing South onto Boulevard
      officeDeskPos: OFFICE_DESK_SLOTS[1 + (idx % (OFFICE_DESK_SLOTS.length - 1))],
    });
  });

  // 3. Minions — Linear South-West Row expanding cleanly West along Boulevard
  minions.forEach((mn, idx) => {
    const x = -4.0 - idx * 2.65;
    maxAbsX = Math.max(maxAbsX, Math.abs(x));
    const homePos: Vec3Tuple = { x, y: 0, z: 4.3 };
    agentSlots.set(mn.id, {
      id: mn.id,
      kind: 'minion',
      homePos,
      porchPos: { x, y: 0, z: 2.95 },
      facingAngle: Math.PI, // Facing North onto Boulevard
      officeDeskPos: OFFICE_DESK_SLOTS[1 + ((bots.length + idx) % (OFFICE_DESK_SLOTS.length - 1))],
    });
  });

  // 4. Shared Tool Shed Workshop — South-East Boulevard flagship plot (frees rest of SE for future buildings)
  const workshopSlot: BuildingSlot = {
    id: 'workshop',
    kind: 'helper',
    homePos: { x: 5.6, y: 0, z: 4.35 },
    porchPos: { x: 5.6, y: 0, z: 2.75 },
    facingAngle: Math.PI, // Facing North onto Main Boulevard
    officeDeskPos: OFFICE_DOOR_POS,
  };

  const halfWidthX = Math.max(17, Math.ceil(maxAbsX + 5.5));
  return { agentSlots, workshopSlot, halfWidthX };
}

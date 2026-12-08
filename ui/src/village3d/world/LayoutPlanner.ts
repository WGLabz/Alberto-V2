import type { VillageAgent } from '@/composables/useVillageWs';
import type { AgentKind, BuildingSlot, HelperSummary, Vec3Tuple } from '../types';

// Linear Boulevard coordinates: Main Avenue runs East-West along z = 0
export const BOULEVARD_Z = 0;
export const UPTOWN_AVE_Z = -8.2;
export const SOUTH_PARK_LANE_Z = 8.6;
export const WEST_CROSS_ST_X = -14.2;
export const EAST_CROSS_ST_X = 13.2;
export const OFFICE_CENTER: Vec3Tuple = { x: 24.5, y: 0, z: -4.4 };
export const OFFICE_DOOR_POS: Vec3Tuple = { x: 24.5, y: 0, z: -1.65 };
export const NORTH_PROMENADE_Z = -6.2;
export const OFFICE_WEST_WALK_X = -3.8;
export const OFFICE_EAST_WALK_X = 3.8;
export const PLAYGROUND_PATH_X = -20.2;
export const PLAYGROUND_ENTRANCE_Z = 3.95;

export interface WorldObstacleBox {
  id: string;
  minX: number;
  maxX: number;
  minZ: number;
  maxZ: number;
}

// Solid water basins + safety wire fence clearance zones (characters must NEVER walk over water!)
export const WATER_OBSTACLES: ReadonlyArray<WorldObstacleBox> = [
  // Countryside Pool in East Outskirts (outside city core, past Bakery)
  { id: 'duck-pool', minX: 19.35, maxX: 23.05, minZ: 3.75, maxZ: 6.65 },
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
  return (
    Math.abs(p.x - OFFICE_CENTER.x) <= 2.95 &&
    p.z <= OFFICE_CENTER.z + 2.2 &&
    p.z >= OFFICE_CENTER.z - 2.2
  );
}

export function isInsideBistro(p: Pick<Vec3Tuple, 'x' | 'z'>): boolean {
  return p.x >= 7.55 && p.x <= 11.25 && p.z >= 3.1 && p.z <= 5.75;
}

export const MINION_GATE_X = -2.0;
export const MINION_AVE_Z = 14.5;
export const MINION_AVE2_Z = 21.0;

function minionAveZFor(z: number): number {
  return z >= 18.0 ? MINION_AVE2_Z : MINION_AVE_Z;
}

export function isInsidePlayground(p: Pick<Vec3Tuple, 'x' | 'z'>): boolean {
  return p.x >= -22.7 && p.x <= -17.7 && p.z >= 4.05 && p.z <= 7.4;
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
    // Step cleanly around indoor tables to the doorway aisle before exiting
    if (Math.abs(from.x - 9.4) > 0.7 && from.z > 3.65) {
      push(from.x, 0.14, 3.52);
    }
    push(9.4, 0.14, 3.52);
    push(9.4, 0, 2.95);
    cur = { x: 9.4, y: 0, z: 2.95 };
  } else if (fromInPlayground) {
    push(PLAYGROUND_PATH_X, 0, PLAYGROUND_ENTRANCE_Z);
    cur = { x: PLAYGROUND_PATH_X, y: 0, z: PLAYGROUND_ENTRANCE_Z };
  }

  const fromNorth = cur.z <= -6.8;
  const toNorth = to.z <= -6.8;
  const fromSouthTownship = cur.z >= 9.6;
  const toSouthTownship = to.z >= 9.6;

  // 2. Both inside South Minion Township -> travel along Avenue 1 / Avenue 2 & Central N-S Spine
  if (fromSouthTownship && toSouthTownship) {
    const startAve = minionAveZFor(cur.z);
    const endAve = minionAveZFor(to.z);
    if (startAve === endAve) {
      if (Math.abs(cur.x - to.x) > 0.4) {
        push(cur.x, 0, startAve);
        push(to.x, 0, startAve);
      }
    } else {
      push(cur.x, 0, startAve);
      push(MINION_GATE_X, 0, startAve);
      push(MINION_GATE_X, 0, endAve);
      push(to.x, 0, endAve);
    }
    push(to.x, to.y, to.z);
    return raw;
  }

  // 2b. Leaving South Minion Township -> exit via local Avenue -> Central Spine -> Township Gate -> South Park Lane -> Cross Street -> Boulevard
  if (fromSouthTownship) {
    const startAve = minionAveZFor(cur.z);
    push(cur.x, 0, startAve);
    push(MINION_GATE_X, 0, startAve);
    push(MINION_GATE_X, 0, SOUTH_PARK_LANE_Z);
    const crossX = to.x >= 0 ? EAST_CROSS_ST_X : WEST_CROSS_ST_X;
    push(crossX, 0, SOUTH_PARK_LANE_Z);
    push(crossX, 0, laneZ);
    cur = { x: crossX, y: 0, z: laneZ };
  }

  // 2c. Both on Uptown Avenue -> stay on Uptown Avenue
  if (fromNorth && toNorth) {
    if (Math.abs(cur.x - to.x) > 0.4) {
      push(cur.x, 0, UPTOWN_AVE_Z);
      push(to.x, 0, UPTOWN_AVE_Z);
    }
    push(to.x, to.y, to.z);
    return raw;
  }

  // 3. Determine paved Boulevard entry X for destination
  const destAccessX = toInOffice
    ? OFFICE_DOOR_POS.x
    : toInBistro
      ? 9.4
      : toInPlayground
        ? PLAYGROUND_PATH_X
        : to.x;

  // 4. Leaving Uptown Avenue -> take nearest North-South Cross Street or Office Perimeter Walkway to Boulevard
  if (fromNorth) {
    const walkX =
      cur.x >= 7.0
        ? EAST_CROSS_ST_X
        : cur.x <= -7.0
          ? WEST_CROSS_ST_X
          : destAccessX < 0
            ? OFFICE_WEST_WALK_X
            : OFFICE_EAST_WALK_X;
    push(cur.x, 0, UPTOWN_AVE_Z);
    push(walkX, 0, UPTOWN_AVE_Z);
    push(walkX, 0, laneZ);
    cur = { x: walkX, y: 0, z: laneZ };
  } else {
    const bothNearBoulevard = Math.abs(cur.z - laneZ) <= 1.3 && Math.abs(to.z - laneZ) <= 1.3;
    const sameFootpath = Math.abs(cur.x - destAccessX) <= 0.65 && Math.sign(cur.z) === Math.sign(to.z);
    if (!bothNearBoulevard && !sameFootpath) {
      push(cur.x, 0, laneZ);
      cur = { x: cur.x, y: 0, z: laneZ };
    }
  }

  // 5. Heading to Uptown Avenue -> take nearest Cross Street or Office Perimeter Walkway
  if (toNorth) {
    const walkX =
      to.x >= 7.0
        ? EAST_CROSS_ST_X
        : to.x <= -7.0
          ? WEST_CROSS_ST_X
          : cur.x < 0
            ? OFFICE_WEST_WALK_X
            : OFFICE_EAST_WALK_X;
    push(walkX, 0, laneZ);
    push(walkX, 0, UPTOWN_AVE_Z);
    push(to.x, 0, UPTOWN_AVE_Z);
    push(to.x, to.y, to.z);
    return raw;
  }

  // 5b. Heading into South Minion Township -> Cross Street -> South Park Lane -> Township Gate -> Spine -> local Avenue
  if (toSouthTownship) {
    const endAve = minionAveZFor(to.z);
    const crossX = cur.x >= 0 ? EAST_CROSS_ST_X : WEST_CROSS_ST_X;
    push(crossX, 0, laneZ);
    push(crossX, 0, SOUTH_PARK_LANE_Z);
    push(MINION_GATE_X, 0, SOUTH_PARK_LANE_Z);
    push(MINION_GATE_X, 0, endAve);
    push(to.x, 0, endAve);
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
    push(9.4, 0, 2.95);
    push(9.4, 0.14, 3.52);
    if (Math.abs(to.x - 9.4) > 0.7 && to.z > 3.65) {
      push(to.x, 0.14, 3.52);
    }
  } else if (toInPlayground) {
    push(PLAYGROUND_PATH_X, 0, PLAYGROUND_ENTRANCE_Z);
  }

  push(to.x, to.y, to.z);
  return raw;
}

export function classifyAgentKind(agent: Pick<VillageAgent, 'id' | 'role' | 'category'>): AgentKind {
  if (agent.id === 'master' || agent.role === 'master') return 'master';
  if (agent.category === 'minion' || agent.role === 'minion' || agent.id.includes('minion')) return 'minion';
  if (agent.id.includes('browser') || agent.category === 'browser') return 'browser';
  if (agent.id.includes('memory') || agent.category === 'memory') return 'memory';
  return 'bot';
}

// Desk positions inside the glass Office Campus HQ (relative to OFFICE_CENTER)
const OFFICE_DESK_SLOTS: Vec3Tuple[] = [
  { x: OFFICE_CENTER.x + 0, y: 0.28, z: OFFICE_CENTER.z - 0.75 },
  { x: OFFICE_CENTER.x - 1.55, y: 0.28, z: OFFICE_CENTER.z - 0.6 },
  { x: OFFICE_CENTER.x + 1.55, y: 0.28, z: OFFICE_CENTER.z - 0.6 },
  { x: OFFICE_CENTER.x - 1.55, y: 0.28, z: OFFICE_CENTER.z + 0.65 },
  { x: OFFICE_CENTER.x + 1.55, y: 0.28, z: OFFICE_CENTER.z + 0.65 },
  { x: OFFICE_CENTER.x - 0.65, y: 0.28, z: OFFICE_CENTER.z + 0.85 },
  { x: OFFICE_CENTER.x + 0.65, y: 0.28, z: OFFICE_CENTER.z + 0.85 },
  { x: OFFICE_CENTER.x - 2.2, y: 0.28, z: OFFICE_CENTER.z + 0.05 },
  { x: OFFICE_CENTER.x + 2.2, y: 0.28, z: OFFICE_CENTER.z + 0.05 },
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
  const isMinionAgent = (a: VillageAgent) =>
    a.category === 'minion' || a.role === 'minion' || a.id.includes('minion');
  const bots = agents.filter(
    (a) => a.id !== 'master' && a.role !== 'master' && !isMinionAgent(a),
  );
  const minions = agents.filter(isMinionAgent);

  let maxAbsX = 12;

  // 1. Master Manor — Prestigious North-East Uptown Avenue Estate (NOT behind the Office!)
  if (master) {
    const homePos: Vec3Tuple = { x: 10.2, y: 0, z: -12.2 };
    agentSlots.set(master.id, {
      id: master.id,
      kind: 'master',
      homePos,
      porchPos: { x: 10.2, y: 0, z: -9.8 },
      facingAngle: 0, // Facing South onto Uptown Avenue
      officeDeskPos: OFFICE_DESK_SLOTS[0],
    });
  }

  // 2. Bots — First pair on Main Boulevard North Row (x = ±8.6), next 5 along Uptown Ave,
  // additional bots expand cleanly outward East/West along Uptown Ave (zero collisions with civic buildings!)
  const uptownBotXs = [-9.5, -5.5, 4.5, -13.5, 16.5];
  bots.forEach((bot, idx) => {
    let x: number;
    let homeZ: number;
    let porchZ: number;
    if (idx < 2) {
      x = idx === 0 ? -8.6 : 8.6;
      homeZ = -3.6;
      porchZ = -1.65;
    } else if (idx - 2 < uptownBotXs.length) {
      x = uptownBotXs[idx - 2];
      homeZ = -11.6;
      porchZ = -9.6;
    } else {
      const extra = idx - 2 - uptownBotXs.length;
      const side = extra % 2 === 0 ? 1 : -1;
      const step = Math.floor(extra / 2);
      x = side * (25.6 + step * 3.2);
      homeZ = -11.6;
      porchZ = -9.6;
    }
    maxAbsX = Math.max(maxAbsX, Math.abs(x));
    const homePos: Vec3Tuple = { x, y: 0, z: homeZ };
    agentSlots.set(bot.id, {
      id: bot.id,
      kind: classifyAgentKind(bot),
      homePos,
      porchPos: { x, y: 0, z: porchZ },
      facingAngle: 0, // Facing South onto Boulevard or Uptown Avenue
      officeDeskPos: OFFICE_DESK_SLOTS[1 + (idx % (OFFICE_DESK_SLOTS.length - 1))],
    });
  });

  // 3. Minions — Expanded 28x15 Minion Township District South of South Park Lane (x ∈ [-16.0, +12.0], z ∈ [10.0, 25.0])
  // 4 clean rows across 2 parallel avenues (z = 14.5 & z = 21.0), 6 columns per row = 24 plots before expanding further South!
  const minionColXs = [-5.4, 1.4, -8.8, 4.8, -12.2, 8.2];
  const minionRows: ReadonlyArray<{ homeZ: number; porchZ: number; facing: number }> = [
    { homeZ: 11.8, porchZ: 13.2, facing: 0 },
    { homeZ: 17.2, porchZ: 15.8, facing: Math.PI },
    { homeZ: 18.8, porchZ: 20.1, facing: 0 },
    { homeZ: 23.4, porchZ: 22.0, facing: Math.PI },
  ];
  minions.forEach((mn, idx) => {
    const perBlock = minionColXs.length * minionRows.length;
    const block = Math.floor(idx / perBlock);
    const inBlock = idx % perBlock;
    const rowIdx = inBlock % minionRows.length;
    const colIdx = Math.floor(inBlock / minionRows.length);
    const x = minionColXs[colIdx];
    const row = minionRows[rowIdx];
    const extraZ = block * 13.5;
    maxAbsX = Math.max(maxAbsX, Math.abs(x));
    const homePos: Vec3Tuple = { x, y: 0, z: row.homeZ + extraZ };
    agentSlots.set(mn.id, {
      id: mn.id,
      kind: 'minion',
      homePos,
      porchPos: { x, y: 0, z: row.porchZ + extraZ },
      facingAngle: row.facing,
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

  const halfWidthX = Math.max(28, Math.ceil(maxAbsX + 12));
  return { agentSlots, workshopSlot, halfWidthX };
}

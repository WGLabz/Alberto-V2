import type { VillageAgent } from '@/composables/useVillageWs';
import type { AgentKind, BuildingSlot, HelperSummary, Vec3Tuple } from '../types';

// Linear Boulevard coordinates: Main Avenue runs East-West along z = 0
export const BOULEVARD_Z = 0;
export const NORTH_FOOTPATH_Z = -2.12;
export const SOUTH_FOOTPATH_Z = 2.12;
export const UPTOWN_AVE_Z = -8.2;
export const SOUTH_PARK_LANE_Z = 8.6;
export const WEST_CROSS_ST_X = -14.2;
export const EAST_CROSS_ST_X = 13.2;
export const FAR_EAST_CROSS_ST_X = 56.0;
export const EAST_BANK_AVE_X = 98.0;
export const EAST_LEISURE_CROSS_X = 146.0;
export const NE_PARKLAND_AVE_Z = -4.2;
export const NE_WEST_SPUR_X = 112.0;
export const NE_EAST_SPUR_X = 158.0;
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

// Solid water basins + river channels (leaving all 4 bridge decks passable!)
export const WATER_OBSTACLES: ReadonlyArray<WorldObstacleBox> = [
  // Civic Reflecting Basin in Central Park East Lawn (moved off Main Boulevard)
  { id: 'duck-pool', minX: 24.65, maxX: 28.35, minZ: 14.55, maxZ: 17.45 },
  { id: 'plaza-fountain', minX: -7.4, maxX: -4.8, minZ: -5.4, maxZ: -2.8 },
  { id: 'central-fountain', minX: -1.75, maxX: 1.75, minZ: -6.05, maxZ: -2.55 },
  // Botanical Zen Garden Koi Pond (NE Parkland)
  { id: 'zen-koi-pond', minX: 125.2, maxX: 128.4, minZ: -12.4, maxZ: -9.0 },
  // City Zoo Flamingo Lagoon
  { id: 'zoo-lagoon', minX: 20.6, maxX: 26.4, minZ: 35.2, maxZ: 41.0 },
  // Winding East River segments (bridge decks at z=0, z=8.6, z=26.5 stay passable)
  { id: 'river-east-north', minX: 72.5, maxX: 83.0, minZ: -120.0, maxZ: -1.9 },
  { id: 'river-east-mid1', minX: 72.5, maxX: 81.5, minZ: 1.9, maxZ: 6.7 },
  { id: 'river-east-mid2', minX: 71.5, maxX: 80.5, minZ: 10.5, maxZ: 24.6 },
  { id: 'river-east-south', minX: 67.0, maxX: 81.5, minZ: 28.4, maxZ: 48.0 },
  // South Valley River segments (Zoo South Bridge at x=18 stays passable)
  { id: 'river-south-west', minX: -140.0, maxX: 15.8, minZ: 47.0, maxZ: 58.0 },
  { id: 'river-south-east', minX: 20.2, maxX: 76.0, minZ: 47.0, maxZ: 58.0 },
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
  for (const box of WATER_OBSTACLES) {
    if (segmentHitsBox(a, b, box)) return true;
  }
  return false;
}

/** Hard physics guard: pushes any coordinate cleanly outside water/fence boundaries. */
export function clampOutOfWater(p: Vec3Tuple): Vec3Tuple {
  const { y } = p;
  let { x, z } = p;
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

// Solid non-walkable building cores (keeps walking characters from clipping through walls)
export const SOLID_BUILDING_OBSTACLES: ReadonlyArray<WorldObstacleBox> = [
  { id: 'post-office', minX: -30.2, maxX: -24.8, minZ: 2.7, maxZ: 6.8 },
  { id: 'bookshop', minX: -12.9, maxX: -9.1, minZ: 3.0, maxZ: 6.0 },
  { id: 'workshop', minX: 3.8, maxX: 7.35, minZ: 3.0, maxZ: 6.0 },
  { id: 'bakery', minX: 14.5, maxX: 18.3, minZ: 3.0, maxZ: 6.0 },
  { id: 'veggie-market', minX: 104.5, maxX: 107.9, minZ: 3.8, maxZ: 5.4 },
  { id: 'homevale-cafe', minX: 119.6, maxX: 123.6, minZ: 3.1, maxZ: 6.1 },
  { id: 'memory-library', minX: -88.0, maxX: -68.0, minZ: 2.2, maxZ: 13.8 },
  { id: 'town-planning-office', minX: 163.5, maxX: 168.5, minZ: -8.0, maxZ: -4.4 },
  { id: 'master-manor', minX: 8.5, maxX: 11.9, minZ: -13.6, maxZ: -10.8 },
  { id: 'cinema', minX: -20.5, maxX: -15.9, minZ: -6.2, maxZ: -2.4 },
  { id: 'night-market', minX: -35.6, maxX: -30.8, minZ: -5.8, maxZ: -3.2 },
  { id: 'clocktower', minX: 16.0, maxX: 18.4, minZ: -5.4, maxZ: -3.0 },
  { id: 'cyber-arcade', minX: -5.2, maxX: 1.2, minZ: 12.7, maxZ: 17.2 },
  { id: 'hub-spire', minX: 3.4, maxX: 5.8, minZ: -13.2, maxZ: -10.8 },
  { id: 'memory-vault', minX: -11.9, maxX: -9.1, minZ: -13.1, maxZ: -10.5 },
  { id: 'westside-library', minX: -24.2, maxX: -20.8, minZ: -12.85, maxZ: -10.35 },
  { id: 'village-post-office', minX: -19.2, maxX: -16.4, minZ: -12.75, maxZ: -10.45 },
  { id: 'civic-art-gallery', minX: -2.95, maxX: 0.55, minZ: -12.8, maxZ: -10.4 },
  { id: 'eastside-pharmacy', minX: 20.4, maxX: 23.2, minZ: -12.75, maxZ: -10.45 },
  { id: 'west-terrace-lofts', minX: -28.0, maxX: -24.4, minZ: -5.75, maxZ: -3.05 },
  { id: 'lakeside-inn', minX: 28.1, maxX: 31.5, minZ: 3.5, maxZ: 6.1 },
  // Previously unregistered core structures & landmarks (prevents agents clipping/sticking in walls)
  { id: 'central-office-hq', minX: 21.8, maxX: 27.2, minZ: -6.4, maxZ: -2.4 },
  { id: 'fire-station', minX: 34.8, maxX: 40.8, minZ: -7.0, maxZ: -2.8 },
  { id: 'farmers-market', minX: -1.1, maxX: 1.5, minZ: 3.6, maxZ: 5.2 },
  { id: 'coffee-cart', minX: 2.1, maxX: 3.6, minZ: 2.8, maxZ: 3.85 },
  { id: 'village-billboard', minX: 4.4, maxX: 8.3, minZ: -4.0, maxZ: -2.8 },
  { id: 'approvals-beacon', minX: 19.2, maxX: 20.4, minZ: -4.0, maxZ: -2.8 },
  { id: 'central-park-gazebo', minX: 15.6, maxX: 20.4, minZ: 13.6, maxZ: 18.4 },
  { id: 'family-residence', minX: 110.5, maxX: 117.5, minZ: 2.7, maxZ: 7.3 },
  { id: 'soul-agent-home', minX: 175.3, maxX: 177.7, minZ: -7.25, maxZ: -5.15 },
  // Option A Outer-District Souls Director Venues
  { id: 'tech-coffee-lab', minX: -81.0, maxX: -75.0, minZ: -7.2, maxZ: -3.2 },
  { id: 'zen-garden-pavilion', minX: 119.5, maxX: 124.5, minZ: -13.6, maxZ: -9.4 },
  { id: 'rooftop-observatory', minX: 141.2, maxX: 148.8, minZ: -13.8, maxZ: -7.8 },
  { id: 'cyber-gym', minX: 133.8, maxX: 140.2, minZ: 3.0, maxZ: 6.6 },
  { id: 'music-plaza-stage', minX: 127.0, maxX: 137.0, minZ: 20.8, maxZ: 24.5 },
  { id: 'river-pier-shelter', minX: 84.8, maxX: 87.4, minZ: 12.2, maxZ: 16.8 },
];

let dynamicHomeObstacles: WorldObstacleBox[] = [];
let dynamicPropObstacles: WorldObstacleBox[] = [];

export function setDynamicHomeObstacles(boxes: WorldObstacleBox[]): void {
  dynamicHomeObstacles = boxes;
}

/** Auto-registered building footprints extracted directly from mounted 3D prop bounds (prevents drift). */
export function setDynamicPropObstacles(boxes: WorldObstacleBox[]): void {
  dynamicPropObstacles = boxes;
}

export function getAllSolidObstacles(): ReadonlyArray<WorldObstacleBox> {
  if (dynamicHomeObstacles.length === 0 && dynamicPropObstacles.length === 0) {
    return SOLID_BUILDING_OBSTACLES;
  }
  if (dynamicPropObstacles.length === 0) {
    return [...SOLID_BUILDING_OBSTACLES, ...dynamicHomeObstacles];
  }
  const overrideIds = new Set(dynamicPropObstacles.map((b) => b.id));
  return [
    ...SOLID_BUILDING_OBSTACLES.filter((b) => !overrideIds.has(b.id)),
    ...dynamicPropObstacles,
    ...dynamicHomeObstacles,
  ];
}

export function isInsideFamilyApartment(p: Pick<Vec3Tuple, 'x' | 'z'>): boolean {
  return p.x >= 110.5 && p.x <= 117.5 && p.z >= 2.7 && p.z <= 7.3;
}

export function isInSolidObstacle(
  p: Pick<Vec3Tuple, 'x' | 'y' | 'z'>,
  opts?: { allowOffice?: boolean; allowApartment?: boolean },
): boolean {
  if (p.y > 0.5) return false;
  for (const box of getAllSolidObstacles()) {
    if (opts?.allowOffice && box.id === 'central-office-hq') continue;
    if (opts?.allowApartment && box.id === 'family-residence') continue;
    if (p.x >= box.minX && p.x <= box.maxX && p.z >= box.minZ && p.z <= box.maxZ) {
      return true;
    }
  }
  return false;
}

function segmentHitsBox(
  a: Pick<Vec3Tuple, 'x' | 'z'>,
  b: Pick<Vec3Tuple, 'x' | 'z'>,
  box: WorldObstacleBox,
): boolean {
  const dx = b.x - a.x;
  const dz = b.z - a.z;
  let tMin = 0;
  let tMax = 1;
  if (Math.abs(dx) < 1e-6) {
    if (a.x < box.minX || a.x > box.maxX) return false;
  } else {
    let t1 = (box.minX - a.x) / dx;
    let t2 = (box.maxX - a.x) / dx;
    if (t1 > t2) [t1, t2] = [t2, t1];
    tMin = Math.max(tMin, t1);
    tMax = Math.min(tMax, t2);
    if (tMin > tMax) return false;
  }
  if (Math.abs(dz) < 1e-6) {
    if (a.z < box.minZ || a.z > box.maxZ) return false;
  } else {
    let t1 = (box.minZ - a.z) / dz;
    let t2 = (box.maxZ - a.z) / dz;
    if (t1 > t2) [t1, t2] = [t2, t1];
    tMin = Math.max(tMin, t1);
    tMax = Math.min(tMax, t2);
    if (tMin > tMax) return false;
  }
  return tMin <= tMax && tMax >= 0 && tMin <= 1;
}

/** Hard physics guard: pushes any outdoor character outside water & solid walls, and clamps upper-floor office interior. */
export function clampOutOfSolids(
  p: Vec3Tuple,
  opts?: { allowOffice?: boolean; allowApartment?: boolean },
): Vec3Tuple {
  const out = clampOutOfWater(p);
  if (out.y > 0.5) {
    // Keep upper-floor Office agents cleanly inside the glass walls (never pushed into facade!)
    if (Math.abs(out.x - OFFICE_CENTER.x) <= 4.0 && Math.abs(out.z - OFFICE_CENTER.z) <= 3.5) {
      return {
        x: Math.max(OFFICE_CENTER.x - 2.15, Math.min(OFFICE_CENTER.x + 2.15, out.x)),
        y: out.y,
        z: Math.max(OFFICE_CENTER.z - 1.45, Math.min(OFFICE_CENTER.z + 1.45, out.z)),
      };
    }
    return out;
  }
  let { x, z } = out;
  const allowOffice = opts?.allowOffice ?? false;
  const allowApartment = opts?.allowApartment ?? (out.y >= 0.05 && isInsideFamilyApartment(out));
  const obstacles = getAllSolidObstacles();
  // Two-pass clamp: prevents pushing out of building A from landing inside adjacent building B or water
  for (let pass = 0; pass < 2; pass++) {
    let moved = false;
    for (const box of obstacles) {
      if (allowOffice && box.id === 'central-office-hq') continue;
      if (allowApartment && box.id === 'family-residence') continue;
      if (x >= box.minX && x <= box.maxX && z >= box.minZ && z <= box.maxZ) {
        const dLeft = Math.abs(x - box.minX);
        const dRight = Math.abs(box.maxX - x);
        const dTop = Math.abs(z - box.minZ);
        const dBottom = Math.abs(box.maxZ - z);
        const m = Math.min(dLeft, dRight, dTop, dBottom);
        if (m === dLeft) x = box.minX - 0.1;
        else if (m === dRight) x = box.maxX + 0.1;
        else if (m === dTop) z = box.minZ - 0.1;
        else z = box.maxZ + 0.1;
        moved = true;
      }
    }
    if (!moved) break;
    const waterSafe = clampOutOfWater({ x, y: out.y, z });
    x = waterSafe.x;
    z = waterSafe.z;
  }
  return { x, y: out.y, z };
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

export const MINION_GATE_X = -20.0;
export const MINION_AVE_Z = 28.0;
export const MINION_AVE2_Z = 36.2;
export const SCOUT_GATE_X = 171.0;
export const SCOUT_AVE_Z = 14.0;
export const SCOUT_BLOCK_PITCH = 13.5;
export const SCOUT_BLOCK_CAPACITY = 12;
export const TOWN_PLANNING_OFFICE_POS: Vec3Tuple = { x: 166.0, y: 0, z: -6.2 };
export const TOWN_PLANNING_OFFICE_DOOR: Vec3Tuple = { x: 166.0, y: 0, z: -3.2 };
export const SOUL_AGENT_HOME_POS: Vec3Tuple = { x: 176.5, y: 0, z: -6.2 };
export const SOUL_AGENT_PORCH_POS: Vec3Tuple = { x: 176.5, y: 0, z: -3.8 };
export const BOT_GATE_X = 56.0;
export const BOT_AVE_Z = 26.2;
export const BOT_AVE2_Z = 35.4;

function minionAveZFor(z: number): number {
  if (z >= 59.0) {
    const block = Math.max(0, Math.floor((z - 60.7) / 16.0));
    const localZ = z - 60.7 - block * 16.0;
    return (localZ >= 9.0 ? MINION_AVE2_Z : MINION_AVE_Z) + 37.5 + block * 16.0;
  }
  const localZ = z - 23.2;
  return localZ >= 9.0 ? MINION_AVE2_Z : MINION_AVE_Z;
}

function botAveZFor(z: number): number {
  if (z >= 59.0) {
    const block = Math.max(0, Math.floor((z - 60.0) / 17.5));
    const localZ = z - 60.0 - block * 17.5;
    return (localZ >= 9.2 ? BOT_AVE2_Z : BOT_AVE_Z) + 38.5 + block * 17.5;
  }
  const localZ = z - 21.5;
  return localZ >= 9.2 ? BOT_AVE2_Z : BOT_AVE_Z;
}

function isInNEParkland(p: Pick<Vec3Tuple, 'x' | 'z'>): boolean {
  return p.x >= 111.0 && p.x <= 159.0 && p.z <= -5.2;
}

function isInArtisanQuarter(p: Pick<Vec3Tuple, 'x' | 'z'>): boolean {
  return p.x >= -63.5 && p.x <= -44.5 && p.z >= -13.5 && p.z <= -3.5;
}

function isInMidtownSouth(p: Pick<Vec3Tuple, 'x' | 'z'>): boolean {
  return p.z > 9.6 && p.z < 21.2 && !isInScoutTown(p) && p.x >= -50.0 && p.x <= 150.0;
}

function nearestMidtownCrossX(x: number): number {
  const candidates = [WEST_CROSS_ST_X, EAST_CROSS_ST_X, FAR_EAST_CROSS_ST_X, EAST_BANK_AVE_X, EAST_LEISURE_CROSS_X];
  let best = candidates[0];
  let bestDist = Math.abs(x - best);
  for (const c of candidates) {
    const d = Math.abs(x - c);
    if (d < bestDist) {
      best = c;
      bestDist = d;
    }
  }
  return best;
}

function isInScoutTown(p: Pick<Vec3Tuple, 'x' | 'z'>): boolean {
  return p.x >= 152.0 && p.x <= 192.0 && p.z >= 7.0;
}

export function scoutAveZFor(z: number): number {
  const block = Math.max(0, Math.floor((z - 8.5) / SCOUT_BLOCK_PITCH));
  return SCOUT_AVE_Z + block * SCOUT_BLOCK_PITCH;
}

function southColonyFor(p: Pick<Vec3Tuple, 'x' | 'z'>): 'minion' | 'bot' | null {
  if (p.z < 20.0 || (p.z > 44.5 && p.z < 59.0) || isInScoutTown(p)) return null;
  if (p.x >= -36.0 && p.x <= -4.0) return 'minion';
  if (p.x >= 42.0 && p.x <= 70.0) return 'bot';
  return null;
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
  laneZ?: number,
): Vec3Tuple[] {
  const effectiveLaneZ =
    laneZ !== undefined ? laneZ : from.z + to.z < 0 ? NORTH_FOOTPATH_Z : SOUTH_FOOTPATH_Z;
  const raw = buildRoadRouteRaw(from, to, effectiveLaneZ);
  const bridgeSafe = mergeFootpathAcrossBridge(from, raw);
  const waterSafe = detourAroundWater(from, bridgeSafe);
  return detourAroundSolids(from, waterSafe, from, to);
}

/**
 * When a pedestrian walks along the North/South Boulevard footpath (|z| > 1.6) across the
 * East River Bridge (x in [71.5, 84.5]), step cleanly onto the bridge edge (z = ±1.25)
 * and back onto the footpath on the opposite bank.
 */
function mergeFootpathAcrossBridge(start: Vec3Tuple, waypoints: Vec3Tuple[]): Vec3Tuple[] {
  const out: Vec3Tuple[] = [];
  let prev: Vec3Tuple = { x: start.x, y: start.y, z: start.z };
  const BRIDGE_W = 71.5;
  const BRIDGE_E = 84.5;

  for (const wp of waypoints) {
    if (
      prev.y <= 0.5 &&
      wp.y <= 0.5 &&
      Math.abs(prev.z) > 1.6 &&
      Math.abs(prev.z) < 2.65 &&
      Math.abs(wp.z) > 1.6 &&
      Math.abs(wp.z) < 2.65 &&
      Math.abs(prev.z - wp.z) < 0.35
    ) {
      const minX = Math.min(prev.x, wp.x);
      const maxX = Math.max(prev.x, wp.x);
      if (minX < BRIDGE_E && maxX > BRIDGE_W) {
        const bridgeZ = prev.z < 0 ? -1.25 : 1.25;
        if (prev.x < wp.x) {
          if (prev.x < BRIDGE_W - 0.3) out.push({ x: BRIDGE_W - 0.3, y: 0, z: prev.z });
          out.push({ x: BRIDGE_W, y: 0, z: bridgeZ });
          out.push({ x: BRIDGE_E, y: 0, z: bridgeZ });
          if (wp.x > BRIDGE_E + 0.3) out.push({ x: BRIDGE_E + 0.3, y: 0, z: wp.z });
        } else {
          if (prev.x > BRIDGE_E + 0.3) out.push({ x: BRIDGE_E + 0.3, y: 0, z: prev.z });
          out.push({ x: BRIDGE_E, y: 0, z: bridgeZ });
          out.push({ x: BRIDGE_W, y: 0, z: bridgeZ });
          if (wp.x < BRIDGE_W - 0.3) out.push({ x: BRIDGE_W - 0.3, y: 0, z: wp.z });
        }
      }
    }
    out.push(wp);
    prev = wp;
  }
  return out;
}

function buildRoadRouteRaw(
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
    if (fromInOffice && toInOffice && Math.abs(from.y - to.y) > 0.5) {
      push(OFFICE_ELEVATOR_POS.x, from.y, OFFICE_ELEVATOR_POS.z);
      push(OFFICE_ELEVATOR_POS.x, to.y, OFFICE_ELEVATOR_POS.z);
    }
    push(to.x, to.y, to.z);
    return raw;
  }

  // 1. Exit interior through its real doorway (riding glass elevator down from upper floors)
  if (fromInOffice) {
    if (from.y > 0.6) {
      push(OFFICE_ELEVATOR_POS.x, from.y, OFFICE_ELEVATOR_POS.z);
      push(OFFICE_ELEVATOR_POS.x, 0.28, OFFICE_ELEVATOR_POS.z);
    }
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

  const fromNEParkland = isInNEParkland(cur);
  const toNEParkland = isInNEParkland(to);
  const fromArtisan = isInArtisanQuarter(cur);
  const toArtisan = isInArtisanQuarter(to);
  const fromMidtown = isInMidtownSouth(cur);
  const toMidtown = isInMidtownSouth(to);
  const fromNorth = cur.z <= -6.8 && !fromNEParkland && !fromArtisan;
  const toNorth = to.z <= -6.8 && !toNEParkland && !toArtisan;
  const fromScoutTown = isInScoutTown(cur);
  const toScoutTown = isInScoutTown(to);
  const fromSouthColony = southColonyFor(cur);
  const toSouthColony = southColonyFor(to);

  // 1a-artisan. Artisan Quarter gate routing (-54, -3.7)
  if (fromArtisan && toArtisan) {
    push(to.x, to.y, to.z);
    return raw;
  }
  if (fromArtisan) {
    push(-54.0, 0, cur.z);
    push(-54.0, 0, -3.7);
    push(-54.0, 0, laneZ);
    cur = { x: -54.0, y: 0, z: laneZ };
  }

  // 1a-ne. North-East Parkland Drive (z = -4.2, spurs at x = 112 & x = 158)
  if (fromNEParkland && toNEParkland) {
    push(cur.x, 0, NE_PARKLAND_AVE_Z);
    push(to.x, 0, NE_PARKLAND_AVE_Z);
    push(to.x, to.y, to.z);
    return raw;
  }
  if (fromNEParkland) {
    const spurX = Math.abs(to.x - NE_EAST_SPUR_X) < Math.abs(to.x - NE_WEST_SPUR_X) ? NE_EAST_SPUR_X : NE_WEST_SPUR_X;
    push(cur.x, 0, NE_PARKLAND_AVE_Z);
    push(spurX, 0, NE_PARKLAND_AVE_Z);
    push(spurX, 0, laneZ);
    cur = { x: spurX, y: 0, z: laneZ };
  }

  // 1a-midtown. Midtown South venues (Arcade, Central Park, River Pier, Neon Amphitheater) -> South Park Lane (z = 8.6)
  if (fromMidtown && toMidtown) {
    push(cur.x, 0, SOUTH_PARK_LANE_Z);
    push(to.x, 0, SOUTH_PARK_LANE_Z);
    push(to.x, to.y, to.z);
    return raw;
  }
  if (fromMidtown) {
    push(cur.x, 0, SOUTH_PARK_LANE_Z);
    if (toSouthColony) {
      const endGateX = toSouthColony === 'bot' ? BOT_GATE_X : MINION_GATE_X;
      const endAve = toSouthColony === 'bot' ? botAveZFor(to.z) : minionAveZFor(to.z);
      push(endGateX, 0, SOUTH_PARK_LANE_Z);
      push(endGateX, 0, endAve);
      push(to.x, 0, endAve);
      push(to.x, to.y, to.z);
      return raw;
    }
    const crossX = nearestMidtownCrossX(cur.x);
    push(crossX, 0, SOUTH_PARK_LANE_Z);
    push(crossX, 0, laneZ);
    cur = { x: crossX, y: 0, z: laneZ };
  }

  // 1b. Both inside Scout Town -> local Scout avenue & Scout Gate spine
  if (fromScoutTown && toScoutTown) {
    const startAve = scoutAveZFor(cur.z);
    const endAve = scoutAveZFor(to.z);
    if (startAve === endAve) {
      if (Math.abs(cur.x - to.x) > 0.4) {
        push(cur.x, 0, startAve);
        push(to.x, 0, startAve);
      }
    } else {
      push(cur.x, 0, startAve);
      push(SCOUT_GATE_X, 0, startAve);
      push(SCOUT_GATE_X, 0, endAve);
      push(to.x, 0, endAve);
    }
    push(to.x, to.y, to.z);
    return raw;
  }

  // 1c. Leaving Scout Town -> local Scout avenue -> Scout Gate Road -> Main Boulevard
  if (fromScoutTown) {
    const startAve = scoutAveZFor(cur.z);
    push(cur.x, 0, startAve);
    push(SCOUT_GATE_X, 0, startAve);
    push(SCOUT_GATE_X, 0, laneZ);
    cur = { x: SCOUT_GATE_X, y: 0, z: laneZ };
  }

  // 2. Both inside the SAME South Colony (Minion Township or Bot Colony) -> local avenues & central spine
  if (fromSouthColony && fromSouthColony === toSouthColony) {
    const gateX = fromSouthColony === 'bot' ? BOT_GATE_X : MINION_GATE_X;
    const startAve = fromSouthColony === 'bot' ? botAveZFor(cur.z) : minionAveZFor(cur.z);
    const endAve = toSouthColony === 'bot' ? botAveZFor(to.z) : minionAveZFor(to.z);
    if (startAve === endAve) {
      if (Math.abs(cur.x - to.x) > 0.4) {
        push(cur.x, 0, startAve);
        push(to.x, 0, startAve);
      }
    } else {
      push(cur.x, 0, startAve);
      push(gateX, 0, startAve);
      push(gateX, 0, endAve);
      push(to.x, 0, endAve);
    }
    push(to.x, to.y, to.z);
    return raw;
  }

  // 2a. Directly between Minion Township <-> Bot Colony -> stay on South Park Lane (no Boulevard detour!)
  if (fromSouthColony && toSouthColony && fromSouthColony !== toSouthColony) {
    const startGateX = fromSouthColony === 'bot' ? BOT_GATE_X : MINION_GATE_X;
    const endGateX = toSouthColony === 'bot' ? BOT_GATE_X : MINION_GATE_X;
    const startAve = fromSouthColony === 'bot' ? botAveZFor(cur.z) : minionAveZFor(cur.z);
    const endAve = toSouthColony === 'bot' ? botAveZFor(to.z) : minionAveZFor(to.z);
    push(cur.x, 0, startAve);
    push(startGateX, 0, startAve);
    push(startGateX, 0, SOUTH_PARK_LANE_Z);
    push(endGateX, 0, SOUTH_PARK_LANE_Z);
    push(endGateX, 0, endAve);
    push(to.x, 0, endAve);
    push(to.x, to.y, to.z);
    return raw;
  }

  // 2b. Leaving a South Colony -> local Avenue -> Central Spine -> Gate -> South Park Lane -> Cross Street -> Boulevard
  if (fromSouthColony) {
    const gateX = fromSouthColony === 'bot' ? BOT_GATE_X : MINION_GATE_X;
    const startAve = fromSouthColony === 'bot' ? botAveZFor(cur.z) : minionAveZFor(cur.z);
    push(cur.x, 0, startAve);
    push(gateX, 0, startAve);
    push(gateX, 0, SOUTH_PARK_LANE_Z);
    const crossX =
      fromSouthColony === 'bot'
        ? to.x >= 22.0
          ? FAR_EAST_CROSS_ST_X
          : EAST_CROSS_ST_X
        : to.x >= 0
          ? EAST_CROSS_ST_X
          : WEST_CROSS_ST_X;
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
      cur.x >= 35.0
        ? FAR_EAST_CROSS_ST_X
        : cur.x >= 7.0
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
    const bothNearBoulevard = Math.abs(cur.z - laneZ) <= 0.35 && Math.abs(to.z - laneZ) <= 0.35;
    const sameFootpath = Math.abs(cur.x - destAccessX) <= 0.65 && Math.sign(cur.z) === Math.sign(to.z);
    if (!bothNearBoulevard && !sameFootpath) {
      push(cur.x, 0, laneZ);
      cur = { x: cur.x, y: 0, z: laneZ };
    }
  }

  // 5. Heading to Uptown Avenue -> take nearest Cross Street or Office Perimeter Walkway
  if (toNorth) {
    const walkX =
      to.x >= 35.0
        ? FAR_EAST_CROSS_ST_X
        : to.x >= 7.0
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

  // 5a-artisan. Heading into Artisan Quarter -> Main Blvd -> Front Gate (-54, -3.7)
  if (toArtisan) {
    push(-54.0, 0, laneZ);
    push(-54.0, 0, -3.7);
    push(-54.0, 0, to.z);
    push(to.x, to.y, to.z);
    return raw;
  }

  // 5a-ne. Heading into NE Parkland -> Main Blvd -> nearest spur (112 / 158) -> NE Parkland Drive (-4.2)
  if (toNEParkland) {
    const spurX = Math.abs(cur.x - NE_EAST_SPUR_X) < Math.abs(cur.x - NE_WEST_SPUR_X) ? NE_EAST_SPUR_X : NE_WEST_SPUR_X;
    push(spurX, 0, laneZ);
    push(spurX, 0, NE_PARKLAND_AVE_Z);
    push(to.x, 0, NE_PARKLAND_AVE_Z);
    push(to.x, to.y, to.z);
    return raw;
  }

  // 5a-midtown. Heading into Midtown South -> Main Blvd -> nearest Cross St -> South Park Lane (8.6) -> destination
  if (toMidtown) {
    const crossX = nearestMidtownCrossX(to.x);
    push(crossX, 0, laneZ);
    push(crossX, 0, SOUTH_PARK_LANE_Z);
    push(to.x, 0, SOUTH_PARK_LANE_Z);
    push(to.x, to.y, to.z);
    return raw;
  }

  // 5b. Heading into a South Colony -> Cross Street -> South Park Lane -> Gate -> Spine -> local Avenue
  if (toSouthColony) {
    const gateX = toSouthColony === 'bot' ? BOT_GATE_X : MINION_GATE_X;
    const endAve = toSouthColony === 'bot' ? botAveZFor(to.z) : minionAveZFor(to.z);
    const crossX =
      toSouthColony === 'bot'
        ? cur.x >= 22.0
          ? FAR_EAST_CROSS_ST_X
          : EAST_CROSS_ST_X
        : cur.x >= 0
          ? EAST_CROSS_ST_X
          : WEST_CROSS_ST_X;
    push(crossX, 0, laneZ);
    push(crossX, 0, SOUTH_PARK_LANE_Z);
    push(gateX, 0, SOUTH_PARK_LANE_Z);
    push(gateX, 0, endAve);
    push(to.x, 0, endAve);
    push(to.x, to.y, to.z);
    return raw;
  }

  // 5c. Heading into Scout Town -> Main Boulevard -> Scout Gate Road -> local Scout Avenue
  if (toScoutTown) {
    const endAve = scoutAveZFor(to.z);
    push(SCOUT_GATE_X, 0, laneZ);
    push(SCOUT_GATE_X, 0, endAve);
    push(to.x, 0, endAve);
    push(to.x, to.y, to.z);
    return raw;
  }

  // 6. Travel East-West along Main Boulevard to destination's paved footpath
  if (Math.abs(cur.x - destAccessX) > 0.35) {
    push(destAccessX, 0, laneZ);
  }

  // 7. Enter destination through its doorway / footpath (and ride glass elevator for upper office floors)
  if (toInOffice) {
    push(OFFICE_DOOR_POS.x, 0, OFFICE_DOOR_POS.z);
    if (to.y > 0.6) {
      push(OFFICE_ELEVATOR_POS.x, 0.28, OFFICE_ELEVATOR_POS.z);
      push(OFFICE_ELEVATOR_POS.x, to.y, OFFICE_ELEVATOR_POS.z);
    }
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

/** Inserts clean corner waypoints whenever any route segment crosses a WATER_OBSTACLES box. */
function detourAroundWater(start: Vec3Tuple, waypoints: Vec3Tuple[]): Vec3Tuple[] {
  const out: Vec3Tuple[] = [];
  let prev: Vec3Tuple = { x: start.x, y: start.y, z: start.z };
  const margin = 0.35;

  for (const wp of waypoints) {
    if (wp.y <= 0.5 && prev.y <= 0.5 && segmentHitsWater(prev, wp)) {
      for (const box of WATER_OBSTACLES) {
        if (!segmentHitsBox(prev, wp, box)) continue;
        // Check if this specific box is hit by testing against padded corners
        const leftX = box.minX - margin;
        const rightX = box.maxX + margin;
        const topZ = box.minZ - margin;
        const botZ = box.maxZ + margin;

        // Pick shorter 2-corner detour around this box (either top/bottom or left/right)
        const candidates: Array<[Vec3Tuple, Vec3Tuple]> = [
          [
            { x: prev.x < (box.minX + box.maxX) / 2 ? leftX : rightX, y: 0, z: topZ },
            { x: wp.x < (box.minX + box.maxX) / 2 ? leftX : rightX, y: 0, z: topZ },
          ],
          [
            { x: prev.x < (box.minX + box.maxX) / 2 ? leftX : rightX, y: 0, z: botZ },
            { x: wp.x < (box.minX + box.maxX) / 2 ? leftX : rightX, y: 0, z: botZ },
          ],
          [
            { x: leftX, y: 0, z: prev.z < (box.minZ + box.maxZ) / 2 ? topZ : botZ },
            { x: leftX, y: 0, z: wp.z < (box.minZ + box.maxZ) / 2 ? topZ : botZ },
          ],
          [
            { x: rightX, y: 0, z: prev.z < (box.minZ + box.maxZ) / 2 ? topZ : botZ },
            { x: rightX, y: 0, z: wp.z < (box.minZ + box.maxZ) / 2 ? topZ : botZ },
          ],
        ];

        let bestPair: [Vec3Tuple, Vec3Tuple] | null = null;
        let bestLen = Infinity;
        for (const [c1, c2] of candidates) {
          if (
            isInWaterObstacle(c1) ||
            isInWaterObstacle(c2) ||
            segmentHitsWater(prev, c1) ||
            segmentHitsWater(c1, c2) ||
            segmentHitsWater(c2, wp)
          ) {
            continue;
          }
          const len =
            Math.hypot(c1.x - prev.x, c1.z - prev.z) +
            Math.hypot(c2.x - c1.x, c2.z - c1.z) +
            Math.hypot(wp.x - c2.x, wp.z - c2.z);
          if (len < bestLen) {
            bestLen = len;
            bestPair = [c1, c2];
          }
        }
        if (bestPair) {
          out.push(bestPair[0]);
          if (Math.hypot(bestPair[1].x - bestPair[0].x, bestPair[1].z - bestPair[0].z) > 0.15) {
            out.push(bestPair[1]);
          }
          prev = bestPair[1];
        }
      }
    }
    out.push(wp);
    prev = wp;
  }
  return out;
}

/** Inserts clean 2-corner detours whenever a ground-level route segment crosses a solid building box. */
function detourAroundSolids(
  start: Vec3Tuple,
  waypoints: Vec3Tuple[],
  routeFrom: Vec3Tuple,
  routeTo: Vec3Tuple,
): Vec3Tuple[] {
  const out: Vec3Tuple[] = [];
  let prev: Vec3Tuple = { x: start.x, y: start.y, z: start.z };
  const margin = 0.35;
  const allowOffice = isInsideOffice(routeFrom) || isInsideOffice(routeTo);
  const allowApartment = isInsideFamilyApartment(routeFrom) || isInsideFamilyApartment(routeTo);
  const solids = getAllSolidObstacles();

  for (const wp of waypoints) {
    if (wp.y <= 0.5 && prev.y <= 0.5) {
      for (const box of solids) {
        if (allowOffice && box.id === 'central-office-hq') continue;
        if (allowApartment && box.id === 'family-residence') continue;
        if (!segmentHitsBox(prev, wp, box)) continue;
        // Skip if destination itself is inside this box (e.g. porch inside padding)
        if (wp.x >= box.minX && wp.x <= box.maxX && wp.z >= box.minZ && wp.z <= box.maxZ) continue;
        const leftX = box.minX - margin;
        const rightX = box.maxX + margin;
        const topZ = box.minZ - margin;
        const botZ = box.maxZ + margin;

        const candidates: Array<[Vec3Tuple, Vec3Tuple]> = [
          [
            { x: prev.x < (box.minX + box.maxX) / 2 ? leftX : rightX, y: 0, z: topZ },
            { x: wp.x < (box.minX + box.maxX) / 2 ? leftX : rightX, y: 0, z: topZ },
          ],
          [
            { x: prev.x < (box.minX + box.maxX) / 2 ? leftX : rightX, y: 0, z: botZ },
            { x: wp.x < (box.minX + box.maxX) / 2 ? leftX : rightX, y: 0, z: botZ },
          ],
          [
            { x: leftX, y: 0, z: prev.z < (box.minZ + box.maxZ) / 2 ? topZ : botZ },
            { x: leftX, y: 0, z: wp.z < (box.minZ + box.maxZ) / 2 ? topZ : botZ },
          ],
          [
            { x: rightX, y: 0, z: prev.z < (box.minZ + box.maxZ) / 2 ? topZ : botZ },
            { x: rightX, y: 0, z: wp.z < (box.minZ + box.maxZ) / 2 ? topZ : botZ },
          ],
        ];

        let bestPair: [Vec3Tuple, Vec3Tuple] | null = null;
        let bestLen = Infinity;
        for (const [c1, c2] of candidates) {
          if (
            isInWaterObstacle(c1) ||
            isInWaterObstacle(c2) ||
            segmentHitsWater(prev, c1) ||
            segmentHitsWater(c1, c2) ||
            segmentHitsWater(c2, wp) ||
            segmentHitsBox(prev, c1, box) ||
            segmentHitsBox(c1, c2, box) ||
            segmentHitsBox(c2, wp, box)
          ) {
            continue;
          }
          // Prefer detour that also avoids neighboring solid obstacles
          let hitsOther = false;
          for (const other of solids) {
            if (other === box) continue;
            if (other.id === 'central-office-hq' && allowOffice) continue;
            if (other.id === 'family-residence' && allowApartment) continue;
            if (
              segmentHitsBox(prev, c1, other) ||
              segmentHitsBox(c1, c2, other) ||
              segmentHitsBox(c2, wp, other)
            ) {
              hitsOther = true;
              break;
            }
          }
          const len =
            Math.hypot(c1.x - prev.x, c1.z - prev.z) +
            Math.hypot(c2.x - c1.x, c2.z - c1.z) +
            Math.hypot(wp.x - c2.x, wp.z - c2.z) +
            (hitsOther ? 200 : 0);
          if (len < bestLen) {
            bestLen = len;
            bestPair = [c1, c2];
          }
        }
        if (bestPair) {
          out.push(bestPair[0]);
          if (Math.hypot(bestPair[1].x - bestPair[0].x, bestPair[1].z - bestPair[0].z) > 0.15) {
            out.push(bestPair[1]);
          }
          prev = bestPair[1];
        }
      }
    }
    out.push(wp);
    prev = wp;
  }
  return out;
}

export function classifyAgentKind(agent: Pick<VillageAgent, 'id' | 'role' | 'category'>): AgentKind {
  if (agent.id === 'master' || agent.role === 'master') return 'master';
  if (agent.category === 'scout' || agent.id.startsWith('scout_')) return 'scout';
  if (agent.category === 'minion' || agent.role === 'minion' || agent.id.includes('minion')) return 'minion';
  if (agent.id.includes('browser') || agent.category === 'browser') return 'browser';
  if (agent.id.includes('memory') || agent.category === 'memory') return 'memory';
  return 'bot';
}

// 4-story glass Office Campus HQ:
// Floor 0 (Ground): Minions (5 desks) | Floor 1: Bots (5 desks)
// Floor 2: Office Cafe & Play Area    | Floor 3 (Top): Master + overflow Bots (5 desks)
export const OFFICE_FLOORS = 4;
export const OFFICE_LOUNGE_FLOOR = 2;
export const OFFICE_FLOOR_HEIGHT = 2.45;
// Corner glass lift positioned in the South-East corner of Office HQ (visible from front/SE camera)
export const OFFICE_ELEVATOR_POS = { x: OFFICE_CENTER.x + 1.92, z: OFFICE_CENTER.z + 1.22 };

// Floor 2 Office Cafe (West wing) & Play Area (East wing) spots
export const OFFICE_LOUNGE_SPOTS: ReadonlyArray<{
  x: number;
  y: number;
  z: number;
  facingAngle: number;
  sit: boolean;
  indoor: boolean;
  kind: 'cafe' | 'play';
}> = [
  { x: OFFICE_CENTER.x - 1.28, y: 5.18, z: OFFICE_CENTER.z + 0.05, facingAngle: -Math.PI / 2, sit: true, indoor: true, kind: 'cafe' },
  { x: OFFICE_CENTER.x - 0.73, y: 5.18, z: OFFICE_CENTER.z + 0.85, facingAngle: -Math.PI / 2, sit: true, indoor: true, kind: 'cafe' },
  { x: OFFICE_CENTER.x + 0.65, y: 5.18, z: OFFICE_CENTER.z + 0.18, facingAngle: Math.PI / 2, sit: false, indoor: true, kind: 'play' },
  { x: OFFICE_CENTER.x + 1.05, y: 5.18, z: OFFICE_CENTER.z - 1.05, facingAngle: 0, sit: true, indoor: true, kind: 'play' },
];

const OFFICE_FLOOR_DESK_OFFSETS: ReadonlyArray<[number, number]> = [
  [0, -0.75],
  [-1.55, -0.6],
  [1.55, -0.6],
  [-1.55, 0.65],
  [1.35, 0.45],
];

const WORKSTATION_FLOORS = [0, 1, 3] as const;

const OFFICE_DESK_SLOTS: Vec3Tuple[] = WORKSTATION_FLOORS.flatMap((floor) =>
  OFFICE_FLOOR_DESK_OFFSETS.map(([dx, dz]) => ({
    x: OFFICE_CENTER.x + dx,
    y: Number((0.28 + floor * OFFICE_FLOOR_HEIGHT).toFixed(2)),
    z: OFFICE_CENTER.z + dz,
  })),
);

export interface VillageLayoutResult {
  agentSlots: Map<string, BuildingSlot>;
  workshopSlot: BuildingSlot;
  halfWidthX: number;
}

export function computeVillageLayout(
  agents: VillageAgent[],
  helpers: HelperSummary[] = [],
): VillageLayoutResult {
  void helpers;
  const agentSlots = new Map<string, BuildingSlot>();

  const master =
    agents.find((a) => a.id === 'master' || a.role === 'master') ?? null;
  const isMinionAgent = (a: VillageAgent) =>
    a.category === 'minion' || a.role === 'minion' || a.id.includes('minion');
  const isScoutAgent = (a: VillageAgent) =>
    a.category === 'scout' || a.id.startsWith('scout_');
  const soulAgent =
    agents.find((a) => a.id === 'soul-agent' || a.category === 'soul_planner') ?? null;
  const bots = agents.filter(
    (a) => a.id !== master?.id && a.id !== soulAgent?.id && !isMinionAgent(a) && !isScoutAgent(a),
  );
  const minions = agents.filter(isMinionAgent);
  const scouts = agents.filter(isScoutAgent);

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
      // Master sits at Top Floor executive center desk (slot 10, y = 7.63) and rides glass lift
      officeDeskPos: OFFICE_DESK_SLOTS[10],
    });
  }

  // 1b. Town Planner (soul-agent) — Own Home & Dedicated Town Planning Office in East Gate North
  // Strictly clear of elevated metro (z = -16.8), East Tunnel (x = 224), and Scout Town (z >= 8.5).
  if (soulAgent) {
    maxAbsX = Math.max(maxAbsX, 182);
    agentSlots.set(soulAgent.id, {
      id: soulAgent.id,
      kind: 'bot',
      homePos: SOUL_AGENT_HOME_POS,
      porchPos: SOUL_AGENT_PORCH_POS,
      facingAngle: 0, // Facing South onto Main Boulevard
      officeDeskPos: TOWN_PLANNING_OFFICE_DOOR,
    });
  }

  // 2. Bots — Far East Bot Residential Heights Suburb (x ∈ [44.0, 68.0], z ∈ [21.5, 40.1])
  // Separated from Downtown & Minion Valley by wide green parkways; 24 cottage plots (auto-expanding South if >24)!
  const botColXs = [52.2, 59.8, 48.8, 63.2, 45.6, 66.4];
  const botRows: ReadonlyArray<{ homeZ: number; porchZ: number; facing: number }> = [
    { homeZ: 23.5, porchZ: 25.0, facing: 0 },
    { homeZ: 28.9, porchZ: 27.4, facing: Math.PI },
    { homeZ: 32.7, porchZ: 34.2, facing: 0 },
    { homeZ: 38.1, porchZ: 36.6, facing: Math.PI },
  ];
  bots.forEach((bot, idx) => {
    const perBlock = botColXs.length * botRows.length;
    const block = Math.floor(idx / perBlock);
    const inBlock = idx % perBlock;
    const rowIdx = inBlock % botRows.length;
    const colIdx = Math.floor(inBlock / botRows.length);
    const x = botColXs[colIdx];
    const row = botRows[rowIdx];
    // Jump Block 1+ cleanly south of the South Valley River (z ∈ [47, 58])
    const extraZ = block === 0 ? 0 : 38.5 + (block - 1) * 17.5;
    maxAbsX = Math.max(maxAbsX, Math.abs(x));
    const homePos: Vec3Tuple = { x, y: 0, z: row.homeZ + extraZ };
    agentSlots.set(bot.id, {
      id: bot.id,
      kind: classifyAgentKind(bot),
      homePos,
      porchPos: { x, y: 0, z: row.porchZ + extraZ },
      facingAngle: row.facing,
      // Bots sit on First Floor (slots 5..9, y = 2.73), overflowing to Top Floor wings (slots 11..14)
      officeDeskPos:
        idx < 5
          ? OFFICE_DESK_SLOTS[5 + idx]
          : OFFICE_DESK_SLOTS[11 + ((idx - 5) % 4)],
    });
  });

  // 3. Minions — Outer South-West Minion Valley Campus (x ∈ [-34.0, -6.0], z ∈ [23.2, 40.8])
  // Moved outside Downtown core to free Midtown Central Park & Cyber Arcade!
  const minionColXs = [-23.4, -16.6, -26.8, -13.2, -30.2, -9.8];
  const minionRows: ReadonlyArray<{ homeZ: number; porchZ: number; facing: number }> = [
    { homeZ: 25.4, porchZ: 26.8, facing: 0 },
    { homeZ: 30.6, porchZ: 29.2, facing: Math.PI },
    { homeZ: 33.6, porchZ: 35.0, facing: 0 },
    { homeZ: 38.8, porchZ: 37.4, facing: Math.PI },
  ];
  minions.forEach((mn, idx) => {
    const perBlock = minionColXs.length * minionRows.length;
    const block = Math.floor(idx / perBlock);
    const inBlock = idx % perBlock;
    const rowIdx = inBlock % minionRows.length;
    const colIdx = Math.floor(inBlock / minionRows.length);
    const x = minionColXs[colIdx];
    const row = minionRows[rowIdx];
    // Jump Block 1+ cleanly south of the South Valley River (z ∈ [47, 58])
    const extraZ = block === 0 ? 0 : 37.5 + (block - 1) * 16.0;
    maxAbsX = Math.max(maxAbsX, Math.abs(x));
    const homePos: Vec3Tuple = { x, y: 0, z: row.homeZ + extraZ };
    agentSlots.set(mn.id, {
      id: mn.id,
      kind: 'minion',
      homePos,
      porchPos: { x, y: 0, z: row.porchZ + extraZ },
      facingAngle: row.facing,
      // Minions sit on Ground Floor (slots 0..4, y = 0.28)
      officeDeskPos: OFFICE_DESK_SLOTS[idx % 5],
    });
  });

  // 3b. Scouts — Scout Town in the East Gate District, beyond the old east pass (x ≥ 155), south of Main Boulevard.
  // Open meadow (no hills/rivers/props); Scout Gate Road leaves Main Boulevard at x = 171. 12 houses per block,
  // extra blocks stack southward every SCOUT_BLOCK_PITCH (max 4 blocks = 48 Scouts).
  const scoutColXs = [167.6, 174.4, 162.1, 179.9, 156.6, 185.4];
  const scoutRows: ReadonlyArray<{ homeZ: number; porchZ: number; facing: number }> = [
    { homeZ: 10.9, porchZ: 12.3, facing: 0 }, // North row facing South onto Scout Ave
    { homeZ: 17.1, porchZ: 15.7, facing: Math.PI }, // South row facing North onto Scout Ave
  ];
  scouts.forEach((sc, idx) => {
    const perBlock = scoutColXs.length * scoutRows.length;
    const block = Math.floor(idx / perBlock);
    const inBlock = idx % perBlock;
    const rowIdx = inBlock % scoutRows.length;
    const colIdx = Math.floor(inBlock / scoutRows.length);
    const x = scoutColXs[colIdx];
    const row = scoutRows[rowIdx];
    const extraZ = block * SCOUT_BLOCK_PITCH;
    maxAbsX = Math.max(maxAbsX, Math.abs(x) + 4);
    const homePos: Vec3Tuple = { x, y: 0, z: row.homeZ + extraZ };
    agentSlots.set(sc.id, {
      id: sc.id,
      kind: 'scout',
      homePos,
      porchPos: { x, y: 0, z: row.porchZ + extraZ },
      facingAngle: row.facing,
      officeDeskPos: OFFICE_DOOR_POS,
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

  const halfWidthX = Math.max(48, Math.ceil(maxAbsX + 16));
  return { agentSlots, workshopSlot, halfWidthX };
}

import * as THREE from 'three';

/**
 * Shared Cyber City River & Sculpted Valley Terrain Module.
 *
 * Single source of truth for:
 * - Organic meandering river spline (`createRiverCurve`)
 * - Uneven natural river width & asymmetric left/right bank profiles (`sampleRiverProfile`)
 * - Stepped, uneven carved riverbed depth (`WATER_SURFACE_Y`, shallow shoals, deep thalweg)
 * - Bridge crossing positions & guaranteed collision-free vessel patrol bounds (`computeRiverBridgeCrossings`)
 * - Sculpted undulating city/valley heightfield (`sampleTerrainHeight`) that stays strictly flat (y = 0)
 *   under all paved roads, buildings, plazas, venues, and colonies while carving the river channel
 *   and sculpting rolling hills & park berms across greenbelts and valley flanks.
 */

export const WATER_SURFACE_Y = -0.92;
export const BRIDGE_UNDERSIDE_Y = -0.10;
export const RIVER_EAST_X = 78.0;
export const RIVER_SOUTH_Z = 52.0;

export interface RiverBridgeSpec {
  id: 'main-blvd' | 'south-park' | 'riverside-bot' | 'zoo-south';
  x: number;
  z: number;
  /** Direction vehicles travel across the bridge: 'x' for E-W bridges, 'z' for N-S bridge. */
  axis: 'x' | 'z';
  /** Deck span length along the road axis (meters). */
  spanLength: number;
  /** Deck width perpendicular to the road axis (meters). */
  deckWidth: number;
  /** Closest curve parameter t in [0, 1]. */
  t: number;
}

export interface RiverProfileSample {
  t: number;
  x: number;
  z: number;
  /** Unit tangent along downstream flow. */
  tx: number;
  tz: number;
  /** Unit horizontal normal pointing to the right bank (nx = -tz, nz = tx). */
  nx: number;
  nz: number;
  /** Water half-width on left (-normal) side. */
  leftWaterHalf: number;
  /** Water half-width on right (+normal) side. */
  rightWaterHalf: number;
  /** Outer bank rim distance on left (-normal) side (includes stepped bank shelf). */
  leftBankHalf: number;
  /** Outer bank rim distance on right (+normal) side (includes stepped bank shelf). */
  rightBankHalf: number;
  /** Maximum riverbed depth below y=0 (positive number, e.g. 1.35..2.15). */
  maxDepth: number;
  /** Lateral thalweg (deepest channel) shift in [-0.35, +0.35] of water half-width. */
  thalwegShift: number;
  /** Local bend curvature signed value (positive = bending right, negative = bending left). */
  curvature: number;
}

interface FlatZoneRect {
  minX: number;
  maxX: number;
  minZ: number;
  maxZ: number;
  /** Blend margin outside the rect over which terrain transitions smoothly from flat to hilly. */
  blend: number;
}

// All paved roads, buildings, plazas, venues, colonies, zoo, park, farms, and tunnels stay strictly flat (y = 0).
const FLAT_CITY_ZONES: ReadonlyArray<FlatZoneRect> = [
  // Main Boulevard highway & twin footpaths (excluding river crossing gap, which is carved by river channel)
  { minX: -175, maxX: 70.5, minZ: -3.8, maxZ: 3.8, blend: 3.5 },
  { minX: 85.5, maxX: 290, minZ: -3.8, maxZ: 3.8, blend: 3.5 },
  // Uptown Avenue, Central Plaza, Office Campus, Master Manor, North Civic Row
  { minX: -66, maxX: 70.5, minZ: -15.2, maxZ: -2.5, blend: 4.0 },
  // South Civic Row & South Park Lane West
  { minX: -38, maxX: 70.5, minZ: 2.0, maxZ: 11.2, blend: 3.5 },
  // Midtown Central Park, Cyber Arcade & City Zoo
  { minX: -7.5, maxX: 35.0, minZ: 9.5, maxZ: 44.5, blend: 4.0 },
  // Minion Valley Colony & Expressway
  { minX: -38.5, maxX: -2.0, minZ: 8.0, maxZ: 44.5, blend: 4.0 },
  // Minion Tech Park West #2 & West Expressway
  { minX: -67.5, maxX: -40.5, minZ: 7.0, maxZ: 42.5, blend: 4.0 },
  // Helper Artisan Quarter
  { minX: -65.5, maxX: -42.5, minZ: -15.5, maxZ: -1.5, blend: 3.8 },
  // Grand Memory Library & Roastery / Coffee Lab
  { minX: -90.5, maxX: -65.5, minZ: -9.5, maxZ: 16.0, blend: 4.0 },
  // Bot Residential Heights & Parkway
  { minX: 40.5, maxX: 71.0, minZ: 8.0, maxZ: 44.0, blend: 4.0 },
  // Riverside Bot Town, Harbor Heights, East-Bank Ave & River Pier
  { minX: 82.0, maxX: 111.5, minZ: -16.2, maxZ: 38.0, blend: 4.0 },
  // Homevale Family City, Neon Fitness, Neon Amphitheater, NE Parkland (Zen Garden, Sky Observatory)
  { minX: 100.0, maxX: 161.5, minZ: -16.8, maxZ: 27.5, blend: 4.5 },
  // Town Planning Office & Soul Agent Home
  { minX: 158.0, maxX: 185.0, minZ: -11.5, maxZ: -1.0, blend: 4.0 },
  // Scout Town (East Gate District)
  { minX: 151.0, maxX: 194.0, minZ: 2.0, maxZ: 65.0, blend: 5.0 },
  // Tall Uptown Cyber Skyline & Elevated Monorail Corridor
  { minX: -70.0, maxX: 70.5, minZ: -40.5, maxZ: -14.0, blend: 5.5 },
  { minX: 85.5, maxX: 124.0, minZ: -40.5, maxZ: -14.0, blend: 5.5 },
  { minX: -175.0, maxX: 70.5, minZ: -19.0, maxZ: -14.5, blend: 3.5 },
  { minX: 85.5, maxX: 290.0, minZ: -19.0, maxZ: -14.5, blend: 3.5 },
  // Highway Tunnels at West (-104) & East (224)
  { minX: -116.0, maxX: -92.0, minZ: -10.5, maxZ: 10.5, blend: 5.0 },
  { minX: 212.0, maxX: 236.0, minZ: -10.5, maxZ: 10.5, blend: 5.0 },
  // South-East Riverbend Farmstead & Zoo South Bridge farm road (+ Bot Block 1+ south expansion pad)
  { minX: 14.5, maxX: 70.0, minZ: 56.5, maxZ: 82.0, blend: 4.5 },
  // East Bank Pastures & Apple Orchard
  { minX: 84.5, maxX: 117.5, minZ: 38.0, maxZ: 59.5, blend: 4.5 },
  // South-West Valley Crop Fields (+ Minion Block 1+ south expansion pad)
  { minX: -37.5, maxX: -6.0, minZ: 57.5, maxZ: 82.0, blend: 4.5 },
  // Bridge approach aprons (so bridge abutments meet level roads)
  { minX: 67.5, maxX: 72.5, minZ: 24.5, maxZ: 28.5, blend: 2.2 },
  { minX: 83.5, maxX: 90.0, minZ: 24.5, maxZ: 28.5, blend: 2.2 },
  { minX: 15.0, maxX: 21.0, minZ: 42.0, maxZ: 47.0, blend: 2.2 },
];

const BRIDGE_ANCHORS: ReadonlyArray<Omit<RiverBridgeSpec, 't'>> = [
  { id: 'main-blvd', x: 78.0, z: 0.0, axis: 'x', spanLength: 12.2, deckWidth: 3.4 },
  { id: 'south-park', x: 76.5, z: 8.6, axis: 'x', spanLength: 11.4, deckWidth: 3.2 },
  { id: 'riverside-bot', x: 78.0, z: 26.5, axis: 'x', spanLength: 11.8, deckWidth: 3.2 },
  { id: 'zoo-south', x: 18.0, z: RIVER_SOUTH_Z, axis: 'z', spanLength: 11.8, deckWidth: 3.6 },
];

let cachedCurve: THREE.CatmullRomCurve3 | null = null;
let cachedBridges: ReadonlyArray<RiverBridgeSpec> | null = null;
const cachedSamplesByCount = new Map<number, ReadonlyArray<RiverProfileSample>>();

/**
 * Returns the canonical meandering Cyber City river spline.
 * Passes cleanly through all 4 bridge anchors while winding organically from the NE alpine valley
 * around Bot Heights & City Zoo to the SW horizon.
 */
export function createRiverCurve(): THREE.CatmullRomCurve3 {
  if (!cachedCurve) {
    cachedCurve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(62, 0, -240),
      new THREE.Vector3(68, 0, -140),
      new THREE.Vector3(74, 0, -56),
      new THREE.Vector3(81, 0, -34),
      new THREE.Vector3(76, 0, -16),
      new THREE.Vector3(78, 0, 0),      // Main Boulevard Bridge
      new THREE.Vector3(76.5, 0, 8.6),  // South Park Lane Bridge
      new THREE.Vector3(75.2, 0, 17.2), // Gentle bend past Riverside Pier
      new THREE.Vector3(78, 0, 26.5),   // Riverside Bot Township Bridge
      new THREE.Vector3(76, 0, 41),     // Riverbend near Irrigation Waterwheel
      new THREE.Vector3(64, 0, 49.0),
      new THREE.Vector3(42, 0, 50.5),   // Clear north of Riverbend Farmstead & Windmill lane (z = 58)
      new THREE.Vector3(18, 0, RIVER_SOUTH_Z), // Zoo South Bridge
      new THREE.Vector3(-8, 0, 49.5),
      new THREE.Vector3(-36, 0, 54),
      new THREE.Vector3(-64, 0, 50),
      new THREE.Vector3(-92, 0, 56),
      new THREE.Vector3(-155, 0, 64),
      new THREE.Vector3(-240, 0, 78),
    ]);
  }
  return cachedCurve;
}

/** Finds the closest curve parameter t in [0, 1] to a world (x, z) point using coarse + golden-section refinement. */
export function findClosestCurveT(curve: THREE.CatmullRomCurve3, x: number, z: number): number {
  const steps = 400;
  let bestT = 0;
  let bestD2 = Infinity;
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    const p = curve.getPoint(t);
    const d2 = (p.x - x) * (p.x - x) + (p.z - z) * (p.z - z);
    if (d2 < bestD2) {
      bestD2 = d2;
      bestT = t;
    }
  }
  let lo = Math.max(0, bestT - 1 / steps);
  let hi = Math.min(1, bestT + 1 / steps);
  for (let iter = 0; iter < 18; iter++) {
    const m1 = lo + (hi - lo) / 3;
    const m2 = hi - (hi - lo) / 3;
    const p1 = curve.getPoint(m1);
    const p2 = curve.getPoint(m2);
    const d1 = (p1.x - x) * (p1.x - x) + (p1.z - z) * (p1.z - z);
    const d2 = (p2.x - x) * (p2.x - x) + (p2.z - z) * (p2.z - z);
    if (d1 < d2) hi = m2;
    else lo = m1;
  }
  return (lo + hi) * 0.5;
}

/** Returns all 4 bridges with their exact dynamically computed `t` along `createRiverCurve()`. */
export function getRiverBridgeCrossings(): ReadonlyArray<RiverBridgeSpec> {
  if (!cachedBridges) {
    const curve = createRiverCurve();
    cachedBridges = BRIDGE_ANCHORS.map((b) => ({
      ...b,
      t: findClosestCurveT(curve, b.x, b.z),
    }));
  }
  return cachedBridges;
}

/**
 * Computes organic uneven river width, left/right bank asymmetry, stepped bank margin,
 * and uneven thalweg depth at curve parameter `t`.
 * Narrower at bridge crossings so bridges span cleanly bank-to-bank; wider into natural coves & bends elsewhere.
 */
export function sampleRiverProfile(t: number): RiverProfileSample {
  const curve = createRiverCurve();
  const clampedT = Math.max(0, Math.min(1, t));
  const pt = curve.getPoint(clampedT);
  const tan = curve.getTangent(clampedT).normalize();
  const nx = -tan.z;
  const nz = tan.x;

  // Approximate signed curvature from neighboring tangents
  const dt = 0.008;
  const tanPrev = curve.getTangent(Math.max(0, clampedT - dt)).normalize();
  const tanNext = curve.getTangent(Math.min(1, clampedT + dt)).normalize();
  const crossY = tanPrev.x * tanNext.z - tanPrev.z * tanNext.x;
  const curvature = Math.max(-1, Math.min(1, crossY * 6.0));

  // Distance to nearest bridge in world space -> smooth pinch factor [0 = at bridge, 1 = open river]
  const bridges = getRiverBridgeCrossings();
  let bridgePinch = 1.0;
  for (const b of bridges) {
    const d = Math.hypot(pt.x - b.x, pt.z - b.z);
    if (d < 13.0) {
      const f = Math.max(0, Math.min(1, (d - 3.2) / 9.8));
      const smooth = f * f * (3 - 2 * f);
      bridgePinch = Math.min(bridgePinch, smooth);
    }
  }

  // Also keep east side slightly disciplined near Riverside Pier (x ≈ 84.8, z ≈ 14.5 -> pier edge x = 82.2)
  const pierDist = Math.hypot(pt.x - 75.5, pt.z - 14.5);
  const pierFactor = pierDist < 9.0 ? Math.max(0.25, (pierDist - 2.0) / 7.0) : 1.0;

  // Keep south bank cleanly clear of Riverbend Farmstead, Windmill & eastFarmLane (x ∈ [22, 65], z >= 57.0)
  const farmCorridorFactor =
    pt.x > 20 && pt.x < 66 && pt.z > 44 && pt.z < 58 ? 0.45 : 1.0;

  // Organic multi-harmonic width variation (natural widens at bends/pools, narrows at riffles/bridges)
  const baseHalf = 3.25;
  const wideWave =
    0.95 * Math.sin(clampedT * 29.0 + 0.7) +
    0.68 * Math.cos(clampedT * 53.0 - 1.2) +
    0.45 * Math.sin(clampedT * 97.0 + 2.4) +
    Math.abs(curvature) * 0.95; // Rivers widen naturally on sweeping bends

  // Downstream (higher t, south valley) is generally slightly broader than upstream mountain reach
  const downstreamBroaden = Math.max(0, (clampedT - 0.35) * 1.15);
  const openHalf = Math.max(2.75, Math.min(5.45, baseHalf + wideWave + downstreamBroaden));
  const waterHalf = 3.15 + (openHalf - 3.15) * bridgePinch * pierFactor * farmCorridorFactor;

  // Independent asymmetric left/right bank undulation (eliminates parallel canal look)
  const asym =
    (0.55 * Math.sin(clampedT * 41.0 + 1.9) + 0.35 * Math.cos(clampedT * 73.0 - 0.5)) *
    bridgePinch *
    pierFactor *
    farmCorridorFactor;
  const leftWaterHalf = Math.max(2.55, Math.min(5.65, waterHalf + asym));
  const rightWaterHalf = Math.max(2.55, Math.min(5.65, waterHalf - asym));

  // Stepped bank width beyond waterline (wider on gentle inner point-bars, tighter at bridge abutments & farm lane)
  const bankBase = 1.45 + 0.95 * bridgePinch * farmCorridorFactor;
  const leftBankExtra = (bankBase + Math.max(0, -curvature) * 0.75 + 0.35 * Math.sin(clampedT * 61.0)) * (farmCorridorFactor < 1 ? 0.78 : 1.0);
  const rightBankExtra = bankBase + Math.max(0, curvature) * 0.75 + 0.35 * Math.cos(clampedT * 59.0);

  // Uneven riverbed depth (pools vs. shallow riffles, recessed cleanly below WATER_SURFACE_Y = -0.92)
  const depthWave =
    0.34 * Math.sin(clampedT * 37.0 + 0.4) +
    0.22 * Math.cos(clampedT * 83.0 + 1.7) +
    Math.abs(curvature) * 0.28;
  const maxDepth = Math.max(1.58, Math.min(2.5, 1.92 + depthWave));

  // Thalweg (deepest line) shifts toward the outer cut-bank on bends
  const thalwegShift = Math.max(-0.34, Math.min(0.34, curvature * 0.28 + Math.sin(clampedT * 47.0) * 0.12));

  return {
    t: clampedT,
    x: pt.x,
    z: pt.z,
    tx: tan.x,
    tz: tan.z,
    nx,
    nz,
    leftWaterHalf,
    rightWaterHalf,
    leftBankHalf: leftWaterHalf + leftBankExtra,
    rightBankHalf: rightWaterHalf + rightBankExtra,
    maxDepth,
    thalwegShift,
    curvature,
  };
}

/** Pre-sampled river table for fast spatial queries during terrain generation & prop placement. */
export function getRiverProfileSamples(count = 260): ReadonlyArray<RiverProfileSample> {
  let arr = cachedSamplesByCount.get(count);
  if (!arr) {
    const built: RiverProfileSample[] = [];
    for (let i = 0; i <= count; i++) {
      built.push(sampleRiverProfile(i / count));
    }
    arr = built;
    cachedSamplesByCount.set(count, arr);
  }
  return arr;
}

/**
 * Evaluates the stepped, uneven riverbed elevation at cross-section lateral offset `lat` (meters along +normal)
 * for a given `RiverProfileSample`.
 * - Beyond outer bank rim: returns `null` (outside carved river channel).
 * - Inside channel: produces a natural stepped terrace shelf -> shallow shoal -> uneven deep thalweg.
 */
export function riverCrossSectionElevation(sample: RiverProfileSample, lat: number): number | null {
  const isRight = lat >= 0;
  const waterHalf = isRight ? sample.rightWaterHalf : sample.leftWaterHalf;
  const bankHalf = isRight ? sample.rightBankHalf : sample.leftBankHalf;
  const absLat = Math.abs(lat);

  if (absLat > bankHalf) return null;

  // 1. Stepped outer bank zone (between water edge and outer grassy rim)
  if (absLat > waterHalf) {
    const f = (absLat - waterHalf) / Math.max(0.01, bankHalf - waterHalf); // 0 at waterline, 1 at rim
    // Smooth two-step natural terrace profile (waterline drop -> flat-ish wet shelf -> upper bank slope -> rim)
    const shelfNoise = Math.sin(sample.t * 140.0 + (isRight ? 1.7 : -1.1)) * 0.06;
    if (f < 0.35) {
      // Waterline step up from -0.96 to -0.52
      const u = f / 0.35;
      const s = u * u * (3 - 2 * u);
      return -0.96 + s * 0.44 + shelfNoise * (1 - f);
    }
    if (f < 0.68) {
      // Gentle stepped terrace shelf (-0.52 to -0.34)
      const u = (f - 0.35) / 0.33;
      return -0.52 + u * 0.18 + shelfNoise;
    }
    // Upper bank slope up to rim (0.0)
    const u = (f - 0.68) / 0.32;
    const s = u * u * (3 - 2 * u);
    return -0.34 + s * 0.34;
  }

  // 2. Submerged riverbed: stepped shallow shoal + asymmetric deep thalweg
  // Normalize lateral coordinate across the water surface into [-1, +1]
  const uSigned = lat / Math.max(0.1, waterHalf);
  const edgeDist = 1 - Math.abs(uSigned); // 0 at bank edge, 1 at center

  // Stepped shallow shoal shelf near each bank (wider on inner point-bar)
  const isInnerBend = (isRight && sample.curvature < 0) || (!isRight && sample.curvature > 0);
  const shoalWidth = isInnerBend ? 0.34 : 0.18;

  // Distance to shifted thalweg center
  const dThalweg = Math.abs(uSigned - sample.thalwegShift) / (1 + Math.abs(sample.thalwegShift));
  const deepProfile = Math.pow(Math.max(0, 1 - dThalweg * dThalweg), 0.75);

  let bedY: number;
  if (edgeDist < shoalWidth) {
    // Shallow stepped pebble/sand shelf just below water surface (-0.96 .. -1.24)
    const u = edgeDist / shoalWidth;
    const step = u < 0.5 ? u * 0.35 : 0.175 + (u - 0.5) * 1.65;
    bedY = -0.96 - step * 0.28;
  } else {
    // Transition from shoal edge down into uneven deep thalweg
    const u = Math.min(1, (edgeDist - shoalWidth) / Math.max(0.05, 1 - shoalWidth));
    const smooth = u * u * (3 - 2 * u);
    const targetDeep = -1.24 - (sample.maxDepth - 1.24) * deepProfile;
    bedY = -1.24 + (targetDeep + 1.24) * smooth;
  }

  // Subtle submerged gravel-bar ripples
  const bedRipple =
    Math.sin(sample.t * 175.0 + uSigned * 5.2) * 0.06 +
    Math.cos(sample.t * 91.0 - uSigned * 3.4) * 0.04;
  return Math.min(-0.95, bedY + bedRipple * edgeDist);
}

/**
 * Fast query: finds the nearest river sample & signed lateral distance for any world (x, z).
 */
export function queryNearestRiver(
  x: number,
  z: number,
): { sample: RiverProfileSample; lat: number; absLat: number; dist: number } {
  const samples = getRiverProfileSamples();
  let bestIdx = 0;
  let bestD2 = Infinity;
  for (let i = 0; i < samples.length; i++) {
    const s = samples[i];
    const dx = x - s.x;
    const dz = z - s.z;
    const d2 = dx * dx + dz * dz;
    if (d2 < bestD2) {
      bestD2 = d2;
      bestIdx = i;
    }
  }
  const s = samples[bestIdx];
  const dx = x - s.x;
  const dz = z - s.z;
  const lat = dx * s.nx + dz * s.nz;
  return { sample: s, lat, absLat: Math.abs(lat), dist: Math.sqrt(bestD2) };
}

/** Smoothstep helper */
function smoothstep(edge0: number, edge1: number, x: number): number {
  const t = Math.max(0, Math.min(1, (x - edge0) / (edge1 - edge0)));
  return t * t * (3 - 2 * t);
}

/**
 * Returns `0` inside any flat city pad / road / building zone, transitioning smoothly to `1`
 * in surrounding greenbelts, parks, and valley flanks.
 */
export function cityHillMask(x: number, z: number): number {
  let mask = 1.0;
  for (let i = 0; i < FLAT_CITY_ZONES.length; i++) {
    const r = FLAT_CITY_ZONES[i];
    const dx = Math.max(r.minX - x, 0, x - r.maxX);
    const dz = Math.max(r.minZ - z, 0, z - r.maxZ);
    const d = Math.hypot(dx, dz);
    if (d === 0) return 0;
    if (d < r.blend) {
      mask = Math.min(mask, smoothstep(0, r.blend, d));
    }
  }
  return mask;
}

export interface TributarySpec {
  id: string;
  points: ReadonlyArray<[number, number]>;
  /** Half-width at upstream headwaters (meters). */
  startHalfWidth: number;
  /** Half-width at downstream confluence with the main river (meters). */
  endHalfWidth: number;
  /** Maximum depth below water surface at confluence (meters). */
  depth: number;
}

export const TRIBUTARY_SPECS: ReadonlyArray<TributarySpec> = [
  {
    // Cascades from the North-West alpine mountain range behind Uptown into the upper East River
    id: 'nw-alpine-feeder',
    points: [
      [26, -110],
      [40, -84],
      [56, -64],
      [69, -49],
      [78.5, -39],
    ],
    startHalfWidth: 1.0,
    endHalfWidth: 2.25,
    depth: 0.78,
  },
  {
    // Cascades from the North-East alpine mountain valley into the upper East River
    id: 'ne-alpine-feeder',
    points: [
      [136, -104],
      [114, -78],
      [96, -59],
      [85, -47],
      [79.2, -37],
    ],
    startHalfWidth: 0.95,
    endHalfWidth: 2.15,
    depth: 0.75,
  },
  {
    // Flows from the far South-East valley foothills between Farmstead & East Pastures into the SE Riverbend
    id: 'se-valley-tributary',
    points: [
      [112, 152],
      [96, 114],
      [83, 82],
      [74, 62],
      [67.5, 48.2],
    ],
    startHalfWidth: 1.05,
    endHalfWidth: 2.35,
    depth: 0.82,
  },
];

export interface TributarySample {
  t: number;
  x: number;
  z: number;
  tx: number;
  tz: number;
  nx: number;
  nz: number;
  waterHalf: number;
  bankHalf: number;
  waterY: number;
  bedDepth: number;
}

let cachedTributaryCurves: Map<string, THREE.CatmullRomCurve3> | null = null;
let cachedTributarySamples: Map<string, ReadonlyArray<TributarySample>> | null = null;

/** Returns snapped CatmullRomCurve3 splines for every feeding tributary (merging into the main river centerline). */
export function getTributaryCurves(): Map<string, THREE.CatmullRomCurve3> {
  if (cachedTributaryCurves) return cachedTributaryCurves;
  const map = new Map<string, THREE.CatmullRomCurve3>();
  for (const spec of TRIBUTARY_SPECS) {
    const ctrlPts = spec.points.map(([x, z]) => new THREE.Vector3(x, 0, z));
    const last = ctrlPts[ctrlPts.length - 1];
    const snap = queryNearestRiver(last.x, last.z).sample;
    last.set(snap.x, 0, snap.z);
    map.set(spec.id, new THREE.CatmullRomCurve3(ctrlPts));
  }
  cachedTributaryCurves = map;
  return map;
}

/** Returns the exact water surface Y along a feeding tributary at curve parameter t in [0, 1]. */
export function tributaryWaterYAt(t: number): number {
  // Completely level at WATER_SURFACE_Y across the lower 55% of the tributary for a flush confluence
  return WATER_SURFACE_Y + Math.max(0, 0.45 - t) * 0.28;
}

/** Pre-samples all feeding tributary streams from headwaters to their main-river confluences. */
export function getTributarySamples(segments = 96): Map<string, ReadonlyArray<TributarySample>> {
  if (cachedTributarySamples) return cachedTributarySamples;
  const curves = getTributaryCurves();
  const map = new Map<string, ReadonlyArray<TributarySample>>();
  for (const spec of TRIBUTARY_SPECS) {
    const curve = curves.get(spec.id)!;
    const list: TributarySample[] = [];
    for (let i = 0; i <= segments; i++) {
      const t = i / segments;
      const pt = curve.getPoint(t);
      const tan = curve.getTangent(t).normalize();
      const nx = -tan.z;
      const nz = tan.x;
      // Uneven organic width tapering from narrow headwaters to a naturally eroded flared trumpet mouth at the confluence!
      const baseW = spec.startHalfWidth + (spec.endHalfWidth - spec.startHalfWidth) * Math.pow(t, 0.85);
      const wobble = 0.22 * Math.sin(t * 17.0 + spec.points[0][0]) + 0.12 * Math.cos(t * 29.0);
      const mouthT = Math.max(0, (t - 0.72) / 0.28);
      const mouthFlare = 1.0 + mouthT * mouthT * (3 - 2 * mouthT) * 0.72;
      const waterHalf = Math.max(0.55, (baseW + wobble * (0.4 + 0.6 * t)) * mouthFlare);
      const bankHalf = waterHalf + 0.95 + 0.55 * t + mouthT * mouthT * 0.85;
      // Water surface smoothly meets WATER_SURFACE_Y well before the confluence for a seamless join
      const waterY = tributaryWaterYAt(t);
      const bedDepth = spec.depth * (0.55 + 0.45 * t) + 0.08 * Math.sin(t * 23.0);
      list.push({
        t,
        x: pt.x,
        z: pt.z,
        tx: tan.x,
        tz: tan.z,
        nx,
        nz,
        waterHalf,
        bankHalf,
        waterY,
        bedDepth,
      });
    }
    map.set(spec.id, list);
  }
  cachedTributarySamples = map;
  return map;
}

/** Finds nearest point on any feeding tributary stream. */
export function queryNearestTributary(
  x: number,
  z: number,
): { specId: string; sample: TributarySample; lat: number; absLat: number; dist: number } | null {
  const all = getTributarySamples();
  let best: { specId: string; sample: TributarySample; lat: number; absLat: number; dist: number } | null = null;
  let bestD2 = Infinity;
  for (const [specId, list] of all.entries()) {
    for (let i = 0; i < list.length; i++) {
      const s = list[i];
      const dx = x - s.x;
      const dz = z - s.z;
      const d2 = dx * dx + dz * dz;
      if (d2 < bestD2) {
        bestD2 = d2;
        const lat = dx * s.nx + dz * s.nz;
        best = { specId, sample: s, lat, absLat: Math.abs(lat), dist: Math.sqrt(d2) };
      }
    }
  }
  return best;
}

/** Cross-section elevation for a feeding tributary stream (stepped bank -> shallow bed). */
export function tributaryCrossSectionElevation(s: TributarySample, lat: number): number | null {
  const absLat = Math.abs(lat);
  if (absLat > s.bankHalf) return null;
  if (absLat > s.waterHalf) {
    const f = (absLat - s.waterHalf) / Math.max(0.01, s.bankHalf - s.waterHalf);
    const step = f < 0.45 ? (f / 0.45) * 0.48 : 0.48 + ((f - 0.45) / 0.55) * 0.52;
    return s.waterY - 0.04 + step * (0 - (s.waterY - 0.04));
  }
  const u = absLat / Math.max(0.1, s.waterHalf);
  const centerFactor = Math.pow(Math.max(0, 1 - u * u), 0.7);
  return s.waterY - 0.08 - s.bedDepth * centerFactor;
}

/** Builds the carved riverbed + stepped bank geometry for a single feeding tributary stream. */
export function buildTributaryBedGeometry(specId: string): THREE.BufferGeometry {
  const samples = getTributarySamples().get(specId) ?? [];
  const profileSteps = [-1.0, -0.78, -0.60, -0.30, 0.0, 0.30, 0.60, 0.78, 1.0];
  const cols = profileSteps.length;

  const positions: number[] = [];
  const colors: number[] = [];
  const uvs: number[] = [];
  const indices: number[] = [];

  const cGrassRim = new THREE.Color(0x4c8a4b);
  const cBank = new THREE.Color(0x8c7b5a);
  const cBedShallow = new THREE.Color(0x7c9076);
  const cBedDeep = new THREE.Color(0x1f4958);
  const tmp = new THREE.Color();

  for (let i = 0; i < samples.length; i++) {
    const s = samples[i];
    for (let j = 0; j < cols; j++) {
      const p = profileSteps[j];
      const absP = Math.abs(p);
      const lat =
        absP <= 0.60
          ? (p / 0.60) * s.waterHalf
          : Math.sign(p) * (s.waterHalf + ((absP - 0.60) / 0.40) * (s.bankHalf - s.waterHalf));
      const wx = s.x + s.nx * lat;
      const wz = s.z + s.nz * lat;
      let wy =
        absP >= 0.999
          ? Math.max(-0.02, sampleTerrainHeight(wx, wz) - 0.01)
          : (tributaryCrossSectionElevation(s, lat) ?? 0);

      // Merge tributary banks seamlessly into the main river channel using a broad eroded smooth-min fillet,
      // and tuck the tributary bed slightly underneath the main riverbed inside the main channel
      // so the two meshes never z-fight or leave sharp corners.
      const nearMain = queryNearestRiver(wx, wz);
      const mainWaterHalf = nearMain.lat >= 0 ? nearMain.sample.rightWaterHalf : nearMain.sample.leftWaterHalf;
      const mainBankHalf = nearMain.lat >= 0 ? nearMain.sample.rightBankHalf : nearMain.sample.leftBankHalf;
      if (nearMain.dist < mainBankHalf + 3.2) {
        const mainY = riverCrossSectionElevation(nearMain.sample, nearMain.lat);
        if (mainY !== null) {
          const tuck = 1 - smoothstep(mainWaterHalf * 0.7, mainBankHalf, nearMain.absLat);
          wy = smin(wy, mainY, 0.65) - tuck * 0.12;
        }
      }

      positions.push(wx, wy, wz);
      uvs.push((p + 1) * 0.5, s.t * 14);

      if (wy < s.waterY - 0.02) {
        const dNorm = Math.min(1, Math.max(0, (s.waterY - wy) / Math.max(0.25, s.bedDepth)));
        tmp.copy(cBedShallow).lerp(cBedDeep, dNorm);
      } else if (absP >= 0.92 && wy > -0.15) {
        tmp.copy(cGrassRim);
      } else {
        tmp.copy(cBank);
      }
      colors.push(tmp.r, tmp.g, tmp.b);
    }

    if (i < samples.length - 1) {
      const rowA = i * cols;
      const rowB = (i + 1) * cols;
      for (let j = 0; j < cols - 1; j++) {
        indices.push(rowA + j, rowA + j + 1, rowB + j);
        indices.push(rowA + j + 1, rowB + j + 1, rowB + j);
      }
    }
  }

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  geo.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  geo.setIndex(indices);
  geo.computeVertexNormals();
  return geo;
}

/** Builds the translucent flowing water ribbon for a single feeding tributary stream.
 * Trims cleanly right at the main river's waterline edge so the two translucent water surfaces
 * never double-overlap (eliminating harsh alpha seams at the confluence!).
 */
export function buildTributaryWaterGeometry(specId: string): THREE.BufferGeometry {
  const samples = getTributarySamples().get(specId) ?? [];
  const fracSteps = [-1.0, -0.55, 0.0, 0.55, 1.0];
  const cols = fracSteps.length;

  const positions: number[] = [];
  const normals: number[] = [];
  const colors: number[] = [];
  const uvs: number[] = [];
  const indices: number[] = [];

  const cEdge = new THREE.Color(0x9be7f5);
  const cMid = new THREE.Color(0x38bdf8);
  const cDeep = new THREE.Color(0x0ea5e9);
  const tmp = new THREE.Color();

  // Advance endRow until BOTH left & right water edges of the diagonal tributary have reached
  // the exact main river waterline edge (eliminating any triangular water gap on the trailing side!)
  let endRow = samples.length - 1;
  for (let i = Math.floor(samples.length * 0.5); i < samples.length; i++) {
    const s = samples[i];
    const halfW = s.waterHalf + 0.12;
    const leftX = s.x - s.nx * halfW;
    const leftZ = s.z - s.nz * halfW;
    const rightX = s.x + s.nx * halfW;
    const rightZ = s.z + s.nz * halfW;
    const nmL = queryNearestRiver(leftX, leftZ);
    const nmR = queryNearestRiver(rightX, rightZ);
    const mwL = nmL.lat >= 0 ? nmL.sample.rightWaterHalf : nmL.sample.leftWaterHalf;
    const mwR = nmR.lat >= 0 ? nmR.sample.rightWaterHalf : nmR.sample.leftWaterHalf;
    const leftIn = nmL.absLat <= mwL + 0.22 && nmL.dist < mwL + 3.0;
    const rightIn = nmR.absLat <= mwR + 0.22 && nmR.dist < mwR + 3.0;
    if (leftIn && rightIn) {
      endRow = i;
      break;
    }
  }

  // Determine which side of the main river this tributary approaches from so mouth vertices
  // always clamp cleanly to the entry shoreline (never flipping to the opposite bank!)
  const approachSample = samples[Math.max(0, endRow - 12)];
  const approachSign = queryNearestRiver(approachSample.x, approachSample.z).lat >= 0 ? 1 : -1;

  for (let i = 0; i <= endRow; i++) {
    const s = samples[i];
    // s.waterHalf already includes the organic mouthFlare carved into buildTributaryBedGeometry;
    // do NOT add a second un-carved flare here or the water ribbon will clip underneath the banks!
    const mouthFade = Math.max(0, (i - (endRow - 8)) / 8);

    for (let j = 0; j < cols; j++) {
      const f = fracSteps[j];
      const lat = f * (s.waterHalf + 0.12);
      let wx = s.x + s.nx * lat;
      let wz = s.z + s.nz * lat;

      // Clamp mouth vertices onto entry side's mw + 0.20 (2cm inside main water's mw + 0.22 edge)
      // so there is zero hairline gap and zero double-alpha overlap across all 3 confluences!
      const nm = queryNearestRiver(wx, wz);
      const mw = approachSign >= 0 ? nm.sample.rightWaterHalf : nm.sample.leftWaterHalf;
      const signedDistFromMain = nm.lat * approachSign;
      const clampedToMain = signedDistFromMain < mw + 0.2 && nm.dist < mw + 5.5;
      if (clampedToMain) {
        const targetLat = approachSign * (mw + 0.2);
        const shift = targetLat - nm.lat;
        wx += nm.sample.nx * shift;
        wz += nm.sample.nz * shift;
      }

      positions.push(wx, clampedToMain ? WATER_SURFACE_Y : s.waterY, wz);
      normals.push(0, 1, 0);
      // Northern alpine creeks flow South into the river (t: 0->1); SE valley sub-river flows South-East down-valley (1-t)
      const uvFlow = specId === 'se-valley-tributary' ? (1 - s.t) * 14 : s.t * 14;
      uvs.push((f + 1) * 0.5, uvFlow);
      if (Math.abs(f) >= 0.95 && !clampedToMain && mouthFade < 0.65) {
        tmp.copy(cEdge);
      } else {
        tmp.copy(cMid).lerp(cDeep, 1 - Math.abs(f));
      }
      colors.push(tmp.r, tmp.g, tmp.b);
    }
    if (i < endRow) {
      const rowA = i * cols;
      const rowB = (i + 1) * cols;
      for (let j = 0; j < cols - 1; j++) {
        indices.push(rowA + j, rowA + j + 1, rowB + j);
        indices.push(rowA + j + 1, rowB + j + 1, rowB + j);
      }
    }
  }

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute('normal', new THREE.Float32BufferAttribute(normals, 3));
  geo.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  geo.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  geo.setIndex(indices);
  return geo;
}

/** Smooth minimum (polynomial smin) for silky natural bank fillets at river confluences. */
function smin(a: number, b: number, k = 0.28): number {
  const h = Math.max(k - Math.abs(a - b), 0) / k;
  return Math.min(a, b) - h * h * k * 0.25;
}

/**
 * Continuous deterministic elevation of the Cyber City landscape at any world (x, z).
 * - Strictly `0` on all roads, plazas, building plots, colonies, zoo, park, and farms.
 * - Carved below `0` (down to ~`-2.15`) inside the uneven-width, stepped-depth river channel.
 * - Organic undulating hills, greenbelt berms (`0.6m–2.8m`), and rolling valley foothills (`2.5m–8.5m`) elsewhere.
 */
function computeHillHeightWithQueries(
  x: number,
  z: number,
  near: ReturnType<typeof queryNearestRiver>,
  bankHalf: number,
  nearTrib: ReturnType<typeof queryNearestTributary>,
): number {
  const mask = cityHillMask(x, z);
  if (mask <= 0.0001) return 0;

  let riverRimFade = smoothstep(bankHalf, bankHalf + 5.5, near.dist);
  if (nearTrib) {
    riverRimFade = Math.min(
      riverRimFade,
      smoothstep(nearTrib.sample.bankHalf, nearTrib.sample.bankHalf + 3.5, nearTrib.dist),
    );
  }

  const lowWave = (Math.sin(x * 0.026 + 0.6) * Math.cos(z * 0.031 - 0.4) + 1.0) * 0.5;
  const midWave =
    (Math.sin(x * 0.068 - z * 0.052 + 1.3) * Math.cos(z * 0.074 + x * 0.024) + 1.0) * 0.5;
  const fineWave = (Math.sin(x * 0.14 + z * 0.12 - 0.8) + 1.0) * 0.5;

  const northFoothill = smoothstep(-28, -72, z) * 6.2;
  const southFoothill = smoothstep(56, 118, z) * 4.4;
  const westFoothill = smoothstep(-82, -165, x) * 4.2;
  const eastFoothill = smoothstep(168, 255, x) * 4.0;
  const outerBoost = Math.max(northFoothill, southFoothill, westFoothill, eastFoothill);

  const baseUndulation = lowWave * 1.45 + midWave * 0.85 + fineWave * 0.25;
  return (baseUndulation + outerBoost * (0.45 + 0.55 * lowWave)) * mask * riverRimFade;
}

export function sampleTerrainHeight(x: number, z: number): number {
  // 1. Check main river channel carving first
  const near = queryNearestRiver(x, z);
  const bankHalf = near.lat >= 0 ? near.sample.rightBankHalf : near.sample.leftBankHalf;
  if (near.dist < bankHalf + 3.5) {
    const bedY = riverCrossSectionElevation(near.sample, near.lat);
    if (bedY !== null) {
      return bedY;
    }
  }

  // 1b. Check feeding tributary channels
  const nearTrib = queryNearestTributary(x, z);
  if (nearTrib && nearTrib.dist < nearTrib.sample.bankHalf + 1.5) {
    const tribY = tributaryCrossSectionElevation(nearTrib.sample, nearTrib.lat);
    if (tribY !== null) {
      return tribY;
    }
  }

  // 2-3. Flat city pad mask + organic hills
  return computeHillHeightWithQueries(x, z, near, bankHalf, nearTrib);
}

/**
 * Builds the sculpted, vertex-colored Cyber City valley terrain mesh.
 * Dips underneath the river corridor so the high-resolution spline-aligned riverbed mesh sits cleanly on top
 * with zero z-fighting.
 */
export function buildSculptedTerrainGeometry(): THREE.BufferGeometry {
  const width = 620;
  const depth = 500;
  const segX = 220;
  const segZ = 175;
  const centerX = 20;
  const centerZ = -20;

  const geo = new THREE.PlaneGeometry(width, depth, segX, segZ);
  geo.rotateX(-Math.PI / 2);
  geo.translate(centerX, 0, centerZ);

  const pos = geo.attributes.position;
  const colors = new Float32Array(pos.count * 3);

  const cFlatMeadow = new THREE.Color(0xffffff); // Neutral multiplier so grass texture shows naturally
  const cHillCrest = new THREE.Color(0xdbe8b8);  // Warm sunlit meadow crest
  const cHillShade = new THREE.Color(0x88b48e);  // Cool mossy valley fold
  const cFoothillRock = new THREE.Color(0x94a39a); // Rocky alpine foothill tint
  const cRiverUnder = new THREE.Color(0x3a4a3f);
  const tmp = new THREE.Color();

  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i);
    const z = pos.getZ(i);

    const near = queryNearestRiver(x, z);
    const waterHalf = near.lat >= 0 ? near.sample.rightWaterHalf : near.sample.leftWaterHalf;
    const bankHalf = near.lat >= 0 ? near.sample.rightBankHalf : near.sample.leftBankHalf;
    const nearTrib = queryNearestTributary(x, z);

    const inConfluenceZone =
      nearTrib !== null &&
      near.dist < bankHalf + 2.2 &&
      nearTrib.dist < nearTrib.sample.bankHalf + 2.2 &&
      (near.absLat < bankHalf - 0.15 || nearTrib.absLat < nearTrib.sample.bankHalf - 0.15);

    let y: number;
    if (inConfluenceZone) {
      // Depress base terrain safely below both riverbed meshes across the entire confluence junction
      // so coarse 2.8m terrain triangles can NEVER bridge across the water as a green patch!
      y = WATER_SURFACE_Y - 1.55;
      tmp.copy(cRiverUnder);
    } else if (near.absLat < waterHalf + 0.55 && near.dist < bankHalf + 2.0) {
      // Depress base terrain cleanly inside the main water channel
      const inner = 1 - smoothstep(Math.max(0.4, waterHalf - 0.8), waterHalf + 0.55, near.absLat);
      y = -0.85 - inner * 1.95;
      tmp.copy(cRiverUnder);
    } else if (near.absLat < bankHalf && near.dist < bankHalf + 2.0) {
      // Under the stepped bank zone, sit safely below the high-res spline bank mesh while keeping meadow color
      const bedY = riverCrossSectionElevation(near.sample, near.lat) ?? 0;
      y = bedY - 0.25;
      tmp.copy(cFlatMeadow);
    } else if (nearTrib && nearTrib.absLat < nearTrib.sample.waterHalf + 0.65 && nearTrib.dist < nearTrib.sample.bankHalf + 1.8) {
      // Depress base terrain cleanly below narrow tributary channels (wide enough to beat 2.8m grid bridging!)
      y = nearTrib.sample.waterY - nearTrib.sample.bedDepth - 0.95;
      tmp.copy(cRiverUnder);
    } else if (nearTrib && nearTrib.absLat < nearTrib.sample.bankHalf && nearTrib.dist < nearTrib.sample.bankHalf + 1.8) {
      const tribY = tributaryCrossSectionElevation(nearTrib.sample, nearTrib.lat) ?? 0;
      y = tribY - 0.22;
      tmp.copy(cFlatMeadow);
    } else {
      // Reuse already-computed `near` and `nearTrib` instead of re-scanning 552 river/tributary samples!
      y = computeHillHeightWithQueries(x, z, near, bankHalf, nearTrib) - 0.012;
      if (y > 4.2) {
        const f = Math.min(1, (y - 4.2) / 4.5);
        tmp.copy(cHillCrest).lerp(cFoothillRock, f);
      } else if (y > 0.12) {
        const f = Math.min(1, y / 2.8);
        const aspect = 0.5 + 0.5 * Math.sin(x * 0.05 + z * 0.04);
        tmp.copy(cFlatMeadow).lerp(aspect > 0.45 ? cHillCrest : cHillShade, f * 0.72);
      } else {
        // Subtle organic tonal variation even across flat meadow lawns
        const patch = 0.95 + 0.05 * Math.sin(x * 0.09) * Math.cos(z * 0.09);
        tmp.setRGB(patch, patch, patch);
      }
    }

    pos.setY(i, y);
    colors[i * 3] = tmp.r;
    colors[i * 3 + 1] = tmp.g;
    colors[i * 3 + 2] = tmp.b;
  }

  geo.setAttribute('color', new THREE.BufferAttribute(colors, 3));
  geo.computeVertexNormals();
  return geo;
}

/**
 * Builds the high-resolution spline-aligned carved riverbed & stepped bank mesh (1 draw call).
 * Cross-section vertices follow the exact uneven river width and stepped shelf/shoal/thalweg depth.
 */
export function buildSteppedRiverbedGeometry(longitudinalSegments = 220): THREE.BufferGeometry {
  const samples = getRiverProfileSamples(longitudinalSegments);
  // Cross-section normalized offsets from left outer rim (-1) to right outer rim (+1)
  // Negative values map across [-leftBankHalf, 0], positive across [0, +rightBankHalf].
  // Values in [-0.62, +0.62] map across the submerged water channel; outer values form the stepped bank shelves.
  const profileSteps = [
    -1.0,  // Left outer grassy rim (stitches into terrain)
    -0.88, // Left upper bank slope
    -0.78, // Left terrace shelf outer
    -0.68, // Left terrace shelf inner (wet mud/pebble step)
    -0.60, // Left waterline drop
    -0.46, // Left shallow shoal
    -0.28, // Left mid-slope
    0.0,   // Center / thalweg region
    0.28,  // Right mid-slope
    0.46,  // Right shallow shoal
    0.60,  // Right waterline drop
    0.68,  // Right terrace shelf inner
    0.78,  // Right terrace shelf outer
    0.88,  // Right upper bank slope
    1.0,   // Right outer grassy rim
  ];

  const cols = profileSteps.length;
  const positions: number[] = [];
  const colors: number[] = [];
  const uvs: number[] = [];
  const indices: number[] = [];

  const cGrassRim = new THREE.Color(0x4c8a4b);
  const cDryBank = new THREE.Color(0x9b8b65);
  const cWetShelf = new THREE.Color(0x6b5d47);
  const cShallowShoal = new THREE.Color(0x88997e);
  const cDeepBed = new THREE.Color(0x163847);
  const tmp = new THREE.Color();

  for (let i = 0; i < samples.length; i++) {
    const s = samples[i];
    for (let j = 0; j < cols; j++) {
      const p = profileSteps[j];
      const absP = Math.abs(p);
      const isRight = p >= 0;
      const waterHalf = isRight ? s.rightWaterHalf : s.leftWaterHalf;
      const bankHalf = isRight ? s.rightBankHalf : s.leftBankHalf;

      let lat: number;
      if (absP <= 0.60) {
        // Map [0, 0.60] -> [0, waterHalf]
        lat = (p / 0.60) * waterHalf;
      } else {
        // Map (0.60, 1.0] -> (waterHalf, bankHalf]
        const frac = (absP - 0.60) / 0.40;
        const mag = waterHalf + frac * (bankHalf - waterHalf);
        lat = isRight ? mag : -mag;
      }

      const wx = s.x + s.nx * lat;
      const wz = s.z + s.nz * lat;

      // Exact stepped elevation; outer rim stitches flush into terrain height
      let wy: number;
      if (absP >= 0.999) {
        wy = Math.max(-0.02, sampleTerrainHeight(wx, wz) - 0.01);
      } else {
        wy = riverCrossSectionElevation(s, lat) ?? 0;
      }

      // Carve broad, naturally eroded filleted confluence openings wherever a feeding tributary enters the main river bank
      const nearTrib = queryNearestTributary(wx, wz);
      if (nearTrib && nearTrib.dist < nearTrib.sample.bankHalf + 3.0) {
        const tribY = tributaryCrossSectionElevation(nearTrib.sample, nearTrib.lat);
        if (tribY !== null) {
          wy = smin(wy, tribY, 0.65);
        }
      }

      positions.push(wx, wy, wz);
      uvs.push((p + 1) * 0.5, s.t * 36);

      // Rich natural vertex coloring by actual carved elevation (so carved tributary mouths look wet/submerged, never grass!)
      if (wy < WATER_SURFACE_Y - 0.02) {
        const depthNorm = Math.max(0, Math.min(1, (-wy - 0.95) / 1.35));
        tmp.copy(cShallowShoal).lerp(cDeepBed, Math.pow(depthNorm, 0.75));
      } else if (wy < -0.45) {
        tmp.copy(cWetShelf);
      } else if (absP >= 0.92 && wy > -0.15) {
        tmp.copy(cGrassRim);
      } else if (absP >= 0.74 && wy > -0.35) {
        const f = Math.min(1, (absP - 0.74) / 0.18);
        tmp.copy(cDryBank).lerp(cGrassRim, f * 0.65);
      } else {
        tmp.copy(cWetShelf);
      }
      // Subtle organic pebble/silt mottling
      const mottle = 0.93 + 0.07 * Math.sin(wx * 0.9 + wz * 0.7);
      colors.push(tmp.r * mottle, tmp.g * mottle, tmp.b * mottle);
    }

    if (i < samples.length - 1) {
      const rowA = i * cols;
      const rowB = (i + 1) * cols;
      for (let j = 0; j < cols - 1; j++) {
        indices.push(rowA + j, rowA + j + 1, rowB + j);
        indices.push(rowA + j + 1, rowB + j + 1, rowB + j);
      }
    }
  }

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  geo.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  geo.setIndex(indices);
  geo.computeVertexNormals();
  return geo;
}

/**
 * Builds the variable-width translucent water surface ribbon at `WATER_SURFACE_Y`.
 * Vertex colors brighten/soften near shallow shoals and deepen over the thalweg.
 */
export function buildVariableWaterGeometry(longitudinalSegments = 220): THREE.BufferGeometry {
  const samples = getRiverProfileSamples(longitudinalSegments);
  // 5 cross-section strips so shallow edges vs deep center shade smoothly
  const fracSteps = [-1.0, -0.58, 0.0, 0.58, 1.0];
  const cols = fracSteps.length;

  const positions: number[] = [];
  const normals: number[] = [];
  const colors: number[] = [];
  const uvs: number[] = [];
  const indices: number[] = [];

  const cEdgeFoam = new THREE.Color(0x9be7f5);
  const cShallow = new THREE.Color(0x38bdf8);
  const cDeep = new THREE.Color(0x0369a1);
  const tmp = new THREE.Color();

  for (let i = 0; i < samples.length; i++) {
    const s = samples[i];
    for (let j = 0; j < cols; j++) {
      const f = fracSteps[j];
      // Extend water ribbon 0.25m past waterline into the bank slope so there is never an air gap
      const half = f >= 0 ? s.rightWaterHalf + 0.22 : s.leftWaterHalf + 0.22;
      const lat = f * half;
      const wx = s.x + s.nx * lat;
      const wz = s.z + s.nz * lat;

      positions.push(wx, WATER_SURFACE_Y, wz);
      normals.push(0, 1, 0);
      uvs.push((f + 1) * 0.5, s.t * 32);

      const bedY = riverCrossSectionElevation(s, lat) ?? WATER_SURFACE_Y;
      const depth = Math.max(0, WATER_SURFACE_Y - bedY);
      // Suppress shoreline edge foam right across feeding tributary mouths so the water merges seamlessly!
      const nearTrib = Math.abs(f) >= 0.95 ? queryNearestTributary(wx, wz) : null;
      const inTribMouth =
        nearTrib !== null &&
        nearTrib.absLat < nearTrib.sample.waterHalf + 0.85 &&
        nearTrib.dist < nearTrib.sample.bankHalf + 2.5;
      if (Math.abs(f) >= 0.95 && !inTribMouth) {
        tmp.copy(cEdgeFoam);
      } else {
        const dNorm = Math.min(1, depth / 1.35);
        tmp.copy(cShallow).lerp(cDeep, Math.pow(dNorm, 0.8));
      }
      colors.push(tmp.r, tmp.g, tmp.b);
    }

    if (i < samples.length - 1) {
      const rowA = i * cols;
      const rowB = (i + 1) * cols;
      for (let j = 0; j < cols - 1; j++) {
        indices.push(rowA + j, rowA + j + 1, rowB + j);
        indices.push(rowA + j + 1, rowB + j + 1, rowB + j);
      }
    }
  }

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute('normal', new THREE.Float32BufferAttribute(normals, 3));
  geo.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  geo.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  geo.setIndex(indices);
  return geo;
}

export interface SafeVesselRange {
  id: string;
  tMin: number;
  tMax: number;
  lateral: number;
  halfLength: number;
  /** Maximum height of vessel above WATER_SURFACE_Y (meters). */
  heightAboveWater: number;
  /** Whether this vessel passes underneath arched bridges along the full river. */
  passesUnderBridges: boolean;
}

export interface HydroDamSpec {
  t: number;
  x: number;
  z: number;
  tx: number;
  tz: number;
  nx: number;
  nz: number;
  spanWidth: number;
}

/** Returns the canonical position & orientation of the Cyber City Hydroelectric Dam in the NE Alpine Gorge. */
export function getHydroDamSpec(): HydroDamSpec {
  const s = sampleRiverProfile(0.168);
  return {
    t: s.t,
    x: s.x,
    z: s.z,
    tx: s.tx,
    tz: s.tz,
    nx: s.nx,
    nz: s.nz,
    spanWidth: s.leftBankHalf + s.rightBankHalf + 2.4,
  };
}

/**
 * Computes river patrol stretches `[tMin, tMax]`:
 * - Low-profile vessels (Cyber Water-Taxi Ferry, River Cruiser, Kayak, Ducks) pass cleanly UNDER all 4 arched
 *   bridges (`WATER_SURFACE_Y + heightAboveWater < BRIDGE_UNDERSIDE_Y` and strictly inside the central pier span)
 *   and turn smoothly downstream of the Hydroelectric Dam spillway (`t >= 0.195`)!
 * - Tall-masted Sailboat patrols the broad open South-West valley reach strictly downstream of Zoo South Bridge.
 */
export function computeSafeRiverVesselRanges(): Record<
  'ferry' | 'cruiser' | 'sailboat' | 'kayak' | 'ducks',
  SafeVesselRange
> {
  const curve = createRiverCurve();
  const bridges = getRiverBridgeCrossings();
  const bZooSouth = bridges.find((b) => b.id === 'zoo-south')!;

  const shrinkAwayFromBridge = (
    bridge: RiverBridgeSpec,
    dir: 1 | -1,
    minClearance: number,
  ): number => {
    let t = bridge.t;
    const step = 0.0015 * dir;
    for (let i = 0; i < 120; i++) {
      t = Math.max(0.02, Math.min(0.98, t + step));
      const p = curve.getPoint(t);
      if (Math.hypot(p.x - bridge.x, p.z - bridge.z) >= minClearance) {
        return t;
      }
    }
    return t;
  };

  const sailMin = shrinkAwayFromBridge(bZooSouth, 1, 9.0);

  return {
    // Full visible river run: downstream of Hydro Dam spillway -> all 4 bridges -> South-West valley (x ≈ -135)
    ferry: {
      id: 'ferry',
      tMin: 0.192,
      tMax: 0.89,
      lateral: -0.65,
      halfLength: 1.3,
      heightAboveWater: 0.56,
      passesUnderBridges: true,
    },
    // Second sleek river cruiser running the full river in the opposite lane
    cruiser: {
      id: 'cruiser',
      tMin: 0.198,
      tMax: 0.90,
      lateral: 0.65,
      halfLength: 1.15,
      heightAboveWater: 0.46,
      passesUnderBridges: true,
    },
    // Tall-masted Sailboat stays in the broad open South-West valley reach downstream of Zoo South Bridge
    sailboat: {
      id: 'sailboat',
      tMin: sailMin,
      tMax: 0.92,
      lateral: 0.75,
      halfLength: 1.0,
      heightAboveWater: 1.85,
      passesUnderBridges: false,
    },
    // Compact River Kayak gliding across the full mid-city & pier stretch right under the bridges
    kayak: {
      id: 'kayak',
      tMin: 0.22,
      tMax: 0.78,
      lateral: -0.15,
      halfLength: 0.75,
      heightAboveWater: 0.24,
      passesUnderBridges: true,
    },
    // Ducks paddling across the lower riverbend & under Zoo South Bridge
    ducks: {
      id: 'ducks',
      tMin: 0.54,
      tMax: 0.93,
      lateral: -0.85,
      halfLength: 0.35,
      heightAboveWater: 0.34,
      passesUnderBridges: true,
    },
  };
}

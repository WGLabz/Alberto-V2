import * as THREE from 'three';
import {
  ENVIRONMENT_PALETTES,
  getSurfaceBumpTexture,
  getSurfaceTexture,
  getWaterNormalTexture,
} from '../engine/LightingTheme';
import { sampleTerrainHeight } from '../world/RiverAndTerrain';
import type { PropMountContext, TimeOfDayPhase, VillageProp } from '../types';

/**
 * Generates an organic faceted low-poly mountain peak with displaced ridges,
 * asymmetric shoulders, and altitude-blended vertex colors (mossy skirt -> granite -> jagged snowline).
 */
function createNaturalMountainGeometry(
  radius: number,
  height: number,
  seed: number,
  hasSnow: boolean,
): THREE.BufferGeometry {
  const raw = new THREE.ConeGeometry(radius, height, 11, 5, false);
  raw.translate(0, height * 0.5, 0);
  const pos = raw.attributes.position;

  // Deterministic organic ridge & shoulder displacement
  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i);
    const y = pos.getY(i);
    const z = pos.getZ(i);
    const hNorm = Math.max(0, Math.min(1, y / height));
    const angle = Math.atan2(z, x);

    // Zero displacement at ground skirt so mountain sits flush; craggy ridges on slopes
    const radialScale =
      1 +
      Math.sin(angle * 3 + seed * 1.7) * 0.22 * (1 - hNorm * 0.5) +
      Math.cos(angle * 5 - seed * 2.3 + hNorm * 3.2) * 0.14 * (1 - hNorm * 0.35);
    const leanX = Math.sin(seed * 1.9) * radius * 0.16 * hNorm;
    const leanZ = Math.cos(seed * 1.3) * radius * 0.14 * hNorm;
    const ny =
      hNorm > 0.05 && hNorm < 0.96
        ? y + Math.sin(angle * 4 + hNorm * 6 + seed) * height * 0.045
        : y;

    pos.setXYZ(i, x * radialScale + leanX, ny, z * radialScale + leanZ);
  }

  const geo = raw.toNonIndexed();
  raw.dispose();
  geo.computeVertexNormals();

  // Per-vertex natural alpine coloring (grassy foothill -> granite rock -> jagged snowline)
  const gPos = geo.attributes.position;
  const colors = new Float32Array(gPos.count * 3);
  const cFoot = new THREE.Color(0x34583c);
  const cMoss = new THREE.Color(0x4a664b);
  const cRockDark = new THREE.Color(0x526071);
  const cRockLight = new THREE.Color(0x6e7d8f);
  const cSnow = new THREE.Color(0xf1f5f9);
  const tmp = new THREE.Color();

  for (let i = 0; i < gPos.count; i += 3) {
    // Average face height & angle for crisp flat-shaded per-facet natural color
    const cy = (gPos.getY(i) + gPos.getY(i + 1) + gPos.getY(i + 2)) / 3;
    const cx = (gPos.getX(i) + gPos.getX(i + 1) + gPos.getX(i + 2)) / 3;
    const cz = (gPos.getZ(i) + gPos.getZ(i + 1) + gPos.getZ(i + 2)) / 3;
    const hNorm = Math.max(0, Math.min(1, cy / height));
    const ang = Math.atan2(cz, cx);
    const snowLine = 0.66 + Math.sin(ang * 4 + seed) * 0.08 + Math.cos(ang * 2 - seed) * 0.05;
    const treeLine = 0.48 + Math.sin(ang * 3 + seed * 1.3) * 0.07;

    if (hasSnow && hNorm >= snowLine) {
      tmp.copy(cSnow);
    } else if (hNorm < treeLine * 0.6) {
      tmp.copy(cFoot).lerp(cMoss, hNorm / (treeLine * 0.6));
    } else if (hNorm < treeLine) {
      tmp.copy(cMoss).lerp(cRockDark, (hNorm - treeLine * 0.6) / (treeLine * 0.4));
    } else {
      const rockMix = ((Math.sin(ang * 3 + cy * 0.5 + seed) + 1) * 0.5) * 0.7;
      tmp.copy(cRockDark).lerp(cRockLight, rockMix);
    }
    for (let k = 0; k < 3; k++) {
      colors[(i + k) * 3] = tmp.r;
      colors[(i + k) * 3 + 1] = tmp.g;
      colors[(i + k) * 3 + 2] = tmp.b;
    }
  }
  geo.setAttribute('color', new THREE.BufferAttribute(colors, 3));
  return geo;
}

/**
 * Natural village greenery & funky boulevard landmarks:
 * - Organic broadleaf Oak trees (tapered trunks + 3 asymmetric leafy clusters w/ per-tree green shades)
 * - 3-tier varied Pine trees (staggered canopies w/ natural tilt & tint variation)
 * - Grounding bushes & low-poly mossy boulders along park borders (instanced)
 * - Plaza Crystal Fountain, Duck Pond (with swimming rubber duck), and Dev Coffee Cart
 */
export const HIGHWAY_TUNNEL_XS = [-104.0, 224.0] as const;

export class NatureProp implements VillageProp {
  readonly id = 'village-nature';
  private group = new THREE.Group();
  private spireCrystal: THREE.Mesh | null = null;
  private basinFountainArcs: THREE.Mesh[] = [];
  private basinFountainCrown: THREE.Mesh | null = null;
  private oakPuffsMesh: THREE.InstancedMesh | null = null;
  private pineTierMeshes: THREE.InstancedMesh[] = [];
  private oakLeafMat: THREE.MeshStandardMaterial | null = null;
  private pineLeafMat: THREE.MeshStandardMaterial | null = null;
  private bushMat: THREE.MeshStandardMaterial | null = null;
  private grassTuftMat: THREE.MeshStandardMaterial | null = null;
  private mountainMat: THREE.MeshStandardMaterial | null = null;
  private hillMat: THREE.MeshStandardMaterial | null = null;
  private tunnelLampMat: THREE.MeshStandardMaterial | null = null;
  private poolLightMat: THREE.MeshStandardMaterial | null = null;
  private poolGlowMat: THREE.MeshBasicMaterial | null = null;
  private fountainWaterMat: THREE.MeshStandardMaterial | null = null;
  private fountainCrystalMat: THREE.MeshStandardMaterial | null = null;
  private birdsGroup: THREE.Group | null = null;
  private birds: Array<{
    group: THREE.Group;
    wingL: THREE.Mesh;
    wingR: THREE.Mesh;
    cx: number;
    cz: number;
    rx: number;
    rz: number;
    y: number;
    speed: number;
    phase: number;
  }> = [];
  private critters: Array<{
    group: THREE.Group;
    tail?: THREE.Mesh;
    kind: 'dog' | 'bunny' | 'sheep' | 'chicken';
    cx: number;
    cz: number;
    radius: number;
    speed: number;
    phase: number;
  }> = [];
  private disposables: Array<{ dispose(): void }> = [];

  mount(ctx: PropMountContext) {
    this.group.name = 'village-nature';
    const palette = ENVIRONMENT_PALETTES[ctx.phase];
    const dummy = new THREE.Object3D();
    const color = new THREE.Color();

    // 0. Natural Sculpted Alpine Mountain Range + Rolling Grassy Foothills framing the Valley
    this.mountainMat = new THREE.MeshStandardMaterial({
      color: palette.isDarkSky ? 0x64748b : 0xffffff,
      vertexColors: true,
      flatShading: true,
      roughness: 0.86,
      metalness: 0.04,});
    this.hillMat = new THREE.MeshStandardMaterial({
      color: palette.ground,
      flatShading: true,
      roughness: 0.86,
      metalness: 0.04,});

    // Soft organic rolling hills strictly OUTSIDE the Mega Cyber-Metropolis perimeter & alpine feeder creek valleys
    const hillSpecs: Array<[number, number, number, number, number]> = [
      [-92, -58, 15, 4.2, 1.3],
      [-48, -60, 16, 4.0, 1.2],
      [6, -62, 17, 4.4, 1.2],
      [34, -63, 14, 3.8, 1.15],  // Shifted west of nw-alpine-feeder creek valley
      [126, -58, 15, 4.2, 1.25], // Shifted east of ne-alpine-feeder creek valley
      [-124, -36, 14, 3.8, 1.2],
      [148, -36, 14, 3.8, 1.2],
      [-74, 72, 15, 3.4, 1.2],
      [14, 74, 15, 3.2, 1.2],
      [112, 74, 15, 3.4, 1.2],   // Shifted east of se-valley-tributary valley
    ];
    for (let i = 0; i < hillSpecs.length; i++) {
      const [hx, hz, rad, bh, stretch] = hillSpecs[i];
      const hGeo = new THREE.SphereGeometry(rad, 9, 5, 0, Math.PI * 2, 0, Math.PI * 0.5);
      hGeo.scale(stretch, bh / rad, 0.85);
      const hill = new THREE.Mesh(hGeo, this.hillMat);
      hill.position.set(hx, -0.15, hz);
      hill.rotation.y = i * 0.8;
      this.group.add(hill);
      this.disposables.push(hGeo);
    }
    this.disposables.push(this.hillMat);

    // Sweeping 18-peak sculpted alpine range cleanly North (z <= -66) behind the tall Uptown Skyline
    // [x, z, radius, height, hasSnow]
    const mountainSpecs: Array<[number, number, number, number, boolean]> = [
      [-108, -64, 18.0, 26.5, true],
      [-78, -68, 19.0, 31.5, true],
      [-48, -70, 18.5, 30.5, true],
      [-18, -72, 20.0, 35.0, true],
      [14, -74, 21.0, 38.5, true],
      [44, -71, 19.2, 33.5, true],
      [74, -69, 19.0, 31.5, true],
      [104, -66, 18.5, 28.5, true],
      [130, -60, 17.0, 24.0, true],
      // Secondary lower shoulder ridges strictly behind the skyline (z <= -62) or far flanks (|x| >= 122)
      [-122, -44, 13.5, 16.5, false],
      [-64, -63, 13.2, 17.2, false],
      [-32, -64, 13.6, 18.0, false],
      [0, -65, 14.0, 19.0, false],
      [32, -64, 13.4, 18.0, false],
      [64, -63, 13.2, 17.4, false],
      [96, -62, 13.5, 17.6, false],
      [134, -44, 13.8, 16.8, false],
      [14, -84, 24.5, 42.5, true],
      // East Pass flanks framing the relocated East Highway Tunnel (x = 224) — clear of monorail (z = -16.8)
      [226, -44, 13.5, 17.0, false],
      [226, 34, 13.5, 17.0, false],
      [262, -48, 18.0, 24.0, true],
    ];
    for (let i = 0; i < mountainSpecs.length; i++) {
      const [mx, mz, rad, h, snow] = mountainSpecs[i];
      const peakGeo = createNaturalMountainGeometry(rad, h, i + 1.3, snow);
      const peak = new THREE.Mesh(peakGeo, this.mountainMat);
      peak.userData.noShadowCast = true;
      peak.position.set(mx, -0.15, mz);
      this.group.add(peak);
      this.disposables.push(peakGeo);
    }
    this.disposables.push(this.mountainMat);

    // 0b. Arched Stone Hillside Highway Tunnels at West & East Valley Passes (x = ±36, z = 0)
    // Cars & motorbikes pass cleanly through the open arched bore instead of clipping through hills!
    this.mountHighwayTunnels(palette);

    // Shared city clearance guard: prevents ANY tree, bush, rock, or grass tuft from clipping roads, colonies, or buildings
    const isInsideCityClearance = (x: number, z: number): boolean => {
      if (Math.abs(z) < 3.6) return true; // Main Boulevard highway
      if (Math.abs(z + 8.2) < 2.6 && x > -68 && x < 112) return true; // Uptown Ave
      if (Math.abs(z - 8.6) < 2.6 && x > -68 && x < 112) return true; // South Park Lane
      if (Math.abs(x - 78.0) < 7.0 && z > -60 && z < 60) return true; // East River channel & banks
      if (z <= -60 && Math.abs(x - (74.0 - Math.min(12, (-56 - z) * 0.065))) < 7.0) return true; // NE River extension
      if (Math.abs(z - 52.0) < 7.0 && x > -92 && x < 88) return true; // South Valley River & banks
      if (x <= -92 && Math.abs(z - (56.0 + Math.min(22, (-92 - x) * 0.14))) < 7.0) return true; // SW River extension
      if (x > 6.5 && x < 29.5 && z > 10.0 && z < 22.5) return true; // Midtown Grand Central Park
      if (x > 2.5 && x < 33.5 && z > 23.5 && z < 44.0) return true; // City Zoo & Wildlife Sanctuary
      if (x > -64.0 && x < -40.0 && z > -18.0 && z < -3.0) return true; // Helper Artisan Quarter
      if (x > -66.0 && x < -42.0 && z > 22.0 && z < 41.0) return true; // Minion Tech Park West #2
      if (Math.abs(x + 54.0) < 2.8 && z > 7.5 && z < 26.0) return true; // Minion West Expressway
      if (x > 86.0 && x < 110.0 && z > 18.0 && z < 35.0) return true; // Riverside Bot Township
      if (x > 86.0 && x < 110.0 && z > -18.5 && z < -2.5) return true; // Harbor Heights Satellite Township
      if (x > 101.0 && x < 129.0 && z > 1.5 && z < 8.0) return true; // Homevale Family City (Owner Residence)
      if (x > -90.0 && x < -66.0 && z > 1.5 && z < 14.8) return true; // Grand Memory Library Campus
      if (x > -31.2 && x < -23.8 && z > 1.8 && z < 7.6) return true; // Telegram Post Office
      if (x > 30.0 && x < 66.0 && z > 56.0 && z < 69.0) return true; // South-East Riverbend Farmstead
      if (x > 85.0 && x < 116.0 && z > 38.0 && z < 58.0) return true; // East Bank Pastures & Orchard
      if (x > -36.0 && x < -8.0 && z > 56.0 && z < 69.0) return true; // South-West Valley Crop Fields
      if (x > 152.0 && x < 192.0 && z > 1.7 && z < 64.0) return true; // Scout Town (East Gate District)
      if (x > 158.0 && x < 184.0 && z > -11.5 && z < -1.5) return true; // Town Planning Office & soul-agent home
      // Option A Outer-District Souls Director Venues & New Road Corridors
      if (x > -83.0 && x < -73.0 && z > -9.0 && z < -1.5) return true; // Roastery & Hackerspace Cafe
      if (x > 110.0 && x < 160.0 && z > -15.5 && z < -2.0) return true; // NE Parkland Drive, Zen Garden & Sky Observatory
      if (x > 132.0 && x < 149.0 && z > 1.5 && z < 10.5) return true; // Neon Fitness & East Leisure Cross St
      if (x > 124.5 && x < 140.0 && z > 9.0 && z < 26.5) return true; // Neon Amphitheater & Festival Promenade
      if (x > 80.5 && x < 89.0 && z > 9.0 && z < 19.5) return true; // Riverside Boardwalk & Fishing Pier
      if (Math.abs(z - 8.6) < 2.6 && x > 80.0 && x < 150.0) return true; // Extended South Park Lane East

      if (z > -10 && z < 10 && (Math.abs(x + 14.2) < 2.4 || Math.abs(x - 13.2) < 2.4 || Math.abs(x - 56.0) < 2.8)) return true; // Cross streets
      if (Math.abs(x + 20.0) < 2.8 && z > 7.5 && z < 26.0) return true; // Minion Valley Expressway
      if (Math.abs(x - 56.0) < 2.8 && z > 7.5 && z < 24.0) return true; // Bot Heights Parkway
      if (Math.abs(x - 98.0) < 2.8 && z > -14.0 && z < 45.0) return true; // East-Bank Satellite Avenue
      if (Math.abs(z - 26.5) < 2.5 && x > 76.0 && x < 98.0) return true; // Riverside Bot Bridge Approach
      if (Math.abs(x) < 5.0 && z > -7.2 && z < -0.5) return true; // Central Plaza
      if (x > 1.6 && x < 7.6 && z > -15.0 && z < -9.0) return true; // Hub Spire (x=4.6, z=-12.0)
      if (x > -13.8 && x < -7.2 && z > -14.0 && z < -7.5) return true; // Memory Vault
      if (x > -24.8 && x < -20.2 && z > -13.6 && z < -9.8) return true; // Westside Library
      if (x > -19.8 && x < -15.8 && z > -13.6 && z < -9.8) return true; // Village Post Office
      if (x > -3.6 && x < 1.2 && z > -13.6 && z < -9.8) return true; // Civic Art Gallery
      if (x > 19.8 && x < 23.8 && z > -13.6 && z < -9.8) return true; // Eastside Pharmacy
      if (x > 7.4 && x < 13.2 && z > -15.0 && z < -8.2) return true; // Master Manor
      if (x > 19.0 && x < 30.0 && z > -8.6 && z < -0.5) return true; // Office Campus + Approvals Beacon
      if (x > -37.2 && x < -29.2 && z > -7.2 && z < -1.0) return true; // Night Market & Ramen Bar
      if (x > -29.4 && x < -23.0 && z > -7.2 && z < -1.2) return true; // West Terrace Lofts
      if (z < -1.2 && z > -7.2 && (Math.abs(x + 18.2) < 3.5 || Math.abs(x - 17.2) < 3.2)) return true; // Cinema & Clocktower
      if (x > 23.3 && x < 29.7 && z > 13.0 && z < 19.0) return true; // Central Park Reflecting Basin
      if (x > 26.8 && x < 33.2 && z > 2.0 && z < 7.6) return true; // Lakeside Inn
      if (x > -23.8 && x < -16.8 && z > 1.5 && z < 8.0) return true; // West Playground
      if (x > -4.4 && x < 2.0 && z > 1.6 && z < 5.6) return true; // Mobility Dock & Farmer's Market
      if (z > 1.5 && z < 6.5 && (Math.abs(x - 9.4) < 2.6 || Math.abs(x - 16.4) < 2.4 || Math.abs(x + 11.0) < 2.4 || Math.abs(x - 5.6) < 2.4)) return true; // Bistro, Bakery, Bookshop, Workshop
      if (x > -6.0 && x < 2.2 && z > 10.5 && z < 17.8) return true; // Midtown Cyber Arcade
      if (x > -36.5 && x < -3.5 && z > 22.0 && z < 43.0) return true; // Minion Valley Colony
      if (x > 42.0 && x < 70.5 && z > 20.0 && z < 43.0) return true; // Bot Residential Heights
      if (Math.abs(z + 16.8) < 2.6 && x > -170 && x < 288) return true; // Elevated Monorail corridor
      if (Math.abs(z) < 9.5 && (Math.abs(x - HIGHWAY_TUNNEL_XS[0]) < 8.5 || Math.abs(x - HIGHWAY_TUNNEL_XS[1]) < 8.5)) return true; // Highway Tunnels
      if (x > 71.0 && x < 103.0 && z > -42.0 && z < -18.0) return true; // Hydro Dam, Powerhouse, Courtyard & Upper Access Road
      if (x > 108.5 && x < 115.5 && z > -24.5 && z < -3.5) return true; // Hydro Dam Scenic Road East Corridor (between Harbor Heights & Zen Garden)
      if (x > 77.0 && x < 91.5 && z > 41.5 && z < 46.5) return true; // Irrigation Waterwheel & Wooden Aqueduct Flume
      return false;
    };

    // Deterministic organic woodland density field: creates natural dense groves & open meadow clearings
    const groveNoise = (x: number, z: number): number => {
      const a = Math.sin(x * 0.055 + z * 0.032) * Math.cos(z * 0.062 - x * 0.028);
      const b = Math.sin(x * 0.13 - z * 0.11 + 1.4) * 0.5;
      return a + b;
    };
    const hash01 = (n: number): number => {
      const s = Math.sin(n * 127.1 + 311.7) * 43758.5453;
      return s - Math.floor(s);
    };

    // 1. Broadleaf Organic Oak Trees (Curated parks + Clustered Natural Woodland Groves)
    const oakCoords: Array<[number, number, number]> = (
      [
        // North foothills & behind Master Manor
        [-16.2, -12.4, 1.15],
        [-0.4, -12.4, 1.08],
        [15.2, -12.6, 1.18],
        [-21.5, -13.2, 1.24],
        [20.8, -13.0, 1.22],
        // West & East parks
        [-16.2, -7.2, 1.08],
        [-24.2, 8.8, 1.22],
        [-16.5, 11.6, 1.14],
        [29.8, -6.5, 1.22],
        [25.8, 2.6, 1.15],
        [17.2, 11.4, 1.16],
        // Midtown park belt (around Cyber Arcade & greenway between colonies)
        [12.5, 14.5, 1.2],
        [21.5, 18.8, 1.24],
        [28.5, 15.2, 1.22],
        [35.0, 19.5, 1.18],
        [8.0, 22.5, 1.24],
        [-11.5, 14.2, 1.18],
        // Curated urban boulevard & neighborhood pocket-park trees across Cyber City
        [-68.0, -5.2, 1.15],
        [-41.5, -5.2, 1.12],
        [-38.5, 5.2, 1.16],
        [-34.0, 12.5, 1.18],
        [-10.5, 12.0, 1.14],
        [-6.5, -12.6, 1.16],
        [3.5, 12.2, 1.14],
        [34.5, -5.5, 1.2],
        [39.0, 5.0, 1.18],
        [45.5, -5.0, 1.22],
        [48.5, 5.2, 1.16],
        [63.5, -5.2, 1.18],
        [65.5, 5.0, 1.2],
        [88.5, 5.0, 1.18],
        [93.5, 5.2, 1.14],
        [103.5, 12.5, 1.2],
        [114.5, 13.5, 1.22],
        [121.5, 16.5, 1.18],
        [142.5, 15.5, 1.2],
        [149.5, -5.5, 1.16],
        [154.0, 5.2, 1.18],
      ] as Array<[number, number, number]>
    ).filter(([x, z]) => !isInsideCityClearance(x, z) && sampleTerrainHeight(x, z) >= -0.15);

    // Boulevard verge shade trees with subtle organic jitter & scale diversity (not ruler-straight!)
    const rawBoulevardOaks: Array<[number, number, number]> = [
      [-89.0, -4.4, 1.1],
      [-72.0, -4.4, 1.12],
      [-64.5, 4.4, 1.14],
      [-47.0, 4.4, 1.15],
      [-41.0, 4.4, 1.12],
      [-36.5, 4.4, 1.1],
      [-24.2, 4.4, 1.08],
      [-16.2, 4.4, 1.08],
      [-6.8, 4.4, 1.1],
      [2.4, 4.6, 1.06],
      [12.8, 4.5, 1.08],
      [24.8, 4.5, 1.1],
      [35.2, 4.5, 1.14],
      [42.0, 4.5, 1.16],
      [49.0, 4.5, 1.14],
      [52.5, -4.5, 1.16],
      [60.5, -4.5, 1.14],
      [68.0, -4.5, 1.12],
      [68.0, 4.5, 1.12],
      [87.5, -4.5, 1.14],
      [93.0, -4.5, 1.12],
      [104.5, -4.5, 1.16],
      [129.0, 4.5, 1.15],
      [150.5, 4.5, 1.16],
      [161.5, 4.5, 1.14],
      [184.5, -4.5, 1.18],
      [189.0, 4.5, 1.16],
    ];
    rawBoulevardOaks.forEach(([bx, bz, bs], idx) => {
      const jx = bx + (hash01(idx * 23 + 1) - 0.5) * 0.7;
      const jz = bz + (bz > 0 ? 1 : -1) * hash01(idx * 23 + 2) * 0.55;
      const js = bs * (0.86 + hash01(idx * 23 + 3) * 0.34);
      if (!isInsideCityClearance(jx, jz) && sampleTerrainHeight(jx, jz) >= -0.15) {
        oakCoords.push([jx, jz, js]);
      }
    });

    // 4 curated shade oaks in the outer lawn corners of Grand Central Park (clear of gazebo, paths & flowerbeds)
    oakCoords.push(
      [10.2, 12.2, 1.15],
      [25.8, 12.2, 1.18],
      [10.2, 19.8, 1.16],
      [25.8, 19.8, 1.15],
    );

    // Collect outer woodland undergrowth & fallen logs alongside clustered groves
    const outerBushCoords: Array<[number, number, number]> = [];
    const outerRockCoords: Array<[number, number, number]> = [];
    const fallenLogCoords: Array<[number, number, number, number]> = [];

    // True dense inter-district forest canopy (jittered 2.8x2.6 grid filling ALL empty greenbelts between districts)
    const interDistrictPines: Array<[number, number, number, number]> = [];
    let gridIdx = 0;
    for (let gx = -122.0; gx <= 214.0; gx += 2.8) {
      for (let gz = -44.0; gz <= 70.0; gz += 2.6) {
        gridIdx++;
        const ux = gx + (hash01(gridIdx * 11 + 3) - 0.5) * 2.1;
        const uz = gz + (hash01(gridIdx * 11 + 7) - 0.5) * 1.9;
        if (isInsideCityClearance(ux, uz)) continue;
        const uy = sampleTerrainHeight(ux, uz);
        if (uy < -0.15) continue;
        // Leave only tiny natural clearings (<10% of cells) so inter-district land reads as lush continuous forest
        if (hash01(gridIdx * 19 + 5) < 0.08) continue;
        const isPine = hash01(gridIdx * 23 + 11) < 0.48 || uz < -14.0;
        const scale = 0.88 + hash01(gridIdx * 11 + 9) * 0.68;
        if (isPine) {
          interDistrictPines.push([ux, Math.max(0, uy - 0.08), uz, scale]);
        } else {
          oakCoords.push([ux, uz, scale]);
        }
        if (gridIdx % 2 === 0) {
          const bx = ux + (hash01(gridIdx * 13 + 1) - 0.5) * 1.8;
          const bz = uz + (hash01(gridIdx * 13 + 2) - 0.5) * 1.8;
          if (!isInsideCityClearance(bx, bz) && sampleTerrainHeight(bx, bz) >= -0.15) {
            outerBushCoords.push([bx, bz, 0.52 + hash01(gridIdx * 13 + 3) * 0.45]);
          }
        }
      }
    }

    // Procedurally scatter clustered broadleaf oak groves in outer valley meadows (r = 44..160)
    for (let i = 0; i < 620; i++) {
      const ang = hash01(i * 3 + 1) * Math.PI * 2;
      const rad = 44.0 + Math.pow(hash01(i * 3 + 2), 0.85) * 116.0;
      const ox = Math.cos(ang) * rad + 12.0;
      const oz = Math.sin(ang) * rad + 8.0;
      if (oz < -36.0 || oz > 86.0) continue; // Alpine pines dominate north of z = -36
      if (groveNoise(ox, oz) < -0.18) continue; // Preserve natural open meadow clearings
      if (isInsideCityClearance(ox, oz)) continue;
      if (sampleTerrainHeight(ox, oz) < -0.15) continue;
      const scale = 0.92 + hash01(i * 3 + 3) * 0.72;
      oakCoords.push([ox, oz, scale]);
      if (i % 4 === 0) {
        const bx = ox + (hash01(i * 7 + 1) - 0.5) * 2.2;
        const bz = oz + (hash01(i * 7 + 2) - 0.5) * 2.2;
        if (!isInsideCityClearance(bx, bz)) {
          outerBushCoords.push([bx, bz, 0.55 + hash01(i * 7 + 3) * 0.45]);
        }
      }
      if (i % 19 === 0 && !isInsideCityClearance(ox + 1.4, oz + 0.8)) {
        fallenLogCoords.push([
          ox + 1.4,
          oz + 0.8,
          0.85 + hash01(i * 11) * 0.55,
          hash01(i * 13) * Math.PI,
        ]);
      }
    }

    const oakTrunkGeo = new THREE.CylinderGeometry(0.11, 0.22, 1.25, 7);
    const trunkMat = new THREE.MeshStandardMaterial({
      color: 0x5b4030,
      roughness: 0.92,
      metalness: 0.02,
      bumpMap: getSurfaceBumpTexture('wood'),
      bumpScale: 0.03,
    });
    const puffGeo = new THREE.IcosahedronGeometry(0.82, 1);
    this.oakLeafMat = new THREE.MeshStandardMaterial({
      color: palette.treeColor,
      roughness: 0.88,
      metalness: 0.02,
    });

    const oakTrunks = new THREE.InstancedMesh(oakTrunkGeo, trunkMat, oakCoords.length);
    const oakPuffs = new THREE.InstancedMesh(puffGeo, this.oakLeafMat, oakCoords.length * 4);
    this.oakPuffsMesh = oakPuffs;

    oakCoords.forEach(([x, z, s], i) => {
      const baseY = Math.max(0, sampleTerrainHeight(x, z) - 0.08);
      const tiltX = ((i % 3) - 1) * 0.06;
      const tiltZ = (((i + 1) % 3) - 1) * 0.06;
      const yaw = hash01(i * 17 + 3) * Math.PI * 2;
      const cosY = Math.cos(yaw);
      const sinY = Math.sin(yaw);
      dummy.position.set(x, baseY + 0.62 * s, z);
      dummy.rotation.set(tiltX, yaw, tiltZ);
      dummy.scale.set(s, s, s);
      dummy.updateMatrix();
      oakTrunks.setMatrixAt(i, dummy.matrix);

      // 4 overlapping asymmetric foliage clusters per oak with vertical shade gradient & organic yaw/scale jitter
      const offsets: Array<[number, number, number, number, number]> = [
        [0.04, 1.88, -0.03, 0.96, 1.08], // Sunlit upper crown
        [0.48, 1.50, 0.26, 0.80, 0.94],  // Mid-east shoulder
        [-0.46, 1.54, -0.24, 0.76, 0.92], // Mid-west shoulder
        [-0.12, 1.36, 0.44, 0.68, 0.84], // Lower shaded skirt puff
      ];
      offsets.forEach(([ox, oy, oz, ps, vertShade], j) => {
        const idx = i * 4 + j;
        const jitter = 0.90 + hash01(idx * 19 + 5) * 0.22;
        const rx = ox * cosY - oz * sinY;
        const rz = ox * sinY + oz * cosY;
        dummy.position.set(x + rx * s, baseY + oy * s, z + rz * s);
        dummy.rotation.set(j * 0.45, yaw + j * 1.15, (j % 2 === 0 ? 1 : -1) * 0.25);
        dummy.scale.set(s * ps * jitter, s * ps * (0.82 + hash01(idx * 7) * 0.14), s * ps * jitter);
        dummy.updateMatrix();
        oakPuffs.setMatrixAt(idx, dummy.matrix);

        // Subtle per-cluster sunlit top / shaded underside green variation
        const luma = (0.84 + hash01(idx * 13 + 2) * 0.20) * vertShade;
        color.setRGB(luma * 0.96, Math.min(1.16, luma * 1.06), luma * 0.90);
        oakPuffs.setColorAt(idx, color);
      });
    });
    oakTrunks.instanceMatrix.needsUpdate = true;
    oakPuffs.instanceMatrix.needsUpdate = true;
    if (oakPuffs.instanceColor) oakPuffs.instanceColor.needsUpdate = true;
    this.group.add(oakTrunks, oakPuffs);
    this.disposables.push(oakTrunkGeo, trunkMat, puffGeo, this.oakLeafMat, oakTrunks, oakPuffs);

    // 2. 3-Tier Natural Pine Trees (Foothills + Outer Forest Belt + Alpine Mountain Slopes!)
    // Format: [x, baseY, z, scale]
    const pineCoords: Array<[number, number, number, number]> = (
      [
        [-26.5, -12.4, 1.25],
        [25.6, -12.4, 1.25],
        [15.4, -12.0, 1.24],
        [-25.4, 5.2, 1.3],
        [29.6, -2.6, 1.2],
        [25.2, 5.4, 1.28],
        [19.5, 13.6, 1.24],
        [16.8, 22.2, 1.2],
        [32.0, 16.5, 1.2],
        [6.5, 29.5, 1.24],
      ] as Array<[number, number, number]>
    )
      .filter(([x, z]) => !isInsideCityClearance(x, z))
      .map(([x, z, s]) => [x, Math.max(0, sampleTerrainHeight(x, z) - 0.08), z, s] as [number, number, number, number]);

    // Append dense inter-district evergreen pines collected from the jittered forest grid
    for (const p of interDistrictPines) {
      pineCoords.push(p);
    }

    // Procedurally extend dense alpine pine forest across outer foothills & northern ridges (r = 42..164)
    for (let i = 0; i < 880; i++) {
      const ang = hash01(i * 5 + 17) * Math.PI * 2;
      const rad = 42.0 + Math.pow(hash01(i * 5 + 19), 0.88) * 122.0;
      const px = Math.cos(ang) * rad + 12.0;
      const pz = Math.sin(ang) * rad + 6.0;
      if (pz < -52.0 || pz > 90.0) continue; // Alpine mountain slopes get dedicated elevation-matched pines below
      // Denser in northern foothills (pz < -12), clustered in groves elsewhere
      const threshold = pz < -12.0 ? -0.35 : -0.05;
      if (groveNoise(px + 18.0, pz - 12.0) < threshold) continue;
      if (isInsideCityClearance(px, pz)) continue;
      const py = sampleTerrainHeight(px, pz);
      if (py < -0.2) continue;
      const scale = 0.95 + hash01(i * 5 + 23) * 0.92;
      pineCoords.push([px, Math.max(0, py - 0.08), pz, scale]);
      if (i % 9 === 0) {
        const rx = px + (hash01(i * 9 + 1) - 0.5) * 2.8;
        const rz = pz + (hash01(i * 9 + 2) - 0.5) * 2.8;
        if (!isInsideCityClearance(rx, rz)) {
          outerRockCoords.push([rx, rz, 0.48 + hash01(i * 9 + 3) * 0.65]);
        }
      }
    }

    // 2b. Dense Natural Alpine Pine Timberline Forests climbing the slopes of all 18 mountains!
    for (let mIdx = 0; mIdx < mountainSpecs.length; mIdx++) {
      const [mx, mz, rad, h] = mountainSpecs[mIdx];
      const seed = mIdx + 1.3;
      const treesOnPeak = Math.round(52 + rad * 1.4);
      for (let t = 0; t < treesOnPeak; t++) {
        const k = mIdx * 97 + t * 7;
        const angle = hash01(k + 1) * Math.PI * 2;
        // Climb organically from foothill base (3% height) up to jagged alpine timberline (56% height, below snowline)
        const hNorm = 0.03 + Math.pow(hash01(k + 2), 1.25) * 0.53;
        const baseR = rad * (1 - hNorm);
        const radialScale =
          1 +
          Math.sin(angle * 3 + seed * 1.7) * 0.22 * (1 - hNorm * 0.5) +
          Math.cos(angle * 5 - seed * 2.3 + hNorm * 3.2) * 0.14 * (1 - hNorm * 0.35);
        const leanX = Math.sin(seed * 1.9) * rad * 0.16 * hNorm;
        const leanZ = Math.cos(seed * 1.3) * rad * 0.14 * hNorm;
        const tx = mx + Math.cos(angle) * baseR * radialScale + leanX;
        const tz = mz + Math.sin(angle) * baseR * radialScale + leanZ;
        if (tz > -19.5 && tz < 10.0) continue; // Keep south slopes clear of elevated monorail corridor (z = -16.8)
        const rawY = hNorm * h;
        const dispY = rawY + Math.sin(angle * 4 + hNorm * 6 + seed) * h * 0.045;
        // Root firmly into the sloped mountain surface so trunks never float
        const ty = Math.max(0, dispY - 0.5);
        // Tall lush pines on lower flanks tapering to hardy smaller spruce near rocky timberline
        const scale = (1.45 - hNorm * 1.25) * (0.82 + hash01(k + 3) * 0.48);
        pineCoords.push([tx, ty, tz, scale]);
      }
    }

    // 2c. Dense forest groves on the outer rolling foothills (elevation-matched to each dome)
    for (let hIdx = 0; hIdx < hillSpecs.length; hIdx++) {
      const [hx, hz, rad, bh, stretch] = hillSpecs[hIdx];
      const rotY = hIdx * 0.8;
      const cosR = Math.cos(rotY);
      const sinR = Math.sin(rotY);
      for (let t = 0; t < 24; t++) {
        const k = 900 + hIdx * 29 + t * 5;
        const rFrac = 0.15 + hash01(k + 1) * 0.72;
        const ang = hash01(k + 2) * Math.PI * 2;
        const lx = Math.cos(ang) * rad * rFrac * stretch;
        const lz = Math.sin(ang) * rad * rFrac * 0.85;
        const tx = hx + lx * cosR + lz * sinR;
        const tz = hz - lx * sinR + lz * cosR;
        if (isInsideCityClearance(tx, tz)) continue;
        const ty = Math.max(0, bh * Math.sqrt(Math.max(0, 1 - rFrac * rFrac)) - 0.32);
        const scale = 0.95 + hash01(k + 3) * 0.55;
        pineCoords.push([tx, ty, tz, scale]);
      }
    }

    const pineTrunkGeo = new THREE.CylinderGeometry(0.1, 0.18, 0.95, 6);
    const tier1Geo = new THREE.ConeGeometry(0.95, 1.15, 7);
    const tier2Geo = new THREE.ConeGeometry(0.74, 1.05, 7);
    const tier3Geo = new THREE.ConeGeometry(0.5, 0.95, 7);
    this.pineLeafMat = new THREE.MeshStandardMaterial({
      color: palette.treeColor,
      roughness: 0.90,
      metalness: 0.02,
    });

    const pTrunks = new THREE.InstancedMesh(pineTrunkGeo, trunkMat, pineCoords.length);
    const t1 = new THREE.InstancedMesh(tier1Geo, this.pineLeafMat, pineCoords.length);
    const t2 = new THREE.InstancedMesh(tier2Geo, this.pineLeafMat, pineCoords.length);
    const t3 = new THREE.InstancedMesh(tier3Geo, this.pineLeafMat, pineCoords.length);
    this.pineTierMeshes = [t1, t2, t3];

    pineCoords.forEach(([x, baseY, z, s], i) => {
      const leanX = ((i % 5) - 2) * 0.022;
      const leanZ = (((i + 2) % 5) - 2) * 0.022;
      const yaw = hash01(i * 29 + 1) * Math.PI * 2;
      const wJitter = 0.90 + hash01(i * 29 + 4) * 0.22;
      dummy.position.set(x, baseY + 0.48 * s, z);
      dummy.rotation.set(leanX, yaw, leanZ);
      dummy.scale.set(s, s, s);
      dummy.updateMatrix();
      pTrunks.setMatrixAt(i, dummy.matrix);

      // Slightly darker evergreen spruce tint for higher-altitude mountain pines + vertical canopy shade gradient
      const altDarken = baseY > 1.5 ? 0.86 : 1.0;
      const baseShade = (0.80 + hash01(i * 29 + 7) * 0.18) * altDarken;

      dummy.position.set(x, baseY + 1.25 * s, z);
      dummy.rotation.set(leanX * 0.6, yaw, leanZ * 0.6);
      dummy.scale.set(s * wJitter, s, s * wJitter);
      dummy.updateMatrix();
      t1.setMatrixAt(i, dummy.matrix);
      color.setRGB(baseShade * 0.80, baseShade * 0.92, baseShade * 0.86);
      t1.setColorAt(i, color);

      dummy.position.set(x, baseY + 1.92 * s, z);
      dummy.rotation.set(leanX * 0.8, yaw + 0.62, leanZ * 0.8);
      dummy.scale.set(s * (0.94 + hash01(i * 29 + 11) * 0.16), s, s * (0.94 + hash01(i * 29 + 13) * 0.16));
      dummy.updateMatrix();
      t2.setMatrixAt(i, dummy.matrix);
      color.setRGB(baseShade * 0.88, baseShade * 1.01, baseShade * 0.94);
      t2.setColorAt(i, color);

      dummy.position.set(x, baseY + 2.52 * s, z);
      dummy.rotation.set(leanX, yaw + 1.24, leanZ);
      dummy.scale.set(s, s * (0.94 + hash01(i * 29 + 17) * 0.16), s);
      dummy.updateMatrix();
      t3.setMatrixAt(i, dummy.matrix);
      color.setRGB(baseShade * 0.96, Math.min(1.14, baseShade * 1.10), baseShade * 1.00);
      t3.setColorAt(i, color);
    });
    for (const m of [pTrunks, t1, t2, t3]) {
      m.instanceMatrix.needsUpdate = true;
      if (m.instanceColor) m.instanceColor.needsUpdate = true;
      this.group.add(m);
    }
    this.disposables.push(pineTrunkGeo, tier1Geo, tier2Geo, tier3Geo, this.pineLeafMat, pTrunks, t1, t2, t3);

    // 3. Low Bushes, Mossy Boulders & Fallen Logs grounding the trees & outer forest (3 instanced draw calls)
    const bushCoords: Array<[number, number, number]> = (
      [
        [-12.2, -10.8, 0.65],
        [-5.6, -11.2, 0.58],
        [6.1, -11.2, 0.62],
        [12.8, -10.9, 0.7],
        [-3.4, 5.2, 0.48],
        [4.2, 6.9, 0.52],
        [-11.8, 6.9, 0.62],
        [11.4, 6.9, 0.6],
        [-8.5, 7.1, 0.54],
        [8.5, 7.1, 0.52],
        ...outerBushCoords,
      ] as Array<[number, number, number]>
    ).filter(([x, z]) => !isInsideCityClearance(x, z));
    const bushGeo = new THREE.DodecahedronGeometry(0.55, 0);
    this.bushMat = new THREE.MeshStandardMaterial({
      color: palette.treeColor,
      roughness: 0.88,
      metalness: 0.02,
    });
    const bushes = new THREE.InstancedMesh(bushGeo, this.bushMat, bushCoords.length);
    bushCoords.forEach(([x, z, s], i) => {
      const baseY = Math.max(0, sampleTerrainHeight(x, z) - 0.06);
      dummy.position.set(x, baseY + 0.24 * s, z);
      dummy.rotation.set(0, i * 1.4, 0);
      dummy.scale.set(s * 1.25, s * 0.72, s);
      dummy.updateMatrix();
      bushes.setMatrixAt(i, dummy.matrix);
      const bShade = 0.84 + (i % 5) * 0.06;
      color.setRGB(bShade * 0.92, Math.min(1.1, bShade * 1.04), bShade * 0.88);
      bushes.setColorAt(i, color);
    });
    bushes.instanceMatrix.needsUpdate = true;
    if (bushes.instanceColor) bushes.instanceColor.needsUpdate = true;
    this.group.add(bushes);

    const rockCoords: Array<[number, number, number]> = (
      [
        [-16.4, -10.2, 0.55],
        [15.4, -10.2, 0.5],
        [-3.6, 6.2, 0.4],
        [4.3, 6.2, 0.38],
        [-11.4, 7.2, 0.48],
        [11.4, 7.2, 0.52],
        ...outerRockCoords,
      ] as Array<[number, number, number]>
    ).filter(([x, z]) => !isInsideCityClearance(x, z));
    const rockGeo = new THREE.DodecahedronGeometry(0.45, 0);
    const rockMat = new THREE.MeshStandardMaterial({
      color: 0x64748b,
      roughness: 0.92,
      metalness: 0.02,
      bumpMap: getSurfaceBumpTexture('stone'),
      bumpScale: 0.03,
    });
    const rocks = new THREE.InstancedMesh(rockGeo, rockMat, rockCoords.length);
    rockCoords.forEach(([x, z, s], i) => {
      const baseY = Math.max(0, sampleTerrainHeight(x, z) - 0.05);
      dummy.position.set(x, baseY + 0.16 * s, z);
      dummy.rotation.set(i * 0.5, i * 1.1, i * 0.3);
      dummy.scale.set(s * 1.3, s * 0.68, s);
      dummy.updateMatrix();
      rocks.setMatrixAt(i, dummy.matrix);
    });
    rocks.instanceMatrix.needsUpdate = true;
    this.group.add(rocks);
    this.disposables.push(bushGeo, this.bushMat, rockGeo, rockMat, bushes, rocks);

    if (fallenLogCoords.length > 0) {
      const logGeo = new THREE.CylinderGeometry(0.14, 0.18, 1.9, 6);
      logGeo.rotateZ(Math.PI / 2);
      const logs = new THREE.InstancedMesh(logGeo, trunkMat, fallenLogCoords.length);
      fallenLogCoords.forEach(([lx, lz, ls, lyaw], i) => {
        const baseY = Math.max(0, sampleTerrainHeight(lx, lz) - 0.04);
        dummy.position.set(lx, baseY + 0.14 * ls, lz);
        dummy.rotation.set(0, lyaw, 0);
        dummy.scale.set(ls, ls, ls);
        dummy.updateMatrix();
        logs.setMatrixAt(i, dummy.matrix);
      });
      logs.instanceMatrix.needsUpdate = true;
      this.group.add(logs);
      this.disposables.push(logGeo, logs);
    }

    // 3b. Instanced 3D Green Grass Tufts scattered across the wider valley lawn (1 draw call!)
    const tuftGeo = new THREE.ConeGeometry(0.11, 0.34, 4);
    this.grassTuftMat = new THREE.MeshStandardMaterial({
      color: palette.ground,
      roughness: 0.90,
      metalness: 0.02,
    });
    const tuftPositions: Array<[number, number, number]> = [];
    for (let i = 0; i < 1200 && tuftPositions.length < 520; i++) {
      const gx = -76.0 + hash01(i * 41 + 3) * 212.0;
      const gz = -30.0 + hash01(i * 41 + 7) * 88.0;
      // Skip all roads, plazas, fountains, pools, playgrounds, colonies, and civic/venue footprints
      if (isInsideCityClearance(gx, gz)) continue;
      if (sampleTerrainHeight(gx, gz) < -0.1) continue;
      if (gx > -7.1 && gx < -4.1 && gz > -4.9 && gz < -1.9) continue; // Fountain clearance
      tuftPositions.push([gx, gz, 0.72 + hash01(i * 41 + 11) * 0.62]);
    }
    const grassTufts = new THREE.InstancedMesh(tuftGeo, this.grassTuftMat, tuftPositions.length);
    grassTufts.userData.noShadowCast = true;
    tuftPositions.forEach(([x, z, s], i) => {
      const baseY = Math.max(0, sampleTerrainHeight(x, z) - 0.03);
      dummy.position.set(x, baseY + 0.14 * s, z);
      dummy.rotation.set(((i % 3) - 1) * 0.12, i * 1.1, (((i + 1) % 3) - 1) * 0.12);
      dummy.scale.set(s, s, s);
      dummy.updateMatrix();
      grassTufts.setMatrixAt(i, dummy.matrix);
      const v = 0.88 + (i % 4) * 0.09;
      color.setRGB(v * 0.85, Math.min(1.25, v * 1.15), v * 0.8);
      grassTufts.setColorAt(i, color);
    });
    grassTufts.instanceMatrix.needsUpdate = true;
    if (grassTufts.instanceColor) grassTufts.instanceColor.needsUpdate = true;
    this.group.add(grassTufts);
    this.disposables.push(tuftGeo, this.grassTuftMat, grassTufts);

    // 3c. Scattered Wildflower Meadow Clusters dotting sculpted greenbelts, parks & hills (1 instanced draw call!)
    const flowerPositions: Array<[number, number, number]> = [];
    for (let i = 0; i < 460 && flowerPositions.length < 240; i++) {
      const fx = -98.0 + hash01(i * 31 + 2) * 296.0;
      const fz = -38.0 + hash01(i * 31 + 5) * 104.0;
      if (isInsideCityClearance(fx, fz)) continue;
      if (sampleTerrainHeight(fx, fz) < -0.1) continue;
      flowerPositions.push([fx, fz, 0.75 + hash01(i * 31 + 9) * 0.65]);
    }
    if (flowerPositions.length > 0) {
      const flowerGeo = new THREE.DodecahedronGeometry(0.14, 0);
      const flowerMat = new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.86, metalness: 0.04 });
      const flowerPalette = [0xfacc15, 0xf472b6, 0xc084fc, 0xfb923c, 0xfef08a, 0x7dd3fc];
      const flowers = new THREE.InstancedMesh(flowerGeo, flowerMat, flowerPositions.length);
      flowers.userData.noShadowCast = true;
      flowerPositions.forEach(([x, z, s], i) => {
        const baseY = Math.max(0, sampleTerrainHeight(x, z));
        dummy.position.set(x, baseY + 0.12 * s, z);
        dummy.rotation.set(0, i * 1.3, 0);
        dummy.scale.set(s * 1.1, s * 0.75, s);
        dummy.updateMatrix();
        flowers.setMatrixAt(i, dummy.matrix);
        color.setHex(flowerPalette[i % flowerPalette.length]);
        flowers.setColorAt(i, color);
      });
      flowers.instanceMatrix.needsUpdate = true;
      if (flowers.instanceColor) flowers.instanceColor.needsUpdate = true;
      this.group.add(flowers);
      this.disposables.push(flowerGeo, flowerMat, flowers);
    }

    // 4. Plaza Crystal Fountain (West HQ shoulder — clean clearance from West Perimeter Walkway at x = -3.8)
    const fountain = new THREE.Group();
    fountain.position.set(-6.1, 0, -4.1);

    const basinGeo = new THREE.CylinderGeometry(1.05, 1.2, 0.35, 12);
    const basinMat = new THREE.MeshStandardMaterial({
      color: 0x475569,
      roughness: 0.85,
      metalness: 0.04,
      bumpMap: getSurfaceBumpTexture('stone'),
      bumpScale: 0.025,
    });
    const basin = new THREE.Mesh(basinGeo, basinMat);
    basin.position.y = 0.18;
    fountain.add(basin);

    const waterGeo = new THREE.CylinderGeometry(0.88, 0.88, 0.08, 12);
    const waterMat = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x0284c7,
      emissiveIntensity: palette.isDarkSky ? 0.45 : 0.06,
      roughness: 0.14,
      metalness: 0.18,
      normalMap: getWaterNormalTexture(),
      normalScale: new THREE.Vector2(0.35, 0.35),
    });
    this.fountainWaterMat = waterMat;
    const water = new THREE.Mesh(waterGeo, waterMat);
    water.position.y = 0.36;
    fountain.add(water);

    const spireGeo = new THREE.OctahedronGeometry(0.35, 0);
    const spireMat = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x38bdf8,
      emissiveIntensity: palette.isDarkSky ? 0.95 : 0.14,
      roughness: 0.22,
      metalness: 0.25,
    });
    this.fountainCrystalMat = spireMat;
    this.spireCrystal = new THREE.Mesh(spireGeo, spireMat);
    this.spireCrystal.position.y = 1.15;
    fountain.add(this.spireCrystal);

    this.group.add(fountain);
    this.disposables.push(basinGeo, basinMat, waterGeo, waterMat, spireGeo, spireMat);

    // 5. Civic Reflecting Basin (Central Park East Lawn at x = 26.5, z = 16.0, architectural stone coping & dusk/night LEDs)
    const pond = new THREE.Group();
    pond.position.set(26.5, 0, 16.0);

    const pondRimGeo = new THREE.BoxGeometry(3.4, 0.24, 2.6);
    const pondRim = new THREE.Mesh(pondRimGeo, basinMat);
    pondRim.position.y = 0.1;
    pond.add(pondRim);

    const pondWaterGeo = new THREE.BoxGeometry(2.86, 0.14, 2.06);
    const pondWater = new THREE.Mesh(pondWaterGeo, waterMat);
    pondWater.position.y = 0.16;
    pond.add(pondWater);

    // Underwater aqua LED strip lights + soft surface glow (off/subtle in day, brightens at dusk/night)
    this.poolLightMat = new THREE.MeshStandardMaterial({
      color: 0x7dd3fc,
      emissive: 0x38bdf8,
      emissiveIntensity: palette.isDarkSky ? 1.35 : 0.08,
      roughness: 0.28,
      metalness: 0.12,
    });
    const ledHGeo = new THREE.BoxGeometry(2.74, 0.05, 0.05);
    const ledN = new THREE.Mesh(ledHGeo, this.poolLightMat);
    ledN.position.set(0, 0.21, -0.98);
    const ledS = new THREE.Mesh(ledHGeo, this.poolLightMat);
    ledS.position.set(0, 0.21, 0.98);
    const ledVGeo = new THREE.BoxGeometry(0.05, 0.05, 1.92);
    const ledW = new THREE.Mesh(ledVGeo, this.poolLightMat);
    ledW.position.set(-1.38, 0.21, 0);
    const ledE = new THREE.Mesh(ledVGeo, this.poolLightMat);
    ledE.position.set(1.38, 0.21, 0);
    pond.add(ledN, ledS, ledW, ledE);

    const poolGlowGeo = new THREE.PlaneGeometry(4.2, 3.3);
    this.poolGlowMat = new THREE.MeshBasicMaterial({
      color: 0x38bdf8,
      transparent: true,
      opacity: palette.isDarkSky ? 0.2 : 0.0,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    const poolGlow = new THREE.Mesh(poolGlowGeo, this.poolGlowMat);
    poolGlow.rotation.x = -Math.PI / 2;
    poolGlow.position.y = 0.24;
    pond.add(poolGlow);

    // Sleek Neo-Civic stone & slate architectural corner bollards + low glass parapet
    const fencePostGeo = new THREE.BoxGeometry(0.14, 0.46, 0.14);
    const fencePostMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.45, metalness: 0.5 });
    const wireMat = new THREE.MeshStandardMaterial({
      color: 0x93c5fd,
      transparent: true,
      opacity: 0.28,
      roughness: 0.12,
      metalness: 0.25,
    });
    const cornerOrbGeo = new THREE.BoxGeometry(0.16, 0.06, 0.16);
    const fx = 1.72;
    const fz = 1.32;
    const postPositions: Array<[number, number, boolean]> = [
      [-fx, -fz, true],
      [fx, -fz, true],
      [-fx, fz, true],
      [fx, fz, true],
    ];
    for (const [px, pz, isCorner] of postPositions) {
      const post = new THREE.Mesh(fencePostGeo, fencePostMat);
      post.position.set(px, 0.23, pz);
      pond.add(post);
      if (isCorner) {
        const orb = new THREE.Mesh(cornerOrbGeo, this.poolLightMat);
        orb.position.set(px, 0.49, pz);
        pond.add(orb);
      }
    }
    const wireHGeo = new THREE.BoxGeometry(fx * 2, 0.28, 0.04);
    const wireVGeo = new THREE.BoxGeometry(0.04, 0.28, fz * 2);
    const wN = new THREE.Mesh(wireHGeo, wireMat);
    wN.position.set(0, 0.3, -fz);
    const wS = new THREE.Mesh(wireHGeo, wireMat);
    wS.position.set(0, 0.3, fz);
    const wW = new THREE.Mesh(wireVGeo, wireMat);
    wW.position.set(-fx, 0.3, 0);
    const wE = new THREE.Mesh(wireVGeo, wireMat);
    wE.position.set(fx, 0.3, 0);
    pond.add(wN, wS, wW, wE);

    // Sculptural tiered stone & architectural bronze water fountain with gentle animated water arcs
    const sculpture = new THREE.Group();
    sculpture.position.set(0, 0.22, 0);
    const bronzeMat = new THREE.MeshStandardMaterial({
      color: 0x926c48,
      roughness: 0.36,
      metalness: 0.72,
    });
    const fountainStoneMat = new THREE.MeshStandardMaterial({
      color: 0x64748b,
      roughness: 0.86,
      metalness: 0.04,
      bumpMap: getSurfaceBumpTexture('stone'),
      bumpScale: 0.025,
    });
    const arcWaterMat = new THREE.MeshStandardMaterial({
      color: 0xbae6fd,
      emissive: 0x38bdf8,
      emissiveIntensity: palette.isDarkSky ? 0.55 : 0.10,
      transparent: true,
      opacity: 0.72,
      roughness: 0.12,
      metalness: 0.15,
    });
    const plinthGeo = new THREE.CylinderGeometry(0.46, 0.54, 0.18, 12);
    const plinth = new THREE.Mesh(plinthGeo, fountainStoneMat);
    plinth.position.y = 0.09;
    const stemGeo = new THREE.CylinderGeometry(0.11, 0.16, 0.62, 10);
    const stem = new THREE.Mesh(stemGeo, bronzeMat);
    stem.position.y = 0.42;
    const lowerBowlGeo = new THREE.CylinderGeometry(0.52, 0.24, 0.14, 14);
    const lowerBowl = new THREE.Mesh(lowerBowlGeo, fountainStoneMat);
    lowerBowl.position.y = 0.44;
    const upperBowlGeo = new THREE.CylinderGeometry(0.30, 0.14, 0.11, 12);
    const upperBowl = new THREE.Mesh(upperBowlGeo, bronzeMat);
    upperBowl.position.y = 0.74;
    const finialGeo = new THREE.SphereGeometry(0.08, 10, 8);
    const finial = new THREE.Mesh(finialGeo, bronzeMat);
    finial.position.y = 0.86;
    const crownGeo = new THREE.CylinderGeometry(0.05, 0.025, 0.24, 8);
    this.basinFountainCrown = new THREE.Mesh(crownGeo, arcWaterMat);
    this.basinFountainCrown.position.y = 0.98;
    sculpture.add(plinth, stem, lowerBowl, upperBowl, finial, this.basinFountainCrown);

    // 4 graceful arching water jets radiating from the upper bowl into the reflecting pool
    const arcGeo = new THREE.TorusGeometry(0.42, 0.022, 6, 14, Math.PI * 0.72);
    this.basinFountainArcs = [];
    for (let i = 0; i < 4; i++) {
      const ang = (i * Math.PI) / 2 + Math.PI / 4;
      const arc = new THREE.Mesh(arcGeo, arcWaterMat);
      arc.position.set(Math.cos(ang) * 0.42, 0.56, Math.sin(ang) * 0.42);
      arc.rotation.y = -ang;
      arc.rotation.z = 0.18;
      sculpture.add(arc);
      this.basinFountainArcs.push(arc);
    }
    pond.add(sculpture);

    this.group.add(pond);
    this.disposables.push(
      pondRimGeo,
      pondWaterGeo,
      this.poolLightMat,
      ledHGeo,
      ledVGeo,
      poolGlowGeo,
      this.poolGlowMat,
      fencePostGeo,
      fencePostMat,
      wireMat,
      cornerOrbGeo,
      wireHGeo,
      wireVGeo,
      bronzeMat,
      fountainStoneMat,
      arcWaterMat,
      plinthGeo,
      stemGeo,
      lowerBowlGeo,
      upperBowlGeo,
      finialGeo,
      crownGeo,
      arcGeo,
    );

    // 6. Cozy Dev Coffee Cart on Boulevard South-East corner (clear of Pool path & Workshop)
    const cart = new THREE.Group();
    cart.position.set(2.85, 0, 3.30);
    cart.rotation.y = Math.PI - 0.3;

    const cartBodyGeo = new THREE.BoxGeometry(1.15, 0.72, 0.65);
    const cartBodyMat = new THREE.MeshStandardMaterial({ color: 0x7c2d12, roughness: 0.86, metalness: 0.04 });
    const cartBody = new THREE.Mesh(cartBodyGeo, cartBodyMat);
    cartBody.position.y = 0.42;
    cart.add(cartBody);

    const cartRoofGeo = new THREE.BoxGeometry(1.3, 0.12, 0.85);
    const cartRoofMat = new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.86, metalness: 0.04 });
    const cartRoof = new THREE.Mesh(cartRoofGeo, cartRoofMat);
    cartRoof.position.y = 1.38;
    cart.add(cartRoof);

    const poleGeo = new THREE.CylinderGeometry(0.03, 0.03, 0.7, 6);
    const poleMat = new THREE.MeshStandardMaterial({ color: 0xe2e8f0, roughness: 0.86, metalness: 0.04 });
    const p1 = new THREE.Mesh(poleGeo, poleMat);
    p1.position.set(-0.52, 1.05, 0.28);
    const p2 = new THREE.Mesh(poleGeo, poleMat);
    p2.position.set(0.52, 1.05, 0.28);
    cart.add(p1, p2);

    const cupGeo = new THREE.CylinderGeometry(0.14, 0.1, 0.22, 8);
    const cupMat = new THREE.MeshStandardMaterial({
      color: 0xfef3c7,
      emissive: 0xf59e0b,
      emissiveIntensity: 0.5,
      roughness: 0.86,
      metalness: 0.04,});
    const cup = new THREE.Mesh(cupGeo, cupMat);
    cup.position.y = 1.55;
    cart.add(cup);

    this.group.add(cart);
    this.disposables.push(
      cartBodyGeo,
      cartBodyMat,
      cartRoofGeo,
      cartRoofMat,
      poleGeo,
      poleMat,
      cupGeo,
      cupMat,
    );

    // 7. Wooden Park Benches (Central Lawn, East Pool Viewing Apron, West Playground, Fountain Plaza)
    const benchWoodMat = new THREE.MeshStandardMaterial({ color: 0x78350f, roughness: 0.86, metalness: 0.04 });
    const benchLegMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.86, metalness: 0.04 });
    const bSeatGeo = new THREE.BoxGeometry(1.15, 0.07, 0.36);
    const bBackGeo = new THREE.BoxGeometry(1.15, 0.28, 0.06);
    const bLegGeo = new THREE.BoxGeometry(0.08, 0.28, 0.3);
    const benchSpecs: Array<[number, number, number]> = [
      [0.8, 3.3, Math.PI],         // Central South Park Lawn facing Boulevard
      [23.6, 4.4, -Math.PI / 2],   // East Lakeside Pool side bench (clear of Pool Access Road & Apron)
      [-16.9, 5.4, -Math.PI / 2],  // West Playground bench (clear of Playground border & parking)
      [-6.1, -2.68, Math.PI],      // Plaza Fountain bench on outer edge of North Footpath facing Fountain
    ];
    for (const [bx, bz, rot] of benchSpecs) {
      const b = new THREE.Group();
      b.position.set(bx, 0, bz);
      b.rotation.y = rot;
      const seat = new THREE.Mesh(bSeatGeo, benchWoodMat);
      seat.position.y = 0.28;
      const back = new THREE.Mesh(bBackGeo, benchWoodMat);
      back.position.set(0, 0.44, -0.15);
      const l1 = new THREE.Mesh(bLegGeo, benchLegMat);
      l1.position.set(-0.44, 0.14, 0);
      const l2 = new THREE.Mesh(bLegGeo, benchLegMat);
      l2.position.set(0.44, 0.14, 0);
      b.add(seat, back, l1, l2);
      this.group.add(b);
    }
    this.disposables.push(benchWoodMat, benchLegMat, bSeatGeo, bBackGeo, bLegGeo);

    // 8. Daytime Soaring Flock of Birds (visible dawn/day/dusk, roosting at night!)
    this.birdsGroup = new THREE.Group();
    this.birdsGroup.visible = ctx.phase !== 'night';
    const birdBodyGeo = new THREE.BoxGeometry(0.14, 0.08, 0.28);
    const birdWingGeo = new THREE.BoxGeometry(0.32, 0.03, 0.14);
    const birdMat = new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.86, metalness: 0.04 });
    const birdSpecs: Array<[number, number, number, number, number, number]> = [
      [-6, -8, 12, 7, 8.8, 0.32],
      [-4, -6, 13, 8, 9.4, 0.29],
      [8, -10, 14, 7, 10.2, 0.26],
      [12, 2, 10, 6, 8.4, 0.34],
      [-14, 1, 11, 6, 9.0, 0.31],
      [0, -14, 16, 8, 11.0, 0.24],
    ];
    birdSpecs.forEach(([cx, cz, rx, rz, y, speed], idx) => {
      const bg = new THREE.Group();
      const bBody = new THREE.Mesh(birdBodyGeo, birdMat);
      const wingL = new THREE.Mesh(birdWingGeo, birdMat);
      wingL.position.set(-0.18, 0.02, 0);
      const wingR = new THREE.Mesh(birdWingGeo, birdMat);
      wingR.position.set(0.18, 0.02, 0);
      bg.add(bBody, wingL, wingR);
      this.birdsGroup!.add(bg);
      this.birds.push({ group: bg, wingL, wingR, cx, cz, rx, rz, y, speed, phase: idx * 1.15 });
    });
    this.group.add(this.birdsGroup);
    this.disposables.push(birdBodyGeo, birdWingGeo, birdMat);

    // 9. Friendly Village Animals (1 Park Dog + 2 Meadow Bunnies + 2 Grazing Sheep — clear of all roads & water!)
    const dogMat = new THREE.MeshStandardMaterial({ color: 0xb45309, roughness: 0.86, metalness: 0.04 });
    const earMat = new THREE.MeshStandardMaterial({ color: 0x78350f, roughness: 0.86, metalness: 0.04 });
    const dogGroup = new THREE.Group();
    const dBodyGeo = new THREE.BoxGeometry(0.24, 0.2, 0.44);
    const dHeadGeo = new THREE.BoxGeometry(0.2, 0.18, 0.2);
    const dLegGeo = new THREE.BoxGeometry(0.06, 0.16, 0.06);
    const dTailGeo = new THREE.BoxGeometry(0.05, 0.16, 0.05);
    const dBody = new THREE.Mesh(dBodyGeo, dogMat);
    dBody.position.y = 0.22;
    const dHead = new THREE.Mesh(dHeadGeo, dogMat);
    dHead.position.set(0, 0.32, 0.24);
    const dTail = new THREE.Mesh(dTailGeo, earMat);
    dTail.position.set(0, 0.32, -0.22);
    dTail.rotation.x = -0.5;
    for (const [lx, lz] of [
      [-0.08, 0.14],
      [0.08, 0.14],
      [-0.08, -0.14],
      [0.08, -0.14],
    ]) {
      const leg = new THREE.Mesh(dLegGeo, earMat);
      leg.position.set(lx, 0.08, lz);
      dogGroup.add(leg);
    }
    dogGroup.add(dBody, dHead, dTail);
    this.group.add(dogGroup);
    this.critters.push({
      group: dogGroup,
      tail: dTail,
      kind: 'dog',
      cx: 0.4,
      cz: 6.4,
      radius: 0.9,
      speed: 0.55,
      phase: 0,
    });

    // 2 Grazing Fluffy Sheep in the West & East Meadows
    const woolMat = new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.86, metalness: 0.04 });
    const faceMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.86, metalness: 0.04 });
    const sBodyGeo = new THREE.BoxGeometry(0.42, 0.34, 0.56);
    const sHeadGeo = new THREE.BoxGeometry(0.22, 0.22, 0.24);
    const sheepPlots: Array<[number, number, number]> = [
      [-15.8, 6.4, 0.0],
      [25.4, 5.8, 2.1],
    ];
    for (const [sx, sz, ph] of sheepPlots) {
      const sg = new THREE.Group();
      const sb = new THREE.Mesh(sBodyGeo, woolMat);
      sb.position.y = 0.34;
      const sh = new THREE.Mesh(sHeadGeo, faceMat);
      sh.position.set(0, 0.38, 0.32);
      for (const [lx, lz] of [
        [-0.14, 0.18],
        [0.14, 0.18],
        [-0.14, -0.18],
        [0.14, -0.18],
      ]) {
        const leg = new THREE.Mesh(dLegGeo, faceMat);
        leg.position.set(lx, 0.1, lz);
        sg.add(leg);
      }
      sg.add(sb, sh);
      this.group.add(sg);
      this.critters.push({ group: sg, kind: 'sheep', cx: sx, cz: sz, radius: 0.9, speed: 0.22, phase: ph });
    }

    // Hopping Park Bunnies near Playground, South Meadow, Minion Township & Bot Colony!
    const bunnyGeo = new THREE.BoxGeometry(0.18, 0.16, 0.24);
    const bunnyEarGeo = new THREE.BoxGeometry(0.05, 0.14, 0.05);
    const bunnyMat = new THREE.MeshStandardMaterial({ color: 0xe2e8f0, roughness: 0.86, metalness: 0.04 });
    const bunnyPlots: Array<[number, number, number]> = [
      [-16.2, 3.2, 0.7],
      [6.2, 6.8, 3.1],
      [-7.4, 15.8, 1.4],
      [-6.8, 18.8, 4.2],
      // Bot Colony bunnies near East Meadow
      [36.6, 17.6, 1.1],
      [39.4, 19.4, 3.7],
    ];
    for (const [bx, bz, ph] of bunnyPlots) {
      const bg = new THREE.Group();
      const bb = new THREE.Mesh(bunnyGeo, bunnyMat);
      bb.position.y = 0.1;
      const eL = new THREE.Mesh(bunnyEarGeo, bunnyMat);
      eL.position.set(-0.05, 0.22, 0.06);
      const eR = new THREE.Mesh(bunnyEarGeo, bunnyMat);
      eR.position.set(0.05, 0.22, 0.06);
      bg.add(bb, eL, eR);
      this.group.add(bg);
      this.critters.push({ group: bg, kind: 'bunny', cx: bx, cz: bz, radius: 0.75, speed: 0.45, phase: ph });
    }

    // 3 Strutting Chickens pecking around Minion Township & Mini-Playground!
    const chickBodyGeo = new THREE.BoxGeometry(0.16, 0.14, 0.2);
    const chickHeadGeo = new THREE.BoxGeometry(0.1, 0.1, 0.1);
    const chickBeakGeo = new THREE.ConeGeometry(0.03, 0.07, 4);
    chickBeakGeo.rotateX(Math.PI / 2);
    const chickCombGeo = new THREE.BoxGeometry(0.03, 0.05, 0.07);
    const chickWhiteMat = new THREE.MeshStandardMaterial({ color: 0xfefce8, roughness: 0.86, metalness: 0.04 });
    const chickAmberMat = new THREE.MeshStandardMaterial({ color: 0xd97706, roughness: 0.86, metalness: 0.04 });
    const chickCombMat = new THREE.MeshStandardMaterial({ color: 0xef4444, roughness: 0.86, metalness: 0.04 });
    const chickBeakMat = new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.86, metalness: 0.04 });
    const chickenPlots: Array<[number, number, number, boolean]> = [
      [-7.2, 16.8, 0.4, true],
      [-6.4, 17.8, 2.3, false],
      [-8.0, 18.6, 4.5, true],
      // Bot Colony chickens pecking around East Meadow
      [36.8, 19.2, 0.9, true],
      [39.2, 17.8, 2.8, false],
      [38.0, 20.6, 4.1, true],
    ];
    for (const [cx, cz, ph, isWhite] of chickenPlots) {
      const cg = new THREE.Group();
      const featherMat = isWhite ? chickWhiteMat : chickAmberMat;
      const cb = new THREE.Mesh(chickBodyGeo, featherMat);
      cb.position.y = 0.13;
      const ch = new THREE.Mesh(chickHeadGeo, featherMat);
      ch.position.set(0, 0.23, 0.11);
      const beak = new THREE.Mesh(chickBeakGeo, chickBeakMat);
      beak.position.set(0, 0.22, 0.18);
      const comb = new THREE.Mesh(chickCombGeo, chickCombMat);
      comb.position.set(0, 0.3, 0.11);
      for (const lx of [-0.04, 0.04]) {
        const cLeg = new THREE.Mesh(new THREE.BoxGeometry(0.025, 0.07, 0.025), chickBeakMat);
        cLeg.position.set(lx, 0.035, 0);
        cg.add(cLeg);
      }
      cg.add(cb, ch, beak, comb);
      this.group.add(cg);
      this.critters.push({ group: cg, kind: 'chicken', cx, cz, radius: 0.65, speed: 0.58, phase: ph });
    }

    this.disposables.push(
      chickBodyGeo,
      chickHeadGeo,
      chickBeakGeo,
      chickCombGeo,
      chickWhiteMat,
      chickAmberMat,
      chickCombMat,
      chickBeakMat,
    );

    this.disposables.push(
      dogMat,
      earMat,
      dBodyGeo,
      dHeadGeo,
      dLegGeo,
      dTailGeo,
      woolMat,
      faceMat,
      sBodyGeo,
      sHeadGeo,
      bunnyGeo,
      bunnyEarGeo,
      bunnyMat,
    );

    ctx.root.add(this.group);
  }

  private mountHighwayTunnels(palette: (typeof ENVIRONMENT_PALETTES)[TimeOfDayPhase]) {
    // Twin stone-arched hillside highway tunnels at West (-36) & East (+36) ends of Main Boulevard (z = 0).
    // Cars & motorbikes enter the dark arched bore and emerge cleanly from the opposite valley pass!
    const stoneMat = new THREE.MeshStandardMaterial({
      color: 0x64748b,
      map: getSurfaceTexture('stone'),
      roughness: 0.86,
      metalness: 0.04,});
    const trimStoneMat = new THREE.MeshStandardMaterial({
      color: 0x94a3b8,
      map: getSurfaceTexture('stone'),
      roughness: 0.86,
      metalness: 0.04,});
    const interiorMat = new THREE.MeshStandardMaterial({
      color: 0x0f172a,
      side: THREE.DoubleSide,
      roughness: 0.86,
      metalness: 0.04,});
    this.tunnelLampMat = new THREE.MeshStandardMaterial({
      color: 0xfef08a,
      emissive: 0xf59e0b,
      emissiveIntensity: palette.isDarkSky ? 1.6 : 0.75,
      roughness: 0.86,
      metalness: 0.04,});

    const tunnelLen = 8.4;
    const archRadius = 2.05;
    const archBaseY = 1.05;

    // Open arched tunnel barrel along X axis
    const barrelGeo = new THREE.CylinderGeometry(
      archRadius,
      archRadius,
      tunnelLen,
      14,
      1,
      true,
      0,
      Math.PI,
    );
    barrelGeo.rotateZ(Math.PI / 2);

    // Outer stone shell slightly larger than dark interior barrel
    const outerShellGeo = new THREE.CylinderGeometry(
      archRadius + 0.24,
      archRadius + 0.24,
      tunnelLen + 0.1,
      14,
      1,
      true,
      0,
      Math.PI,
    );
    outerShellGeo.rotateZ(Math.PI / 2);

    // Stone portal arch rings framing tunnel mouth
    const portalArchGeo = new THREE.TorusGeometry(archRadius + 0.12, 0.24, 6, 14, Math.PI);
    portalArchGeo.rotateY(Math.PI / 2);

    // Side concrete retaining walls flanking road curbs (inner face at |z| = 1.82, clear of curbs at ±1.73)
    const sideWallGeo = new THREE.BoxGeometry(tunnelLen + 0.2, 1.25, 0.48);
    const portalPillarGeo = new THREE.BoxGeometry(0.55, 1.55, 0.62);

    // Curved grassy turf shell wrapping OVER the outer stone arch (openEnded=true so both tunnel mouths stay open!)
    const ridgeCapGeo = new THREE.CylinderGeometry(
      archRadius + 0.46,
      archRadius + 0.46,
      tunnelLen + 0.25,
      12,
      1,
      true,
      0,
      Math.PI,
    );
    ridgeCapGeo.rotateZ(Math.PI / 2);
    const flankHillGeo = new THREE.SphereGeometry(4.4, 9, 5, 0, Math.PI * 2, 0, Math.PI * 0.5);
    flankHillGeo.scale(1.35, 0.85, 0.9);

    const lampGeo = new THREE.BoxGeometry(0.45, 0.08, 0.22);
    const beaconGeo = new THREE.SphereGeometry(0.11, 6, 6);

    const hillMat = this.hillMat ?? stoneMat;

    for (const centerX of HIGHWAY_TUNNEL_XS) {
      const tGroup = new THREE.Group();
      tGroup.position.set(centerX, 0, 0);

      const barrel = new THREE.Mesh(barrelGeo, interiorMat);
      barrel.position.y = archBaseY;
      const outerShell = new THREE.Mesh(outerShellGeo, stoneMat);
      outerShell.position.y = archBaseY;
      tGroup.add(barrel, outerShell);

      // Left & right retaining walls
      const wallN = new THREE.Mesh(sideWallGeo, stoneMat);
      wallN.position.set(0, 0.62, -2.06);
      const wallS = new THREE.Mesh(sideWallGeo, stoneMat);
      wallS.position.set(0, 0.62, 2.06);
      tGroup.add(wallN, wallS);

      // Open drive-through stone portal arches, buttress pillars & marker beacons on BOTH tunnel mouths!
      for (const endDir of [-1, 1] as const) {
        const portalX = endDir * (tunnelLen * 0.5);
        const arch = new THREE.Mesh(portalArchGeo, trimStoneMat);
        arch.position.set(portalX, archBaseY, 0);
        const pN = new THREE.Mesh(portalPillarGeo, trimStoneMat);
        pN.position.set(portalX, 0.78, -2.14);
        const pS = new THREE.Mesh(portalPillarGeo, trimStoneMat);
        pS.position.set(portalX, 0.78, 2.14);
        const bN = new THREE.Mesh(beaconGeo, this.tunnelLampMat);
        bN.position.set(portalX + endDir * 0.26, 1.62, -2.14);
        const bS = new THREE.Mesh(beaconGeo, this.tunnelLampMat);
        bS.position.set(portalX + endDir * 0.26, 1.62, 2.14);
        tGroup.add(arch, pN, pS, bN, bS);
      }

      // Grassy hillside flanking North & South + curved turf shell over tunnel arch
      const ridgeCap = new THREE.Mesh(ridgeCapGeo, hillMat);
      ridgeCap.position.set(0, archBaseY, 0);
      const flankN = new THREE.Mesh(flankHillGeo, hillMat);
      flankN.position.set(0, -0.15, -6.1);
      const flankS = new THREE.Mesh(flankHillGeo, hillMat);
      flankS.position.set(0, -0.15, 6.1);
      tGroup.add(ridgeCap, flankN, flankS);

      // Warm ceiling lamps inside tunnel bore
      for (const lx of [-2.2, 0, 2.2]) {
        const lamp = new THREE.Mesh(lampGeo, this.tunnelLampMat);
        lamp.position.set(lx, archBaseY + archRadius - 0.14, 0);
        tGroup.add(lamp);
      }

      this.group.add(tGroup);
    }

    this.disposables.push(
      stoneMat,
      trimStoneMat,
      interiorMat,
      this.tunnelLampMat,
      barrelGeo,
      outerShellGeo,
      portalArchGeo,
      sideWallGeo,
      portalPillarGeo,
      ridgeCapGeo,
      flankHillGeo,
      lampGeo,
      beaconGeo,
    );
  }

  onEnvironment(phase: TimeOfDayPhase) {
    const p = ENVIRONMENT_PALETTES[phase];
    this.oakLeafMat?.color.setHex(p.treeColor);
    this.pineLeafMat?.color.setHex(p.treeColor);
    this.bushMat?.color.setHex(p.treeColor);
    this.grassTuftMat?.color.setHex(p.ground);
    if (this.mountainMat) {
      // Tint vertex-colored alpine mountains cleanly by time of day
      const mTint =
        phase === 'night'
          ? 0x56657a
          : phase === 'dusk'
            ? 0xd8b4a0
            : phase === 'dawn'
              ? 0xe8d5c4
              : 0xffffff;
      this.mountainMat.color.setHex(mTint);
    }
    if (this.hillMat) {
      this.hillMat.color.setHex(p.ground);
    }
    if (this.tunnelLampMat) {
      this.tunnelLampMat.emissiveIntensity = p.isDarkSky ? 1.6 : 0.75;
    }
    if (this.poolLightMat) {
      this.poolLightMat.emissiveIntensity = p.isDarkSky ? 1.35 : 0.08;
    }
    if (this.poolGlowMat) {
      this.poolGlowMat.opacity = p.isDarkSky ? 0.2 : 0.0;
    }
    if (this.fountainWaterMat) {
      this.fountainWaterMat.emissiveIntensity = p.isDarkSky ? 0.45 : 0.06;
    }
    if (this.fountainCrystalMat) {
      this.fountainCrystalMat.emissiveIntensity = p.isDarkSky ? 0.95 : 0.14;
    }
    if (this.birdsGroup) {
      this.birdsGroup.visible = phase !== 'night';
    }
  }

  update(dt: number, elapsed: number) {
    if (this.spireCrystal) {
      this.spireCrystal.rotation.y += dt * 1.1;
      this.spireCrystal.position.y = 1.15 + Math.sin(elapsed * 2.4) * 0.12;
    }
    if (this.basinFountainCrown) {
      this.basinFountainCrown.scale.y = 0.88 + Math.sin(elapsed * 4.2) * 0.14;
      this.basinFountainCrown.rotation.y += dt * 1.4;
    }
    for (let i = 0; i < this.basinFountainArcs.length; i++) {
      const arc = this.basinFountainArcs[i];
      const pulse = 0.94 + Math.sin(elapsed * 3.6 + i * 1.57) * 0.07;
      arc.scale.set(1, pulse, 1);
    }
    // Gentle breeze sway across broadleaf oak canopies & tiered pine crowns
    const breezeX = Math.sin(elapsed * 1.15) * 0.045;
    const breezeZ = Math.cos(elapsed * 0.85) * 0.032;
    if (this.oakPuffsMesh) {
      this.oakPuffsMesh.position.x = breezeX;
      this.oakPuffsMesh.position.z = breezeZ;
    }
    for (let i = 0; i < this.pineTierMeshes.length; i++) {
      const factor = 0.55 + i * 0.45;
      this.pineTierMeshes[i].position.x = breezeX * factor;
      this.pineTierMeshes[i].position.z = breezeZ * factor;
    }
    if (this.birdsGroup && this.birdsGroup.visible) {
      for (const b of this.birds) {
        const a = elapsed * b.speed + b.phase;
        const x = b.cx + Math.cos(a) * b.rx;
        const z = b.cz + Math.sin(a) * b.rz;
        const dx = -Math.sin(a) * b.rx;
        const dz = Math.cos(a) * b.rz;
        b.group.position.set(x, b.y + Math.sin(elapsed * 1.3 + b.phase) * 0.45, z);
        b.group.rotation.y = Math.atan2(dx, dz);
        const flap = Math.sin(elapsed * 8.5 + b.phase * 2) * 0.45;
        b.wingL.rotation.z = flap;
        b.wingR.rotation.z = -flap;
      }
    }
    for (const c of this.critters) {
      const a = elapsed * c.speed + c.phase;
      const x = c.cx + Math.cos(a) * c.radius;
      const z = c.cz + Math.sin(a) * c.radius;
      const dx = -Math.sin(a) * c.radius;
      const dz = Math.cos(a) * c.radius;
      const hop =
        c.kind === 'bunny'
          ? Math.abs(Math.sin(elapsed * 4.5 + c.phase)) * 0.18
          : c.kind === 'chicken'
            ? Math.abs(Math.sin(elapsed * 8.0 + c.phase)) * 0.05
            : c.kind === 'dog'
              ? Math.abs(Math.sin(elapsed * 7.0)) * 0.05
              : 0;
      const groundY = Math.max(0, sampleTerrainHeight(x, z));
      c.group.position.set(x, groundY + hop, z);
      c.group.rotation.y = Math.atan2(dx, dz);
      if (c.kind === 'chicken') {
        c.group.rotation.x = Math.max(0, Math.sin(elapsed * 3.2 + c.phase * 2)) * 0.28;
      }
      if (c.tail) {
        c.tail.rotation.z = Math.sin(elapsed * 12.0) * 0.45;
      }
    }
  }

  dispose() {
    for (const d of this.disposables) d.dispose();
    this.disposables = [];
    this.critters = [];
    this.basinFountainArcs = [];
    this.basinFountainCrown = null;
    this.oakPuffsMesh = null;
    this.pineTierMeshes = [];
    this.group.removeFromParent();
  }
}

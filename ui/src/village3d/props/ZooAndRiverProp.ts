import * as THREE from 'three';
import { resolveCityClock } from '../engine/CityClock';
import { resolveBlendedEnvironment } from '../engine/LightingTheme';
import type { VenueSpot } from './CommunityProp';
import type {
  PropMountContext,
  RaycastHit,
  TimeOfDayPhase,
  VillageProp,
  VillageWorldSnapshot,
} from '../types';

export const ZOO_POS = { x: 18.0, y: 0, z: 33.5 } as const;
export const ZOO_GATE_POS = { x: 18.0, y: 0, z: 24.5 } as const;
export const ZOO_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: 14.5, y: 0.02, z: 27.5, facingAngle: Math.PI / 2, sit: false, indoor: false },
  { x: 21.5, y: 0.02, z: 27.5, facingAngle: -Math.PI / 2, sit: false, indoor: false },
  { x: 18.0, y: 0.02, z: 33.5, facingAngle: 0, sit: false, indoor: false },
];

export const CENTRAL_PARK_POS = { x: 18.0, y: 0, z: 16.0 } as const;
export const RIVER_EAST_X = 78.0;
export const RIVER_SOUTH_Z = 52.0;

interface AnimatedAnimal {
  group: THREE.Group;
  kind: 'giraffe' | 'elephant' | 'panda' | 'lion' | 'flamingo';
  baseX: number;
  baseZ: number;
  phase: number;
  neckOrHead?: THREE.Object3D;
}

function makeFlowingWaterTexture(): THREE.CanvasTexture {
  const canvas = document.createElement('canvas');
  canvas.width = 128;
  canvas.height = 256;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    // Deep cyan-blue river base
    const grad = ctx.createLinearGradient(0, 0, 128, 0);
    grad.addColorStop(0.0, '#0284c7');
    grad.addColorStop(0.2, '#0ea5e9');
    grad.addColorStop(0.5, '#38bdf8');
    grad.addColorStop(0.8, '#0ea5e9');
    grad.addColorStop(1.0, '#0284c7');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, 128, 256);

    // Subtle longitudinal current streaks & shimmering foam ripples
    ctx.fillStyle = 'rgba(224, 242, 254, 0.34)';
    for (let i = 0; i < 24; i++) {
      const x = 14 + ((i * 37) % 100);
      const y = (i * 43) % 240;
      const w = 3 + (i % 4);
      const h = 18 + (i % 5) * 8;
      ctx.fillRect(x, y, w, h);
    }
    ctx.fillStyle = 'rgba(255, 255, 255, 0.22)';
    for (let i = 0; i < 14; i++) {
      const x = 20 + ((i * 53) % 88);
      const y = (i * 61) % 240;
      ctx.fillRect(x, y, 2, 26);
    }
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(1, 2.5);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  return tex;
}

function makeBannerTexture(title: string, subtitle: string, bg: string, accent: string): THREE.CanvasTexture {
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 96;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, 256, 96);
    ctx.strokeStyle = accent;
    ctx.lineWidth = 4;
    ctx.strokeRect(5, 5, 246, 86);
    ctx.fillStyle = accent;
    ctx.font = 'bold 28px ui-sans-serif, system-ui, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(title, 128, 36, 230);
    ctx.fillStyle = '#F8FAFC';
    ctx.font = 'bold 15px ui-monospace, monospace';
    ctx.fillText(subtitle, 128, 68, 230);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  return tex;
}

/**
 * Mega-City Natural & Civic Expansion:
 * 1. Winding Cyber River (East channel + South valley river) with arched neon-lit Bridges
 * 2. City Zoo & Wildlife Sanctuary with animated Giraffes, Elephants, Pandas, Lions & Flamingos
 * 3. Midtown Grand Central Park (gazebo, walking paths, flowerbeds, pond)
 * 4. Satellite Townships (Riverside Bot Township east of bridge + Minion Tech Park Far-West + Helper Artisan Quarter)
 */
export class ZooAndRiverProp implements VillageProp {
  readonly id = 'mega-city-zoo-river';

  private group = new THREE.Group();
  private animals: AnimatedAnimal[] = [];
  private waterMats: THREE.MeshStandardMaterial[] = [];
  private riverTex: THREE.CanvasTexture | null = null;
  private riverCurve: THREE.CatmullRomCurve3 | null = null;
  private riverVessels: Array<{
    group: THREE.Group;
    offset: number;
    speed: number;
    lateral: number;
    tMin: number;
    tMax: number;
  }> = [];
  private farmSpinners: Array<{ obj: THREE.Object3D; axis: 'x' | 'z'; speed: number }> = [];
  private farmSheep: Array<{ group: THREE.Group; baseX: number; baseZ: number; phase: number }> = [];
  private glowMats: THREE.MeshStandardMaterial[] = [];
  private textures: THREE.Texture[] = [];
  private artisanSignMat: THREE.MeshStandardMaterial | null = null;
  private artisanHit: RaycastHit | null = null;
  private lastArtisanCountKey = '';

  mount(ctx: PropMountContext): void {
    this.buildRiverAndBridges();
    this.buildGrandCentralPark();
    this.buildCityZoo();
    this.buildOuterTownships();
    this.buildRiverFarmlands();
    this.onEnvironment(ctx.phase, ctx.hour);
    ctx.root.add(this.group);
  }

  onSnapshot(snapshot: VillageWorldSnapshot): void {
    if (!this.artisanSignMat) return;
    const helpersCount = snapshot.helpers.length;
    const mcpCount = snapshot.mcpToolCount ?? 0;
    const key = `${helpersCount}|${mcpCount}`;
    if (key === this.lastArtisanCountKey) return;
    this.lastArtisanCountKey = key;

    const subtitle =
      mcpCount > 0
        ? `${helpersCount} HELPERS · ${mcpCount} MCP TOOLS`
        : `${helpersCount} HELPERS · TOOL SHED`;
    const nextTex = makeBannerTexture('ARTISAN QUARTER', subtitle, '#0F172A', '#F59E0B');
    const prevTex = this.artisanSignMat.map;
    this.artisanSignMat.map = nextTex;
    this.artisanSignMat.emissiveMap = nextTex;
    this.artisanSignMat.needsUpdate = true;
    this.textures.push(nextTex);
    if (prevTex) {
      prevTex.dispose();
    }
    if (this.artisanHit) {
      this.artisanHit.subtitle =
        mcpCount > 0
          ? `${helpersCount} Helpers · ${mcpCount} MCP Tools · Click to focus`
          : `${helpersCount} Helpers · Click to focus`;
    }
  }

  private buildRibbonFromCurve(
    curve: THREE.CatmullRomCurve3,
    halfWidth: number,
    y: number,
    segments: number,
  ): THREE.BufferGeometry {
    const positions: number[] = [];
    const normals: number[] = [];
    const uvs: number[] = [];
    const indices: number[] = [];

    for (let i = 0; i <= segments; i++) {
      const t = i / segments;
      const pt = curve.getPoint(t);
      const tan = curve.getTangent(t).normalize();
      // Horizontal perpendicular on XZ plane
      const nx = -tan.z;
      const nz = tan.x;

      positions.push(pt.x - nx * halfWidth, y, pt.z - nz * halfWidth);
      positions.push(pt.x + nx * halfWidth, y, pt.z + nz * halfWidth);
      normals.push(0, 1, 0, 0, 1, 0);
      uvs.push(0, t * 28, 1, t * 28);

      if (i < segments) {
        const base = i * 2;
        indices.push(base, base + 1, base + 2);
        indices.push(base + 1, base + 3, base + 2);
      }
    }

    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
    geo.setAttribute('normal', new THREE.Float32BufferAttribute(normals, 3));
    geo.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
    geo.setIndex(indices);
    return geo;
  }

  private buildRiverAndBridges(): void {
    const flowTex = makeFlowingWaterTexture();
    this.riverTex = flowTex;
    this.textures.push(flowTex);
    const waterMat = new THREE.MeshStandardMaterial({
      color: 0xffffff,
      map: flowTex,
      emissive: 0x0369a1,
      emissiveIntensity: 0.22,
      roughness: 0.16,
      metalness: 0.25,
    });
    this.waterMats.push(waterMat);

    const bankMat = new THREE.MeshLambertMaterial({ color: 0xc2b280 });
    const bridgeMat = new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.55 });
    const railNeonMat = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x38bdf8,
      emissiveIntensity: 0.65,
      roughness: 0.25,
    });
    this.glowMats.push(railNeonMat);

    // Organic meandering S-curve river flowing from North-East alpine horizon, curving past Bot Heights & Zoo to South-West horizon
    const riverCurve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(62, 0, -240),
      new THREE.Vector3(68, 0, -140),
      new THREE.Vector3(74, 0, -56),
      new THREE.Vector3(81, 0, -34),
      new THREE.Vector3(76, 0, -16),
      new THREE.Vector3(78, 0, 0),      // Main Boulevard Bridge
      new THREE.Vector3(76.5, 0, 8.6),  // South Park Lane Bridge
      new THREE.Vector3(75, 0, 17),
      new THREE.Vector3(78, 0, 26.5),   // Riverside Bot Township Bridge
      new THREE.Vector3(76, 0, 41),
      new THREE.Vector3(64, 0, 50),
      new THREE.Vector3(42, 0, 54),
      new THREE.Vector3(18, 0, 52),     // Zoo South Bridge
      new THREE.Vector3(-8, 0, 49),
      new THREE.Vector3(-36, 0, 54),
      new THREE.Vector3(-64, 0, 50),
      new THREE.Vector3(-92, 0, 56),
      new THREE.Vector3(-155, 0, 64),
      new THREE.Vector3(-240, 0, 78),
    ]);
    this.riverCurve = riverCurve;

    // Soft curved sandy/pebble riverbank bed slightly wider & lower than water ribbon
    const bankGeo = this.buildRibbonFromCurve(riverCurve, 4.9, 0.015, 180);
    const bankMesh = new THREE.Mesh(bankGeo, bankMat);
    this.group.add(bankMesh);

    // Shimmering curved water ribbon cleanly on top of riverbed
    const waterGeo = this.buildRibbonFromCurve(riverCurve, 3.6, 0.045, 180);
    const waterMesh = new THREE.Mesh(waterGeo, waterMat);
    this.group.add(waterMesh);

    // Flush neon-lit River Bridges at Main Boulevard (78, 0), South Park Lane (76.5, 8.6), and Riverside Township (78, 26.5)
    // Deck top sits at y = 0.07 (flush with road y = 0.06) so vehicles & humans ride cleanly OVER the deck!
    for (const [bx, bz] of [[78, 0], [76.5, 8.6], [78, 26.5]] as Array<[number, number]>) {
      const bridge = new THREE.Group();
      bridge.position.set(bx, 0, bz);
      const deck = new THREE.Mesh(new THREE.BoxGeometry(11.4, 0.1, 3.4), bridgeMat);
      deck.position.y = 0.02;
      bridge.add(deck);

      for (const rz of [-1.58, 1.58]) {
        const rail = new THREE.Mesh(new THREE.BoxGeometry(11.4, 0.52, 0.16), bridgeMat);
        rail.position.set(0, 0.34, rz);
        bridge.add(rail);
        const strip = new THREE.Mesh(new THREE.BoxGeometry(11.0, 0.1, 0.08), railNeonMat);
        strip.position.set(0, 0.62, rz);
        bridge.add(strip);
      }
      this.group.add(bridge);
    }

    // South River Bridge leading south of Zoo (x = 18, z = 52)
    const southBridge = new THREE.Group();
    southBridge.position.set(18, 0, RIVER_SOUTH_Z);
    const sDeck = new THREE.Mesh(new THREE.BoxGeometry(3.8, 0.1, 11.4), bridgeMat);
    sDeck.position.y = 0.02;
    southBridge.add(sDeck);
    for (const rx of [-1.75, 1.75]) {
      const rail = new THREE.Mesh(new THREE.BoxGeometry(0.16, 0.52, 11.4), bridgeMat);
      rail.position.set(rx, 0.34, 0);
      southBridge.add(rail);
      const strip = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.1, 11.0), railNeonMat);
      strip.position.set(rx, 0.62, 0);
      southBridge.add(strip);
    }
    this.group.add(southBridge);
    this.buildRiverBoatsAndDucks();
  }

  private buildRiverBoatsAndDucks(): void {
    // 1. Glowing Cyber Water-Taxi Ferry gliding downstream
    const ferry = new THREE.Group();
    const hullMat = new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.35 });
    const cabinMat = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x0ea5e9,
      emissiveIntensity: 0.75,
      roughness: 0.2,
    });
    this.glowMats.push(cabinMat);
    const hull = new THREE.Mesh(new THREE.BoxGeometry(1.15, 0.32, 2.6), hullMat);
    hull.position.y = 0.2;
    const cabin = new THREE.Mesh(new THREE.BoxGeometry(0.88, 0.42, 1.45), cabinMat);
    cabin.position.set(0, 0.52, -0.1);
    ferry.add(hull, cabin);
    this.group.add(ferry);
    // Patrol open East River segment between South Park Bridge and Riverside Bridge (zero bridge clipping)
    this.riverVessels.push({ group: ferry, offset: 0.0, speed: 0.09, lateral: -0.7, tMin: 0.36, tMax: 0.56 });

    // 2. Classic White Sailboat cruising upstream
    const sailBoat = new THREE.Group();
    const boatHull = new THREE.Mesh(
      new THREE.BoxGeometry(0.85, 0.26, 1.9),
      new THREE.MeshStandardMaterial({ color: 0x92400e, roughness: 0.65 }),
    );
    boatHull.position.y = 0.18;
    const mast = new THREE.Mesh(
      new THREE.CylinderGeometry(0.04, 0.04, 1.75, 6),
      new THREE.MeshLambertMaterial({ color: 0xfef3c7 }),
    );
    mast.position.y = 1.05;
    const sail = new THREE.Mesh(
      new THREE.ConeGeometry(0.65, 1.35, 3),
      new THREE.MeshLambertMaterial({ color: 0xf8fafc }),
    );
    sail.scale.set(0.25, 1, 1);
    sail.position.set(0, 1.1, 0.2);
    sailBoat.add(boatHull, mast, sail);
    this.group.add(sailBoat);
    // Patrol open South Valley River segment between Riverside Bridge and Zoo Bridge
    this.riverVessels.push({ group: sailBoat, offset: 0.35, speed: 0.07, lateral: 0.8, tMin: 0.62, tMax: 0.78 });

    // 3. Pair of cute yellow river ducks paddling gently along the curve
    const duckYellow = new THREE.MeshLambertMaterial({ color: 0xfacc15 });
    const duckBeak = new THREE.MeshLambertMaterial({ color: 0xf97316 });
    for (let d = 0; d < 2; d++) {
      const duck = new THREE.Group();
      const body = new THREE.Mesh(new THREE.SphereGeometry(0.22, 8, 6), duckYellow);
      body.scale.set(0.9, 0.72, 1.25);
      body.position.y = 0.16;
      const head = new THREE.Mesh(new THREE.SphereGeometry(0.14, 8, 6), duckYellow);
      head.position.set(0, 0.34, 0.2);
      const beak = new THREE.Mesh(new THREE.ConeGeometry(0.06, 0.14, 5), duckBeak);
      beak.rotation.x = Math.PI / 2;
      beak.position.set(0, 0.32, 0.34);
      duck.add(body, head, beak);
      this.group.add(duck);
      this.riverVessels.push({
        group: duck,
        offset: 0.15 + d * 0.12,
        speed: 0.06,
        lateral: d === 0 ? -1.1 : -0.5,
        tMin: 0.84,
        tMax: 0.96,
      });
    }
  }

  private buildGrandCentralPark(): void {
    const park = new THREE.Group();
    park.position.set(CENTRAL_PARK_POS.x, 0, CENTRAL_PARK_POS.z);

    // Lush manicured park lawn pad + stone walkways
    const lawnMat = new THREE.MeshLambertMaterial({ color: 0x3fa35b });
    const pathMat = new THREE.MeshLambertMaterial({ color: 0xcbd5e1 });
    const pad = new THREE.Mesh(new THREE.BoxGeometry(20, 0.08, 10.5), lawnMat);
    pad.position.y = 0.02;
    park.add(pad);

    const crossNS = new THREE.Mesh(new THREE.BoxGeometry(2.0, 0.09, 15.2), pathMat);
    crossNS.position.set(0, 0.032, 1.3);
    const crossEW = new THREE.Mesh(new THREE.BoxGeometry(20.1, 0.09, 1.8), pathMat);
    crossEW.position.y = 0.042;
    park.add(crossNS, crossEW);

    // Central Park Gazebo
    const stoneMat = new THREE.MeshLambertMaterial({ color: 0xe2e8f0 });
    const roofMat = new THREE.MeshLambertMaterial({ color: 0x0f766e });
    const base = new THREE.Mesh(new THREE.CylinderGeometry(2.2, 2.4, 0.26, 8), stoneMat);
    base.position.y = 0.14;
    park.add(base);
    for (let i = 0; i < 6; i++) {
      const a = (i * Math.PI * 2) / 6;
      const col = new THREE.Mesh(new THREE.CylinderGeometry(0.09, 0.09, 2.2, 6), stoneMat);
      col.position.set(Math.cos(a) * 1.85, 1.25, Math.sin(a) * 1.85);
      park.add(col);
    }
    const roof = new THREE.Mesh(new THREE.ConeGeometry(2.6, 1.3, 8), roofMat);
    roof.position.y = 2.95;
    park.add(roof);

    // Colorful flowerbeds in the 4 park quadrants
    const flowerColors = [0xf43f5e, 0xfacc15, 0xa855f7, 0xfb923c];
    const quadOffsets: Array<[number, number]> = [
      [-5.5, -2.8],
      [5.5, -2.8],
      [-5.5, 2.8],
      [5.5, 2.8],
    ];
    quadOffsets.forEach(([qx, qz], i) => {
      const bed = new THREE.Mesh(
        new THREE.BoxGeometry(4.2, 0.16, 2.0),
        new THREE.MeshLambertMaterial({ color: 0x5c4033 }),
      );
      bed.position.set(qx, 0.1, qz);
      park.add(bed);

      const bloomMat = new THREE.MeshLambertMaterial({ color: flowerColors[i % flowerColors.length] });
      for (let b = 0; b < 5; b++) {
        const bush = new THREE.Mesh(new THREE.DodecahedronGeometry(0.32, 0), bloomMat);
        bush.position.set(qx - 1.4 + b * 0.7, 0.28, qz + ((b % 2) - 0.5) * 0.5);
        park.add(bush);
      }
    });

    this.group.add(park);
  }

  private buildCityZoo(): void {
    const zoo = new THREE.Group();
    zoo.position.set(ZOO_POS.x, 0, ZOO_POS.z);

    // Main Zoo ground & central promenade
    const groundMat = new THREE.MeshLambertMaterial({ color: 0x4d9954 });
    const pathMat = new THREE.MeshLambertMaterial({ color: 0xd6d3d1 });
    const fenceMat = new THREE.MeshLambertMaterial({ color: 0x78350f });

    const floor = new THREE.Mesh(new THREE.BoxGeometry(28, 0.08, 17), groundMat);
    floor.position.y = 0.02;
    zoo.add(floor);

    const centralWalk = new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.09, 17.2), pathMat);
    centralWalk.position.y = 0.03;
    const crossWalk = new THREE.Mesh(new THREE.BoxGeometry(27.5, 0.09, 2.2), pathMat);
    crossWalk.position.y = 0.034;
    zoo.add(centralWalk, crossWalk);

    // Perimeter wooden fence posts & rails
    const addFence = (x: number, z: number, len: number, horizontal: boolean) => {
      const rail = new THREE.Mesh(
        new THREE.BoxGeometry(horizontal ? len : 0.12, 0.12, horizontal ? 0.12 : len),
        fenceMat,
      );
      rail.position.set(x, 0.65, z);
      zoo.add(rail);
      const railLow = rail.clone();
      railLow.position.y = 0.35;
      zoo.add(railLow);
    };
    addFence(-7.5, -8.4, 12.5, true);
    addFence(7.5, -8.4, 12.5, true);
    // Split south fence for clean South Zoo Gate leading to Zoo South Bridge
    addFence(-7.5, 8.4, 12.5, true);
    addFence(7.5, 8.4, 12.5, true);
    addFence(-13.9, 0, 17, false);
    addFence(13.9, 0, 17, false);

    // Grand Zoo Entrance Archway (at z = -8.4 -> world z = 25.1)
    const archMat = new THREE.MeshLambertMaterial({ color: 0x92400e });
    const pillarL = new THREE.Mesh(new THREE.BoxGeometry(0.5, 3.2, 0.5), archMat);
    pillarL.position.set(-2.1, 1.6, -8.4);
    const pillarR = pillarL.clone();
    pillarR.position.x = 2.1;
    zoo.add(pillarL, pillarR);

    const bannerTex = makeBannerTexture('CYBER CITY ZOO', 'WILDLIFE SANCTUARY', '#14532D', '#4ADE80');
    this.textures.push(bannerTex);
    const bannerMat = new THREE.MeshStandardMaterial({
      map: bannerTex,
      emissive: 0x4ade80,
      emissiveMap: bannerTex,
      emissiveIntensity: 0.45,
      roughness: 0.35,
    });
    this.glowMats.push(bannerMat);
    const zooHit: RaycastHit = {
      type: 'zoo',
      id: 'city-zoo',
      label: 'Cyber City Zoo · Wildlife Sanctuary',
      subtitle: 'Click to focus Giraffes, Elephants, Pandas & Lion Rock',
    };
    const banner = new THREE.Mesh(new THREE.BoxGeometry(4.8, 1.1, 0.2), bannerMat);
    banner.position.set(0, 3.3, -8.4);
    banner.userData.hit = zooHit;
    zoo.add(banner);

    // Habitat 1 (NW): Giraffe Savanna
    const savanna = new THREE.Mesh(
      new THREE.BoxGeometry(10.5, 0.1, 6.2),
      new THREE.MeshLambertMaterial({ color: 0xc2a866 }),
    );
    savanna.position.set(-7.5, 0.04, -4.4);
    zoo.add(savanna);
    this.addGiraffe(zoo, -9.2, -4.5, 0);
    this.addGiraffe(zoo, -5.8, -3.8, 1.8);
    this.addGiraffe(zoo, -10.4, -2.9, 3.2);
    this.addGiraffe(zoo, -7.2, -5.6, 4.7);

    // Habitat 2 (NE): Elephant Meadow
    const meadow = new THREE.Mesh(
      new THREE.BoxGeometry(10.5, 0.1, 6.2),
      new THREE.MeshLambertMaterial({ color: 0x65a30d }),
    );
    meadow.position.set(7.5, 0.04, -4.4);
    zoo.add(meadow);
    this.addElephant(zoo, 6.0, -4.2, 0.6);
    this.addElephant(zoo, 9.4, -4.8, 2.4);
    this.addElephant(zoo, 7.6, -2.6, 4.1);

    // Habitat 3 (SW): Panda Bamboo Grove
    this.addPanda(zoo, -8.5, 4.4, 0.2);
    this.addPanda(zoo, -5.8, 5.1, 1.9);
    this.addPanda(zoo, -10.0, 5.6, 3.5);
    this.addPanda(zoo, -7.1, 3.2, 5.0);
    const bambooMat = new THREE.MeshLambertMaterial({ color: 0x22c55e });
    for (let b = 0; b < 8; b++) {
      const stalk = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.08, 2.2 + (b % 3) * 0.4, 5), bambooMat);
      stalk.position.set(-11.5 + (b % 4) * 0.7, 1.1, 3.2 + Math.floor(b / 4) * 2.5);
      zoo.add(stalk);
    }

    // Habitat 4 (SE): Flamingo Lagoon & Lion Rock
    const pondMat = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x0284c7,
      emissiveIntensity: 0.2,
      roughness: 0.15,
    });
    this.waterMats.push(pondMat);
    const lagoon = new THREE.Mesh(new THREE.CylinderGeometry(2.6, 2.6, 0.12, 16), pondMat);
    lagoon.position.set(5.5, 0.04, 4.6);
    zoo.add(lagoon);
    this.addFlamingo(zoo, 4.8, 4.3, 0.4);
    this.addFlamingo(zoo, 6.1, 4.9, 1.7);
    this.addFlamingo(zoo, 5.4, 5.4, 3.0);
    this.addFlamingo(zoo, 4.1, 5.2, 4.2);
    this.addFlamingo(zoo, 6.6, 3.9, 5.3);
    this.addFlamingo(zoo, 5.1, 3.7, 2.5);

    // Lion Rock
    const rock = new THREE.Mesh(
      new THREE.DodecahedronGeometry(1.3, 0),
      new THREE.MeshLambertMaterial({ color: 0x9ca3af }),
    );
    rock.scale.set(1.4, 0.75, 1.1);
    rock.position.set(10.5, 0.55, 4.6);
    zoo.add(rock);
    this.addLion(zoo, 10.5, 4.6, 1.0);
    this.addLion(zoo, 9.2, 3.4, 2.9);
    this.addLion(zoo, 11.4, 5.6, 4.6);

    this.group.add(zoo);
  }

  private addGiraffe(parent: THREE.Group, lx: number, lz: number, phase: number): void {
    const g = new THREE.Group();
    g.position.set(lx, 0.08, lz);
    const coat = new THREE.MeshLambertMaterial({ color: 0xf59e0b });
    const spot = new THREE.MeshLambertMaterial({ color: 0x78350f });
    const body = new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.55, 1.15), coat);
    body.position.y = 1.15;
    g.add(body);
    for (const [ox, oz] of [[-0.22, -0.4], [0.22, -0.4], [-0.22, 0.4], [0.22, 0.4]]) {
      const leg = new THREE.Mesh(new THREE.BoxGeometry(0.14, 1.05, 0.14), coat);
      leg.position.set(ox, 0.52, oz);
      g.add(leg);
    }
    const neckPivot = new THREE.Group();
    neckPivot.position.set(0, 1.35, 0.45);
    const neck = new THREE.Mesh(new THREE.BoxGeometry(0.22, 1.45, 0.24), coat);
    neck.position.y = 0.7;
    const head = new THREE.Mesh(new THREE.BoxGeometry(0.26, 0.24, 0.44), spot);
    head.position.set(0, 1.45, 0.12);
    neckPivot.add(neck, head);
    g.add(neckPivot);
    parent.add(g);
    this.animals.push({ group: g, kind: 'giraffe', baseX: lx, baseZ: lz, phase, neckOrHead: neckPivot });
  }

  private addElephant(parent: THREE.Group, lx: number, lz: number, phase: number): void {
    const g = new THREE.Group();
    g.position.set(lx, 0.08, lz);
    const mat = new THREE.MeshLambertMaterial({ color: 0x64748b });
    const body = new THREE.Mesh(new THREE.BoxGeometry(1.15, 0.95, 1.55), mat);
    body.position.y = 1.05;
    g.add(body);
    for (const [ox, oz] of [[-0.38, -0.52], [0.38, -0.52], [-0.38, 0.52], [0.38, 0.52]]) {
      const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.2, 0.72, 6), mat);
      leg.position.set(ox, 0.36, oz);
      g.add(leg);
    }
    const head = new THREE.Group();
    head.position.set(0, 1.25, 0.85);
    const skull = new THREE.Mesh(new THREE.BoxGeometry(0.82, 0.72, 0.68), mat);
    const earL = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.65, 0.52), mat);
    earL.position.set(-0.46, 0, -0.06);
    const earR = earL.clone();
    earR.position.x = 0.46;
    const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.08, 0.85, 6), mat);
    trunk.position.set(0, -0.45, 0.32);
    trunk.rotation.x = 0.25;
    head.add(skull, earL, earR, trunk);
    g.add(head);
    parent.add(g);
    this.animals.push({ group: g, kind: 'elephant', baseX: lx, baseZ: lz, phase, neckOrHead: head });
  }

  private addPanda(parent: THREE.Group, lx: number, lz: number, phase: number): void {
    const g = new THREE.Group();
    g.position.set(lx, 0.08, lz);
    const white = new THREE.MeshLambertMaterial({ color: 0xf8fafc });
    const black = new THREE.MeshLambertMaterial({ color: 0x0f172a });
    const body = new THREE.Mesh(new THREE.BoxGeometry(0.62, 0.55, 0.8), white);
    body.position.y = 0.45;
    const head = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.42, 0.44), white);
    head.position.set(0, 0.78, 0.42);
    const earL = new THREE.Mesh(new THREE.SphereGeometry(0.1, 6, 6), black);
    earL.position.set(-0.18, 1.0, 0.4);
    const earR = earL.clone();
    earR.position.x = 0.18;
    const band = new THREE.Mesh(new THREE.BoxGeometry(0.65, 0.22, 0.28), black);
    band.position.set(0, 0.48, 0.15);
    g.add(body, head, earL, earR, band);
    parent.add(g);
    this.animals.push({ group: g, kind: 'panda', baseX: lx, baseZ: lz, phase, neckOrHead: head });
  }

  private addFlamingo(parent: THREE.Group, lx: number, lz: number, phase: number): void {
    const g = new THREE.Group();
    g.position.set(lx, 0.1, lz);
    const pink = new THREE.MeshLambertMaterial({ color: 0xf472b6 });
    const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.025, 0.025, 0.55, 5), pink);
    leg.position.y = 0.28;
    const body = new THREE.Mesh(new THREE.SphereGeometry(0.18, 8, 6), pink);
    body.scale.set(0.9, 0.75, 1.35);
    body.position.y = 0.6;
    const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.04, 0.42, 5), pink);
    neck.position.set(0, 0.82, 0.12);
    g.add(leg, body, neck);
    parent.add(g);
    this.animals.push({ group: g, kind: 'flamingo', baseX: lx, baseZ: lz, phase, neckOrHead: neck });
  }

  private addLion(parent: THREE.Group, lx: number, lz: number, phase: number): void {
    const g = new THREE.Group();
    g.position.set(lx, 1.05, lz);
    const gold = new THREE.MeshLambertMaterial({ color: 0xd97706 });
    const mane = new THREE.MeshLambertMaterial({ color: 0x78350f });
    const body = new THREE.Mesh(new THREE.BoxGeometry(0.55, 0.45, 0.95), gold);
    body.position.y = 0.35;
    const head = new THREE.Mesh(new THREE.DodecahedronGeometry(0.32, 0), mane);
    head.position.set(0, 0.58, 0.48);
    g.add(body, head);
    parent.add(g);
    this.animals.push({ group: g, kind: 'lion', baseX: lx, baseZ: lz, phase, neckOrHead: head });
  }

  private buildOuterTownships(): void {
    // 1. Dedicated Tools & MCP Hub — Artisan Quarter (West District, x = -54, z = -8.5)
    this.buildArtisanCampus(-54, -8.5);

    // 2. Minion Tech Park — Far-West Secondary Minion Colony (x = -54, z = 31)
    this.buildColonyCluster(-54, 31.0, 'minion-tech-park', 'MINION TECH PARK', 'WEST COLONY #2', '#EC4899', 6, 0x3b0764);

    // 3. Riverside Bot Township — East of River Bridge (x = 98, z = 26.5)
    this.buildColonyCluster(98, 26.5, 'riverside-bot-town', 'RIVERSIDE BOT TOWN', 'EAST COLONY #2', '#38BDF8', 8, 0x0f172a);

    // 4. North-East Satellite Harbor Township (x = 98, z = -9.5)
    this.buildColonyCluster(98, -9.5, 'harbor-heights', 'HARBOR HEIGHTS', 'SATELLITE TOWNSHIP', '#10B981', 6, 0x1e293b, 18, 9.6);
  }

  private buildArtisanCampus(cx: number, cz: number): void {
    const padW = 18;
    const padD = 9.6;
    const cluster = new THREE.Group();
    cluster.position.set(cx, 0, cz);

    const hit: RaycastHit = {
      type: 'district',
      id: 'artisan-quarter',
      label: 'ARTISAN QUARTER',
      subtitle: 'Toolworks · Helpers & MCP Hub · Click to focus',
    };
    this.artisanHit = hit;

    // Materials — modern industrial timber, brushed steel, slate concrete, warm amber accents
    const deckMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.82 });
    const walkwayMat = new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.72 });
    const steelMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.35, metalness: 0.55 });
    const wallMat = new THREE.MeshStandardMaterial({ color: 0xe2e8f0, roughness: 0.65 });
    const timberMat = new THREE.MeshStandardMaterial({ color: 0x92400e, roughness: 0.72 });
    const roofMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.45, metalness: 0.35 });
    const solarMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.2, metalness: 0.7 });
    const planterMat = new THREE.MeshStandardMaterial({ color: 0x64748b, roughness: 0.8 });
    const foliageMat = new THREE.MeshLambertMaterial({ color: 0x15803d });
    const amberGlowMat = new THREE.MeshStandardMaterial({
      color: 0xf59e0b,
      emissive: 0xf59e0b,
      emissiveIntensity: 0.75,
      roughness: 0.2,
    });
    const cyanGlowMat = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x38bdf8,
      emissiveIntensity: 0.65,
      roughness: 0.2,
    });
    this.glowMats.push(amberGlowMat, cyanGlowMat);

    // Base architectural plaza deck + perimeter curb
    const pad = new THREE.Mesh(new THREE.BoxGeometry(padW, 0.12, padD), deckMat);
    pad.position.y = 0.04;
    pad.userData.hit = hit;
    cluster.add(pad);

    // Central paved promenade (east-west) + front entry walkway (north-south)
    const promenade = new THREE.Mesh(new THREE.BoxGeometry(padW - 1.2, 0.04, 2.2), walkwayMat);
    promenade.position.y = 0.11;
    promenade.userData.hit = hit;
    cluster.add(promenade);

    const entryWalk = new THREE.Mesh(new THREE.BoxGeometry(3.8, 0.04, padD * 0.5), walkwayMat);
    entryWalk.position.set(0, 0.114, padD * 0.25);
    entryWalk.userData.hit = hit;
    cluster.add(entryWalk);

    // Connecting access road from front gate (world z = -3.7) flush to Main Boulevard north curb (world z = -1.73)
    const asphaltMat = new THREE.MeshLambertMaterial({ color: 0x1f2937 });
    const curbMat = new THREE.MeshStandardMaterial({ color: 0x94a3b8, roughness: 0.78 });
    const stripeMat = new THREE.MeshBasicMaterial({ color: 0xf8fafc });
    const roadStartZ = padD * 0.5 - 0.05; // local +4.75 (world -3.75)
    const roadEndZ = 6.8; // world -1.70 (meets Main Boulevard north curb cleanly without overflowing)
    const roadLen = roadEndZ - roadStartZ;
    const roadCenterZ = (roadStartZ + roadEndZ) * 0.5;
    const accessRoad = new THREE.Mesh(new THREE.BoxGeometry(3.8, 0.056, roadLen), asphaltMat);
    accessRoad.position.set(0, 0.028, roadCenterZ);
    cluster.add(accessRoad);

    // Sidewalk curbs flanking connector road (stopping flush at boulevard north curb face)
    const curbLen = roadLen - 0.08;
    for (const cxOff of [-2.1, 2.1]) {
      const curb = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.095, curbLen), curbMat);
      curb.position.set(cxOff, 0.048, roadCenterZ - 0.04);
      cluster.add(curb);
    }

    // Center dash + pedestrian crosswalk stripes just before Main Boulevard
    const dash = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.012, 0.55), stripeMat);
    dash.position.set(0, 0.06, roadStartZ + 0.55);
    cluster.add(dash);
    for (const sx of [-1.25, -0.62, 0, 0.62, 1.25]) {
      const bar = new THREE.Mesh(new THREE.BoxGeometry(0.32, 0.012, 0.48), stripeMat);
      bar.position.set(sx, 0.06, roadEndZ - 0.42);
      cluster.add(bar);
    }

    // Perimeter boundary wall + dark steel architectural fence (with 5.0m front entrance opening)
    const wallBaseMat = new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.8 });
    const addBoundarySegment = (x: number, z: number, len: number, alongX: boolean) => {
      const lowWall = new THREE.Mesh(
        new THREE.BoxGeometry(alongX ? len : 0.22, 0.42, alongX ? 0.22 : len),
        wallBaseMat,
      );
      lowWall.position.set(x, 0.29, z);
      const topRail = new THREE.Mesh(
        new THREE.BoxGeometry(alongX ? len : 0.08, 0.07, alongX ? 0.08 : len),
        steelMat,
      );
      topRail.position.set(x, 0.84, z);
      const midRail = new THREE.Mesh(
        new THREE.BoxGeometry(alongX ? len : 0.06, 0.05, alongX ? 0.06 : len),
        steelMat,
      );
      midRail.position.set(x, 0.64, z);
      cluster.add(lowWall, topRail, midRail);

      const postCount = Math.max(2, Math.round(len / 2.6) + 1);
      for (let p = 0; p < postCount; p++) {
        const f = postCount === 1 ? 0 : p / (postCount - 1) - 0.5;
        const post = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.78, 0.11), steelMat);
        post.position.set(
          alongX ? x + f * len : x,
          0.49,
          alongX ? z : z + f * len,
        );
        cluster.add(post);
      }
    };
    const halfW = padW * 0.5 - 0.12;
    const halfD = padD * 0.5 - 0.12;
    addBoundarySegment(0, -halfD, padW - 0.24, true); // North back boundary
    addBoundarySegment(-halfW, 0, padD - 0.24, false); // West side boundary
    addBoundarySegment(halfW, 0, padD - 0.24, false); // East side boundary
    addBoundarySegment(-5.7, halfD, 6.35, true); // South-West front boundary
    addBoundarySegment(5.7, halfD, 6.35, true); // South-East front boundary

    // Front Entry Steel Portal & Live Illuminated Billboard (facing Main Boulevard / +Z)
    const signZ = halfD;
    const pillarGeo = new THREE.BoxGeometry(0.26, 3.3, 0.26);
    const pillarBaseGeo = new THREE.BoxGeometry(0.46, 0.48, 0.46);
    for (const px of [-2.55, 2.55]) {
      const pBase = new THREE.Mesh(pillarBaseGeo, wallBaseMat);
      pBase.position.set(px, 0.32, signZ);
      const pillar = new THREE.Mesh(pillarGeo, steelMat);
      pillar.position.set(px, 1.75, signZ);
      pillar.userData.hit = hit;
      cluster.add(pBase, pillar);
    }
    const headerBeam = new THREE.Mesh(new THREE.BoxGeometry(5.5, 0.2, 0.3), steelMat);
    headerBeam.position.set(0, 3.45, signZ);
    const headerGlow = new THREE.Mesh(new THREE.BoxGeometry(4.8, 0.06, 0.34), amberGlowMat);
    headerGlow.position.set(0, 3.33, signZ);
    cluster.add(headerBeam, headerGlow);

    const signTex = makeBannerTexture('ARTISAN QUARTER', 'TOOLWORKS · MCP HUB', '#0F172A', '#F59E0B');
    this.textures.push(signTex);
    const signMat = new THREE.MeshStandardMaterial({
      map: signTex,
      emissive: new THREE.Color('#F59E0B'),
      emissiveMap: signTex,
      emissiveIntensity: 0.6,
      roughness: 0.3,
    });
    this.glowMats.push(signMat);
    this.artisanSignMat = signMat;
    const sign = new THREE.Mesh(new THREE.BoxGeometry(4.8, 1.05, 0.18), signMat);
    sign.position.set(0, 2.78, signZ);
    sign.userData.hit = hit;
    cluster.add(sign);

    // Modern Campus Streetlights (6 gooseneck LED lamps along entry road, front boundary & back promenade)
    const lampGlowMat = new THREE.MeshStandardMaterial({
      color: 0xfef3c7,
      emissive: 0xfde68a,
      emissiveIntensity: 1.0,
      roughness: 0.15,
    });
    this.glowMats.push(lampGlowMat);
    const addStreetLamp = (lx: number, lz: number, armDirX: number) => {
      const lamp = new THREE.Group();
      lamp.position.set(lx, 0.1, lz);
      const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.08, 2.7, 6), steelMat);
      pole.position.y = 1.35;
      const arm = new THREE.Mesh(new THREE.BoxGeometry(0.55, 0.07, 0.07), steelMat);
      arm.position.set(armDirX * 0.25, 2.68, 0);
      const head = new THREE.Mesh(new THREE.BoxGeometry(0.34, 0.09, 0.18), lampGlowMat);
      head.position.set(armDirX * 0.42, 2.62, 0);
      lamp.add(pole, arm, head);
      cluster.add(lamp);
    };
    addStreetLamp(-2.3, roadCenterZ, 1);
    addStreetLamp(2.3, roadCenterZ, -1);
    addStreetLamp(-8.2, halfD - 0.35, 1);
    addStreetLamp(8.2, halfD - 0.35, -1);
    addStreetLamp(-8.2, -halfD + 0.35, 1);
    addStreetLamp(8.2, -halfD + 0.35, -1);

    // 5 Modern Sawtooth-Roof Maker Studios (3 along North row, 2 flanking South front entrance so gate stays wide open)
    const studioSlots: Array<{ hx: number; hz: number; faceSign: number }> = [
      { hx: -5.2, hz: -2.4, faceSign: 1 },
      { hx: 0.0, hz: -2.4, faceSign: 1 },
      { hx: 5.2, hz: -2.4, faceSign: 1 },
      { hx: -5.2, hz: 2.4, faceSign: -1 },
      { hx: 5.2, hz: 2.4, faceSign: -1 },
    ];
    for (let i = 0; i < studioSlots.length; i++) {
      const { hx, hz, faceSign } = studioSlots[i];

      const studio = new THREE.Group();
      studio.position.set(hx, 0.1, hz);

      // Foundation plinth
      const plinth = new THREE.Mesh(new THREE.BoxGeometry(3.7, 0.16, 2.5), steelMat);
      plinth.position.y = 0.08;
      plinth.userData.hit = hit;
      studio.add(plinth);

      // Main architectural concrete shell
      const body = new THREE.Mesh(new THREE.BoxGeometry(3.4, 1.85, 2.2), wallMat);
      body.position.y = 1.08;
      body.userData.hit = hit;
      studio.add(body);

      // Timber accent cladding strip on side
      const clad = new THREE.Mesh(new THREE.BoxGeometry(0.85, 1.82, 2.24), timberMat);
      clad.position.set(-1.15, 1.08, 0);
      clad.userData.hit = hit;
      studio.add(clad);

      // Steel corner framing columns
      const frameColGeo = new THREE.BoxGeometry(0.12, 1.9, 0.12);
      for (const fx of [-1.68, 1.68]) {
        for (const fz of [-1.08, 1.08]) {
          const fc = new THREE.Mesh(frameColGeo, steelMat);
          fc.position.set(fx, 1.1, fz);
          studio.add(fc);
        }
      }

      // Slanted industrial studio roof + skylight strip
      const roof = new THREE.Mesh(new THREE.BoxGeometry(3.65, 0.18, 2.55), roofMat);
      roof.position.set(0, 2.18, 0);
      roof.rotation.x = faceSign * -0.14;
      roof.userData.hit = hit;
      studio.add(roof);

      // Rooftop solar panel array
      const solar = new THREE.Mesh(new THREE.BoxGeometry(1.5, 0.06, 0.9), solarMat);
      solar.position.set(0.65, 2.34, -faceSign * 0.15);
      solar.rotation.x = faceSign * -0.14;
      studio.add(solar);

      // Wide glass studio bay window + steel awning
      const bayGlass = new THREE.Mesh(
        new THREE.BoxGeometry(1.9, 0.95, 0.08),
        i % 2 === 0 ? amberGlowMat : cyanGlowMat,
      );
      bayGlass.position.set(0.35, 1.12, faceSign * 1.11);
      studio.add(bayGlass);

      const awning = new THREE.Mesh(new THREE.BoxGeometry(2.2, 0.08, 0.42), steelMat);
      awning.position.set(0.35, 1.7, faceSign * 1.25);
      studio.add(awning);

      cluster.add(studio);
    }

    // Central MCP Relay Pylon in courtyard
    const pylonBase = new THREE.Mesh(new THREE.CylinderGeometry(0.62, 0.72, 0.24, 8), steelMat);
    pylonBase.position.set(0, 0.24, 0);
    const pylonCore = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.24, 1.85, 8), steelMat);
    pylonCore.position.set(0, 1.2, 0);
    const pylonRing = new THREE.Mesh(new THREE.TorusGeometry(0.38, 0.055, 8, 18), amberGlowMat);
    pylonRing.rotation.x = Math.PI / 2;
    pylonRing.position.set(0, 1.75, 0);
    const pylonOrb = new THREE.Mesh(new THREE.OctahedronGeometry(0.22, 0), cyanGlowMat);
    pylonOrb.position.set(0, 2.28, 0);
    cluster.add(pylonBase, pylonCore, pylonRing, pylonOrb);

    // 4 Corner architectural planter boxes + shrubs & warm path bollards
    for (const sx of [-7.9, 7.9]) {
      for (const sz of [-3.9, 3.9]) {
        const planter = new THREE.Mesh(new THREE.BoxGeometry(1.1, 0.36, 1.1), planterMat);
        planter.position.set(sx, 0.26, sz);
        const shrub = new THREE.Mesh(new THREE.DodecahedronGeometry(0.46, 0), foliageMat);
        shrub.position.set(sx, 0.68, sz);
        cluster.add(planter, shrub);
      }
    }
    for (const bx of [-6.8, -2.6, 2.6, 6.8]) {
      const post = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.06, 0.55, 6), steelMat);
      post.position.set(bx, 0.38, 0.92);
      const cap = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.06, 0.1, 6), amberGlowMat);
      cap.position.set(bx, 0.68, 0.92);
      cluster.add(post, cap);
    }

    this.group.add(cluster);
  }

  private buildColonyCluster(
    cx: number,
    cz: number,
    id: string,
    title: string,
    subtitle: string,
    accentHex: string,
    houseCount: number,
    roofHex: number,
    padW = 20,
    padD = 12.5,
  ): void {
    const cluster = new THREE.Group();
    cluster.position.set(cx, 0, cz);
    const hit: RaycastHit = {
      type: 'district',
      id,
      label: title,
      subtitle: `${subtitle} · Click to focus`,
    };

    // Neighborhood paved pad & central street
    const pad = new THREE.Mesh(
      new THREE.BoxGeometry(padW, 0.08, padD),
      new THREE.MeshLambertMaterial({ color: 0x475569 }),
    );
    pad.position.y = 0.02;
    pad.userData.hit = hit;
    cluster.add(pad);

    // Archway sign supported by two steel portal posts (no floating sign!)
    const signZ = -(padD * 0.46);
    const postMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.4, metalness: 0.5 });
    for (const px of [-2.3, 2.3]) {
      const post = new THREE.Mesh(new THREE.BoxGeometry(0.18, 3.2, 0.18), postMat);
      post.position.set(px, 1.65, signZ);
      cluster.add(post);
    }
    const signTex = makeBannerTexture(title, subtitle, '#0F172A', accentHex);
    this.textures.push(signTex);
    const signMat = new THREE.MeshStandardMaterial({
      map: signTex,
      emissive: new THREE.Color(accentHex),
      emissiveMap: signTex,
      emissiveIntensity: 0.55,
      roughness: 0.3,
    });
    this.glowMats.push(signMat);
    const sign = new THREE.Mesh(new THREE.BoxGeometry(4.4, 1.0, 0.16), signMat);
    sign.position.set(0, 2.85, signZ);
    sign.userData.hit = hit;
    cluster.add(sign);

    const wallMat = new THREE.MeshStandardMaterial({ color: 0xe2e8f0, roughness: 0.65 });
    const roofMat = new THREE.MeshStandardMaterial({ color: roofHex, roughness: 0.5 });
    const winMat = new THREE.MeshStandardMaterial({
      color: new THREE.Color(accentHex),
      emissive: new THREE.Color(accentHex),
      emissiveIntensity: 0.7,
      roughness: 0.2,
    });
    this.glowMats.push(winMat);

    const cols = Math.ceil(houseCount / 2);
    const rowOffset = padD > 10.5 ? 2.8 : 2.15;
    for (let i = 0; i < houseCount; i++) {
      const row = Math.floor(i / cols);
      const col = i % cols;
      let hx = (col - (cols - 1) / 2) * 4.4;
      // Leave central East-Bank Ave corridor (x = 98) clear inside Riverside Bot Town
      if (id === 'riverside-bot-town') {
        hx += hx < 0 ? -1.1 : 1.1;
      }
      const hz = row === 0 ? -rowOffset : rowOffset;
      const h = new THREE.Group();
      h.position.set(hx, 0.06, hz);
      const body = new THREE.Mesh(new THREE.BoxGeometry(2.6, 1.9, 2.2), wallMat);
      body.position.y = 0.95;
      body.userData.hit = hit;
      const roof = new THREE.Mesh(new THREE.ConeGeometry(2.1, 1.1, 4), roofMat);
      roof.rotation.y = Math.PI / 4;
      roof.position.y = 2.42;
      roof.userData.hit = hit;
      const win = new THREE.Mesh(new THREE.BoxGeometry(1.1, 0.6, 0.1), winMat);
      win.position.set(0, 1.05, row === 0 ? 1.12 : -1.12);
      h.add(body, roof, win);
      cluster.add(h);
    }

    this.group.add(cluster);
  }

  private buildRiverFarmlands(): void {
    const farms = new THREE.Group();
    const hit: RaycastHit = {
      type: 'district',
      id: 'river-farmlands',
      label: 'RIVERSIDE FARMLANDS',
      subtitle: 'South Valley Farms, Windmill & Orchard · Click to focus',
    };

    const soilMat = new THREE.MeshLambertMaterial({ color: 0x6b4423 });
    const wheatMat = new THREE.MeshLambertMaterial({ color: 0xeab308 });
    const cropGreenMat = new THREE.MeshLambertMaterial({ color: 0x22c55e });
    const cropDarkMat = new THREE.MeshLambertMaterial({ color: 0x15803d });
    const hayMat = new THREE.MeshLambertMaterial({ color: 0xfacc15 });
    const fenceMat = new THREE.MeshLambertMaterial({ color: 0x92400e });
    const dirtRoadMat = new THREE.MeshLambertMaterial({ color: 0xa16207 });
    const barnRedMat = new THREE.MeshLambertMaterial({ color: 0xb91c1c });
    const whiteMat = new THREE.MeshLambertMaterial({ color: 0xf8fafc });
    const siloMat = new THREE.MeshStandardMaterial({ color: 0xcbd5e1, roughness: 0.4, metalness: 0.35 });
    const roofDarkMat = new THREE.MeshLambertMaterial({ color: 0x334155 });

    // Helper to build a fenced crop plot with ploughed soil & crop rows
    const addCropPlot = (
      cx: number,
      cz: number,
      w: number,
      d: number,
      cropMat: THREE.MeshLambertMaterial,
      rows = 6,
    ) => {
      const plot = new THREE.Group();
      plot.position.set(cx, 0, cz);
      const bed = new THREE.Mesh(new THREE.BoxGeometry(w, 0.08, d), soilMat);
      bed.position.y = 0.03;
      bed.userData.hit = hit;
      plot.add(bed);

      const rowSpacing = (d - 1.0) / Math.max(1, rows - 1);
      for (let r = 0; r < rows; r++) {
        const rz = -d / 2 + 0.5 + r * rowSpacing;
        const rowMesh = new THREE.Mesh(new THREE.BoxGeometry(w - 0.9, 0.28, 0.42), cropMat);
        rowMesh.position.set(0, 0.18, rz);
        rowMesh.userData.hit = hit;
        plot.add(rowMesh);
      }

      // Perimeter split-rail wooden fence posts
      const postGeo = new THREE.BoxGeometry(0.14, 0.52, 0.14);
      for (let x = -w / 2; x <= w / 2; x += 2.4) {
        for (const z of [-d / 2, d / 2]) {
          const post = new THREE.Mesh(postGeo, fenceMat);
          post.position.set(x, 0.26, z);
          plot.add(post);
        }
      }
      const railN = new THREE.Mesh(new THREE.BoxGeometry(w, 0.08, 0.08), fenceMat);
      railN.position.set(0, 0.38, -d / 2);
      const railS = new THREE.Mesh(new THREE.BoxGeometry(w, 0.08, 0.08), fenceMat);
      railS.position.set(0, 0.38, d / 2);
      plot.add(railN, railS);
      farms.add(plot);
    };

    // 1. Dirt farm lane connecting Zoo South Bridge (18, 52) to South-East Farmstead (48, 62.5) north of crops/barn
    const bridgeRoad = new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.05, 5.5), dirtRoadMat);
    bridgeRoad.position.set(18, 0.025, 57.2);
    const eastFarmLane = new THREE.Mesh(new THREE.BoxGeometry(31, 0.05, 2.0), dirtRoadMat);
    eastFarmLane.position.set(32.5, 0.02, 58.0);
    farms.add(bridgeRoad, eastFarmLane);

    // 2. South-East Riverbend Farmstead (x = 34..62, z = 56..68): Barn, Silo, Windmill & Wheat/Veg Fields
    const farmstead = new THREE.Group();
    farmstead.position.set(48, 0, 62.5);

    // Classic Red Barn
    const barn = new THREE.Mesh(new THREE.BoxGeometry(4.4, 2.8, 3.6), barnRedMat);
    barn.position.set(0, 1.4, 0);
    barn.userData.hit = hit;
    const barnRoof = new THREE.Mesh(new THREE.ConeGeometry(3.4, 1.7, 4), roofDarkMat);
    barnRoof.rotation.y = Math.PI / 4;
    barnRoof.position.set(0, 3.6, 0);
    barnRoof.userData.hit = hit;
    const barnDoor = new THREE.Mesh(new THREE.BoxGeometry(1.4, 1.8, 0.14), whiteMat);
    barnDoor.position.set(0, 0.9, -1.82);
    farmstead.add(barn, barnRoof, barnDoor);

    // Grain Silo next to Barn
    const silo = new THREE.Mesh(new THREE.CylinderGeometry(0.95, 0.95, 4.4, 12), siloMat);
    silo.position.set(3.2, 2.2, 0.2);
    silo.userData.hit = hit;
    const siloCap = new THREE.Mesh(new THREE.SphereGeometry(0.95, 12, 6, 0, Math.PI * 2, 0, Math.PI / 2), barnRedMat);
    siloCap.position.set(3.2, 4.4, 0.2);
    farmstead.add(silo, siloCap);

    // Spinning Timber Windmill
    const millTower = new THREE.Mesh(new THREE.CylinderGeometry(0.45, 0.85, 5.2, 6), whiteMat);
    millTower.position.set(-4.0, 2.6, -0.4);
    millTower.userData.hit = hit;
    const millRoof = new THREE.Mesh(new THREE.ConeGeometry(0.7, 0.85, 6), barnRedMat);
    millRoof.position.set(-4.0, 5.55, -0.4);
    const bladeHub = new THREE.Group();
    bladeHub.position.set(-4.0, 4.6, -1.0);
    for (let b = 0; b < 4; b++) {
      const arm = new THREE.Group();
      arm.rotation.z = (b * Math.PI) / 2;
      const sail = new THREE.Mesh(new THREE.BoxGeometry(0.38, 1.85, 0.06), fenceMat);
      sail.position.y = 1.05;
      arm.add(sail);
      bladeHub.add(arm);
    }
    this.farmSpinners.push({ obj: bladeHub, axis: 'z', speed: 1.15 });
    farmstead.add(millTower, millRoof, bladeHub);

    // Farm Signboard
    const signTex = makeBannerTexture('RIVERSIDE FARMS', 'SOUTH VALLEY', '#14532D', '#FACC15');
    this.textures.push(signTex);
    const signMat = new THREE.MeshStandardMaterial({
      map: signTex,
      emissive: 0xfacc15,
      emissiveMap: signTex,
      emissiveIntensity: 0.4,
      roughness: 0.35,
    });
    this.glowMats.push(signMat);
    const farmSign = new THREE.Mesh(new THREE.BoxGeometry(3.8, 0.9, 0.14), signMat);
    farmSign.position.set(0, 2.2, -3.4);
    farmSign.userData.hit = hit;
    farmstead.add(farmSign);

    farms.add(farmstead);
    addCropPlot(37.5, 62.5, 8.5, 6.2, wheatMat, 6);
    addCropPlot(59.0, 62.5, 9.0, 6.2, cropGreenMat, 6);

    // 3. East Bank Pastures & Irrigation Waterwheel (x = 88..116, z = 40..56)
    addCropPlot(96.0, 44.0, 11.0, 6.5, wheatMat, 6);
    addCropPlot(96.0, 52.5, 11.0, 6.5, cropDarkMat, 6);

    // Hay bales & Apple Orchard on East Bank
    for (const [hx, hz] of [[104.5, 42.5], [106.2, 43.4], [105.0, 45.0]] as Array<[number, number]>) {
      const bale = new THREE.Mesh(new THREE.CylinderGeometry(0.45, 0.45, 0.85, 10), hayMat);
      bale.rotation.z = Math.PI / 2;
      bale.position.set(hx, 0.45, hz);
      farms.add(bale);
    }
    const trunkMat = new THREE.MeshLambertMaterial({ color: 0x78350f });
    for (let i = 0; i < 6; i++) {
      const tx = 106.0 + (i % 3) * 3.8;
      const tz = 48.0 + Math.floor(i / 3) * 4.0;
      const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.24, 1.4, 6), trunkMat);
      trunk.position.set(tx, 0.7, tz);
      const canopy = new THREE.Mesh(new THREE.DodecahedronGeometry(1.05, 0), cropDarkMat);
      canopy.position.set(tx, 2.0, tz);
      canopy.userData.hit = hit;
      farms.add(trunk, canopy);
    }

    // Farm Tractor parked beside East Bank fields
    const tractor = new THREE.Group();
    tractor.position.set(88.5, 0, 48.2);
    const tBody = new THREE.Mesh(new THREE.BoxGeometry(1.4, 0.75, 0.9), barnRedMat);
    tBody.position.y = 0.65;
    const tCab = new THREE.Mesh(new THREE.BoxGeometry(0.75, 0.75, 0.82), whiteMat);
    tCab.position.set(-0.25, 1.25, 0);
    const wheelGeo = new THREE.CylinderGeometry(0.42, 0.42, 0.24, 10);
    wheelGeo.rotateX(Math.PI / 2);
    for (const [wx, wz] of [[-0.45, 0.52], [-0.45, -0.52], [0.48, 0.48], [0.48, -0.48]] as Array<[number, number]>) {
      const w = new THREE.Mesh(wheelGeo, roofDarkMat);
      w.position.set(wx, 0.42, wz);
      tractor.add(w);
    }
    tractor.add(tBody, tCab);
    farms.add(tractor);

    // Irrigation Waterwheel turning right on the East River bank (x = 76.1, z = 44.0)
    const wheelHub = new THREE.Group();
    wheelHub.position.set(76.1, 1.0, 44.0);
    const rim = new THREE.Mesh(new THREE.TorusGeometry(1.15, 0.12, 6, 16), fenceMat);
    rim.rotation.y = Math.PI / 2;
    wheelHub.add(rim);
    for (let s = 0; s < 6; s++) {
      const spoke = new THREE.Mesh(new THREE.BoxGeometry(0.14, 2.25, 0.24), fenceMat);
      spoke.rotation.x = (s * Math.PI) / 6;
      wheelHub.add(spoke);
    }
    this.farmSpinners.push({ obj: wheelHub, axis: 'x', speed: 1.4 });
    farms.add(wheelHub);

    // Grazing Sheep on East Pasture
    for (let s = 0; s < 4; s++) {
      const sg = new THREE.Group();
      const wool = new THREE.Mesh(new THREE.SphereGeometry(0.36, 8, 6), whiteMat);
      wool.scale.set(1.2, 0.9, 0.95);
      wool.position.y = 0.42;
      const head = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.22, 0.22), roofDarkMat);
      head.position.set(0.38, 0.52, 0);
      sg.add(wool, head);
      const bx = 104.5 + (s % 2) * 3.2;
      const bz = 53.0 + Math.floor(s / 2) * 2.6;
      sg.position.set(bx, 0, bz);
      farms.add(sg);
      this.farmSheep.push({ group: sg, baseX: bx, baseZ: bz, phase: s * 1.4 });
    }

    // 4. South-West Valley Crop Fields (x = -34..-12, z = 60..67)
    addCropPlot(-28.0, 62.5, 11.0, 6.2, wheatMat, 6);
    addCropPlot(-15.5, 62.5, 10.0, 6.2, cropGreenMat, 6);

    this.group.add(farms);
  }

  onEnvironment(_phase: TimeOfDayPhase, hour: number, dramaticSeasons = false): void {
    const clock = resolveCityClock('auto', new Date(), { dramaticSeasons });
    const blended = resolveBlendedEnvironment(hour, clock.season, clock.sunriseHour, clock.sunsetHour);
    const nightGlow = Math.max(0, Math.min(1, (blended.lampEmissiveIntensity - 0.12) / 1.8));
    for (const m of this.glowMats) m.emissiveIntensity = 0.28 + nightGlow * 1.15;
    for (const w of this.waterMats) w.emissiveIntensity = 0.14 + nightGlow * 0.42;
  }

  update(dt: number, elapsed: number, _snapshot: VillageWorldSnapshot): void {
    // Scroll river ripple texture smoothly downstream along the spline UVs
    if (this.riverTex) {
      this.riverTex.offset.y = (this.riverTex.offset.y - dt * 0.42) % 1;
    }
    // Glide boats & ducks smoothly back-and-forth along open river stretches (never clipping bridges)
    if (this.riverCurve) {
      for (const v of this.riverVessels) {
        const wave = 0.5 - 0.5 * Math.cos(elapsed * v.speed * Math.PI * 2 + v.offset * Math.PI * 2);
        const dir = Math.sin(elapsed * v.speed * Math.PI * 2 + v.offset * Math.PI * 2) >= 0 ? 1 : -1;
        const t = v.tMin + wave * (v.tMax - v.tMin);
        const pt = this.riverCurve.getPoint(t);
        const tan = this.riverCurve.getTangent(t).normalize();
        const nx = -tan.z;
        const nz = tan.x;
        v.group.position.set(
          pt.x + nx * v.lateral,
          0.05 + Math.sin(elapsed * 2.5 + v.offset * 12) * 0.025,
          pt.z + nz * v.lateral,
        );
        v.group.rotation.y = Math.atan2(tan.x * dir, tan.z * dir);
      }
    }
    for (const sp of this.farmSpinners) {
      if (sp.axis === 'z') sp.obj.rotation.z = elapsed * sp.speed;
      else sp.obj.rotation.x = elapsed * sp.speed;
    }
    for (const sh of this.farmSheep) {
      const t = elapsed * 0.75 + sh.phase;
      sh.group.position.x = sh.baseX + Math.sin(t) * 0.55;
      sh.group.position.y = Math.abs(Math.sin(t * 2.4)) * 0.08;
      sh.group.rotation.y = Math.cos(t) >= 0 ? 0 : Math.PI;
    }
    for (const a of this.animals) {
      const t = elapsed + a.phase;
      if (a.kind === 'giraffe') {
        const dx = Math.sin(t * 0.45) * 0.85;
        const dz = Math.cos(t * 0.35) * 0.55;
        a.group.position.x = a.baseX + dx;
        a.group.position.z = a.baseZ + dz;
        a.group.position.y = 0.09 + Math.abs(Math.sin(t * 2.2)) * 0.04;
        a.group.rotation.y = Math.atan2(Math.cos(t * 0.45) * 0.45 * 0.85, -Math.sin(t * 0.35) * 0.35 * 0.55);
        if (a.neckOrHead) a.neckOrHead.rotation.x = Math.sin(t * 1.1) * 0.28;
      } else if (a.kind === 'elephant') {
        const dx = Math.sin(t * 0.32) * 0.9;
        const dz = Math.cos(t * 0.28) * 0.45;
        a.group.position.x = a.baseX + dx;
        a.group.position.z = a.baseZ + dz;
        a.group.rotation.y = Math.atan2(Math.cos(t * 0.32) * 0.32 * 0.9, -Math.sin(t * 0.28) * 0.28 * 0.45);
        a.group.rotation.z = Math.sin(t * 1.4) * 0.04;
        if (a.neckOrHead) a.neckOrHead.rotation.y = Math.sin(t * 0.9) * 0.32;
      } else if (a.kind === 'panda') {
        const dx = Math.sin(t * 0.6) * 0.7;
        const dz = Math.cos(t * 0.5) * 0.5;
        a.group.position.x = a.baseX + dx;
        a.group.position.z = a.baseZ + dz;
        a.group.position.y = 0.06 + Math.abs(Math.sin(t * 3.0)) * 0.06;
        a.group.rotation.y = Math.atan2(Math.cos(t * 0.6) * 0.6 * 0.7, -Math.sin(t * 0.5) * 0.5 * 0.5);
        if (a.neckOrHead) a.neckOrHead.rotation.z = Math.sin(t * 2.1) * 0.22;
      } else if (a.kind === 'flamingo') {
        a.group.position.x = a.baseX + Math.sin(t * 0.75) * 0.48;
        a.group.position.z = a.baseZ + Math.cos(t * 0.65) * 0.38;
        a.group.position.y = 0.1 + Math.abs(Math.sin(t * 2.6)) * 0.04;
        a.group.rotation.y = Math.atan2(Math.cos(t * 0.75) * 0.48, -Math.sin(t * 0.65) * 0.38);
      } else if (a.kind === 'lion') {
        const onRock = Math.hypot(a.baseX - 10.5, a.baseZ - 4.6) < 0.5;
        const rx = onRock ? 0.28 : 0.65;
        const rz = onRock ? 0.22 : 0.42;
        const dx = Math.sin(t * 0.55) * rx;
        const dz = Math.cos(t * 0.42) * rz;
        a.group.position.x = a.baseX + dx;
        a.group.position.z = a.baseZ + dz;
        a.group.position.y = (onRock ? 1.05 : 0.09) + Math.abs(Math.sin(t * 2.8)) * 0.04;
        a.group.rotation.y = Math.atan2(Math.cos(t * 0.55) * 0.55 * rx, -Math.sin(t * 0.42) * 0.42 * rz);
        if (a.neckOrHead) a.neckOrHead.rotation.y = Math.sin(t * 0.8) * 0.35;
      }
    }
  }

  dispose(): void {
    for (const t of this.textures) t.dispose();
    this.textures = [];
    this.group.traverse((obj) => {
      if (obj instanceof THREE.Mesh) {
        obj.geometry.dispose();
        if (Array.isArray(obj.material)) obj.material.forEach((m) => m.dispose());
        else obj.material.dispose();
      }
    });
    this.group.clear();
  }
}

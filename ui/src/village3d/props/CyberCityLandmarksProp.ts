import * as THREE from 'three';
import { resolveCityClock } from '../engine/CityClock';
import { resolveBlendedEnvironment } from '../engine/LightingTheme';
import { batchStaticMeshes } from '../engine/StaticBatcher';
import { NIGHT_MARKET_POS, NIGHT_MARKET_SPOTS, type VenueSpot } from './CommunityProp';
import type {
  PropMountContext,
  RaycastHit,
  TimeOfDayPhase,
  VillageProp,
  VillageWorldSnapshot,
} from '../types';

export const HUB_SPIRE_POS = { x: 4.6, y: 0, z: -12.0 } as const;
export const MEMORY_VAULT_POS = { x: -10.5, y: 0, z: -11.8 } as const;
export const APPROVALS_BEACON_POS = { x: 19.8, y: 0, z: -3.4 } as const;
export const CYBER_ARCADE_POS = { x: -2.0, y: 0, z: 14.5 } as const;
export const ARCADE_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: -3.5, y: 0.02, z: 12.25, facingAngle: 0, sit: false, indoor: false },
  { x: -2.0, y: 0.02, z: 12.25, facingAngle: 0, sit: false, indoor: false },
  { x: -0.5, y: 0.02, z: 12.25, facingAngle: 0, sit: false, indoor: false },
];

function makeNeonSignTexture(title: string, subtitle: string, accent: string): THREE.CanvasTexture {
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 96;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.fillStyle = '#0B1120';
    ctx.fillRect(0, 0, 256, 96);
    ctx.strokeStyle = accent;
    ctx.lineWidth = 4;
    ctx.strokeRect(5, 5, 246, 86);
    ctx.fillStyle = accent;
    ctx.font = 'bold 30px ui-sans-serif, system-ui, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(title, 128, 36, 230);
    ctx.fillStyle = '#E2E8F0';
    ctx.font = 'bold 16px ui-monospace, monospace';
    ctx.fillText(subtitle, 128, 68, 230);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  return tex;
}

/**
 * Expanded Cyber City Landmarks:
 * 1. Hub Spire / oMLX Core (pulses with live A2A packet traffic)
 * 2. Memory Vault / Holo-Library (rotating holographic Knowledge Graph cluster)
 * 3. Cyber Night Market & Ramen Bar (neon evening/night venue for soul.md routines)
 * 4. Approvals Holo-Beacon (amber gate outside Central Office when HITL approvals are pending)
 */
export class CyberCityLandmarksProp implements VillageProp {
  readonly id = 'cyber-city-landmarks';

  private group = new THREE.Group();
  private spireRings: THREE.Mesh[] = [];
  private spireCoreMat: THREE.MeshStandardMaterial | null = null;
  private holoCluster = new THREE.Group();
  private holoMats: THREE.MeshStandardMaterial[] = [];
  private graphPulseEnd = 0;
  private lastSeenGraphPulseTs = 0;
  private lanternMats: THREE.MeshStandardMaterial[] = [];
  private signMats: THREE.MeshStandardMaterial[] = [];
  private approvalRing: THREE.Mesh | null = null;
  private approvalRingMat: THREE.MeshStandardMaterial | null = null;
  private approvalOrb: THREE.Mesh | null = null;
  private steamMeshes: Array<{ mesh: THREE.Mesh; offset: number }> = [];
  private monorailTrainEast: THREE.Group | null = null;
  private monorailTrainWest: THREE.Group | null = null;
  private skylineGlowMats: THREE.MeshStandardMaterial[] = [];
  private textures: THREE.Texture[] = [];
  private isDarkSky = false;
  private dramaticSeasons = false;

  mount(ctx: PropMountContext): void {
    this.isDarkSky = ctx.phase === 'night' || ctx.phase === 'dusk';
    this.dramaticSeasons = Boolean(ctx.dramaticSeasons);
    this.buildHubSpire();
    this.buildMemoryVault();
    this.buildNightMarket();
    this.buildApprovalsBeacon();
    this.buildMidtownArcade();
    this.buildElevatedMonorail();
    this.buildUptownSkyline();
    batchStaticMeshes(this.group, [
      this.monorailTrainEast,
      this.monorailTrainWest,
      this.holoCluster,
      this.approvalRing,
      this.approvalOrb,
      ...this.spireRings,
      ...this.steamMeshes.map((s) => s.mesh),
    ]);
    this.onEnvironment(ctx.phase, ctx.hour, this.dramaticSeasons);
    ctx.root.add(this.group);
  }

  private buildHubSpire(): void {
    const spire = new THREE.Group();
    spire.position.set(HUB_SPIRE_POS.x, 0, HUB_SPIRE_POS.z);

    // Tiered plinth
    const baseMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.5, metalness: 0.35 });
    const base = new THREE.Mesh(new THREE.CylinderGeometry(1.7, 2.2, 0.7, 8), baseMat);
    base.position.y = 0.35;
    spire.add(base);

    // Tall sleek central pylon
    const spireHit: RaycastHit = {
      type: 'hub_spire',
      id: 'hub-spire',
      label: 'Hub Spire · oMLX Core',
      subtitle: 'Click to open System Settings & LLM Endpoints',
    };
    const towerMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.35, metalness: 0.65 });
    const pylon = new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.95, 7.6, 8), towerMat);
    pylon.position.y = 4.5;
    pylon.userData.hit = spireHit;
    spire.add(pylon);

    // Glowing inner core crystal
    this.spireCoreMat = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x0ea5e9,
      emissiveIntensity: 1.2,
      roughness: 0.2,
    });
    const core = new THREE.Mesh(new THREE.OctahedronGeometry(0.68, 0), this.spireCoreMat);
    core.position.y = 8.9;
    spire.add(core);

    // 3 floating neon rings around the spire
    for (let i = 0; i < 3; i++) {
      const ringMat = new THREE.MeshStandardMaterial({
        color: i === 1 ? 0xa855f7 : 0x38bdf8,
        emissive: i === 1 ? 0x9333ea : 0x0284c7,
        emissiveIntensity: 1.1,
        roughness: 0.25,
      });
      const ring = new THREE.Mesh(new THREE.TorusGeometry(1.05 + i * 0.24, 0.06, 8, 24), ringMat);
      ring.rotation.x = Math.PI / 2;
      ring.position.y = 3.2 + i * 1.9;
      spire.add(ring);
      this.spireRings.push(ring);
    }

    this.group.add(spire);
  }

  private buildMemoryVault(): void {
    const vault = new THREE.Group();
    vault.position.set(MEMORY_VAULT_POS.x, 0, MEMORY_VAULT_POS.z);

    // Cozy stone-and-glass archive pavilion
    const vaultHit: RaycastHit = {
      type: 'memory_vault',
      id: 'memory-vault',
      label: 'Memory Vault · Holo-Library',
      subtitle: 'Click to explore Knowledge Graph & Memories',
    };
    const wallMat = new THREE.MeshStandardMaterial({ color: 0x1f2937, roughness: 0.55, metalness: 0.25 });
    const body = new THREE.Mesh(new THREE.BoxGeometry(3.8, 2.6, 2.8), wallMat);
    body.position.y = 1.3;
    body.userData.hit = vaultHit;
    vault.add(body);

    const glassMat = new THREE.MeshStandardMaterial({
      color: 0x10b981,
      emissive: 0x059669,
      emissiveIntensity: 0.55,
      transparent: true,
      opacity: 0.72,
      roughness: 0.15,
    });
    this.holoMats.push(glassMat);
    const facade = new THREE.Mesh(new THREE.BoxGeometry(3.2, 1.5, 0.12), glassMat);
    facade.position.set(0, 1.45, 1.42);
    vault.add(facade);

    const roof = new THREE.Mesh(
      new THREE.BoxGeometry(4.2, 0.24, 3.2),
      new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.4, metalness: 0.45 }),
    );
    roof.position.y = 2.72;
    vault.add(roof);

    // Signboard
    const signTex = makeNeonSignTexture('MEMORY VAULT', 'KNOWLEDGE GRAPH', '#10B981');
    this.textures.push(signTex);
    const signMat = new THREE.MeshStandardMaterial({
      map: signTex,
      emissive: 0x10b981,
      emissiveMap: signTex,
      emissiveIntensity: 0.65,
      roughness: 0.3,
    });
    this.signMats.push(signMat);
    const sign = new THREE.Mesh(new THREE.BoxGeometry(2.4, 0.72, 0.1), signMat);
    sign.position.set(0, 3.25, 1.45);
    vault.add(sign);

    // Floating holographic node constellation above the roof
    this.holoCluster.position.set(0, 4.45, 0);
    const nodeOffsets: Array<[number, number, number]> = [
      [0, 0, 0],
      [0.65, 0.28, 0.3],
      [-0.6, 0.35, -0.25],
      [0.2, -0.35, 0.55],
      [-0.4, -0.25, 0.45],
    ];
    for (const [nx, ny, nz] of nodeOffsets) {
      const m = new THREE.MeshStandardMaterial({
        color: 0x34d399,
        emissive: 0x10b981,
        emissiveIntensity: 1.25,
        roughness: 0.2,
      });
      this.holoMats.push(m);
      const orb = new THREE.Mesh(new THREE.IcosahedronGeometry(nx === 0 ? 0.24 : 0.14, 0), m);
      orb.position.set(nx, ny, nz);
      this.holoCluster.add(orb);
    }
    vault.add(this.holoCluster);

    this.group.add(vault);
  }

  private buildNightMarket(): void {
    const market = new THREE.Group();
    market.position.set(NIGHT_MARKET_POS.x, 0, NIGHT_MARKET_POS.z);

    // Timber & dark steel ramen stall body
    const woodMat = new THREE.MeshStandardMaterial({ color: 0x7c4a2d, roughness: 0.75 });
    const steelMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.4, metalness: 0.5 });

    const marketHit: RaycastHit = {
      type: 'night_market',
      id: 'night-market',
      label: 'Cyber Night Market · Ramen Bar',
      subtitle: 'Click to focus evening hangout',
    };
    const backWall = new THREE.Mesh(new THREE.BoxGeometry(4.2, 2.5, 1.6), steelMat);
    backWall.position.set(0, 1.25, -0.4);
    backWall.userData.hit = marketHit;
    market.add(backWall);

    // Warm serving counter facing South (+Z toward boulevard)
    const counter = new THREE.Mesh(new THREE.BoxGeometry(3.8, 0.92, 0.72), woodMat);
    counter.position.set(0, 0.46, 0.92);
    market.add(counter);

    // Slanted canopy roof with neon cyan trim
    const canopy = new THREE.Mesh(new THREE.BoxGeometry(4.6, 0.22, 3.0), steelMat);
    canopy.position.set(0, 2.65, 0.35);
    canopy.rotation.x = 0.08;
    market.add(canopy);

    // Neon ramen sign on roof front
    const signTex = makeNeonSignTexture('NIGHT MARKET', 'CYBER RAMEN BAR', '#F472B6');
    this.textures.push(signTex);
    const signMat = new THREE.MeshStandardMaterial({
      map: signTex,
      emissive: 0xf472b6,
      emissiveMap: signTex,
      emissiveIntensity: 0.85,
      roughness: 0.25,
    });
    this.signMats.push(signMat);
    const sign = new THREE.Mesh(new THREE.BoxGeometry(2.7, 0.82, 0.12), signMat);
    sign.position.set(0, 3.15, 1.65);
    market.add(sign);

    // Hanging glowing paper/neon lanterns along the awning
    const lanternColors = [0xf43f5e, 0xf59e0b, 0xec4899, 0x38bdf8, 0xf43f5e];
    for (let i = 0; i < lanternColors.length; i++) {
      const lMat = new THREE.MeshStandardMaterial({
        color: lanternColors[i],
        emissive: lanternColors[i],
        emissiveIntensity: 1.0,
        roughness: 0.35,
      });
      this.lanternMats.push(lMat);
      const lantern = new THREE.Mesh(new THREE.SphereGeometry(0.18, 10, 8), lMat);
      lantern.scale.set(1, 1.28, 1);
      lantern.position.set(-1.6 + i * 0.8, 2.25, 1.62);
      market.add(lantern);
    }

    // Ramen bar stools aligned with NIGHT_MARKET_SPOTS
    const stoolMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.5 });
    for (const spot of NIGHT_MARKET_SPOTS) {
      const lx = spot.x - NIGHT_MARKET_POS.x;
      const lz = spot.z - NIGHT_MARKET_POS.z;
      const stool = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.2, 0.42, 10), stoolMat);
      stool.position.set(lx, 0.21, lz);
      market.add(stool);
    }

    // Subtle rising steam wisps above the counter
    const steamMat = new THREE.MeshBasicMaterial({
      color: 0xf8fafc,
      transparent: true,
      opacity: 0.22,
      depthWrite: false,
    });
    for (let i = 0; i < 3; i++) {
      const puff = new THREE.Mesh(new THREE.SphereGeometry(0.14, 8, 6), steamMat);
      puff.position.set(-0.7 + i * 0.7, 1.15, 0.9);
      market.add(puff);
      this.steamMeshes.push({ mesh: puff, offset: i * 2.1 });
    }

    this.group.add(market);
  }

  private buildApprovalsBeacon(): void {
    const beacon = new THREE.Group();
    beacon.position.set(APPROVALS_BEACON_POS.x, 0, APPROVALS_BEACON_POS.z);

    const hit: RaycastHit = {
      type: 'approvals',
      id: 'approvals-beacon',
      label: 'Approvals Holo-Gate',
      subtitle: 'Click to review pending HITL approvals',
    };

    const pedMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.45, metalness: 0.5 });
    const ped = new THREE.Mesh(new THREE.CylinderGeometry(0.38, 0.48, 0.9, 8), pedMat);
    ped.position.y = 0.45;
    ped.userData.hit = hit;
    beacon.add(ped);

    this.approvalRingMat = new THREE.MeshStandardMaterial({
      color: 0xf59e0b,
      emissive: 0xf59e0b,
      emissiveIntensity: 0.2,
      roughness: 0.25,
    });
    this.approvalRing = new THREE.Mesh(new THREE.TorusGeometry(0.55, 0.06, 8, 20), this.approvalRingMat);
    this.approvalRing.rotation.x = Math.PI / 2;
    this.approvalRing.position.y = 1.25;
    this.approvalRing.userData.hit = hit;
    beacon.add(this.approvalRing);

    this.approvalOrb = new THREE.Mesh(new THREE.OctahedronGeometry(0.24, 0), this.approvalRingMat);
    this.approvalOrb.position.y = 1.65;
    this.approvalOrb.userData.hit = hit;
    beacon.add(this.approvalOrb);

    this.group.add(beacon);
  }

  private buildMidtownArcade(): void {
    const arcade = new THREE.Group();
    arcade.position.set(CYBER_ARCADE_POS.x, 0, CYBER_ARCADE_POS.z);

    const arcadeHit: RaycastHit = {
      type: 'arcade',
      id: 'midtown-arcade',
      label: 'Midtown Cyber Arcade',
      subtitle: 'Click to focus Midtown Lounge',
    };
    const wallMat = new THREE.MeshStandardMaterial({ color: 0x1e1b4b, roughness: 0.45, metalness: 0.35 });
    const body = new THREE.Mesh(new THREE.BoxGeometry(5.2, 3.0, 3.4), wallMat);
    body.position.y = 1.5;
    body.userData.hit = arcadeHit;
    arcade.add(body);

    const trimMat = new THREE.MeshStandardMaterial({
      color: 0xa855f7,
      emissive: 0x9333ea,
      emissiveIntensity: 0.9,
      roughness: 0.25,
    });
    this.skylineGlowMats.push(trimMat);
    const roofTrim = new THREE.Mesh(new THREE.BoxGeometry(5.5, 0.22, 3.7), trimMat);
    roofTrim.position.y = 3.05;
    arcade.add(roofTrim);

    // Glowing arcade window panels facing North (-Z toward South Park Lane)
    const winColors = [0x38bdf8, 0xf472b6, 0x22d3ee];
    winColors.forEach((col, i) => {
      const wMat = new THREE.MeshStandardMaterial({
        color: col,
        emissive: col,
        emissiveIntensity: 0.75,
        roughness: 0.2,
      });
      this.skylineGlowMats.push(wMat);
      const win = new THREE.Mesh(new THREE.BoxGeometry(1.1, 1.35, 0.12), wMat);
      win.position.set(-1.5 + i * 1.5, 1.3, -1.72);
      arcade.add(win);
    });

    const signTex = makeNeonSignTexture('CYBER ARCADE', 'MIDTOWN LOUNGE', '#A855F7');
    this.textures.push(signTex);
    const signMat = new THREE.MeshStandardMaterial({
      map: signTex,
      emissive: 0xa855f7,
      emissiveMap: signTex,
      emissiveIntensity: 0.85,
      roughness: 0.25,
    });
    this.signMats.push(signMat);
    const sign = new THREE.Mesh(new THREE.BoxGeometry(3.1, 0.88, 0.14), signMat);
    sign.position.set(0, 3.65, -1.74);
    arcade.add(sign);

    this.group.add(arcade);
  }

  private buildElevatedMonorail(): void {
    const railGroup = new THREE.Group();
    const railY = 6.2;
    const railZ = -16.8;
    // Match Main Boulevard horizon span (-166..+284) so the elevated metro stretches seamlessly into the fog
    const startX = -166;
    const endX = 284;
    const totalLen = endX - startX;
    const midX = (startX + endX) / 2;

    const pierMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.55, metalness: 0.4 });
    const trackMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.4, metalness: 0.6 });
    const stripMat = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x0ea5e9,
      emissiveIntensity: 0.85,
      roughness: 0.25,
    });
    this.skylineGlowMats.push(stripMat);

    // Twin elevated guideways spanning continuously from horizon to horizon (-166..+194)
    for (const dz of [-0.62, 0.62]) {
      const beam = new THREE.Mesh(new THREE.BoxGeometry(totalLen, 0.38, 0.68), trackMat);
      beam.position.set(midX, railY, railZ + dz);
      railGroup.add(beam);
      const underStrip = new THREE.Mesh(new THREE.BoxGeometry(totalLen, 0.08, 0.18), stripMat);
      underStrip.position.set(midX, railY - 0.22, railZ + dz);
      railGroup.add(underStrip);
    }

    // Support piers spaced every 16 units all the way to the horizon (skipping river channel x = 69..85 and Hydro Dam road x = 109..114)
    for (let x = startX + 6; x <= endX - 6; x += 16) {
      if (x > 69 && x < 85) continue;
      const pierX = x > 109 && x < 114 ? 116.5 : x;
      const pier = new THREE.Mesh(new THREE.BoxGeometry(0.65, railY, 1.95), pierMat);
      pier.position.set(pierX, railY / 2, railZ);
      railGroup.add(pier);
    }

    // Helper to build a sleek 3-car glowing cyber metro train
    const makeTrain = (accentHex: number): THREE.Group => {
      const train = new THREE.Group();
      const carBodyMat = new THREE.MeshStandardMaterial({ color: 0xe2e8f0, roughness: 0.3, metalness: 0.45 });
      const carWinMat = new THREE.MeshStandardMaterial({
        color: accentHex,
        emissive: accentHex,
        emissiveIntensity: 0.95,
        roughness: 0.15,
      });
      this.skylineGlowMats.push(carWinMat);
      for (let c = -1; c <= 1; c++) {
        const car = new THREE.Mesh(new THREE.BoxGeometry(3.2, 0.82, 0.92), carBodyMat);
        car.position.x = c * 3.55;
        train.add(car);
        const winStrip = new THREE.Mesh(new THREE.BoxGeometry(2.7, 0.26, 0.96), carWinMat);
        winStrip.position.set(c * 3.55, 0.1, 0);
        train.add(winStrip);
      }
      return train;
    };

    const eastTrain = makeTrain(0x38bdf8);
    eastTrain.position.set(startX, railY + 0.6, railZ + 0.62);
    this.monorailTrainEast = eastTrain;

    const westTrain = makeTrain(0xf472b6);
    westTrain.position.set(endX, railY + 0.6, railZ - 0.62);
    this.monorailTrainWest = westTrain;

    railGroup.add(eastTrain, westTrain);
    this.group.add(railGroup);
  }

  private buildUptownSkyline(): void {
    const skyline = new THREE.Group();
    const towerSpecs: Array<{ x: number; z: number; w: number; h: number; d: number; accent: number }> = [
      { x: -56, z: -28, w: 5.8, h: 19, d: 5.2, accent: 0xf59e0b },
      { x: -42, z: -26, w: 5.5, h: 17, d: 5.0, accent: 0x38bdf8 },
      { x: -31, z: -30, w: 6.4, h: 25, d: 5.6, accent: 0xf472b6 },
      { x: -19, z: -27, w: 5.2, h: 20, d: 4.8, accent: 0x22d3ee },
      { x: -6, z: -32, w: 7.2, h: 36, d: 6.2, accent: 0xa855f7 },
      { x: 9, z: -30, w: 6.0, h: 24, d: 5.2, accent: 0x38bdf8 },
      { x: 22, z: -33, w: 7.4, h: 40, d: 6.4, accent: 0x10b981 },
      { x: 36, z: -29, w: 5.8, h: 22, d: 5.0, accent: 0xf59e0b },
      { x: 49, z: -31, w: 6.6, h: 28, d: 5.6, accent: 0x38bdf8 },
      { x: 62, z: -27, w: 5.4, h: 18, d: 4.8, accent: 0xec4899 },
      // Shifted cleanly east of the Hydroelectric Dam & winding access road corridor (x = 72..101)
      { x: 106, z: -29, w: 6.2, h: 26, d: 5.4, accent: 0x22d3ee },
      { x: 118, z: -27, w: 5.8, h: 21, d: 5.0, accent: 0xa855f7 },
    ];

    const bodyShades = [0x1e293b, 0x0f172a, 0x263449, 0x1e1b4b];
    const bodyMats = bodyShades.map(
      (c) => new THREE.MeshStandardMaterial({ color: c, roughness: 0.42, metalness: 0.48 }),
    );
    towerSpecs.forEach((spec, idx) => {
      const mat = bodyMats[idx % bodyMats.length];
      const tower = new THREE.Mesh(new THREE.BoxGeometry(spec.w, spec.h, spec.d), mat);
      tower.position.set(spec.x, spec.h / 2, spec.z);
      skyline.add(tower);

      const accentMat = new THREE.MeshStandardMaterial({
        color: spec.accent,
        emissive: spec.accent,
        emissiveIntensity: 0.75,
        roughness: 0.25,
      });
      this.skylineGlowMats.push(accentMat);

      // Stepped upper penthouse tier on taller/alternate skyscrapers for organic silhouette diversity
      let topY = spec.h;
      if (idx % 2 === 0 || spec.h >= 28) {
        const tierH = 3.2 + (idx % 3) * 1.4;
        const tierW = spec.w * 0.68;
        const tierD = spec.d * 0.68;
        const tier = new THREE.Mesh(new THREE.BoxGeometry(tierW, tierH, tierD), mat);
        tier.position.set(spec.x + ((idx % 3) - 1) * 0.35, spec.h + tierH * 0.5, spec.z);
        skyline.add(tier);
        topY = spec.h + tierH;
      }

      // Rooftop neon crown trim
      const crown = new THREE.Mesh(new THREE.BoxGeometry(spec.w + 0.16, 0.28, spec.d + 0.16), accentMat);
      crown.position.set(spec.x, spec.h - 0.35, spec.z);
      skyline.add(crown);

      // Rooftop comms spire + glowing beacon on select tall towers
      if (spec.h >= 24 || idx % 3 === 1) {
        const spireH = 3.5 + (idx % 4) * 1.1;
        const spire = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.16, spireH, 6), mat);
        spire.position.set(spec.x, topY + spireH * 0.5, spec.z);
        const beacon = new THREE.Mesh(new THREE.SphereGeometry(0.22, 6, 5), accentMat);
        beacon.position.set(spec.x, topY + spireH + 0.15, spec.z);
        skyline.add(spire, beacon);
      }

      // Varied facade neon light ribs (single center or twin asymmetric side ribs)
      if (idx % 2 === 0) {
        const rib = new THREE.Mesh(new THREE.BoxGeometry(0.24, spec.h * 0.78, 0.16), accentMat);
        rib.position.set(spec.x, spec.h * 0.5, spec.z + spec.d / 2 + 0.04);
        skyline.add(rib);
      } else {
        for (const side of [-1, 1]) {
          const rib = new THREE.Mesh(new THREE.BoxGeometry(0.18, spec.h * 0.72, 0.14), accentMat);
          rib.position.set(spec.x + side * spec.w * 0.34, spec.h * 0.48, spec.z + spec.d / 2 + 0.04);
          skyline.add(rib);
        }
      }
    });

    this.group.add(skyline);
  }

  onEnvironment(phase: TimeOfDayPhase, hour: number, dramaticSeasons = this.dramaticSeasons): void {
    this.isDarkSky = phase === 'night' || phase === 'dusk';
    this.dramaticSeasons = dramaticSeasons;
    const clock = resolveCityClock('auto', new Date(), { dramaticSeasons });
    const blended = resolveBlendedEnvironment(hour, clock.season, clock.sunriseHour, clock.sunsetHour);
    // Smooth 0..1 night-glow factor derived continuously from lampEmissiveIntensity
    const nightGlow = Math.max(0, Math.min(1, (blended.lampEmissiveIntensity - 0.12) / 1.8));
    for (const m of this.lanternMats) m.emissiveIntensity = 0.35 + nightGlow * 1.3;
    for (const m of this.signMats) m.emissiveIntensity = 0.32 + nightGlow * 1.05;
    this.baseHoloIntensity = 0.45 + nightGlow * 1.1;
    for (const m of this.holoMats) m.emissiveIntensity = this.baseHoloIntensity;
    for (const m of this.skylineGlowMats) m.emissiveIntensity = 0.25 + nightGlow * 1.2;
  }

  private baseHoloIntensity = 0.45;
  private wasPulsingGraph = false;

  update(dt: number, elapsed: number, snapshot: VillageWorldSnapshot): void {
    // Continuous one-way twin-track metro trains gliding horizon-to-horizon (-166..+194) just like Main Boulevard
    const span = 450;
    if (this.monorailTrainEast) {
      this.monorailTrainEast.position.x = -166 + ((elapsed * 16.0) % span);
    }
    if (this.monorailTrainWest) {
      this.monorailTrainWest.position.x = 284 - ((elapsed * 16.0 + span * 0.5) % span);
    }
    let packetCount = 0;
    for (const _k in snapshot.activePackets) packetCount++;
    const spireBoost = (this.isDarkSky ? 1.35 : 0.65) + Math.min(1.6, packetCount * 0.55);
    if (this.spireCoreMat) {
      this.spireCoreMat.emissiveIntensity = spireBoost + Math.sin(elapsed * 3.2) * 0.25;
    }
    this.spireRings.forEach((ring, idx) => {
      ring.rotation.z = elapsed * (0.45 + idx * 0.22) * (idx % 2 === 0 ? 1 : -1);
      ring.position.y = 3.2 + idx * 1.9 + Math.sin(elapsed * 1.6 + idx) * 0.1;
    });

    // Gentle rotation on Memory Vault holographic graph cluster (pulses bright on memory.graph_updated!)
    if (snapshot.lastGraphPulseTs && snapshot.lastGraphPulseTs > this.lastSeenGraphPulseTs) {
      this.lastSeenGraphPulseTs = snapshot.lastGraphPulseTs;
      this.graphPulseEnd = elapsed + 4.0;
    }
    const pulsingGraph = elapsed < this.graphPulseEnd;
    this.holoCluster.rotation.y += dt * (pulsingGraph ? 2.4 : 0.45);
    this.holoCluster.position.y = 4.45 + Math.sin(elapsed * (pulsingGraph ? 5.5 : 1.8)) * 0.16;
    if (pulsingGraph) {
      this.wasPulsingGraph = true;
      const pulse = 1.6 + Math.sin(elapsed * 9.0) * 0.6;
      for (const m of this.holoMats) m.emissiveIntensity = pulse;
    } else if (this.wasPulsingGraph) {
      this.wasPulsingGraph = false;
      for (const m of this.holoMats) m.emissiveIntensity = this.baseHoloIntensity;
    }

    // Ramen stall steam wisps
    for (const s of this.steamMeshes) {
      const cycle = ((elapsed * 0.65 + s.offset) % 1 + 1) % 1;
      s.mesh.position.y = 1.05 + cycle * 0.95;
      const scale = 0.7 + cycle * 0.85;
      s.mesh.scale.setScalar(scale);
    }

    // Approvals Holo-Beacon pulses bright amber when HITL approvals are pending
    const hasPending = snapshot.pendingAgentIds.size > 0;
    if (this.approvalRingMat && this.approvalRing && this.approvalOrb) {
      if (hasPending) {
        this.approvalRingMat.color.setHex(0xf59e0b);
        this.approvalRingMat.emissive.setHex(0xf59e0b);
        this.approvalRingMat.emissiveIntensity = 1.2 + Math.sin(elapsed * 5.0) * 0.6;
        this.approvalOrb.position.y = 1.65 + Math.sin(elapsed * 3.8) * 0.16;
        this.approvalOrb.rotation.y += dt * 2.2;
      } else {
        this.approvalRingMat.color.setHex(0x38bdf8);
        this.approvalRingMat.emissive.setHex(0x0284c7);
        this.approvalRingMat.emissiveIntensity = this.isDarkSky ? 0.55 : 0.2;
        this.approvalOrb.position.y = 1.55;
        this.approvalOrb.rotation.y += dt * 0.4;
      }
    }
  }

  dispose(): void {
    for (const t of this.textures) t.dispose();
    this.textures = [];
    const geos = new Set<THREE.BufferGeometry>();
    const mats = new Set<THREE.Material>();
    this.group.traverse((obj) => {
      if (obj instanceof THREE.Mesh) {
        geos.add(obj.geometry);
        if (Array.isArray(obj.material)) obj.material.forEach((m) => mats.add(m));
        else mats.add(obj.material);
      }
    });
    for (const g of geos) g.dispose();
    for (const m of mats) m.dispose();
    this.spireRings = [];
    this.holoMats = [];
    this.lanternMats = [];
    this.signMats = [];
    this.skylineGlowMats = [];
    this.steamMeshes = [];
    this.group.clear();
    this.group.removeFromParent();
  }
}

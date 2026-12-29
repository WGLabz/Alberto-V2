import * as THREE from 'three';
import { resolveCityClock } from '../engine/CityClock';
import {
  createCivicSignTexture,
  createContactAoSkirt,
  createFramedSignMaterials,
  resolveBlendedEnvironment,
} from '../engine/LightingTheme';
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
  return createCivicSignTexture(title, subtitle, accent);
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
  private eastTrainState = { x: -166, dwellSec: 0, lastStopIdx: -1, stoppedIdx: -1 };
  private westTrainState = { x: 284, dwellSec: 0, lastStopIdx: -1, stoppedIdx: -1 };
  private transitCommutersGroup: THREE.Group | null = null;
  private transitCommuters: Array<{
    group: THREE.Group;
    leftLeg: THREE.Object3D;
    rightLeg: THREE.Object3D;
    stationIdx: number;
    stationX: number;
    track: 'east' | 'west';
    slotOffset: number;
    state: 'street_idle' | 'ascending' | 'waiting' | 'boarding' | 'aboard' | 'alighting' | 'descending';
    progress: number;
    timer: number;
    phase: number;
  }> = [];
  private skylineGlowMats: THREE.MeshStandardMaterial[] = [];
  private conduitMats: Array<{ key: 'approvals' | 'hub' | 'memory' | 'toolshed' | 'post_office'; mat: THREE.MeshStandardMaterial }> = [];
  private textures: THREE.Texture[] = [];
  private disposables: Array<{ dispose(): void }> = [];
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
    this.buildStarTopologyConduits();
    this.buildDistrictTotems();
    const batched = batchStaticMeshes(this.group, [
      this.monorailTrainEast,
      this.monorailTrainWest,
      this.transitCommutersGroup,
      this.holoCluster,
      this.approvalRing,
      this.approvalOrb,
      ...this.spireRings,
      ...this.steamMeshes.map((s) => s.mesh),
    ]);
    this.disposables.push(...batched.instancedMeshes);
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
    spire.add(createContactAoSkirt(5.2, 5.2, 0.02, 0.72));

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

    // Glowing inner core crystal (subtle in daylight, brighter dusk/night)
    this.spireCoreMat = new THREE.MeshStandardMaterial({
      color: 0x7dd3fc,
      emissive: 0x0ea5e9,
      emissiveIntensity: 0.35,
      roughness: 0.18,
      metalness: 0.25,
    });
    const core = new THREE.Mesh(new THREE.OctahedronGeometry(0.68, 0), this.spireCoreMat);
    core.position.y = 8.9;
    spire.add(core);

    // 3 floating neon rings around the spire
    for (let i = 0; i < 3; i++) {
      const ringMat = new THREE.MeshStandardMaterial({
        color: i === 1 ? 0x10b981 : 0x38bdf8,
        emissive: i === 1 ? 0x059669 : 0x0284c7,
        emissiveIntensity: 0.25,
        roughness: 0.25,
      });
      this.holoMats.push(ringMat);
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
      label: 'Memory Relay · Live Graph Node',
      subtitle: 'Click to explore Knowledge Graph & Memories',
    };
    const wallMat = new THREE.MeshStandardMaterial({ color: 0x263244, roughness: 0.52, metalness: 0.28 });
    const body = new THREE.Mesh(new THREE.BoxGeometry(3.8, 2.6, 2.8), wallMat);
    body.position.y = 1.3;
    body.userData.hit = vaultHit;
    vault.add(body);
    vault.add(createContactAoSkirt(4.9, 3.9, 0.016, 0.74));

    const glassMat = new THREE.MeshStandardMaterial({
      color: 0x34d399,
      emissive: 0x059669,
      emissiveIntensity: 0.14,
      transparent: true,
      opacity: 0.48,
      roughness: 0.12,
      metalness: 0.22,
    });
    this.holoMats.push(glassMat);
    const facade = new THREE.Mesh(new THREE.BoxGeometry(3.2, 1.5, 0.1), glassMat);
    facade.position.set(0, 1.45, 1.42);
    vault.add(facade);
    const mullionMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.4, metalness: 0.62 });
    for (const mx of [-0.8, 0, 0.8]) {
      const m = new THREE.Mesh(new THREE.BoxGeometry(0.06, 1.54, 0.13), mullionMat);
      m.position.set(mx, 1.45, 1.42);
      vault.add(m);
    }

    const roof = new THREE.Mesh(
      new THREE.BoxGeometry(4.2, 0.24, 3.2),
      new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.4, metalness: 0.45 }),
    );
    roof.position.y = 2.72;
    vault.add(roof);

    // Signboard with framed edges & vertical steel mounting brackets anchored to roof
    const signTex = makeNeonSignTexture('MEMORY RELAY', 'LIVE GRAPH NODE', '#10B981');
    this.textures.push(signTex);
    const signMat = new THREE.MeshStandardMaterial({
      map: signTex,
      emissive: 0x10b981,
      emissiveMap: signTex,
      emissiveIntensity: 0.65,
      roughness: 0.3,
    });
    const signFrameMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.55, metalness: 0.45 });
    const bracketMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.42, metalness: 0.65 });
    this.signMats.push(signMat);
    const sign = new THREE.Mesh(
      new THREE.BoxGeometry(2.4, 0.72, 0.1),
      createFramedSignMaterials(signMat, signFrameMat),
    );
    sign.position.set(0, 3.25, 1.45);
    vault.add(sign);
    for (const bx of [-0.85, 0.85]) {
      const bracket = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.42, 0.1), bracketMat);
      bracket.position.set(bx, 2.86, 1.45);
      vault.add(bracket);
    }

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
    market.add(createContactAoSkirt(5.3, 3.8, 0.014, 0.72));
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

    // Neon ramen sign mounted flush on canopy front fascia (below overhead power lines, framed edges)
    const signTex = makeNeonSignTexture('NIGHT MARKET', 'CYBER RAMEN BAR', '#F472B6');
    this.textures.push(signTex);
    const signMat = new THREE.MeshStandardMaterial({
      map: signTex,
      emissive: 0xf472b6,
      emissiveMap: signTex,
      emissiveIntensity: 0.85,
      roughness: 0.25,
    });
    const signFrameMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.55, metalness: 0.45 });
    this.signMats.push(signMat);
    const sign = new THREE.Mesh(
      new THREE.BoxGeometry(2.7, 0.82, 0.12),
      createFramedSignMaterials(signMat, signFrameMat),
    );
    sign.position.set(0, 2.86, 1.72);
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
    arcade.add(createContactAoSkirt(6.2, 4.4, 0.014, 0.76));
    const wallMat = new THREE.MeshStandardMaterial({ color: 0x263244, roughness: 0.48, metalness: 0.34 });
    const body = new THREE.Mesh(new THREE.BoxGeometry(5.2, 3.0, 3.4), wallMat);
    body.position.y = 1.5;
    body.userData.hit = arcadeHit;
    arcade.add(body);

    // Subtle Neo-Civic roof parapet with thin dusk/night accent strip (not a glowing purple slab)
    const roofCap = new THREE.Mesh(new THREE.BoxGeometry(5.4, 0.24, 3.6), new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.42, metalness: 0.55 }));
    roofCap.position.y = 3.1;
    const trimMat = new THREE.MeshStandardMaterial({
      color: 0x64748b,
      emissive: 0x9333ea,
      emissiveIntensity: 0.12,
      roughness: 0.3,
      metalness: 0.4,
    });
    this.skylineGlowMats.push(trimMat);
    const roofTrim = new THREE.Mesh(new THREE.BoxGeometry(5.48, 0.07, 3.68), trimMat);
    roofTrim.position.y = 2.98;
    arcade.add(roofTrim, roofCap);

    // Architectural framed glass storefront bays facing North (-Z toward South Park Lane)
    const winColors = [0x38bdf8, 0xf472b6, 0x22d3ee];
    const frameMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.42, metalness: 0.6 });
    winColors.forEach((col, i) => {
      const wMat = new THREE.MeshStandardMaterial({
        color: 0x1e293b,
        emissive: col,
        emissiveIntensity: 0.08,
        roughness: 0.14,
        metalness: 0.38,
      });
      this.skylineGlowMats.push(wMat);
      const winFrame = new THREE.Mesh(new THREE.BoxGeometry(1.24, 1.48, 0.08), frameMat);
      winFrame.position.set(-1.5 + i * 1.5, 1.3, -1.7);
      const win = new THREE.Mesh(new THREE.BoxGeometry(1.08, 1.32, 0.11), wMat);
      win.position.set(-1.5 + i * 1.5, 1.3, -1.72);
      arcade.add(winFrame, win);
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
    const signFrameMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.55, metalness: 0.45 });
    const bracketMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.42, metalness: 0.65 });
    const sign = new THREE.Mesh(
      new THREE.BoxGeometry(3.1, 0.88, 0.14),
      createFramedSignMaterials(signMat, signFrameMat),
    );
    sign.position.set(0, 3.65, -1.74);
    arcade.add(sign);
    for (const bx of [-1.1, 1.1]) {
      const bracket = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.46, 0.12), bracketMat);
      bracket.position.set(bx, 3.16, -1.74);
      arcade.add(bracket);
    }

    this.group.add(arcade);
  }

  private buildElevatedMonorail(): void {
    const railGroup = new THREE.Group();
    const railY = 6.2;
    const railZ = -16.8;
    // Match Main Boulevard horizon span (-166..+284) so the elevated transit line stretches seamlessly into the fog
    const startX = -166;
    const endX = 284;
    const totalLen = endX - startX;
    const midX = (startX + endX) / 2;

    // Natural architectural prestressed concrete piers & guideway beams + brushed steel running rails
    const pierMat = new THREE.MeshStandardMaterial({ color: 0xb8c0cc, roughness: 0.86, metalness: 0.04 });
    const concreteMat = new THREE.MeshStandardMaterial({ color: 0xcbd2dc, roughness: 0.82, metalness: 0.05 });
    const steelRailMat = new THREE.MeshStandardMaterial({ color: 0x64748b, roughness: 0.42, metalness: 0.65 });

    // Twin elevated concrete guideways + brushed steel top rails (no neon under-strips)
    for (const dz of [-0.62, 0.62]) {
      const beam = new THREE.Mesh(new THREE.BoxGeometry(totalLen, 0.42, 0.72), concreteMat);
      beam.position.set(midX, railY, railZ + dz);
      railGroup.add(beam);
      const topRail = new THREE.Mesh(new THREE.BoxGeometry(totalLen, 0.06, 0.22), steelRailMat);
      topRail.position.set(midX, railY + 0.23, railZ + dz);
      railGroup.add(topRail);
    }

    // Architectural concrete T-piers with ground plinths spaced every 16 units (skipping river channel & Hydro Dam road)
    for (let x = startX + 6; x <= endX - 6; x += 16) {
      if (x > 69 && x < 85) continue;
      const pierX = x > 109 && x < 114 ? 116.5 : x;
      const plinth = new THREE.Mesh(new THREE.BoxGeometry(0.92, 0.42, 1.35), pierMat);
      plinth.position.set(pierX, 0.21, railZ);
      const column = new THREE.Mesh(new THREE.BoxGeometry(0.56, railY - 0.65, 0.96), pierMat);
      column.position.set(pierX, (railY - 0.65) / 2 + 0.35, railZ);
      const cap = new THREE.Mesh(new THREE.BoxGeometry(0.76, 0.36, 2.18), concreteMat);
      cap.position.set(pierX, railY - 0.36, railZ);
      railGroup.add(plinth, column, cap);
    }

    // Sleek modern 3-car commuter rail train with aerodynamic nose/tail cones, recessed window band, bogies & lights
    const makeTrain = (liveryHex: number, dir: 1 | -1): THREE.Group => {
      const train = new THREE.Group();
      const carBodyMat = new THREE.MeshStandardMaterial({ color: 0xf1f5f9, roughness: 0.36, metalness: 0.28 });
      const roofMat = new THREE.MeshStandardMaterial({ color: 0xdbe2ea, roughness: 0.42, metalness: 0.22 });
      const liveryMat = new THREE.MeshStandardMaterial({ color: liveryHex, roughness: 0.42, metalness: 0.24 });
      const bogieMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.62, metalness: 0.55 });
      const gangwayMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.72, metalness: 0.2 });
      const carWinMat = new THREE.MeshStandardMaterial({
        color: 0x1e293b,
        emissive: 0xfde68a,
        emissiveIntensity: 0.04,
        roughness: 0.14,
        metalness: 0.38,
      });
      const headlightMat = new THREE.MeshStandardMaterial({
        color: 0xfef3c7,
        emissive: 0xfef08a,
        emissiveIntensity: 1.35,
        roughness: 0.15,
      });
      const taillightMat = new THREE.MeshStandardMaterial({
        color: 0xef4444,
        emissive: 0xdc2626,
        emissiveIntensity: 1.15,
        roughness: 0.2,
      });
      this.skylineGlowMats.push(carWinMat);

      for (let c = -1; c <= 1; c++) {
        const cx = c * 3.55;
        // Lower structural hull
        const lowerHull = new THREE.Mesh(new THREE.BoxGeometry(3.16, 0.38, 0.92), carBodyMat);
        lowerHull.position.set(cx, -0.22, 0);
        train.add(lowerHull);
        // Matte livery accent band
        const band = new THREE.Mesh(new THREE.BoxGeometry(3.18, 0.12, 0.93), liveryMat);
        band.position.set(cx, -0.22, 0);
        train.add(band);
        // Recessed window strip (narrower than car body: 0.86 vs 0.92) + end pillars
        const winStrip = new THREE.Mesh(new THREE.BoxGeometry(2.74, 0.26, 0.86), carWinMat);
        winStrip.position.set(cx, 0.10, 0);
        train.add(winStrip);
        for (const px of [-1.48, 1.48]) {
          const pillar = new THREE.Mesh(new THREE.BoxGeometry(0.20, 0.26, 0.90), carBodyMat);
          pillar.position.set(cx + px, 0.10, 0);
          train.add(pillar);
        }
        // Tapered roof crown
        const roofCrown = new THREE.Mesh(new THREE.BoxGeometry(3.14, 0.18, 0.88), roofMat);
        roofCrown.position.set(cx, 0.32, 0);
        train.add(roofCrown);
        // Twin dark undercarriage bogies
        for (const bx of [-0.96, 0.96]) {
          const bogie = new THREE.Mesh(new THREE.BoxGeometry(0.78, 0.20, 0.66), bogieMat);
          bogie.position.set(cx + bx, -0.49, 0);
          train.add(bogie);
        }
      }

      // Inter-car articulated gangway bellows
      for (const gx of [-1.775, 1.775]) {
        const gangway = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.64, 0.72), gangwayMat);
        gangway.position.set(gx, -0.02, 0);
        train.add(gangway);
      }

      // Tapered aerodynamic nose & tail cones + cab windshields + headlights / taillights
      for (const endSign of [-1, 1] as const) {
        const noseX = endSign * 5.46;
        const noseGeo = new THREE.CylinderGeometry(0.18, 0.44, 0.78, 6);
        noseGeo.rotateZ(-endSign * Math.PI * 0.5);
        const nose = new THREE.Mesh(noseGeo, carBodyMat);
        nose.scale.set(1, 0.88, 1.02);
        nose.position.set(noseX, -0.04, 0);
        train.add(nose);

        const cabGlass = new THREE.Mesh(new THREE.BoxGeometry(0.36, 0.24, 0.68), carWinMat);
        cabGlass.position.set(endSign * 5.34, 0.14, 0);
        cabGlass.rotation.z = -endSign * 0.38;
        train.add(cabGlass);

        const noseSkirt = new THREE.Mesh(new THREE.BoxGeometry(0.64, 0.14, 0.76), liveryMat);
        noseSkirt.position.set(endSign * 5.42, -0.26, 0);
        train.add(noseSkirt);

        const isLead = endSign === dir;
        const lampMat = isLead ? headlightMat : taillightMat;
        for (const lz of [-0.22, 0.22]) {
          const lamp = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.08, 0.12), lampMat);
          lamp.position.set(endSign * 5.82, -0.14, lz);
          train.add(lamp);
        }
      }

      return train;
    };

    const eastTrain = makeTrain(0x1d4ed8, 1);
    eastTrain.position.set(startX, railY + 0.64, railZ + 0.62);
    this.monorailTrainEast = eastTrain;

    const westTrain = makeTrain(0x0f766e, -1);
    westTrain.position.set(endX, railY + 0.64, railZ - 0.62);
    this.monorailTrainWest = westTrain;

    railGroup.add(eastTrain, westTrain);
    this.group.add(railGroup);

    // 3 Elevated Architectural Transit Stations + Animated Commuter Characters
    this.buildTransitStations(railY, railZ, pierMat, concreteMat, steelRailMat);
  }

  private static readonly TRANSIT_STATIONS: ReadonlyArray<{
    id: string;
    name: string;
    subtitle: string;
    accent: string;
    x: number;
  }> = [
    { id: 'station-archive-west', name: 'ARCHIVE WEST', subtitle: 'MEMORY LIBRARY · ROASTERY', accent: '#10B981', x: -78.0 },
    { id: 'station-central-hub', name: 'CENTRAL HUB', subtitle: 'OPERATIONS CORE · HQ', accent: '#38BDF8', x: 24.5 },
    { id: 'station-homevale-east', name: 'HOMEVALE EAST', subtitle: 'RESIDENTIAL · PARKLAND', accent: '#F59E0B', x: 124.0 },
  ];

  private buildTransitStations(
    railY: number,
    railZ: number,
    pierMat: THREE.MeshStandardMaterial,
    concreteMat: THREE.MeshStandardMaterial,
    steelMat: THREE.MeshStandardMaterial,
  ): void {
    const stationsGroup = new THREE.Group();
    stationsGroup.name = 'transit-stations';

    const glassMat = new THREE.MeshStandardMaterial({
      color: 0xbae6fd,
      transparent: true,
      opacity: 0.3,
      roughness: 0.1,
      metalness: 0.25,
    });
    const timberMat = new THREE.MeshStandardMaterial({ color: 0x92400e, roughness: 0.72, metalness: 0.05 });
    const safetyMat = new THREE.MeshStandardMaterial({ color: 0xeab308, roughness: 0.6 });
    const canopyRoofMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.45, metalness: 0.5 });

    const commutersRoot = new THREE.Group();
    commutersRoot.name = 'transit-commuters';
    this.transitCommutersGroup = commutersRoot;

    const coatPalette = [0x334155, 0x0f766e, 0x1d4ed8, 0xb45309, 0x475569, 0x6d28d9];
    const skinMat = new THREE.MeshStandardMaterial({ color: 0xf1c27d, roughness: 0.72 });
    const pantsMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.7 });
    const legGeo = new THREE.CapsuleGeometry(0.05, 0.22, 4, 6);
    const torsoGeo = new THREE.BoxGeometry(0.32, 0.4, 0.2);
    const headGeo = new THREE.SphereGeometry(0.14, 8, 8);

    CyberCityLandmarksProp.TRANSIT_STATIONS.forEach((st, stIdx) => {
      const stGroup = new THREE.Group();
      stGroup.position.set(st.x, 0, railZ);

      const stHit: RaycastHit = {
        type: 'office',
        id: st.id,
        label: `${st.name} Station`,
        subtitle: `Elevated Transit · ${st.subtitle}`,
      };

      // Twin side boarding platforms (North & South of the tracks)
      for (const side of [-1, 1]) {
        const pz = side * 1.78;
        const deck = new THREE.Mesh(new THREE.BoxGeometry(11.6, 0.28, 1.48), concreteMat);
        deck.position.set(0, railY + 0.08, pz);
        deck.userData.hit = stHit;
        stGroup.add(deck);

        // Yellow tactile safety edge strip along track side
        const safety = new THREE.Mesh(new THREE.BoxGeometry(11.4, 0.04, 0.12), safetyMat);
        safety.position.set(0, railY + 0.24, pz - side * 0.64);
        stGroup.add(safety);

        // Glass safety balustrade along outer platform edge
        const glassRail = new THREE.Mesh(new THREE.BoxGeometry(11.2, 0.72, 0.06), glassMat);
        glassRail.position.set(0, railY + 0.58, pz + side * 0.7);
        stGroup.add(glassRail);

        // Warm cedar waiting benches
        for (const bx of [-2.8, 2.8]) {
          const bench = new THREE.Mesh(new THREE.BoxGeometry(1.4, 0.26, 0.42), timberMat);
          bench.position.set(bx, railY + 0.35, pz + side * 0.34);
          stGroup.add(bench);
        }

        // Grounded steel support columns + roof purlin ribs + sleek canopy roof
        for (const cx of [-4.6, 0, 4.6]) {
          const col = new THREE.Mesh(new THREE.BoxGeometry(0.18, 2.18, 0.18), steelMat);
          col.position.set(cx, railY + 1.28, pz + side * 0.52);
          const rib = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.12, 1.55), steelMat);
          rib.position.set(cx, railY + 2.24, pz + side * 0.06);
          stGroup.add(col, rib);
        }
        const roof = new THREE.Mesh(new THREE.BoxGeometry(11.8, 0.14, 1.8), canopyRoofMat);
        roof.position.set(0, railY + 2.34, pz + side * 0.06);
        roof.userData.hit = stHit;
        stGroup.add(roof);
      }

      // Overhead steel cross-ties linking North & South canopies
      for (const cx of [-4.6, 4.6]) {
        const tie = new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.18, 4.4), steelMat);
        tie.position.set(cx, railY + 2.34, 0);
        stGroup.add(tie);
      }

      // High-DPI Neo-Civic Station Signboard mounted on twin steel posts (framed edges, no hover gap)
      const signTex = makeNeonSignTexture(st.name, st.subtitle, st.accent);
      this.textures.push(signTex);
      const signMat = new THREE.MeshStandardMaterial({
        map: signTex,
        emissive: new THREE.Color(st.accent),
        emissiveMap: signTex,
        emissiveIntensity: 0.15,
        roughness: 0.35,
      });
      const signFrameMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.55, metalness: 0.45 });
      this.signMats.push(signMat);
      const sign = new THREE.Mesh(
        new THREE.BoxGeometry(3.4, 0.85, 0.12),
        createFramedSignMaterials(signMat, signFrameMat),
      );
      sign.position.set(0, railY + 2.86, 2.52);
      sign.userData.hit = stHit;
      for (const sx of [-1.25, 1.25]) {
        const post = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.6, 0.1), steelMat);
        post.position.set(sx, railY + 2.52, 2.52);
        stGroup.add(post);
      }
      stGroup.add(sign);

      // Architectural stepped staircases on BOTH South (+2.35) and North (-2.35) platforms so neither side is stranded
      const stairSpanX = 5.2;
      const stairStartX = 2.8;
      const stairEndX = stairStartX + stairSpanX; // 8.0
      const stairLen = Math.hypot(railY + 0.1, stairSpanX);
      const stairPitch = Math.atan2(railY + 0.1, stairSpanX);
      const stepCount = 14;
      const stepRun = stairSpanX / stepCount;
      const stepRise = railY / stepCount;

      for (const stairSide of [-1, 1] as const) {
        const stairZ = stairSide * 2.35;

        // Structural concrete stringer spine under the steps
        const stairStringer = new THREE.Mesh(new THREE.BoxGeometry(stairLen, 0.22, 1.12), concreteMat);
        stairStringer.position.set(5.4, (railY + 0.1) * 0.5 - 0.12, stairZ);
        stairStringer.rotation.z = -stairPitch;
        stGroup.add(stairStringer);

        // 14 crisp horizontal stepped treads ascending cleanly from street landing to upper platform
        for (let s = 0; s < stepCount; s++) {
          const sx = stairStartX + (s + 0.5) * stepRun;
          const sy = railY - (s + 0.5) * stepRise;
          const tread = new THREE.Mesh(new THREE.BoxGeometry(stepRun + 0.12, stepRise * 0.65, 1.26), concreteMat);
          tread.position.set(sx, sy, stairZ);
          stGroup.add(tread);
        }

        // Twin side steel handrails + 4 pairs of grounded vertical stanchions supporting the overhead glass canopy
        for (const sideZ of [-0.64, 0.64]) {
          const handrail = new THREE.Mesh(new THREE.BoxGeometry(stairLen, 0.06, 0.06), steelMat);
          handrail.position.set(5.4, (railY + 0.1) * 0.5 + 0.72, stairZ + sideZ);
          handrail.rotation.z = -stairPitch;
          stGroup.add(handrail);

          for (const frac of [0.06, 0.36, 0.66, 0.96]) {
            const px = stairStartX + frac * stairSpanX;
            const pyBase = railY * (1 - frac);
            const stanchion = new THREE.Mesh(new THREE.BoxGeometry(0.08, 1.72, 0.08), steelMat);
            stanchion.position.set(px, pyBase + 0.82, stairZ + sideZ);
            stGroup.add(stanchion);
          }
        }

        // Supported sloped glass canopy anchored directly atop the vertical stanchions
        const stairCanopy = new THREE.Mesh(new THREE.BoxGeometry(stairLen + 0.2, 0.1, 1.46), glassMat);
        stairCanopy.position.set(5.4, (railY + 0.1) * 0.5 + 1.64, stairZ);
        stairCanopy.rotation.z = -stairPitch;
        const canopyFrame = new THREE.Mesh(new THREE.BoxGeometry(stairLen + 0.24, 0.06, 1.5), steelMat);
        canopyFrame.position.set(5.4, (railY + 0.1) * 0.5 + 1.58, stairZ);
        canopyFrame.rotation.z = -stairPitch;
        stGroup.add(stairCanopy, canopyFrame);

        // Street-level concourse entry landing + flush upper stair landing bridge + dual support piers
        const landing = new THREE.Mesh(new THREE.BoxGeometry(2.8, 0.18, 2.0), pierMat);
        landing.position.set(stairEndX + 0.4, 0.09, stairZ);
        const topLanding = new THREE.Mesh(new THREE.BoxGeometry(1.4, 0.28, 1.3), concreteMat);
        topLanding.position.set(stairStartX, railY + 0.08, stairZ);
        const stairPierMid = new THREE.Mesh(new THREE.BoxGeometry(0.42, railY * 0.5, 0.9), pierMat);
        stairPierMid.position.set(5.4, railY * 0.25, stairZ);
        const stairPierTop = new THREE.Mesh(new THREE.BoxGeometry(0.42, railY, 0.9), pierMat);
        stairPierTop.position.set(stairStartX, railY * 0.5, stairZ);
        stGroup.add(landing, topLanding, stairPierMid, stairPierTop);
      }

      stationsGroup.add(stGroup);

      // Spawn 4 animated commuter characters per station (2 Eastbound South platform, 2 Westbound North platform)
      for (let i = 0; i < 4; i++) {
        const cGroup = new THREE.Group();
        const coatMat = new THREE.MeshStandardMaterial({
          color: coatPalette[(stIdx * 4 + i) % coatPalette.length],
          roughness: 0.58,
          metalness: 0.12,
        });
        const lLeg = new THREE.Mesh(legGeo, pantsMat);
        lLeg.position.set(-0.08, 0.16, 0);
        const rLeg = new THREE.Mesh(legGeo, pantsMat);
        rLeg.position.set(0.08, 0.16, 0);
        const torso = new THREE.Mesh(torsoGeo, coatMat);
        torso.position.y = 0.52;
        const head = new THREE.Mesh(headGeo, skinMat);
        head.position.y = 0.86;
        cGroup.add(lLeg, rLeg, torso, head);
        commutersRoot.add(cGroup);

        const track: 'east' | 'west' = i < 2 ? 'east' : 'west';
        // Both South (eastbound) & North (westbound) platform commuters use their respective staircase ramps
        const initState =
          i % 2 === 0
            ? 'waiting'
            : 'ascending';
        this.transitCommuters.push({
          group: cGroup,
          leftLeg: lLeg,
          rightLeg: rLeg,
          stationIdx: stIdx,
          stationX: st.x,
          track,
          slotOffset: (i % 2 === 0 ? -1.8 : 1.6) + (stIdx - 1) * 0.25,
          state: initState,
          progress: (i * 0.27) % 1,
          timer: 1.5 + i * 1.1,
          phase: stIdx * 1.7 + i * 2.1,
        });
      }
    });

    this.group.add(stationsGroup, commutersRoot);
  }

  onEnvironment(phase: TimeOfDayPhase, hour: number, dramaticSeasons = this.dramaticSeasons): void {
    this.isDarkSky = phase === 'night' || phase === 'dusk';
    this.dramaticSeasons = dramaticSeasons;
    const clock = resolveCityClock('auto', new Date(), { dramaticSeasons });
    const blended = resolveBlendedEnvironment(hour, clock.season, clock.sunriseHour, clock.sunsetHour);
    // Smooth 0..1 night-glow factor derived continuously from lampEmissiveIntensity
    const nightGlow = Math.max(0, Math.min(1, blended.lampEmissiveIntensity / 1.9));
    for (const m of this.lanternMats) m.emissiveIntensity = 0.04 + nightGlow * 1.25;
    for (const m of this.signMats) m.emissiveIntensity = 0.02 + nightGlow * 0.72;
    this.baseHoloIntensity = 0.12 + nightGlow * 0.92;
    for (const m of this.holoMats) m.emissiveIntensity = this.baseHoloIntensity;
    for (const m of this.skylineGlowMats) m.emissiveIntensity = 0.03 + nightGlow * 0.95;
  }

  private baseHoloIntensity = 0.45;
  private wasPulsingGraph = false;

  update(dt: number, elapsed: number, snapshot: VillageWorldSnapshot): void {
    // Smooth commuter rail movement with realistic deceleration & 3.6s boarding stops at the 3 named stations
    const startX = -166;
    const endX = 284;
    const stations = CyberCityLandmarksProp.TRANSIT_STATIONS;
    const stepTrain = (
      st: { x: number; dwellSec: number; lastStopIdx: number; stoppedIdx: number },
      dir: 1 | -1,
      mesh: THREE.Group | null,
    ) => {
      if (!mesh) return;
      if (st.dwellSec > 0) {
        st.dwellSec = Math.max(0, st.dwellSec - dt);
        if (st.dwellSec <= 0) st.stoppedIdx = -1;
        mesh.position.x = st.x;
        return;
      }
      // Compute smooth approach speed near upcoming station
      let speed = 17.0;
      for (let i = 0; i < stations.length; i++) {
        if (i === st.lastStopIdx) continue;
        const dist = (stations[i].x - st.x) * dir;
        if (dist > 0 && dist < 14) {
          speed = Math.max(2.6, 17.0 * (dist / 14));
          if (dist <= speed * dt + 0.12) {
            st.x = stations[i].x;
            st.dwellSec = 3.6;
            st.lastStopIdx = i;
            st.stoppedIdx = i;
            mesh.position.x = st.x;
            return;
          }
        }
      }
      st.x += dir * speed * dt;
      if (dir === 1 && st.x > endX) {
        st.x = startX;
        st.lastStopIdx = -1;
      } else if (dir === -1 && st.x < startX) {
        st.x = endX;
        st.lastStopIdx = -1;
      }
      mesh.position.x = st.x;
    };

    stepTrain(this.eastTrainState, 1, this.monorailTrainEast);
    stepTrain(this.westTrainState, -1, this.monorailTrainWest);

    // Animate station commuters with strict surface-locked footing (zero hovering!)
    const railY = 6.2;
    const railZ = -16.8;
    const platY = railY + 0.22;
    for (const c of this.transitCommuters) {
      const side = c.track === 'east' ? 1 : -1;
      const stairZ = railZ + side * 2.35;
      const platZ = railZ + side * 1.72;
      const doorZ = railZ + side * 1.02;
      const trainStoppedHere =
        (c.track === 'east' && this.eastTrainState.stoppedIdx === c.stationIdx) ||
        (c.track === 'west' && this.westTrainState.stoppedIdx === c.stationIdx);

      let walking = false;
      if (c.state === 'street_idle') {
        c.group.visible = true;
        c.group.position.set(c.stationX + 8.2 + Math.sin(elapsed * 0.4 + c.phase) * 0.55, 0.18, stairZ);
        c.group.rotation.y = Math.PI * 0.5;
        c.timer -= dt;
        if (c.timer <= 0) {
          c.state = 'ascending';
          c.progress = 0;
        }
      } else if (c.state === 'ascending') {
        walking = true;
        c.group.visible = true;
        c.progress = Math.min(1, c.progress + dt * 0.22);
        if (c.progress < 0.78) {
          // Strictly on the South ramp centerline (z = stairZ) climbing exact ramp elevation
          const t = c.progress / 0.78;
          const x = c.stationX + 8.0 - t * 5.2;
          const y = 0.18 + t * (platY - 0.18);
          c.group.position.set(x, y, stairZ);
          c.group.rotation.y = -Math.PI * 0.5;
        } else {
          // Step horizontally from top landing onto platform at constant y = platY
          const t = (c.progress - 0.78) / 0.22;
          const x = c.stationX + 2.8 + (c.slotOffset - 2.8) * t;
          const z = stairZ + (platZ - stairZ) * t;
          c.group.position.set(x, platY, z);
          c.group.rotation.y = side === 1 ? -Math.PI * 0.75 : -Math.PI * 0.25;
        }
        if (c.progress >= 1) {
          c.state = 'waiting';
          c.progress = 0;
        }
      } else if (c.state === 'waiting') {
        c.group.visible = true;
        const wx = c.stationX + c.slotOffset + Math.sin(elapsed * 0.7 + c.phase) * 0.25;
        c.group.position.set(wx, platY, platZ);
        c.group.rotation.y = side === 1 ? Math.PI : 0;
        if (trainStoppedHere) {
          c.state = 'boarding';
          c.progress = 0;
        }
      } else if (c.state === 'boarding') {
        walking = true;
        c.group.visible = true;
        c.progress = Math.min(1, c.progress + dt * 1.15);
        const z = platZ + (doorZ - platZ) * c.progress;
        c.group.position.set(c.stationX + c.slotOffset, platY, z);
        c.group.rotation.y = side === 1 ? Math.PI : 0;
        if (c.progress >= 1) {
          c.state = 'aboard';
          c.group.visible = false;
          c.timer = 4.5;
        }
      } else if (c.state === 'aboard') {
        c.group.visible = false;
        c.timer = Math.max(0, c.timer - dt);
        if (c.timer <= 0 && trainStoppedHere) {
          c.state = 'alighting';
          c.progress = 0;
          c.group.visible = true;
        }
      } else if (c.state === 'alighting') {
        walking = true;
        c.group.visible = true;
        c.progress = Math.min(1, c.progress + dt * 1.0);
        const z = doorZ + (platZ - doorZ) * c.progress;
        c.group.position.set(c.stationX + c.slotOffset, platY, z);
        c.group.rotation.y = side === 1 ? 0 : Math.PI;
        if (c.progress >= 1) {
          c.state = 'descending';
          c.progress = 0;
        }
      } else if (c.state === 'descending') {
        walking = true;
        c.group.visible = true;
        c.progress = Math.min(1, c.progress + dt * 0.22);
        if (c.progress < 0.22) {
          // Walk horizontally from platform to top stair landing at constant y = platY
          const t = c.progress / 0.22;
          const x = c.stationX + c.slotOffset + (2.8 - c.slotOffset) * t;
          const z = platZ + (stairZ - platZ) * t;
          c.group.position.set(x, platY, z);
          c.group.rotation.y = side === 1 ? Math.PI * 0.25 : Math.PI * 0.75;
        } else {
          // Descend strictly on the ramp centerline (z = stairZ)
          const t = (c.progress - 0.22) / 0.78;
          const x = c.stationX + 2.8 + t * 5.2;
          const y = platY - t * (platY - 0.18);
          c.group.position.set(x, y, stairZ);
          c.group.rotation.y = Math.PI * 0.5;
        }
        if (c.progress >= 1) {
          c.state = 'street_idle';
          c.timer = 2.5 + (c.phase % 3);
        }
      }

      if (walking) {
        const swing = Math.sin(elapsed * 9.5 + c.phase) * 0.45;
        c.leftLeg.rotation.x = swing;
        c.rightLeg.rotation.x = -swing;
      } else {
        c.leftLeg.rotation.x = 0;
        c.rightLeg.rotation.x = 0;
      }
    }
    let packetCount = 0;
    for (const _k in snapshot.activePackets) packetCount++;
    const spireBoost = (this.isDarkSky ? 1.15 : 0.32) + Math.min(1.4, packetCount * 0.5);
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

    // Per-route Star-Topology conduit glow based on actual live traffic/state
    const pkts = Object.values(snapshot.activePackets ?? {});
    const hasAnyTraffic = pkts.length > 0;
    const hasMemTraffic =
      pulsingGraph ||
      pkts.some((p) => p.from.includes('memory') || p.to.includes('memory') || p.from.includes('graph') || p.to.includes('graph'));
    const hasPostTraffic = pkts.some((p) => p.from === 'telegram-post' || p.to === 'telegram-post');
    const hasToolTraffic =
      Boolean(snapshot.lastHelperSpark) ||
      snapshot.maintenanceStatus === 'error' ||
      snapshot.maintenanceStatus === 'drifted' ||
      pkts.some((p) => p.from.includes('admin') || p.to.includes('admin'));
    const hasPendingApproval = snapshot.pendingAgentIds.size > 0;

    const idleGlow = this.isDarkSky ? 0.14 : 0.02;
    const activeGlow = (this.isDarkSky ? 0.95 : 0.34) + Math.sin(elapsed * 5.0) * 0.2;
    for (const { key, mat } of this.conduitMats) {
      const lit =
        key === 'approvals'
          ? hasPendingApproval
          : key === 'hub'
            ? hasAnyTraffic
            : key === 'memory'
              ? hasMemTraffic
              : key === 'toolshed'
                ? hasToolTraffic
                : hasPostTraffic;
      mat.emissiveIntensity = lit ? activeGlow : idleGlow;
    }

    const hasPending = snapshot.pendingAgentIds.size > 0;
    const hasAttention = (snapshot.unreadAttentionCount ?? 0) > 0;
    const hasMaintError = snapshot.maintenanceStatus === 'error';
    if (this.approvalRingMat && this.approvalRing && this.approvalOrb) {
      if (hasPending) {
        this.approvalRingMat.color.setHex(0xf59e0b);
        this.approvalRingMat.emissive.setHex(0xf59e0b);
        this.approvalRingMat.emissiveIntensity = 1.2 + Math.sin(elapsed * 5.0) * 0.6;
        this.approvalOrb.position.y = 1.65 + Math.sin(elapsed * 3.8) * 0.16;
        this.approvalOrb.rotation.y += dt * 2.2;
      } else if (hasMaintError || hasAttention) {
        this.approvalRingMat.color.setHex(hasMaintError ? 0xf85149 : 0xf43f5e);
        this.approvalRingMat.emissive.setHex(hasMaintError ? 0xdc2626 : 0xe11d48);
        this.approvalRingMat.emissiveIntensity = 0.95 + Math.sin(elapsed * 3.6) * 0.45;
        this.approvalOrb.position.y = 1.6 + Math.sin(elapsed * 2.8) * 0.12;
        this.approvalOrb.rotation.y += dt * 1.4;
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
    for (const d of this.disposables) d.dispose();
    this.disposables = [];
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
    this.conduitMats = [];
    this.steamMeshes = [];
    this.transitCommuters = [];
    this.transitCommutersGroup = null;
    this.group.clear();
    this.group.removeFromParent();
  }

  /**
   * Recessed ground-level glowing fiber conduits physically illustrating Alberto's
   * Star Topology: Central HQ <-> Hub Spire <-> Approvals <-> Tool Shed <-> Memory Relay <-> Post Office.
   */
  private buildStarTopologyConduits(): void {
    const conduits = new THREE.Group();
    conduits.name = 'star-topology-conduits';

    // Routed cleanly along footpath edges (z = ±2.12) & Uptown/plaza channels — never slashing across road lanes
    const routes: Array<{
      key: 'approvals' | 'hub' | 'memory' | 'toolshed' | 'post_office';
      pts: Array<[number, number]>;
      color: number;
    }> = [
      // Central HQ -> Approvals Beacon (along plaza edge)
      { key: 'approvals', pts: [[24.5, -2.18], [19.8, -2.18], [19.8, -3.4]], color: 0xf59e0b },
      // Central HQ -> Hub Spire (along north plaza edge & Uptown Ave sidewalk)
      { key: 'hub', pts: [[24.5, -6.95], [4.6, -6.95], [4.6, -10.8]], color: 0x38bdf8 },
      // Hub Spire -> Memory Relay (along Uptown footpath)
      { key: 'memory', pts: [[3.4, -10.6], [-9.1, -10.6]], color: 0x10b981 },
      // Central HQ -> Tool Shed Workshop (along north footpath -> east crosswalk -> south footpath)
      { key: 'toolshed', pts: [[24.5, -2.18], [13.2, -2.18], [13.2, 2.18], [5.6, 2.18], [5.6, 2.7]], color: 0xf97316 },
      // Memory Relay -> Telegram Post Office (along Uptown footpath -> west crosswalk -> south footpath)
      { key: 'post_office', pts: [[-10.5, -10.4], [-14.2, -10.4], [-14.2, 2.18], [-27.5, 2.18], [-27.5, 2.5]], color: 0x38bdf8 },
    ];

    for (const route of routes) {
      const mat = new THREE.MeshStandardMaterial({
        color: 0x334155,
        emissive: route.color,
        emissiveIntensity: 0.04,
        roughness: 0.35,
        metalness: 0.55,
      });
      this.conduitMats.push({ key: route.key, mat });

      for (let i = 0; i < route.pts.length - 1; i++) {
        const [x1, z1] = route.pts[i];
        const [x2, z2] = route.pts[i + 1];
        const dx = x2 - x1;
        const dz = z2 - z1;
        const len = Math.hypot(dx, dz);
        if (len < 0.05) continue;
        const seg = new THREE.Mesh(new THREE.BoxGeometry(len, 0.008, 0.07), mat);
        seg.position.set((x1 + x2) * 0.5, 0.047, (z1 + z2) * 0.5);
        seg.rotation.y = -Math.atan2(dz, dx);
        seg.userData.noShadowCast = true;
        conduits.add(seg);
      }
    }

    this.group.add(conduits);
  }

  /** Sleek Neo-Civic wayfinding totems marking the major agent and household districts. */
  private buildDistrictTotems(): void {
    const totems = new THREE.Group();
    totems.name = 'district-totems';
    const postMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.38, metalness: 0.62 });

    const specs: Array<{ title: string; sub: string; accent: string; x: number; z: number }> = [
      { title: 'OPERATIONS CORE', sub: 'HQ · OMLX · HITL', accent: '#38BDF8', x: 14.5, z: -2.6 },
      { title: 'HOMEVALE', sub: 'HOUSEHOLD RESIDENTS', accent: '#F59E0B', x: 101.2, z: 2.8 },
    ];

    for (const s of specs) {
      const t = new THREE.Group();
      t.position.set(s.x, 0, s.z);

      const pole = new THREE.Mesh(new THREE.BoxGeometry(0.16, 2.2, 0.16), postMat);
      pole.position.y = 1.1;
      const base = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.14, 0.46), postMat);
      base.position.y = 0.07;

      const tex = makeNeonSignTexture(s.title, s.sub, s.accent);
      this.textures.push(tex);
      const signMat = new THREE.MeshStandardMaterial({
        map: tex,
        emissive: new THREE.Color(s.accent),
        emissiveMap: tex,
        emissiveIntensity: 0.42,
        roughness: 0.35,
      });
      this.signMats.push(signMat);
      const board = new THREE.Mesh(
        new THREE.BoxGeometry(1.75, 0.48, 0.08),
        createFramedSignMaterials(signMat, postMat),
      );
      board.position.set(0, 1.95, 0.1);

      t.add(pole, base, board);
      totems.add(t);
    }

    this.group.add(totems);
  }
}

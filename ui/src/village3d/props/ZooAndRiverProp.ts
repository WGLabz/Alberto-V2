import * as THREE from 'three';
import { resolveCityClock } from '../engine/CityClock';
import { batchStaticMeshes } from '../engine/StaticBatcher';
import {
  createCivicSignTexture,
  createFramedSignMaterials,
  getSurfaceBumpTexture,
  getWaterNormalTexture,
  resolveBlendedEnvironment,
} from '../engine/LightingTheme';
import {
  RIVER_EAST_X,
  RIVER_SOUTH_Z,
  TRIBUTARY_SPECS,
  WATER_SURFACE_Y,
  buildSteppedRiverbedGeometry,
  buildTributaryBedGeometry,
  buildTributaryWaterGeometry,
  buildVariableWaterGeometry,
  computeSafeRiverVesselRanges,
  createRiverCurve,
  getHydroDamSpec,
  getRiverBridgeCrossings,
  getRiverProfileSamples,
  getTributaryCurves,
  getTributarySamples,
  queryNearestRiver,
  queryNearestTributary,
  riverCrossSectionElevation,
  sampleTerrainHeight,
  tributaryCrossSectionElevation,
  tributaryWaterYAt,
  type RiverBridgeSpec,
} from '../world/RiverAndTerrain';
import type { VenueSpot } from './CommunityProp';
import type {
  PropMountContext,
  RaycastHit,
  TimeOfDayPhase,
  VillageProp,
  VillageWorldSnapshot,
} from '../types';

export { RIVER_EAST_X, RIVER_SOUTH_Z };

export const ZOO_POS = { x: 18.0, y: 0, z: 33.5 } as const;
export const ZOO_GATE_POS = { x: 18.0, y: 0, z: 24.5 } as const;
export const ZOO_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: 14.5, y: 0.02, z: 27.5, facingAngle: Math.PI / 2, sit: false, indoor: false },
  { x: 21.5, y: 0.02, z: 27.5, facingAngle: -Math.PI / 2, sit: false, indoor: false },
  { x: 18.0, y: 0.02, z: 33.5, facingAngle: 0, sit: false, indoor: false },
];

export const CENTRAL_PARK_POS = { x: 18.0, y: 0, z: 16.0 } as const;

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
    // Soft translucent base so vertex depth colors (shallow turquoise -> deep blue) shine through
    const grad = ctx.createLinearGradient(0, 0, 128, 0);
    grad.addColorStop(0.0, 'rgba(224, 247, 255, 0.96)');
    grad.addColorStop(0.12, 'rgba(180, 232, 248, 0.92)');
    grad.addColorStop(0.5, 'rgba(225, 245, 255, 0.88)');
    grad.addColorStop(0.88, 'rgba(180, 232, 248, 0.92)');
    grad.addColorStop(1.0, 'rgba(224, 247, 255, 0.96)');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, 128, 256);

    // Soft smooth current streaks & gentle shoreline foam (no hard boxy bars)
    for (let i = 0; i < 24; i++) {
      const x = 12 + ((i * 37) % 104);
      const y = (i * 43) % 240;
      const rx = 2.5 + (i % 4) * 1.2;
      const ry = 14 + (i % 5) * 7;
      const sg = ctx.createRadialGradient(x, y, 0, x, y, ry);
      sg.addColorStop(0.0, 'rgba(255, 255, 255, 0.22)');
      sg.addColorStop(0.55, 'rgba(224, 247, 255, 0.10)');
      sg.addColorStop(1.0, 'rgba(255, 255, 255, 0.0)');
      ctx.save();
      ctx.translate(x, y);
      ctx.scale(rx / ry, 1);
      ctx.fillStyle = sg;
      ctx.beginPath();
      ctx.arc(0, 0, ry, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }
    for (let i = 0; i < 14; i++) {
      const x = i % 2 === 0 ? 6 + (i % 5) : 122 - (i % 5);
      const y = (i * 59) % 240;
      const fg = ctx.createRadialGradient(x, y, 0, x, y, 16);
      fg.addColorStop(0.0, 'rgba(255, 255, 255, 0.30)');
      fg.addColorStop(1.0, 'rgba(255, 255, 255, 0.0)');
      ctx.save();
      ctx.translate(x, y);
      ctx.scale(0.28, 1);
      ctx.fillStyle = fg;
      ctx.beginPath();
      ctx.arc(0, 0, 16, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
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
  return createCivicSignTexture(title, subtitle, accent, { bgHex: bg });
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
  private waterNormalTex: THREE.CanvasTexture | null = null;
  private riverCurve: THREE.CatmullRomCurve3 | null = null;
  private riverVessels: Array<{
    group: THREE.Group;
    offset: number;
    speed: number;
    lateral: number;
    tMin: number;
    tMax: number;
    curve?: THREE.CatmullRomCurve3;
    isTributary?: boolean;
  }> = [];
  private riverFish: Array<{
    group: THREE.Group;
    tail: THREE.Object3D;
    baseT: number;
    tSpan: number;
    lateral: number;
    depthOffset: number;
    speed: number;
    phase: number;
    curve?: THREE.CatmullRomCurve3;
    isTributary?: boolean;
  }> = [];
  private riverCrocs: Array<{
    group: THREE.Group;
    tail: THREE.Object3D;
    basking: boolean;
    tMin: number;
    tMax: number;
    lateral: number;
    speed: number;
    phase: number;
    curve?: THREE.CatmullRomCurve3;
    isTributary?: boolean;
  }> = [];
  private farmSpinners: Array<{ obj: THREE.Object3D; axis: 'x' | 'z'; speed: number }> = [];
  private damSpinners: THREE.Object3D[] = [];
  private damFoamMeshes: Array<{ mesh: THREE.Mesh; baseY: number; phase: number }> = [];
  private damPowerBars: THREE.Mesh[] = [];
  private damPeople: Array<{
    group: THREE.Group;
    body: THREE.Group;
    leftLeg: THREE.Group;
    rightLeg: THREE.Group;
    leftArm: THREE.Group;
    rightArm: THREE.Group;
    mode: 'patrol_x' | 'patrol_z' | 'idle_look';
    baseX: number;
    baseY: number;
    baseZ: number;
    range: number;
    speed: number;
    phase: number;
    baseYaw: number;
    useTerrainHeight: boolean;
    stridePhase: number;
    lastPos: number;
  }> = [];
  private paddySwayRows: Array<{ group: THREE.Group; phase: number; amp: number }> = [];
  private irrigationDrops: Array<{ mesh: THREE.Mesh; startY: number; endY: number; phase: number; speed: number }> = [];
  private farmSheep: Array<{ group: THREE.Group; baseX: number; baseZ: number; phase: number }> = [];
  private glowMats: THREE.MeshStandardMaterial[] = [];
  private textures: THREE.Texture[] = [];
  private disposables: Array<{ dispose(): void }> = [];
  private artisanSignMat: THREE.MeshStandardMaterial | null = null;
  private artisanHit: RaycastHit | null = null;
  private lastArtisanCountKey = '';
  private readonly tmpWorldPos = new THREE.Vector3();

  /** Returns live world positions of all wandering farmers, zoo visitors, strollers & dam staff for unified crowd avoidance. */
  getCrowdPositions(): Array<{ id: string; x: number; y: number; z: number }> {
    const out: Array<{ id: string; x: number; y: number; z: number }> = [];
    for (let i = 0; i < this.damPeople.length; i++) {
      this.damPeople[i].group.getWorldPosition(this.tmpWorldPos);
      out.push({
        id: `npc:${i}`,
        x: this.tmpWorldPos.x,
        y: this.tmpWorldPos.y,
        z: this.tmpWorldPos.z,
      });
    }
    return out;
  }

  mount(ctx: PropMountContext): void {
    this.buildRiverAndBridges();
    this.buildGrandCentralPark();
    this.buildCityZoo();
    this.buildOuterTownships();
    this.buildRiverFarmlands();
    this.buildWanderingNpcs();
    this.onEnvironment(ctx.phase, ctx.hour);
    const batched = batchStaticMeshes(this.group, [
      ...this.riverVessels.map((v) => v.group),
      ...this.riverFish.map((f) => f.group),
      ...this.riverCrocs.map((c) => c.group),
      ...this.farmSpinners.map((s) => s.obj),
      ...this.irrigationDrops.map((d) => d.mesh),
      ...this.damSpinners,
      ...this.damFoamMeshes.map((f) => f.mesh),
      ...this.damPowerBars,
      ...this.damPeople.map((p) => p.group),
      ...this.paddySwayRows.map((r) => r.group),
      ...this.farmSheep.map((s) => s.group),
      ...this.animals.map((a) => a.group),
    ]);
    this.disposables.push(...batched.instancedMeshes);
    ctx.root.add(this.group);
  }

  private createNpcPerson(
    coatHex: number,
    hatKind: 'none' | 'hardhat' | 'straw' = 'none',
  ): {
    group: THREE.Group;
    body: THREE.Group;
    leftLeg: THREE.Group;
    rightLeg: THREE.Group;
    leftArm: THREE.Group;
    rightArm: THREE.Group;
  } {
    const p = new THREE.Group();
    const body = new THREE.Group();
    p.add(body);

    const legMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.86, metalness: 0.04 });
    const shoeMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.86, metalness: 0.04 });
    const coatMat = new THREE.MeshStandardMaterial({ color: coatHex, roughness: 0.86, metalness: 0.04 });
    const skinMat = new THREE.MeshStandardMaterial({ color: 0xfde68a, roughness: 0.86, metalness: 0.04 });

    // Grounded soft contact shadow anchored flush at y = 0.014 so characters never appear floating
    const shadow = new THREE.Mesh(
      new THREE.CircleGeometry(0.24, 12),
      new THREE.MeshBasicMaterial({
        color: 0x0f172a,
        transparent: true,
        opacity: 0.28,
        depthWrite: false,
      }),
    );
    shadow.rotation.x = -Math.PI / 2;
    shadow.position.y = 0.014;
    p.add(shadow);

    // Hip-pivoted articulated legs (pivot at y = 0.42, soles flush at y = 0.00)
    const makeLeg = (lx: number): THREE.Group => {
      const hip = new THREE.Group();
      hip.position.set(lx, 0.42, 0);
      const legMesh = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.36, 0.11), legMat);
      legMesh.position.y = -0.18;
      const shoe = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.07, 0.16), shoeMat);
      shoe.position.set(0, -0.385, 0.025);
      hip.add(legMesh, shoe);
      return hip;
    };
    const leftLeg = makeLeg(-0.085);
    const rightLeg = makeLeg(0.085);
    body.add(leftLeg, rightLeg);

    // Torso & head
    const torso = new THREE.Mesh(new THREE.BoxGeometry(0.32, 0.46, 0.2), coatMat);
    torso.position.y = 0.65;
    const head = new THREE.Mesh(new THREE.SphereGeometry(0.14, 8, 6), skinMat);
    head.position.y = 1.02;
    body.add(torso, head);

    // Shoulder-pivoted articulated arms with hands
    const makeArm = (ax: number): THREE.Group => {
      const shoulder = new THREE.Group();
      shoulder.position.set(ax, 0.84, 0);
      const sleeve = new THREE.Mesh(new THREE.BoxGeometry(0.095, 0.3, 0.095), coatMat);
      sleeve.position.y = -0.15;
      const hand = new THREE.Mesh(new THREE.BoxGeometry(0.085, 0.085, 0.085), skinMat);
      hand.position.y = -0.32;
      shoulder.add(sleeve, hand);
      return shoulder;
    };
    const leftArm = makeArm(-0.21);
    const rightArm = makeArm(0.21);
    body.add(leftArm, rightArm);

    if (hatKind === 'hardhat') {
      const hat = new THREE.Mesh(
        new THREE.SphereGeometry(0.16, 8, 5, 0, Math.PI * 2, 0, Math.PI * 0.55),
        new THREE.MeshStandardMaterial({ color: 0xfacc15, roughness: 0.86, metalness: 0.04 }),
      );
      hat.position.y = 1.06;
      body.add(hat);
    } else if (hatKind === 'straw') {
      const brim = new THREE.Mesh(
        new THREE.CylinderGeometry(0.28, 0.3, 0.05, 8),
        new THREE.MeshStandardMaterial({ color: 0xeab308, roughness: 0.86, metalness: 0.04 }),
      );
      brim.position.y = 1.11;
      const crown = new THREE.Mesh(
        new THREE.CylinderGeometry(0.13, 0.16, 0.14, 8),
        new THREE.MeshStandardMaterial({ color: 0xd97706, roughness: 0.86, metalness: 0.04 }),
      );
      crown.position.y = 1.18;
      body.add(brim, crown);
    }
    return { group: p, body, leftLeg, rightLeg, leftArm, rightArm };
  }

  private buildWanderingNpcs(): void {
    const spec = getHydroDamSpec();
    // Ambient wandering Farmers, Zoo Visitors, Riverside Strollers, Park Walkers & Dam Staff
    const npcSpecs: Array<{
      coat: number;
      hat: 'none' | 'hardhat' | 'straw';
      mode: 'patrol_x' | 'patrol_z' | 'idle_look';
      x: number;
      y: number;
      z: number;
      range: number;
      speed: number;
      phase: number;
      yaw: number;
      useTerrainHeight: boolean;
    }> = [
      // Farmers tending the Farmlands, Barn, Windmill & Irrigated Rice Paddies (grounded directly to terrain)
      { coat: 0x16a34a, hat: 'straw', mode: 'patrol_z', x: 89.2, y: 0.0, z: 46.8, range: 2.8, speed: 0.24, phase: 0.4, yaw: 0, useTerrainHeight: true },
      { coat: 0xd97706, hat: 'straw', mode: 'patrol_x', x: 45.5, y: 0.03, z: 58.6, range: 4.5, speed: 0.22, phase: 1.8, yaw: 0, useTerrainHeight: true },
      { coat: 0x0284c7, hat: 'straw', mode: 'patrol_x', x: -22.0, y: 0.0, z: 60.8, range: 4.2, speed: 0.22, phase: 3.1, yaw: 0, useTerrainHeight: true },
      // Cyber City Zoo Visitors strolling the central & cross promenades watching animals (flush on promenade deck)
      { coat: 0xf43f5e, hat: 'none', mode: 'patrol_z', x: 18.0, y: 0.05, z: 31.0, range: 4.2, speed: 0.34, phase: 0.9, yaw: 0, useTerrainHeight: false },
      { coat: 0x8b5cf6, hat: 'none', mode: 'patrol_x', x: 12.2, y: 0.05, z: 33.5, range: 3.6, speed: 0.36, phase: 2.2, yaw: 0, useTerrainHeight: false },
      { coat: 0x14b8a6, hat: 'none', mode: 'patrol_x', x: 23.8, y: 0.05, z: 33.5, range: 3.4, speed: 0.33, phase: 4.1, yaw: 0, useTerrainHeight: false },
      // Riverside Boardwalk & Fishing Pier / Zoo South Bridge Strollers (flush on timber boardwalk & bridge deck)
      { coat: 0x3b82f6, hat: 'none', mode: 'patrol_z', x: 83.2, y: 0.14, z: 14.5, range: 2.1, speed: 0.35, phase: 1.5, yaw: 0, useTerrainHeight: false },
      { coat: 0xec4899, hat: 'none', mode: 'patrol_z', x: 18.0, y: 0.07, z: 51.8, range: 4.2, speed: 0.3, phase: 2.9, yaw: 0, useTerrainHeight: false },
      // Grand Central Park Walkers (flush on park walkway)
      { coat: 0x10b981, hat: 'none', mode: 'patrol_x', x: 18.0, y: 0.05, z: 16.0, range: 6.2, speed: 0.28, phase: 0.2, yaw: 0, useTerrainHeight: false },
      // Extra Hydro Power Plant Technician along the scenic curved access road entrance
      { coat: 0xf97316, hat: 'hardhat', mode: 'patrol_x', x: spec.x + 11.5, y: 0.02, z: spec.z + 2.8, range: 2.4, speed: 0.35, phase: 1.1, yaw: 0, useTerrainHeight: true },
    ];

    for (const st of npcSpecs) {
      const rig = this.createNpcPerson(st.coat, st.hat);
      const groundY = st.useTerrainHeight ? Math.max(0, sampleTerrainHeight(st.x, st.z)) + st.y : st.y;
      rig.group.position.set(st.x, groundY, st.z);
      rig.group.rotation.y = st.yaw;
      this.group.add(rig.group);
      this.damPeople.push({
        ...rig,
        mode: st.mode,
        baseX: st.x,
        baseY: st.y,
        baseZ: st.z,
        range: st.range,
        speed: st.speed,
        phase: st.phase,
        baseYaw: st.yaw,
        useTerrainHeight: st.useTerrainHeight,
        stridePhase: st.phase * 4.0,
        lastPos: st.mode === 'patrol_x' ? st.x : st.z,
      });
    }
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
      const idx = this.textures.indexOf(prevTex);
      if (idx >= 0) this.textures.splice(idx, 1);
      prevTex.dispose();
    }
    if (this.artisanHit) {
      this.artisanHit.subtitle =
        mcpCount > 0
          ? `${helpersCount} Helpers · ${mcpCount} MCP Tools · Click to focus`
          : `${helpersCount} Helpers · Click to focus`;
    }
  }

  private buildArchedBridge(
    spec: RiverBridgeSpec,
    deckMat: THREE.MeshStandardMaterial,
    stoneMat: THREE.MeshStandardMaterial,
    railNeonMat: THREE.MeshStandardMaterial,
  ): THREE.Group {
    const bridge = new THREE.Group();
    bridge.position.set(spec.x, 0, spec.z);
    if (spec.axis === 'z') {
      bridge.rotation.y = Math.PI / 2;
    }

    const span = spec.spanLength;
    const width = spec.deckWidth;
    const halfSpan = span * 0.5;
    const halfWidth = width * 0.5;

    // Road deck flush with road level (top y = 0.07) so vehicles & pedestrians cross seamlessly
    const deck = new THREE.Mesh(new THREE.BoxGeometry(span, 0.14, width), deckMat);
    deck.position.y = 0.0;
    bridge.add(deck);

    // Subtle stone coping curbs along both edges of the deck
    for (const rz of [-halfWidth + 0.12, halfWidth - 0.12]) {
      const rail = new THREE.Mesh(new THREE.BoxGeometry(span, 0.52, 0.16), deckMat);
      rail.position.set(0, 0.34, rz);
      bridge.add(rail);
      const strip = new THREE.Mesh(new THREE.BoxGeometry(span - 0.5, 0.09, 0.08), railNeonMat);
      strip.position.set(0, 0.62, rz);
      bridge.add(strip);

      // End stone pillar bollards anchoring the bridge to the banks
      for (const px of [-halfSpan + 0.25, halfSpan - 0.25]) {
        const post = new THREE.Mesh(new THREE.BoxGeometry(0.38, 0.82, 0.38), stoneMat);
        post.position.set(px, 0.42, rz);
        bridge.add(post);
      }
    }

    // Twin bank abutments seated deep into the stepped riverbanks (down to y = -2.35)
    for (const ax of [-halfSpan + 0.55, halfSpan - 0.55]) {
      const abutment = new THREE.Mesh(new THREE.BoxGeometry(1.4, 2.35, width + 0.35), stoneMat);
      abutment.position.set(ax, -1.2, 0);
      bridge.add(abutment);
    }

    // Twin submerged support piers near bank shoulders (leaving a wide 6m central channel clear for boats!)
    for (const px of [-halfSpan * 0.58, halfSpan * 0.58]) {
      const pier = new THREE.Mesh(new THREE.CylinderGeometry(0.32, 0.42, 2.65, 8), stoneMat);
      pier.position.set(px, -1.36, 0);
      bridge.add(pier);
    }

    // Twin decorative under-deck arch ribs framing the open river span (crown tucked cleanly at y = -0.10)
    const archRadius = span * 0.42;
    const archScaleY = 0.22;
    const archGeo = new THREE.TorusGeometry(archRadius, 0.14, 6, 18, Math.PI);
    for (const rz of [-halfWidth + 0.22, halfWidth - 0.22]) {
      const arch = new THREE.Mesh(archGeo, stoneMat);
      arch.position.set(0, -0.1 - archRadius * archScaleY, rz);
      arch.scale.set(1.0, archScaleY, 1.0);
      bridge.add(arch);
    }

    // Helper to connect any two 3D points on the bridge with a taut steel cable cylinder
    const cableMat = new THREE.MeshStandardMaterial({
      color: 0xe2e8f0,
      roughness: 0.35,
      metalness: 0.7,
    });
    const pylonMat = new THREE.MeshStandardMaterial({
      color: 0x1e293b,
      roughness: 0.38,
      metalness: 0.55,
    });
    const addCable = (a: THREE.Vector3, b: THREE.Vector3, radius = 0.026) => {
      const dir = new THREE.Vector3().subVectors(b, a);
      const len = dir.length();
      if (len < 0.05) return;
      const geo = new THREE.CylinderGeometry(radius, radius, len, 5);
      const mesh = new THREE.Mesh(geo, cableMat);
      mesh.position.copy(a).add(b).multiplyScalar(0.5);
      mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.normalize());
      bridge.add(mesh);
    };

    if (spec.id === 'main-blvd') {
      // Grand Twin-Pylon Cyber Cable-Stayed Bridge on Main Boulevard
      const pylonH = 6.2;
      const pylonXs = [-halfSpan * 0.48, halfSpan * 0.48];
      for (const px of pylonXs) {
        // Twin tall side towers outside the roadway + upper steel crossbeams
        for (const rz of [-halfWidth + 0.14, halfWidth - 0.14]) {
          const tower = new THREE.Mesh(new THREE.BoxGeometry(0.34, pylonH, 0.32), pylonMat);
          tower.position.set(px, pylonH * 0.5, rz);
          bridge.add(tower);

          // Glowing cyber beacon cap at pylon peak
          const tip = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.36, 0.24), railNeonMat);
          tip.position.set(px, pylonH + 0.18, rz);
          bridge.add(tip);

          // Fan of taut steel stay cables anchoring down to both sides of the bridge deck
          const anchorTop = new THREE.Vector3(px, pylonH - 0.35, rz);
          const anchorMid = new THREE.Vector3(px, pylonH - 1.15, rz);
          const anchorLow = new THREE.Vector3(px, pylonH - 1.95, rz);
          const sign = px < 0 ? 1 : -1;
          addCable(anchorTop, new THREE.Vector3(px + sign * 4.2, 0.62, rz));
          addCable(anchorMid, new THREE.Vector3(px + sign * 2.9, 0.62, rz));
          addCable(anchorLow, new THREE.Vector3(px + sign * 1.7, 0.62, rz));
          // Back-stay cables anchoring into the bank abutment
          addCable(anchorTop, new THREE.Vector3(px - sign * 2.6, 0.62, rz));
          addCable(anchorMid, new THREE.Vector3(px - sign * 1.6, 0.62, rz));
        }
        // High overhead cross-struts (well above 4.8m so traffic passes cleanly underneath!)
        const upperBeam = new THREE.Mesh(new THREE.BoxGeometry(0.26, 0.26, width - 0.28), pylonMat);
        upperBeam.position.set(px, pylonH - 0.45, 0);
        const midBeam = new THREE.Mesh(new THREE.BoxGeometry(0.22, 0.2, width - 0.28), railNeonMat);
        midBeam.position.set(px, pylonH - 1.35, 0);
        bridge.add(upperBeam, midBeam);
      }
    } else if (spec.id === 'riverside-bot') {
      // Sculptural Single-Pylon Inclined Harp Cable-Stayed Bridge (East River Bot Township crossing)
      const pylonH = 5.6;
      const baseX = halfSpan * 0.44;
      const leanX = 0.75; // Graceful slight outward lean away from the main span
      for (const rz of [-halfWidth + 0.14, halfWidth - 0.14]) {
        const basePt = new THREE.Vector3(baseX, 0.05, rz);
        const topPt = new THREE.Vector3(baseX + leanX, pylonH, rz);
        const dir = new THREE.Vector3().subVectors(topPt, basePt);
        const pylon = new THREE.Mesh(new THREE.BoxGeometry(0.32, dir.length(), 0.28), pylonMat);
        pylon.position.copy(basePt).add(topPt).multiplyScalar(0.5);
        pylon.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.clone().normalize());
        bridge.add(pylon);

        const cap = new THREE.Mesh(new THREE.BoxGeometry(0.22, 0.3, 0.22), railNeonMat);
        cap.position.copy(topPt).add(new THREE.Vector3(0, 0.15, 0));
        bridge.add(cap);

        // 5 parallel harp stay cables sweeping across the span + 2 back-stays
        for (let k = 0; k < 5; k++) {
          const frac = 0.42 + k * 0.135;
          const pTop = new THREE.Vector3().lerpVectors(basePt, topPt, frac);
          const deckX = baseX - 1.6 - k * 1.65;
          addCable(pTop, new THREE.Vector3(Math.max(-halfSpan + 0.5, deckX), 0.62, rz));
        }
        addCable(
          new THREE.Vector3().lerpVectors(basePt, topPt, 0.92),
          new THREE.Vector3(halfSpan - 0.35, 0.62, rz),
          0.032,
        );
        addCable(
          new THREE.Vector3().lerpVectors(basePt, topPt, 0.68),
          new THREE.Vector3(halfSpan - 0.55, 0.62, rz),
          0.028,
        );
      }
      const tieBeam = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.22, width - 0.28), pylonMat);
      tieBeam.position.set(baseX + leanX * 0.88, pylonH * 0.88, 0);
      bridge.add(tieBeam);
    } else if (spec.id === 'zoo-south') {
      // Classic Catenary Suspension Cable Bridge leading from City Zoo to Riverside Farmlands
      const towerH = 4.6;
      const towerX = halfSpan * 0.48;
      for (const tx of [-towerX, towerX]) {
        for (const rz of [-halfWidth + 0.14, halfWidth - 0.14]) {
          const leg = new THREE.Mesh(new THREE.BoxGeometry(0.28, towerH, 0.28), pylonMat);
          leg.position.set(tx, towerH * 0.5, rz);
          bridge.add(leg);
          const finial = new THREE.Mesh(new THREE.SphereGeometry(0.16, 8, 6), railNeonMat);
          finial.position.set(tx, towerH + 0.12, rz);
          bridge.add(finial);
        }
        const cross = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.24, width - 0.28), pylonMat);
        cross.position.set(tx, towerH - 0.3, 0);
        bridge.add(cross);
      }

      // Sweeping parabolic main suspension cables + vertical suspender hangers on both sides
      const segs = 12;
      for (const rz of [-halfWidth + 0.14, halfWidth - 0.14]) {
        const pts: THREE.Vector3[] = [];
        for (let i = 0; i <= segs; i++) {
          const u = i / segs; // 0..1 across main span
          const x = -towerX + u * (towerX * 2);
          const sag = 4 * u * (1 - u); // 0 at towers, 1 at center
          const y = towerH - 0.12 - sag * 3.15;
          pts.push(new THREE.Vector3(x, y, rz));
        }
        for (let i = 0; i < segs; i++) {
          addCable(pts[i], pts[i + 1], 0.042);
          if (i > 0 && i % 2 === 0) {
            // Vertical suspender cable down to the bridge rail
            addCable(pts[i], new THREE.Vector3(pts[i].x, 0.62, rz), 0.02);
          }
        }
        // Back-span anchor cables down to both abutments
        addCable(new THREE.Vector3(-towerX, towerH - 0.12, rz), new THREE.Vector3(-halfSpan + 0.35, 0.62, rz), 0.042);
        addCable(new THREE.Vector3(towerX, towerH - 0.12, rz), new THREE.Vector3(halfSpan - 0.35, 0.62, rz), 0.042);
      }
    }

    return bridge;
  }

  private buildRiverAndBridges(): void {
    const flowTex = makeFlowingWaterTexture();
    this.riverTex = flowTex;
    this.textures.push(flowTex);

    const riverCurve = createRiverCurve();
    this.riverCurve = riverCurve;

    // 1. High-resolution carved stepped riverbed & uneven banks (420 rings for silky-smooth confluence mouths!)
    const bedGeo = buildSteppedRiverbedGeometry(420);
    const bedMat = new THREE.MeshStandardMaterial({
      vertexColors: true,
      bumpMap: getSurfaceBumpTexture('stone'),
      bumpScale: 0.04,
      roughness: 0.92,
      metalness: 0.02,
    });
    const bedMesh = new THREE.Mesh(bedGeo, bedMat);
    this.group.add(bedMesh);

    // 2. Translucent variable-width water surface recessed at WATER_SURFACE_Y with scrolling PBR normal ripples
    const waterGeo = buildVariableWaterGeometry(320);
    const waterNormalTex = getWaterNormalTexture();
    this.waterNormalTex = waterNormalTex;
    const waterMat = new THREE.MeshStandardMaterial({
      color: 0xffffff,
      vertexColors: true,
      map: flowTex,
      normalMap: waterNormalTex,
      normalScale: new THREE.Vector2(0.55, 0.55),
      emissive: 0x0369a1,
      emissiveIntensity: 0.14,
      roughness: 0.10,
      metalness: 0.22,
      transparent: true,
      opacity: 0.76,
      depthWrite: false,
    });
    this.waterMats.push(waterMat);
    const waterMesh = new THREE.Mesh(waterGeo, waterMat);
    this.group.add(waterMesh);

    // 2b. Feeding Tributary Streams & Mountain Creeks flowing seamlessly into the main Cyber River
    for (const spec of TRIBUTARY_SPECS) {
      const tribBed = new THREE.Mesh(buildTributaryBedGeometry(spec.id), bedMat);
      const tribWater = new THREE.Mesh(buildTributaryWaterGeometry(spec.id), waterMat);
      this.group.add(tribBed, tribWater);
    }

    // 3. Arched stone bridges with restrained warm-slate architectural trim, bank abutments & riverbed piers
    const bridgeDeckMat = new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.55 });
    const bridgeStoneMat = new THREE.MeshStandardMaterial({
      color: 0x64748b,
      roughness: 0.78,
      bumpMap: getSurfaceBumpTexture('stone'),
      bumpScale: 0.03,
    });
    const railTrimMat = new THREE.MeshStandardMaterial({
      color: 0xcbd5e1,
      emissive: 0xd97706,
      emissiveIntensity: 0.16,
      roughness: 0.38,
      metalness: 0.45,
    });

    for (const spec of getRiverBridgeCrossings()) {
      this.group.add(this.buildArchedBridge(spec, bridgeDeckMat, bridgeStoneMat, railTrimMat));
    }

    this.buildHydroDam();
    this.buildRiparianFoliage();
    this.buildRiverBoatsAndDucks();
    this.buildRiverWildlife();
  }

  private buildHydroDam(): void {
    const spec = getHydroDamSpec();
    const dam = new THREE.Group();
    dam.position.set(spec.x, 0, spec.z);
    // Align +Z with downstream flow so spillways cascade forward into the main city river
    dam.rotation.y = Math.atan2(spec.tx, spec.tz);

    const hit: RaycastHit = {
      type: 'district',
      id: 'cyber-hydro-dam',
      label: 'CYBER HYDROELECTRIC DAM',
      subtitle: 'Clean Renewable River Power · 3 Spillway Turbines',
    };

    const concreteMat = new THREE.MeshStandardMaterial({ color: 0x64748b, roughness: 0.78, metalness: 0.1 });
    const darkSteelMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.42, metalness: 0.6 });
    const powerCyanMat = new THREE.MeshStandardMaterial({
      color: 0x22d3ee,
      emissive: 0x06b6d4,
      emissiveIntensity: 0.9,
      roughness: 0.2,
    });
    const powerGreenMat = new THREE.MeshStandardMaterial({
      color: 0x34d399,
      emissive: 0x10b981,
      emissiveIntensity: 0.85,
      roughness: 0.2,
    });
    this.glowMats.push(powerCyanMat, powerGreenMat);

    const w = Math.max(12.5, spec.spanWidth);
    const damHeight = 3.2;

    // Main reinforced concrete barrage wall anchored deep into the riverbed (y = -2.4 .. +1.2)
    const wall = new THREE.Mesh(new THREE.BoxGeometry(w, damHeight, 2.2), concreteMat);
    wall.position.set(0, -0.45, 0);
    wall.userData.hit = hit;
    dam.add(wall);

    // Top maintenance roadway walkway & restrained slate/warm-amber architectural parapet rails
    const crest = new THREE.Mesh(new THREE.BoxGeometry(w + 0.6, 0.24, 2.7), darkSteelMat);
    crest.position.set(0, 1.24, 0);
    crest.userData.hit = hit;
    dam.add(crest);
    const parapetTrimMat = new THREE.MeshStandardMaterial({
      color: 0x94a3b8,
      emissive: 0xd97706,
      emissiveIntensity: 0.14,
      roughness: 0.42,
      metalness: 0.52,
    });
    for (const rz of [-1.22, 1.22]) {
      const rail = new THREE.Mesh(new THREE.BoxGeometry(w + 0.4, 0.42, 0.12), darkSteelMat);
      rail.position.set(0, 1.56, rz);
      const trim = new THREE.Mesh(new THREE.BoxGeometry(w, 0.06, 0.08), parapetTrimMat);
      trim.position.set(0, 1.78, rz);
      dam.add(rail, trim);
    }

    // Heavy sloped buttress piers framing the 3 central spillway sluice gates
    const gateXs = [-2.4, 0, 2.4];
    for (const bx of [-3.6, -1.2, 1.2, 3.6]) {
      const buttress = new THREE.Mesh(new THREE.BoxGeometry(0.68, 3.1, 1.6), concreteMat);
      buttress.position.set(bx, -0.45, 1.35);
      buttress.rotation.x = -0.22;
      dam.add(buttress);
    }

    // 3 Cascading Spillway Waterfall Curtains + Animated Churning Whitewater Foam in tailrace
    const spillwayMat = new THREE.MeshStandardMaterial({
      color: 0xbae6fd,
      map: this.riverTex ?? undefined,
      emissive: 0x38bdf8,
      emissiveIntensity: 0.35,
      transparent: true,
      opacity: 0.85,
      roughness: 0.15,
    });
    this.waterMats.push(spillwayMat);
    const foamMat = new THREE.MeshStandardMaterial({
      color: 0xf0f9ff,
      emissive: 0xbae6fd,
      emissiveIntensity: 0.25,
      transparent: true,
      opacity: 0.82,
      roughness: 0.5,
    });

    for (let g = 0; g < gateXs.length; g++) {
      const gx = gateXs[g];
      // Sluice gate frame
      const gateTop = new THREE.Mesh(new THREE.BoxGeometry(1.75, 0.32, 0.4), darkSteelMat);
      gateTop.position.set(gx, 0.88, 1.15);
      dam.add(gateTop);

      // Sloped falling waterfall curtain from crest down to river level
      const fall = new THREE.Mesh(new THREE.BoxGeometry(1.55, 2.15, 0.22), spillwayMat);
      fall.position.set(gx, -0.1, 1.55);
      fall.rotation.x = -0.34;
      dam.add(fall);

      // Animated whitewater foam pillows boiling at the base of each spillway
      for (let f = 0; f < 3; f++) {
        const foam = new THREE.Mesh(new THREE.DodecahedronGeometry(0.46 + (f % 2) * 0.14, 0), foamMat);
        foam.scale.set(1.4, 0.45, 1.1);
        const fy = WATER_SURFACE_Y + 0.06;
        foam.position.set(gx + (f - 1) * 0.45, fy, 2.15 + (f % 2) * 0.35);
        dam.add(foam);
        this.damFoamMeshes.push({ mesh: foam, baseY: fy, phase: g * 1.9 + f * 1.1 });
      }
    }

    // Smoothly sloped upstream reservoir surface blending cleanly into the river elevation behind the dam
    const reservoir = new THREE.Mesh(new THREE.BoxGeometry(w - 2.4, 0.08, 4.6), spillwayMat);
    reservoir.position.set(0, WATER_SURFACE_Y + 0.16, -3.2);
    reservoir.rotation.x = 0.08;
    dam.add(reservoir);

    // Cyber Hydro Powerhouse Turbine Station on the spacious East abutment terrace
    const houseX = w * 0.5 - 0.8;
    // Paved maintenance courtyard & visitor observation deck on the east bank
    const courtPad = new THREE.Mesh(new THREE.BoxGeometry(8.5, 0.12, 7.6), concreteMat);
    courtPad.position.set(houseX + 1.8, 0.04, 1.0);
    courtPad.userData.hit = hit;
    dam.add(courtPad);

    const house = new THREE.Mesh(new THREE.BoxGeometry(3.8, 3.1, 3.6), darkSteelMat);
    house.position.set(houseX, 1.55, 0.2);
    house.userData.hit = hit;
    const houseRoof = new THREE.Mesh(new THREE.BoxGeometry(4.2, 0.24, 4.0), concreteMat);
    houseRoof.position.set(houseX, 3.2, 0.2);
    // Panoramic cyan turbine-hall glass window on south facade
    const hallGlass = new THREE.Mesh(
      new THREE.BoxGeometry(2.8, 1.35, 0.1),
      new THREE.MeshStandardMaterial({
        color: 0x38bdf8,
        emissive: 0x0ea5e9,
        emissiveIntensity: 0.45,
        transparent: true,
        opacity: 0.65,
      }),
    );
    hallGlass.position.set(houseX, 1.65, 2.02);
    // 2 heavy blue-steel penstock intake pipes feeding the powerhouse from the dam wall
    for (const pz of [-0.65, 0.65]) {
      const pipe = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.28, 2.2, 8), concreteMat);
      pipe.rotation.z = Math.PI / 2;
      pipe.position.set(houseX - 2.3, 0.35, pz);
      dam.add(pipe);
    }
    dam.add(house, houseRoof, hallGlass);

    // Live pulsing Hydro Power Output Meter Bars on the powerhouse facade
    for (let b = 0; b < 4; b++) {
      const bar = new THREE.Mesh(new THREE.BoxGeometry(0.32, 1.05, 0.12), b < 2 ? powerGreenMat : powerCyanMat);
      bar.position.set(houseX - 0.75 + b * 0.5, 1.65, 2.1);
      dam.add(bar);
      this.damPowerBars.push(bar);
    }

    // Grounded turbine pedestal + Visible Spinning Generator Turbine Rotor on powerhouse roof
    const rotorPedestal = new THREE.Mesh(new THREE.CylinderGeometry(0.58, 0.68, 0.28, 8), darkSteelMat);
    rotorPedestal.position.set(houseX, 3.38, 0.2);
    dam.add(rotorPedestal);
    const rotorHub = new THREE.Group();
    rotorHub.position.set(houseX, 3.72, 0.2);
    const core = new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.48, 0.65, 8), powerCyanMat);
    rotorHub.add(core);
    for (let b = 0; b < 4; b++) {
      const blade = new THREE.Mesh(new THREE.BoxGeometry(1.75, 0.14, 0.22), darkSteelMat);
      blade.rotation.y = (b * Math.PI) / 4;
      rotorHub.add(blade);
    }
    this.damSpinners.push(rotorHub);
    dam.add(rotorHub);

    // Stepped concrete access staircase linking East Courtyard (y = 0.04) up to Dam Crest walkway (y = 1.24)
    const damStepCount = 6;
    for (let s = 0; s < damStepCount; s++) {
      const frac = (s + 0.5) / damStepCount;
      const stepH = 1.2 / damStepCount;
      const step = new THREE.Mesh(new THREE.BoxGeometry(1.2, stepH * (s + 1), 0.36), concreteMat);
      step.position.set(houseX - 2.25, 0.04 + (stepH * (s + 1)) * 0.5, 2.75 - frac * 1.9);
      dam.add(step);
    }

    // Illuminated HYDRO POWER PLANT signboard anchored on twin steel stanchions (framed edges, zero hover)
    const signTex = makeBannerTexture('HYDRO POWER PLANT', 'CLEAN RIVER ENERGY', '#082F49', '#22D3EE');
    this.textures.push(signTex);
    const signMat = new THREE.MeshStandardMaterial({
      map: signTex,
      emissive: 0x22d3ee,
      emissiveMap: signTex,
      emissiveIntensity: 0.75,
      roughness: 0.3,
    });
    const signFrameMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.55, metalness: 0.45 });
    this.glowMats.push(signMat);
    const sign = new THREE.Mesh(
      new THREE.BoxGeometry(4.2, 1.05, 0.16),
      createFramedSignMaterials(signMat, signFrameMat),
    );
    sign.position.set(0, 2.42, 1.22);
    sign.userData.hit = hit;
    for (const sx of [-1.65, 1.65]) {
      const post = new THREE.Mesh(new THREE.BoxGeometry(0.14, 1.1, 0.14), darkSteelMat);
      post.position.set(sx, 1.82, 1.22);
      dam.add(post);
    }
    dam.add(sign);

    // Twin High-Voltage Transmission Pylons + realistic weathered steel conductors carrying power toward the city
    const pylonX1 = houseX + 2.6;
    const pylonX2 = houseX + 5.8;
    const wireMat = new THREE.MeshStandardMaterial({
      color: 0x334155,
      roughness: 0.55,
      metalness: 0.72,
    });

    for (const [px, pz, ph] of [[pylonX1, -1.2, 5.4], [pylonX2, 5.8, 5.6]] as Array<[number, number, number]>) {
      const mast = new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.22, ph, 6), darkSteelMat);
      mast.position.set(px, ph * 0.5, pz);
      const arm1 = new THREE.Mesh(new THREE.BoxGeometry(1.8, 0.12, 0.12), darkSteelMat);
      arm1.position.set(px, ph - 0.55, pz);
      const arm2 = new THREE.Mesh(new THREE.BoxGeometry(1.25, 0.1, 0.1), darkSteelMat);
      arm2.position.set(px, ph - 1.25, pz);
      const beacon = new THREE.Mesh(new THREE.SphereGeometry(0.14, 6, 6), powerCyanMat);
      beacon.position.set(px, ph + 0.14, pz);
      dam.add(mast, arm1, arm2, beacon);
    }
    // High-voltage cables linking the two transmission pylons
    for (const offX of [-0.75, 0.75]) {
      const a = new THREE.Vector3(pylonX1 + offX, 4.85, -1.2);
      const b = new THREE.Vector3(pylonX2 + offX, 5.05, 5.8);
      const dir = new THREE.Vector3().subVectors(b, a);
      const wire = new THREE.Mesh(new THREE.CylinderGeometry(0.032, 0.032, dir.length(), 5), wireMat);
      wire.position.copy(a).add(b).multiplyScalar(0.5);
      wire.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.normalize());
      dam.add(wire);
    }

    // 4 Animated Plant Engineers & Visitors around the Dam Crest Walkway & Courtyard
    const staffSpecs: Array<{
      coat: number;
      hat: boolean;
      mode: 'patrol_x' | 'patrol_z' | 'idle_look';
      x: number;
      y: number;
      z: number;
      range: number;
      speed: number;
      phase: number;
      yaw: number;
    }> = [
      // Engineer patrolling along the elevated Dam Crest walkway inspecting spillway gates
      { coat: 0xf97316, hat: true, mode: 'patrol_x', x: -0.5, y: 1.36, z: 0.35, range: 3.4, speed: 0.35, phase: 0.0, yaw: 0 },
      // Engineer patrolling the East Powerhouse Courtyard checking gauges
      { coat: 0xeab308, hat: true, mode: 'patrol_z', x: houseX + 2.4, y: 0.1, z: 1.5, range: 1.8, speed: 0.45, phase: 1.6, yaw: 0 },
      // Visitor admiring the cascading spillways from the courtyard viewing edge
      { coat: 0x38bdf8, hat: false, mode: 'idle_look', x: houseX - 0.6, y: 0.1, z: 3.6, range: 0, speed: 0.8, phase: 0.7, yaw: -Math.PI * 0.75 },
      // Visitor strolling near the Hydro Plant entrance plaza
      { coat: 0xa855f7, hat: false, mode: 'patrol_x', x: houseX + 2.2, y: 0.1, z: 4.1, range: 1.5, speed: 0.38, phase: 2.4, yaw: 0 },
    ];
    for (const st of staffSpecs) {
      const rig = this.createNpcPerson(st.coat, st.hat ? 'hardhat' : 'none');
      rig.group.position.set(st.x, st.y, st.z);
      rig.group.rotation.y = st.yaw;
      dam.add(rig.group);
      this.damPeople.push({
        ...rig,
        mode: st.mode,
        baseX: st.x,
        baseY: st.y,
        baseZ: st.z,
        range: st.range,
        speed: st.speed,
        phase: st.phase,
        baseYaw: st.yaw,
        useTerrainHeight: false,
        stridePhase: st.phase * 4.0,
        lastPos: st.mode === 'patrol_x' ? st.x : st.z,
      });
    }

    this.group.add(dam);

    // ─── Overhead Electrical Transmission & Distribution Grid (Hydro Dam -> Substation -> Streetlights & Homes) ───
    dam.updateMatrixWorld(true);
    const grid = new THREE.Group();
    const poleMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.65, metalness: 0.35 });
    const crossArmMat = new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.55, metalness: 0.45 });
    const insulatorMat = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x0284c7,
      emissiveIntensity: 0.5,
      roughness: 0.25,
    });
    const hvCableMat = new THREE.MeshStandardMaterial({
      color: 0x1e293b,
      emissive: 0x0ea5e9,
      emissiveIntensity: 0.28,
      roughness: 0.4,
    });
    const distCableMat = new THREE.MeshStandardMaterial({
      color: 0x1e293b,
      roughness: 0.55,
      metalness: 0.3,
    });
    this.glowMats.push(insulatorMat, hvCableMat);

    // Helper: realistic sagging parabolic catenary cable between two 3D world points
    const addCatenaryWire = (
      a: THREE.Vector3,
      b: THREE.Vector3,
      sagRatio = 0.045,
      radius = 0.022,
      mat: THREE.Material = distCableMat,
    ) => {
      const dist = a.distanceTo(b);
      if (dist < 0.2) return;
      const sag = Math.min(1.15, dist * sagRatio);
      const pts: THREE.Vector3[] = [];
      for (let s = 0; s <= 4; s++) {
        const u = s / 4;
        const p = new THREE.Vector3().lerpVectors(a, b, u);
        p.y -= 4 * u * (1 - u) * sag;
        pts.push(p);
      }
      const curve = new THREE.CatmullRomCurve3(pts);
      const tube = new THREE.Mesh(new THREE.TubeGeometry(curve, 8, radius, 4, false), mat);
      grid.add(tube);
    };

    // Helper: add a grounded steel/utility pole and return its left/right insulator attachment points
    const addUtilityPole = (
      x: number,
      z: number,
      height: number,
      armSpan: number,
      armAxis: 'x' | 'z',
      isTransmission = false,
    ): { left: THREE.Vector3; right: THREE.Vector3; top: THREE.Vector3 } => {
      const groundY = Math.max(0, sampleTerrainHeight(x, z));
      const mast = new THREE.Mesh(
        new THREE.CylinderGeometry(isTransmission ? 0.09 : 0.065, isTransmission ? 0.19 : 0.11, height, 6),
        isTransmission ? darkSteelMat : poleMat,
      );
      mast.position.set(x, groundY + height * 0.5, z);
      const baseCollar = new THREE.Mesh(
        new THREE.CylinderGeometry(isTransmission ? 0.26 : 0.16, isTransmission ? 0.3 : 0.19, 0.28, 6),
        concreteMat,
      );
      baseCollar.position.set(x, groundY + 0.14, z);
      const armY = groundY + height - 0.35;
      const armGeo =
        armAxis === 'x'
          ? new THREE.BoxGeometry(armSpan, 0.09, 0.09)
          : new THREE.BoxGeometry(0.09, 0.09, armSpan);
      const arm = new THREE.Mesh(armGeo, crossArmMat);
      arm.position.set(x, armY, z);
      grid.add(mast, baseCollar, arm);

      const half = armSpan * 0.44;
      const left =
        armAxis === 'x'
          ? new THREE.Vector3(x - half, armY + 0.08, z)
          : new THREE.Vector3(x, armY + 0.08, z - half);
      const right =
        armAxis === 'x'
          ? new THREE.Vector3(x + half, armY + 0.08, z)
          : new THREE.Vector3(x, armY + 0.08, z + half);
      for (const pt of [left, right]) {
        const ins = new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.055, 0.14, 6), insulatorMat);
        ins.position.copy(pt);
        grid.add(ins);
      }
      if (isTransmission) {
        const beacon = new THREE.Mesh(new THREE.SphereGeometry(0.11, 6, 6), powerCyanMat);
        beacon.position.set(x, groundY + height + 0.1, z);
        grid.add(beacon);
      }
      return { left, right, top: new THREE.Vector3(x, armY + 0.06, z) };
    };

    // 1. High-Voltage Transmission Pylons from Hydro Dam Pylon #2 -> Cyber City Substation (109.2, -3.2)
    const damPylonL = new THREE.Vector3(pylonX2 - 0.75, 5.05, 5.8).applyMatrix4(dam.matrixWorld);
    const damPylonR = new THREE.Vector3(pylonX2 + 0.75, 5.05, 5.8).applyMatrix4(dam.matrixWorld);
    const hvT1 = addUtilityPole(96.5, -24.5, 5.6, 1.85, 'x', true);
    const hvT2 = addUtilityPole(108.4, -15.5, 5.5, 1.85, 'x', true);
    const subPole = addUtilityPole(109.2, -3.2, 4.8, 1.6, 'x', true);

    addCatenaryWire(damPylonL, hvT1.left, 0.045, 0.03, hvCableMat);
    addCatenaryWire(damPylonR, hvT1.right, 0.045, 0.03, hvCableMat);
    addCatenaryWire(hvT1.left, hvT2.left, 0.045, 0.03, hvCableMat);
    addCatenaryWire(hvT1.right, hvT2.right, 0.045, 0.03, hvCableMat);
    addCatenaryWire(hvT2.left, subPole.left, 0.045, 0.03, hvCableMat);
    addCatenaryWire(hvT2.right, subPole.right, 0.045, 0.03, hvCableMat);

    // Compact Cyber City Step-Down Power Substation at (109.2, -3.2) feeding town distribution lines
    const subPad = new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.12, 2.0), concreteMat);
    subPad.position.set(109.2, 0.06, -3.2);
    grid.add(subPad);
    for (const tx of [-0.65, 0.65]) {
      const tank = new THREE.Mesh(new THREE.BoxGeometry(0.72, 1.05, 0.82), darkSteelMat);
      tank.position.set(109.2 + tx, 0.64, -3.2);
      const bus = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, 0.4, 6), insulatorMat);
      bus.position.set(109.2 + tx, 1.32, -3.2);
      grid.add(tank, bus);
      addCatenaryWire(
        new THREE.Vector3(109.2 + tx, 1.48, -3.2),
        tx < 0 ? subPole.left : subPole.right,
        0.02,
        0.022,
        hvCableMat,
      );
    }

    // 2. East Boulevard Distribution Feeder (Substation -> Harbor Heights, Family Homes, Streetlights & Scout Town)
    // Routed cleanly along the open north boulevard sidewalk corridor (z = -2.05, armSpan = 0.62) — 0 building overlaps!
    const eastPoles = [
      subPole,
      addUtilityPole(120.0, -2.05, 4.1, 0.62, 'z'),
      addUtilityPole(135.0, -2.05, 4.1, 0.62, 'z'),
      addUtilityPole(152.0, -2.05, 4.1, 0.62, 'z'),
      addUtilityPole(167.5, -2.05, 4.1, 0.62, 'z'),
    ];
    for (let i = 0; i < eastPoles.length - 1; i++) {
      addCatenaryWire(eastPoles[i].left, eastPoles[i + 1].left, 0.04, 0.02, distCableMat);
      addCatenaryWire(eastPoles[i].right, eastPoles[i + 1].right, 0.04, 0.02, distCableMat);
    }
    // Service drops to Harbor Heights, Family Homes, Scout Town & East Boulevard Streetlamps
    addCatenaryWire(subPole.left, new THREE.Vector3(105.5, 2.35, -5.2), 0.035, 0.015, distCableMat);
    addCatenaryWire(eastPoles[1].right, new THREE.Vector3(115.0, 2.45, 2.4), 0.04, 0.015, distCableMat);
    addCatenaryWire(eastPoles[4].right, new THREE.Vector3(168.5, 2.35, 8.8), 0.04, 0.015, distCableMat);
    for (const [poleIdx, lx] of [[0, 106], [1, 126], [2, 144], [4, 166]] as Array<[number, number]>) {
      addCatenaryWire(eastPoles[poleIdx].right, new THREE.Vector3(lx, 2.75, -2.66), 0.03, 0.014, distCableMat);
    }

    // 3. West Boulevard Trunk (Substation -> East-Bank Junction -> High East River Crossing -> Downtown, HQ, Streetlights & Homes)
    // Strictly aligned to z = -2.05 (between north curb z = -1.73 and building facades maxZ <= -2.40) so wires NEVER clip buildings!
    const eastBankJunction = addUtilityPole(96.2, -2.05, 4.2, 0.62, 'z');
    const westPoles = [
      subPole,
      eastBankJunction,
      addUtilityPole(87.5, -2.05, 4.95, 0.72, 'z'), // Tall East-bank river crossing pole
      addUtilityPole(69.5, -2.05, 4.95, 0.72, 'z'), // Tall West-bank river crossing pole (clears bridge high overhead)
      addUtilityPole(52.0, -2.05, 4.1, 0.62, 'z'),
      addUtilityPole(29.0, -2.05, 4.1, 0.62, 'z'),
      addUtilityPole(14.8, -2.05, 4.1, 0.62, 'z'),
      addUtilityPole(2.0, -2.05, 4.1, 0.62, 'z'),
      addUtilityPole(-11.5, -2.05, 4.1, 0.62, 'z'),
      addUtilityPole(-37.2, -2.05, 4.1, 0.62, 'z'),
      addUtilityPole(-50.5, -2.05, 4.1, 0.62, 'z'),
      addUtilityPole(-72.0, -2.05, 4.1, 0.62, 'z'),
    ];
    for (let i = 0; i < westPoles.length - 1; i++) {
      addCatenaryWire(westPoles[i].left, westPoles[i + 1].left, 0.04, 0.02, distCableMat);
      addCatenaryWire(westPoles[i].right, westPoles[i + 1].right, 0.04, 0.02, distCableMat);
    }
    // Service drops to Downtown HQ, Butler Villa / Homes, Artisan Quarter, Memory Library & Boulevard Streetlamps
    addCatenaryWire(westPoles[5].left, new THREE.Vector3(26.8, 2.8, -2.55), 0.03, 0.015, distCableMat);    // Central Office HQ
    addCatenaryWire(westPoles[7].left, new THREE.Vector3(0.0, 2.55, -5.2), 0.035, 0.015, distCableMat);    // Butler Villa
    addCatenaryWire(westPoles[10].left, new THREE.Vector3(-52.5, 2.45, -4.2), 0.035, 0.015, distCableMat); // Artisan Quarter
    addCatenaryWire(westPoles[11].right, new THREE.Vector3(-74.0, 2.65, 2.5), 0.04, 0.015, distCableMat);  // Memory Library
    for (const [poleIdx, lx] of [
      [2, 89],
      [3, 66],
      [4, 48],
      [5, 38],
      [6, 22],
      [7, 8],
      [8, -8],
      [9, -44],
      [11, -64],
    ] as Array<[number, number]>) {
      addCatenaryWire(westPoles[poleIdx].right, new THREE.Vector3(lx, 2.75, -2.66), 0.03, 0.014, distCableMat);
    }

    // 4. South East-Bank Feeder (East-Bank Ave Junction -> Riverside Bot Town & East Irrigated Farmlands)
    const southPoles = [
      eastBankJunction,
      addUtilityPole(96.2, 12.5, 4.15, 0.72, 'x'),
      addUtilityPole(90.5, 25.0, 4.15, 0.72, 'x'),
      addUtilityPole(91.5, 42.0, 4.05, 0.72, 'x'),
    ];
    for (let i = 0; i < southPoles.length - 1; i++) {
      addCatenaryWire(southPoles[i].left, southPoles[i + 1].left, 0.04, 0.02, distCableMat);
      addCatenaryWire(southPoles[i].right, southPoles[i + 1].right, 0.04, 0.02, distCableMat);
    }
    // Service drop into Riverside Bot Town cottages & East Farmstead
    addCatenaryWire(southPoles[2].right, new THREE.Vector3(99.5, 2.25, 24.5), 0.035, 0.015, distCableMat);
    addCatenaryWire(southPoles[3].left, new THREE.Vector3(88.2, 2.1, 45.2), 0.035, 0.015, distCableMat);

    this.group.add(grid);

    // Winding Curved Scenic Access Road branching cleanly off NE Parkland West Spur (x = 112, z = -4.2)
    // skirting strictly OUTSIDE Harbor Heights (x <= 107), Zen Garden (x >= 119), and Uptown Skyscrapers!
    const roadCurve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(112.0, 0, -4.2),
      new THREE.Vector3(112.4, 0, -12.0),
      new THREE.Vector3(111.2, 0, -19.5),
      new THREE.Vector3(102.0, 0, -23.2),
      new THREE.Vector3(95.2, 0, -27.8),
      new THREE.Vector3(spec.x + 8.5, 0, spec.z + 1.2),
    ]);
    const buildRoadStrip = (halfW: number, y: number, segs: number): THREE.BufferGeometry => {
      const pos: number[] = [];
      const norms: number[] = [];
      const idx: number[] = [];
      for (let i = 0; i <= segs; i++) {
        const t = i / segs;
        const pt = roadCurve.getPoint(t);
        const tan = roadCurve.getTangent(t).normalize();
        const nx = -tan.z;
        const nz = tan.x;
        pos.push(pt.x - nx * halfW, y, pt.z - nz * halfW);
        pos.push(pt.x + nx * halfW, y, pt.z + nz * halfW);
        norms.push(0, 1, 0, 0, 1, 0);
        if (i < segs) {
          const b = i * 2;
          idx.push(b, b + 1, b + 2, b + 1, b + 3, b + 2);
        }
      }
      const g = new THREE.BufferGeometry();
      g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
      g.setAttribute('normal', new THREE.Float32BufferAttribute(norms, 3));
      g.setIndex(idx);
      return g;
    };
    const curbRoadMesh = new THREE.Mesh(
      buildRoadStrip(1.42, 0.025, 32),
      new THREE.MeshStandardMaterial({ color: 0x94a3b8, roughness: 0.86, metalness: 0.04 }),
    );
    const asphaltRoadMesh = new THREE.Mesh(
      buildRoadStrip(1.15, 0.048, 32),
      new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.86, metalness: 0.04 }),
    );
    const centerStripeMesh = new THREE.Mesh(
      buildRoadStrip(0.055, 0.06, 32),
      new THREE.MeshStandardMaterial({ color: 0xfacc15, roughness: 0.86, metalness: 0.04 }),
    );
    this.group.add(curbRoadMesh, asphaltRoadMesh, centerStripeMesh);

    // Warm glowing roadside bollards along the winding Hydro Dam access road
    const bollardGlow = new THREE.MeshStandardMaterial({
      color: 0xfef08a,
      emissive: 0xf59e0b,
      emissiveIntensity: 0.8,
    });
    this.glowMats.push(bollardGlow);
    for (let i = 1; i <= 5; i++) {
      const t = i / 6;
      const pt = roadCurve.getPoint(t);
      const tan = roadCurve.getTangent(t).normalize();
      const nx = -tan.z;
      const nz = tan.x;
      const side = i % 2 === 0 ? 1 : -1;
      const bx = pt.x + nx * side * 1.55;
      const bz = pt.z + nz * side * 1.55;
      const post = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.06, 0.72, 6), darkSteelMat);
      post.position.set(bx, 0.36, bz);
      const bulb = new THREE.Mesh(new THREE.SphereGeometry(0.09, 6, 5), bollardGlow);
      bulb.position.set(bx, 0.76, bz);
      this.group.add(post, bulb);
    }
  }

  private buildRiparianFoliage(): void {
    const samples = getRiverProfileSamples(220);
    const bridges = getRiverBridgeCrossings();
    const dummy = new THREE.Object3D();
    const color = new THREE.Color();

    const hash01 = (n: number): number => {
      const s = Math.sin(n * 127.1 + 311.7) * 43758.5453;
      return s - Math.floor(s);
    };

    const nearBridgeOrPier = (x: number, z: number, pad = 6.2): boolean => {
      for (const b of bridges) {
        if (Math.hypot(x - b.x, z - b.z) < pad) return true;
      }
      // Keep Riverside Boardwalk & Fishing Pier deck (x=82.2..87.4, z=11.5..17.5) clear
      if (x > 80.5 && x < 88.8 && z > 10.2 && z < 18.8) return true;
      // Keep Irrigation Waterwheel zone clear
      if (Math.hypot(x - 78.5, z - 44.0) < 3.5) return true;
      // Keep open tributary confluence mouths clear of blocking reeds/stones
      const nearTrib = queryNearestTributary(x, z);
      if (nearTrib && nearTrib.absLat < nearTrib.sample.waterHalf + 0.35 && nearTrib.dist < nearTrib.sample.bankHalf + 1.0) {
        return true;
      }
      return false;
    };

    const reedTransforms: Array<[number, number, number, number, number]> = [];
    const cattailTransforms: Array<[number, number, number, number]> = [];
    const lilyTransforms: Array<[number, number, number, number, boolean]> = [];
    const stoneTransforms: Array<[number, number, number, number, number]> = [];
    const shrubTransforms: Array<[number, number, number, number]> = [];
    const willowCoords: Array<[number, number, number, number]> = [];

    for (let i = 10; i < samples.length - 10; i++) {
      const s = samples[i];
      // Stay within visible metropolis & valley range
      if (s.z < -85 || s.x < -145) continue;

      for (const side of [-1, 1] as const) {
        const waterHalf = side > 0 ? s.rightWaterHalf : s.leftWaterHalf;
        const bankHalf = side > 0 ? s.rightBankHalf : s.leftBankHalf;
        const seed = i * 19 + (side > 0 ? 7 : 3);

        // 1. Reeds & sedge tufts along the stepped wet shelf
        if (hash01(seed + 1) < 0.72) {
          const lat = side * (waterHalf + 0.15 + hash01(seed + 2) * (bankHalf - waterHalf) * 0.65);
          const rx = s.x + s.nx * lat;
          const rz = s.z + s.nz * lat;
          if (!nearBridgeOrPier(rx, rz, 5.5)) {
            const ry = riverCrossSectionElevation(s, lat) ?? WATER_SURFACE_Y;
            const sc = 0.75 + hash01(seed + 3) * 0.65;
            reedTransforms.push([rx, ry, rz, sc, hash01(seed + 4) * Math.PI * 2]);
          }
        }

        // 2. Cattails / bulrushes clustered right in shallow water / waterline shelf
        if (hash01(seed + 5) < 0.42) {
          const lat = side * (waterHalf - 0.18 + hash01(seed + 6) * 0.55);
          const cx = s.x + s.nx * lat;
          const cz = s.z + s.nz * lat;
          if (!nearBridgeOrPier(cx, cz, 6.0)) {
            const cy = Math.max(WATER_SURFACE_Y - 0.18, riverCrossSectionElevation(s, lat) ?? WATER_SURFACE_Y);
            const sc = 0.8 + hash01(seed + 7) * 0.55;
            cattailTransforms.push([cx, cy, cz, sc]);
          }
        }

        // 3. Mossy river boulders & pebbles nestled into stepped shelves & shallow shoals
        if (hash01(seed + 8) < 0.48) {
          const lat = side * (waterHalf - 0.45 + hash01(seed + 9) * (bankHalf - waterHalf + 0.25));
          const bx = s.x + s.nx * lat;
          const bz = s.z + s.nz * lat;
          if (!nearBridgeOrPier(bx, bz, 5.0)) {
            const by = riverCrossSectionElevation(s, lat) ?? -0.45;
            const sc = 0.45 + hash01(seed + 10) * 0.75;
            stoneTransforms.push([bx, by, bz, sc, hash01(seed + 11) * Math.PI]);
          }
        }

        // 4. Floating water lilies in calm wider coves
        if (waterHalf > 3.55 && hash01(seed + 12) < 0.45) {
          const lat = side * (waterHalf - 0.55 - hash01(seed + 13) * 0.85);
          const lx = s.x + s.nx * lat;
          const lz = s.z + s.nz * lat;
          if (!nearBridgeOrPier(lx, lz, 6.5)) {
            const sc = 0.75 + hash01(seed + 14) * 0.55;
            lilyTransforms.push([lx, WATER_SURFACE_Y + 0.02, lz, sc, hash01(seed + 15) < 0.42]);
          }
        }

        // 5. Lush riverbank shrubs & overhanging weeping willows along outer rim
        if (hash01(seed + 16) < 0.34) {
          const lat = side * (bankHalf + 0.25 + hash01(seed + 17) * 1.15);
          const sx = s.x + s.nx * lat;
          const sz = s.z + s.nz * lat;
          const clearRoads =
            Math.abs(sz) > 4.2 &&
            Math.abs(sz - 8.6) > 3.2 &&
            Math.abs(sz - 26.5) > 3.4 &&
            Math.abs(sz + 8.2) > 3.0 &&
            !(sx > 14 && sx < 22 && sz > 41 && sz < 59);
          if (clearRoads && !nearBridgeOrPier(sx, sz, 7.2)) {
            const sy = sampleTerrainHeight(sx, sz);
            if (sy >= -0.15) {
              shrubTransforms.push([sx, sy, sz, 0.65 + hash01(seed + 18) * 0.55]);
            }
          }
        }

        if (i % 7 === 0 && hash01(seed + 19) < 0.58) {
          const lat = side * (bankHalf + 1.35 + hash01(seed + 20) * 1.4);
          const wx = s.x + s.nx * lat;
          const wz = s.z + s.nz * lat;
          // Keep trees clear of roads, colonies, zoo fences, pier, and farms
          const clearForWillow =
            Math.abs(wz) > 5.0 &&
            Math.abs(wz - 8.6) > 3.8 &&
            Math.abs(wz - 26.5) > 4.0 &&
            Math.abs(wz + 16.8) > 3.5 &&
            !(wx > 42 && wx < 71 && wz > 20 && wz < 43) &&
            !(wx > 86 && wx < 110 && wz > 18 && wz < 35) &&
            !(wx > 3 && wx < 33 && wz > 24 && wz < 43.5) &&
            !(wx > 31 && wx < 66 && wz > 57 && wz < 69) &&
            !(wx > 85 && wx < 116 && wz > 38 && wz < 58);
          if (clearForWillow && !nearBridgeOrPier(wx, wz, 8.5)) {
            const wy = sampleTerrainHeight(wx, wz);
            if (wy >= -0.1) {
              willowCoords.push([wx, wy, wz, 0.95 + hash01(seed + 21) * 0.5]);
            }
          }
        }
      }
    }

      // Also line the feeding tributary stream banks with reeds & mossy river stones
      const allTribs = getTributarySamples();
      let tribSeed = 7000;
      for (const [, tSamples] of allTribs.entries()) {
        for (let i = 2; i < tSamples.length - 3; i += 2) {
          const ts = tSamples[i];
          for (const side of [-1, 1] as const) {
            tribSeed += 13;
            if (hash01(tribSeed) < 0.65) {
              const lat = side * (ts.waterHalf + 0.12 + hash01(tribSeed + 1) * (ts.bankHalf - ts.waterHalf) * 0.6);
              const rx = ts.x + ts.nx * lat;
              const rz = ts.z + ts.nz * lat;
              const nm = queryNearestRiver(rx, rz);
              const mw = nm.lat >= 0 ? nm.sample.rightWaterHalf : nm.sample.leftWaterHalf;
              if (nm.absLat >= mw + 0.35 || nm.dist > mw + 2.0) {
                const ry = tributaryCrossSectionElevation(ts, lat) ?? ts.waterY;
                reedTransforms.push([rx, ry, rz, 0.6 + hash01(tribSeed + 2) * 0.45, hash01(tribSeed + 3) * Math.PI * 2]);
              }
            }
            if (hash01(tribSeed + 4) < 0.42) {
              const lat = side * (ts.waterHalf - 0.1 + hash01(tribSeed + 5) * 0.65);
              const bx = ts.x + ts.nx * lat;
              const bz = ts.z + ts.nz * lat;
              const nm = queryNearestRiver(bx, bz);
              const mw = nm.lat >= 0 ? nm.sample.rightWaterHalf : nm.sample.leftWaterHalf;
              if (nm.absLat >= mw + 0.35 || nm.dist > mw + 2.0) {
                const by = tributaryCrossSectionElevation(ts, lat) ?? ts.waterY;
                stoneTransforms.push([bx, by, bz, 0.35 + hash01(tribSeed + 6) * 0.45, hash01(tribSeed + 7) * Math.PI]);
              }
            }
          }
        }
      }

    // Instanced Reeds / Sedge Grass
    if (reedTransforms.length > 0) {
      const reedGeo = new THREE.ConeGeometry(0.14, 0.72, 4);
      const reedMat = new THREE.MeshStandardMaterial({ color: 0x4d7c0f, roughness: 0.86, metalness: 0.04 });
      const reedMesh = new THREE.InstancedMesh(reedGeo, reedMat, reedTransforms.length * 2);
      reedMesh.userData.noShadowCast = true;
      reedTransforms.forEach(([x, y, z, sc, yaw], idx) => {
        for (let b = 0; b < 2; b++) {
          const k = idx * 2 + b;
          const ox = (b === 0 ? -0.12 : 0.12) * sc;
          const oz = (b === 0 ? 0.08 : -0.1) * sc;
          dummy.position.set(x + ox, y + 0.3 * sc, z + oz);
          dummy.rotation.set((b === 0 ? 0.16 : -0.14), yaw + b * 1.1, (b === 0 ? -0.12 : 0.15));
          dummy.scale.set(sc, sc * (b === 0 ? 1.0 : 0.82), sc);
          dummy.updateMatrix();
          reedMesh.setMatrixAt(k, dummy.matrix);
          const luma = 0.86 + (k % 5) * 0.07;
          color.setRGB(luma * 0.9, luma * 1.08, luma * 0.78);
          reedMesh.setColorAt(k, color);
        }
      });
      reedMesh.instanceMatrix.needsUpdate = true;
      if (reedMesh.instanceColor) reedMesh.instanceColor.needsUpdate = true;
      this.group.add(reedMesh);
    }

    // Instanced Cattails (green stalk + brown head)
    if (cattailTransforms.length > 0) {
      const stalkGeo = new THREE.CylinderGeometry(0.025, 0.035, 1.05, 5);
      const stalkMat = new THREE.MeshStandardMaterial({ color: 0x3f6212, roughness: 0.86, metalness: 0.04 });
      const headGeo = new THREE.CylinderGeometry(0.055, 0.055, 0.28, 6);
      const headMat = new THREE.MeshStandardMaterial({ color: 0x5c3a21, roughness: 0.86, metalness: 0.04 });
      const stalks = new THREE.InstancedMesh(stalkGeo, stalkMat, cattailTransforms.length);
      const heads = new THREE.InstancedMesh(headGeo, headMat, cattailTransforms.length);
      stalks.userData.noShadowCast = true;
      heads.userData.noShadowCast = true;
      cattailTransforms.forEach(([x, y, z, sc], idx) => {
        const leanX = ((idx % 3) - 1) * 0.08;
        const leanZ = (((idx + 1) % 3) - 1) * 0.08;
        dummy.position.set(x, y + 0.5 * sc, z);
        dummy.rotation.set(leanX, idx * 0.7, leanZ);
        dummy.scale.set(sc, sc, sc);
        dummy.updateMatrix();
        stalks.setMatrixAt(idx, dummy.matrix);

        dummy.position.set(x + leanZ * 0.35, y + 0.84 * sc, z + leanX * 0.35);
        dummy.updateMatrix();
        heads.setMatrixAt(idx, dummy.matrix);
      });
      stalks.instanceMatrix.needsUpdate = true;
      heads.instanceMatrix.needsUpdate = true;
      this.group.add(stalks, heads);
    }

    // Instanced Floating Water Lilies & Lotus Flowers
    if (lilyTransforms.length > 0) {
      const padGeo = new THREE.CylinderGeometry(0.34, 0.34, 0.03, 9);
      const padMat = new THREE.MeshStandardMaterial({ color: 0x16a34a, roughness: 0.86, metalness: 0.04 });
      const pads = new THREE.InstancedMesh(padGeo, padMat, lilyTransforms.length);
      pads.userData.noShadowCast = true;
      const blossomIndices = lilyTransforms.filter((l) => l[4]);
      const blossomGeo = new THREE.DodecahedronGeometry(0.11, 0);
      const blossomMat = new THREE.MeshStandardMaterial({ color: 0xf9a8d4, roughness: 0.86, metalness: 0.04 });
      const blossoms =
        blossomIndices.length > 0
          ? new THREE.InstancedMesh(blossomGeo, blossomMat, blossomIndices.length)
          : null;
      if (blossoms) blossoms.userData.noShadowCast = true;

      let bIdx = 0;
      lilyTransforms.forEach(([x, y, z, sc, hasFlower], idx) => {
        dummy.position.set(x, y, z);
        dummy.rotation.set(0, idx * 1.3, 0);
        dummy.scale.set(sc, 1, sc * 0.9);
        dummy.updateMatrix();
        pads.setMatrixAt(idx, dummy.matrix);
        if (hasFlower && blossoms) {
          dummy.position.set(x, y + 0.06, z);
          dummy.scale.set(sc, sc * 0.75, sc);
          dummy.updateMatrix();
          blossoms.setMatrixAt(bIdx++, dummy.matrix);
        }
      });
      pads.instanceMatrix.needsUpdate = true;
      this.group.add(pads);
      if (blossoms) {
        blossoms.instanceMatrix.needsUpdate = true;
        this.group.add(blossoms);
      }
    }

    // Instanced Riverbank Mossy Boulders & Cobbles
    if (stoneTransforms.length > 0) {
      const stoneGeo = new THREE.DodecahedronGeometry(0.42, 0);
      const stoneMat = new THREE.MeshStandardMaterial({ color: 0x6b7280, roughness: 0.86, metalness: 0.04 });
      const stones = new THREE.InstancedMesh(stoneGeo, stoneMat, stoneTransforms.length);
      stoneTransforms.forEach(([x, y, z, sc, yaw], idx) => {
        dummy.position.set(x, y + 0.12 * sc, z);
        dummy.rotation.set(idx * 0.4, yaw, idx * 0.25);
        dummy.scale.set(sc * 1.35, sc * 0.62, sc * 1.05);
        dummy.updateMatrix();
        stones.setMatrixAt(idx, dummy.matrix);
        const shade = 0.8 + (idx % 4) * 0.09;
        color.setRGB(shade * 0.94, shade * 0.98, shade * 0.9);
        stones.setColorAt(idx, color);
      });
      stones.instanceMatrix.needsUpdate = true;
      if (stones.instanceColor) stones.instanceColor.needsUpdate = true;
      this.group.add(stones);
    }

    // Instanced Lush Riverbank Shrubs
    if (shrubTransforms.length > 0) {
      const shrubGeo = new THREE.DodecahedronGeometry(0.56, 0);
      const shrubMat = new THREE.MeshStandardMaterial({ color: 0x228b4e, roughness: 0.86, metalness: 0.04 });
      const shrubs = new THREE.InstancedMesh(shrubGeo, shrubMat, shrubTransforms.length);
      shrubTransforms.forEach(([x, y, z, sc], idx) => {
        dummy.position.set(x, y + 0.26 * sc, z);
        dummy.rotation.set(0, idx * 1.1, 0);
        dummy.scale.set(sc * 1.25, sc * 0.78, sc);
        dummy.updateMatrix();
        shrubs.setMatrixAt(idx, dummy.matrix);
        const luma = 0.84 + (idx % 5) * 0.07;
        color.setRGB(luma * 0.88, Math.min(1.12, luma * 1.08), luma * 0.84);
        shrubs.setColorAt(idx, color);
      });
      shrubs.instanceMatrix.needsUpdate = true;
      if (shrubs.instanceColor) shrubs.instanceColor.needsUpdate = true;
      this.group.add(shrubs);
    }

    // Instanced Riverside Weeping Willows
    if (willowCoords.length > 0) {
      const trunkGeo = new THREE.CylinderGeometry(0.13, 0.24, 1.8, 7);
      const trunkMat = new THREE.MeshStandardMaterial({ color: 0x5c4033, roughness: 0.86, metalness: 0.04 });
      const canopyGeo = new THREE.IcosahedronGeometry(1.1, 1);
      const canopyMat = new THREE.MeshStandardMaterial({ color: 0x3b9b5c, roughness: 0.86, metalness: 0.04 });

      const trunks = new THREE.InstancedMesh(trunkGeo, trunkMat, willowCoords.length);
      const canopies = new THREE.InstancedMesh(canopyGeo, canopyMat, willowCoords.length * 3);

      willowCoords.forEach(([x, y, z, sc], i) => {
        dummy.position.set(x, y + 0.85 * sc, z);
        dummy.rotation.set(((i % 3) - 1) * 0.08, i * 1.2, (((i + 1) % 3) - 1) * 0.08);
        dummy.scale.set(sc, sc, sc);
        dummy.updateMatrix();
        trunks.setMatrixAt(i, dummy.matrix);

        const puffs: Array<[number, number, number, number, number]> = [
          [0, 2.25, 0, 1.05, 0.92],
          [0.62, 1.78, 0.35, 0.85, 1.15],
          [-0.58, 1.82, -0.32, 0.82, 1.12],
        ];
        puffs.forEach(([ox, oy, oz, rSc, ySc], j) => {
          const idx = i * 3 + j;
          dummy.position.set(x + ox * sc, y + oy * sc, z + oz * sc);
          dummy.rotation.set(0, i + j * 0.9, 0);
          dummy.scale.set(sc * rSc, sc * rSc * ySc, sc * rSc);
          dummy.updateMatrix();
          canopies.setMatrixAt(idx, dummy.matrix);
          const v = 0.88 + ((i + j * 3) % 4) * 0.07;
          color.setRGB(v * 0.9, Math.min(1.12, v * 1.06), v * 0.86);
          canopies.setColorAt(idx, color);
        });
      });
      trunks.instanceMatrix.needsUpdate = true;
      canopies.instanceMatrix.needsUpdate = true;
      if (canopies.instanceColor) canopies.instanceColor.needsUpdate = true;
      this.group.add(trunks, canopies);
    }
  }

  private buildRiverBoatsAndDucks(): void {
    const ranges = computeSafeRiverVesselRanges();

    // 1. Sleek Cyber Water-Taxi Ferry gliding the FULL river length right under all 4 arched bridges
    const ferry = new THREE.Group();
    const hullMat = new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.35 });
    const trimMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.45 });
    const cabinMat = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x0ea5e9,
      emissiveIntensity: 0.75,
      roughness: 0.2,
    });
    this.glowMats.push(cabinMat);
    const hull = new THREE.Mesh(new THREE.BoxGeometry(1.12, 0.24, 2.4), hullMat);
    hull.position.y = 0.12;
    const bow = new THREE.Mesh(new THREE.ConeGeometry(0.6, 0.75, 4), trimMat);
    bow.rotation.x = Math.PI / 2;
    bow.rotation.y = Math.PI / 4;
    bow.scale.set(1.2, 1, 0.35);
    bow.position.set(0, 0.13, 1.48);
    const cabin = new THREE.Mesh(new THREE.BoxGeometry(0.86, 0.32, 1.45), cabinMat);
    cabin.position.set(0, 0.38, -0.1);
    ferry.add(hull, bow, cabin);
    this.group.add(ferry);
    this.riverVessels.push({
      group: ferry,
      offset: 0.0,
      speed: 0.022,
      lateral: ranges.ferry.lateral,
      tMin: ranges.ferry.tMin,
      tMax: ranges.ferry.tMax,
    });

    // 1b. Sleek Cyber River Cruiser running the FULL river in the opposite lane
    const cruiser = new THREE.Group();
    const cruiserHullMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.35, metalness: 0.3 });
    const cruiserTrimMat = new THREE.MeshStandardMaterial({
      color: 0xf59e0b,
      emissive: 0xd97706,
      emissiveIntensity: 0.65,
      roughness: 0.25,
    });
    this.glowMats.push(cruiserTrimMat);
    const cHull = new THREE.Mesh(new THREE.BoxGeometry(0.95, 0.22, 2.15), cruiserHullMat);
    cHull.position.y = 0.11;
    const cDeck = new THREE.Mesh(new THREE.BoxGeometry(0.74, 0.22, 1.15), cruiserTrimMat);
    cDeck.position.set(0, 0.32, -0.15);
    cruiser.add(cHull, cDeck);
    this.group.add(cruiser);
    this.riverVessels.push({
      group: cruiser,
      offset: 0.48,
      speed: 0.025,
      lateral: ranges.cruiser.lateral,
      tMin: ranges.cruiser.tMin,
      tMax: ranges.cruiser.tMax,
    });

    // 2. Classic White Sailboat cruising the broad open South-West valley reach (strictly downstream of Zoo South Bridge)
    const sailBoat = new THREE.Group();
    const boatHull = new THREE.Mesh(
      new THREE.BoxGeometry(0.85, 0.26, 1.85),
      new THREE.MeshStandardMaterial({ color: 0x92400e, roughness: 0.65 }),
    );
    boatHull.position.y = 0.12;
    const mast = new THREE.Mesh(
      new THREE.CylinderGeometry(0.04, 0.04, 1.75, 6),
      new THREE.MeshStandardMaterial({ color: 0xfef3c7, roughness: 0.86, metalness: 0.04 }),
    );
    mast.position.y = 1.0;
    const sail = new THREE.Mesh(
      new THREE.ConeGeometry(0.65, 1.35, 3),
      new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.86, metalness: 0.04 }),
    );
    sail.scale.set(0.25, 1, 1);
    sail.position.set(0, 1.05, 0.2);
    sailBoat.add(boatHull, mast, sail);
    this.group.add(sailBoat);
    this.riverVessels.push({
      group: sailBoat,
      offset: 0.35,
      speed: 0.055,
      lateral: ranges.sailboat.lateral,
      tMin: ranges.sailboat.tMin,
      tMax: ranges.sailboat.tMax,
    });

    // 3. Compact River Kayak gliding past the Riverside Fishing Pier (strictly between South Park & Riverside Bridges)
    const kayak = new THREE.Group();
    const kayakMat = new THREE.MeshStandardMaterial({ color: 0xf97316, roughness: 0.4 });
    const kBody = new THREE.Mesh(new THREE.CylinderGeometry(0.24, 0.24, 1.45, 7), kayakMat);
    kBody.rotation.x = Math.PI / 2;
    kBody.scale.set(1.2, 1, 0.55);
    kBody.position.y = 0.08;
    const cockpit = new THREE.Mesh(
      new THREE.BoxGeometry(0.32, 0.14, 0.52),
      new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.86, metalness: 0.04 }),
    );
    cockpit.position.y = 0.15;
    kayak.add(kBody, cockpit);
    this.group.add(kayak);
    this.riverVessels.push({
      group: kayak,
      offset: 0.25,
      speed: 0.028,
      lateral: ranges.kayak.lateral,
      tMin: ranges.kayak.tMin,
      tMax: ranges.kayak.tMax,
    });

    // 4. Pair of cute yellow river ducks paddling gently along the calm lower curve
    const duckYellow = new THREE.MeshStandardMaterial({ color: 0xfacc15, roughness: 0.86, metalness: 0.04 });
    const duckBeak = new THREE.MeshStandardMaterial({ color: 0xf97316, roughness: 0.86, metalness: 0.04 });
    for (let d = 0; d < 2; d++) {
      const duck = new THREE.Group();
      const body = new THREE.Mesh(new THREE.SphereGeometry(0.22, 8, 6), duckYellow);
      body.scale.set(0.9, 0.72, 1.25);
      body.position.y = 0.1;
      const head = new THREE.Mesh(new THREE.SphereGeometry(0.14, 8, 6), duckYellow);
      head.position.set(0, 0.28, 0.2);
      const beak = new THREE.Mesh(new THREE.ConeGeometry(0.06, 0.14, 5), duckBeak);
      beak.rotation.x = Math.PI / 2;
      beak.position.set(0, 0.26, 0.34);
      duck.add(body, head, beak);
      this.group.add(duck);
      this.riverVessels.push({
        group: duck,
        offset: 0.15 + d * 0.14,
        speed: 0.05,
        lateral: d === 0 ? -1.1 : -0.45,
        tMin: ranges.ducks.tMin,
        tMax: ranges.ducks.tMax,
      });
    }

    // 5. Tributary Ducks paddling along the SE Valley Tributary & NW Alpine Feeder into the confluences
    const tribCurves = getTributaryCurves();
    for (const [tribId, lat, tMin, tMax, off] of [
      ['se-valley-tributary', -0.4, 0.32, 0.96, 0.1],
      ['se-valley-tributary', 0.35, 0.36, 0.94, 0.42],
      ['nw-alpine-feeder', 0.2, 0.35, 0.95, 0.7],
    ] as Array<[string, number, number, number, number]>) {
      const tc = tribCurves.get(tribId);
      if (!tc) continue;
      const duck = new THREE.Group();
      const body = new THREE.Mesh(new THREE.SphereGeometry(0.2, 8, 6), duckYellow);
      body.scale.set(0.9, 0.72, 1.25);
      body.position.y = 0.09;
      const head = new THREE.Mesh(new THREE.SphereGeometry(0.13, 8, 6), duckYellow);
      head.position.set(0, 0.25, 0.18);
      const beak = new THREE.Mesh(new THREE.ConeGeometry(0.055, 0.13, 5), duckBeak);
      beak.rotation.x = Math.PI / 2;
      beak.position.set(0, 0.24, 0.31);
      duck.add(body, head, beak);
      this.group.add(duck);
      this.riverVessels.push({
        group: duck,
        offset: off,
        speed: 0.045,
        lateral: lat,
        tMin,
        tMax,
        curve: tc,
        isTributary: true,
      });
    }
  }

  private buildRiverWildlife(): void {
    if (!this.riverCurve) return;

    // 1. Schools of River Fish visible swimming beneath the translucent water surface (wagging tails!)
    const fishColors = [0xf59e0b, 0x38bdf8, 0xfb7185, 0x34d399, 0xe2e8f0];
    const fishBodyGeo = new THREE.SphereGeometry(0.14, 7, 5);
    const fishTailGeo = new THREE.ConeGeometry(0.11, 0.22, 3);
    fishTailGeo.rotateX(-Math.PI / 2);

    // 4 scenic schools spread along the East River, Pier cove, Zoo bend & SW Valley
    const schoolCenters: Array<{ baseT: number; span: number; count: number }> = [
      { baseT: 0.31, span: 0.05, count: 5 }, // North-East & Pier reach
      { baseT: 0.49, span: 0.06, count: 5 }, // SE Riverbend
      { baseT: 0.64, span: 0.06, count: 5 }, // Zoo South reach
      { baseT: 0.80, span: 0.07, count: 5 }, // SW Valley reach
    ];

    let fishIdx = 0;
    for (const sc of schoolCenters) {
      for (let i = 0; i < sc.count; i++) {
        const fish = new THREE.Group();
        const mat = new THREE.MeshStandardMaterial({ color: fishColors[fishIdx % fishColors.length], roughness: 0.86, metalness: 0.04 });
        const body = new THREE.Mesh(fishBodyGeo, mat);
        body.scale.set(0.55, 0.72, 1.85);
        const tailPivot = new THREE.Group();
        tailPivot.position.set(0, 0, -0.24);
        const tail = new THREE.Mesh(fishTailGeo, mat);
        tail.scale.set(0.35, 1.0, 1.0);
        tail.position.z = -0.08;
        tailPivot.add(tail);
        fish.add(body, tailPivot);

        const scale = 0.85 + (fishIdx % 4) * 0.16;
        fish.scale.setScalar(scale);
        this.group.add(fish);

        this.riverFish.push({
          group: fish,
          tail: tailPivot,
          baseT: sc.baseT + ((i - 2) * 0.008),
          tSpan: sc.span,
          lateral: ((i % 3) - 1) * 0.95 + (i % 2 === 0 ? 0.25 : -0.25),
          depthOffset: 0.22 + (fishIdx % 3) * 0.12,
          speed: 0.16 + (fishIdx % 4) * 0.035,
          phase: fishIdx * 1.35,
        });
        fishIdx++;
      }
    }

    // 1b. Tributary Fish Schools swimming up & down all 3 feeding streams toward their confluences
    const tribCurves = getTributaryCurves();
    for (const spec of TRIBUTARY_SPECS) {
      const tc = tribCurves.get(spec.id);
      if (!tc) continue;
      for (let i = 0; i < 4; i++) {
        const fish = new THREE.Group();
        const mat = new THREE.MeshStandardMaterial({ color: fishColors[fishIdx % fishColors.length], roughness: 0.86, metalness: 0.04 });
        const body = new THREE.Mesh(fishBodyGeo, mat);
        body.scale.set(0.55, 0.72, 1.85);
        const tailPivot = new THREE.Group();
        tailPivot.position.set(0, 0, -0.24);
        const tail = new THREE.Mesh(fishTailGeo, mat);
        tail.scale.set(0.35, 1.0, 1.0);
        tail.position.z = -0.08;
        tailPivot.add(tail);
        fish.add(body, tailPivot);
        fish.scale.setScalar(0.8 + (fishIdx % 3) * 0.14);
        this.group.add(fish);

        this.riverFish.push({
          group: fish,
          tail: tailPivot,
          baseT: 0.56 + (i - 1.5) * 0.09,
          tSpan: 0.24,
          lateral: ((i % 2) === 0 ? -0.35 : 0.35),
          depthOffset: 0.2 + (fishIdx % 2) * 0.08,
          speed: 0.18 + (fishIdx % 3) * 0.04,
          phase: fishIdx * 1.1,
          curve: tc,
          isTributary: true,
        });
        fishIdx++;
      }
    }

    // 2. River Crocodiles (2 stealthily gliding half-submerged along the river + 1 basking on a shallow bank!)
    const crocBodyMat = new THREE.MeshStandardMaterial({ color: 0x365314, roughness: 0.8 });
    const crocRidgeMat = new THREE.MeshStandardMaterial({ color: 0x1a2e05, roughness: 0.85 });
    const crocEyeMat = new THREE.MeshStandardMaterial({
      color: 0xfacc15,
      emissive: 0xeab308,
      emissiveIntensity: 0.45,
    });

    const createCrocMesh = (): { group: THREE.Group; tail: THREE.Group } => {
      const g = new THREE.Group();
      // Torso
      const torso = new THREE.Mesh(new THREE.BoxGeometry(0.52, 0.24, 1.25), crocBodyMat);
      torso.position.set(0, 0.04, 0);
      g.add(torso);

      // Scaly dorsal ridge scutes along back
      for (let r = 0; r < 4; r++) {
        const scute = new THREE.Mesh(new THREE.ConeGeometry(0.08, 0.12, 4), crocRidgeMat);
        scute.position.set(0, 0.19, -0.42 + r * 0.28);
        g.add(scute);
      }

      // Elongated snout & head
      const head = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.2, 0.48), crocBodyMat);
      head.position.set(0, 0.08, 0.78);
      const snout = new THREE.Mesh(new THREE.BoxGeometry(0.28, 0.14, 0.62), crocBodyMat);
      snout.position.set(0, 0.05, 1.24);
      g.add(head, snout);

      // Raised golden-amber crocodile eyes peering above the waterline
      for (const ex of [-0.14, 0.14]) {
        const eye = new THREE.Mesh(new THREE.SphereGeometry(0.055, 6, 5), crocEyeMat);
        eye.position.set(ex, 0.2, 0.82);
        g.add(eye);
      }

      // 4 splayed legs
      for (const [lx, lz] of [[-0.32, 0.35], [0.32, 0.35], [-0.32, -0.38], [0.32, -0.38]] as Array<[number, number]>) {
        const leg = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.12, 0.18), crocBodyMat);
        leg.position.set(lx, -0.02, lz);
        g.add(leg);
      }

      // Animated segmented tail
      const tailPivot = new THREE.Group();
      tailPivot.position.set(0, 0.04, -0.62);
      const tailSeg1 = new THREE.Mesh(new THREE.BoxGeometry(0.36, 0.18, 0.65), crocBodyMat);
      tailSeg1.position.z = -0.32;
      const tailSeg2 = new THREE.Mesh(new THREE.ConeGeometry(0.16, 0.72, 4), crocRidgeMat);
      tailSeg2.rotation.x = -Math.PI / 2;
      tailSeg2.position.z = -0.95;
      tailPivot.add(tailSeg1, tailSeg2);
      g.add(tailPivot);

      return { group: g, tail: tailPivot };
    };

    // Croc 1: Stealthily swimming along the East River & SE Riverbend
    const croc1 = createCrocMesh();
    this.group.add(croc1.group);
    this.riverCrocs.push({
      group: croc1.group,
      tail: croc1.tail,
      basking: false,
      tMin: 0.36,
      tMax: 0.62,
      lateral: 1.35,
      speed: 0.022,
      phase: 0.2,
    });

    // Croc 2: Stealthily gliding along the broad South-West Valley river past the Zoo
    const croc2 = createCrocMesh();
    this.group.add(croc2.group);
    this.riverCrocs.push({
      group: croc2.group,
      tail: croc2.tail,
      basking: false,
      tMin: 0.68,
      tMax: 0.87,
      lateral: -1.45,
      speed: 0.018,
      phase: 2.1,
    });

    // Croc 3: Basking lazily on the shallow stepped sandbar near the Zoo riverbend
    const croc3 = createCrocMesh();
    const baskT = 0.59;
    const baskSample = getRiverProfileSamples(220)[Math.round(baskT * 220)];
    if (baskSample) {
      const baskLat = baskSample.rightWaterHalf + 0.35;
      const bx = baskSample.x + baskSample.nx * baskLat;
      const bz = baskSample.z + baskSample.nz * baskLat;
      const by = riverCrossSectionElevation(baskSample, baskLat) ?? WATER_SURFACE_Y + 0.15;
      croc3.group.position.set(bx, by + 0.12, bz);
      croc3.group.rotation.y = Math.atan2(-baskSample.nx, -baskSample.nz) + 0.35;
      this.group.add(croc3.group);
      this.riverCrocs.push({
        group: croc3.group,
        tail: croc3.tail,
        basking: true,
        tMin: baskT,
        tMax: baskT,
        lateral: baskLat,
        speed: 0,
        phase: 0.8,
      });
    }

    // Croc 4: Cruising along the South-East Valley Tributary right down into the SE Riverbend confluence!
    const seTribCurve = tribCurves.get('se-valley-tributary');
    if (seTribCurve) {
      const croc4 = createCrocMesh();
      this.group.add(croc4.group);
      this.riverCrocs.push({
        group: croc4.group,
        tail: croc4.tail,
        basking: false,
        tMin: 0.38,
        tMax: 0.96,
        lateral: 0.25,
        speed: 0.026,
        phase: 1.4,
        curve: seTribCurve,
        isTributary: true,
      });
    }
  }

  private buildGrandCentralPark(): void {
    const park = new THREE.Group();
    park.position.set(CENTRAL_PARK_POS.x, 0, CENTRAL_PARK_POS.z);

    // Lush manicured park lawn pad + stone walkways (deepened for natural night harmony)
    const lawnMat = new THREE.MeshStandardMaterial({ color: 0x2f7543, roughness: 0.86, metalness: 0.04 });
    const pathMat = new THREE.MeshStandardMaterial({ color: 0xcbd5e1, roughness: 0.86, metalness: 0.04 });
    const pad = new THREE.Mesh(new THREE.BoxGeometry(20, 0.08, 10.5), lawnMat);
    pad.position.y = 0.02;
    park.add(pad);

    const crossNS = new THREE.Mesh(new THREE.BoxGeometry(2.0, 0.09, 15.2), pathMat);
    crossNS.position.set(0, 0.032, 1.3);
    const crossEW = new THREE.Mesh(new THREE.BoxGeometry(20.1, 0.09, 1.8), pathMat);
    crossEW.position.y = 0.042;
    park.add(crossNS, crossEW);

    // Central Park Gazebo
    const stoneMat = new THREE.MeshStandardMaterial({ color: 0xe2e8f0, roughness: 0.86, metalness: 0.04 });
    const roofMat = new THREE.MeshStandardMaterial({ color: 0x0f766e, roughness: 0.86, metalness: 0.04 });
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

    // Organic asymmetric garden flowerbeds & mixed bloom clusters across the 4 park quadrants
    const flowerColors = [0xf43f5e, 0xfacc15, 0xa855f7, 0xfb923c, 0x38bdf8, 0xf472b6];
    const soilBedMat = new THREE.MeshStandardMaterial({ color: 0x5c4033, roughness: 0.86, metalness: 0.04 });
    const leafShrubMat = new THREE.MeshStandardMaterial({ color: 0x15803d, roughness: 0.86, metalness: 0.04 });
    const quadSpecs: Array<[number, number, number, number, number]> = [
      [-5.8, -2.9, 1.9, 1.15, 0.25],
      [5.2, -2.6, 1.65, 1.05, -0.4],
      [-5.1, 2.7, 1.75, 1.2, -0.2],
      [5.9, 3.0, 2.0, 1.1, 0.35],
    ];
    quadSpecs.forEach(([qx, qz, rx, rz, yaw], i) => {
      const bed = new THREE.Mesh(new THREE.CylinderGeometry(1.0, 1.08, 0.14, 11), soilBedMat);
      bed.scale.set(rx, 1, rz);
      bed.rotation.y = yaw;
      bed.position.set(qx, 0.09, qz);
      park.add(bed);

      for (let b = 0; b < 6; b++) {
        const ang = (b * Math.PI * 2) / 6 + i * 0.7;
        const dist = b === 0 ? 0.15 : 0.55 + ((b + i) % 3) * 0.16;
        const bx = qx + Math.cos(ang) * rx * dist;
        const bz = qz + Math.sin(ang) * rz * dist;
        const sc = 0.24 + ((b * 3 + i) % 4) * 0.06;
        const mat =
          b % 3 === 0
            ? leafShrubMat
            : new THREE.MeshStandardMaterial({ color: flowerColors[(i * 2 + b) % flowerColors.length], roughness: 0.86, metalness: 0.04 });
        const bush = new THREE.Mesh(new THREE.DodecahedronGeometry(sc, 0), mat);
        bush.position.set(bx, 0.18 + sc * 0.45, bz);
        bush.rotation.set(b * 0.4, ang, 0);
        park.add(bush);
      }
    });

    this.group.add(park);
  }

  private buildCityZoo(): void {
    const zoo = new THREE.Group();
    zoo.position.set(ZOO_POS.x, 0, ZOO_POS.z);

    // Main Zoo ground & central promenade (deepened for natural night harmony)
    const groundMat = new THREE.MeshStandardMaterial({ color: 0x326e3f, roughness: 0.86, metalness: 0.04 });
    const pathMat = new THREE.MeshStandardMaterial({ color: 0xd6d3d1, roughness: 0.86, metalness: 0.04 });
    const fenceMat = new THREE.MeshStandardMaterial({ color: 0x78350f, roughness: 0.86, metalness: 0.04 });

    const floor = new THREE.Mesh(new THREE.BoxGeometry(28, 0.08, 17), groundMat);
    floor.position.y = 0.02;
    zoo.add(floor);

    const centralWalk = new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.09, 17.2), pathMat);
    centralWalk.position.y = 0.03;
    const crossWalk = new THREE.Mesh(new THREE.BoxGeometry(27.5, 0.09, 2.2), pathMat);
    crossWalk.position.y = 0.034;
    zoo.add(centralWalk, crossWalk);

    // Perimeter wooden fence posts & rails (grounded vertical posts so rails never float)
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

      const postCount = Math.max(2, Math.round(len / 2.2) + 1);
      for (let i = 0; i < postCount; i++) {
        const offset = -len * 0.5 + (i / (postCount - 1)) * len;
        const post = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.84, 0.14), fenceMat);
        post.position.set(horizontal ? x + offset : x, 0.42, horizontal ? z : z + offset);
        zoo.add(post);
      }
    };
    addFence(-7.5, -8.4, 12.5, true);
    addFence(7.5, -8.4, 12.5, true);
    // Split south fence for clean South Zoo Gate leading to Zoo South Bridge
    addFence(-7.5, 8.4, 12.5, true);
    addFence(7.5, 8.4, 12.5, true);
    addFence(-13.9, 0, 17, false);
    addFence(13.9, 0, 17, false);

    // Grand Ecology Bio-Dome Entrance Archway (at z = -8.4 -> world z = 25.1)
    const archMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.42, metalness: 0.55 });
    const pillarL = new THREE.Mesh(new THREE.BoxGeometry(0.5, 3.2, 0.5), archMat);
    pillarL.position.set(-2.1, 1.6, -8.4);
    const pillarR = pillarL.clone();
    pillarR.position.x = 2.1;
    zoo.add(pillarL, pillarR);

    // Compact Neo-Civic geodesic conservatory dome centered in the crossroads plaza (clear of all 4 open-air habitats)
    const domeGlassMat = new THREE.MeshStandardMaterial({
      color: 0xa7f3d0,
      transparent: true,
      opacity: 0.18,
      roughness: 0.12,
      metalness: 0.25,
      depthWrite: false,
    });
    const domeFrameMat = new THREE.MeshStandardMaterial({
      color: 0x334155,
      transparent: true,
      opacity: 0.42,
      roughness: 0.35,
      metalness: 0.6,
      wireframe: true,
    });
    const bioDome = new THREE.Mesh(
      new THREE.SphereGeometry(3.3, 14, 8, 0, Math.PI * 2, 0, Math.PI * 0.48),
      domeGlassMat,
    );
    bioDome.position.set(0, 0.14, 0);
    bioDome.userData.noShadowCast = true;
    const bioDomeFrame = new THREE.Mesh(
      new THREE.SphereGeometry(3.34, 12, 6, 0, Math.PI * 2, 0, Math.PI * 0.48),
      domeFrameMat,
    );
    bioDomeFrame.position.set(0, 0.14, 0);
    bioDomeFrame.userData.noShadowCast = true;
    const domeCurb = new THREE.Mesh(new THREE.TorusGeometry(3.32, 0.14, 6, 24), archMat);
    domeCurb.rotation.x = Math.PI / 2;
    domeCurb.position.set(0, 0.14, 0);
    zoo.add(bioDome, bioDomeFrame, domeCurb);

    const bannerTex = makeBannerTexture('ECOLOGY BIO-DOME', 'SANCTUARY · HABITATS', '#0F172A', '#10B981');
    this.textures.push(bannerTex);
    const bannerMat = new THREE.MeshStandardMaterial({
      map: bannerTex,
      emissive: 0x10b981,
      emissiveMap: bannerTex,
      emissiveIntensity: 0.45,
      roughness: 0.35,
    });
    this.glowMats.push(bannerMat);
    const zooHit: RaycastHit = {
      type: 'zoo',
      id: 'city-zoo',
      label: 'Ecology Bio-Dome · Sanctuary',
      subtitle: 'Click to focus Solarpunk Wildlife Habitats',
    };
    const banner = new THREE.Mesh(
      new THREE.BoxGeometry(4.8, 1.1, 0.2),
      createFramedSignMaterials(bannerMat, archMat),
    );
    banner.position.set(0, 3.3, -8.4);
    banner.userData.hit = zooHit;
    zoo.add(banner);

    // Habitat 1 (NW): Giraffe Savanna (organic overlapping dry-earth savanna patches instead of a sharp box)
    const savannaMat = new THREE.MeshStandardMaterial({ color: 0xc2a866, roughness: 0.86, metalness: 0.04 });
    for (const [sx, sz, rx, rz, yaw] of [
      [-7.8, -4.5, 5.0, 3.0, 0.12],
      [-5.4, -3.6, 3.1, 2.2, -0.22],
      [-10.2, -5.2, 2.9, 2.4, 0.35],
    ] as Array<[number, number, number, number, number]>) {
      const patch = new THREE.Mesh(new THREE.CylinderGeometry(1.0, 1.04, 0.08, 12), savannaMat);
      patch.scale.set(rx, 1, rz);
      patch.rotation.y = yaw;
      patch.position.set(sx, 0.04, sz);
      zoo.add(patch);
    }
    this.addGiraffe(zoo, -9.2, -4.5, 0);
    this.addGiraffe(zoo, -5.8, -3.8, 1.8);
    this.addGiraffe(zoo, -10.4, -2.9, 3.2);
    this.addGiraffe(zoo, -7.2, -5.6, 4.7);

    // Habitat 2 (NE): Elephant Meadow (organic overlapping meadow patches)
    const meadowMat = new THREE.MeshStandardMaterial({ color: 0x65a30d, roughness: 0.86, metalness: 0.04 });
    for (const [mx, mz, rx, rz, yaw] of [
      [7.6, -4.4, 4.8, 2.9, -0.15],
      [9.8, -5.1, 3.0, 2.2, 0.28],
      [5.5, -3.5, 2.8, 2.1, -0.3],
    ] as Array<[number, number, number, number, number]>) {
      const patch = new THREE.Mesh(new THREE.CylinderGeometry(1.0, 1.04, 0.08, 12), meadowMat);
      patch.scale.set(rx, 1, rz);
      patch.rotation.y = yaw;
      patch.position.set(mx, 0.04, mz);
      zoo.add(patch);
    }
    this.addElephant(zoo, 6.0, -4.2, 0.6);
    this.addElephant(zoo, 9.4, -4.8, 2.4);
    this.addElephant(zoo, 7.6, -2.6, 4.1);

    // Habitat 3 (SW): Panda Bamboo Grove
    this.addPanda(zoo, -8.5, 4.4, 0.2);
    this.addPanda(zoo, -5.8, 5.1, 1.9);
    this.addPanda(zoo, -10.0, 5.6, 3.5);
    this.addPanda(zoo, -7.1, 3.2, 5.0);
    const bambooMat = new THREE.MeshStandardMaterial({ color: 0x22c55e, roughness: 0.86, metalness: 0.04 });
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
      new THREE.MeshStandardMaterial({ color: 0x9ca3af, roughness: 0.86, metalness: 0.04 }),
    );
    rock.scale.set(1.4, 0.75, 1.1);
    rock.position.set(10.5, 0.55, 4.6);
    zoo.add(rock);
    this.addLion(zoo, 10.5, 4.6, 1.0);
    this.addLion(zoo, 9.2, 3.4, 2.9);
    this.addLion(zoo, 11.4, 5.6, 4.6);

    // Habitat-authentic Zoo Trees (asymmetric, organic placement & varied silhouettes — zero mirror symmetry!)
    const zooTrunkMat = new THREE.MeshStandardMaterial({ color: 0x6b4423, roughness: 0.86, metalness: 0.04 });
    const acaciaShades = [0x65a30d, 0x84cc16, 0x4d7c0f].map((c) => new THREE.MeshStandardMaterial({ color: c, roughness: 0.86, metalness: 0.04 }));
    const shadeLeafMats = [0x228b4e, 0x15803d, 0x2e7d32, 0x3f8f4f].map((c) => new THREE.MeshStandardMaterial({ color: c, roughness: 0.86, metalness: 0.04 }));
    const palmLeafMat = new THREE.MeshStandardMaterial({ color: 0x16a34a, roughness: 0.86, metalness: 0.04 });

    // 1. Irregular Flat-Topped African Acacias in Giraffe Savanna (NW)
    const acaciaSpecs: Array<[number, number, number, number, number]> = [
      [-12.1, -6.9, 2.9, 0.11, 1.12],
      [-5.1, -6.3, 2.3, -0.09, 0.92],
      [-11.4, -2.6, 2.6, 0.06, 1.0],
      [-3.7, -3.1, 2.0, -0.05, 0.82],
    ];
    acaciaSpecs.forEach(([ax, az, h, lean, sc], idx) => {
      const mat = acaciaShades[idx % acaciaShades.length];
      const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.1 * sc, 0.17 * sc, h, 6), zooTrunkMat);
      trunk.position.set(ax, h * 0.5, az);
      trunk.rotation.set(((idx % 3) - 1) * 0.06, idx * 0.9, lean);
      const crown = new THREE.Mesh(new THREE.CylinderGeometry(1.32 * sc, 0.82 * sc, 0.38 * sc, 8), mat);
      crown.position.set(ax + lean * 1.1, h + 0.14, az);
      const crownTop = new THREE.Mesh(new THREE.CylinderGeometry(0.9 * sc, 1.18 * sc, 0.26 * sc, 7), mat);
      crownTop.position.set(ax + lean * 1.3 + (idx % 2 === 0 ? 0.3 : -0.25), h + 0.38, az + (idx % 2 === 0 ? -0.18 : 0.22));
      zoo.add(trunk, crown, crownTop);
    });

    // 2. Asymmetric Broadleaf Shade Trees across Elephant Meadow (NE), Panda Grove (SW) & Promenade Edges
    const shadeSpecs: Array<[number, number, number, number]> = [
      [12.3, -6.8, 1.24, 0.07],
      [8.6, -7.1, 0.88, -0.05],
      [4.7, -6.1, 1.06, 0.04],
      [11.7, -2.1, 0.96, -0.08],
      [3.1, -2.6, 0.82, 0.05],
      [-4.6, 7.0, 1.18, -0.06],
      [-8.9, 6.9, 0.9, 0.08],
      [-12.4, 5.9, 1.14, -0.04],
      [-12.1, 2.2, 0.86, 0.06],
      [-2.9, 2.5, 0.94, -0.07],
    ];
    shadeSpecs.forEach(([tx, tz, sc, lean], idx) => {
      const leafMat = shadeLeafMats[idx % shadeLeafMats.length];
      const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.11 * sc, 0.19 * sc, 1.45 * sc, 7), zooTrunkMat);
      trunk.position.set(tx, 0.72 * sc, tz);
      trunk.rotation.set(((idx % 3) - 1) * 0.05, idx * 1.3, lean);
      const c1 = new THREE.Mesh(new THREE.IcosahedronGeometry(0.92 * sc, 1), leafMat);
      c1.position.set(tx, 1.88 * sc, tz);
      c1.rotation.set(idx * 0.5, idx * 1.1, 0);
      const c2 = new THREE.Mesh(new THREE.IcosahedronGeometry(0.68 * sc, 1), shadeLeafMats[(idx + 1) % shadeLeafMats.length]);
      c2.position.set(
        tx + (idx % 2 === 0 ? 0.46 : -0.42) * sc,
        1.62 * sc,
        tz + (idx % 3 === 0 ? 0.3 : -0.24) * sc,
      );
      zoo.add(trunk, c1, c2);
    });

    // 3. Organic Leaning Tropical Palms around Flamingo Lagoon (SE) — varied heights, lean & frond count
    const palmSpecs: Array<[number, number, number, number, number]> = [
      [2.6, 6.7, 2.8, -0.14, 6],
      [7.7, 7.1, 2.2, 0.11, 5],
      [2.9, 2.2, 2.5, -0.08, 5],
      [8.6, 2.3, 3.0, 0.13, 6],
    ];
    palmSpecs.forEach(([px, pz, h, lean, fronds], idx) => {
      const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.15, h, 6), zooTrunkMat);
      trunk.position.set(px, h * 0.5, pz);
      trunk.rotation.set((idx % 2 === 0 ? 0.06 : -0.07), idx * 0.8, lean);
      zoo.add(trunk);
      const topX = px - Math.sin(lean) * h * 0.48;
      for (let f = 0; f < fronds; f++) {
        const ang = (f * Math.PI * 2) / fronds + idx * 0.45;
        const fLen = 1.05 + ((f + idx) % 3) * 0.18;
        const frond = new THREE.Mesh(new THREE.BoxGeometry(0.26, 0.08, fLen), palmLeafMat);
        frond.position.set(topX + Math.sin(ang) * (fLen * 0.45), h + 0.06, pz + Math.cos(ang) * (fLen * 0.45));
        frond.rotation.y = ang;
        frond.rotation.x = 0.24 + ((f % 2) * 0.1);
        zoo.add(frond);
      }
    });

    this.group.add(zoo);
  }

  private addGiraffe(parent: THREE.Group, lx: number, lz: number, phase: number): void {
    const g = new THREE.Group();
    g.position.set(lx, 0.08, lz);
    const coat = new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.86, metalness: 0.04 });
    const spot = new THREE.MeshStandardMaterial({ color: 0x78350f, roughness: 0.86, metalness: 0.04 });
    const body = new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.55, 1.15), coat);
    body.position.y = 1.15;
    g.add(body);
    // Distinct dark brown giraffe spot patches along body flanks
    for (const [sx, sy, sz, sw, sh, sd] of [
      [-0.36, 1.22, -0.22, 0.03, 0.22, 0.24],
      [-0.36, 1.08, 0.24, 0.03, 0.20, 0.22],
      [0.36, 1.24, 0.14, 0.03, 0.22, 0.24],
      [0.36, 1.08, -0.26, 0.03, 0.20, 0.22],
      [0, 1.43, -0.1, 0.28, 0.03, 0.28],
    ] as Array<[number, number, number, number, number, number]>) {
      const patch = new THREE.Mesh(new THREE.BoxGeometry(sw, sh, sd), spot);
      patch.position.set(sx, sy, sz);
      g.add(patch);
    }
    for (const [ox, oz] of [[-0.22, -0.4], [0.22, -0.4], [-0.22, 0.4], [0.22, 0.4]]) {
      const leg = new THREE.Mesh(new THREE.BoxGeometry(0.14, 1.05, 0.14), coat);
      leg.position.set(ox, 0.52, oz);
      g.add(leg);
    }
    const neckPivot = new THREE.Group();
    neckPivot.position.set(0, 1.35, 0.45);
    const neck = new THREE.Mesh(new THREE.BoxGeometry(0.22, 1.45, 0.24), coat);
    neck.position.y = 0.7;
    for (const [nx, ny, nz] of [[-0.12, 0.42, 0.02], [0.12, 0.78, -0.02], [-0.12, 1.08, 0.02]] as Array<[number, number, number]>) {
      const nSpot = new THREE.Mesh(new THREE.BoxGeometry(0.03, 0.18, 0.14), spot);
      nSpot.position.set(nx, ny, nz);
      neckPivot.add(nSpot);
    }
    const head = new THREE.Mesh(new THREE.BoxGeometry(0.26, 0.24, 0.44), coat);
    head.position.set(0, 1.45, 0.12);
    for (const hx of [-0.07, 0.07]) {
      const horn = new THREE.Mesh(new THREE.BoxGeometry(0.04, 0.14, 0.04), spot);
      horn.position.set(hx, 1.62, 0.04);
      neckPivot.add(horn);
    }
    neckPivot.add(neck, head);
    g.add(neckPivot);
    parent.add(g);
    this.animals.push({ group: g, kind: 'giraffe', baseX: lx, baseZ: lz, phase, neckOrHead: neckPivot });
  }

  private addElephant(parent: THREE.Group, lx: number, lz: number, phase: number): void {
    const g = new THREE.Group();
    g.position.set(lx, 0.08, lz);
    const mat = new THREE.MeshStandardMaterial({ color: 0x64748b, roughness: 0.86, metalness: 0.04 });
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
    const white = new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.86, metalness: 0.04 });
    const black = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.86, metalness: 0.04 });
    const body = new THREE.Mesh(new THREE.BoxGeometry(0.62, 0.52, 0.8), white);
    body.position.y = 0.50;
    for (const [ox, oz] of [[-0.20, -0.26], [0.20, -0.26], [-0.20, 0.26], [0.20, 0.26]]) {
      const leg = new THREE.Mesh(new THREE.BoxGeometry(0.17, 0.30, 0.17), black);
      leg.position.set(ox, 0.15, oz);
      g.add(leg);
    }
    const head = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.42, 0.44), white);
    head.position.set(0, 0.82, 0.42);
    const earL = new THREE.Mesh(new THREE.SphereGeometry(0.1, 6, 6), black);
    earL.position.set(-0.18, 1.04, 0.4);
    const earR = earL.clone();
    earR.position.x = 0.18;
    const band = new THREE.Mesh(new THREE.BoxGeometry(0.65, 0.22, 0.28), black);
    band.position.set(0, 0.54, 0.15);
    g.add(body, head, earL, earR, band);
    parent.add(g);
    this.animals.push({ group: g, kind: 'panda', baseX: lx, baseZ: lz, phase, neckOrHead: head });
  }

  private addFlamingo(parent: THREE.Group, lx: number, lz: number, phase: number): void {
    const g = new THREE.Group();
    g.position.set(lx, 0.1, lz);
    const pink = new THREE.MeshStandardMaterial({ color: 0xf472b6, roughness: 0.86, metalness: 0.04 });
    const beakMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.86, metalness: 0.04 });
    const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.024, 0.024, 0.56, 5), pink);
    leg.position.set(-0.04, 0.28, 0);
    const tuckedLeg = new THREE.Mesh(new THREE.CylinderGeometry(0.022, 0.022, 0.32, 5), pink);
    tuckedLeg.position.set(0.04, 0.40, -0.04);
    tuckedLeg.rotation.x = 0.55;
    const body = new THREE.Mesh(new THREE.SphereGeometry(0.18, 8, 6), pink);
    body.scale.set(0.9, 0.75, 1.35);
    body.position.y = 0.6;
    // Curved S-neck + head + downward-hooked beak
    const neckGroup = new THREE.Group();
    neckGroup.position.set(0, 0.66, 0.14);
    const lowerNeck = new THREE.Mesh(new THREE.CylinderGeometry(0.032, 0.038, 0.24, 5), pink);
    lowerNeck.position.set(0, 0.10, 0.06);
    lowerNeck.rotation.x = 0.42;
    const upperNeck = new THREE.Mesh(new THREE.CylinderGeometry(0.028, 0.032, 0.26, 5), pink);
    upperNeck.position.set(0, 0.30, 0.08);
    upperNeck.rotation.x = -0.22;
    const head = new THREE.Mesh(new THREE.SphereGeometry(0.075, 7, 6), pink);
    head.position.set(0, 0.43, 0.09);
    const beak = new THREE.Mesh(new THREE.ConeGeometry(0.032, 0.13, 5), beakMat);
    beak.position.set(0, 0.39, 0.17);
    beak.rotation.x = Math.PI * 0.72;
    neckGroup.add(lowerNeck, upperNeck, head, beak);
    g.add(leg, tuckedLeg, body, neckGroup);
    parent.add(g);
    this.animals.push({ group: g, kind: 'flamingo', baseX: lx, baseZ: lz, phase, neckOrHead: neckGroup });
  }

  private addLion(parent: THREE.Group, lx: number, lz: number, phase: number): void {
    const g = new THREE.Group();
    g.position.set(lx, 1.05, lz);
    const gold = new THREE.MeshStandardMaterial({ color: 0xd97706, roughness: 0.86, metalness: 0.04 });
    const mane = new THREE.MeshStandardMaterial({ color: 0x78350f, roughness: 0.86, metalness: 0.04 });
    const body = new THREE.Mesh(new THREE.BoxGeometry(0.55, 0.42, 0.95), gold);
    body.position.y = 0.46;
    for (const [ox, oz] of [[-0.18, -0.32], [0.18, -0.32], [-0.18, 0.32], [0.18, 0.32]]) {
      const leg = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.34, 0.14), gold);
      leg.position.set(ox, 0.17, oz);
      g.add(leg);
    }
    const tail = new THREE.Mesh(new THREE.CylinderGeometry(0.025, 0.03, 0.42, 5), gold);
    tail.position.set(0, 0.46, -0.58);
    tail.rotation.x = -0.75;
    const tuft = new THREE.Mesh(new THREE.SphereGeometry(0.06, 6, 5), mane);
    tuft.position.set(0, 0.60, -0.72);
    const head = new THREE.Mesh(new THREE.DodecahedronGeometry(0.32, 0), mane);
    head.position.set(0, 0.66, 0.48);
    g.add(body, head, tail, tuft);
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
    const roofMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.84, metalness: 0.06 });
    const solarMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.2, metalness: 0.7 });
    const planterMat = new THREE.MeshStandardMaterial({ color: 0x64748b, roughness: 0.8 });
    const foliageMat = new THREE.MeshStandardMaterial({ color: 0x15803d, roughness: 0.86, metalness: 0.04 });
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
    const asphaltMat = new THREE.MeshStandardMaterial({ color: 0x1f2937, roughness: 0.86, metalness: 0.04 });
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
    const sign = new THREE.Mesh(
      new THREE.BoxGeometry(4.8, 1.05, 0.18),
      createFramedSignMaterials(signMat, steelMat),
    );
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
      new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.86, metalness: 0.04 }),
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
    const sign = new THREE.Mesh(
      new THREE.BoxGeometry(4.4, 1.0, 0.16),
      createFramedSignMaterials(signMat, postMat),
    );
    sign.position.set(0, 2.85, signZ);
    sign.userData.hit = hit;
    cluster.add(sign);

    const wallShades = [0xe2e8f0, 0xf1f5f9, 0xe7e5e4, 0xdbeafe];
    const roofMat = new THREE.MeshStandardMaterial({ color: roofHex, roughness: 0.88, metalness: 0.03 });
    const chimneyMat = new THREE.MeshStandardMaterial({ color: 0x64748b, roughness: 0.8 });
    const gardenBushMat = new THREE.MeshStandardMaterial({ color: 0x228b4e, roughness: 0.86, metalness: 0.04 });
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
      const seed = (i + 1) * 37 + cx * 3 + cz * 7;
      const jitterX = (Math.sin(seed * 1.7) * 0.24);
      const jitterZ = (Math.cos(seed * 2.3) * 0.22);
      const bodyW = 2.35 + ((i * 7) % 4) * 0.14;
      const bodyH = 1.65 + ((i * 5 + row * 3) % 5) * 0.16;
      const bodyD = 2.05 + ((i * 3) % 3) * 0.14;
      const roofH = 0.95 + ((i * 11) % 4) * 0.14;

      let hx = (col - (cols - 1) / 2) * 4.4 + jitterX;
      // Leave central East-Bank Ave corridor (x = 98) clear inside Riverside Bot Town
      if (id === 'riverside-bot-town') {
        hx += hx < 0 ? -1.1 : 1.1;
      }
      const hz = (row === 0 ? -rowOffset : rowOffset) + jitterZ;
      const h = new THREE.Group();
      h.position.set(hx, 0.06, hz);
      h.rotation.y = Math.sin(seed * 3.1) * 0.06;

      const houseWallMat = new THREE.MeshStandardMaterial({
        color: wallShades[(i + row) % wallShades.length],
        roughness: 0.68,
      });
      const body = new THREE.Mesh(new THREE.BoxGeometry(bodyW, bodyH, bodyD), houseWallMat);
      body.position.y = bodyH * 0.5;
      body.userData.hit = hit;
      const roof = new THREE.Mesh(new THREE.ConeGeometry(Math.max(bodyW, bodyD) * 0.78, roofH, 4), roofMat);
      roof.rotation.y = Math.PI / 4;
      roof.position.y = bodyH + roofH * 0.48;
      roof.userData.hit = hit;
      const win = new THREE.Mesh(new THREE.BoxGeometry(bodyW * 0.42, 0.55, 0.1), winMat);
      const faceDir = row === 0 ? 1 : -1;
      win.position.set(bodyW * 0.18, bodyH * 0.58, faceDir * (bodyD * 0.5 + 0.02));
      const doorMat = new THREE.MeshStandardMaterial({ color: 0x78350f, roughness: 0.72 });
      const door = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.85, 0.08), doorMat);
      door.position.set(-bodyW * 0.24, 0.43, faceDir * (bodyD * 0.5 + 0.02));
      const cornice = new THREE.Mesh(new THREE.BoxGeometry(bodyW + 0.16, 0.1, bodyD + 0.16), chimneyMat);
      cornice.position.y = bodyH + 0.02;
      h.add(body, roof, win, door, cornice);

      // Subtle architectural touches: chimneys & front garden shrubs on select cottages
      if (i % 2 === 0) {
        const chim = new THREE.Mesh(new THREE.BoxGeometry(0.28, 0.7, 0.28), chimneyMat);
        chim.position.set(bodyW * 0.26, bodyH + roofH * 0.55, -0.2);
        h.add(chim);
      }
      if (i % 3 !== 1) {
        const shrub = new THREE.Mesh(new THREE.DodecahedronGeometry(0.32, 0), gardenBushMat);
        shrub.position.set(bodyW * 0.42 * (i % 2 === 0 ? 1 : -1), 0.24, row === 0 ? bodyD * 0.55 : -bodyD * 0.55);
        h.add(shrub);
      }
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

    const soilMat = new THREE.MeshStandardMaterial({ color: 0x6b4423, roughness: 0.86, metalness: 0.04 });
    const wheatMat = new THREE.MeshStandardMaterial({ color: 0xeab308, roughness: 0.86, metalness: 0.04 });
    const cropGreenMat = new THREE.MeshStandardMaterial({ color: 0x22c55e, roughness: 0.86, metalness: 0.04 });
    const cropDarkMat = new THREE.MeshStandardMaterial({ color: 0x15803d, roughness: 0.86, metalness: 0.04 });
    const hayMat = new THREE.MeshStandardMaterial({ color: 0xfacc15, roughness: 0.86, metalness: 0.04 });
    const fenceMat = new THREE.MeshStandardMaterial({ color: 0x92400e, roughness: 0.86, metalness: 0.04 });
    const dirtRoadMat = new THREE.MeshStandardMaterial({ color: 0xa16207, roughness: 0.86, metalness: 0.04 });
    const barnRedMat = new THREE.MeshStandardMaterial({ color: 0xb91c1c, roughness: 0.86, metalness: 0.04 });
    const whiteMat = new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.86, metalness: 0.04 });
    const siloMat = new THREE.MeshStandardMaterial({ color: 0xcbd5e1, roughness: 0.4, metalness: 0.35 });
    const roofDarkMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.86, metalness: 0.04 });

    const paddyWaterMat = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x0284c7,
      emissiveIntensity: 0.14,
      transparent: true,
      opacity: 0.52,
      roughness: 0.12,
      metalness: 0.2,
    });
    this.waterMats.push(paddyWaterMat);
    // Shared tapered paddy/wheat shoot geometry anchored at base y = 0 so wind sway pivots naturally from the roots!
    const paddyTuftGeo = new THREE.ConeGeometry(0.11, 0.56, 4);
    paddyTuftGeo.translate(0, 0.28, 0);
    const paddyDummy = new THREE.Object3D();
    const paddyColor = new THREE.Color();

    // Helper to build a fenced crop / flooded rice paddy plot with animated wind-swaying paddy stalks
    const addCropPlot = (
      cx: number,
      cz: number,
      w: number,
      d: number,
      cropMat: THREE.MeshStandardMaterial,
      rows = 6,
      floodedPaddy = false,
    ) => {
      const plot = new THREE.Group();
      plot.position.set(cx, 0, cz);
      const bed = new THREE.Mesh(new THREE.BoxGeometry(w, 0.08, d), soilMat);
      bed.position.y = 0.03;
      bed.userData.hit = hit;
      plot.add(bed);

      // Flooded rice paddy plots get a glistening shallow water sheet bordered by low earth bunds
      if (floodedPaddy) {
        const paddyWater = new THREE.Mesh(new THREE.BoxGeometry(w - 0.5, 0.03, d - 0.5), paddyWaterMat);
        paddyWater.position.y = 0.085;
        plot.add(paddyWater);
        for (const bz of [-d / 2 + 0.18, d / 2 - 0.18]) {
          const bund = new THREE.Mesh(new THREE.BoxGeometry(w, 0.13, 0.28), soilMat);
          bund.position.set(0, 0.08, bz);
          plot.add(bund);
        }
        for (const bx of [-w / 2 + 0.18, w / 2 - 0.18]) {
          const bund = new THREE.Mesh(new THREE.BoxGeometry(0.28, 0.13, d), soilMat);
          bund.position.set(bx, 0.08, 0);
          plot.add(bund);
        }
      }

      const rowSpacing = (d - 1.1) / Math.max(1, rows - 1);
      const colsPerRow = Math.max(8, Math.floor((w - 1.0) / 0.42));
      const baseColor = cropMat.color;

      for (let r = 0; r < rows; r++) {
        const rz = -d / 2 + 0.55 + r * rowSpacing;
        const rowPivot = new THREE.Group();
        rowPivot.position.set(0, floodedPaddy ? 0.08 : 0.06, rz);

        // 2 staggered tufts per column for lush dense paddy shoots (1 instanced draw call per row!)
        const tuftMesh = new THREE.InstancedMesh(paddyTuftGeo, cropMat, colsPerRow * 2);
        tuftMesh.userData.noShadowCast = true;
        tuftMesh.userData.hit = hit;
        let idx = 0;
        for (let c = 0; c < colsPerRow; c++) {
          const u = colsPerRow === 1 ? 0 : c / (colsPerRow - 1) - 0.5;
          const lx = u * (w - 1.1);
          for (let b = 0; b < 2; b++) {
            const jitterX = ((c * 13 + r * 7 + b * 5) % 7 - 3) * 0.035;
            const jitterZ = (b === 0 ? -0.11 : 0.11) + ((c * 11 + r * 3) % 5 - 2) * 0.025;
            const hScale = 0.8 + ((c * 17 + r * 9 + b * 3) % 5) * 0.12;
            paddyDummy.position.set(lx + jitterX, 0, jitterZ);
            paddyDummy.rotation.set(
              (b === 0 ? 0.1 : -0.1),
              (c * 0.7 + r * 1.1 + b),
              ((c % 3) - 1) * 0.09,
            );
            paddyDummy.scale.set(0.95, hScale, 0.95);
            paddyDummy.updateMatrix();
            tuftMesh.setMatrixAt(idx, paddyDummy.matrix);
            const shade = 0.86 + ((c + r * 3 + b) % 5) * 0.06;
            paddyColor.setRGB(
              Math.min(1, baseColor.r * shade),
              Math.min(1, baseColor.g * (shade * 1.04)),
              Math.min(1, baseColor.b * shade),
            );
            tuftMesh.setColorAt(idx, paddyColor);
            idx++;
          }
        }
        tuftMesh.instanceMatrix.needsUpdate = true;
        if (tuftMesh.instanceColor) tuftMesh.instanceColor.needsUpdate = true;
        rowPivot.add(tuftMesh);
        plot.add(rowPivot);
        this.paddySwayRows.push({
          group: rowPivot,
          phase: cx * 0.12 + cz * 0.18 + r * 0.55,
          amp: floodedPaddy ? 0.042 : 0.028,
        });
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

    // 1. Dirt farm lane connecting Zoo South Bridge south abutment (z = 57.5) cleanly to South-East Farmstead (48, 62.5)
    const bridgeRoad = new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.05, 2.6), dirtRoadMat);
    bridgeRoad.position.set(18, 0.025, 58.65);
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
    this.farmSpinners.push({ obj: bladeHub, axis: 'z', speed: 0.52 });
    farmstead.add(millTower, millRoof, bladeHub);

    // Farm Signboard with framed edges & twin timber mounting posts grounded to terrain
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
    const farmSign = new THREE.Mesh(
      new THREE.BoxGeometry(3.8, 0.9, 0.14),
      createFramedSignMaterials(signMat, fenceMat),
    );
    farmSign.position.set(0, 2.2, -3.4);
    farmSign.userData.hit = hit;
    for (const px of [-1.55, 1.55]) {
      const post = new THREE.Mesh(new THREE.BoxGeometry(0.16, 2.3, 0.16), fenceMat);
      post.position.set(px, 1.15, -3.4);
      farmstead.add(post);
    }
    farmstead.add(farmSign);

    farms.add(farmstead);
    addCropPlot(37.5, 62.5, 8.5, 6.2, wheatMat, 6, false);
    addCropPlot(59.0, 62.5, 9.0, 6.2, cropGreenMat, 6, true);

    // 3. East Bank Irrigated Rice Paddies & Irrigation Waterwheel (x = 88..116, z = 40..56)
    addCropPlot(96.0, 44.0, 11.0, 6.5, wheatMat, 6, true);
    addCropPlot(96.0, 52.5, 11.0, 6.5, cropDarkMat, 6, true);

    // Hay bales & organic Apple Orchard on East Bank (varied spacing, angles & canopy sizes)
    for (const [hx, hz, yaw] of [
      [104.3, 42.2, 0.35],
      [106.5, 43.7, -0.52],
      [104.8, 45.3, 1.1],
    ] as Array<[number, number, number]>) {
      const bale = new THREE.Mesh(new THREE.CylinderGeometry(0.45, 0.45, 0.85, 10), hayMat);
      bale.rotation.z = Math.PI / 2;
      bale.rotation.y = yaw;
      bale.position.set(hx, 0.45, hz);
      farms.add(bale);
    }
    const trunkMat = new THREE.MeshStandardMaterial({ color: 0x78350f, roughness: 0.86, metalness: 0.04 });
    const orchardCoords: Array<[number, number, number]> = [
      [105.6, 47.6, 1.05],
      [109.9, 48.5, 1.18],
      [113.2, 47.3, 0.95],
      [106.4, 51.8, 1.14],
      [110.4, 52.6, 0.98],
      [114.1, 51.4, 1.12],
      [108.2, 55.2, 1.04],
    ];
    orchardCoords.forEach(([tx, tz, sc], i) => {
      const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.15 * sc, 0.23 * sc, 1.45 * sc, 6), trunkMat);
      trunk.position.set(tx, 0.72 * sc, tz);
      trunk.rotation.z = ((i % 3) - 1) * 0.07;
      const canopy = new THREE.Mesh(new THREE.DodecahedronGeometry(1.02 * sc, 0), cropDarkMat);
      canopy.position.set(tx, 1.95 * sc, tz);
      canopy.rotation.set(i * 0.4, i * 1.1, 0);
      canopy.userData.hit = hit;
      const sideCanopy = new THREE.Mesh(new THREE.DodecahedronGeometry(0.72 * sc, 0), cropGreenMat);
      sideCanopy.position.set(tx + (i % 2 === 0 ? 0.42 : -0.42) * sc, 1.72 * sc, tz + 0.25 * sc);
      farms.add(trunk, canopy, sideCanopy);
    });

    // Farm Tractor parked at a natural casual angle beside East Bank fields
    const tractor = new THREE.Group();
    tractor.position.set(88.4, 0, 48.4);
    tractor.rotation.y = 0.36;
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

    // Irrigation Waterwheel & Wooden Aqueduct Flume lifting river water directly to the East Bank Crop Fields!
    const nearWheel = queryNearestRiver(78.5, 43.0);
    // Determine which normal side points East (+X) toward the East Bank Pastures (x = 96, z = 44)
    const eastSign = nearWheel.sample.nx >= 0 ? 1 : -1;
    const eastWaterHalf = eastSign > 0 ? nearWheel.sample.rightWaterHalf : nearWheel.sample.leftWaterHalf;
    // Seat wheel right at the east waterline so lower paddles & buckets dip ~0.4m into the flowing water
    const wheelX = nearWheel.sample.x + nearWheel.sample.nx * eastSign * (eastWaterHalf - 0.12);
    const wheelZ = nearWheel.sample.z + nearWheel.sample.nz * eastSign * (eastWaterHalf - 0.12);
    const wheelAxleY = WATER_SURFACE_Y + 0.92; // radius 1.28 -> bottom dips to WATER_SURFACE_Y - 0.36, top rises to +1.28!
    const wheelRadius = 1.28;
    const flowYaw = Math.atan2(nearWheel.sample.tx, nearWheel.sample.tz);

    const wheelRig = new THREE.Group();
    wheelRig.position.set(wheelX, 0, wheelZ);
    wheelRig.rotation.y = flowYaw;

    // Sturdy bank-side Timber A-Frame Trestle anchored into the stepped east bank
    const bankLocalSide = eastSign > 0 ? 1 : -1; // +X in local frame points toward the east bank if nx = -tz
    const localEastX =
      nearWheel.sample.nx * eastSign * Math.cos(flowYaw) - nearWheel.sample.nz * eastSign * Math.sin(flowYaw) >= 0
        ? 1
        : -1;
    const postOffset = localEastX * 0.55;
    const trestleMat = new THREE.MeshStandardMaterial({ color: 0x78350f, roughness: 0.8 });
    for (const pz of [-0.55, 0.55]) {
      const leg = new THREE.Mesh(new THREE.BoxGeometry(0.18, 2.2, 0.18), trestleMat);
      leg.position.set(postOffset, wheelAxleY - 0.95, pz);
      leg.rotation.x = pz > 0 ? 0.22 : -0.22;
      wheelRig.add(leg);
    }
    const axleBeam = new THREE.Mesh(new THREE.BoxGeometry(0.95, 0.16, 0.22), trestleMat);
    axleBeam.position.set(postOffset * 0.5, wheelAxleY, 0);
    wheelRig.add(axleBeam);

    // Spinning Wheel with 8 wooden scoop buckets dipping into the water & lifting it to the top trough
    const wheelHub = new THREE.Group();
    wheelHub.position.set(0, wheelAxleY, 0);
    for (const rx of [-0.18, 0.18]) {
      const rim = new THREE.Mesh(new THREE.TorusGeometry(wheelRadius, 0.08, 6, 18), fenceMat);
      rim.rotation.y = Math.PI / 2;
      rim.position.x = rx;
      wheelHub.add(rim);
    }
    const bucketMat = new THREE.MeshStandardMaterial({ color: 0x6b4423, roughness: 0.78 });
    for (let s = 0; s < 8; s++) {
      const ang = (s * Math.PI) / 4;
      const spoke = new THREE.Mesh(new THREE.BoxGeometry(0.12, wheelRadius * 2.0, 0.12), fenceMat);
      spoke.rotation.x = ang;
      wheelHub.add(spoke);
      // Scoop bucket on rim
      const bucket = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.18, 0.26), bucketMat);
      bucket.position.set(0, Math.cos(ang) * wheelRadius, Math.sin(ang) * wheelRadius);
      bucket.rotation.x = ang;
      wheelHub.add(bucket);
    }
    // Negative X rotation: river current (+Z downstream) pushes the submerged bottom paddles downstream!
    this.farmSpinners.push({ obj: wheelHub, axis: 'x', speed: -0.68 });
    wheelRig.add(wheelHub);
    void bankLocalSide;
    farms.add(wheelRig);

    // Catch-Box & Sloped Wooden Irrigation Aqueduct Flume delivering water from the top of the wheel -> East Bank Crop Plots!
    const flumeStartX = wheelX + 0.45;
    const flumeStartZ = wheelZ;
    const flumeStartY = wheelAxleY + wheelRadius * 0.72; // ~0.92m above ground, right beside top buckets
    const flumeEndX = 90.4; // West edge of East Bank wheat field (x = 90.5..101.5, z = 44.0)
    const flumeEndZ = 44.0;
    const flumeEndY = 0.24;

    const flumeVec = new THREE.Vector3(flumeEndX - flumeStartX, flumeEndY - flumeStartY, flumeEndZ - flumeStartZ);
    const flumeLen = flumeVec.length();
    const flumeYaw = Math.atan2(flumeEndX - flumeStartX, flumeEndZ - flumeStartZ);
    const flumePitch = Math.atan2(flumeEndY - flumeStartY, Math.hypot(flumeEndX - flumeStartX, flumeEndZ - flumeStartZ));

    // Catch hopper box right next to upper buckets
    const catchBox = new THREE.Mesh(new THREE.BoxGeometry(0.95, 0.34, 0.95), trestleMat);
    catchBox.position.set(flumeStartX, flumeStartY, flumeStartZ);
    const catchWaterMat = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      map: this.riverTex ?? undefined,
      emissive: 0x0284c7,
      emissiveIntensity: 0.25,
      roughness: 0.15,
    });
    this.waterMats.push(catchWaterMat);
    const catchWater = new THREE.Mesh(new THREE.BoxGeometry(0.78, 0.08, 0.78), catchWaterMat);
    catchWater.position.set(flumeStartX, flumeStartY + 0.14, flumeStartZ);
    farms.add(catchBox, catchWater);

    // Sloped wooden flume channel (bottom + 2 side walls + animated flowing water ribbon inside)
    const flumeGroup = new THREE.Group();
    flumeGroup.position.set(
      (flumeStartX + flumeEndX) * 0.5,
      (flumeStartY + flumeEndY) * 0.5,
      (flumeStartZ + flumeEndZ) * 0.5,
    );
    flumeGroup.rotation.order = 'YXZ';
    flumeGroup.rotation.y = flumeYaw;
    flumeGroup.rotation.x = -flumePitch;

    const flumeFloor = new THREE.Mesh(new THREE.BoxGeometry(0.54, 0.08, flumeLen), trestleMat);
    const flumeWallL = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.24, flumeLen), trestleMat);
    flumeWallL.position.set(-0.24, 0.1, 0);
    const flumeWallR = flumeWallL.clone();
    flumeWallR.position.x = 0.24;
    const flumeWater = new THREE.Mesh(new THREE.BoxGeometry(0.4, 0.06, flumeLen - 0.1), catchWaterMat);
    // Flip 180 deg around Y so BoxGeometry top-face UV scrolls from wheel -> farm cistern!
    flumeWater.rotation.y = Math.PI;
    flumeWater.position.set(0, 0.09, 0);
    flumeGroup.add(flumeFloor, flumeWallL, flumeWallR, flumeWater);
    farms.add(flumeGroup);

    // Timber trestle supports holding the sloped flume cleanly above the bank & meadow
    const supportCount = 4;
    for (let i = 0; i < supportCount; i++) {
      const f = i / (supportCount - 1);
      const sx = flumeStartX + (flumeEndX - flumeStartX) * f;
      const sz = flumeStartZ + (flumeEndZ - flumeStartZ) * f;
      const sy = flumeStartY + (flumeEndY - flumeStartY) * f;
      const groundY = Math.min(0, sampleTerrainHeight(sx, sz));
      const postH = Math.max(0.35, sy - groundY + 0.15);
      const post = new THREE.Mesh(new THREE.BoxGeometry(0.14, postH, 0.14), trestleMat);
      post.position.set(sx, groundY + postH * 0.5 - 0.08, sz);
      farms.add(post);
    }

    // Stone Irrigation Cistern & Distribution Ditch feeding BOTH East Bank Crop Plots (z = 44.0 & z = 52.5)
    const cisternStoneMat = new THREE.MeshStandardMaterial({ color: 0x64748b, roughness: 0.86, metalness: 0.04 });
    const cistern = new THREE.Mesh(new THREE.BoxGeometry(1.35, 0.32, 1.45), cisternStoneMat);
    cistern.position.set(flumeEndX, 0.14, flumeEndZ);
    const cisternWater = new THREE.Mesh(new THREE.BoxGeometry(1.05, 0.08, 1.15), catchWaterMat);
    cisternWater.position.set(flumeEndX, 0.28, flumeEndZ);
    // Narrow stone-lined irrigation channel running south from the wheat cistern to the second veg field (z = 52.5)
    const ditchRim = new THREE.Mesh(new THREE.BoxGeometry(0.68, 0.1, 8.8), cisternStoneMat);
    ditchRim.position.set(flumeEndX, 0.05, 48.3);
    const ditchWater = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.08, 8.5), catchWaterMat);
    ditchWater.position.set(flumeEndX, 0.08, 48.3);
    farms.add(cistern, cisternWater, ditchRim, ditchWater);

    // Animated falling water droplets pouring from top buckets into catch-box & from flume into farm cistern
    const dropGeo = new THREE.SphereGeometry(0.085, 6, 5);
    const dropMat = new THREE.MeshStandardMaterial({
      color: 0x7dd3fc,
      emissive: 0x38bdf8,
      emissiveIntensity: 0.45,
      transparent: true,
      opacity: 0.85,
    });
    for (let d = 0; d < 4; d++) {
      const m = new THREE.Mesh(dropGeo, dropMat);
      m.position.set(
        flumeStartX - 0.15 + (d % 2) * 0.12,
        flumeStartY + 0.35,
        flumeStartZ + ((d % 2) - 0.5) * 0.16,
      );
      farms.add(m);
      this.irrigationDrops.push({
        mesh: m,
        startY: flumeStartY + 0.38,
        endY: flumeStartY + 0.08,
        phase: d * 0.25,
        speed: 1.6,
      });
    }
    for (let d = 0; d < 3; d++) {
      const m = new THREE.Mesh(dropGeo, dropMat);
      m.position.set(flumeEndX, flumeEndY + 0.05, flumeEndZ + (d - 1) * 0.1);
      farms.add(m);
      this.irrigationDrops.push({
        mesh: m,
        startY: flumeEndY + 0.12,
        endY: 0.26,
        phase: d * 0.33,
        speed: 1.9,
      });
    }

    // Grazing Sheep on East Pasture (with 4 grounded legs)
    for (let s = 0; s < 4; s++) {
      const sg = new THREE.Group();
      const wool = new THREE.Mesh(new THREE.SphereGeometry(0.36, 8, 6), whiteMat);
      wool.scale.set(1.2, 0.9, 0.95);
      wool.position.y = 0.48;
      const head = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.22, 0.22), roofDarkMat);
      head.position.set(0.38, 0.56, 0);
      for (const [lx, lz] of [[-0.20, -0.14], [0.20, -0.14], [-0.20, 0.14], [0.20, 0.14]]) {
        const leg = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.28, 0.08), roofDarkMat);
        leg.position.set(lx, 0.14, lz);
        sg.add(leg);
      }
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
    // Scroll river ripple texture & PBR normal map smoothly downstream along the spline UVs
    if (this.riverTex) {
      this.riverTex.offset.y = (this.riverTex.offset.y - dt * 0.42) % 1;
    }
    if (this.waterNormalTex) {
      this.waterNormalTex.offset.y = (this.waterNormalTex.offset.y - dt * 0.26) % 1;
      this.waterNormalTex.offset.x = (this.waterNormalTex.offset.x + dt * 0.03) % 1;
    }
    // Glide boats, ducks, fish & crocodiles smoothly along the main river and feeding tributaries
    if (this.riverCurve) {
      const pt = this.tmpCurvePt;
      const tan = this.tmpCurveTan;
      for (const v of this.riverVessels) {
        const activeCurve = v.curve ?? this.riverCurve;
        const wave = 0.5 - 0.5 * Math.cos(elapsed * v.speed * Math.PI * 2 + v.offset * Math.PI * 2);
        const dir = Math.sin(elapsed * v.speed * Math.PI * 2 + v.offset * Math.PI * 2) >= 0 ? 1 : -1;
        const t = v.tMin + wave * (v.tMax - v.tMin);
        activeCurve.getPoint(t, pt);
        activeCurve.getTangent(t, tan).normalize();
        const nx = -tan.z;
        const nz = tan.x;
        const surfaceY = v.isTributary ? tributaryWaterYAt(t) : WATER_SURFACE_Y;
        v.group.position.set(
          pt.x + nx * v.lateral,
          surfaceY + 0.02 + Math.sin(elapsed * 2.5 + v.offset * 12) * 0.025,
          pt.z + nz * v.lateral,
        );
        v.group.rotation.y = Math.atan2(tan.x * dir, tan.z * dir);
        v.group.rotation.z = Math.sin(elapsed * 2.1 + v.offset * 9) * 0.03;
      }

      // Animate schools of river fish darting & wagging tails below the translucent water surface
      for (const f of this.riverFish) {
        const activeCurve = f.curve ?? this.riverCurve;
        const cycle = elapsed * f.speed + f.phase;
        const t = Math.max(0.08, Math.min(0.96, f.baseT + Math.sin(cycle) * f.tSpan));
        const dir = Math.cos(cycle) >= 0 ? 1 : -1;
        activeCurve.getPoint(t, pt);
        activeCurve.getTangent(t, tan).normalize();
        const nx = -tan.z;
        const nz = tan.x;
        const swayAmp = f.isTributary ? 0.16 : 0.35;
        const swayLat = f.lateral + Math.sin(elapsed * 1.3 + f.phase) * swayAmp;
        const surfaceY = f.isTributary ? tributaryWaterYAt(t) : WATER_SURFACE_Y;
        f.group.position.set(
          pt.x + nx * swayLat,
          surfaceY - f.depthOffset + Math.sin(elapsed * 2.4 + f.phase) * 0.035,
          pt.z + nz * swayLat,
        );
        f.group.rotation.y = Math.atan2(tan.x * dir, tan.z * dir);
        f.tail.rotation.y = Math.sin(elapsed * 11.0 + f.phase) * 0.42;
      }

      // Animate river crocodiles gliding half-submerged & basking crocodile swishing tail
      for (const c of this.riverCrocs) {
        if (c.basking) {
          c.tail.rotation.y = Math.sin(elapsed * 1.1 + c.phase) * 0.18;
          continue;
        }
        const activeCurve = c.curve ?? this.riverCurve;
        const wave = 0.5 - 0.5 * Math.cos(elapsed * c.speed * Math.PI * 2 + c.phase);
        const dir = Math.sin(elapsed * c.speed * Math.PI * 2 + c.phase) >= 0 ? 1 : -1;
        const t = c.tMin + wave * (c.tMax - c.tMin);
        const pt = activeCurve.getPoint(t);
        const tan = activeCurve.getTangent(t).normalize();
        const nx = -tan.z;
        const nz = tan.x;
        const surfaceY = c.isTributary ? tributaryWaterYAt(t) : WATER_SURFACE_Y;
        c.group.position.set(
          pt.x + nx * c.lateral,
          surfaceY - 0.05 + Math.sin(elapsed * 1.6 + c.phase) * 0.018,
          pt.z + nz * c.lateral,
        );
        c.group.rotation.y = Math.atan2(tan.x * dir, tan.z * dir);
        c.tail.rotation.y = Math.sin(elapsed * 3.8 + c.phase) * 0.32;
      }
    }
    for (const sp of this.farmSpinners) {
      if (sp.axis === 'z') sp.obj.rotation.z = elapsed * sp.speed;
      else sp.obj.rotation.x = elapsed * sp.speed;
    }
    for (const drop of this.irrigationDrops) {
      const f = (elapsed * drop.speed + drop.phase) % 1;
      drop.mesh.position.y = drop.startY + (drop.endY - drop.startY) * (f * f);
      const sc = 0.75 + Math.sin(f * Math.PI) * 0.45;
      drop.mesh.scale.setScalar(sc);
    }
    for (const rotor of this.damSpinners) {
      rotor.rotation.y = elapsed * 2.8;
    }
    for (const fm of this.damFoamMeshes) {
      const pulse = Math.sin(elapsed * 4.2 + fm.phase);
      fm.mesh.position.y = fm.baseY + pulse * 0.05;
      fm.mesh.scale.set(1.35 + pulse * 0.18, 0.45 + Math.abs(pulse) * 0.15, 1.05 - pulse * 0.12);
    }
    this.damPowerBars.forEach((bar, i) => {
      const s = 0.55 + Math.abs(Math.sin(elapsed * 2.6 + i * 0.85)) * 0.65;
      bar.scale.y = s;
    });
    // Animate Hydro Plant Engineers, Farmers, Zoo Visitors & Strollers with stride-synced leg/arm walking
    for (const p of this.damPeople) {
      const t = elapsed * p.speed + p.phase;
      if (p.mode === 'patrol_x' || p.mode === 'patrol_z') {
        const nextCoord = (p.mode === 'patrol_x' ? p.baseX : p.baseZ) + Math.sin(t) * p.range;
        const stepDist = Math.abs(nextCoord - p.lastPos);
        p.lastPos = nextCoord;
        // Advance stride phase proportionally to actual ground distance traveled (~1.1m per full stride cycle)
        p.stridePhase += stepDist * 5.6;

        const velocity = Math.cos(t) * p.speed * p.range;
        const speedMag = Math.abs(velocity);
        const walkRatio = Math.min(1, speedMag / 0.45);

        if (p.mode === 'patrol_x') {
          p.group.position.x = nextCoord;
        } else {
          p.group.position.z = nextCoord;
        }
        // Keep feet & contact shadow anchored flush to ground/deck (zero hovering!)
        p.group.position.y = p.useTerrainHeight
          ? Math.max(0, sampleTerrainHeight(p.group.position.x, p.group.position.z)) + p.baseY
          : p.baseY;

        // Smooth turnaround rotation instead of harsh instant 180-degree snap
        const targetYaw =
          p.mode === 'patrol_x'
            ? velocity >= 0
              ? Math.PI / 2
              : -Math.PI / 2
            : velocity >= 0
              ? 0
              : Math.PI;
        let diff = targetYaw - p.group.rotation.y;
        while (diff > Math.PI) diff -= Math.PI * 2;
        while (diff < -Math.PI) diff += Math.PI * 2;
        p.group.rotation.y += diff * Math.min(1, dt * 8.5);

        // Articulated opposing leg & arm swing + subtle upper-body stride bob & forward lean
        const swing = Math.sin(p.stridePhase) * 0.62 * walkRatio;
        p.leftLeg.rotation.x = swing;
        p.rightLeg.rotation.x = -swing;
        p.leftArm.rotation.x = -swing * 0.82;
        p.rightArm.rotation.x = swing * 0.82;
        p.body.position.y = Math.abs(Math.sin(p.stridePhase)) * 0.022 * walkRatio;
        p.body.rotation.x = 0.055 * walkRatio;
      } else {
        // Relaxed idle look-around with gentle breathing
        p.group.rotation.y = p.baseYaw + Math.sin(t) * 0.32;
        p.leftLeg.rotation.x = 0;
        p.rightLeg.rotation.x = 0;
        p.leftArm.rotation.x = Math.sin(elapsed * 1.4 + p.phase) * 0.05;
        p.rightArm.rotation.x = -Math.sin(elapsed * 1.4 + p.phase) * 0.05;
        p.body.position.y = Math.sin(elapsed * 1.8 + p.phase) * 0.008;
        p.body.rotation.x = 0;
      }
    }
    // Subtle, calm breeze ripple across farmland paddy & wheat rows
    for (const row of this.paddySwayRows) {
      row.group.rotation.x = Math.sin(elapsed * 0.85 + row.phase) * row.amp;
      row.group.rotation.z = Math.cos(elapsed * 0.6 + row.phase * 0.8) * (row.amp * 0.45);
    }
    for (const sh of this.farmSheep) {
      const t = elapsed * 0.32 + sh.phase;
      const nx = sh.baseX + Math.sin(t) * 0.52;
      const vel = Math.cos(t);
      const groundY = Math.max(0, sampleTerrainHeight(nx, sh.baseZ));
      sh.group.position.x = nx;
      sh.group.position.y = groundY + Math.abs(Math.sin(t * 3.0)) * 0.018 * Math.min(1, Math.abs(vel) * 2.0);
      const targetYaw = vel >= 0 ? 0 : Math.PI;
      let diff = targetYaw - sh.group.rotation.y;
      while (diff > Math.PI) diff -= Math.PI * 2;
      while (diff < -Math.PI) diff += Math.PI * 2;
      sh.group.rotation.y += diff * Math.min(1, dt * 4.0);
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

  private tmpCurvePt = new THREE.Vector3();
  private tmpCurveTan = new THREE.Vector3();

  dispose(): void {
    for (const t of this.textures) t.dispose();
    this.textures = [];
    for (const d of this.disposables) d.dispose();
    this.disposables = [];
    const geos = new Set<THREE.BufferGeometry>();
    const mats = new Set<THREE.Material>();
    this.group.traverse((obj) => {
      if (obj instanceof THREE.InstancedMesh) {
        obj.dispose();
      }
      if (obj instanceof THREE.Mesh) {
        geos.add(obj.geometry);
        if (Array.isArray(obj.material)) obj.material.forEach((m) => mats.add(m));
        else mats.add(obj.material);
      }
    });
    for (const g of geos) g.dispose();
    for (const m of mats) m.dispose();
    this.group.clear();
    this.group.removeFromParent();
  }
}

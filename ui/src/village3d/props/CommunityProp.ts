import * as THREE from 'three';
import {
  ENVIRONMENT_PALETTES,
  createCivicSignTexture,
  createFramedSignMaterials,
  getRadialGlowTexture,
  getSurfaceBumpTexture,
  getSurfaceTexture,
  type SurfaceTextureKind,
} from '../engine/LightingTheme';
import { OFFICE_CENTER, OFFICE_DOOR_POS } from '../world/LayoutPlanner';
import { HIGHWAY_TUNNEL_XS } from './NatureProp';
import { resolveCityClock } from '../engine/CityClock';
import { batchStaticMeshes } from '../engine/StaticBatcher';
import type {
  PropMountContext,
  RaycastHit,
  TimeOfDayPhase,
  VillageProp,
  VillageWorldSnapshot,
} from '../types';

export interface VenueSpot {
  x: number;
  y: number;
  z: number;
  facingAngle: number;
  sit?: boolean;
  indoor?: boolean;
}

export const BISTRO_POS = { x: 9.4, y: 0, z: 4.4 } as const;
export const BISTRO_DOOR_POS = { x: 9.4, y: 0, z: 2.95 } as const;

// Bistro group sits at (9.4, 0, 4.4) with rotation.y = Math.PI -> worldX = 9.4 - lx, worldZ = 4.4 - lz.
// 4 proper indoor chairs at 2 indoor tables + 2 outdoor patio chairs as overflow.
export const BISTRO_SEATS: ReadonlyArray<VenueSpot> = [
  // Indoor Table West (world x=8.48, z=4.15)
  { x: 8.08, y: 0.14, z: 4.15, facingAngle: Math.PI / 2, sit: true, indoor: true },
  { x: 8.88, y: 0.14, z: 4.15, facingAngle: -Math.PI / 2, sit: true, indoor: true },
  // Indoor Table East (world x=10.32, z=4.15)
  { x: 9.92, y: 0.14, z: 4.15, facingAngle: Math.PI / 2, sit: true, indoor: true },
  { x: 10.72, y: 0.14, z: 4.15, facingAngle: -Math.PI / 2, sit: true, indoor: true },
  // Outdoor Patio overflow chairs (shifted cleanly behind South Footpath at z = 2.75)
  { x: 8.05, y: 0.02, z: 2.75, facingAngle: Math.PI / 2, sit: true, indoor: false },
  { x: 10.75, y: 0.02, z: 2.75, facingAngle: -Math.PI / 2, sit: true, indoor: false },
];

// Backward-compatible alias
export const BISTRO_PATIO_SPOTS = BISTRO_SEATS;

// West Outskirts Kids Park & Playground (opposite side of city from East Lakeside Pool!)
export const PLAYGROUND_POS = { x: -20.2, y: 0, z: 5.6 } as const;
export const PLAYGROUND_ENTRANCE_POS = { x: -20.2, y: 0, z: 3.95 } as const;
export const PLAYGROUND_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: -19.4, y: 0.34, z: 5.6, facingAngle: 0, sit: true, indoor: false },
  { x: -18.8, y: 0.34, z: 5.6, facingAngle: 0, sit: true, indoor: false },
  { x: -21.0, y: 0.14, z: 6.32, facingAngle: Math.PI / 2, sit: true, indoor: false },
];

// Central Park East Lawn Reflecting Basin Viewing Spots (facing South toward water)
export const POOL_POS = { x: 26.5, y: 0, z: 16.0 } as const;
export const POOL_VIEW_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: 25.65, y: 0.02, z: 14.05, facingAngle: 0, sit: false, indoor: false },
  { x: 27.35, y: 0.02, z: 14.05, facingAngle: 0, sit: false, indoor: false },
];

// North-West Boulevard Grand Movie Theater & North-East Town Clocktower
export const CINEMA_POS = { x: -18.2, y: 0, z: -4.2 } as const;
export const CINEMA_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: -18.7, y: 0.02, z: -2.28, facingAngle: Math.PI, sit: false, indoor: false },
  { x: -17.7, y: 0.02, z: -2.28, facingAngle: Math.PI, sit: false, indoor: false },
];
// North-West Cyber Night Market & Ramen Bar (clean open plot west of West Terrace Lofts)
export const NIGHT_MARKET_POS = { x: -33.2, y: 0, z: -4.2 } as const;
export const NIGHT_MARKET_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: -34.0, y: 0.14, z: -2.62, facingAngle: Math.PI, sit: true, indoor: false },
  { x: -33.2, y: 0.14, z: -2.62, facingAngle: Math.PI, sit: true, indoor: false },
  { x: -32.4, y: 0.14, z: -2.62, facingAngle: Math.PI, sit: true, indoor: false },
];
export const CLOCKTOWER_POS = { x: 17.2, y: 0, z: -4.2 } as const;

/** Computes clockwise Z-rotation angles (in radians) for analog clock hands facing +Z. */
export function computeAnalogClockAnglesForHour(cityHour: number): {
  hourZ: number;
  minuteZ: number;
  secondZ: number;
} {
  const wrapped = ((cityHour % 24) + 24) % 24;
  const hr12 = wrapped % 12;
  const min = (wrapped - Math.floor(wrapped)) * 60;
  const sec = (min - Math.floor(min)) * 60;
  return {
    hourZ: -(hr12 / 12) * Math.PI * 2,
    minuteZ: -(min / 60) * Math.PI * 2,
    secondZ: -(sec / 60) * Math.PI * 2,
  };
}

export function computeAnalogClockAngles(date: Date): {
  hourZ: number;
  minuteZ: number;
  secondZ: number;
} {
  const sec = date.getSeconds() + date.getMilliseconds() / 1000;
  const min = date.getMinutes() + sec / 60;
  const hr = (date.getHours() % 12) + min / 60;
  return {
    hourZ: -(hr / 12) * Math.PI * 2,
    minuteZ: -(min / 60) * Math.PI * 2,
    secondZ: -(sec / 60) * Math.PI * 2,
  };
}

export const BAKERY_POS = { x: 16.4, y: 0, z: 4.4 } as const;
export const BAKERY_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: 15.85, y: 0, z: 2.72, facingAngle: 0, sit: false, indoor: false },
  { x: 16.95, y: 0, z: 2.72, facingAngle: 0, sit: false, indoor: false },
];

export const BOOKSHOP_POS = { x: -11.0, y: 0, z: 4.4 } as const;
export const BOOKSHOP_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: -10.45, y: 0, z: 2.72, facingAngle: 0, sit: false, indoor: false },
  { x: -11.55, y: 0, z: 2.72, facingAngle: 0, sit: false, indoor: false },
];

export const MOBILITY_DOCK_POS = { x: -2.5, y: 0, z: 3.10 } as const;
export const MINION_TOWNSHIP_POS = { x: -20.0, y: 0, z: 32.0 } as const;
export const BOT_COLONY_POS = { x: 56.0, y: 0, z: 30.8 } as const;
export const SCOUT_COLONY_POS = { x: 171.0, y: 0, z: 14.0 } as const;

// Shared roadside bench spots (outer edge of twin footpaths at z = ±2.68, clear of walkers & fountains!)
export const ROADSIDE_BENCHES: ReadonlyArray<VenueSpot> = [
  // Main Boulevard North footpath outer edge (facing South toward footpath, yaw = 0)
  { x: -22.4, y: 0.02, z: -2.68, facingAngle: 0, sit: true, indoor: false },
  { x: -2.35, y: 0.02, z: -2.68, facingAngle: 0, sit: true, indoor: false },
  { x: 2.35, y: 0.02, z: -2.68, facingAngle: 0, sit: true, indoor: false },
  { x: 15.0, y: 0.02, z: -2.68, facingAngle: 0, sit: true, indoor: false },
  { x: 29.8, y: 0.02, z: -2.68, facingAngle: 0, sit: true, indoor: false },
  // Main Boulevard South footpath outer edge (facing North toward footpath, yaw = Math.PI)
  { x: -16.2, y: 0.02, z: 2.68, facingAngle: Math.PI, sit: true, indoor: false },
  { x: 0.2, y: 0.02, z: 2.68, facingAngle: Math.PI, sit: true, indoor: false },
  { x: 1.4, y: 0.02, z: 2.68, facingAngle: Math.PI, sit: true, indoor: false },
  { x: 25.4, y: 0.02, z: 2.68, facingAngle: Math.PI, sit: true, indoor: false },
  // Uptown Avenue South curb (facing North toward Uptown Ave, yaw = Math.PI)
  { x: -1.5, y: 0.02, z: -6.75, facingAngle: Math.PI, sit: true, indoor: false },
  { x: 1.5, y: 0.02, z: -6.75, facingAngle: Math.PI, sit: true, indoor: false },
  // Minion Valley Central Plaza benches (x = -20, z = 27.0 / 35.2)
  { x: -22.0, y: 0.08, z: 27.0, facingAngle: 0, sit: true, indoor: false },
  { x: -18.0, y: 0.08, z: 27.0, facingAngle: 0, sit: true, indoor: false },
  { x: -22.0, y: 0.08, z: 35.2, facingAngle: 0, sit: true, indoor: false },
  { x: -18.0, y: 0.08, z: 35.2, facingAngle: 0, sit: true, indoor: false },
  // Bot Residential Heights Central Garden benches (x = 56, z = 25.1 / 34.3)
  { x: 53.9, y: 0.08, z: 25.1, facingAngle: 0, sit: true, indoor: false },
  { x: 58.1, y: 0.08, z: 25.1, facingAngle: 0, sit: true, indoor: false },
  { x: 53.9, y: 0.08, z: 34.3, facingAngle: 0, sit: true, indoor: false },
  { x: 58.1, y: 0.08, z: 34.3, facingAngle: 0, sit: true, indoor: false },
];

function lerpAngle(current: number, target: number, alpha: number): number {
  let diff = ((target - current + Math.PI) % (Math.PI * 2)) - Math.PI;
  if (diff < -Math.PI) diff += Math.PI * 2;
  return current + diff * alpha;
}

function createShopSignTexture(
  text: string,
  bgHex: string,
  borderHex: string,
  textHex: string,
): THREE.CanvasTexture {
  return createCivicSignTexture(text, '', borderHex, { bgHex, titleHex: textHex });
}

function createSpeechBubbleTexture(text: string): THREE.CanvasTexture {
  const canvas = document.createElement('canvas');
  canvas.width = 160;
  canvas.height = 64;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.clearRect(0, 0, 160, 64);
    ctx.fillStyle = 'rgba(255, 255, 255, 0.94)';
    ctx.strokeStyle = '#38BDF8';
    ctx.lineWidth = 4;
    ctx.fillRect(10, 6, 140, 42);
    ctx.strokeRect(10, 6, 140, 42);
    ctx.fillStyle = '#0F172A';
    ctx.font = 'bold 24px ui-sans-serif, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, 80, 28);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.minFilter = THREE.LinearFilter;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  return tex;
}

/**
 * Community venues along the City Grid:
 * - Village Bistro / Restaurant (South-East boulevard, next to Workshop)
 * - Kids Playground (South park behind Duck Pond, with slide, swaying swings & seesaw)
 */
export class CommunityProp implements VillageProp {
  readonly id = 'village-community';
  private group = new THREE.Group();
  private shopWinMats: THREE.MeshStandardMaterial[] = [];
  private shopSpillMats: THREE.MeshBasicMaterial[] = [];
  private signFaceMats: THREE.MeshStandardMaterial[] = [];
  private headLightMat: THREE.MeshStandardMaterial | null = null;
  private tailLightMat: THREE.MeshStandardMaterial | null = null;
  private isDarkSky = false;
  private fairyBulbMat: THREE.MeshStandardMaterial | null = null;
  private clockFaceMat: THREE.MeshStandardMaterial | null = null;
  private lastClockSec = -1;
  private swingLeft: THREE.Group | null = null;
  private swingRight: THREE.Group | null = null;
  private seesawBeam: THREE.Mesh | null = null;
  private clockHourPivot: THREE.Group | null = null;
  private clockMinutePivot: THREE.Group | null = null;
  private securityBarriers: Array<{
    pivot: THREE.Group;
    kind: 'minion' | 'bot' | 'scout';
    gateX: number;
    gateZ: number;
    lift: number;
  }> = [];
  private gateOpenByKind: Record<'minion' | 'bot' | 'scout', boolean> = {
    minion: false,
    bot: false,
    scout: false,
  };
  private fountainDrops: Array<{
    mesh: THREE.Mesh;
    angle: number;
    phase: number;
    baseY: number;
    maxRadius: number;
    peakH: number;
  }> = [];
  private playgroundOccupied = false;
  private swingEnergy = 0;
  private townspeople: Array<{
    group: THREE.Group;
    armL: THREE.Mesh;
    armR: THREE.Mesh;
    legL: THREE.Mesh;
    legR: THREE.Mesh;
    laneZ: number;
    sidestepOffset?: number;
    minX: number;
    maxX: number;
    x: number;
    dir: 1 | -1;
    speed: number;
    pauseSec: number;
    phase: number;
    greetBubble: THREE.Sprite;
    greetTimer: number;
    greetCooldown: number;
    officeVisitor?: boolean;
    zPos?: number;
    zDir?: 1 | -1;
  }> = [];
  private roadTraffic: Array<{
    group: THREE.Group;
    laneZ: number;
    x: number;
    dir: 1 | -1;
    speed: number;
    currentSpeed: number;
    yaw: number;
    wheels: THREE.Object3D[];
    wheelRadius: number;
    brakeLightMat?: THREE.MeshStandardMaterial;
    minX: number;
    maxX: number;
    loopWaypoints?: ReadonlyArray<{ x: number; z: number }>;
    loopIdx?: number;
  }> = [];
  private trafficSignalsGroup = new THREE.Group();
  private signalMats: {
    ewRed: THREE.MeshBasicMaterial;
    ewYellow: THREE.MeshBasicMaterial;
    ewGreen: THREE.MeshBasicMaterial;
    nsRed: THREE.MeshBasicMaterial;
    nsYellow: THREE.MeshBasicMaterial;
    nsGreen: THREE.MeshBasicMaterial;
  } | null = null;
  private disposables: Array<{ dispose(): void }> = [];

  setPlaygroundOccupied(occupied: boolean) {
    this.playgroundOccupied = occupied;
  }

  setSecurityGateOpen(minionOpen: boolean, botOpen: boolean, scoutOpen = false) {
    this.gateOpenByKind.minion = minionOpen;
    this.gateOpenByKind.bot = botOpen;
    this.gateOpenByKind.scout = scoutOpen;
  }

  mount(ctx: PropMountContext) {
    this.group.name = 'village-community';
    const palette = ENVIRONMENT_PALETTES[ctx.phase];

    this.mountBistro(palette);
    this.mountShop(palette, {
      id: 'village-bakery',
      label: 'Sweet Bakery',
      subtitle: 'Pastries · Coffee · Treats',
      signText: 'BAKERY',
      pos: BAKERY_POS,
      wallColor: 0xd97757,
      wallTex: 'stucco',
      awningA: 0x34d399,
      awningB: 0xfef3c7,
      signBg: '#1C2B26',
      signBorder: '#34D399',
      signTextHex: '#ECFDF5',
    });
    this.mountShop(palette, {
      id: 'village-bookshop',
      label: 'Books & Tech',
      subtitle: 'Guides · Gadgets · Scrolls',
      signText: 'BOOKSHOP',
      pos: BOOKSHOP_POS,
      wallColor: 0x1e4e5f,
      wallTex: 'wood',
      awningA: 0x38bdf8,
      awningB: 0xe2e8f0,
      signBg: '#0F2230',
      signBorder: '#38BDF8',
      signTextHex: '#E0F2FE',
    });
    this.mountPlayground();
    this.mountCinema(palette);
    this.mountClocktower(palette);
    this.mountMobilityDock();
    this.mountMarketStall(palette);
    this.mountMinionTownship(palette);
    this.mountBotColony(palette);
    this.mountScoutColony(palette);
    this.mountTownSquareFountain(palette);
    this.mountCityBlocks(palette);
    this.mountFairyLights(palette);
    this.mountRoadsideBenches();
    this.mountBoulevardFurniture();
    this.mountTownspeople();
    this.mountRoadTraffic();
    this.mountTrafficSignals();
    this.onEnvironment(ctx.phase);

    const batched = batchStaticMeshes(this.group, [
      this.clockHourPivot,
      this.clockMinutePivot,
      this.swingLeft,
      this.swingRight,
      this.seesawBeam,
      this.trafficSignalsGroup,
      ...this.securityBarriers.map((b) => b.pivot),
      ...this.fountainDrops.map((d) => d.mesh),
      ...this.townspeople.map((t) => t.group),
      ...this.roadTraffic.map((v) => v.group),
    ]);
    this.disposables.push(...batched.instancedMeshes);

    ctx.root.add(this.group);
  }

  private addFramedSignWithBrackets(
    parent: THREE.Group,
    text: string,
    bgHex: string,
    borderHex: string,
    textHex: string,
    w: number,
    h: number,
    pos: [number, number, number],
    hit: RaycastHit,
    supportTopY?: number,
    spanHalf?: number,
  ) {
    const signTex = createShopSignTexture(text, bgHex, borderHex, textHex);
    const faceMat = new THREE.MeshStandardMaterial({
      map: signTex,
      emissive: 0xffffff,
      emissiveMap: signTex,
      emissiveIntensity: 0.45,
      roughness: 0.38,
      metalness: 0.1,
    });
    const frameMat = new THREE.MeshStandardMaterial({
      color: 0x0f172a,
      roughness: 0.48,
      metalness: 0.5,
    });
    this.signFaceMats.push(faceMat);
    const signGeo = new THREE.BoxGeometry(w, h, 0.08);
    const signMesh = new THREE.Mesh(signGeo, createFramedSignMaterials(faceMat, frameMat));
    signMesh.position.set(pos[0], pos[1], pos[2]);
    signMesh.userData.hit = hit;
    parent.add(signMesh);
    this.disposables.push(signTex, faceMat, frameMat, signGeo);

    if (supportTopY !== undefined && spanHalf !== undefined) {
      const signBottomY = pos[1] - h * 0.5;
      const strutH = Math.max(0.14, signBottomY - supportTopY + 0.06);
      const strutMidY = supportTopY + strutH * 0.5 - 0.03;
      const bracketGeo = new THREE.BoxGeometry(0.07, strutH, 0.07);
      for (const sx of [-spanHalf, spanHalf]) {
        const bracket = new THREE.Mesh(bracketGeo, frameMat);
        bracket.position.set(pos[0] + sx, strutMidY, pos[2]);
        parent.add(bracket);
      }
      this.disposables.push(bracketGeo);
    }
  }

  private mountBistro(palette: (typeof ENVIRONMENT_PALETTES)[TimeOfDayPhase]) {
    const bistro = new THREE.Group();
    bistro.position.set(BISTRO_POS.x, BISTRO_POS.y, BISTRO_POS.z);
    bistro.rotation.y = Math.PI; // Facing North onto Main Boulevard

    const hit: RaycastHit = {
      type: 'billboard',
      id: 'village-bistro',
      label: 'Village Bistro',
      subtitle: 'Breakfast · Lunch · Dinner Patio',
    };

    // Soft contact shadow + warm patio glow
    const shadowGeo = new THREE.CircleGeometry(2.5, 16);
    const shadowMat = new THREE.MeshBasicMaterial({
      map: getRadialGlowTexture('rgba(0, 0, 0, 0.42)'),
      transparent: true,
      opacity: 0.78,
      depthWrite: false,
    });
    const shadow = new THREE.Mesh(shadowGeo, shadowMat);
    shadow.rotation.x = -Math.PI / 2;
    shadow.position.y = 0.02;
    bistro.add(shadow);

    const spillGeo = new THREE.PlaneGeometry(5.0, 4.6);
    const bistroSpillMat = new THREE.MeshBasicMaterial({
      map: getRadialGlowTexture('rgba(255, 209, 102, 0.58)'),
      transparent: true,
      opacity: palette.isDarkSky ? 0.58 : 0.16,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    this.shopSpillMats.push(bistroSpillMat);
    const spill = new THREE.Mesh(spillGeo, bistroSpillMat);
    spill.rotation.x = -Math.PI / 2;
    spill.position.set(0, 0.04, 0.7);
    bistro.add(spill);

    // Open-view Café Interior Floor + Terracotta Back Wall + Corner Pillars + Glass Front/Sides
    const floorGeo = new THREE.BoxGeometry(3.5, 0.14, 2.5);
    const floorMat = new THREE.MeshStandardMaterial({
      color: 0xe7d3b3,
      map: getSurfaceTexture('wood'),
      roughness: 0.86,
      metalness: 0.04,});
    const floor = new THREE.Mesh(floorGeo, floorMat);
    floor.position.y = 0.07;
    floor.userData.hit = hit;
    bistro.add(floor);

    const wallMat = new THREE.MeshStandardMaterial({
      color: 0x9a3412,
      map: getSurfaceTexture('brick'),
      roughness: 0.86,
      metalness: 0.04,});
    // Low terracotta wainscoting + top header on South back wall with large panoramic café glass
    // so the default South-facing camera clearly sees diners seated inside on the indoor chairs.
    const backBaseGeo = new THREE.BoxGeometry(3.5, 0.56, 0.16);
    const backBase = new THREE.Mesh(backBaseGeo, wallMat);
    backBase.position.set(0, 0.35, -1.17);
    backBase.userData.hit = hit;
    const backHeaderGeo = new THREE.BoxGeometry(3.5, 0.24, 0.16);
    const backHeader = new THREE.Mesh(backHeaderGeo, wallMat);
    backHeader.position.set(0, 1.95, -1.17);
    backHeader.userData.hit = hit;
    bistro.add(backBase, backHeader);

    // Corner + doorway pillars
    const pillarGeo = new THREE.BoxGeometry(0.18, 2.0, 0.18);
    const pillarCoords: Array<[number, number]> = [
      [-1.66, -1.16],
      [1.66, -1.16],
      [-1.66, 1.16],
      [1.66, 1.16],
      [-0.46, 1.16],
      [0.46, 1.16],
    ];
    for (const [px, pz] of pillarCoords) {
      const p = new THREE.Mesh(pillarGeo, wallMat);
      p.position.set(px, 1.07, pz);
      p.userData.hit = hit;
      bistro.add(p);
    }

    // Transparent café glass walls (front left/right flanking open doorway + side panes)
    const glassMat = new THREE.MeshStandardMaterial({
      color: 0xfff7ed,
      transparent: true,
      opacity: 0.22,
      roughness: 0.86,
      metalness: 0.04,});
    const frontGlassGeo = new THREE.BoxGeometry(1.12, 1.75, 0.06);
    const fGlassL = new THREE.Mesh(frontGlassGeo, glassMat);
    fGlassL.position.set(-1.06, 1.0, 1.16);
    const fGlassR = new THREE.Mesh(frontGlassGeo, glassMat);
    fGlassR.position.set(1.06, 1.0, 1.16);
    const sideGlassGeo = new THREE.BoxGeometry(0.06, 1.75, 2.2);
    const sGlassL = new THREE.Mesh(sideGlassGeo, glassMat);
    sGlassL.position.set(-1.66, 1.0, 0);
    const sGlassR = new THREE.Mesh(sideGlassGeo, glassMat);
    sGlassR.position.set(1.66, 1.0, 0);
    const backGlassGeo = new THREE.BoxGeometry(3.16, 1.2, 0.06);
    const bGlass = new THREE.Mesh(backGlassGeo, glassMat);
    bGlass.position.set(0, 1.23, -1.17);
    bistro.add(fGlassL, fGlassR, sGlassL, sGlassR, bGlass);

    // Back espresso counter + warm pendant bar light
    const woodMat = new THREE.MeshStandardMaterial({ color: 0x78350f, roughness: 0.86, metalness: 0.04 });
    const counterGeo = new THREE.BoxGeometry(2.6, 0.62, 0.44);
    const counter = new THREE.Mesh(counterGeo, woodMat);
    counter.position.set(0, 0.45, -0.84);
    bistro.add(counter);

    const bistroWinMat = new THREE.MeshStandardMaterial({
      color: palette.windowOnEmissive,
      emissive: palette.windowOnEmissive,
      emissiveIntensity: palette.windowOnIntensity,
      roughness: 0.86,
      metalness: 0.04,});
    this.shopWinMats.push(bistroWinMat);
    const menuGeo = new THREE.BoxGeometry(1.4, 0.42, 0.06);
    const menuBoard = new THREE.Mesh(menuGeo, bistroWinMat);
    menuBoard.position.set(0, 1.42, -1.06);
    bistro.add(menuBoard);

    // Cream trim roof parapet
    const roofGeo = new THREE.BoxGeometry(3.7, 0.24, 2.7);
    const roofMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.86, metalness: 0.04 });
    const roof = new THREE.Mesh(roofGeo, roofMat);
    roof.position.y = 2.16;
    roof.userData.hit = hit;
    bistro.add(roof);

    // Striped red & cream front awning
    const redMat = new THREE.MeshStandardMaterial({ color: 0xdc2626, roughness: 0.86, metalness: 0.04 });
    const creamMat = new THREE.MeshStandardMaterial({ color: 0xfef3c7, roughness: 0.86, metalness: 0.04 });
    const stripeGeo = new THREE.BoxGeometry(0.46, 0.09, 0.82);
    for (let i = 0; i < 7; i++) {
      const s = new THREE.Mesh(stripeGeo, i % 2 === 0 ? redMat : creamMat);
      s.position.set(-1.38 + i * 0.46, 1.92, 1.5);
      s.rotation.x = 0.26;
      bistro.add(s);
    }

    // Framed PBR "BISTRO" rooftop sign with twin steel mounting brackets
    this.addFramedSignWithBrackets(
      bistro,
      'BISTRO',
      '#1C1917',
      '#F59E0B',
      '#FEF3C7',
      1.85,
      0.46,
      [0, 2.54, 1.18],
      hit,
      2.26,
      0.66,
    );

    // Shared chair & table geometries (used for 2 indoor tables + 4 indoor chairs + 2 patio tables/chairs)
    const tableTopGeo = new THREE.CylinderGeometry(0.36, 0.36, 0.05, 10);
    const tableLegGeo = new THREE.CylinderGeometry(0.04, 0.05, 0.44, 6);
    const chairSeatGeo = new THREE.BoxGeometry(0.28, 0.05, 0.28);
    const chairBackGeo = new THREE.BoxGeometry(0.05, 0.3, 0.28);
    const chairLegGeo = new THREE.CylinderGeometry(0.025, 0.03, 0.28, 5);
    const chairMat = new THREE.MeshStandardMaterial({ color: 0x92400e, roughness: 0.86, metalness: 0.04 });

    const addChair = (lx: number, ly: number, lz: number, backSideX: -1 | 1) => {
      const seat = new THREE.Mesh(chairSeatGeo, chairMat);
      seat.position.set(lx, ly + 0.28, lz);
      const back = new THREE.Mesh(chairBackGeo, chairMat);
      back.position.set(lx + backSideX * 0.13, ly + 0.44, lz);
      const leg = new THREE.Mesh(chairLegGeo, woodMat);
      leg.position.set(lx, ly + 0.14, lz);
      bistro.add(seat, back, leg);
    };

    // 2 Indoor Café Tables (local x = ±0.92, z = 0.25 -> world x = 9.88 / 11.72, z = 4.15)
    for (const tx of [-0.92, 0.92]) {
      const top = new THREE.Mesh(tableTopGeo, creamMat);
      top.position.set(tx, 0.6, 0.25);
      const leg = new THREE.Mesh(tableLegGeo, woodMat);
      leg.position.set(tx, 0.36, 0.25);
      bistro.add(top, leg);
      // Pair of chairs facing each other across the table (matches BISTRO_SEATS exact coords)
      addChair(tx - 0.4, 0.14, 0.25, -1);
      addChair(tx + 0.4, 0.14, 0.25, 1);
    }

    // 2 Outdoor Café Patio Tables with Umbrellas + overflow chairs
    const poleGeo = new THREE.CylinderGeometry(0.025, 0.025, 1.3, 6);
    const umbrellaGeo = new THREE.ConeGeometry(0.68, 0.28, 8);
    for (const tx of [-0.95, 0.95]) {
      const top = new THREE.Mesh(tableTopGeo, creamMat);
      top.position.set(tx, 0.46, 1.65);
      const leg = new THREE.Mesh(tableLegGeo, woodMat);
      leg.position.set(tx, 0.23, 1.65);
      const pole = new THREE.Mesh(poleGeo, woodMat);
      pole.position.set(tx, 0.98, 1.65);
      const umb = new THREE.Mesh(umbrellaGeo, tx < 0 ? redMat : creamMat);
      umb.position.set(tx, 1.62, 1.65);
      bistro.add(top, leg, pole, umb);
    }
    addChair(-1.35, 0.02, 1.65, -1);
    addChair(1.35, 0.02, 1.65, 1);

    this.group.add(bistro);
    this.disposables.push(
      shadowGeo,
      shadowMat,
      spillGeo,
      bistroSpillMat,
      floorGeo,
      floorMat,
      wallMat,
      backBaseGeo,
      backHeaderGeo,
      pillarGeo,
      glassMat,
      frontGlassGeo,
      sideGlassGeo,
      backGlassGeo,
      woodMat,
      counterGeo,
      bistroWinMat,
      menuGeo,
      roofGeo,
      roofMat,
      redMat,
      creamMat,
      stripeGeo,
      tableTopGeo,
      tableLegGeo,
      chairSeatGeo,
      chairBackGeo,
      chairLegGeo,
      chairMat,
      poleGeo,
      umbrellaGeo,
    );
  }

  private mountShop(
    palette: (typeof ENVIRONMENT_PALETTES)[TimeOfDayPhase],
    cfg: {
      id: string;
      label: string;
      subtitle: string;
      signText: string;
      pos: { x: number; y: number; z: number };
      wallColor: number;
      wallTex: SurfaceTextureKind;
      awningA: number;
      awningB: number;
      signBg: string;
      signBorder: string;
      signTextHex: string;
    },
  ) {
    const shop = new THREE.Group();
    shop.position.set(cfg.pos.x, cfg.pos.y, cfg.pos.z);
    shop.rotation.y = Math.PI; // Facing North onto Boulevard

    const hit: RaycastHit = {
      type: 'billboard',
      id: cfg.id,
      label: cfg.label,
      subtitle: cfg.subtitle,
    };

    const shadowGeo = new THREE.CircleGeometry(2.1, 14);
    const shadowMat = new THREE.MeshBasicMaterial({
      map: getRadialGlowTexture('rgba(0, 0, 0, 0.42)'),
      transparent: true,
      opacity: 0.78,
      depthWrite: false,
    });
    const shadow = new THREE.Mesh(shadowGeo, shadowMat);
    shadow.rotation.x = -Math.PI / 2;
    shadow.position.y = 0.02;
    shop.add(shadow);

    const spillGeo = new THREE.PlaneGeometry(4.2, 3.8);
    const spillMat = new THREE.MeshBasicMaterial({
      map: getRadialGlowTexture('rgba(255, 209, 102, 0.52)'),
      transparent: true,
      opacity: palette.isDarkSky ? 0.52 : 0.14,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    this.shopSpillMats.push(spillMat);
    const spill = new THREE.Mesh(spillGeo, spillMat);
    spill.rotation.x = -Math.PI / 2;
    spill.position.set(0, 0.04, 0.6);
    shop.add(spill);

    // Open-view Glass-Fronted Shop Interior (visible counter/pastry case or colorful bookshelves!)
    const floorGeo = new THREE.BoxGeometry(2.9, 0.12, 2.2);
    const floorMat = new THREE.MeshStandardMaterial({ color: 0xe2d5c3, roughness: 0.86, metalness: 0.04 });
    const floor = new THREE.Mesh(floorGeo, floorMat);
    floor.position.y = 0.06;
    floor.userData.hit = hit;
    shop.add(floor);

    const wallMat = new THREE.MeshStandardMaterial({
      color: cfg.wallColor,
      map: getSurfaceTexture(cfg.wallTex),
      roughness: 0.86,
      metalness: 0.04,});
    const backWallGeo = new THREE.BoxGeometry(2.9, 1.9, 0.16);
    const backWall = new THREE.Mesh(backWallGeo, wallMat);
    backWall.position.set(0, 1.01, -1.02);
    backWall.userData.hit = hit;
    shop.add(backWall);

    const pillarGeo = new THREE.BoxGeometry(0.16, 1.9, 0.16);
    const pillarCoords: Array<[number, number]> = [
      [-1.37, -1.02],
      [1.37, -1.02],
      [-1.37, 1.02],
      [1.37, 1.02],
      [0.32, 1.02],
    ];
    for (const [px, pz] of pillarCoords) {
      const p = new THREE.Mesh(pillarGeo, wallMat);
      p.position.set(px, 1.01, pz);
      p.userData.hit = hit;
      shop.add(p);
    }

    // Transparent storefront display glass (front display window + side panes)
    const glassMat = new THREE.MeshStandardMaterial({
      color: 0xf8fafc,
      transparent: true,
      opacity: 0.24,
      roughness: 0.86,
      metalness: 0.04,});
    const frontGlassGeo = new THREE.BoxGeometry(1.56, 1.65, 0.06);
    const fGlass = new THREE.Mesh(frontGlassGeo, glassMat);
    fGlass.position.set(-0.52, 0.96, 1.02);
    const sideGlassGeo = new THREE.BoxGeometry(0.06, 1.65, 1.9);
    const sGlassL = new THREE.Mesh(sideGlassGeo, glassMat);
    sGlassL.position.set(-1.37, 0.96, 0);
    const sGlassR = new THREE.Mesh(sideGlassGeo, glassMat);
    sGlassR.position.set(1.37, 0.96, 0);
    shop.add(fGlass, sGlassL, sGlassR);

    // Interior fixtures: Bakery pastry display case OR Bookshop colorful bookshelves!
    const benchMat = new THREE.MeshStandardMaterial({ color: 0x78350f, roughness: 0.86, metalness: 0.04 });
    const counterGeo = new THREE.BoxGeometry(2.1, 0.56, 0.44);
    const counter = new THREE.Mesh(counterGeo, benchMat);
    counter.position.set(-0.15, 0.4, -0.68);
    shop.add(counter);

    const winMat = new THREE.MeshStandardMaterial({
      color: palette.windowOnEmissive,
      emissive: palette.windowOnEmissive,
      emissiveIntensity: palette.windowOnIntensity,
      roughness: 0.86,
      metalness: 0.04,});
    this.shopWinMats.push(winMat);
    const backGlowGeo = new THREE.BoxGeometry(1.6, 0.34, 0.06);
    const backGlow = new THREE.Mesh(backGlowGeo, winMat);
    backGlow.position.set(0, 1.42, -0.92);
    shop.add(backGlow);

    const propGeo = new THREE.BoxGeometry(0.24, 0.22, 0.22);
    const propMatA = new THREE.MeshStandardMaterial({ color: cfg.awningA, roughness: 0.86, metalness: 0.04 });
    const propMatB = new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.86, metalness: 0.04 });
    for (let i = 0; i < 4; i++) {
      const item = new THREE.Mesh(propGeo, i % 2 === 0 ? propMatA : propMatB);
      item.position.set(-0.85 + i * 0.46, 0.8, -0.68);
      shop.add(item);
    }

    const roofGeo = new THREE.BoxGeometry(3.1, 0.24, 2.4);
    const roofMat = new THREE.MeshStandardMaterial({
      color: 0x334155,
      map: getSurfaceTexture('shingles'),
      roughness: 0.86,
      metalness: 0.04,});
    const roof = new THREE.Mesh(roofGeo, roofMat);
    roof.position.y = 2.08;
    roof.userData.hit = hit;
    shop.add(roof);

    const matA = new THREE.MeshStandardMaterial({ color: cfg.awningA, roughness: 0.86, metalness: 0.04 });
    const matB = new THREE.MeshStandardMaterial({ color: cfg.awningB, roughness: 0.86, metalness: 0.04 });
    const stripeGeo = new THREE.BoxGeometry(0.45, 0.08, 0.74);
    for (let i = 0; i < 6; i++) {
      const s = new THREE.Mesh(stripeGeo, i % 2 === 0 ? matA : matB);
      s.position.set(-1.12 + i * 0.45, 1.82, 1.38);
      s.rotation.x = 0.26;
      shop.add(s);
    }

    // Outdoor wooden display bench / stall in front of display window
    const benchGeo = new THREE.BoxGeometry(1.05, 0.34, 0.38);
    const bench = new THREE.Mesh(benchGeo, benchMat);
    bench.position.set(-0.52, 0.17, 1.55);
    shop.add(bench);

    // Framed PBR shop sign ("BAKERY" / "BOOKSHOP") with twin steel mounting brackets
    this.addFramedSignWithBrackets(
      shop,
      cfg.signText,
      cfg.signBg,
      cfg.signBorder,
      cfg.signTextHex,
      1.75,
      0.44,
      [0, 2.46, 1.08],
      hit,
      2.18,
      0.62,
    );

    this.group.add(shop);
    this.disposables.push(
      shadowGeo,
      shadowMat,
      spillGeo,
      spillMat,
      floorGeo,
      floorMat,
      wallMat,
      backWallGeo,
      pillarGeo,
      glassMat,
      frontGlassGeo,
      sideGlassGeo,
      counterGeo,
      backGlowGeo,
      propGeo,
      propMatA,
      propMatB,
      roofGeo,
      roofMat,
      matA,
      matB,
      stripeGeo,
      winMat,
      benchGeo,
      benchMat,
    );
  }

  private mountPlayground() {
    const pg = new THREE.Group();
    pg.position.set(PLAYGROUND_POS.x, PLAYGROUND_POS.y, PLAYGROUND_POS.z);

    const hit: RaycastHit = {
      type: 'billboard',
      id: 'village-playground',
      label: 'Kids Playground',
      subtitle: 'Slide · Swings · Seesaw',
    };

    // Soft sandy play-park pad + timber border
    const sandGeo = new THREE.BoxGeometry(4.4, 0.08, 2.9);
    const sandMat = new THREE.MeshStandardMaterial({ color: 0xd6b888, roughness: 0.86, metalness: 0.04 });
    const sand = new THREE.Mesh(sandGeo, sandMat);
    sand.position.y = 0.03;
    sand.userData.hit = hit;
    pg.add(sand);

    const borderMat = new THREE.MeshStandardMaterial({ color: 0x78350f, roughness: 0.86, metalness: 0.04 });
    const hBeamGeo = new THREE.BoxGeometry(4.56, 0.14, 0.14);
    const vBeamGeo = new THREE.BoxGeometry(0.14, 0.14, 3.04);
    const bN = new THREE.Mesh(hBeamGeo, borderMat);
    bN.position.set(0, 0.07, -1.46);
    const bS = new THREE.Mesh(hBeamGeo, borderMat);
    bS.position.set(0, 0.07, 1.46);
    const bW = new THREE.Mesh(vBeamGeo, borderMat);
    bW.position.set(-2.22, 0.07, 0);
    const bE = new THREE.Mesh(vBeamGeo, borderMat);
    bE.position.set(2.22, 0.07, 0);
    pg.add(bN, bS, bW, bE);

    // 1. Architectural Slide (Left side — refined slate-teal, cedar ochre & muted terracotta)
    const metalMat = new THREE.MeshStandardMaterial({ color: 0x3b7a8c, roughness: 0.45, metalness: 0.35 });
    const yellowMat = new THREE.MeshStandardMaterial({ color: 0xc88a36, roughness: 0.55, metalness: 0.1 });
    const redMat = new THREE.MeshStandardMaterial({ color: 0xa64b3c, roughness: 0.55, metalness: 0.15 });

    const slidePostGeo = new THREE.CylinderGeometry(0.04, 0.04, 1.35, 6);
    const sp1 = new THREE.Mesh(slidePostGeo, metalMat);
    sp1.position.set(-1.55, 0.7, -0.3);
    const sp2 = new THREE.Mesh(slidePostGeo, metalMat);
    sp2.position.set(-1.15, 0.7, -0.3);
    const platGeo = new THREE.BoxGeometry(0.5, 0.08, 0.45);
    const plat = new THREE.Mesh(platGeo, redMat);
    plat.position.set(-1.35, 1.34, -0.3);
    const chuteGeo = new THREE.BoxGeometry(0.42, 0.06, 1.55);
    const chute = new THREE.Mesh(chuteGeo, yellowMat);
    chute.position.set(-1.35, 0.74, 0.48);
    chute.rotation.x = 0.72;
    pg.add(sp1, sp2, plat, chute);

    // 2. Swing Set (Right side, with 2 gently swaying swings!)
    const legGeo = new THREE.CylinderGeometry(0.04, 0.045, 1.75, 6);
    const barGeo = new THREE.CylinderGeometry(0.045, 0.045, 1.75, 6);
    const swingFramePositions: Array<[number, number, number]> = [
      [0.35, -0.35, 0.22],
      [0.35, 0.35, -0.22],
      [1.85, -0.35, 0.22],
      [1.85, 0.35, -0.22],
    ];
    for (const [lx, lz, tilt] of swingFramePositions) {
      const leg = new THREE.Mesh(legGeo, redMat);
      leg.position.set(lx, 0.86, lz);
      leg.rotation.x = tilt;
      pg.add(leg);
    }
    const topBar = new THREE.Mesh(barGeo, redMat);
    topBar.rotation.z = Math.PI / 2;
    topBar.position.set(1.1, 1.66, 0);
    pg.add(topBar);

    const ropeGeo = new THREE.CylinderGeometry(0.015, 0.015, 1.0, 5);
    const ropeMat = new THREE.MeshStandardMaterial({ color: 0xe2e8f0, roughness: 0.86, metalness: 0.04 });
    const seatGeo = new THREE.BoxGeometry(0.32, 0.05, 0.16);

    const makeSwing = (xOffset: number) => {
      const pivot = new THREE.Group();
      pivot.position.set(xOffset, 1.64, 0);
      const r1 = new THREE.Mesh(ropeGeo, ropeMat);
      r1.position.set(-0.12, -0.5, 0);
      const r2 = new THREE.Mesh(ropeGeo, ropeMat);
      r2.position.set(0.12, -0.5, 0);
      const seat = new THREE.Mesh(seatGeo, yellowMat);
      seat.position.set(0, -1.02, 0);
      pivot.add(r1, r2, seat);
      pg.add(pivot);
      return pivot;
    };
    this.swingLeft = makeSwing(0.8);
    this.swingRight = makeSwing(1.4);

    // 3. Rocking Seesaw (Front-Center)
    const fulcrumGeo = new THREE.ConeGeometry(0.18, 0.32, 4);
    const fulcrum = new THREE.Mesh(fulcrumGeo, metalMat);
    fulcrum.position.set(-0.2, 0.18, 0.72);
    const beamGeo = new THREE.BoxGeometry(1.5, 0.07, 0.22);
    this.seesawBeam = new THREE.Mesh(beamGeo, yellowMat);
    this.seesawBeam.position.set(-0.2, 0.36, 0.72);
    pg.add(fulcrum, this.seesawBeam);

    this.group.add(pg);
    this.disposables.push(
      sandGeo,
      sandMat,
      borderMat,
      hBeamGeo,
      vBeamGeo,
      metalMat,
      yellowMat,
      redMat,
      slidePostGeo,
      platGeo,
      chuteGeo,
      legGeo,
      barGeo,
      ropeGeo,
      ropeMat,
      seatGeo,
      fulcrumGeo,
      beamGeo,
    );
  }

  private mountMobilityDock() {
    // Sleek Bike & E-Scooter Docking Station on South-West Boulevard curb.
    // Real physical vehicles are owned by VehicleManager and park/leave these 4 exact bays!
    const dock = new THREE.Group();
    dock.position.set(MOBILITY_DOCK_POS.x, MOBILITY_DOCK_POS.y, MOBILITY_DOCK_POS.z);

    const hit: RaycastHit = {
      type: 'billboard',
      id: 'mobility-dock',
      label: 'Bikes & E-Scooters Dock',
      subtitle: 'Shared Fleet · Persistent Parking',
    };

    const padGeo = new THREE.BoxGeometry(2.7, 0.08, 1.15);
    const padMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.86, metalness: 0.04 });
    const pad = new THREE.Mesh(padGeo, padMat);
    pad.position.y = 0.04;
    pad.userData.hit = hit;
    dock.add(pad);

    const railGeo = new THREE.BoxGeometry(2.35, 0.06, 0.06);
    const railMat = new THREE.MeshStandardMaterial({ color: 0x38bdf8, roughness: 0.86, metalness: 0.04 });
    const rail = new THREE.Mesh(railGeo, railMat);
    rail.position.set(0, 0.34, -0.35);
    dock.add(rail);

    // 4 docking bay wheel guides (matches VehicleManager dock slots)
    const bayGeo = new THREE.BoxGeometry(0.14, 0.03, 0.72);
    const bayMat = new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.86, metalness: 0.04 });
    for (const bx of [-0.85, -0.25, 0.35, 0.85]) {
      const bay = new THREE.Mesh(bayGeo, bayMat);
      bay.position.set(bx, 0.09, 0.05);
      dock.add(bay);
    }

    this.group.add(dock);
    this.disposables.push(padGeo, padMat, railGeo, railMat, bayGeo, bayMat);
  }

  private mountMarketStall(palette: (typeof ENVIRONMENT_PALETTES)[TimeOfDayPhase]) {
    // Cozy Town Square Farmer's Market & Ice-Cream Stall (x = 0.2, z = 4.35, facing North onto Boulevard)
    const stall = new THREE.Group();
    stall.position.set(0.2, 0, 4.35);
    stall.rotation.y = Math.PI;

    const hit: RaycastHit = {
      type: 'billboard',
      id: 'village-market',
      label: "Village Farmer's Market",
      subtitle: 'Fresh Fruit · Ice Cream · Coffee',
    };

    const woodMat = new THREE.MeshStandardMaterial({
      color: 0x92400e,
      map: getSurfaceTexture('wood'),
      roughness: 0.86,
      metalness: 0.04,});
    const postMat = new THREE.MeshStandardMaterial({ color: 0x78350f, roughness: 0.86, metalness: 0.04 });
    const stripeAMat = new THREE.MeshStandardMaterial({ color: 0x10b981, roughness: 0.86, metalness: 0.04 });
    const stripeBMat = new THREE.MeshStandardMaterial({ color: 0xfef3c7, roughness: 0.86, metalness: 0.04 });

    // Wooden counter base + 4 corner canopy posts
    const counterGeo = new THREE.BoxGeometry(2.3, 0.78, 1.05);
    const counter = new THREE.Mesh(counterGeo, woodMat);
    counter.position.y = 0.39;
    counter.userData.hit = hit;
    stall.add(counter);

    const postGeo = new THREE.CylinderGeometry(0.04, 0.045, 1.95, 6);
    for (const [px, pz] of [
      [-1.06, -0.44],
      [1.06, -0.44],
      [-1.06, 0.44],
      [1.06, 0.44],
    ]) {
      const p = new THREE.Mesh(postGeo, postMat);
      p.position.set(px, 0.98, pz);
      stall.add(p);
    }

    // Striped emerald & cream market awning canopy
    const stripeGeo = new THREE.BoxGeometry(0.42, 0.08, 1.55);
    for (let i = 0; i < 6; i++) {
      const s = new THREE.Mesh(stripeGeo, i % 2 === 0 ? stripeAMat : stripeBMat);
      s.position.set(-1.05 + i * 0.42, 1.96, 0.06);
      s.rotation.x = 0.16;
      s.userData.hit = hit;
      stall.add(s);
    }

    // Colorful produce crates on counter (apples, oranges, melons, lemons)
    const crateGeo = new THREE.BoxGeometry(0.42, 0.16, 0.38);
    const fruitGeo = new THREE.SphereGeometry(0.075, 6, 6);
    const fruitColors = [0xef4444, 0xf97316, 0x22c55e, 0xfacc15];
    const fruitMats = fruitColors.map((c) => new THREE.MeshStandardMaterial({ color: c, roughness: 0.86, metalness: 0.04 }));
    fruitColors.forEach((_, idx) => {
      const cx = -0.78 + idx * 0.52;
      const crate = new THREE.Mesh(crateGeo, postMat);
      crate.position.set(cx, 0.86, 0.14);
      stall.add(crate);
      for (let f = 0; f < 3; f++) {
        const fruit = new THREE.Mesh(fruitGeo, fruitMats[idx]);
        fruit.position.set(cx - 0.1 + f * 0.1, 0.97, 0.14 + (f % 2 === 0 ? 0.04 : -0.04));
        stall.add(fruit);
      }
    });

    // Framed PBR "MARKET" sign with twin steel mounting brackets + soft warm lantern spill
    this.addFramedSignWithBrackets(
      stall,
      'MARKET',
      '#102A22',
      '#10B981',
      '#ECFDF5',
      1.5,
      0.38,
      [0, 2.28, 0.65],
      hit,
      1.96,
      0.54,
    );

    const spillGeo = new THREE.PlaneGeometry(3.8, 3.2);
    const spillMat = new THREE.MeshBasicMaterial({
      map: getRadialGlowTexture('rgba(255, 214, 102, 0.52)'),
      transparent: true,
      opacity: palette.isDarkSky ? 0.52 : 0.14,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    this.shopSpillMats.push(spillMat);
    const spill = new THREE.Mesh(spillGeo, spillMat);
    spill.rotation.x = -Math.PI / 2;
    spill.position.set(0, 0.04, 0.4);
    stall.add(spill);

    this.group.add(stall);
    this.disposables.push(
      woodMat,
      postMat,
      stripeAMat,
      stripeBMat,
      counterGeo,
      postGeo,
      stripeGeo,
      crateGeo,
      fruitGeo,
      ...fruitMats,
      spillGeo,
      spillMat,
    );
  }

  private mountFairyLights(palette: (typeof ENVIRONMENT_PALETTES)[TimeOfDayPhase]) {
    // Warm string fairy lights draped across Bistro patio, Market stall & Minion Township gateway/plaza
    // Single InstancedMesh for all bulbs — automatically brighten at Dusk/Night!
    const strands: ReadonlyArray<{ a: [number, number, number]; b: [number, number, number]; sag: number; count: number }> = [
      // Bistro patio warm garland
      { a: [7.8, 1.85, 2.95], b: [11.0, 1.85, 2.95], sag: 0.24, count: 9 },
      // Market stall canopy garland
      { a: [-0.95, 1.88, 3.7], b: [1.35, 1.88, 3.7], sag: 0.16, count: 7 },
      // Minion Township North gateway garlands (aligned to Minion Township north gate at x = -20, z = 23.2)
      { a: [-32.0, 0.95, 23.2], b: [-21.85, 2.55, 23.2], sag: 0.32, count: 11 },
      { a: [-18.15, 2.55, 23.2], b: [-8.0, 0.95, 23.2], sag: 0.32, count: 11 },
      // Bot Colony North gateway garlands (aligned to Bot Colony north gate at x = 56, z = 21.5)
      { a: [45.0, 0.95, 21.5], b: [54.15, 2.55, 21.5], sag: 0.3, count: 10 },
      { a: [57.85, 2.55, 21.5], b: [67.0, 0.95, 21.5], sag: 0.3, count: 10 },
      // Scout Colony North gateway garlands (aligned to Scout Colony north gate at x = 171, z = 7.2)
      { a: [154.0, 0.95, 7.2], b: [169.15, 2.55, 7.2], sag: 0.35, count: 12 },
      { a: [172.85, 2.55, 7.2], b: [188.0, 0.95, 7.2], sag: 0.35, count: 12 },
    ];

    const totalBulbs = strands.reduce((sum, s) => sum + s.count, 0);
    const bulbGeo = new THREE.SphereGeometry(0.065, 6, 6);
    this.fairyBulbMat = new THREE.MeshStandardMaterial({
      color: 0xffedd5,
      emissive: 0xfbbf24,
      emissiveIntensity: palette.isDarkSky ? 1.8 : 0.35,
      roughness: 0.86,
      metalness: 0.04,});
    const bulbs = new THREE.InstancedMesh(bulbGeo, this.fairyBulbMat, totalBulbs);
    bulbs.userData.noShadowCast = true;
    const dummy = new THREE.Object3D();
    let idx = 0;

    for (const s of strands) {
      for (let i = 0; i < s.count; i++) {
        const t = (i + 0.5) / s.count;
        const x = s.a[0] + (s.b[0] - s.a[0]) * t;
        const z = s.a[2] + (s.b[2] - s.a[2]) * t;
        const droop = Math.sin(t * Math.PI) * s.sag;
        const y = s.a[1] + (s.b[1] - s.a[1]) * t - droop;
        dummy.position.set(x, y, z);
        dummy.updateMatrix();
        bulbs.setMatrixAt(idx++, dummy.matrix);
      }
    }
    bulbs.instanceMatrix.needsUpdate = true;
    this.group.add(bulbs);
    this.disposables.push(bulbGeo, this.fairyBulbMat, bulbs);
  }

  private mountCityBlocks(palette: (typeof ENVIRONMENT_PALETTES)[TimeOfDayPhase]) {
    // Expanded city skyline: 6 distinct civic & residential buildings along Uptown Ave & outer Boulevard
    const buildings: ReadonlyArray<{
      id: string;
      label: string;
      subtitle: string;
      x: number;
      z: number;
      w: number;
      h: number;
      d: number;
      yaw: number;
      wallColor: number;
      wallTex: SurfaceTextureKind;
      roofColor: number;
      pitched: boolean;
    }> = [
      {
        id: 'city-library',
        label: 'Westside Library',
        subtitle: 'Archives · Reading Hall',
        x: -22.5,
        z: -11.6,
        w: 3.4,
        h: 2.3,
        d: 2.5,
        yaw: 0,
        wallColor: 0x64748b,
        wallTex: 'stone',
        roofColor: 0x1e3a5f,
        pitched: true,
      },
      {
        id: 'city-post',
        label: 'Civic Transit Pavilion',
        subtitle: 'Shuttle · Mobility · Info',
        x: -17.8,
        z: -11.6,
        w: 2.8,
        h: 2.0,
        d: 2.3,
        yaw: 0,
        wallColor: 0x334155,
        wallTex: 'metal_panel',
        roofColor: 0x0f172a,
        pitched: false,
      },
      {
        id: 'city-gallery',
        label: 'Civic Art Gallery',
        subtitle: 'Exhibits · Sculptures',
        x: -1.2,
        z: -11.6,
        w: 3.5,
        h: 2.2,
        d: 2.4,
        yaw: 0,
        wallColor: 0xd6cfc2,
        wallTex: 'stucco',
        roofColor: 0x475569,
        pitched: false,
      },
      {
        id: 'city-pharmacy',
        label: 'Eastside Pharmacy',
        subtitle: 'Care · Remedies',
        x: 21.8,
        z: -11.6,
        w: 2.8,
        h: 2.1,
        d: 2.3,
        yaw: 0,
        wallColor: 0xcbd5e1,
        wallTex: 'stucco',
        roofColor: 0x0f766e,
        pitched: true,
      },
      {
        id: 'city-apartments',
        label: 'West Terrace Lofts',
        subtitle: '2-Story Residential Block',
        x: -26.2,
        z: -4.4,
        w: 3.6,
        h: 3.1,
        d: 2.7,
        yaw: 0,
        wallColor: 0x7c3f2c,
        wallTex: 'brick',
        roofColor: 0x1e293b,
        pitched: false,
      },
      {
        id: 'city-inn',
        label: 'Lakeside Inn',
        subtitle: 'Cozy Timber Lodge',
        x: 29.8,
        z: 4.8,
        w: 3.4,
        h: 2.7,
        d: 2.6,
        yaw: Math.PI,
        wallColor: 0x6b4f3a,
        wallTex: 'wood',
        roofColor: 0x1e3a5f,
        pitched: true,
      },
    ];

    const winMat = new THREE.MeshStandardMaterial({
      color: palette.windowOnEmissive,
      emissive: palette.windowOnEmissive,
      emissiveIntensity: palette.windowOnIntensity,
      roughness: 0.86,
      metalness: 0.04,});
    this.shopWinMats.push(winMat);
    const winGeo = new THREE.BoxGeometry(0.42, 0.44, 0.08);
    const winFrameGeo = new THREE.BoxGeometry(0.52, 0.54, 0.05);
    const sideWinGeo = new THREE.BoxGeometry(0.08, 0.44, 0.42);
    const sideWinFrameGeo = new THREE.BoxGeometry(0.05, 0.54, 0.52);
    const frameMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.48, metalness: 0.4 });
    const stepMat = new THREE.MeshStandardMaterial({
      color: 0x94a3b8,
      roughness: 0.85,
      bumpMap: getSurfaceBumpTexture('stone'),
      bumpScale: 0.02,
    });
    const hvacMat = new THREE.MeshStandardMaterial({ color: 0x64748b, roughness: 0.45, metalness: 0.45 });
    const hvacGrillMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.6 });
    const doorMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.5, metalness: 0.25 });
    const doorGeo = new THREE.BoxGeometry(0.58, 0.92, 0.08);
    const doorFrameGeo = new THREE.BoxGeometry(0.7, 1.0, 0.06);
    const stepTopGeo = new THREE.BoxGeometry(0.92, 0.12, 0.32);
    const stepBotGeo = new THREE.BoxGeometry(1.06, 0.07, 0.48);
    const hvacBoxGeo = new THREE.BoxGeometry(0.68, 0.34, 0.56);
    const hvacFanGeo = new THREE.CylinderGeometry(0.18, 0.18, 0.04, 10);
    const stuccoBump = getSurfaceBumpTexture('stucco');
    this.disposables.push(
      winMat,
      winGeo,
      winFrameGeo,
      sideWinGeo,
      sideWinFrameGeo,
      frameMat,
      stepMat,
      hvacMat,
      hvacGrillMat,
      doorMat,
      doorGeo,
      doorFrameGeo,
      stepTopGeo,
      stepBotGeo,
      hvacBoxGeo,
      hvacFanGeo,
    );

    for (const b of buildings) {
      const g = new THREE.Group();
      g.position.set(b.x, 0, b.z);
      g.rotation.y = b.yaw;

      const hit: RaycastHit = {
        type: 'billboard',
        id: b.id,
        label: b.label,
        subtitle: b.subtitle,
      };

      const wallGeo = new THREE.BoxGeometry(b.w, b.h, b.d);
      const wallMat = new THREE.MeshStandardMaterial({
        color: b.wallColor,
        map: getSurfaceTexture(b.wallTex),
        bumpMap: stuccoBump,
        bumpScale: 0.03,
        roughness: 0.78,
        metalness: 0.05,
      });
      const walls = new THREE.Mesh(wallGeo, wallMat);
      walls.position.y = b.h * 0.5;
      walls.userData.hit = hit;
      g.add(walls);

      const roofMat = new THREE.MeshStandardMaterial({
        color: b.roofColor,
        map: getSurfaceTexture('shingles'),
        roughness: 0.65,
        metalness: 0.15,
      });
      let roofGeo: THREE.BufferGeometry;
      if (b.pitched) {
        roofGeo = new THREE.ConeGeometry(Math.max(b.w, b.d) * 0.74, 1.05, 4);
        const roof = new THREE.Mesh(roofGeo, roofMat);
        roof.position.y = b.h + 0.52;
        roof.rotation.y = Math.PI / 4;
        roof.userData.hit = hit;
        // Eave fascia cornice band around roof base
        const eaveGeo = new THREE.BoxGeometry(b.w + 0.24, 0.12, b.d + 0.24);
        const eave = new THREE.Mesh(eaveGeo, frameMat);
        eave.position.y = b.h + 0.04;
        g.add(roof, eave);
        this.disposables.push(eaveGeo);
      } else {
        roofGeo = new THREE.BoxGeometry(b.w + 0.2, 0.22, b.d + 0.2);
        const roof = new THREE.Mesh(roofGeo, roofMat);
        roof.position.y = b.h + 0.11;
        roof.userData.hit = hit;
        g.add(roof);

        // Raised perimeter roof parapets
        const pH = 0.22;
        const pY = b.h + 0.22 + pH * 0.5;
        const pFrontBackGeo = new THREE.BoxGeometry(b.w + 0.22, pH, 0.14);
        const pSideGeo = new THREE.BoxGeometry(0.14, pH, b.d + 0.22);
        const pN = new THREE.Mesh(pFrontBackGeo, frameMat);
        pN.position.set(0, pY, -(b.d * 0.5 + 0.04));
        const pS = new THREE.Mesh(pFrontBackGeo, frameMat);
        pS.position.set(0, pY, b.d * 0.5 + 0.04);
        const pW = new THREE.Mesh(pSideGeo, frameMat);
        pW.position.set(-(b.w * 0.5 + 0.04), pY, 0);
        const pE = new THREE.Mesh(pSideGeo, frameMat);
        pE.position.set(b.w * 0.5 + 0.04, pY, 0);
        g.add(pN, pS, pW, pE);
        this.disposables.push(pFrontBackGeo, pSideGeo);

        // Rooftop HVAC unit + top condenser fan grille
        const hvac = new THREE.Mesh(hvacBoxGeo, hvacMat);
        hvac.position.set(b.w * 0.22, b.h + 0.39, -b.d * 0.14);
        const fan = new THREE.Mesh(hvacFanGeo, hvacGrillMat);
        fan.position.set(b.w * 0.22, b.h + 0.57, -b.d * 0.14);
        g.add(hvac, fan);
      }

      const frontZ = b.d * 0.5 + 0.02;
      const doorFrame = new THREE.Mesh(doorFrameGeo, frameMat);
      doorFrame.position.set(0, 0.5, frontZ - 0.01);
      const door = new THREE.Mesh(doorGeo, doorMat);
      door.position.set(0, 0.46, frontZ);
      const stepTop = new THREE.Mesh(stepTopGeo, stepMat);
      stepTop.position.set(0, 0.06, frontZ + 0.14);
      const stepBot = new THREE.Mesh(stepBotGeo, stepMat);
      stepBot.position.set(0, 0.035, frontZ + 0.22);
      g.add(doorFrame, door, stepTop, stepBot);

      const floors = b.h >= 2.6 ? 2 : 1;
      for (let f = 0; f < floors; f++) {
        const wy = f === 0 ? 1.15 : 2.25;
        // Front framed windows
        for (const wx of [-b.w * 0.3, b.w * 0.3]) {
          const wFrame = new THREE.Mesh(winFrameGeo, frameMat);
          wFrame.position.set(wx, wy, frontZ - 0.015);
          const wMesh = new THREE.Mesh(winGeo, winMat);
          wMesh.position.set(wx, wy, frontZ);
          g.add(wFrame, wMesh);
        }
        // Left & right side framed windows
        for (const side of [-1, 1]) {
          const sx = side * (b.w * 0.5 + 0.02);
          for (const sz of [-b.d * 0.22, b.d * 0.22]) {
            const swFrame = new THREE.Mesh(sideWinFrameGeo, frameMat);
            swFrame.position.set(sx - side * 0.015, wy, sz);
            const swMesh = new THREE.Mesh(sideWinGeo, winMat);
            swMesh.position.set(sx, wy, sz);
            g.add(swFrame, swMesh);
          }
        }
      }

      this.group.add(g);
      this.disposables.push(wallGeo, wallMat, roofGeo, roofMat);
    }
  }

  private mountMinionTownship(palette: (typeof ENVIRONMENT_PALETTES)[TimeOfDayPhase]) {
    // Expansive Minion Township district South of South Park Lane (x ∈ [-16.0, +12.0], z ∈ [10.0, 25.0])
    // 28x15 suburban district with 2 parallel East-West avenues (z = 14.5 & z = 21.0), central N-S spine,
    // 24+ minion pod plots, central crystal plaza, and an internal mini-playground!
    const mt = new THREE.Group();
    mt.position.set(MINION_TOWNSHIP_POS.x, MINION_TOWNSHIP_POS.y, MINION_TOWNSHIP_POS.z);

    const hit: RaycastHit = {
      type: 'billboard',
      id: 'minion-township',
      label: 'Minion Township',
      subtitle: 'Expanded Background LLM Workers District',
    };

    const tw = 28.0;
    const td = 17.6;
    const hw = tw / 2;
    const hd = td / 2;

    // Large lavender-slate township district pad with cut-stone paving texture + warm evening glow pools
    const padGeo = new THREE.BoxGeometry(tw, 0.08, td);
    const padMat = new THREE.MeshStandardMaterial({
      color: 0x322b4d,
      map: getSurfaceTexture('stone'),
      roughness: 0.86,
      metalness: 0.04,});
    const pad = new THREE.Mesh(padGeo, padMat);
    pad.position.y = 0.04;
    pad.userData.hit = hit;
    mt.add(pad);

    const plazaGlowGeo = new THREE.PlaneGeometry(16.0, 10.5);
    const plazaGlowMat = new THREE.MeshBasicMaterial({
      map: getRadialGlowTexture('rgba(192, 132, 252, 0.52)'),
      transparent: true,
      opacity: palette.isDarkSky ? 0.56 : 0.16,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    this.shopSpillMats.push(plazaGlowMat);
    const plazaGlow = new THREE.Mesh(plazaGlowGeo, plazaGlowMat);
    plazaGlow.rotation.x = -Math.PI / 2;
    plazaGlow.position.set(0, 0.1, -0.5);
    mt.add(plazaGlow);

    // 2 parallel East-West Minion Avenues (local z = -4.0 -> world 28.0, local z = +4.2 -> world 36.2) + central N-S spine
    const aveMat = new THREE.MeshStandardMaterial({ color: 0x3b3355, roughness: 0.86, metalness: 0.04 });
    const aveGeo = new THREE.BoxGeometry(tw - 1.4, 0.04, 1.85);
    const aveNorth = new THREE.Mesh(aveGeo, aveMat);
    aveNorth.position.set(0, 0.085, -4.0);
    const aveSouth = new THREE.Mesh(aveGeo, aveMat);
    aveSouth.position.set(0, 0.085, 4.2);
    const entryGeo = new THREE.BoxGeometry(2.3, 0.04, td - 1.2);
    const entry = new THREE.Mesh(entryGeo, aveMat);
    entry.position.set(0, 0.085, -0.6);
    mt.add(aveNorth, aveSouth, entry);

    // Sleek dark architectural slate perimeter rails + warm-amber architectural lantern caps
    const railMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.48, metalness: 0.45 });
    const trimMat = new THREE.MeshStandardMaterial({
      color: 0xf59e0b,
      emissive: 0xd97706,
      emissiveIntensity: palette.isDarkSky ? 0.85 : 0.22,
      roughness: 0.86,
      metalness: 0.04,});
    const postMat = new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.86, metalness: 0.04 });

    // Low architectural slate perimeter fence (North flanking wide entrance gate, East/West/South borders)
    const sideLenN = hw - 1.8;
    const railNWGeo = new THREE.BoxGeometry(sideLenN, 0.07, 0.07);
    const railVGeo = new THREE.BoxGeometry(0.07, 0.07, td);
    const postGeo = new THREE.BoxGeometry(0.16, 0.72, 0.16);
    const lampGeo = new THREE.SphereGeometry(0.11, 7, 7);

    const rNW = new THREE.Mesh(railNWGeo, railMat);
    rNW.position.set(-(1.8 + sideLenN / 2), 0.48, -hd);
    const rNE = new THREE.Mesh(railNWGeo, railMat);
    rNE.position.set(1.8 + sideLenN / 2, 0.48, -hd);
    const rW = new THREE.Mesh(railVGeo, railMat);
    rW.position.set(-hw, 0.48, 0);
    const rE = new THREE.Mesh(railVGeo, railMat);
    rE.position.set(hw, 0.48, 0);
    // Split south rail to leave a clean south expansion gate for >24 minions
    const rSW = new THREE.Mesh(railNWGeo, railMat);
    rSW.position.set(-(1.8 + sideLenN / 2), 0.48, hd);
    const rSE = new THREE.Mesh(railNWGeo, railMat);
    rSE.position.set(1.8 + sideLenN / 2, 0.48, hd);
    mt.add(rNW, rNE, rW, rE, rSW, rSE);

    // 8 glowing purple perimeter lantern posts
    for (const [px, pz] of [
      [-hw, -hd],
      [hw, -hd],
      [-hw, hd],
      [hw, hd],
      [-hw, -2.5],
      [hw, -2.5],
      [-hw, 3.5],
      [hw, 3.5],
    ]) {
      const p = new THREE.Mesh(postGeo, postMat);
      p.position.set(px, 0.36, pz);
      const orb = new THREE.Mesh(lampGeo, trimMat);
      orb.position.set(px, 0.8, pz);
      mt.add(p, orb);
    }

    // Grand arched "MINION TOWNSHIP" entrance gateway facing North onto South Park Lane
    const gatePillarGeo = new THREE.BoxGeometry(0.26, 2.55, 0.26);
    const gL = new THREE.Mesh(gatePillarGeo, postMat);
    gL.position.set(-1.85, 1.28, -hd);
    const gR = new THREE.Mesh(gatePillarGeo, postMat);
    gR.position.set(1.85, 1.28, -hd);
    const gateBeamGeo = new THREE.BoxGeometry(4.1, 0.2, 0.3);
    const gTop = new THREE.Mesh(gateBeamGeo, railMat);
    gTop.position.set(0, 2.55, -hd);
    mt.add(gL, gR, gTop);
    this.addFramedSignWithBrackets(
      mt,
      'MINION TOWNSHIP',
      '#131824',
      '#F59E0B',
      '#FEF3C7',
      3.1,
      0.62,
      [0, 2.98, -hd],
      hit,
      2.62,
      1.15,
    );
    this.addColonySecurityGate(mt, hd, trimMat, postMat, 'minion', MINION_TOWNSHIP_POS.x, MINION_TOWNSHIP_POS.z - hd);

    // Minion Township South Plaza Animated Water Fountain (open cul-de-sac south of Ave 2, clear of all pods & roads)
    this.addWaterFountain(mt, 0, 0.09, 5.8, 0.82, palette, hit);

    // Minion Township Mini-Playground (East flank of Central Park so N-S spine stays clear)
    const sandGeo = new THREE.BoxGeometry(1.8, 0.08, 2.2);
    const sandMat = new THREE.MeshStandardMaterial({ color: 0xd6b888, roughness: 0.86, metalness: 0.04 });
    const sand = new THREE.Mesh(sandGeo, sandMat);
    sand.position.set(1.35, 0.09, 0.25);
    const slideMat = new THREE.MeshStandardMaterial({ color: 0xc88a36, roughness: 0.86, metalness: 0.04 });
    const frameMat = new THREE.MeshStandardMaterial({ color: 0x3b7a8c, roughness: 0.86, metalness: 0.04 });
    const miniPostGeo = new THREE.CylinderGeometry(0.035, 0.035, 0.95, 6);
    const mp1 = new THREE.Mesh(miniPostGeo, frameMat);
    mp1.position.set(0.75, 0.56, -0.15);
    const mp2 = new THREE.Mesh(miniPostGeo, frameMat);
    mp2.position.set(1.1, 0.56, -0.15);
    const miniPlatGeo = new THREE.BoxGeometry(0.42, 0.06, 0.38);
    const mPlat = new THREE.Mesh(miniPlatGeo, trimMat);
    mPlat.position.set(0.92, 1.02, -0.15);
    const miniChuteGeo = new THREE.BoxGeometry(0.34, 0.05, 1.15);
    const mChute = new THREE.Mesh(miniChuteGeo, slideMat);
    mChute.position.set(0.92, 0.58, 0.45);
    mChute.rotation.x = 0.72;
    const mFulcrumGeo = new THREE.ConeGeometry(0.14, 0.26, 4);
    const mFulcrum = new THREE.Mesh(mFulcrumGeo, frameMat);
    mFulcrum.position.set(1.72, 0.22, 0.45);
    const mBeamGeo = new THREE.BoxGeometry(0.92, 0.06, 0.18);
    const mBeam = new THREE.Mesh(mBeamGeo, slideMat);
    mBeam.position.set(1.72, 0.36, 0.45);
    mBeam.rotation.z = 0.16;
    const mSwingBarGeo = new THREE.CylinderGeometry(0.035, 0.035, 0.85, 6);
    const mSwingBar = new THREE.Mesh(mSwingBarGeo, trimMat);
    mSwingBar.rotation.z = Math.PI / 2;
    mSwingBar.position.set(1.72, 1.24, -0.35);
    const mSwingLegGeo = new THREE.CylinderGeometry(0.03, 0.035, 1.22, 6);
    const ml1 = new THREE.Mesh(mSwingLegGeo, trimMat);
    ml1.position.set(1.35, 0.65, -0.35);
    const ml2 = new THREE.Mesh(mSwingLegGeo, trimMat);
    ml2.position.set(2.08, 0.65, -0.35);
    mt.add(sand, mp1, mp2, mPlat, mChute, mFulcrum, mBeam, mSwingBar, ml1, ml2);

    this.group.add(mt);
    this.disposables.push(
      padGeo,
      padMat,
      plazaGlowGeo,
      plazaGlowMat,
      aveMat,
      aveGeo,
      entryGeo,
      railMat,
      trimMat,
      postMat,
      railNWGeo,
      railVGeo,
      postGeo,
      lampGeo,
      gatePillarGeo,
      gateBeamGeo,
      sandGeo,
      sandMat,
      slideMat,
      frameMat,
      miniPostGeo,
      miniPlatGeo,
      miniChuteGeo,
      mFulcrumGeo,
      mBeamGeo,
      mSwingBarGeo,
      mSwingLegGeo,
    );
  }

  private mountBotColony(palette: (typeof ENVIRONMENT_PALETTES)[TimeOfDayPhase]) {
    // South-East Bot Colony Residential District (x ∈ [14.5, 38.5], z ∈ [10.0, 27.0])
    // 24x17 stone-curbed suburb with 2 parallel East-West avenues (z = 14.5 & z = 22.5),
    // central N-S spine (x = 26.5), 24 Bot Cottage plots, garden plaza & arched BOT COLONY gateway!
    const bc = new THREE.Group();
    bc.position.set(BOT_COLONY_POS.x, BOT_COLONY_POS.y, BOT_COLONY_POS.z);

    const hit: RaycastHit = {
      type: 'billboard',
      id: 'bot-colony',
      label: 'Bot Colony',
      subtitle: 'Specialist Bots Residential District (20+ Plots)',
    };

    const cw = 24.0;
    const cd = 18.6;
    const hw = cw / 2;
    const hd = cd / 2;

    // Warm slate-stone residential terrace pad
    const padGeo = new THREE.BoxGeometry(cw, 0.08, cd);
    const padMat = new THREE.MeshStandardMaterial({
      color: 0x243447,
      map: getSurfaceTexture('stone'),
      roughness: 0.86,
      metalness: 0.04,});
    const pad = new THREE.Mesh(padGeo, padMat);
    pad.position.y = 0.04;
    pad.userData.hit = hit;
    bc.add(pad);

    // Subtle sky-blue evening plaza glow
    const glowGeo = new THREE.PlaneGeometry(14.0, 10.5);
    const glowMat = new THREE.MeshBasicMaterial({
      map: getRadialGlowTexture('rgba(56, 189, 248, 0.48)'),
      transparent: true,
      opacity: palette.isDarkSky ? 0.5 : 0.14,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    this.shopSpillMats.push(glowMat);
    const glow = new THREE.Mesh(glowGeo, glowMat);
    glow.rotation.x = -Math.PI / 2;
    glow.position.set(0, 0.1, -0.5);
    bc.add(glow);

    // 2 parallel East-West Bot Avenues (local z = -4.6 -> world 26.2, local z = +4.6 -> world 35.4) + central N-S spine
    const aveMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.86, metalness: 0.04 });
    const aveNGeo = new THREE.BoxGeometry(cw - 0.5, 0.04, 1.9);
    const aveGeo = new THREE.BoxGeometry(cw - 1.4, 0.04, 1.9);
    const aveN = new THREE.Mesh(aveNGeo, aveMat);
    // Extend Bot Avenue 1 flush to the East River Bridge approach (x = 67.7..68.0)
    aveN.position.set(0.45, 0.085, -4.6);
    const aveS = new THREE.Mesh(aveGeo, aveMat);
    aveS.position.set(0, 0.085, 4.6);
    const spineGeo = new THREE.BoxGeometry(2.3, 0.04, cd - 1.2);
    const spine = new THREE.Mesh(spineGeo, aveMat);
    spine.position.set(0, 0.085, -0.4);
    bc.add(aveN, aveS, spine);

    // Sleek dark-slate architectural perimeter rails + warm-amber lantern posts
    const railMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.48, metalness: 0.45 });
    const trimMat = new THREE.MeshStandardMaterial({
      color: 0xf59e0b,
      emissive: 0xd97706,
      emissiveIntensity: palette.isDarkSky ? 0.82 : 0.2,
      roughness: 0.86,
      metalness: 0.04,});
    const postMat = new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.86, metalness: 0.04 });
    const sideLenN = hw - 1.85;
    const railNWGeo = new THREE.BoxGeometry(sideLenN, 0.07, 0.07);
    const railVGeo = new THREE.BoxGeometry(0.07, 0.07, cd);
    // Split East rail around local z ∈ [-5.85, -3.05] (world z ∈ [24.95, 27.75]) for East River Bridge approach
    const eastGapMinZ = -5.85;
    const eastGapMaxZ = -3.05;
    const railENLen = eastGapMinZ - -hd;
    const railESLen = hd - eastGapMaxZ;
    const railENGeo = new THREE.BoxGeometry(0.07, 0.07, railENLen);
    const railESGeo = new THREE.BoxGeometry(0.07, 0.07, railESLen);
    const postGeo = new THREE.BoxGeometry(0.16, 0.72, 0.16);
    const lampGeo = new THREE.SphereGeometry(0.11, 7, 7);

    const rNW = new THREE.Mesh(railNWGeo, railMat);
    rNW.position.set(-(1.85 + sideLenN / 2), 0.48, -hd);
    const rNE = new THREE.Mesh(railNWGeo, railMat);
    rNE.position.set(1.85 + sideLenN / 2, 0.48, -hd);
    const rW = new THREE.Mesh(railVGeo, railMat);
    rW.position.set(-hw, 0.48, 0);
    const rEN = new THREE.Mesh(railENGeo, railMat);
    rEN.position.set(hw, 0.48, (-hd + eastGapMinZ) * 0.5);
    const rES = new THREE.Mesh(railESGeo, railMat);
    rES.position.set(hw, 0.48, (eastGapMaxZ + hd) * 0.5);
    // Split south rail to leave a clean south expansion gate for >24 bots
    const rSW = new THREE.Mesh(railNWGeo, railMat);
    rSW.position.set(-(1.85 + sideLenN / 2), 0.48, hd);
    const rSE = new THREE.Mesh(railNWGeo, railMat);
    rSE.position.set(1.85 + sideLenN / 2, 0.48, hd);
    bc.add(rNW, rNE, rW, rEN, rES, rSW, rSE);

    for (const [px, pz] of [
      [-hw, -hd],
      [hw, -hd],
      [-hw, hd],
      [hw, hd],
      [-hw, -4.0],
      [hw, eastGapMinZ],
      [hw, eastGapMaxZ],
      [-hw, 4.0],
      [hw, 4.0],
    ]) {
      const p = new THREE.Mesh(postGeo, postMat);
      p.position.set(px, 0.36, pz);
      const orb = new THREE.Mesh(lampGeo, trimMat);
      orb.position.set(px, 0.8, pz);
      bc.add(p, orb);
    }

    // Grand "BOT COLONY" entrance gateway facing North onto extended South Park Lane
    const gatePillarGeo = new THREE.BoxGeometry(0.26, 2.55, 0.26);
    const gL = new THREE.Mesh(gatePillarGeo, postMat);
    gL.position.set(-1.85, 1.28, -hd);
    const gR = new THREE.Mesh(gatePillarGeo, postMat);
    gR.position.set(1.85, 1.28, -hd);
    const gateBeamGeo = new THREE.BoxGeometry(4.1, 0.2, 0.3);
    const gTop = new THREE.Mesh(gateBeamGeo, railMat);
    gTop.position.set(0, 2.55, -hd);
    bc.add(gL, gR, gTop);
    this.addFramedSignWithBrackets(
      bc,
      'BOT COLONY',
      '#0B1F33',
      '#38BDF8',
      '#E0F2FE',
      2.85,
      0.6,
      [0, 2.98, -hd],
      hit,
      2.62,
      1.05,
    );
    this.addColonySecurityGate(bc, hd, trimMat, postMat, 'bot', BOT_COLONY_POS.x, BOT_COLONY_POS.z - hd);

    // Bot Colony South Plaza Animated Water Fountain (open cul-de-sac south of Ave 2, clear of all cottages & roads)
    this.addWaterFountain(bc, 0, 0.09, 6.6, 0.82, palette, hit);

    // Bot Colony Mini-Playground (East flank of Central Park so N-S spine stays clear)
    const bSandGeo = new THREE.BoxGeometry(1.5, 0.08, 2.2);
    const bSandMat = new THREE.MeshStandardMaterial({ color: 0xd6b888, roughness: 0.86, metalness: 0.04 });
    const bSand = new THREE.Mesh(bSandGeo, bSandMat);
    bSand.position.set(1.25, 0.09, 0.2);
    const bSlideMat = new THREE.MeshStandardMaterial({ color: 0xc88a36, roughness: 0.86, metalness: 0.04 });
    const bFrameMat = new THREE.MeshStandardMaterial({ color: 0x3b7a8c, roughness: 0.86, metalness: 0.04 });
    const bPostGeo = new THREE.CylinderGeometry(0.035, 0.035, 0.95, 6);
    const bp1 = new THREE.Mesh(bPostGeo, bFrameMat);
    bp1.position.set(0.72, 0.56, -0.2);
    const bp2 = new THREE.Mesh(bPostGeo, bFrameMat);
    bp2.position.set(1.04, 0.56, -0.2);
    const bPlatGeo = new THREE.BoxGeometry(0.42, 0.06, 0.38);
    const bPlat = new THREE.Mesh(bPlatGeo, trimMat);
    bPlat.position.set(0.88, 1.02, -0.2);
    const bChuteGeo = new THREE.BoxGeometry(0.34, 0.05, 1.12);
    const bChute = new THREE.Mesh(bChuteGeo, bSlideMat);
    bChute.position.set(0.88, 0.58, 0.38);
    bChute.rotation.x = 0.72;
    const bFulcrumGeo = new THREE.ConeGeometry(0.14, 0.26, 4);
    const bFulcrum = new THREE.Mesh(bFulcrumGeo, bFrameMat);
    bFulcrum.position.set(1.58, 0.22, 0.45);
    const bBeamGeo = new THREE.BoxGeometry(0.82, 0.06, 0.18);
    const bBeam = new THREE.Mesh(bBeamGeo, bSlideMat);
    bBeam.position.set(1.58, 0.36, 0.45);
    bBeam.rotation.z = -0.16;
    const bSwingBarGeo = new THREE.CylinderGeometry(0.035, 0.035, 0.75, 6);
    const bSwingBar = new THREE.Mesh(bSwingBarGeo, trimMat);
    bSwingBar.rotation.z = Math.PI / 2;
    bSwingBar.position.set(1.58, 1.24, -0.35);
    const bSwingLegGeo = new THREE.CylinderGeometry(0.03, 0.035, 1.22, 6);
    const bl1 = new THREE.Mesh(bSwingLegGeo, trimMat);
    bl1.position.set(1.25, 0.65, -0.35);
    const bl2 = new THREE.Mesh(bSwingLegGeo, trimMat);
    bl2.position.set(1.9, 0.65, -0.35);
    bc.add(bSand, bp1, bp2, bPlat, bChute, bFulcrum, bBeam, bSwingBar, bl1, bl2);

    this.group.add(bc);
    this.disposables.push(
      padGeo,
      padMat,
      glowGeo,
      glowMat,
      aveMat,
      aveNGeo,
      aveGeo,
      spineGeo,
      railMat,
      trimMat,
      postMat,
      railNWGeo,
      railVGeo,
      railENGeo,
      railESGeo,
      postGeo,
      lampGeo,
      gatePillarGeo,
      gateBeamGeo,
      bSandGeo,
      bSandMat,
      bSlideMat,
      bFrameMat,
      bPostGeo,
      bPlatGeo,
      bChuteGeo,
      bFulcrumGeo,
      bBeamGeo,
      bSwingBarGeo,
      bSwingLegGeo,
    );
  }

  private mountTownSquareFountain(palette: (typeof ENVIRONMENT_PALETTES)[TimeOfDayPhase]) {
    // Grand Cyber City Central Plaza Water Fountain (x = 0.0, z = -4.3, centered between West & East Promenades)
    const plaza = new THREE.Group();
    plaza.position.set(0.0, 0, -4.3);
    const hit: RaycastHit = {
      type: 'billboard',
      id: 'cyber-fountain',
      label: 'Cyber City Grand Fountain',
      subtitle: 'Central Town Square · Civic Landmark',
    };
    const stonePadGeo = new THREE.CylinderGeometry(2.35, 2.45, 0.08, 12);
    const stonePadMat = new THREE.MeshStandardMaterial({
      color: 0x94a3b8,
      map: getSurfaceTexture('stone'),
      roughness: 0.86,
      metalness: 0.04,});
    const stonePad = new THREE.Mesh(stonePadGeo, stonePadMat);
    stonePad.position.y = 0.04;
    stonePad.userData.hit = hit;
    plaza.add(stonePad);
    this.addWaterFountain(plaza, 0, 0.08, 0, 1.32, palette, hit);
    this.group.add(plaza);
    this.disposables.push(stonePadGeo, stonePadMat);
  }

  private addWaterFountain(
    parent: THREE.Group,
    x: number,
    y: number,
    z: number,
    scale: number,
    palette: (typeof ENVIRONMENT_PALETTES)[TimeOfDayPhase],
    hit?: RaycastHit,
  ) {
    const f = new THREE.Group();
    f.position.set(x, y, z);
    f.scale.setScalar(scale);

    const stoneMat = new THREE.MeshStandardMaterial({
      color: 0xcbd5e1,
      map: getSurfaceTexture('stone'),
      roughness: 0.86,
      metalness: 0.04,});
    const waterMat = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x0284c7,
      emissiveIntensity: palette.isDarkSky ? 0.65 : 0.25,
      roughness: 0.86,
      metalness: 0.04,});
    const dropMat = new THREE.MeshStandardMaterial({
      color: 0xe0f2fe,
      emissive: 0x7dd3fc,
      emissiveIntensity: 0.55,
      roughness: 0.86,
      metalness: 0.04,});

    const basinGeo = new THREE.CylinderGeometry(1.06, 1.16, 0.34, 12);
    const basin = new THREE.Mesh(basinGeo, stoneMat);
    basin.position.y = 0.17;
    if (hit) basin.userData.hit = hit;

    const rimGeo = new THREE.TorusGeometry(1.02, 0.09, 6, 12);
    rimGeo.rotateX(Math.PI / 2);
    const rim = new THREE.Mesh(rimGeo, stoneMat);
    rim.position.y = 0.35;

    const waterGeo = new THREE.CylinderGeometry(0.95, 0.95, 0.05, 12);
    const water = new THREE.Mesh(waterGeo, waterMat);
    water.position.y = 0.31;

    const stemGeo = new THREE.CylinderGeometry(0.18, 0.26, 0.72, 10);
    const stem = new THREE.Mesh(stemGeo, stoneMat);
    stem.position.y = 0.62;

    const bowlGeo = new THREE.CylinderGeometry(0.52, 0.26, 0.18, 10);
    const bowl = new THREE.Mesh(bowlGeo, stoneMat);
    bowl.position.y = 0.96;

    const upperWaterGeo = new THREE.CylinderGeometry(0.45, 0.45, 0.04, 10);
    const upperWater = new THREE.Mesh(upperWaterGeo, waterMat);
    upperWater.position.y = 1.04;

    const spireGeo = new THREE.CylinderGeometry(0.08, 0.13, 0.36, 8);
    const spire = new THREE.Mesh(spireGeo, stoneMat);
    spire.position.y = 1.2;

    f.add(basin, rim, water, stem, bowl, upperWater, spire);

    // 8 animated sparkling water droplets arcing outward from top nozzle into the basin
    const dropGeo = new THREE.SphereGeometry(0.055, 6, 6);
    for (let i = 0; i < 8; i++) {
      const drop = new THREE.Mesh(dropGeo, dropMat);
      drop.userData.noShadowCast = true;
      const angle = (i / 8) * Math.PI * 2;
      f.add(drop);
      this.fountainDrops.push({
        mesh: drop,
        angle,
        phase: (i % 4) * 0.25 + (i >= 4 ? 0.12 : 0),
        baseY: 1.36,
        maxRadius: 0.74,
        peakH: 0.42,
      });
    }

    parent.add(f);
    this.disposables.push(
      stoneMat,
      waterMat,
      dropMat,
      basinGeo,
      rimGeo,
      waterGeo,
      stemGeo,
      bowlGeo,
      upperWaterGeo,
      spireGeo,
      dropGeo,
    );
  }

  private mountScoutColony(palette: (typeof ENVIRONMENT_PALETTES)[TimeOfDayPhase]) {
    // East Gate Scout Colony District (x ∈ [154.0, 188.0], z ∈ [7.2, 20.8], centered at x=171, z=14)
    // 34x13.6 slate-stone outpost with Scout Avenue (z=14), N-S Gate Spine (x=171), emerald-teal
    // neon perimeter fence, arched SCOUT COLONY gateway, security booth & split south expansion gate.
    const sc = new THREE.Group();
    sc.position.set(SCOUT_COLONY_POS.x, SCOUT_COLONY_POS.y, SCOUT_COLONY_POS.z);

    const hit: RaycastHit = {
      type: 'billboard',
      id: 'scout-colony',
      label: 'Scout Colony',
      subtitle: 'Autonomous Scouts & Briefings Outpost (East Gate)',
    };

    const cw = 34.0;
    const cd = 13.6;
    const hw = cw / 2;
    const hd = cd / 2;

    const padGeo = new THREE.BoxGeometry(cw, 0.08, cd);
    const padMat = new THREE.MeshStandardMaterial({
      color: 0x1e3336,
      map: getSurfaceTexture('stone'),
      roughness: 0.86,
      metalness: 0.04,});
    const pad = new THREE.Mesh(padGeo, padMat);
    pad.position.y = 0.04;
    pad.userData.hit = hit;
    sc.add(pad);

    // Subtle emerald-teal evening plaza glow
    const glowGeo = new THREE.PlaneGeometry(18.0, 9.0);
    const glowMat = new THREE.MeshBasicMaterial({
      map: getRadialGlowTexture('rgba(20, 184, 166, 0.45)'),
      transparent: true,
      opacity: palette.isDarkSky ? 0.5 : 0.14,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    this.shopSpillMats.push(glowMat);
    const glow = new THREE.Mesh(glowGeo, glowMat);
    glow.rotation.x = -Math.PI / 2;
    glow.position.set(0, 0.1, 0);
    sc.add(glow);

    // East-West Scout Avenue (local z = 0 -> world 14.0) + central N-S Scout Gate Spine (local x = 0 -> world 171.0)
    const aveMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.86, metalness: 0.04 });
    const aveGeo = new THREE.BoxGeometry(cw - 1.4, 0.04, 1.9);
    const ave = new THREE.Mesh(aveGeo, aveMat);
    ave.position.set(0, 0.085, 0);
    const spineGeo = new THREE.BoxGeometry(2.3, 0.04, cd - 0.6);
    const spine = new THREE.Mesh(spineGeo, aveMat);
    spine.position.set(0, 0.085, 0);
    sc.add(ave, spine);

    // Sleek dark-slate architectural perimeter rails + warm-amber lantern posts (split at North & South expansion gates)
    const railMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.48, metalness: 0.45 });
    const trimMat = new THREE.MeshStandardMaterial({
      color: 0xf59e0b,
      emissive: 0xd97706,
      emissiveIntensity: palette.isDarkSky ? 0.82 : 0.2,
      roughness: 0.86,
      metalness: 0.04,});
    const postMat = new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.86, metalness: 0.04 });
    const sideLenN = hw - 1.85;
    const railNWGeo = new THREE.BoxGeometry(sideLenN, 0.07, 0.07);
    const railVGeo = new THREE.BoxGeometry(0.07, 0.07, cd);
    const postGeo = new THREE.BoxGeometry(0.16, 0.72, 0.16);
    const lampGeo = new THREE.SphereGeometry(0.11, 7, 7);

    const rNW = new THREE.Mesh(railNWGeo, railMat);
    rNW.position.set(-(1.85 + sideLenN / 2), 0.48, -hd);
    const rNE = new THREE.Mesh(railNWGeo, railMat);
    rNE.position.set(1.85 + sideLenN / 2, 0.48, -hd);
    const rW = new THREE.Mesh(railVGeo, railMat);
    rW.position.set(-hw, 0.48, 0);
    const rE = new THREE.Mesh(railVGeo, railMat);
    rE.position.set(hw, 0.48, 0);
    const rSW = new THREE.Mesh(railNWGeo, railMat);
    rSW.position.set(-(1.85 + sideLenN / 2), 0.48, hd);
    const rSE = new THREE.Mesh(railNWGeo, railMat);
    rSE.position.set(1.85 + sideLenN / 2, 0.48, hd);
    sc.add(rNW, rNE, rW, rE, rSW, rSE);

    for (const [px, pz] of [
      [-hw, -hd],
      [hw, -hd],
      [-hw, hd],
      [hw, hd],
      [-hw, 0],
      [hw, 0],
      [-9.0, -hd],
      [9.0, -hd],
      [-9.0, hd],
      [9.0, hd],
    ]) {
      const p = new THREE.Mesh(postGeo, postMat);
      p.position.set(px, 0.36, pz);
      const orb = new THREE.Mesh(lampGeo, trimMat);
      orb.position.set(px, 0.8, pz);
      sc.add(p, orb);
    }

    // Grand "SCOUT COLONY" entrance gateway facing North toward Main Boulevard
    const gatePillarGeo = new THREE.BoxGeometry(0.26, 2.55, 0.26);
    const gL = new THREE.Mesh(gatePillarGeo, postMat);
    gL.position.set(-1.85, 1.28, -hd);
    const gR = new THREE.Mesh(gatePillarGeo, postMat);
    gR.position.set(1.85, 1.28, -hd);
    const gateBeamGeo = new THREE.BoxGeometry(4.1, 0.2, 0.3);
    const gTop = new THREE.Mesh(gateBeamGeo, railMat);
    gTop.position.set(0, 2.55, -hd);
    sc.add(gL, gR, gTop);
    this.addFramedSignWithBrackets(
      sc,
      'SCOUT COLONY',
      '#042F2E',
      '#14B8A6',
      '#CCFBF1',
      3.05,
      0.6,
      [0, 2.98, -hd],
      hit,
      2.62,
      1.1,
    );
    this.addColonySecurityGate(
      sc,
      hd,
      trimMat,
      postMat,
      'scout',
      SCOUT_COLONY_POS.x,
      SCOUT_COLONY_POS.z - hd,
    );

    this.group.add(sc);
    this.disposables.push(
      padGeo,
      padMat,
      glowGeo,
      glowMat,
      aveMat,
      aveGeo,
      spineGeo,
      railMat,
      trimMat,
      postMat,
      railNWGeo,
      railVGeo,
      postGeo,
      lampGeo,
      gatePillarGeo,
      gateBeamGeo,
    );
  }

  private addColonySecurityGate(
    parent: THREE.Group,
    hd: number,
    accentMat: THREE.MeshStandardMaterial,
    postMat: THREE.MeshStandardMaterial,
    kind: 'minion' | 'bot' | 'scout',
    gateX: number,
    gateZ: number,
  ) {
    // Glass-windowed security guard booth + officer + striped animated boom barrier INSIDE colony entrance
    const booth = new THREE.Group();
    booth.position.set(-1.55, 0, -hd + 0.72);

    const wallMat = new THREE.MeshStandardMaterial({
      color: 0x334155,
      map: getSurfaceTexture('metal_panel'),
      roughness: 0.86,
      metalness: 0.04,});
    const glassMat = new THREE.MeshStandardMaterial({
      color: 0x93c5fd,
      transparent: true,
      opacity: 0.45,
      roughness: 0.86,
      metalness: 0.04,});
    const redMat = new THREE.MeshStandardMaterial({ color: 0xef4444, roughness: 0.86, metalness: 0.04 });
    const whiteMat = new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.86, metalness: 0.04 });
    const uniformMat = new THREE.MeshStandardMaterial({ color: 0x1e3a8a, roughness: 0.86, metalness: 0.04 });
    const skinMat = new THREE.MeshStandardMaterial({ color: 0xf1c27d, roughness: 0.86, metalness: 0.04 });

    const baseGeo = new THREE.BoxGeometry(1.05, 0.72, 1.05);
    const base = new THREE.Mesh(baseGeo, wallMat);
    base.position.y = 0.4;
    const winGeo = new THREE.BoxGeometry(0.95, 0.62, 0.95);
    const win = new THREE.Mesh(winGeo, glassMat);
    win.position.y = 1.06;
    const roofGeo = new THREE.BoxGeometry(1.25, 0.16, 1.25);
    const roof = new THREE.Mesh(roofGeo, postMat);
    roof.position.y = 1.44;
    const beaconGeo = new THREE.CylinderGeometry(0.11, 0.14, 0.16, 8);
    const beacon = new THREE.Mesh(beaconGeo, accentMat);
    beacon.position.y = 1.6;

    // Security officer silhouette visible through booth glass
    const gBodyGeo = new THREE.BoxGeometry(0.32, 0.36, 0.22);
    const gBody = new THREE.Mesh(gBodyGeo, uniformMat);
    gBody.position.y = 0.92;
    const gHeadGeo = new THREE.BoxGeometry(0.22, 0.22, 0.22);
    const gHead = new THREE.Mesh(gHeadGeo, skinMat);
    gHead.position.y = 1.2;
    const gCapGeo = new THREE.BoxGeometry(0.25, 0.07, 0.26);
    const gCap = new THREE.Mesh(gCapGeo, uniformMat);
    gCap.position.set(0, 1.33, 0.02);
    booth.add(base, win, roof, beacon, gBody, gHead, gCap);
    parent.add(booth);

    // Striped red/white boom barrier pivoted on the right gate post
    const housingGeo = new THREE.BoxGeometry(0.28, 0.78, 0.28);
    const housing = new THREE.Mesh(housingGeo, wallMat);
    housing.position.set(1.62, 0.42, -hd + 0.32);
    parent.add(housing);

    const armPivot = new THREE.Group();
    armPivot.position.set(1.52, 0.72, -hd + 0.32);
    const segGeo = new THREE.BoxGeometry(0.46, 0.075, 0.075);
    for (let i = 0; i < 6; i++) {
      const seg = new THREE.Mesh(segGeo, i % 2 === 0 ? redMat : whiteMat);
      seg.position.x = -0.26 - i * 0.46;
      armPivot.add(seg);
    }
    armPivot.rotation.z = 0; // Start closed; opens only when an agent/visitor approaches gate
    parent.add(armPivot);
    this.securityBarriers.push({ pivot: armPivot, kind, gateX, gateZ, lift: 0 });

    this.disposables.push(
      wallMat,
      glassMat,
      redMat,
      whiteMat,
      uniformMat,
      skinMat,
      baseGeo,
      winGeo,
      roofGeo,
      beaconGeo,
      gBodyGeo,
      gHeadGeo,
      gCapGeo,
      housingGeo,
      segGeo,
    );
  }

  private mountRoadsideBenches() {
    // Instanced wooden-slat & wrought-iron village benches along Boulevard & Uptown curbs
    // Placed strictly clear of crosswalks, driveways, bike racks, and streetlamps.
    const woodMat = new THREE.MeshStandardMaterial({
      color: 0x92400e,
      map: getSurfaceTexture('wood'),
      roughness: 0.86,
      metalness: 0.04,});
    const ironMat = new THREE.MeshStandardMaterial({
      color: 0x1e293b,
      map: getSurfaceTexture('metal_panel'),
      roughness: 0.86,
      metalness: 0.04,});
    const seatGeo = new THREE.BoxGeometry(1.1, 0.07, 0.36);
    const backGeo = new THREE.BoxGeometry(1.1, 0.28, 0.06);
    const legGeo = new THREE.BoxGeometry(0.08, 0.34, 0.34);

    const n = ROADSIDE_BENCHES.length;
    const seats = new THREE.InstancedMesh(seatGeo, woodMat, n);
    const backs = new THREE.InstancedMesh(backGeo, woodMat, n);
    const legs = new THREE.InstancedMesh(legGeo, ironMat, n * 2);
    const dummy = new THREE.Object3D();

    ROADSIDE_BENCHES.forEach(({ x, z, facingAngle: yaw }, i) => {
      const cos = Math.cos(yaw);
      const sin = Math.sin(yaw);
      // Local (lx, ly, lz) -> world: wx = x + lx*cos + lz*sin, wz = z - lx*sin + lz*cos
      dummy.position.set(x, 0.32, z);
      dummy.rotation.set(0, yaw, 0);
      dummy.updateMatrix();
      seats.setMatrixAt(i, dummy.matrix);

      // Backrest sits on the back edge (local lz = -0.16) and leans backward regardless of yaw
      dummy.position.set(x - 0.16 * sin, 0.5, z - 0.16 * cos);
      dummy.rotation.order = 'YXZ';
      dummy.rotation.set(-0.14, yaw, 0);
      dummy.updateMatrix();
      backs.setMatrixAt(i, dummy.matrix);
      dummy.rotation.order = 'XYZ';

      // Left & right iron end legs (local lx = ±0.44)
      for (let s = 0; s < 2; s++) {
        const lx = s === 0 ? -0.44 : 0.44;
        dummy.position.set(x + lx * cos, 0.17, z - lx * sin);
        dummy.rotation.set(0, yaw, 0);
        dummy.updateMatrix();
        legs.setMatrixAt(i * 2 + s, dummy.matrix);
      }
    });

    for (const m of [seats, backs, legs]) {
      m.instanceMatrix.needsUpdate = true;
      this.group.add(m);
    }
    this.disposables.push(woodMat, ironMat, seatGeo, backGeo, legGeo, seats, backs, legs);
  }

  private mountBoulevardFurniture() {
    // Civic architectural planters & dark-slate trash/recycling bins along Main Boulevard outer verge
    // Positioned at z = ±2.86 strictly outside footpaths (|z| ∈ [1.72, 2.52]), benches, parking & crosswalks.
    const slateMat = new THREE.MeshStandardMaterial({
      color: 0x334155,
      roughness: 0.55,
      metalness: 0.35,
    });
    const soilMat = new THREE.MeshStandardMaterial({ color: 0x3b2f26, roughness: 0.92 });
    const shrubMat = new THREE.MeshStandardMaterial({ color: 0x2d6a4f, roughness: 0.78 });
    const recycleAccentMat = new THREE.MeshStandardMaterial({ color: 0x0ea5e9, roughness: 0.45 });
    const lidMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.42, metalness: 0.45 });

    const planterPositions: ReadonlyArray<[number, number]> = [
      [-24.2, -2.86],
      [-6.5, -2.86],
      [6.5, -2.86],
      [21.2, -2.86],
      [-13.2, 2.86],
      [5.2, 2.86],
      [21.8, 2.86],
    ];
    const boxGeo = new THREE.BoxGeometry(0.76, 0.42, 0.56);
    const soilGeo = new THREE.BoxGeometry(0.66, 0.06, 0.46);
    const shrubGeo = new THREE.DodecahedronGeometry(0.28, 0);
    for (const [px, pz] of planterPositions) {
      const box = new THREE.Mesh(boxGeo, slateMat);
      box.position.set(px, 0.21, pz);
      const soil = new THREE.Mesh(soilGeo, soilMat);
      soil.position.set(px, 0.41, pz);
      const shrub = new THREE.Mesh(shrubGeo, shrubMat);
      shrub.scale.set(1.25, 0.85, 0.92);
      shrub.position.set(px, 0.58, pz);
      this.group.add(box, soil, shrub);
    }

    const binPositions: ReadonlyArray<[number, number]> = [
      [-20.8, -2.84],
      [3.8, -2.84],
      [16.6, -2.84],
      [-14.8, 2.84],
      [2.8, 2.84],
      [23.8, 2.84],
    ];
    const binGeo = new THREE.BoxGeometry(0.38, 0.62, 0.3);
    const lidGeo = new THREE.BoxGeometry(0.42, 0.08, 0.34);
    const bandGeo = new THREE.BoxGeometry(0.18, 0.08, 0.32);
    for (const [bx, bz] of binPositions) {
      const body = new THREE.Mesh(binGeo, slateMat);
      body.position.set(bx, 0.31, bz);
      const lid = new THREE.Mesh(lidGeo, lidMat);
      lid.position.set(bx, 0.65, bz);
      const band = new THREE.Mesh(bandGeo, recycleAccentMat);
      band.position.set(bx + 0.08, 0.52, bz);
      this.group.add(body, lid, band);
    }

    this.disposables.push(
      slateMat,
      soilMat,
      shrubMat,
      recycleAccentMat,
      lidMat,
      boxGeo,
      soilGeo,
      shrubGeo,
      binGeo,
      lidGeo,
      bandGeo,
    );
  }

  private mountCinema(palette: (typeof ENVIRONMENT_PALETTES)[TimeOfDayPhase]) {
    // Refined Neo-Civic Art-Deco Cinema on North-West Boulevard (facing South toward Boulevard)
    const cinema = new THREE.Group();
    cinema.position.set(CINEMA_POS.x, CINEMA_POS.y, CINEMA_POS.z);

    const hit: RaycastHit = {
      type: 'billboard',
      id: 'village-cinema',
      label: 'Grand Village Cinema',
      subtitle: 'Now Showing · Evening Screenings',
    };

    const wallGeo = new THREE.BoxGeometry(4.2, 2.8, 3.0);
    const wallMat = new THREE.MeshStandardMaterial({
      color: 0x262b38,
      map: getSurfaceTexture('stone'),
      bumpMap: getSurfaceBumpTexture('stucco'),
      bumpScale: 0.03,
      roughness: 0.72,
      metalness: 0.08,
    });
    const walls = new THREE.Mesh(wallGeo, wallMat);
    walls.position.y = 1.4;
    walls.userData.hit = hit;
    cinema.add(walls);

    // Stepped art-deco crown in brushed warm bronze
    const crownGeo = new THREE.BoxGeometry(2.6, 0.75, 0.5);
    const crownMat = new THREE.MeshStandardMaterial({ color: 0xc88a36, roughness: 0.42, metalness: 0.38 });
    const crown = new THREE.Mesh(crownGeo, crownMat);
    crown.position.set(0, 3.12, 1.32);
    cinema.add(crown);

    // Protruding marquee canopy in refined deep burgundy-slate + framed PBR "CINEMA" sign
    const canopyGeo = new THREE.BoxGeometry(3.2, 0.45, 1.0);
    const canopyMat = new THREE.MeshStandardMaterial({ color: 0x5c2630, roughness: 0.52, metalness: 0.2 });
    const canopy = new THREE.Mesh(canopyGeo, canopyMat);
    canopy.position.set(0, 1.95, 1.92);
    cinema.add(canopy);

    this.addFramedSignWithBrackets(
      cinema,
      'CINEMA',
      '#18181B',
      '#D97706',
      '#FEF3C7',
      2.4,
      0.55,
      [0, 2.0, 2.44],
      hit,
    );

    // Muted architectural entry runner + ticket foyer + twin movie poster lightboxes
    const carpetGeo = new THREE.BoxGeometry(1.3, 0.04, 1.15);
    const carpetMat = new THREE.MeshStandardMaterial({ color: 0x8c2d35, roughness: 0.85 });
    const carpet = new THREE.Mesh(carpetGeo, carpetMat);
    carpet.position.set(0, 0.03, 1.98);
    cinema.add(carpet);

    const winMat = new THREE.MeshStandardMaterial({
      color: palette.windowOnEmissive,
      emissive: palette.windowOnEmissive,
      emissiveIntensity: palette.windowOnIntensity,
      roughness: 0.86,
      metalness: 0.04,});
    this.shopWinMats.push(winMat);
    const foyerGeo = new THREE.BoxGeometry(1.2, 1.4, 0.08);
    const foyer = new THREE.Mesh(foyerGeo, winMat);
    foyer.position.set(0, 0.72, 1.52);
    const posterGeo = new THREE.BoxGeometry(0.68, 0.95, 0.08);
    const pL = new THREE.Mesh(posterGeo, winMat);
    pL.position.set(-1.35, 1.0, 1.52);
    const pR = new THREE.Mesh(posterGeo, winMat);
    pR.position.set(1.35, 1.0, 1.52);
    cinema.add(foyer, pL, pR);

    // Warm marquee spill decal
    const spillGeo = new THREE.PlaneGeometry(5.6, 4.6);
    const spillMat = new THREE.MeshBasicMaterial({
      map: getRadialGlowTexture('rgba(255, 200, 90, 0.56)'),
      transparent: true,
      opacity: palette.isDarkSky ? 0.62 : 0.16,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    this.shopSpillMats.push(spillMat);
    const spill = new THREE.Mesh(spillGeo, spillMat);
    spill.rotation.x = -Math.PI / 2;
    spill.position.set(0, 0.04, 2.0);
    cinema.add(spill);

    this.group.add(cinema);
    this.disposables.push(
      wallGeo,
      wallMat,
      crownGeo,
      crownMat,
      canopyGeo,
      canopyMat,
      carpetGeo,
      carpetMat,
      winMat,
      foyerGeo,
      posterGeo,
      spillGeo,
      spillMat,
    );
  }

  private mountClocktower(palette: (typeof ENVIRONMENT_PALETTES)[TimeOfDayPhase]) {
    // Charming Village Town Hall & Clocktower on North-East Boulevard
    const hall = new THREE.Group();
    hall.position.set(CLOCKTOWER_POS.x, CLOCKTOWER_POS.y, CLOCKTOWER_POS.z);

    const hit: RaycastHit = {
      type: 'billboard',
      id: 'village-clocktower',
      label: 'Town Hall & Clocktower',
      subtitle: 'Village Square · Civic Landmark',
    };

    const baseGeo = new THREE.BoxGeometry(3.2, 2.1, 2.4);
    const brickMat = new THREE.MeshStandardMaterial({
      color: 0x7c3f2c,
      map: getSurfaceTexture('brick'),
      roughness: 0.86,
      metalness: 0.04,});
    const base = new THREE.Mesh(baseGeo, brickMat);
    base.position.y = 1.05;
    base.userData.hit = hit;
    hall.add(base);

    const towerGeo = new THREE.BoxGeometry(1.5, 2.7, 1.5);
    const tower = new THREE.Mesh(towerGeo, brickMat);
    tower.position.set(0, 3.2, 0);
    tower.userData.hit = hit;
    hall.add(tower);

    const spireGeo = new THREE.ConeGeometry(1.18, 1.6, 4);
    const spireMat = new THREE.MeshStandardMaterial({
      color: 0x1e3a5f,
      map: getSurfaceTexture('shingles'),
      roughness: 0.86,
      metalness: 0.04,});
    const spire = new THREE.Mesh(spireGeo, spireMat);
    spire.position.set(0, 5.3, 0);
    spire.rotation.y = Math.PI / 4;
    hall.add(spire);

    const faceMat = new THREE.MeshStandardMaterial({
      color: 0xfef9e7,
      emissive: palette.windowOnEmissive,
      emissiveIntensity: palette.windowOnIntensity * 0.65,
      roughness: 0.86,
      metalness: 0.04,});
    this.clockFaceMat = faceMat;
    const faceGeo = new THREE.CylinderGeometry(0.52, 0.52, 0.08, 20);
    faceGeo.rotateX(Math.PI / 2);
    const clockFace = new THREE.Mesh(faceGeo, faceMat);
    clockFace.position.set(0, 3.65, 0.77);

    // Analog clock rim, 12/3/6/9 hour ticks, and live real-time hour/minute/second hands
    const rimGeo = new THREE.TorusGeometry(0.53, 0.045, 6, 20);
    const darkHandMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.86, metalness: 0.04 });
    const pinMat = new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.86, metalness: 0.04 });
    const rim = new THREE.Mesh(rimGeo, darkHandMat);
    rim.position.set(0, 3.65, 0.81);

    const tickGeo = new THREE.BoxGeometry(0.04, 0.1, 0.02);
    for (let t = 0; t < 4; t++) {
      const a = (t * Math.PI) / 2;
      const tick = new THREE.Mesh(tickGeo, darkHandMat);
      tick.position.set(Math.sin(a) * 0.42, 3.65 + Math.cos(a) * 0.42, 0.82);
      tick.rotation.z = -a;
      hall.add(tick);
    }

    const hourPivot = new THREE.Group();
    hourPivot.position.set(0, 3.65, 0.825);
    const hourHandGeo = new THREE.BoxGeometry(0.055, 0.27, 0.02);
    const hourHand = new THREE.Mesh(hourHandGeo, darkHandMat);
    hourHand.position.y = 0.11;
    hourPivot.add(hourHand);

    const minutePivot = new THREE.Group();
    minutePivot.position.set(0, 3.65, 0.835);
    const minuteHandGeo = new THREE.BoxGeometry(0.04, 0.39, 0.02);
    const minuteHand = new THREE.Mesh(minuteHandGeo, darkHandMat);
    minuteHand.position.y = 0.165;
    minutePivot.add(minuteHand);

    const pinGeo = new THREE.CylinderGeometry(0.04, 0.04, 0.04, 8);
    pinGeo.rotateX(Math.PI / 2);
    const pin = new THREE.Mesh(pinGeo, pinMat);
    pin.position.set(0, 3.65, 0.845);

    this.clockHourPivot = hourPivot;
    this.clockMinutePivot = minutePivot;
    const initAngles = computeAnalogClockAnglesForHour(resolveCityClock('auto').hour);
    hourPivot.rotation.z = initAngles.hourZ;
    minutePivot.rotation.z = initAngles.minuteZ;

    const doorGeo = new THREE.BoxGeometry(0.75, 1.2, 0.08);
    const door = new THREE.Mesh(doorGeo, faceMat);
    door.position.set(0, 0.62, 1.22);
    hall.add(clockFace, rim, hourPivot, minutePivot, pin, door);

    this.group.add(hall);
    this.disposables.push(
      baseGeo,
      brickMat,
      towerGeo,
      spireGeo,
      spireMat,
      faceMat,
      faceGeo,
      rimGeo,
      darkHandMat,
      pinMat,
      tickGeo,
      hourHandGeo,
      minuteHandGeo,
      pinGeo,
      doorGeo,
    );
  }

  private mountTownspeople() {
    // 5 Boulevard townspeople + 2 Office Campus visitors walking in/out of the Office gate & greeting ("Hi!", "Morning!")
    const skinMat = new THREE.MeshStandardMaterial({ color: 0xf1c27d, roughness: 0.86, metalness: 0.04 });
    const pantsMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.86, metalness: 0.04 });
    const legGeo = new THREE.BoxGeometry(0.11, 0.36, 0.11);
    const torsoGeo = new THREE.BoxGeometry(0.34, 0.44, 0.22);
    const armGeo = new THREE.BoxGeometry(0.1, 0.36, 0.1);
    const headGeo = new THREE.BoxGeometry(0.28, 0.28, 0.28);
    const hairGeo = new THREE.BoxGeometry(0.3, 0.1, 0.3);
    const greetings = ['Hi!', 'Hey!', 'Morning!', 'Hello!', 'Coffee?'];
    const greetTextures = greetings.map((g) => createSpeechBubbleTexture(g));
    this.disposables.push(skinMat, pantsMat, legGeo, torsoGeo, armGeo, headGeo, hairGeo, ...greetTextures);

    const specs: Array<{
      shirt: number;
      hair: number;
      laneZ: number;
      minX: number;
      maxX: number;
      startX: number;
      speed: number;
      scale: number;
      officeVisitor?: boolean;
    }> = [
      // Ambient townspeople use muted urban palettes & slightly smaller scale so real AI Agents stand out
      { shirt: 0x64748b, hair: 0x1e293b, laneZ: 2.12, minX: -36, maxX: 36, startX: -11, speed: 1.35, scale: 0.82 },
      { shirt: 0x475569, hair: 0x78350f, laneZ: -2.12, minX: -36, maxX: 38, startX: 6, speed: 1.15, scale: 0.84 },
      { shirt: 0x78716c, hair: 0x334155, laneZ: 2.12, minX: -32, maxX: 34, startX: 14, speed: 1.55, scale: 0.8 },
      { shirt: 0x52525b, hair: 0x451a03, laneZ: -2.12, minX: -34, maxX: 28, startX: -17, speed: 1.25, scale: 0.83 },
      { shirt: 0x4b5563, hair: 0x111827, laneZ: 2.12, minX: -30, maxX: 22, startX: -3, speed: 1.65, scale: 0.74 },
      // Far-West Grand Memory Library scholar strolling the south footpath
      { shirt: 0x5b5b7a, hair: 0x1e293b, laneZ: 2.12, minX: -86.0, maxX: -70.0, startX: -78.0, speed: 1.05, scale: 0.82 },
      // East-Bank & Homevale Family City neighbors strolling along the Homevale south footpath
      { shirt: 0x78716c, hair: 0x451a03, laneZ: 2.12, minX: 100.5, maxX: 126.0, startX: 108.0, speed: 1.15, scale: 0.82 },
      { shirt: 0x4e657a, hair: 0x1e293b, laneZ: 2.12, minX: 102.0, maxX: 125.0, startX: 120.0, speed: 1.08, scale: 0.8 },
      // Minion Valley residents strolling Avenue 1 (z=28.0), Avenue 2 (z=36.2) & South Park Lane (z=7.35)
      { shirt: 0x6b6280, hair: 0x1e293b, laneZ: 28.0, minX: -31.5, maxX: -8.5, startX: -24.5, speed: 1.15, scale: 0.78 },
      { shirt: 0x4f687a, hair: 0x78350f, laneZ: 36.2, minX: -31.0, maxX: -9.0, startX: -14.0, speed: 1.1, scale: 0.78 },
      { shirt: 0x4d6b5d, hair: 0x451a03, laneZ: 7.35, minX: -15.0, maxX: 12.0, startX: -2.0, speed: 1.25, scale: 0.82 },
      // Bot Residential Heights residents strolling Bot Avenue 1 (z=26.2) & Bot Avenue 2 (z=35.4)
      { shirt: 0x4a6578, hair: 0x1e293b, laneZ: 26.2, minX: 46.0, maxX: 66.0, startX: 50.5, speed: 1.2, scale: 0.82 },
      { shirt: 0x4b6b6b, hair: 0x78350f, laneZ: 35.4, minX: 46.0, maxX: 66.0, startX: 60.5, speed: 1.15, scale: 0.8 },
      // 2 Office Campus visitors walking in & out of the Office Campus gate and saying Hi!
      { shirt: 0x475569, hair: 0x1e293b, laneZ: OFFICE_DOOR_POS.z, minX: OFFICE_CENTER.x - 0.5, maxX: OFFICE_CENTER.x - 0.5, startX: OFFICE_CENTER.x - 0.5, speed: 1.25, scale: 0.84, officeVisitor: true },
      { shirt: 0x57534e, hair: 0x451a03, laneZ: OFFICE_DOOR_POS.z, minX: OFFICE_CENTER.x + 0.5, maxX: OFFICE_CENTER.x + 0.5, startX: OFFICE_CENTER.x + 0.5, speed: 1.15, scale: 0.82, officeVisitor: true },
    ];

    specs.forEach((s, idx) => {
      const g = new THREE.Group();
      const shirtMat = new THREE.MeshStandardMaterial({ color: s.shirt, roughness: 0.86, metalness: 0.04 });
      const hairMat = new THREE.MeshStandardMaterial({ color: s.hair, roughness: 0.86, metalness: 0.04 });
      const bubbleMat = new THREE.SpriteMaterial({
        map: greetTextures[idx % greetTextures.length],
        transparent: true,
        depthTest: false,
      });
      this.disposables.push(shirtMat, hairMat, bubbleMat);

      const legL = new THREE.Mesh(legGeo, pantsMat);
      legL.position.set(-0.08, 0.18, 0);
      const legR = new THREE.Mesh(legGeo, pantsMat);
      legR.position.set(0.08, 0.18, 0);
      const torso = new THREE.Mesh(torsoGeo, shirtMat);
      torso.position.y = 0.58;
      const armL = new THREE.Mesh(armGeo, shirtMat);
      armL.position.set(-0.23, 0.58, 0);
      const armR = new THREE.Mesh(armGeo, shirtMat);
      armR.position.set(0.23, 0.58, 0);
      const head = new THREE.Mesh(headGeo, skinMat);
      head.position.y = 0.95;
      const hair = new THREE.Mesh(hairGeo, hairMat);
      hair.position.set(0, 1.1, 0);

      const greetBubble = new THREE.Sprite(bubbleMat);
      greetBubble.position.set(0, 1.55, 0);
      greetBubble.scale.set(1.1, 0.44, 1);
      greetBubble.visible = false;

      g.add(legL, legR, torso, armL, armR, head, hair, greetBubble);
      g.scale.setScalar(s.scale);
      const initZ = s.officeVisitor ? (idx % 2 === 0 ? -1.1 : -3.8) : s.laneZ;
      g.position.set(s.startX, 0.05, initZ);
      this.group.add(g);

      this.townspeople.push({
        group: g,
        armL,
        armR,
        legL,
        legR,
        laneZ: s.laneZ,
        minX: s.minX,
        maxX: s.maxX,
        x: s.startX,
        dir: idx % 2 === 0 ? 1 : -1,
        speed: s.speed,
        pauseSec: 0,
        phase: idx * 1.4,
        greetBubble,
        greetTimer: 0,
        greetCooldown: 0,
        officeVisitor: s.officeVisitor,
        zPos: initZ,
        zDir: idx % 2 === 0 ? -1 : 1,
      });
    });
  }

  private mountRoadTraffic() {
    // 6 Realistic 2.05m City Cars + 2 Motorbikes cruising Boulevard, City Loop & East-Bank Ave
    const tireMat = new THREE.MeshStandardMaterial({ color: 0x111827, roughness: 0.85, metalness: 0.05 });
    const hubMat = new THREE.MeshStandardMaterial({ color: 0x94a3b8, roughness: 0.3, metalness: 0.72 });
    const bumperMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.55, metalness: 0.25 });
    const wheelWellMat = new THREE.MeshStandardMaterial({ color: 0x090d16, roughness: 0.9 });
    const carWindshieldMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.14, metalness: 0.48 });
    const headLightMat = new THREE.MeshStandardMaterial({
      color: 0xfef08a,
      emissive: 0xfef08a,
      emissiveIntensity: 0.15,
      roughness: 0.86,
      metalness: 0.04,});
    const tailLightMat = new THREE.MeshStandardMaterial({
      color: 0xef4444,
      emissive: 0xef4444,
      emissiveIntensity: 0.22,
      roughness: 0.86,
      metalness: 0.04,});
    this.headLightMat = headLightMat;
    this.tailLightMat = tailLightMat;

    // 2.05m realistic sedan proportions: lower body, hood/trunk deck, sloped cabin, bumpers, wheel wells, spinning wheels
    const carBodyGeo = new THREE.BoxGeometry(2.05, 0.34, 0.94);
    const carCabinGeo = new THREE.BoxGeometry(0.96, 0.34, 0.82);
    const carRoofGeo = new THREE.BoxGeometry(0.92, 0.07, 0.78);
    const windshieldGeo = new THREE.BoxGeometry(0.36, 0.06, 0.78);
    const bumperGeo = new THREE.BoxGeometry(0.12, 0.15, 0.96);
    const wheelWellGeo = new THREE.BoxGeometry(0.42, 0.2, 0.14);
    const wheelRadius = 0.17;
    const wheelTireGeo = new THREE.CylinderGeometry(wheelRadius, wheelRadius, 0.13, 12);
    wheelTireGeo.rotateX(Math.PI / 2);
    const wheelSpokeGeo = new THREE.BoxGeometry(0.22, 0.04, 0.145);
    const headLampGeo = new THREE.BoxGeometry(0.06, 0.11, 0.2);
    const tailLampGeo = new THREE.BoxGeometry(0.06, 0.11, 0.22);
    this.disposables.push(
      tireMat,
      hubMat,
      bumperMat,
      wheelWellMat,
      carWindshieldMat,
      headLightMat,
      tailLightMat,
      carBodyGeo,
      carCabinGeo,
      carRoofGeo,
      windshieldGeo,
      bumperGeo,
      wheelWellGeo,
      wheelTireGeo,
      wheelSpokeGeo,
      headLampGeo,
      tailLampGeo,
    );

    // Boulevard cars enter & emerge cleanly inside the West/East Highway Tunnels (-104 .. +140);
    // City Loop car cruises Uptown Ave -> East Cross St -> South Park Lane -> West Cross St;
    // East-Bank Commuter cruises East-Bank Ave connecting Harbor Heights, Homevale & Riverside Bot Town!
    const [tunnelWestX, tunnelEastX] = HIGHWAY_TUNNEL_XS;
    const cityLoopWaypoints: ReadonlyArray<{ x: number; z: number }> = [
      { x: 13.2, z: -8.2 },
      { x: 13.2, z: 8.6 },
      { x: -14.2, z: 8.6 },
      { x: -14.2, z: -8.2 },
    ];
    const eastBankLoopWaypoints: ReadonlyArray<{ x: number; z: number }> = [
      { x: 98.4, z: -3.8 },
      { x: 98.4, z: 38.5 },
      { x: 97.6, z: 38.5 },
      { x: 97.6, z: -3.8 },
    ];
    const carConfigs: Array<{
      color: number;
      laneZ: number;
      startX: number;
      dir: 1 | -1;
      speed: number;
      minX: number;
      maxX: number;
      loopWaypoints?: ReadonlyArray<{ x: number; z: number }>;
      loopIdx?: number;
    }> = [
      { color: 0xb91c1c, laneZ: 0.65, startX: -68, dir: 1, speed: 7.4, minX: tunnelWestX, maxX: tunnelEastX },
      { color: 0x0f766e, laneZ: 0.65, startX: 46, dir: 1, speed: 6.8, minX: tunnelWestX, maxX: tunnelEastX },
      { color: 0x2563eb, laneZ: -0.65, startX: 92, dir: -1, speed: 7.6, minX: tunnelWestX, maxX: tunnelEastX },
      { color: 0xe2e8f0, laneZ: -0.65, startX: -24, dir: -1, speed: 7.0, minX: tunnelWestX, maxX: tunnelEastX },
      {
        color: 0xd97706,
        laneZ: -8.2,
        startX: -12,
        dir: 1,
        speed: 4.4,
        minX: -14.2,
        maxX: 13.2,
        loopWaypoints: cityLoopWaypoints,
        loopIdx: 0,
      },
      {
        color: 0x0284c7,
        laneZ: 0,
        startX: 98.4,
        dir: 1,
        speed: 4.6,
        minX: 97.6,
        maxX: 98.4,
        loopWaypoints: eastBankLoopWaypoints,
        loopIdx: 1,
      },
    ];

    for (const cfg of carConfigs) {
      const car = new THREE.Group();
      const paintMat = new THREE.MeshStandardMaterial({ color: cfg.color, roughness: 0.28, metalness: 0.34 });
      // Per-car brake-light material that brightens when slowing or stopped at red lights/traffic
      const brakeLightMat = new THREE.MeshStandardMaterial({
        color: 0xef4444,
        emissive: 0xef4444,
        emissiveIntensity: 0.22,
        roughness: 0.25,
      });
      this.disposables.push(paintMat, brakeLightMat);

      const body = new THREE.Mesh(carBodyGeo, paintMat);
      body.position.y = 0.34;
      const cabin = new THREE.Mesh(carCabinGeo, carWindshieldMat);
      cabin.position.set(-0.08, 0.66, 0);
      const roofCap = new THREE.Mesh(carRoofGeo, paintMat);
      roofCap.position.set(-0.08, 0.85, 0);
      // Sloped front windshield & rear fastback window for realistic sedan silhouette
      const frontGlass = new THREE.Mesh(windshieldGeo, carWindshieldMat);
      frontGlass.position.set(0.49, 0.64, 0);
      frontGlass.rotation.z = -0.74;
      const rearGlass = new THREE.Mesh(windshieldGeo, carWindshieldMat);
      rearGlass.position.set(-0.65, 0.64, 0);
      rearGlass.rotation.z = 0.74;

      // Front & rear dark graphite bumpers
      const frontBumper = new THREE.Mesh(bumperGeo, bumperMat);
      frontBumper.position.set(1.03, 0.22, 0);
      const rearBumper = new THREE.Mesh(bumperGeo, bumperMat);
      rearBumper.position.set(-1.03, 0.22, 0);

      for (const lz of [-0.31, 0.31]) {
        const hl = new THREE.Mesh(headLampGeo, headLightMat);
        hl.position.set(1.03, 0.38, lz);
        const tl = new THREE.Mesh(tailLampGeo, brakeLightMat);
        tl.position.set(-1.03, 0.38, lz);
        car.add(hl, tl);
      }

      // Wheel wells + 4 spinning wheels with metallic hubcap spokes
      const wheels: THREE.Object3D[] = [];
      for (const [wx, wz] of [
        [0.64, 0.45],
        [0.64, -0.45],
        [-0.64, 0.45],
        [-0.64, -0.45],
      ]) {
        const well = new THREE.Mesh(wheelWellGeo, wheelWellMat);
        well.position.set(wx, 0.22, wz * 0.94);
        car.add(well);

        const wheelPivot = new THREE.Group();
        wheelPivot.position.set(wx, wheelRadius, wz);
        const tire = new THREE.Mesh(wheelTireGeo, tireMat);
        const spoke = new THREE.Mesh(wheelSpokeGeo, hubMat);
        wheelPivot.add(tire, spoke);
        car.add(wheelPivot);
        wheels.push(wheelPivot);
      }

      car.add(body, cabin, roofCap, frontGlass, rearGlass, frontBumper, rearBumper);
      const initYaw = cfg.dir > 0 ? 0 : Math.PI;
      car.position.set(cfg.startX, 0.04, cfg.laneZ);
      car.rotation.y = initYaw;
      this.group.add(car);
      this.roadTraffic.push({
        group: car,
        ...cfg,
        x: cfg.startX,
        currentSpeed: cfg.speed,
        yaw: initYaw,
        wheels,
        wheelRadius,
        brakeLightMat,
      });
    }

    // 2 Zippy Motorbikes with rider helmets & spinning wheels cruising Boulevard lanes
    const motoBodyGeo = new THREE.BoxGeometry(1.02, 0.3, 0.24);
    const motoRiderGeo = new THREE.BoxGeometry(0.28, 0.42, 0.24);
    const helmetGeo = new THREE.SphereGeometry(0.14, 7, 7);
    this.disposables.push(motoBodyGeo, motoRiderGeo, helmetGeo);
    const motoConfigs: Array<{ color: number; laneZ: number; startX: number; dir: 1 | -1; speed: number; minX: number; maxX: number }> = [
      { color: 0x10b981, laneZ: 0.68, startX: 12, dir: 1, speed: 8.8, minX: tunnelWestX, maxX: tunnelEastX },
      { color: 0x6366f1, laneZ: -0.68, startX: -14, dir: -1, speed: 8.5, minX: tunnelWestX, maxX: tunnelEastX },
    ];
    for (const mc of motoConfigs) {
      const moto = new THREE.Group();
      const mMat = new THREE.MeshStandardMaterial({ color: mc.color, roughness: 0.35, metalness: 0.28 });
      const motoBrakeMat = new THREE.MeshStandardMaterial({
        color: 0xef4444,
        emissive: 0xef4444,
        emissiveIntensity: 0.22,
      });
      this.disposables.push(mMat, motoBrakeMat);
      const body = new THREE.Mesh(motoBodyGeo, mMat);
      body.position.y = 0.28;
      const wF = new THREE.Group();
      wF.position.set(0.4, wheelRadius, 0);
      wF.add(new THREE.Mesh(wheelTireGeo, tireMat), new THREE.Mesh(wheelSpokeGeo, hubMat));
      const wB = new THREE.Group();
      wB.position.set(-0.4, wheelRadius, 0);
      wB.add(new THREE.Mesh(wheelTireGeo, tireMat), new THREE.Mesh(wheelSpokeGeo, hubMat));
      const rider = new THREE.Mesh(motoRiderGeo, tireMat);
      rider.position.set(-0.08, 0.56, 0);
      const helmet = new THREE.Mesh(helmetGeo, mMat);
      helmet.position.set(-0.04, 0.86, 0);
      const hl = new THREE.Mesh(headLampGeo, headLightMat);
      hl.position.set(0.52, 0.38, 0);
      const tl = new THREE.Mesh(tailLampGeo, motoBrakeMat);
      tl.scale.set(0.8, 0.7, 0.6);
      tl.position.set(-0.52, 0.34, 0);
      moto.add(body, wF, wB, rider, helmet, hl, tl);
      const initYaw = mc.dir > 0 ? 0 : Math.PI;
      moto.position.set(mc.startX, 0.04, mc.laneZ);
      moto.rotation.y = initYaw;
      this.group.add(moto);
      this.roadTraffic.push({
        group: moto,
        ...mc,
        x: mc.startX,
        currentSpeed: mc.speed,
        yaw: initYaw,
        wheels: [wF, wB],
        wheelRadius,
        brakeLightMat: motoBrakeMat,
      });
    }
  }

  /** Synchronized 4-way Cyber Traffic Signals at Main Boulevard's 3 major cross-street intersections. */
  private mountTrafficSignals() {
    const poleMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.42, metalness: 0.55 });
    const basePlateMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.48, metalness: 0.65 });
    const housingMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.5, metalness: 0.4 });
    const ewRed = new THREE.MeshBasicMaterial({ color: 0x3b1111 });
    const ewYellow = new THREE.MeshBasicMaterial({ color: 0x3b2d0d });
    const ewGreen = new THREE.MeshBasicMaterial({ color: 0x22c55e });
    const nsRed = new THREE.MeshBasicMaterial({ color: 0xef4444 });
    const nsYellow = new THREE.MeshBasicMaterial({ color: 0x3b2d0d });
    const nsGreen = new THREE.MeshBasicMaterial({ color: 0x0f3b1e });
    this.signalMats = { ewRed, ewYellow, ewGreen, nsRed, nsYellow, nsGreen };

    const basePlateGeo = new THREE.BoxGeometry(0.36, 0.06, 0.36);
    const baseCollarGeo = new THREE.CylinderGeometry(0.11, 0.14, 0.18, 8);
    const poleGeo = new THREE.CylinderGeometry(0.06, 0.085, 3.25, 8);
    const armGeo = new THREE.BoxGeometry(1.55, 0.075, 0.075);
    const boxGeo = new THREE.BoxGeometry(0.24, 0.64, 0.24);
    const lensGeo = new THREE.SphereGeometry(0.078, 8, 6);
    const ewVisorGeo = new THREE.BoxGeometry(0.13, 0.025, 0.16);
    const nsVisorGeo = new THREE.BoxGeometry(0.16, 0.025, 0.13);
    this.disposables.push(
      poleMat,
      basePlateMat,
      housingMat,
      ewRed,
      ewYellow,
      ewGreen,
      nsRed,
      nsYellow,
      nsGreen,
      basePlateGeo,
      baseCollarGeo,
      poleGeo,
      armGeo,
      boxGeo,
      lensGeo,
      ewVisorGeo,
      nsVisorGeo,
    );

    const intersectionXs = [-14.2, 13.2, 98.0];
    this.trafficSignalsGroup.name = 'traffic-signals';
    for (const ix of intersectionXs) {
      // Diagonal NE & SW curb corners (cleanly outside boulevard z=±1.55 and cross-street x=ix±1.15)
      const corners: Array<{ x: number; z: number; armDirX: number; armDirZ: number }> = [
        { x: ix + 1.85, z: -2.25, armDirX: -1, armDirZ: 1 },
        { x: ix - 1.85, z: 2.25, armDirX: 1, armDirZ: -1 },
      ];
      for (const c of corners) {
        const mast = new THREE.Group();
        mast.position.set(c.x, 0, c.z);

        // Cast-iron bolted pole base plate + collar
        const basePlate = new THREE.Mesh(basePlateGeo, basePlateMat);
        basePlate.position.y = 0.03;
        const baseCollar = new THREE.Mesh(baseCollarGeo, basePlateMat);
        baseCollar.position.y = 0.14;
        const pole = new THREE.Mesh(poleGeo, poleMat);
        pole.position.y = 1.625;
        mast.add(basePlate, baseCollar, pole);

        // Overhanging arm extending inward over Main Boulevard lane
        const arm = new THREE.Mesh(armGeo, poleMat);
        arm.position.set(c.armDirX * 0.72, 3.12, 0);
        mast.add(arm);

        // E-W signal head (faces East/West boulevard traffic) with dark glare visors over each lens
        const ewHead = new THREE.Mesh(boxGeo, housingMat);
        ewHead.position.set(c.armDirX * 1.15, 2.86, 0);
        mast.add(ewHead);
        const ewLenses: Array<[number, THREE.MeshBasicMaterial]> = [
          [0.19, ewRed],
          [0, ewYellow],
          [-0.19, ewGreen],
        ];
        for (const [ly, mat] of ewLenses) {
          for (const sideX of [-0.11, 0.11]) {
            const lens = new THREE.Mesh(lensGeo, mat);
            lens.position.set(c.armDirX * 1.15 + sideX, 2.86 + ly, 0);
            const visor = new THREE.Mesh(ewVisorGeo, housingMat);
            visor.position.set(c.armDirX * 1.15 + sideX * 1.45, 2.86 + ly + 0.072, 0);
            visor.rotation.z = sideX > 0 ? -0.18 : 0.18;
            mast.add(lens, visor);
          }
        }

        // N-S signal head (mounted on pole facing North/South cross-street traffic) with dark visors
        const nsHead = new THREE.Mesh(boxGeo, housingMat);
        nsHead.position.set(0, 2.65, c.armDirZ * 0.2);
        mast.add(nsHead);
        const nsLenses: Array<[number, THREE.MeshBasicMaterial]> = [
          [0.19, nsRed],
          [0, nsYellow],
          [-0.19, nsGreen],
        ];
        for (const [ly, mat] of nsLenses) {
          for (const sideZ of [-0.11, 0.11]) {
            const lens = new THREE.Mesh(lensGeo, mat);
            lens.position.set(0, 2.65 + ly, c.armDirZ * 0.2 + sideZ);
            const visor = new THREE.Mesh(nsVisorGeo, housingMat);
            visor.position.set(0, 2.65 + ly + 0.072, c.armDirZ * 0.2 + sideZ * 1.45);
            visor.rotation.x = sideZ > 0 ? 0.18 : -0.18;
            mast.add(lens, visor);
          }
        }

        this.trafficSignalsGroup.add(mast);
      }
    }
    this.group.add(this.trafficSignalsGroup);
  }

  onEnvironment(phase: TimeOfDayPhase) {
    const p = ENVIRONMENT_PALETTES[phase];
    this.isDarkSky = p.isDarkSky;
    const isEvening = phase === 'dusk';
    const isNightClosed = phase === 'night';
    for (const m of this.shopWinMats) {
      if (isNightClosed) {
        // Shops close for the night -> interior lights off while streetlamps stay bright
        m.color.setHex(p.windowOffColor);
        m.emissive.setHex(p.windowOffColor);
        m.emissiveIntensity = 0.08;
      } else {
        m.color.setHex(p.windowOnEmissive);
        m.emissive.setHex(p.windowOnEmissive);
        m.emissiveIntensity = isEvening ? 1.95 : p.windowOnIntensity;
      }
    }
    for (const s of this.shopSpillMats) {
      s.opacity = isEvening ? 0.58 : isNightClosed ? 0.06 : 0.0;
    }
    const signEmissive = phase === 'day' ? 0.18 : phase === 'dawn' ? 0.45 : isEvening ? 0.85 : 0.72;
    for (const sm of this.signFaceMats) {
      sm.emissiveIntensity = signEmissive;
    }
    if (this.headLightMat) {
      this.headLightMat.emissiveIntensity = p.isDarkSky ? 1.2 : 0.15;
    }
    if (this.tailLightMat) {
      this.tailLightMat.emissiveIntensity = p.isDarkSky ? 1.0 : 0.22;
    }
    if (this.clockFaceMat) {
      this.clockFaceMat.emissive.setHex(p.windowOnEmissive);
      this.clockFaceMat.emissiveIntensity = isEvening ? 1.35 : isNightClosed ? 0.75 : p.windowOnIntensity * 0.65;
    }
    if (this.fairyBulbMat) {
      this.fairyBulbMat.emissiveIntensity = isEvening ? 2.1 : isNightClosed ? 0.55 : 0.35;
    }
    // Daytime ambient townspeople & Office Campus visitors go home to sleep at night
    for (const tp of this.townspeople) {
      tp.group.visible = !isNightClosed;
    }
    // Thin road traffic by half at night so late hours feel calmer while keeping a few lit cars cruising
    this.roadTraffic.forEach((veh, idx) => {
      veh.group.visible = !isNightClosed || idx % 2 === 0;
    });
  }

  update(dt: number, elapsed: number, snapshot?: VillageWorldSnapshot) {
    // Sync Watchtower analog clock hands to the live 10-minute seasonal CityClock
    const tickBucket = Math.floor(elapsed * 4);
    if (
      tickBucket !== this.lastClockSec &&
      this.clockHourPivot &&
      this.clockMinutePivot
    ) {
      this.lastClockSec = tickBucket;
      const city = resolveCityClock(snapshot?.skyMode ?? 'auto', new Date(), {
        dramaticSeasons: snapshot?.dramaticSeasons,
      });
      const angles = computeAnalogClockAnglesForHour(city.hour);
      this.clockHourPivot.rotation.z = angles.hourZ;
      this.clockMinutePivot.rotation.z = angles.minuteZ;
    }

    // Open colony security boom barriers ONLY when an agent or townsperson is crossing the gate
    for (const b of this.securityBarriers) {
      let someoneCrossing = this.gateOpenByKind[b.kind];
      if (!someoneCrossing) {
        for (const tp of this.townspeople) {
          if (Math.hypot(tp.group.position.x - b.gateX, tp.group.position.z - b.gateZ) < 2.2) {
            someoneCrossing = true;
            break;
          }
        }
      }
      const targetLift = someoneCrossing ? 1 : 0;
      b.lift += (targetLift - b.lift) * Math.min(1, dt * 6.5);
      b.pivot.rotation.z = -b.lift * 1.22;
    }

    // Animate sparkling parabolic water arcs on all Cyber City water fountains
    for (const d of this.fountainDrops) {
      const t = (elapsed * 0.95 + d.phase) % 1.0;
      const r = t * d.maxRadius;
      const arcY = d.baseY + 4 * d.peakH * t * (1 - t) - t * t * 1.05;
      d.mesh.position.set(Math.cos(d.angle) * r, Math.max(0.33, arcY), Math.sin(d.angle) * r);
    }

    // Swings & seesaw actively swing when an agent is playing at the Playground, smoothly damping to rest when empty!
    const targetEnergy = this.playgroundOccupied ? 1.0 : 0.04;
    this.swingEnergy += (targetEnergy - this.swingEnergy) * Math.min(1, dt * 2.5);
    if (this.swingLeft) this.swingLeft.rotation.x = Math.sin(elapsed * 2.6) * 0.34 * this.swingEnergy;
    if (this.swingRight) this.swingRight.rotation.x = Math.sin(elapsed * 2.6 + 1.4) * 0.28 * this.swingEnergy;
    if (this.seesawBeam) this.seesawBeam.rotation.z = Math.sin(elapsed * 1.9) * 0.22 * this.swingEnergy;

    // Animate ambient townspeople + Office Campus visitors walking in/out & waving "Hi!"
    for (const p of this.townspeople) {
      if (p.greetTimer > 0) {
        p.greetTimer -= dt;
        p.greetBubble.visible = p.greetTimer > 0;
      }
      if (p.greetCooldown > 0) p.greetCooldown -= dt;

      if (p.pauseSec > 0) {
        p.pauseSec -= dt;
        p.armL.rotation.x = 0;
        p.armR.rotation.x = p.greetTimer > 0 ? -2.2 + Math.sin(elapsed * 12) * 0.35 : 0;
        p.legL.rotation.x = 0;
        p.legR.rotation.x = 0;
        continue;
      }

      if (p.officeVisitor && p.zPos !== undefined && p.zDir !== undefined) {
        // Walk cleanly in & out of the Office Campus front gate with randomized dwell times
        p.zPos += p.zDir * p.speed * dt;
        if (p.zPos <= OFFICE_CENTER.z + 0.2) {
          p.zPos = OFFICE_CENTER.z + 0.2;
          p.zDir = 1;
          p.pauseSec = 2.0 + Math.random() * 5.0;
        } else if (p.zPos >= -1.85) {
          p.zPos = -1.85;
          p.zDir = -1;
          p.pauseSec = 1.5 + Math.random() * 4.0;
        }
        const baseY = p.zPos < -2.2 ? 0.28 : 0.05;
        p.group.position.set(
          p.x + (p.sidestepOffset ?? 0),
          baseY + Math.abs(Math.sin(elapsed * 9.5 + p.phase)) * 0.05,
          p.zPos,
        );
        p.group.rotation.y = p.zDir > 0 ? 0 : Math.PI;
      } else {
        p.x += p.dir * p.speed * dt;
        if (p.x >= p.maxX) {
          p.x = p.maxX;
          p.dir = -1;
          p.pauseSec = 1.2 + Math.random() * 3.8;
        } else if (p.x <= p.minX) {
          p.x = p.minX;
          p.dir = 1;
          p.pauseSec = 1.2 + Math.random() * 3.8;
        } else if (Math.random() < dt * 0.05) {
          // Occasional organic mid-stroll pause to look around or window-shop
          p.pauseSec = 1.0 + Math.random() * 2.5;
        }
        p.group.position.set(
          p.x,
          0.05 + Math.abs(Math.sin(elapsed * 9.5 + p.phase)) * 0.05,
          p.laneZ + (p.sidestepOffset ?? 0),
        );
        p.group.rotation.y = p.dir > 0 ? Math.PI / 2 : -Math.PI / 2;
      }

      const swing = Math.sin(elapsed * 9.5 + p.phase) * 0.5;
      p.armL.rotation.x = swing;
      p.armR.rotation.x = p.greetTimer > 0 ? -2.2 + Math.sin(elapsed * 12) * 0.35 : -swing;
      p.legL.rotation.x = -swing;
      p.legR.rotation.x = swing;
    }

    // Trigger friendly "Hi!" / "Morning!" speech bubbles when townspeople/visitors pass near each other
    for (let i = 0; i < this.townspeople.length; i++) {
      const a = this.townspeople[i];
      if (a.greetCooldown > 0) continue;
      for (let j = i + 1; j < this.townspeople.length; j++) {
        const b = this.townspeople[j];
        const dist = a.group.position.distanceTo(b.group.position);
        if (dist < 2.2) {
          a.greetTimer = 2.4;
          a.greetCooldown = 9.0;
          a.greetBubble.visible = true;
          if (b.greetCooldown <= 0) {
            b.greetTimer = 2.4;
            b.greetCooldown = 9.0;
            b.greetBubble.visible = true;
          }
          break;
        }
      }
    }

    // Synchronized 20s 4-way traffic signal cycle: 0..8s E-W Green, 8..10s E-W Yellow, 10..18s N-S Green, 18..20s N-S Yellow
    const sigT = elapsed % 20;
    const ewGreenOn = sigT < 8;
    const ewYellowOn = sigT >= 8 && sigT < 10;
    const nsGreenOn = sigT >= 10 && sigT < 18;
    const nsYellowOn = sigT >= 18;
    if (this.signalMats) {
      this.signalMats.ewGreen.color.setHex(ewGreenOn ? 0x22c55e : 0x0f3b1e);
      this.signalMats.ewYellow.color.setHex(ewYellowOn ? 0xfacc15 : 0x3b2d0d);
      this.signalMats.ewRed.color.setHex(!ewGreenOn && !ewYellowOn ? 0xef4444 : 0x3b1111);
      this.signalMats.nsGreen.color.setHex(nsGreenOn ? 0x22c55e : 0x0f3b1e);
      this.signalMats.nsYellow.color.setHex(nsYellowOn ? 0xfacc15 : 0x3b2d0d);
      this.signalMats.nsRed.color.setHex(!nsGreenOn && !nsYellowOn ? 0xef4444 : 0x3b1111);
    }

    // Cruise city cars & motorbikes smoothly with realistic accel/braking, smooth corner yaw, spinning wheels,
    // per-car brake lights, and unified car-to-car spacing (including loopWaypoints vehicles!)
    const signalXs = [-14.2, 13.2, 98.0];
    const accelRate = 5.5;
    const decelRate = 11.5;
    const baseTailIntensity = this.isDarkSky ? 0.85 : 0.18;

    const hasVehicleAhead = (
      self: (typeof this.roadTraffic)[number],
      fwdX: number,
      fwdZ: number,
    ): boolean => {
      const px = self.group.position.x;
      const pz = self.group.position.z;
      for (const other of this.roadTraffic) {
        if (other === self || !other.group.visible) continue;
        const rx = other.group.position.x - px;
        const rz = other.group.position.z - pz;
        const forwardDist = rx * fwdX + rz * fwdZ;
        if (forwardDist > 0.2 && forwardDist < 3.4) {
          const lateralDist = Math.abs(-rx * fwdZ + rz * fwdX);
          if (lateralDist < 1.05) return true;
        }
      }
      return false;
    };

    for (const v of this.roadTraffic) {
      if (!v.group.visible) continue;

      if (v.loopWaypoints && v.loopIdx !== undefined) {
        const target = v.loopWaypoints[v.loopIdx];
        const dx = target.x - v.group.position.x;
        const dz = target.z - v.group.position.z;
        const dist = Math.hypot(dx, dz);
        const fwdX = dist > 0.001 ? dx / dist : Math.cos(v.yaw);
        const fwdZ = dist > 0.001 ? dz / dist : -Math.sin(v.yaw);

        // Hold behind crosswalk on red/yellow N-S light or if any other vehicle is right ahead
        let hold = false;
        if (!nsGreenOn && Math.abs(dz) > Math.abs(dx)) {
          const nearSignalX = signalXs.some((sx) => Math.abs(v.group.position.x - sx) < 1.6);
          if (nearSignalX) {
            const zDir = Math.sign(dz);
            const distToCross = -v.group.position.z * zDir;
            if (distToCross > 2.2 && distToCross < 4.5) hold = true;
          }
        }
        if (!hold && hasVehicleAhead(v, fwdX, fwdZ)) {
          hold = true;
        }

        // Smooth acceleration & braking toward target speed
        const targetSpeed = hold ? 0 : dist < 1.6 ? v.speed * 0.65 : v.speed;
        const rate = targetSpeed < v.currentSpeed ? decelRate : accelRate;
        const maxDelta = rate * dt;
        if (Math.abs(targetSpeed - v.currentSpeed) <= maxDelta) {
          v.currentSpeed = targetSpeed;
        } else {
          v.currentSpeed += Math.sign(targetSpeed - v.currentSpeed) * maxDelta;
        }

        const step = v.currentSpeed * dt;
        if (step > 0) {
          if (dist <= step + 0.12) {
            v.group.position.x = target.x;
            v.group.position.z = target.z;
            v.loopIdx = (v.loopIdx + 1) % v.loopWaypoints.length;
          } else {
            v.group.position.x += fwdX * step;
            v.group.position.z += fwdZ * step;
          }
          v.x = v.group.position.x;
          // Smooth shortest-angle yaw interpolation (no 90° instant corner snap!)
          const desiredYaw = Math.atan2(-dz, dx);
          v.yaw = lerpAngle(v.yaw, desiredYaw, Math.min(1, dt * 8.5));
          v.group.rotation.y = v.yaw;
        }

        // Spin wheels & brighten per-car brake lights when slowing/stopped
        const wheelDelta = step / v.wheelRadius;
        for (const w of v.wheels) w.rotation.z -= wheelDelta;
        if (v.brakeLightMat) {
          const braking = hold || v.currentSpeed < v.speed * 0.6;
          v.brakeLightMat.emissiveIntensity = braking ? 2.4 : baseTailIntensity;
        }
      } else {
        // Hold behind crosswalk on E-W red/yellow or if any vehicle (including loop cars!) is right ahead
        let hold = false;
        if (!ewGreenOn) {
          for (const sx of signalXs) {
            const distToCross = (sx - v.x) * v.dir;
            if (distToCross > 2.2 && distToCross < 4.8) {
              hold = true;
              break;
            }
          }
        }
        if (!hold && hasVehicleAhead(v, v.dir, 0)) {
          hold = true;
        }

        const targetSpeed = hold ? 0 : v.speed;
        const rate = targetSpeed < v.currentSpeed ? decelRate : accelRate;
        const maxDelta = rate * dt;
        if (Math.abs(targetSpeed - v.currentSpeed) <= maxDelta) {
          v.currentSpeed = targetSpeed;
        } else {
          v.currentSpeed += Math.sign(targetSpeed - v.currentSpeed) * maxDelta;
        }

        const step = v.currentSpeed * dt;
        if (step > 0) {
          v.x += v.dir * step;
          if (v.dir > 0 && v.x > v.maxX) v.x = v.minX;
          if (v.dir < 0 && v.x < v.minX) v.x = v.maxX;
          v.group.position.x = v.x;
        }

        const desiredYaw = v.dir > 0 ? 0 : Math.PI;
        v.yaw = lerpAngle(v.yaw, desiredYaw, Math.min(1, dt * 10));
        v.group.rotation.y = v.yaw;

        const wheelDelta = step / v.wheelRadius;
        for (const w of v.wheels) w.rotation.z -= wheelDelta;
        if (v.brakeLightMat) {
          const braking = hold || v.currentSpeed < v.speed * 0.78;
          v.brakeLightMat.emissiveIntensity = braking ? 2.4 : baseTailIntensity;
        }
      }
    }
  }

  /** Returns live positions of ambient townspeople for unified crowd collision avoidance. */
  getTownspeoplePositions(): Array<{ id: string; x: number; y: number; z: number }> {
    return this.townspeople.map((p, idx) => ({
      id: `town:${idx}`,
      x: p.group.position.x,
      y: p.group.position.y,
      z: p.group.position.z,
    }));
  }

  /** Smooth lateral sidestep so townspeople step around passing agents, residents, and each other. */
  applyTownspeopleSeparation(
    crowd: ReadonlyArray<{ id: string; x: number; y: number; z: number }>,
    dt: number,
  ): void {
    const safeDt = Math.min(dt, 0.05);
    const minDist = 0.95;
    for (let i = 0; i < this.townspeople.length; i++) {
      const p = this.townspeople[i];
      const selfId = `town:${i}`;
      const px = p.group.position.x;
      const py = p.group.position.y;
      const pz = p.group.position.z;
      let targetShift = 0;
      for (let j = 0; j < crowd.length; j++) {
        const c = crowd[j];
        if (c.id === selfId || Math.abs(py - c.y) > 1.0) continue;
        const dx = px - c.x;
        const dz = pz - c.z;
        const d = Math.hypot(dx, dz);
        if (d < minDist) {
          const strength = (minDist - d) / minDist;
          if (p.officeVisitor) {
            targetShift += (dx >= 0 ? 1 : -1) * strength * 0.55;
          } else {
            targetShift += (dz >= 0 ? 1 : -1) * strength * 0.65;
          }
        }
      }
      targetShift = Math.max(-0.65, Math.min(0.65, targetShift));
      const cur = p.sidestepOffset ?? 0;
      const next = cur + (targetShift - cur) * Math.min(1, safeDt * 7.5);
      p.sidestepOffset = Math.abs(next) < 0.005 ? 0 : next;
      if (p.officeVisitor) {
        p.group.position.x = p.x + p.sidestepOffset;
      } else {
        p.group.position.z = p.laneZ + p.sidestepOffset;
      }
    }
  }

  dispose() {
    for (const d of this.disposables) d.dispose();
    this.disposables = [];
    this.signFaceMats = [];
    this.securityBarriers = [];
    this.townspeople = [];
    this.roadTraffic = [];
    this.fountainDrops = [];
    this.signalMats = null;
    this.trafficSignalsGroup.clear();
    this.group.removeFromParent();
  }
}

import * as THREE from 'three';
import {
  ENVIRONMENT_PALETTES,
  getRadialGlowTexture,
} from '../engine/LightingTheme';
import type { PropMountContext, RaycastHit, TimeOfDayPhase, VillageProp } from '../types';

export interface VenueSpot {
  x: number;
  y: number;
  z: number;
  facingAngle: number;
  sit?: boolean;
  indoor?: boolean;
}

export const BISTRO_POS = { x: 10.8, y: 0, z: 4.4 } as const;
export const BISTRO_DOOR_POS = { x: 10.8, y: 0, z: 2.95 } as const;

// Bistro group sits at (10.8, 0, 4.4) with rotation.y = Math.PI -> worldX = 10.8 - lx, worldZ = 4.4 - lz.
// 4 proper indoor chairs at 2 indoor tables + 2 outdoor patio chairs as overflow.
export const BISTRO_SEATS: ReadonlyArray<VenueSpot> = [
  // Indoor Table West (world x=9.88, z=4.15): Chair facing East (+X -> +PI/2) & West (-X -> -PI/2)
  { x: 9.48, y: 0.14, z: 4.15, facingAngle: Math.PI / 2, sit: true, indoor: true },
  { x: 10.28, y: 0.14, z: 4.15, facingAngle: -Math.PI / 2, sit: true, indoor: true },
  // Indoor Table East (world x=11.72, z=4.15): Chair facing East (+X -> +PI/2) & West (-X -> -PI/2)
  { x: 11.32, y: 0.14, z: 4.15, facingAngle: Math.PI / 2, sit: true, indoor: true },
  { x: 12.12, y: 0.14, z: 4.15, facingAngle: -Math.PI / 2, sit: true, indoor: true },
  // Outdoor Patio overflow chairs (facing patio tables at x=9.85 & x=11.75, z=2.35)
  { x: 9.45, y: 0.02, z: 2.35, facingAngle: Math.PI / 2, sit: true, indoor: false },
  { x: 12.15, y: 0.02, z: 2.35, facingAngle: -Math.PI / 2, sit: true, indoor: false },
];

// Backward-compatible alias
export const BISTRO_PATIO_SPOTS = BISTRO_SEATS;

export const PLAYGROUND_POS = { x: -1.2, y: 0, z: 7.9 } as const;
export const PLAYGROUND_ENTRANCE_POS = { x: -0.65, y: 0, z: 6.2 } as const;
export const PLAYGROUND_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: -2.0, y: 0.07, z: 7.5, facingAngle: 0, sit: false, indoor: false },
  { x: -0.3, y: 0.07, z: 7.5, facingAngle: 0, sit: false, indoor: false },
  { x: -1.2, y: 0.07, z: 6.9, facingAngle: 0, sit: false, indoor: false },
];

export const BAKERY_POS = { x: 15.0, y: 0, z: 4.4 } as const;
export const BAKERY_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: 14.45, y: 0, z: 2.45, facingAngle: 0, sit: false, indoor: false },
  { x: 15.55, y: 0, z: 2.45, facingAngle: 0, sit: false, indoor: false },
];

export const BOOKSHOP_POS = { x: -12.4, y: 0, z: 4.4 } as const;
export const BOOKSHOP_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: -11.85, y: 0, z: 2.45, facingAngle: 0, sit: false, indoor: false },
  { x: -12.95, y: 0, z: 2.45, facingAngle: 0, sit: false, indoor: false },
];

export const MOBILITY_DOCK_POS = { x: -2.5, y: 0, z: 2.25 } as const;

function createShopSignTexture(
  text: string,
  bgHex: string,
  borderHex: string,
  textHex: string,
): THREE.CanvasTexture {
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 64;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.fillStyle = bgHex;
    ctx.fillRect(0, 0, 256, 64);
    ctx.strokeStyle = borderHex;
    ctx.lineWidth = 4;
    ctx.strokeRect(4, 4, 248, 56);
    ctx.fillStyle = textHex;
    ctx.font = 'bold 26px Georgia, serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, 128, 34);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.minFilter = THREE.LinearFilter;
  tex.needsUpdate = true;
  return tex;
}

/**
 * Community venues along the Linear Boulevard:
 * - Village Bistro / Restaurant (South-East boulevard, next to Workshop)
 * - Kids Playground (South park behind Duck Pond, with slide, swaying swings & seesaw)
 */
export class CommunityProp implements VillageProp {
  readonly id = 'village-community';
  private group = new THREE.Group();
  private shopWinMats: THREE.MeshLambertMaterial[] = [];
  private shopSpillMats: THREE.MeshBasicMaterial[] = [];
  private swingLeft: THREE.Group | null = null;
  private swingRight: THREE.Group | null = null;
  private seesawBeam: THREE.Mesh | null = null;
  private disposables: Array<{ dispose(): void }> = [];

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
      awningA: 0x38bdf8,
      awningB: 0xe2e8f0,
      signBg: '#0F2230',
      signBorder: '#38BDF8',
      signTextHex: '#E0F2FE',
    });
    this.mountPlayground();
    this.mountMobilityDock();

    ctx.root.add(this.group);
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
    const floorMat = new THREE.MeshLambertMaterial({ color: 0xe7d3b3 });
    const floor = new THREE.Mesh(floorGeo, floorMat);
    floor.position.y = 0.07;
    floor.userData.hit = hit;
    bistro.add(floor);

    const wallMat = new THREE.MeshLambertMaterial({ color: 0x9a3412 });
    const backWallGeo = new THREE.BoxGeometry(3.5, 2.0, 0.16);
    const backWall = new THREE.Mesh(backWallGeo, wallMat);
    backWall.position.set(0, 1.07, -1.17);
    backWall.userData.hit = hit;
    bistro.add(backWall);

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
    const glassMat = new THREE.MeshLambertMaterial({
      color: 0xfff7ed,
      transparent: true,
      opacity: 0.22,
    });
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
    bistro.add(fGlassL, fGlassR, sGlassL, sGlassR);

    // Back espresso counter + warm pendant bar light
    const woodMat = new THREE.MeshLambertMaterial({ color: 0x78350f });
    const counterGeo = new THREE.BoxGeometry(2.6, 0.62, 0.44);
    const counter = new THREE.Mesh(counterGeo, woodMat);
    counter.position.set(0, 0.45, -0.84);
    bistro.add(counter);

    const bistroWinMat = new THREE.MeshLambertMaterial({
      color: palette.windowOnEmissive,
      emissive: palette.windowOnEmissive,
      emissiveIntensity: palette.windowOnIntensity,
    });
    this.shopWinMats.push(bistroWinMat);
    const menuGeo = new THREE.BoxGeometry(1.4, 0.42, 0.06);
    const menuBoard = new THREE.Mesh(menuGeo, bistroWinMat);
    menuBoard.position.set(0, 1.42, -1.06);
    bistro.add(menuBoard);

    // Cream trim roof parapet
    const roofGeo = new THREE.BoxGeometry(3.7, 0.24, 2.7);
    const roofMat = new THREE.MeshLambertMaterial({ color: 0x334155 });
    const roof = new THREE.Mesh(roofGeo, roofMat);
    roof.position.y = 2.16;
    roof.userData.hit = hit;
    bistro.add(roof);

    // Striped red & cream front awning
    const redMat = new THREE.MeshLambertMaterial({ color: 0xdc2626 });
    const creamMat = new THREE.MeshLambertMaterial({ color: 0xfef3c7 });
    const stripeGeo = new THREE.BoxGeometry(0.46, 0.09, 0.82);
    for (let i = 0; i < 7; i++) {
      const s = new THREE.Mesh(stripeGeo, i % 2 === 0 ? redMat : creamMat);
      s.position.set(-1.38 + i * 0.46, 1.92, 1.5);
      s.rotation.x = 0.26;
      bistro.add(s);
    }

    // Illuminated "BISTRO" rooftop sign
    const signTex = createShopSignTexture('BISTRO', '#2B1618', '#F59E0B', '#FEF3C7');
    const signGeo = new THREE.PlaneGeometry(1.85, 0.46);
    const signMat = new THREE.MeshBasicMaterial({ map: signTex });
    const sign = new THREE.Mesh(signGeo, signMat);
    sign.position.set(0, 2.54, 1.18);
    sign.userData.hit = hit;
    bistro.add(sign);

    // Shared chair & table geometries (used for 2 indoor tables + 4 indoor chairs + 2 patio tables/chairs)
    const tableTopGeo = new THREE.CylinderGeometry(0.36, 0.36, 0.05, 10);
    const tableLegGeo = new THREE.CylinderGeometry(0.04, 0.05, 0.44, 6);
    const chairSeatGeo = new THREE.BoxGeometry(0.28, 0.05, 0.28);
    const chairBackGeo = new THREE.BoxGeometry(0.05, 0.3, 0.28);
    const chairLegGeo = new THREE.CylinderGeometry(0.025, 0.03, 0.28, 5);
    const chairMat = new THREE.MeshLambertMaterial({ color: 0x92400e });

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
      top.position.set(tx, 0.46, 2.05);
      const leg = new THREE.Mesh(tableLegGeo, woodMat);
      leg.position.set(tx, 0.23, 2.05);
      const pole = new THREE.Mesh(poleGeo, woodMat);
      pole.position.set(tx, 0.98, 2.05);
      const umb = new THREE.Mesh(umbrellaGeo, tx < 0 ? redMat : creamMat);
      umb.position.set(tx, 1.62, 2.05);
      bistro.add(top, leg, pole, umb);
    }
    addChair(-1.35, 0.02, 2.05, -1);
    addChair(1.35, 0.02, 2.05, 1);

    this.group.add(bistro);
    this.disposables.push(
      shadowGeo,
      shadowMat,
      spillGeo,
      bistroSpillMat,
      floorGeo,
      floorMat,
      wallMat,
      backWallGeo,
      pillarGeo,
      glassMat,
      frontGlassGeo,
      sideGlassGeo,
      woodMat,
      counterGeo,
      bistroWinMat,
      menuGeo,
      roofGeo,
      roofMat,
      redMat,
      creamMat,
      stripeGeo,
      signTex,
      signGeo,
      signMat,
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

    const wallGeo = new THREE.BoxGeometry(2.9, 1.9, 2.2);
    const wallMat = new THREE.MeshLambertMaterial({ color: cfg.wallColor });
    const walls = new THREE.Mesh(wallGeo, wallMat);
    walls.position.y = 0.95;
    walls.userData.hit = hit;
    shop.add(walls);

    const roofGeo = new THREE.BoxGeometry(3.1, 0.24, 2.4);
    const roofMat = new THREE.MeshLambertMaterial({ color: 0x334155 });
    const roof = new THREE.Mesh(roofGeo, roofMat);
    roof.position.y = 2.02;
    roof.userData.hit = hit;
    shop.add(roof);

    const matA = new THREE.MeshLambertMaterial({ color: cfg.awningA });
    const matB = new THREE.MeshLambertMaterial({ color: cfg.awningB });
    const stripeGeo = new THREE.BoxGeometry(0.45, 0.08, 0.74);
    for (let i = 0; i < 6; i++) {
      const s = new THREE.Mesh(stripeGeo, i % 2 === 0 ? matA : matB);
      s.position.set(-1.12 + i * 0.45, 1.42, 1.38);
      s.rotation.x = 0.26;
      shop.add(s);
    }

    const winMat = new THREE.MeshLambertMaterial({
      color: palette.windowOnEmissive,
      emissive: palette.windowOnEmissive,
      emissiveIntensity: palette.windowOnIntensity,
    });
    this.shopWinMats.push(winMat);
    const winGeo = new THREE.BoxGeometry(1.1, 0.72, 0.08);
    const win = new THREE.Mesh(winGeo, winMat);
    win.position.set(-0.52, 0.9, 1.12);
    const doorGeo = new THREE.BoxGeometry(0.58, 1.1, 0.08);
    const door = new THREE.Mesh(doorGeo, winMat);
    door.position.set(0.75, 0.55, 1.12);
    shop.add(win, door);

    // Outdoor wooden display bench / stall in front of window
    const benchGeo = new THREE.BoxGeometry(1.05, 0.34, 0.38);
    const benchMat = new THREE.MeshLambertMaterial({ color: 0x78350f });
    const bench = new THREE.Mesh(benchGeo, benchMat);
    bench.position.set(-0.52, 0.17, 1.55);
    shop.add(bench);

    const signTex = createShopSignTexture(
      cfg.signText,
      cfg.signBg,
      cfg.signBorder,
      cfg.signTextHex,
    );
    const signGeo = new THREE.PlaneGeometry(1.75, 0.44);
    const signMat = new THREE.MeshBasicMaterial({ map: signTex });
    const sign = new THREE.Mesh(signGeo, signMat);
    sign.position.set(0, 2.4, 1.08);
    sign.userData.hit = hit;
    shop.add(sign);

    this.group.add(shop);
    this.disposables.push(
      shadowGeo,
      shadowMat,
      spillGeo,
      spillMat,
      wallGeo,
      wallMat,
      roofGeo,
      roofMat,
      matA,
      matB,
      stripeGeo,
      winMat,
      winGeo,
      doorGeo,
      benchGeo,
      benchMat,
      signTex,
      signGeo,
      signMat,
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
    const sandMat = new THREE.MeshLambertMaterial({ color: 0xd6b888 });
    const sand = new THREE.Mesh(sandGeo, sandMat);
    sand.position.y = 0.03;
    sand.userData.hit = hit;
    pg.add(sand);

    const borderMat = new THREE.MeshLambertMaterial({ color: 0x78350f });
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

    // 1. Colorful Slide (Left side)
    const metalMat = new THREE.MeshLambertMaterial({ color: 0x38bdf8 });
    const yellowMat = new THREE.MeshLambertMaterial({ color: 0xfacc15 });
    const redMat = new THREE.MeshLambertMaterial({ color: 0xef4444 });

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
    const ropeMat = new THREE.MeshLambertMaterial({ color: 0xe2e8f0 });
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
    const padMat = new THREE.MeshLambertMaterial({ color: 0x334155 });
    const pad = new THREE.Mesh(padGeo, padMat);
    pad.position.y = 0.04;
    pad.userData.hit = hit;
    dock.add(pad);

    const railGeo = new THREE.BoxGeometry(2.35, 0.06, 0.06);
    const railMat = new THREE.MeshLambertMaterial({ color: 0x38bdf8 });
    const rail = new THREE.Mesh(railGeo, railMat);
    rail.position.set(0, 0.34, -0.35);
    dock.add(rail);

    // 4 docking bay wheel guides (matches VehicleManager dock slots)
    const bayGeo = new THREE.BoxGeometry(0.14, 0.03, 0.72);
    const bayMat = new THREE.MeshLambertMaterial({ color: 0x475569 });
    for (const bx of [-0.85, -0.25, 0.35, 0.85]) {
      const bay = new THREE.Mesh(bayGeo, bayMat);
      bay.position.set(bx, 0.09, 0.05);
      dock.add(bay);
    }

    this.group.add(dock);
    this.disposables.push(padGeo, padMat, railGeo, railMat, bayGeo, bayMat);
  }

  onEnvironment(phase: TimeOfDayPhase) {
    const p = ENVIRONMENT_PALETTES[phase];
    for (const m of this.shopWinMats) {
      m.color.setHex(p.windowOnEmissive);
      m.emissive.setHex(p.windowOnEmissive);
      m.emissiveIntensity = p.windowOnIntensity;
    }
    for (const s of this.shopSpillMats) {
      s.opacity = p.isDarkSky ? 0.54 : 0.15;
    }
  }

  update(_dt: number, elapsed: number) {
    if (this.swingLeft) this.swingLeft.rotation.x = Math.sin(elapsed * 2.1) * 0.22;
    if (this.swingRight) this.swingRight.rotation.x = Math.sin(elapsed * 2.1 + 1.4) * 0.18;
    if (this.seesawBeam) this.seesawBeam.rotation.z = Math.sin(elapsed * 1.6) * 0.18;
  }

  dispose() {
    for (const d of this.disposables) d.dispose();
  }
}

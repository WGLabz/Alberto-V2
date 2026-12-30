import * as THREE from 'three';
import { resolveCityClock } from '../engine/CityClock';
import {
  createCivicSignTexture,
  createContactAoSkirt,
  createFramedSignMaterials,
  getSurfaceBumpTexture,
  resolveBlendedEnvironment,
} from '../engine/LightingTheme';
import { batchStaticMeshes } from '../engine/StaticBatcher';
import type { VenueSpot } from './CommunityProp';
import type {
  PropMountContext,
  RaycastHit,
  TimeOfDayPhase,
  VillageProp,
  VillageWorldSnapshot,
} from '../types';

// Option A Spacious Outer-District Souls Director Venues (all verified zero-overlap)
export const TECH_COFFEE_LAB_POS = { x: -78.0, y: 0, z: -5.2 } as const;
export const ZEN_GARDEN_POS = { x: 124.0, y: 0, z: -10.4 } as const;
export const ROOFTOP_OBSERVATORY_POS = { x: 145.0, y: 0, z: -10.8 } as const;
export const CYBER_GYM_POS = { x: 137.0, y: 0, z: 4.8 } as const;
export const MUSIC_PLAZA_POS = { x: 132.0, y: 0, z: 20.5 } as const;
export const RIVER_PIER_POS = { x: 84.8, y: 0, z: 14.5 } as const;

export const TECH_COFFEE_LAB_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: -79.2, y: 0.08, z: -2.6, facingAngle: Math.PI, sit: true, indoor: false },
  { x: -78.0, y: 0.08, z: -2.6, facingAngle: Math.PI, sit: true, indoor: false },
  { x: -76.8, y: 0.08, z: -2.6, facingAngle: Math.PI, sit: true, indoor: false },
];

export const ZEN_GARDEN_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: 121.4, y: 0.08, z: -6.3, facingAngle: Math.PI, sit: true, indoor: false },
  { x: 123.0, y: 0.08, z: -6.3, facingAngle: Math.PI, sit: true, indoor: false },
  { x: 125.0, y: 0.08, z: -6.3, facingAngle: Math.PI, sit: false, indoor: false },
  { x: 126.8, y: 0.08, z: -7.4, facingAngle: Math.PI, sit: false, indoor: false },
];

export const ROOFTOP_OBSERVATORY_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: 143.4, y: 0.08, z: -7.2, facingAngle: Math.PI, sit: false, indoor: false },
  { x: 145.0, y: 0.08, z: -7.2, facingAngle: Math.PI, sit: false, indoor: false },
  { x: 146.6, y: 0.08, z: -7.2, facingAngle: Math.PI, sit: false, indoor: false },
];

export const CYBER_GYM_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: 135.6, y: 0.04, z: 2.35, facingAngle: 0, sit: false, indoor: false },
  { x: 137.0, y: 0.04, z: 2.35, facingAngle: 0, sit: false, indoor: false },
  { x: 138.4, y: 0.04, z: 2.35, facingAngle: 0, sit: false, indoor: false },
];

export const MUSIC_PLAZA_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: 129.8, y: 0.08, z: 17.8, facingAngle: 0, sit: true, indoor: false },
  { x: 131.4, y: 0.08, z: 17.8, facingAngle: 0, sit: true, indoor: false },
  { x: 133.0, y: 0.08, z: 17.8, facingAngle: 0, sit: true, indoor: false },
  { x: 134.6, y: 0.08, z: 17.8, facingAngle: 0, sit: false, indoor: false },
];

export const RIVER_PIER_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: 82.8, y: 0.12, z: 12.8, facingAngle: -Math.PI / 2, sit: false, indoor: false },
  { x: 82.8, y: 0.12, z: 14.5, facingAngle: -Math.PI / 2, sit: false, indoor: false },
  { x: 82.8, y: 0.12, z: 16.2, facingAngle: -Math.PI / 2, sit: true, indoor: false },
];

// Unlocked existing landmarks spots (strictly clear of solid cores & roads)
export const CENTRAL_PARK_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: 14.6, y: 0.04, z: 16.0, facingAngle: Math.PI / 2, sit: false, indoor: false },
  { x: 21.4, y: 0.04, z: 16.0, facingAngle: -Math.PI / 2, sit: false, indoor: false },
  { x: 18.0, y: 0.04, z: 12.6, facingAngle: 0, sit: false, indoor: false },
  { x: 18.0, y: 0.04, z: 19.4, facingAngle: Math.PI, sit: false, indoor: false },
];

export const MEMORY_LIBRARY_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: -81.0, y: 0.04, z: 1.9, facingAngle: 0, sit: false, indoor: false },
  { x: -78.0, y: 0.04, z: 1.9, facingAngle: 0, sit: false, indoor: false },
  { x: -75.0, y: 0.04, z: 1.9, facingAngle: 0, sit: false, indoor: false },
];

export const ART_GALLERY_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: -1.8, y: 0.04, z: -9.8, facingAngle: Math.PI, sit: false, indoor: false },
  { x: -0.6, y: 0.04, z: -9.8, facingAngle: Math.PI, sit: false, indoor: false },
];

export const ARTISAN_QUARTER_SPOTS: ReadonlyArray<VenueSpot> = [
  { x: -56.2, y: 0.12, z: -6.6, facingAngle: 0, sit: false, indoor: false },
  { x: -54.0, y: 0.12, z: -6.6, facingAngle: 0, sit: false, indoor: false },
  { x: -51.8, y: 0.12, z: -6.6, facingAngle: 0, sit: false, indoor: false },
];

function makeVenueSignTexture(title: string, subtitle: string, bg: string, accent: string): THREE.CanvasTexture {
  return createCivicSignTexture(title, subtitle, accent, { bgHex: bg });
}

/**
 * 6 Spacious Outer-District Venues built for the Souls Director (Option A):
 * 1. Roastery & Hackerspace Café (Far-West Campus, across from Grand Memory Library)
 * 2. Botanical Zen Tea & Koi Garden (North-East Parkland)
 * 3. Sky Observatory & Stargazing Deck (North-East Parkland)
 * 4. Neon Fitness & Dojo Studio (East-Bank Boulevard, east of Homevale)
 * 5. Neon Amphitheater & Street Stage (East-Bank Leisure Lawn)
 * 6. Riverside Boardwalk & Fishing Pier (East Riverbank)
 */
export class SoulVenuesProp implements VillageProp {
  readonly id = 'soul-outer-venues';

  private group = new THREE.Group();
  private glowMats: THREE.MeshStandardMaterial[] = [];
  private daytimeGlowMats: THREE.MeshStandardMaterial[] = [];
  private eveningOnlyGlowMats: THREE.MeshStandardMaterial[] = [];
  private isAmphitheaterLive = false;
  private textures: THREE.Texture[] = [];
  private observatoryDome: THREE.Group | null = null;
  private eqBars: THREE.Mesh[] = [];
  private koiFish: Array<{ mesh: THREE.Mesh; angle: number; radius: number }> = [];
  private disposables: Array<{ dispose(): void }> = [];
  private dramaticSeasons = false;

  mount(ctx: PropMountContext): void {
    this.dramaticSeasons = Boolean(ctx.dramaticSeasons);
    this.buildTechCoffeeLab();
    this.buildZenGarden();
    this.buildSkyObservatory();
    this.buildCyberGym();
    this.buildMusicPlaza();
    this.buildRiverPier();
    const batched = batchStaticMeshes(this.group, [
      this.observatoryDome,
      ...this.eqBars,
      ...this.koiFish.map((k) => k.mesh),
    ]);
    this.disposables.push(...batched.instancedMeshes);
    this.onEnvironment(ctx.phase, ctx.hour, this.dramaticSeasons);
    ctx.root.add(this.group);
  }

  private addSign(
    parent: THREE.Group,
    title: string,
    subtitle: string,
    bg: string,
    accent: string,
    w: number,
    h: number,
    pos: [number, number, number],
    hit: RaycastHit,
    rotY = 0,
  ): void {
    const tex = makeVenueSignTexture(title, subtitle, bg, accent);
    this.textures.push(tex);
    const faceMat = new THREE.MeshStandardMaterial({
      map: tex,
      emissive: new THREE.Color(accent),
      emissiveMap: tex,
      emissiveIntensity: 0.65,
      roughness: 0.3,
    });
    const frameMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.55, metalness: 0.45 });
    this.glowMats.push(faceMat);
    const sign = new THREE.Mesh(
      new THREE.BoxGeometry(w, h, 0.12),
      createFramedSignMaterials(faceMat, frameMat),
    );
    sign.position.set(pos[0], pos[1], pos[2]);
    sign.rotation.y = rotY;
    sign.userData.hit = hit;
    parent.add(sign);
  }

  private addSignBrackets(
    parent: THREE.Group,
    pos: [number, number, number],
    signHeight: number,
    supportTopY: number,
    spanHalf: number,
    rotY = 0,
  ): void {
    const signBottomY = pos[1] - signHeight * 0.5;
    const strutH = Math.max(0.18, signBottomY - supportTopY + 0.08);
    const strutMidY = supportTopY + strutH * 0.5 - 0.04;
    const steelMat = new THREE.MeshStandardMaterial({
      color: 0x1e293b,
      roughness: 0.42,
      metalness: 0.58,
    });
    const strutGeo = new THREE.BoxGeometry(0.09, strutH, 0.09);
    const cos = Math.cos(rotY);
    const sin = Math.sin(rotY);
    for (const side of [-1, 1]) {
      const ox = side * spanHalf * cos;
      const oz = -side * spanHalf * sin;
      const strut = new THREE.Mesh(strutGeo, steelMat);
      strut.position.set(pos[0] + ox, strutMidY, pos[2] + oz);
      strut.rotation.y = rotY;
      parent.add(strut);
    }
  }

  private buildTechCoffeeLab(): void {
    const g = new THREE.Group();
    g.position.set(TECH_COFFEE_LAB_POS.x, 0, TECH_COFFEE_LAB_POS.z);
    const hit: RaycastHit = {
      type: 'district',
      id: 'tech-coffee-lab',
      label: 'Roastery & Hackerspace Café',
      subtitle: 'Far-West Campus · Espresso & Deep Work · Click to focus',
    };

    const pad = new THREE.Mesh(
      new THREE.BoxGeometry(6.0, 0.1, 4.0),
      new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.8 }),
    );
    pad.position.y = 0.05;
    pad.userData.hit = hit;
    g.add(pad);
    g.add(createContactAoSkirt(7.0, 5.0, 0.012, 0.72));

    const brickMat = new THREE.MeshStandardMaterial({
      color: 0x7c3f2c,
      roughness: 0.72,
      bumpMap: getSurfaceBumpTexture('stucco'),
      bumpScale: 0.03,
    });
    const body = new THREE.Mesh(new THREE.BoxGeometry(5.2, 2.5, 3.0), brickMat);
    body.position.set(0, 1.35, -0.2);
    body.userData.hit = hit;
    g.add(body);

    const mullionMat = new THREE.MeshStandardMaterial({
      color: 0x1e293b,
      roughness: 0.42,
      metalness: 0.5,
    });
    const glassMat = new THREE.MeshStandardMaterial({
      color: 0xfef3c7,
      emissive: 0xf59e0b,
      emissiveIntensity: 0.55,
      transparent: true,
      opacity: 0.75,
    });
    this.glowMats.push(glassMat);
    // Storefront display window with dark-steel perimeter frame & mullions (left/center)
    const windowPanel = new THREE.Mesh(new THREE.BoxGeometry(3.0, 1.4, 0.08), glassMat);
    windowPanel.position.set(-0.65, 1.35, 1.31);
    const winFrame = new THREE.Mesh(new THREE.BoxGeometry(3.16, 1.54, 0.06), mullionMat);
    winFrame.position.set(-0.65, 1.35, 1.29);
    const winSill = new THREE.Mesh(new THREE.BoxGeometry(3.24, 0.09, 0.16), mullionMat);
    winSill.position.set(-0.65, 0.6, 1.34);
    g.add(winFrame, windowPanel, winSill);
    for (const mx of [-1.4, -0.65, 0.1]) {
      const vMullion = new THREE.Mesh(new THREE.BoxGeometry(0.06, 1.42, 0.11), mullionMat);
      vMullion.position.set(mx, 1.35, 1.32);
      g.add(vMullion);
    }
    const hMullion = new THREE.Mesh(new THREE.BoxGeometry(3.04, 0.06, 0.11), mullionMat);
    hMullion.position.set(-0.65, 1.62, 1.32);
    g.add(hMullion);

    // Recessed architectural doorway on right flank of front facade
    const doorRecess = new THREE.Mesh(new THREE.BoxGeometry(1.12, 1.92, 0.14), mullionMat);
    doorRecess.position.set(1.68, 1.06, 1.26);
    const doorLeaf = new THREE.Mesh(
      new THREE.BoxGeometry(0.92, 1.78, 0.06),
      new THREE.MeshStandardMaterial({ color: 0x3b2417, roughness: 0.65 }),
    );
    doorLeaf.position.set(1.68, 1.02, 1.31);
    const doorStep = new THREE.Mesh(new THREE.BoxGeometry(1.26, 0.1, 0.34), mullionMat);
    doorStep.position.set(1.68, 0.12, 1.42);
    g.add(doorRecess, doorLeaf, doorStep);

    const roof = new THREE.Mesh(
      new THREE.BoxGeometry(5.6, 0.24, 3.5),
      new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.45 }),
    );
    roof.position.set(0, 2.7, -0.15);
    roof.userData.hit = hit;
    // Rooftop parapet trim + compact roaster flue vent
    const roofTrim = new THREE.Mesh(
      new THREE.BoxGeometry(5.72, 0.1, 3.62),
      new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.4, metalness: 0.45 }),
    );
    roofTrim.position.set(0, 2.86, -0.15);
    const roasterFlue = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.18, 0.62, 10), mullionMat);
    roasterFlue.position.set(-1.7, 3.16, -0.8);
    g.add(roof, roofTrim, roasterFlue);

    // Outdoor laptop counter + 3 stools aligned with TECH_COFFEE_LAB_SPOTS
    const woodMat = new THREE.MeshStandardMaterial({ color: 0x92400e, roughness: 0.65 });
    const bar = new THREE.Mesh(new THREE.BoxGeometry(3.4, 0.75, 0.42), woodMat);
    bar.position.set(0, 0.42, 1.75);
    g.add(bar);
    const stoolMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.5 });
    for (const sx of [-1.2, 0, 1.2]) {
      const stool = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.16, 0.42, 8), stoolMat);
      stool.position.set(sx, 0.21, 2.45);
      g.add(stool);
    }

    this.addSignBrackets(g, [0, 3.3, 1.45], 0.85, 2.82, 1.2);
    this.addSign(g, 'COFFEE LAB', 'ROASTERY · HACKERSPACE', '#1C1410', '#F59E0B', 3.4, 0.85, [0, 3.3, 1.45], hit);
    this.group.add(g);
  }

  private buildZenGarden(): void {
    const g = new THREE.Group();
    g.position.set(ZEN_GARDEN_POS.x, 0, ZEN_GARDEN_POS.z);
    const hit: RaycastHit = {
      type: 'district',
      id: 'zen-garden',
      label: 'Botanical Zen Tea & Koi Garden',
      subtitle: 'North-East Parkland · Tea Pagoda & Koi Pond · Click to focus',
    };

    // Raked pale gravel garden pad
    const sandPad = new THREE.Mesh(
      new THREE.BoxGeometry(10.0, 0.1, 7.2),
      new THREE.MeshStandardMaterial({ color: 0xd6cfc2, roughness: 0.92, metalness: 0.02 }),
    );
    sandPad.position.y = 0.05;
    sandPad.userData.hit = hit;
    g.add(sandPad);
    g.add(createContactAoSkirt(11.0, 8.2, 0.012, 0.65));

    // Timber Tea Pagoda on West half
    const woodMat = new THREE.MeshStandardMaterial({ color: 0x78350f, roughness: 0.68 });
    const roofMat = new THREE.MeshStandardMaterial({ color: 0x115e59, roughness: 0.86, metalness: 0.04 });
    const deck = new THREE.Mesh(new THREE.BoxGeometry(4.4, 0.24, 3.6), woodMat);
    deck.position.set(-2.0, 0.22, -0.8);
    deck.userData.hit = hit;
    g.add(deck);
    for (const [px, pz] of [[-3.9, -2.3], [-0.1, -2.3], [-3.9, 0.7], [-0.1, 0.7]]) {
      const col = new THREE.Mesh(new THREE.CylinderGeometry(0.09, 0.1, 2.1, 8), woodMat);
      col.position.set(px, 1.35, pz);
      g.add(col);
    }
    const pagodaRoof = new THREE.Mesh(new THREE.ConeGeometry(3.4, 1.35, 4), roofMat);
    pagodaRoof.rotation.y = Math.PI / 4;
    pagodaRoof.position.set(-2.0, 3.0, -0.8);
    pagodaRoof.userData.hit = hit;
    g.add(pagodaRoof);

    // Koi Pond on East half (matches WATER_OBSTACLES['zen-koi-pond'])
    const rimMat = new THREE.MeshStandardMaterial({ color: 0x64748b, roughness: 0.86, metalness: 0.04 });
    const rim = new THREE.Mesh(new THREE.CylinderGeometry(1.7, 1.8, 0.22, 16), rimMat);
    rim.position.set(2.8, 0.14, -0.3);
    const waterMat = new THREE.MeshStandardMaterial({
      color: 0x0ea5e9,
      emissive: 0x0284c7,
      emissiveIntensity: 0.28,
      roughness: 0.15,
    });
    this.glowMats.push(waterMat);
    const water = new THREE.Mesh(new THREE.CylinderGeometry(1.5, 1.5, 0.12, 16), waterMat);
    water.position.set(2.8, 0.22, -0.3);
    g.add(rim, water);

    // 3 animated tapered koi fish circling inside the pond
    const koiMat = new THREE.MeshStandardMaterial({ color: 0xf97316, roughness: 0.86, metalness: 0.04 });
    const koiWhiteMat = new THREE.MeshStandardMaterial({ color: 0xfef3c7, roughness: 0.86, metalness: 0.04 });
    for (let k = 0; k < 3; k++) {
      const koi = new THREE.Mesh(new THREE.SphereGeometry(0.12, 8, 6), k === 1 ? koiWhiteMat : koiMat);
      koi.scale.set(0.65, 0.42, 1.55);
      koi.position.set(2.8, 0.3, -0.3);
      g.add(koi);
      this.koiFish.push({ mesh: koi, angle: k * 2.1, radius: 0.55 + k * 0.25 });
    }

    // Glowing stone garden lanterns
    const lanternGlow = new THREE.MeshStandardMaterial({
      color: 0xfef3c7,
      emissive: 0xfbbf24,
      emissiveIntensity: 0.9,
    });
    this.glowMats.push(lanternGlow);
    for (const [lx, lz] of [[-4.2, 2.8], [0.2, 2.8], [4.2, 2.8]]) {
      const post = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.85, 0.24), rimMat);
      post.position.set(lx, 0.48, lz);
      const orb = new THREE.Mesh(new THREE.BoxGeometry(0.32, 0.32, 0.32), lanternGlow);
      orb.position.set(lx, 1.02, lz);
      g.add(post, orb);
    }

    // Mount sign cleanly in front of pagoda eaves on twin timber posts (zero roof clipping)
    for (const sx of [-3.2, -0.8]) {
      const sp = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.07, 1.85, 6), woodMat);
      sp.position.set(sx, 1.0, 1.75);
      g.add(sp);
    }
    this.addSign(g, 'ZEN TEA GARDEN', 'KOI POND · MINDFULNESS', '#0B2421', '#34D399', 3.4, 0.82, [-2.0, 2.22, 1.75], hit);
    this.group.add(g);
  }

  private buildSkyObservatory(): void {
    const g = new THREE.Group();
    g.position.set(ROOFTOP_OBSERVATORY_POS.x, 0, ROOFTOP_OBSERVATORY_POS.z);
    const hit: RaycastHit = {
      type: 'district',
      id: 'rooftop-observatory',
      label: 'Sky Observatory & Stargazing Deck',
      subtitle: 'North-East Parkland · Telescope Dome · Click to focus',
    };

    const stoneMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.6 });
    const base = new THREE.Mesh(new THREE.CylinderGeometry(3.5, 3.8, 0.3, 16), stoneMat);
    base.position.y = 0.15;
    base.userData.hit = hit;
    g.add(base);
    g.add(createContactAoSkirt(8.8, 8.8, 0.014, 0.72));

    const drum = new THREE.Mesh(
      new THREE.CylinderGeometry(2.6, 2.8, 3.2, 16),
      new THREE.MeshStandardMaterial({ color: 0xe2e8f0, roughness: 0.55 }),
    );
    drum.position.y = 1.9;
    drum.userData.hit = hit;
    g.add(drum);

    // Rotating observatory dome + protruding telescope barrel
    const domePivot = new THREE.Group();
    domePivot.position.set(0, 3.5, 0);
    const domeMat = new THREE.MeshStandardMaterial({ color: 0x1e3a8a, roughness: 0.35, metalness: 0.45 });
    const dome = new THREE.Mesh(new THREE.SphereGeometry(2.65, 18, 12, 0, Math.PI * 2, 0, Math.PI * 0.52), domeMat);
    dome.userData.hit = hit;
    const scope = new THREE.Mesh(
      new THREE.CylinderGeometry(0.28, 0.34, 2.8, 10),
      new THREE.MeshStandardMaterial({ color: 0x94a3b8, roughness: 0.3, metalness: 0.6 }),
    );
    scope.position.set(0, 1.45, 1.45);
    scope.rotation.x = Math.PI / 3.2;
    const lensGlow = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x38bdf8,
      emissiveIntensity: 0.95,
    });
    this.glowMats.push(lensGlow);
    const ring = new THREE.Mesh(new THREE.TorusGeometry(2.68, 0.08, 8, 24), lensGlow);
    ring.rotation.x = Math.PI / 2;
    domePivot.add(dome, scope, ring);
    this.observatoryDome = domePivot;
    g.add(domePivot);

    this.addSignBrackets(g, [0, 2.4, 2.85], 0.85, 0.3, 1.25);
    this.addSign(g, 'SKY OBSERVATORY', 'STARGAZING · ASTRO LAB', '#0B1120', '#38BDF8', 3.4, 0.85, [0, 2.4, 2.85], hit);
    this.group.add(g);
  }

  private buildCyberGym(): void {
    const g = new THREE.Group();
    g.position.set(CYBER_GYM_POS.x, 0, CYBER_GYM_POS.z);
    const hit: RaycastHit = {
      type: 'district',
      id: 'cyber-gym',
      label: 'Neon Fitness & Dojo Studio',
      subtitle: 'East-Bank Boulevard · Training & Wellness · Click to focus',
    };

    const pad = new THREE.Mesh(
      new THREE.BoxGeometry(6.4, 0.1, 3.6),
      new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.65 }),
    );
    pad.position.y = 0.05;
    pad.userData.hit = hit;
    g.add(pad);
    g.add(createContactAoSkirt(7.4, 4.6, 0.012, 0.72));

    const body = new THREE.Mesh(
      new THREE.BoxGeometry(5.6, 2.6, 3.0),
      new THREE.MeshStandardMaterial({
        color: 0x1e293b,
        roughness: 0.48,
        metalness: 0.32,
        bumpMap: getSurfaceBumpTexture('stucco'),
        bumpScale: 0.02,
      }),
    );
    body.position.y = 1.4;
    body.userData.hit = hit;
    g.add(body);

    const trimSteelMat = new THREE.MeshStandardMaterial({
      color: 0x0f172a,
      roughness: 0.42,
      metalness: 0.52,
    });
    const accentMat = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x0284c7,
      emissiveIntensity: 0.65,
      roughness: 0.3,
    });
    this.daytimeGlowMats.push(accentMat);
    // Stepped Neo-Civic rooftop cornice + subtle recessed cyan architectural light band
    const roofBase = new THREE.Mesh(new THREE.BoxGeometry(5.92, 0.16, 3.32), trimSteelMat);
    roofBase.position.y = 2.74;
    const roofAccentBand = new THREE.Mesh(new THREE.BoxGeometry(5.98, 0.06, 3.38), accentMat);
    roofAccentBand.position.y = 2.84;
    const roofCap = new THREE.Mesh(new THREE.BoxGeometry(5.6, 0.14, 3.0), trimSteelMat);
    roofCap.position.y = 2.93;

    // Rear illuminated studio window with dark mullions so south view looks crisp
    const rearGlassMat = new THREE.MeshStandardMaterial({
      color: 0xbae6fd,
      emissive: 0x0284c7,
      emissiveIntensity: 0.32,
      roughness: 0.2,
    });
    this.daytimeGlowMats.push(rearGlassMat);
    const rearGlass = new THREE.Mesh(new THREE.BoxGeometry(3.8, 1.35, 0.08), rearGlassMat);
    rearGlass.position.set(0, 1.45, 1.52);
    g.add(roofBase, roofAccentBand, roofCap, rearGlass);
    for (const mx of [-1.25, 0, 1.25]) {
      const rm = new THREE.Mesh(new THREE.BoxGeometry(0.06, 1.38, 0.11), trimSteelMat);
      rm.position.set(mx, 1.45, 1.53);
      g.add(rm);
    }

    // Front studio window with mullions + recessed architectural entry doorway (-Z face)
    const gymGlassMat = new THREE.MeshStandardMaterial({
      color: 0x7dd3fc,
      emissive: 0x0284c7,
      emissiveIntensity: 0.35,
      transparent: true,
      opacity: 0.52,
    });
    this.daytimeGlowMats.push(gymGlassMat);
    const glassPanel = new THREE.Mesh(new THREE.BoxGeometry(3.1, 1.45, 0.08), gymGlassMat);
    glassPanel.position.set(-0.75, 1.38, -1.51);
    const winFrame = new THREE.Mesh(new THREE.BoxGeometry(3.26, 1.58, 0.06), trimSteelMat);
    winFrame.position.set(-0.75, 1.38, -1.49);
    g.add(winFrame, glassPanel);
    for (const mx of [-1.5, -0.75, 0]) {
      const fm = new THREE.Mesh(new THREE.BoxGeometry(0.06, 1.48, 0.11), trimSteelMat);
      fm.position.set(mx, 1.38, -1.52);
      g.add(fm);
    }
    const doorRecess = new THREE.Mesh(new THREE.BoxGeometry(1.14, 1.92, 0.14), trimSteelMat);
    doorRecess.position.set(1.65, 1.06, -1.46);
    const doorGlass = new THREE.Mesh(new THREE.BoxGeometry(0.92, 1.76, 0.06), gymGlassMat);
    doorGlass.position.set(1.65, 1.02, -1.51);
    const doorStep = new THREE.Mesh(new THREE.BoxGeometry(1.28, 0.1, 0.34), trimSteelMat);
    doorStep.position.set(1.65, 0.12, -1.62);
    g.add(doorRecess, doorGlass, doorStep);

    this.addSignBrackets(g, [0, 3.42, -1.55], 0.85, 2.86, 1.2, Math.PI);
    this.addSign(g, 'NEON DOJO', 'FITNESS · TRAINING STUDIO', '#0F172A', '#38BDF8', 3.4, 0.85, [0, 3.42, -1.55], hit, Math.PI);
    this.group.add(g);
  }

  private buildMusicPlaza(): void {
    const g = new THREE.Group();
    g.position.set(MUSIC_PLAZA_POS.x, 0, MUSIC_PLAZA_POS.z);
    const hit: RaycastHit = {
      type: 'district',
      id: 'music-plaza',
      label: 'Neon Amphitheater & Street Stage',
      subtitle: 'East-Bank Leisure Lawn · Evening Live Music (Dusk Only) · Click to focus',
    };

    const plaza = new THREE.Mesh(
      new THREE.BoxGeometry(11.0, 0.1, 8.0),
      new THREE.MeshStandardMaterial({
        color: 0x1e293b,
        roughness: 0.72,
        bumpMap: getSurfaceBumpTexture('stone'),
        bumpScale: 0.025,
      }),
    );
    plaza.position.y = 0.05;
    plaza.userData.hit = hit;
    g.add(plaza);

    // Raised concert stage on South half
    const stage = new THREE.Mesh(
      new THREE.BoxGeometry(8.8, 0.55, 3.2),
      new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.45, metalness: 0.42 }),
    );
    stage.position.set(0, 0.32, 2.0);
    stage.userData.hit = hit;
    g.add(stage);

    // Refined Neo-Civic brushed-slate arch with warm amber architectural light inlay
    const archShellMat = new THREE.MeshStandardMaterial({
      color: 0x334155,
      roughness: 0.4,
      metalness: 0.55,
    });
    const archGlowMat = new THREE.MeshStandardMaterial({
      color: 0xf59e0b,
      emissive: 0xd97706,
      emissiveIntensity: 0.75,
      roughness: 0.3,
    });
    this.eveningOnlyGlowMats.push(archGlowMat);
    const arch = new THREE.Mesh(new THREE.TorusGeometry(3.8, 0.18, 8, 24, Math.PI), archShellMat);
    arch.position.set(0, 0.6, 2.2);
    const archInlay = new THREE.Mesh(new THREE.TorusGeometry(3.64, 0.06, 6, 24, Math.PI), archGlowMat);
    archInlay.position.set(0, 0.6, 2.2);
    g.add(arch, archInlay);

    // 7 animated architectural equalizer bars (cohesive amber/cyan/indigo Solarpunk-Tech palette)
    const eqColors = [0x38bdf8, 0x0ea5e9, 0x6366f1, 0xf59e0b, 0x22d3ee, 0x6366f1, 0x38bdf8];
    for (let i = 0; i < eqColors.length; i++) {
      const m = new THREE.MeshStandardMaterial({
        color: eqColors[i],
        emissive: eqColors[i],
        emissiveIntensity: 0.75,
        roughness: 0.3,
      });
      this.eveningOnlyGlowMats.push(m);
      const bar = new THREE.Mesh(new THREE.BoxGeometry(0.45, 1.8, 0.16), m);
      bar.position.set(-2.4 + i * 0.8, 1.5, 3.25);
      this.eqBars.push(bar);
      g.add(bar);
    }

    // Audience stone benches facing the stage (aligned with MUSIC_PLAZA_SPOTS)
    const benchMat = new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.86, metalness: 0.04 });
    const bench = new THREE.Mesh(new THREE.BoxGeometry(6.8, 0.36, 0.6), benchMat);
    bench.position.set(0, 0.24, -2.6);
    g.add(bench);

    this.addSignBrackets(g, [0, 5.15, 2.2], 0.88, 4.18, 1.2, Math.PI);
    this.addSign(g, 'NEON STAGE', 'EVENING LIVE · AMPHITHEATER', '#0F172A', '#F59E0B', 3.6, 0.88, [0, 5.15, 2.2], hit, Math.PI);
    this.group.add(g);
  }

  private buildRiverPier(): void {
    const g = new THREE.Group();
    g.position.set(RIVER_PIER_POS.x, 0, RIVER_PIER_POS.z);
    const hit: RaycastHit = {
      type: 'district',
      id: 'river-pier',
      label: 'Riverside Boardwalk & Fishing Pier',
      subtitle: 'East Riverbank · Scenic Waterfront · Click to focus',
    };

    const timberMat = new THREE.MeshStandardMaterial({ color: 0x92400e, roughness: 0.72 });
    const pilingMat = new THREE.MeshStandardMaterial({ color: 0x5c3a21, roughness: 0.85 });
    const deck = new THREE.Mesh(new THREE.BoxGeometry(5.2, 0.16, 6.0), timberMat);
    deck.position.y = 0.08;
    deck.userData.hit = hit;
    g.add(deck);

    // Timber support pilings anchoring the boardwalk & fishing pier solidly into the sloped riverbank
    const pilingGeo = new THREE.CylinderGeometry(0.11, 0.13, 2.15, 7);
    for (const px of [-2.35, -0.4, 1.8]) {
      for (const pz of [-2.55, 0, 2.55]) {
        const piling = new THREE.Mesh(pilingGeo, pilingMat);
        piling.position.set(px, -1.02, pz);
        g.add(piling);
      }
    }

    // Timber shelter pavilion on East side of boardwalk (matches SOLID_BUILDING_OBSTACLES['river-pier-shelter'])
    const roofMat = new THREE.MeshStandardMaterial({ color: 0x0f766e, roughness: 0.86, metalness: 0.04 });
    for (const [px, pz] of [[0.4, -2.0], [2.2, -2.0], [0.4, 2.0], [2.2, 2.0]]) {
      const post = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.09, 2.2, 6), timberMat);
      post.position.set(px, 1.2, pz);
      g.add(post);
    }
    const shelterRoof = new THREE.Mesh(new THREE.BoxGeometry(2.4, 0.2, 4.6), roofMat);
    shelterRoof.position.set(1.3, 2.35, 0);
    shelterRoof.userData.hit = hit;
    g.add(shelterRoof);

    // Waterfront safety rail + warm glowing bollards along the West edge facing East River
    const bollardGlow = new THREE.MeshStandardMaterial({
      color: 0xfef08a,
      emissive: 0xf59e0b,
      emissiveIntensity: 0.85,
    });
    this.glowMats.push(bollardGlow);
    for (const bz of [-2.6, -1.15, 1.15, 2.6]) {
      const post = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.09, 0.9, 6), timberMat);
      post.position.set(-2.45, 0.55, bz);
      const bulb = new THREE.Mesh(new THREE.SphereGeometry(0.11, 8, 6), bollardGlow);
      bulb.position.set(-2.45, 1.06, bz);
      g.add(post, bulb);
    }
    // Split west safety rail cleanly on either side of the fishing jetty entrance
    for (const rz of [-1.88, 1.88]) {
      const rail = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.1, 1.55), timberMat);
      rail.position.set(-2.45, 0.82, rz);
      g.add(rail);
    }

    // Extended wooden fishing jetty projecting West (-X) out over the East River water surface
    const jetty = new THREE.Mesh(new THREE.BoxGeometry(4.4, 0.16, 2.4), timberMat);
    jetty.position.set(-4.7, 0.06, 0);
    jetty.userData.hit = hit;
    g.add(jetty);
    for (const jx of [-3.6, -5.2, -6.7]) {
      for (const jz of [-1.05, 1.05]) {
        const jp = new THREE.Mesh(pilingGeo, pilingMat);
        jp.position.set(jx, -1.04, jz);
        g.add(jp);
      }
    }
    for (const jz of [-1.1, 1.1]) {
      const jRail = new THREE.Mesh(new THREE.BoxGeometry(4.2, 0.08, 0.08), timberMat);
      jRail.position.set(-4.7, 0.78, jz);
      const jPost = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.08, 0.88, 6), timberMat);
      jPost.position.set(-6.75, 0.52, jz);
      const jBulb = new THREE.Mesh(new THREE.SphereGeometry(0.1, 8, 6), bollardGlow);
      jBulb.position.set(-6.75, 1.02, jz);
      g.add(jRail, jPost, jBulb);
    }

    this.addSignBrackets(g, [1.3, 2.9, 0], 0.72, 2.42, 0.95, -Math.PI / 2);
    this.addSign(g, 'RIVER PIER', 'BOARDWALK · WATERFRONT', '#08262A', '#38BDF8', 2.8, 0.72, [1.3, 2.9, 0], hit, -Math.PI / 2);
    this.group.add(g);
  }

  onEnvironment(phase: TimeOfDayPhase, hour: number, dramaticSeasons = this.dramaticSeasons): void {
    this.dramaticSeasons = dramaticSeasons;
    const clock = resolveCityClock('auto', new Date(), { dramaticSeasons });
    const blended = resolveBlendedEnvironment(hour, clock.season, clock.sunriseHour, clock.sunsetHour);
    const nightGlow = Math.max(0, Math.min(1, blended.lampEmissiveIntensity / 1.9));
    for (const m of this.glowMats) {
      m.emissiveIntensity = 0.02 + nightGlow * 0.82;
    }
    // Daytime-focused venues (Cyber Gym) stay subtle in Day, glow warmly in Dusk, and dim at Night
    const gymIntensity = phase === 'dusk' ? 1.1 : phase === 'night' ? 0.1 : 0.04;
    for (const m of this.daytimeGlowMats) {
      m.emissiveIntensity = gymIntensity;
    }
    // Amphitheater hosts live shows in the evening (dusk) only
    this.isAmphitheaterLive = phase === 'dusk';
    const stageIntensity = this.isAmphitheaterLive ? 1.15 : 0.03;
    for (const m of this.eveningOnlyGlowMats) {
      m.emissiveIntensity = stageIntensity;
    }
  }

  update(dt: number, elapsed: number, _snapshot: VillageWorldSnapshot): void {
    if (this.observatoryDome) {
      this.observatoryDome.rotation.y += dt * 0.22;
    }
    const idleBlend = 1 - Math.exp(-Math.min(Math.max(dt, 0.001), 0.1) * 5.0);
    this.eqBars.forEach((bar, i) => {
      const targetS = this.isAmphitheaterLive
        ? 0.45 + Math.abs(Math.sin(elapsed * 3.2 + i * 0.9)) * 0.85
        : 0.14;
      const s = this.isAmphitheaterLive
        ? targetS
        : bar.scale.y + (targetS - bar.scale.y) * idleBlend;
      bar.scale.y = s;
      bar.position.y = 0.65 + s * 0.85;
    });
    for (const k of this.koiFish) {
      const a = elapsed * 0.65 + k.angle;
      k.mesh.position.x = 2.8 + Math.cos(a) * k.radius;
      k.mesh.position.z = -0.3 + Math.sin(a) * k.radius;
      k.mesh.rotation.y = -a;
    }
  }

  dispose(): void {
    for (const d of this.disposables) d.dispose();
    this.disposables = [];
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
    this.eqBars = [];
    this.koiFish = [];
    this.glowMats = [];
    this.daytimeGlowMats = [];
    this.eveningOnlyGlowMats = [];
    this.group.clear();
    this.group.removeFromParent();
  }
}

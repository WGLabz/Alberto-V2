import * as THREE from 'three';
import { resolveCityClock } from '../engine/CityClock';
import { resolveBlendedEnvironment } from '../engine/LightingTheme';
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
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 88;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, 256, 88);
    ctx.strokeStyle = accent;
    ctx.lineWidth = 4;
    ctx.strokeRect(4, 4, 248, 80);
    ctx.fillStyle = accent;
    ctx.font = 'bold 24px ui-sans-serif, system-ui, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(title, 128, 32, 232);
    ctx.fillStyle = '#E2E8F0';
    ctx.font = '600 14px ui-monospace, monospace';
    ctx.fillText(subtitle, 128, 62, 232);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  return tex;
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
  private textures: THREE.Texture[] = [];
  private observatoryDome: THREE.Group | null = null;
  private eqBars: THREE.Mesh[] = [];
  private koiFish: Array<{ mesh: THREE.Mesh; angle: number; radius: number }> = [];
  private dramaticSeasons = false;

  mount(ctx: PropMountContext): void {
    this.dramaticSeasons = Boolean(ctx.dramaticSeasons);
    this.buildTechCoffeeLab();
    this.buildZenGarden();
    this.buildSkyObservatory();
    this.buildCyberGym();
    this.buildMusicPlaza();
    this.buildRiverPier();
    batchStaticMeshes(this.group, [
      this.observatoryDome,
      ...this.eqBars,
      ...this.koiFish.map((k) => k.mesh),
    ]);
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
    const mat = new THREE.MeshStandardMaterial({
      map: tex,
      emissive: new THREE.Color(accent),
      emissiveMap: tex,
      emissiveIntensity: 0.65,
      roughness: 0.3,
    });
    this.glowMats.push(mat);
    const sign = new THREE.Mesh(new THREE.BoxGeometry(w, h, 0.12), mat);
    sign.position.set(pos[0], pos[1], pos[2]);
    sign.rotation.y = rotY;
    sign.userData.hit = hit;
    parent.add(sign);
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

    const brickMat = new THREE.MeshStandardMaterial({ color: 0x7c3f2c, roughness: 0.72 });
    const body = new THREE.Mesh(new THREE.BoxGeometry(5.2, 2.5, 3.0), brickMat);
    body.position.set(0, 1.35, -0.2);
    body.userData.hit = hit;
    g.add(body);

    const glassMat = new THREE.MeshStandardMaterial({
      color: 0xfef3c7,
      emissive: 0xf59e0b,
      emissiveIntensity: 0.55,
      transparent: true,
      opacity: 0.75,
    });
    this.glowMats.push(glassMat);
    const windowPanel = new THREE.Mesh(new THREE.BoxGeometry(4.2, 1.4, 0.1), glassMat);
    windowPanel.position.set(0, 1.3, 1.32);
    g.add(windowPanel);

    const roof = new THREE.Mesh(
      new THREE.BoxGeometry(5.6, 0.24, 3.5),
      new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.45 }),
    );
    roof.position.set(0, 2.7, -0.15);
    roof.userData.hit = hit;
    g.add(roof);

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
      new THREE.MeshLambertMaterial({ color: 0xd6cfc2 }),
    );
    sandPad.position.y = 0.05;
    sandPad.userData.hit = hit;
    g.add(sandPad);

    // Timber Tea Pagoda on West half
    const woodMat = new THREE.MeshStandardMaterial({ color: 0x78350f, roughness: 0.68 });
    const roofMat = new THREE.MeshStandardMaterial({ color: 0x115e59, roughness: 0.45 });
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
    const rimMat = new THREE.MeshLambertMaterial({ color: 0x64748b });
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

    // 3 animated orange/white koi fish circling inside the pond
    const koiMat = new THREE.MeshLambertMaterial({ color: 0xf97316 });
    for (let k = 0; k < 3; k++) {
      const koi = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.06, 0.34), koiMat);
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

    this.addSign(g, 'ZEN TEA GARDEN', 'KOI POND · MINDFULNESS', '#0B2421', '#34D399', 3.4, 0.82, [-2.0, 2.55, 1.15], hit);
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

    const body = new THREE.Mesh(
      new THREE.BoxGeometry(5.6, 2.6, 3.0),
      new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.45, metalness: 0.35 }),
    );
    body.position.y = 1.4;
    body.userData.hit = hit;
    g.add(body);

    const neonMat = new THREE.MeshStandardMaterial({
      color: 0x22d3ee,
      emissive: 0x06b6d4,
      emissiveIntensity: 0.95,
    });
    this.daytimeGlowMats.push(neonMat);
    const roofTrim = new THREE.Mesh(new THREE.BoxGeometry(5.9, 0.18, 3.3), neonMat);
    roofTrim.position.y = 2.75;
    g.add(roofTrim);

    const gymGlassMat = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x0ea5e9,
      emissiveIntensity: 0.4,
      transparent: true,
      opacity: 0.45,
    });
    this.daytimeGlowMats.push(gymGlassMat);
    const glassPanel = new THREE.Mesh(
      new THREE.BoxGeometry(4.4, 1.5, 0.1),
      gymGlassMat,
    );
    glassPanel.position.set(0, 1.3, -1.52);
    g.add(glassPanel);

    this.addSign(g, 'NEON DOJO', 'FITNESS · TRAINING STUDIO', '#081B26', '#22D3EE', 3.4, 0.85, [0, 3.35, -1.55], hit, Math.PI);
    this.group.add(g);
  }

  private buildMusicPlaza(): void {
    const g = new THREE.Group();
    g.position.set(MUSIC_PLAZA_POS.x, 0, MUSIC_PLAZA_POS.z);
    const hit: RaycastHit = {
      type: 'district',
      id: 'music-plaza',
      label: 'Neon Amphitheater & Street Stage',
      subtitle: 'East-Bank Leisure Lawn · Live Music & Hangout · Click to focus',
    };

    const plaza = new THREE.Mesh(
      new THREE.BoxGeometry(11.0, 0.1, 8.0),
      new THREE.MeshStandardMaterial({ color: 0x1e1b4b, roughness: 0.72 }),
    );
    plaza.position.y = 0.05;
    plaza.userData.hit = hit;
    g.add(plaza);

    // Raised concert stage on South half
    const stage = new THREE.Mesh(
      new THREE.BoxGeometry(8.8, 0.55, 3.2),
      new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.45, metalness: 0.4 }),
    );
    stage.position.set(0, 0.32, 2.0);
    stage.userData.hit = hit;
    g.add(stage);

    const archMat = new THREE.MeshStandardMaterial({
      color: 0xec4899,
      emissive: 0xec4899,
      emissiveIntensity: 0.9,
    });
    this.glowMats.push(archMat);
    const arch = new THREE.Mesh(new THREE.TorusGeometry(3.8, 0.18, 8, 24, Math.PI), archMat);
    arch.position.set(0, 0.6, 2.2);
    g.add(arch);

    // 7 animated neon equalizer bars behind the stage
    const eqColors = [0x38bdf8, 0xa855f7, 0xec4899, 0xf59e0b, 0x22d3ee, 0xa855f7, 0x38bdf8];
    for (let i = 0; i < eqColors.length; i++) {
      const m = new THREE.MeshStandardMaterial({
        color: eqColors[i],
        emissive: eqColors[i],
        emissiveIntensity: 0.95,
      });
      this.glowMats.push(m);
      const bar = new THREE.Mesh(new THREE.BoxGeometry(0.45, 1.8, 0.16), m);
      bar.position.set(-2.4 + i * 0.8, 1.5, 3.25);
      this.eqBars.push(bar);
      g.add(bar);
    }

    // Audience stone benches facing the stage (aligned with MUSIC_PLAZA_SPOTS)
    const benchMat = new THREE.MeshLambertMaterial({ color: 0x475569 });
    const bench = new THREE.Mesh(new THREE.BoxGeometry(6.8, 0.36, 0.6), benchMat);
    bench.position.set(0, 0.24, -2.6);
    g.add(bench);

    this.addSign(g, 'NEON STAGE', 'LIVE MUSIC · AMPHITHEATER', '#1E0B26', '#EC4899', 3.6, 0.88, [0, 4.75, 2.2], hit, Math.PI);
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
    const roofMat = new THREE.MeshStandardMaterial({ color: 0x0f766e, roughness: 0.5 });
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
    for (const bz of [-2.6, 0, 2.6]) {
      const post = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.09, 0.9, 6), timberMat);
      post.position.set(-2.45, 0.55, bz);
      const bulb = new THREE.Mesh(new THREE.SphereGeometry(0.11, 8, 6), bollardGlow);
      bulb.position.set(-2.45, 1.06, bz);
      g.add(post, bulb);
    }
    const rail = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.1, 5.4), timberMat);
    rail.position.set(-2.45, 0.82, 0);
    g.add(rail);

    this.addSign(g, 'RIVER PIER', 'BOARDWALK · WATERFRONT', '#08262A', '#38BDF8', 2.8, 0.72, [1.3, 2.9, 0], hit, -Math.PI / 2);
    this.group.add(g);
  }

  onEnvironment(phase: TimeOfDayPhase, hour: number, dramaticSeasons = this.dramaticSeasons): void {
    this.dramaticSeasons = dramaticSeasons;
    const clock = resolveCityClock('auto', new Date(), { dramaticSeasons });
    const blended = resolveBlendedEnvironment(hour, clock.season, clock.sunriseHour, clock.sunsetHour);
    const nightGlow = Math.max(0, Math.min(1, (blended.lampEmissiveIntensity - 0.12) / 1.8));
    for (const m of this.glowMats) {
      m.emissiveIntensity = 0.35 + nightGlow * 1.15;
    }
    // Daytime-focused venues (Cyber Gym) glow warmly in Evening (dusk) and dim at Night when closed
    const gymIntensity = phase === 'dusk' ? 1.55 : phase === 'night' ? 0.12 : 0.45;
    for (const m of this.daytimeGlowMats) {
      m.emissiveIntensity = gymIntensity;
    }
  }

  update(dt: number, elapsed: number, _snapshot: VillageWorldSnapshot): void {
    if (this.observatoryDome) {
      this.observatoryDome.rotation.y += dt * 0.22;
    }
    this.eqBars.forEach((bar, i) => {
      const s = 0.45 + Math.abs(Math.sin(elapsed * 3.2 + i * 0.9)) * 0.85;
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
    this.group.clear();
    this.group.removeFromParent();
  }
}

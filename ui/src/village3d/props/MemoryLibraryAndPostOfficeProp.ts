import * as THREE from 'three';
import { createCivicSignTexture, createFramedSignMaterials } from '../engine/LightingTheme';
import {
  buildRoadRoute,
  clampOutOfSolids,
  isInsideOffice,
  OFFICE_DOOR_POS,
} from '../world/LayoutPlanner';
import type {
  MemoryLibraryStats,
  PostOfficeStats,
  PropMountContext,
  RaycastHit,
  TimeOfDayPhase,
  Vec3Tuple,
  VillageProp,
  VillageWorldSnapshot,
} from '../types';

// Grand Memory Library Campus — Open Far-West Meadow (outside Downtown, Skyline, Monorail, Tunnels & Main Blvd!)
export const MEMORY_LIBRARY_POS: Vec3Tuple = { x: -78.0, y: 0, z: 8.0 };

// Telegram Post Office — Open South-West Boulevard plot cleanly west of West Playground (-20.2)
export const POST_OFFICE_POS: Vec3Tuple = { x: -27.5, y: 0, z: 4.8 };
export const POST_OFFICE_DOOR: Vec3Tuple = { x: -27.5, y: 0, z: 2.35 };
const POST_STATS_STORAGE_KEY = 'alberto_village_post_stats_v1';

function loadPersistedPostStats(): { inbound: number; outbound: number } {
  try {
    const raw = localStorage.getItem(POST_STATS_STORAGE_KEY);
    if (!raw) return { inbound: 0, outbound: 0 };
    const parsed = JSON.parse(raw) as { inbound?: unknown; outbound?: unknown };
    return {
      inbound: typeof parsed.inbound === 'number' && Number.isFinite(parsed.inbound) ? parsed.inbound : 0,
      outbound: typeof parsed.outbound === 'number' && Number.isFinite(parsed.outbound) ? parsed.outbound : 0,
    };
  } catch {
    return { inbound: 0, outbound: 0 };
  }
}

function savePersistedPostStats(inbound: number, outbound: number): void {
  try {
    localStorage.setItem(POST_STATS_STORAGE_KEY, JSON.stringify({ inbound, outbound }));
  } catch {
    // Ignore storage quota/privacy errors
  }
}

export type CourierPhase =
  | 'idle_at_post'
  | 'delivering_to_master'
  | 'handing_off'
  | 'returning_to_post'
  | 'fetching_reply'
  | 'delivering_reply_to_post';

function makeBannerTex(title: string, subtitle: string, bg: string, border: string, fg = '#f8fafc'): THREE.CanvasTexture {
  return createCivicSignTexture(title, subtitle, border, { bgHex: bg, titleHex: fg });
}

/** Creates a crisp double-sided framed signboard that responds to lighting and reads left-to-right from BOTH sides. */
function createDoubleSidedSign(
  width: number,
  height: number,
  tex: THREE.Texture,
  depthWrite = true,
  glowList?: THREE.MeshStandardMaterial[],
): THREE.Group {
  const g = new THREE.Group();
  const faceMat = new THREE.MeshStandardMaterial({
    map: tex,
    emissive: new THREE.Color(0xffffff),
    emissiveMap: tex,
    emissiveIntensity: 0.45,
    roughness: 0.38,
    metalness: 0.1,
    transparent: !depthWrite,
    depthWrite,
    side: THREE.FrontSide,
  });
  if (glowList) glowList.push(faceMat);
  const frameMat = new THREE.MeshStandardMaterial({
    color: 0x0f172a,
    roughness: 0.5,
    metalness: 0.48,
  });
  const box = new THREE.Mesh(
    new THREE.BoxGeometry(width, height, 0.08),
    createFramedSignMaterials(faceMat, frameMat),
  );
  g.add(box);
  return g;
}

function makeCourierBubble(text: string): { sprite: THREE.Sprite; canvas: HTMLCanvasElement } {
  const canvas = document.createElement('canvas');
  canvas.width = 320;
  canvas.height = 64;
  const tex = new THREE.CanvasTexture(canvas);
  const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false });
  const sprite = new THREE.Sprite(mat);
  sprite.scale.set(2.8, 0.56, 1);
  sprite.visible = false;
  updateCourierBubble(sprite, canvas, text);
  return { sprite, canvas };
}

function updateCourierBubble(sprite: THREE.Sprite, canvas: HTMLCanvasElement, text: string): void {
  if (!text) {
    sprite.visible = false;
    return;
  }
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = 'rgba(2, 132, 199, 0.92)';
    ctx.beginPath();
    ctx.roundRect(8, 8, 304, 46, 16);
    ctx.fill();
    ctx.strokeStyle = '#bae6fd';
    ctx.lineWidth = 2.5;
    ctx.stroke();
    ctx.fillStyle = '#ffffff';
    ctx.font = 'bold 18px sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, 160, 32, 288);
  }
  const mat = sprite.material as THREE.SpriteMaterial;
  if (mat.map) mat.map.needsUpdate = true;
  sprite.visible = true;
}

export class MemoryLibraryAndPostOfficeProp implements VillageProp {
  readonly id = 'memory-library-and-post-office';

  private root = new THREE.Group();
  private libraryGroup = new THREE.Group();
  private postGroup = new THREE.Group();

  // Library animations & live stats
  private graphConstellation = new THREE.Group();
  private vectorBars: THREE.Mesh[] = [];
  private graphGlowMats: THREE.MeshStandardMaterial[] = [];
  private signGlowMats: THREE.MeshStandardMaterial[] = [];
  private accentGlowMats: THREE.MeshStandardMaterial[] = [];
  private envGlowScale = 1.0;
  private bookStacksGroup = new THREE.Group();
  private libraryStatsCanvas!: HTMLCanvasElement;
  private libraryStatsTex!: THREE.CanvasTexture;
  private lastLibrarySig = '';
  private lastGraphPulseTs = 0;
  private graphPulseUntil = 0;

  // Telegram Post Office & Live Courier state
  private mailStacksGroup = new THREE.Group();
  private postStatsCanvas!: HTMLCanvasElement;
  private postStatsTex!: THREE.CanvasTexture;
  private lastPostSig = '';
  private lastSnapshotPostStats: PostOfficeStats = { inbound: 0, outbound: 0 };
  private localInboundCount = 0;
  private localOutboundCount = 0;
  private courierGroup = new THREE.Group();
  private courierLeftLeg = new THREE.Group();
  private courierRightLeg = new THREE.Group();
  private courierLeftArm = new THREE.Group();
  private courierRightArm = new THREE.Group();
  private letterMesh!: THREE.Mesh;
  private courierBubble!: THREE.Sprite;
  private courierBubbleCanvas!: HTMLCanvasElement;
  private lastBubbleText = '';
  private postBeaconMat: THREE.MeshStandardMaterial | null = null;

  private courierPhase: CourierPhase = 'idle_at_post';
  private courierPos: Vec3Tuple = { ...POST_OFFICE_DOOR };
  private courierFacing = Math.PI;
  private courierWaypoints: Vec3Tuple[] = [];
  private courierStuckSec = 0;
  private courierSlideSign = 1;
  private courierRerouteAttempts = 0;
  private courierBestDist = Infinity;
  private courierNoProgressSec = 0;
  private handoffRemainingSec = 0;
  private pendingReplySummary = 'Telegram reply sent!';
  private seenTelegramPackets = new Set<string>();
  private getMasterPos: () => Vec3Tuple;
  private getAgentPos: (agentId: string) => Vec3Tuple | null;

  constructor(options?: {
    getMasterPos?: () => Vec3Tuple;
    getAgentPos?: (agentId: string) => Vec3Tuple | null;
  }) {
    this.getMasterPos = options?.getMasterPos ?? (() => ({ x: 10.2, y: 0, z: -9.8 }));
    this.getAgentPos = options?.getAgentPos ?? (() => null);
    const saved = loadPersistedPostStats();
    this.localInboundCount = saved.inbound;
    this.localOutboundCount = saved.outbound;
  }

  mount(ctx: PropMountContext): void {
    this.root.name = 'memory-library-and-post-office';
    this.buildGrandMemoryLibrary();
    this.buildTelegramPostOffice();
    this.buildCourierMesh();
    this.root.add(this.libraryGroup);
    this.root.add(this.postGroup);
    this.root.add(this.courierGroup);
    this.onEnvironment(ctx.phase, ctx.hour);
    ctx.root.add(this.root);
  }

  private buildGrandMemoryLibrary(): void {
    const g = this.libraryGroup;
    g.name = 'grand-memory-library';
    g.position.set(MEMORY_LIBRARY_POS.x, 0, MEMORY_LIBRARY_POS.z);

    const hit: RaycastHit = {
      type: 'memory_library',
      id: 'grand-memory-library',
      label: 'Grand Memory Library',
      subtitle: 'Graph DB Rotunda · Vector DB Atrium · Markdown Archive',
    };
    g.userData.hit = hit;

    const stoneMat = new THREE.MeshStandardMaterial({ color: '#cbd5e1', roughness: 0.72 });
    const trimMat = new THREE.MeshStandardMaterial({ color: '#1e293b', roughness: 0.45, metalness: 0.25 });
    const glassMat = new THREE.MeshStandardMaterial({
      color: '#93c5fd',
      transparent: true,
      opacity: 0.26,
      depthWrite: false,
      roughness: 0.15,
      metalness: 0.3,
    });

    // Elevated scenic stone campus terrace
    const terrace = new THREE.Mesh(new THREE.BoxGeometry(20.0, 0.35, 11.5), stoneMat);
    terrace.position.y = 0.17;
    terrace.receiveShadow = true;
    terrace.userData.hit = hit;
    g.add(terrace);

    // 1. CENTER ROTUNDA — LADYBUG GRAPH DB WING
    const rotundaBase = new THREE.Mesh(new THREE.CylinderGeometry(3.4, 3.6, 3.8, 16), glassMat);
    rotundaBase.position.set(0, 2.2, 0);
    rotundaBase.userData.hit = hit;
    g.add(rotundaBase);

    // Classical columns around the Graph DB Rotunda
    for (let i = 0; i < 8; i++) {
      const a = (i / 8) * Math.PI * 2;
      const col = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.18, 3.8, 10), stoneMat);
      col.position.set(Math.cos(a) * 3.35, 2.2, Math.sin(a) * 3.35);
      col.castShadow = true;
      g.add(col);
    }

    const dome = new THREE.Mesh(
      new THREE.SphereGeometry(3.45, 20, 12, 0, Math.PI * 2, 0, Math.PI * 0.5),
      new THREE.MeshStandardMaterial({ color: '#312e81', roughness: 0.35, metalness: 0.45 }),
    );
    dome.position.set(0, 4.1, 0);
    dome.castShadow = true;
    g.add(dome);

    // Rotating 3D Knowledge Graph Constellation inside the Rotunda
    this.graphConstellation.position.set(0, 2.4, 0);
    const nodeOffsets: Vec3Tuple[] = [
      { x: 0, y: 0.5, z: 0 },
      { x: 1.2, y: 0.1, z: 0.6 },
      { x: -1.1, y: 0.25, z: 0.7 },
      { x: 0.5, y: -0.45, z: -1.1 },
      { x: -0.9, y: -0.35, z: -0.8 },
      { x: 0.9, y: 0.85, z: -0.5 },
    ];
    const nodeColors = ['#38bdf8', '#a855f7', '#34d399', '#f59e0b', '#ec4899', '#22d3ee'];
    this.graphGlowMats = [];
    nodeOffsets.forEach((p, idx) => {
      const mat = new THREE.MeshStandardMaterial({
        color: nodeColors[idx],
        emissive: nodeColors[idx],
        emissiveIntensity: 0.9,
      });
      this.graphGlowMats.push(mat);
      const orb = new THREE.Mesh(new THREE.SphereGeometry(0.22, 12, 12), mat);
      orb.position.set(p.x, p.y, p.z);
      this.graphConstellation.add(orb);
    });
    // Edges connecting graph nodes
    const edgeMat = new THREE.LineBasicMaterial({ color: '#7dd3fc', transparent: true, opacity: 0.75 });
    for (let i = 1; i < nodeOffsets.length; i++) {
      const pts = [
        new THREE.Vector3(nodeOffsets[0].x, nodeOffsets[0].y, nodeOffsets[0].z),
        new THREE.Vector3(nodeOffsets[i].x, nodeOffsets[i].y, nodeOffsets[i].z),
      ];
      this.graphConstellation.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), edgeMat));
    }
    g.add(this.graphConstellation);

    // 2. WEST WING — CHROMA VECTOR DB ATRIUM
    const vectorHall = new THREE.Mesh(new THREE.BoxGeometry(5.2, 3.2, 4.8), glassMat);
    vectorHall.position.set(-6.2, 1.95, 0.2);
    vectorHall.userData.hit = hit;
    g.add(vectorHall);
    const vectorRoof = new THREE.Mesh(new THREE.BoxGeometry(5.5, 0.25, 5.1), trimMat);
    vectorRoof.position.set(-6.2, 3.65, 0.2);
    g.add(vectorRoof);

    // Glowing embedding vector prism columns inside West Wing
    this.vectorBars = [];
    const barMat = new THREE.MeshStandardMaterial({
      color: '#10b981',
      emissive: '#34d399',
      emissiveIntensity: 0.85,
      roughness: 0.2,
    });
    this.accentGlowMats.push(barMat);
    for (let row = 0; row < 2; row++) {
      for (let col = 0; col < 4; col++) {
        const bar = new THREE.Mesh(new THREE.BoxGeometry(0.35, 1.5, 0.35), barMat);
        bar.position.set(-7.6 + col * 0.95, 1.35, -0.5 + row * 1.4);
        this.vectorBars.push(bar);
        g.add(bar);
      }
    }

    // 3. EAST WING — MARKDOWN & TOMBSTONE ARCHIVE HALL
    const mdHall = new THREE.Mesh(new THREE.BoxGeometry(5.2, 3.2, 4.8), glassMat);
    mdHall.position.set(6.2, 1.95, 0.2);
    mdHall.userData.hit = hit;
    g.add(mdHall);
    const mdRoof = new THREE.Mesh(new THREE.BoxGeometry(5.5, 0.25, 5.1), trimMat);
    mdRoof.position.set(6.2, 3.65, 0.2);
    g.add(mdRoof);

    // Illuminated bookshelves inside Markdown Wing
    const shelfWood = new THREE.MeshStandardMaterial({ color: '#78350f', roughness: 0.65 });
    const bookColors = ['#f59e0b', '#38bdf8', '#f43f5e', '#a855f7'];
    for (let s = 0; s < 3; s++) {
      const sx = 4.6 + s * 1.6;
      const shelf = new THREE.Mesh(new THREE.BoxGeometry(0.32, 2.2, 3.4), shelfWood);
      shelf.position.set(sx, 1.45, 0.2);
      g.add(shelf);
      const stripeMat = new THREE.MeshStandardMaterial({
        color: bookColors[s % bookColors.length],
        emissive: bookColors[s % bookColors.length],
        emissiveIntensity: 0.35,
      });
      this.accentGlowMats.push(stripeMat);
      const stripe = new THREE.Mesh(
        new THREE.BoxGeometry(0.36, 0.25, 3.2),
        stripeMat,
      );
      stripe.position.set(sx, 1.9, 0.2);
      g.add(stripe);
    }

    // Signage for Grand Library & its 3 Wings (framed double-sided signs with vertical steel support struts)
    const signStrutMat = new THREE.MeshStandardMaterial({
      color: 0x1e293b,
      roughness: 0.42,
      metalness: 0.55,
    });
    const mainSign = createDoubleSidedSign(
      5.2,
      1.15,
      makeBannerTex('GRAND MEMORY LIBRARY', 'GRAPH · VECTOR · MARKDOWN', '#0f172a', '#a855f7'),
      true,
      this.signGlowMats,
    );
    mainSign.position.set(0, 6.2, 3.6);
    for (const sx of [-2.0, 2.0]) {
      const mainStrut = new THREE.Mesh(new THREE.BoxGeometry(0.14, 5.34, 0.14), signStrutMat);
      mainStrut.position.set(sx, 3.0, 3.6);
      g.add(mainStrut);
    }
    g.add(mainSign);

    const vecSign = createDoubleSidedSign(
      3.2,
      0.72,
      makeBannerTex('VECTOR DB', 'CHROMA EMBEDDINGS', '#064e3b', '#34d399'),
      true,
      this.signGlowMats,
    );
    vecSign.position.set(-6.2, 4.25, 2.75);
    for (const sx of [-7.35, -5.05]) {
      const vecStrut = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.38, 0.1), signStrutMat);
      vecStrut.position.set(sx, 3.76, 2.72);
      g.add(vecStrut);
    }
    g.add(vecSign);

    const mdSign = createDoubleSidedSign(
      3.2,
      0.72,
      makeBannerTex('MARKDOWN VAULT', 'NARRATIVE & TOMBSTONES', '#451a03', '#fbbf24'),
      true,
      this.signGlowMats,
    );
    mdSign.position.set(6.2, 4.25, 2.75);
    for (const sx of [5.05, 7.35]) {
      const mdStrut = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.38, 0.1), signStrutMat);
      mdStrut.position.set(sx, 3.76, 2.72);
      g.add(mdStrut);
    }
    g.add(mdSign);

    // Dynamic 3D Book Stacks container (grows as Memory docs & facts increase!)
    this.bookStacksGroup.name = 'library-book-stacks';
    g.add(this.bookStacksGroup);

    // Live Library Stats LED Board on the front terrace (mounted on twin brushed-steel pedestals)
    this.libraryStatsCanvas = document.createElement('canvas');
    this.libraryStatsCanvas.width = 440;
    this.libraryStatsCanvas.height = 76;
    this.libraryStatsTex = new THREE.CanvasTexture(this.libraryStatsCanvas);
    const statsBoard = createDoubleSidedSign(5.6, 0.96, this.libraryStatsTex, false, this.signGlowMats);
    statsBoard.position.set(0, 1.45, 5.15);
    const standMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.4, metalness: 0.5 });
    for (const sx of [-2.2, 2.2]) {
      const stand = new THREE.Mesh(new THREE.BoxGeometry(0.14, 1.15, 0.14), standMat);
      stand.position.set(sx, 0.58, 5.15);
      g.add(stand);
    }
    g.add(statsBoard);
    this.renderLibraryStats({ docs: 0, facts: 0, entities: 0, vectors: 0 });
  }

  private renderLibraryStats(stats: MemoryLibraryStats): void {
    const sig = `${stats.docs}:${stats.facts}:${stats.entities}:${stats.vectors}`;
    if (sig === this.lastLibrarySig) return;
    this.lastLibrarySig = sig;

    const ctx = this.libraryStatsCanvas.getContext('2d');
    if (ctx) {
      ctx.clearRect(0, 0, this.libraryStatsCanvas.width, this.libraryStatsCanvas.height);
      ctx.fillStyle = 'rgba(15, 23, 42, 0.92)';
      ctx.beginPath();
      ctx.roundRect(4, 4, 432, 68, 12);
      ctx.fill();
      ctx.strokeStyle = '#a855f7';
      ctx.lineWidth = 3;
      ctx.stroke();

      ctx.fillStyle = '#f8fafc';
      ctx.font = 'bold 20px monospace';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(
        `BOOKS ${stats.docs}  ·  FACTS ${stats.facts}  ·  VECS ${stats.vectors}`,
        220,
        26,
        408,
      );
      ctx.fillStyle = '#94a3b8';
      ctx.font = '600 14px sans-serif';
      ctx.fillText(`Entities: ${stats.entities} · Live Knowledge Archive`, 220, 52, 408);
    }
    this.libraryStatsTex.needsUpdate = true;

    // Update single pooled InstancedMesh of physical 3D book stacks (zero per-update geo/mat churn)
    const visualBooks = Math.max(4, Math.min(36, stats.docs * 2 + Math.ceil(stats.facts / 2)));
    let inst = this.bookStacksGroup.children[0] as THREE.InstancedMesh | undefined;
    if (!inst) {
      const bookGeo = new THREE.BoxGeometry(0.42, 0.11, 0.30);
      const bookMat = new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.86, metalness: 0.04 });
      inst = new THREE.InstancedMesh(bookGeo, bookMat, 36);
      inst.castShadow = true;
      const palette = ['#f59e0b', '#38bdf8', '#a855f7', '#10b981', '#f43f5e', '#eab308'];
      const dummy = new THREE.Object3D();
      const color = new THREE.Color();
      for (let i = 0; i < 36; i++) {
        const pile = Math.floor(i / 6);
        const level = i % 6;
        const px = 4.1 + (pile % 3) * 1.95;
        const pz = pile < 3 ? 3.4 : 4.25;
        dummy.position.set(px, 0.41 + level * 0.115, pz);
        dummy.rotation.set(0, ((i * 19) % 7 - 3) * 0.08, 0);
        dummy.updateMatrix();
        inst.setMatrixAt(i, dummy.matrix);
        color.set(palette[i % palette.length]);
        inst.setColorAt(i, color);
      }
      inst.instanceMatrix.needsUpdate = true;
      if (inst.instanceColor) inst.instanceColor.needsUpdate = true;
      this.bookStacksGroup.add(inst);
    }
    inst.count = visualBooks;
  }

  private buildTelegramPostOffice(): void {
    const g = this.postGroup;
    g.name = 'telegram-post-office';
    g.position.set(POST_OFFICE_POS.x, 0, POST_OFFICE_POS.z);

    const hit: RaycastHit = {
      type: 'post_office',
      id: 'telegram-post-office',
      label: 'Telegram Post Office',
      subtitle: 'Live Telegram inbound & outbound courier station',
    };
    g.userData.hit = hit;

    const wallMat = new THREE.MeshStandardMaterial({ color: '#f1f5f9', roughness: 0.7 });
    const postBlue = new THREE.MeshStandardMaterial({ color: '#0284c7', roughness: 0.4, metalness: 0.2 });
    const trimMat = new THREE.MeshStandardMaterial({ color: '#0f172a', roughness: 0.5 });

    // Main Post Office building
    const base = new THREE.Mesh(new THREE.BoxGeometry(5.0, 2.7, 3.6), wallMat);
    base.position.y = 1.35;
    base.castShadow = true;
    base.receiveShadow = true;
    base.userData.hit = hit;
    g.add(base);

    const roof = new THREE.Mesh(new THREE.BoxGeometry(5.4, 0.34, 4.0), postBlue);
    roof.position.y = 2.85;
    roof.castShadow = true;
    g.add(roof);

    // Front doorway & awning facing Main Boulevard (North = -Z)
    const awning = new THREE.Mesh(new THREE.BoxGeometry(3.2, 0.14, 1.0), postBlue);
    awning.position.set(0, 2.1, -2.1);
    g.add(awning);

    const door = new THREE.Mesh(new THREE.BoxGeometry(1.15, 1.85, 0.1), trimMat);
    door.position.set(0, 0.93, -1.82);
    g.add(door);

    // Rear panoramic window + blue accent band so the south facade looks finished too
    const rearWinMat = new THREE.MeshStandardMaterial({
      color: '#bae6fd',
      emissive: '#0ea5e9',
      emissiveIntensity: 0.28,
      roughness: 0.2,
    });
    this.accentGlowMats.push(rearWinMat);
    const rearWin = new THREE.Mesh(new THREE.BoxGeometry(2.6, 1.05, 0.08), rearWinMat);
    rearWin.position.set(0, 1.45, 1.82);
    const rearBand = new THREE.Mesh(new THREE.BoxGeometry(4.42, 0.22, 0.06), postBlue);
    rearBand.position.set(0, 2.38, 1.82);
    g.add(rearWin, rearBand);

    // Iconic Blue Pillar Mailbox right outside the Post Office
    const mailbox = new THREE.Mesh(new THREE.CylinderGeometry(0.24, 0.26, 1.05, 12), postBlue);
    mailbox.position.set(-1.95, 0.52, -2.15);
    mailbox.castShadow = true;
    g.add(mailbox);
    const mailCap = new THREE.Mesh(new THREE.SphereGeometry(0.25, 12, 8, 0, Math.PI * 2, 0, Math.PI * 0.5), postBlue);
    mailCap.position.set(-1.95, 1.04, -2.15);
    g.add(mailCap);

    // Glowing Telegram Beacon mounted on roof pedestal (pulses brightly when a message is being delivered!)
    const beaconPedestal = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.36, 0.42, 8), trimMat);
    beaconPedestal.position.set(0, 2.95, 0);
    g.add(beaconPedestal);
    this.postBeaconMat = new THREE.MeshStandardMaterial({
      color: '#38bdf8',
      emissive: '#0ea5e9',
      emissiveIntensity: 0.6,
    });
    const beacon = new THREE.Mesh(new THREE.OctahedronGeometry(0.36, 0), this.postBeaconMat);
    beacon.position.set(0, 3.45, 0);
    g.add(beacon);

    // Marquee sign (framed double-sided box, supported from below by twin steel struts — zero text poke-through)
    const sign = createDoubleSidedSign(
      4.2,
      0.92,
      makeBannerTex('TELEGRAM POST OFFICE', 'COURIER DISPATCH TO BUTLER', '#0c4a6e', '#38bdf8'),
      true,
      this.signGlowMats,
    );
    sign.position.set(0, 3.55, -1.9);
    const postStandMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.4, metalness: 0.5 });
    for (const sx of [-1.75, 1.75]) {
      const strut = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.68, 0.12), postStandMat);
      strut.position.set(sx, 2.75, -1.9);
      g.add(strut);
    }
    g.add(sign);

    // Dynamic 3D Mail Crates / Letter Stacks beside the Post Office door
    this.mailStacksGroup.name = 'post-office-mail-stacks';
    g.add(this.mailStacksGroup);

    // Live Post Office IN / OUT Chat Stats Ticker mounted cleanly on the front wall between awning (y=2.17) and roof fascia (y=2.68)
    this.postStatsCanvas = document.createElement('canvas');
    this.postStatsCanvas.width = 360;
    this.postStatsCanvas.height = 68;
    this.postStatsTex = new THREE.CanvasTexture(this.postStatsCanvas);
    const postBoard = createDoubleSidedSign(3.0, 0.48, this.postStatsTex, false, this.signGlowMats);
    postBoard.position.set(0, 2.42, -1.86);
    g.add(postBoard);
    this.renderPostStats({ inbound: 0, outbound: 0 });
  }

  private renderPostStats(stats: PostOfficeStats): void {
    this.lastSnapshotPostStats = stats;
    const totalIn = stats.inbound + this.localInboundCount;
    const totalOut = stats.outbound + this.localOutboundCount;
    const sig = `${totalIn}:${totalOut}`;
    if (sig === this.lastPostSig) return;
    this.lastPostSig = sig;

    const ctx = this.postStatsCanvas.getContext('2d');
    if (ctx) {
      ctx.clearRect(0, 0, this.postStatsCanvas.width, this.postStatsCanvas.height);
      ctx.fillStyle = 'rgba(12, 74, 110, 0.94)';
      ctx.beginPath();
      ctx.roundRect(4, 4, 352, 60, 10);
      ctx.fill();
      ctx.strokeStyle = '#38bdf8';
      ctx.lineWidth = 2.5;
      ctx.stroke();

      ctx.fillStyle = '#e0f2fe';
      ctx.font = 'bold 20px monospace';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(`IN: ${totalIn}  ·  OUT: ${totalOut}`, 180, 24, 332);
      ctx.fillStyle = '#7dd3fc';
      ctx.font = '600 13px sans-serif';
      ctx.fillText('Live Chat & Telegram Mail Volume', 180, 48, 332);
    }
    this.postStatsTex.needsUpdate = true;

    // Pooled InstancedMeshes for mailbags & envelopes (zero per-update geo/mat churn)
    const mailCount = Math.max(2, Math.min(18, totalIn + totalOut));
    let bagInst = this.mailStacksGroup.children[0] as THREE.InstancedMesh | undefined;
    let envInst = this.mailStacksGroup.children[1] as THREE.InstancedMesh | undefined;
    if (!bagInst || !envInst) {
      const bagGeo = new THREE.BoxGeometry(0.32, 0.16, 0.24);
      const envGeo = new THREE.BoxGeometry(0.28, 0.08, 0.20);
      const bagMat = new THREE.MeshStandardMaterial({ color: '#d97706', roughness: 0.86, metalness: 0.04 });
      const envMat = new THREE.MeshStandardMaterial({
        color: '#f8fafc',
        emissive: '#38bdf8',
        emissiveIntensity: 0.25,
        roughness: 0.86,
        metalness: 0.04,});
      bagInst = new THREE.InstancedMesh(bagGeo, bagMat, 9);
      envInst = new THREE.InstancedMesh(envGeo, envMat, 9);
      bagInst.castShadow = true;
      envInst.castShadow = true;
      const dummy = new THREE.Object3D();
      let bIdx = 0;
      let eIdx = 0;
      for (let i = 0; i < 18; i++) {
        const col = i % 3;
        const row = Math.floor(i / 3);
        dummy.position.set(1.45 + col * 0.36, 0.12 + row * 0.17, -2.05);
        dummy.rotation.set(0, 0, 0);
        dummy.updateMatrix();
        if (i % 2 === 0) {
          bagInst.setMatrixAt(bIdx++, dummy.matrix);
        } else {
          envInst.setMatrixAt(eIdx++, dummy.matrix);
        }
      }
      bagInst.instanceMatrix.needsUpdate = true;
      envInst.instanceMatrix.needsUpdate = true;
      this.mailStacksGroup.add(bagInst, envInst);
    }
    bagInst.count = Math.ceil(mailCount / 2);
    envInst.count = Math.floor(mailCount / 2);
  }

  private buildCourierMesh(): void {
    const g = this.courierGroup;
    g.name = 'telegram-courier';
    g.scale.setScalar(1.15);

    const hit: RaycastHit = {
      type: 'post_office',
      id: 'telegram-courier',
      label: 'Telegram Messenger',
      subtitle: 'Delivers inbound Telegram messages to Master Butler',
    };
    g.userData.hit = hit;

    const uniformMat = new THREE.MeshStandardMaterial({ color: '#0284c7', roughness: 0.45 });
    const pantsMat = new THREE.MeshStandardMaterial({ color: '#1e293b', roughness: 0.6 });
    const satchelMat = new THREE.MeshStandardMaterial({ color: '#d97706', roughness: 0.5 });
    const skinMat = new THREE.MeshStandardMaterial({ color: '#fde0c2', roughness: 0.6 });

    // Legs
    this.courierLeftLeg.position.set(-0.1, 0.42, 0);
    const lLeg = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.055, 0.42, 8), pantsMat);
    lLeg.position.y = -0.21;
    this.courierLeftLeg.add(lLeg);
    g.add(this.courierLeftLeg);

    this.courierRightLeg.position.set(0.1, 0.42, 0);
    const rLeg = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.055, 0.42, 8), pantsMat);
    rLeg.position.y = -0.21;
    this.courierRightLeg.add(rLeg);
    g.add(this.courierRightLeg);

    // Torso + Mail Satchel
    const torso = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.56, 0.24), uniformMat);
    torso.position.y = 0.72;
    torso.castShadow = true;
    torso.userData.hit = hit;
    g.add(torso);

    const satchel = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.28, 0.26), satchelMat);
    satchel.position.set(0.24, 0.56, 0.02);
    g.add(satchel);

    // Arms
    this.courierLeftArm.position.set(-0.27, 0.94, 0);
    const lArm = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.045, 0.42, 8), uniformMat);
    lArm.position.y = -0.2;
    this.courierLeftArm.add(lArm);
    g.add(this.courierLeftArm);

    this.courierRightArm.position.set(0.27, 0.94, 0);
    const rArm = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.045, 0.42, 8), uniformMat);
    rArm.position.y = -0.2;
    this.courierRightArm.add(rArm);

    // Glowing Letter Envelope held in courier's right hand when delivering!
    this.letterMesh = new THREE.Mesh(
      new THREE.BoxGeometry(0.28, 0.18, 0.04),
      new THREE.MeshStandardMaterial({
        color: '#ffffff',
        emissive: '#38bdf8',
        emissiveIntensity: 0.9,
      }),
    );
    this.letterMesh.position.set(0, -0.36, 0.16);
    this.letterMesh.visible = false;
    this.courierRightArm.add(this.letterMesh);
    g.add(this.courierRightArm);

    // Head + Postal Cap
    const head = new THREE.Mesh(new THREE.SphereGeometry(0.21, 14, 14), skinMat);
    head.position.y = 1.22;
    g.add(head);

    const cap = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.23, 0.12, 12), uniformMat);
    cap.position.y = 1.38;
    g.add(cap);
    const visor = new THREE.Mesh(new THREE.BoxGeometry(0.26, 0.03, 0.16), pantsMat);
    visor.position.set(0, 1.34, 0.18);
    g.add(visor);

    const { sprite, canvas } = makeCourierBubble('');
    this.courierBubble = sprite;
    this.courierBubbleCanvas = canvas;
    this.courierBubble.position.y = 2.05;
    g.add(this.courierBubble);

    g.position.set(this.courierPos.x, this.courierPos.y, this.courierPos.z);
    g.rotation.y = this.courierFacing;
  }

  /** Trigger a live Telegram Messenger delivery run from the Post Office to the target agent! */
  dispatchDelivery(summary = 'Telegram for Butler!', targetAgentId = 'master'): void {
    this.localInboundCount += 1;
    savePersistedPostStats(this.localInboundCount, this.localOutboundCount);
    this.renderPostStats(this.lastSnapshotPostStats);
    const rawPos = this.getAgentPos(targetAgentId) ?? this.getMasterPos() ?? OFFICE_DOOR_POS;
    const target: Vec3Tuple = isInsideOffice(rawPos)
      ? { ...OFFICE_DOOR_POS }
      : { x: rawPos.x, y: 0, z: rawPos.z };
    this.courierPhase = 'delivering_to_master';
    this.courierWaypoints = buildRoadRoute(this.courierPos, target);
    this.letterMesh.visible = true;
    this.setBubble(summary);
  }

  /** Trigger a live outbound Telegram reply run from the replying agent back to the Post Office! */
  dispatchOutboundReply(summary = 'Telegram reply sent!', sourceAgentId = 'master'): void {
    this.localOutboundCount += 1;
    savePersistedPostStats(this.localInboundCount, this.localOutboundCount);
    this.renderPostStats(this.lastSnapshotPostStats);
    const rawPos = this.getAgentPos(sourceAgentId) ?? this.getMasterPos() ?? OFFICE_DOOR_POS;
    const pickupPos: Vec3Tuple = isInsideOffice(rawPos)
      ? { ...OFFICE_DOOR_POS }
      : { x: rawPos.x, y: 0, z: rawPos.z };
    this.pendingReplySummary = summary;
    if (this.courierPhase === 'idle_at_post' || this.courierPhase === 'returning_to_post') {
      // Walk to the agent to pick up the reply rather than teleporting
      this.courierPhase = 'fetching_reply';
      this.courierWaypoints = buildRoadRoute(this.courierPos, pickupPos);
      this.letterMesh.visible = false;
      this.setBubble('Picking up reply...');
      return;
    }
    this.courierPhase = 'delivering_reply_to_post';
    this.courierWaypoints = buildRoadRoute(this.courierPos, POST_OFFICE_DOOR);
    this.letterMesh.visible = true;
    this.setBubble(summary);
  }

  getBookCount(): number {
    const first = this.bookStacksGroup.children[0];
    if (first instanceof THREE.InstancedMesh) return first.count;
    return this.bookStacksGroup.children.length;
  }

  getMailCount(): number {
    let total = 0;
    for (const child of this.mailStacksGroup.children) {
      total += child instanceof THREE.InstancedMesh ? child.count : 1;
    }
    return total;
  }

  getCourierPhase(): CourierPhase {
    return this.courierPhase;
  }

  private setBubble(text: string): void {
    if (text === this.lastBubbleText) return;
    this.lastBubbleText = text;
    updateCourierBubble(this.courierBubble, this.courierBubbleCanvas, text);
  }

  onSnapshot(snapshot: VillageWorldSnapshot): void {
    if (snapshot.memoryStats) {
      this.renderLibraryStats(snapshot.memoryStats);
    }
    if (snapshot.postOfficeStats) {
      this.renderPostStats(snapshot.postOfficeStats);
    }
    if (snapshot.lastGraphPulseTs && snapshot.lastGraphPulseTs !== this.lastGraphPulseTs) {
      this.lastGraphPulseTs = snapshot.lastGraphPulseTs;
      this.graphPulseUntil = 4.0;
    }

    // Trigger live courier delivery whenever an inbound OR outbound Telegram packet arrives on the Hub bus!
    for (const [key, pkt] of Object.entries(snapshot.activePackets ?? {})) {
      if (this.seenTelegramPackets.has(key)) continue;
      if (pkt.from === 'telegram-post' || pkt.to === 'telegram-post') {
        if (this.seenTelegramPackets.size >= 256) {
          const oldest = this.seenTelegramPackets.values().next().value;
          if (oldest !== undefined) this.seenTelegramPackets.delete(oldest);
        }
        this.seenTelegramPackets.add(key);
        if (pkt.from === 'telegram-post') {
          const label =
            pkt.label || (pkt as { summary?: string }).summary || 'Telegram for Butler!';
          this.dispatchDelivery(label, pkt.to || 'master');
        } else {
          const label =
            pkt.label || (pkt as { summary?: string }).summary || 'Telegram reply sent!';
          this.dispatchOutboundReply(label, pkt.from || 'master');
        }
      }
    }
  }

  onEnvironment(phase: TimeOfDayPhase, hour: number): void {
    // Dim emissive signage & architectural accents during bright daylight so they never blow out at noon
    const noonDip = phase === 'day' ? Math.max(0, 1 - Math.abs(hour - 12.5) / 5.5) : 0;
    const signIntensity =
      phase === 'day'
        ? 0.06 - noonDip * 0.04
        : phase === 'dawn'
          ? 0.36
          : phase === 'dusk'
            ? 0.72
            : 0.86;
    const accentIntensity =
      phase === 'day'
        ? 0.08 - noonDip * 0.04
        : phase === 'dawn'
          ? 0.38
          : phase === 'dusk'
            ? 0.74
            : 0.88;
    this.envGlowScale =
      phase === 'day' ? 0.22 : phase === 'dawn' ? 0.58 : phase === 'dusk' ? 0.95 : 1.05;

    for (const mat of this.signGlowMats) {
      mat.emissiveIntensity = signIntensity;
    }
    for (const mat of this.accentGlowMats) {
      mat.emissiveIntensity = accentIntensity;
    }
  }

  update(dt: number, elapsed: number, snapshot: VillageWorldSnapshot): void {
    const safeDt = Math.min(Math.max(dt, 0.001), 0.1);

    // 1. Animate Grand Memory Library (Graph constellation + Vector DB bars scaled by live vectors)
    const pulsing = this.graphPulseUntil > 0;
    if (pulsing) this.graphPulseUntil = Math.max(0, this.graphPulseUntil - safeDt);
    this.graphConstellation.rotation.y += safeDt * (pulsing ? 1.8 : 0.45);
    this.graphConstellation.position.y = 2.4 + Math.sin(elapsed * 1.5) * 0.15;
    for (const mat of this.graphGlowMats) {
      mat.emissiveIntensity = (pulsing ? 2.0 : 0.85) * this.envGlowScale;
    }
    const vecCount = snapshot.memoryStats?.vectors ?? 0;
    const baseHeight = 0.45 + Math.min(0.85, Math.log10(vecCount + 1) * 0.28);
    const amp = pulsing ? 0.35 : 0.12;
    this.vectorBars.forEach((bar, i) => {
      const s = Math.max(0.25, baseHeight + Math.sin(elapsed * 2.2 + i * 0.7) * amp);
      bar.scale.y = s;
      bar.position.y = 0.65 + s * 0.75;
    });

    // 2. Animate Telegram Post Office Beacon & Live Courier Delivery (real events only)
    if (this.postBeaconMat) {
      const baseBeacon =
        this.courierPhase === 'delivering_to_master' ||
        this.courierPhase === 'fetching_reply' ||
        this.courierPhase === 'delivering_reply_to_post'
          ? 1.6 + Math.sin(elapsed * 10) * 0.4
          : 0.5 + Math.sin(elapsed * 2.5) * 0.2;
      this.postBeaconMat.emissiveIntensity = baseBeacon * this.envGlowScale;
    }

    let moving = false;
    if (this.courierWaypoints.length > 0) {
      const wp = this.courierWaypoints[0];
      const dx = wp.x - this.courierPos.x;
      const dz = wp.z - this.courierPos.z;
      const dist = Math.hypot(dx, dz);
      const speed =
        this.courierPhase === 'delivering_to_master' ||
        this.courierPhase === 'fetching_reply' ||
        this.courierPhase === 'delivering_reply_to_post'
          ? 4.8
          : 3.2;
      if (dist <= speed * safeDt + 0.08) {
        this.courierPos = { x: wp.x, y: 0, z: wp.z };
        this.courierWaypoints.shift();
        this.courierStuckSec = 0;
        this.courierBestDist = Infinity;
        this.courierNoProgressSec = 0;
        if (this.courierWaypoints.length === 0) {
          this.courierRerouteAttempts = 0;
        }
      } else {
        const step = (speed * safeDt) / dist;
        const prevX = this.courierPos.x;
        const prevZ = this.courierPos.z;
        const next = clampOutOfSolids({
          x: this.courierPos.x + dx * step,
          y: 0,
          z: this.courierPos.z + dz * step,
        });
        const moved = Math.hypot(next.x - prevX, next.z - prevZ);
        const nextDist = Math.hypot(wp.x - next.x, wp.z - next.z);
        if (nextDist < this.courierBestDist - 0.05) {
          this.courierBestDist = nextDist;
          this.courierNoProgressSec = 0;
        } else if (dist > 0.25) {
          this.courierNoProgressSec += safeDt;
        }
        const stalledOnWall = this.courierNoProgressSec > 1.2 && dist > 0.25;
        if (stalledOnWall || (moved < speed * safeDt * 0.15 && dist > 0.25)) {
          if (stalledOnWall) {
            this.courierNoProgressSec = 0;
            this.courierBestDist = Infinity;
            this.courierStuckSec = 1.1;
          }
          const slide = clampOutOfSolids({
            x: prevX + this.courierSlideSign * (-dz / dist) * speed * safeDt,
            y: 0,
            z: prevZ + this.courierSlideSign * (dx / dist) * speed * safeDt,
          });
          if (Math.hypot(slide.x - prevX, slide.z - prevZ) < speed * safeDt * 0.15) {
            this.courierSlideSign *= -1;
            this.courierStuckSec += safeDt;
          } else {
            this.courierPos = slide;
            this.courierStuckSec += safeDt * 0.65;
          }
          if (this.courierStuckSec > 1.0) {
            this.courierStuckSec = 0;
            this.courierBestDist = Infinity;
            this.courierNoProgressSec = 0;
            this.courierRerouteAttempts += 1;
            const goal = this.courierWaypoints[this.courierWaypoints.length - 1];
            if (goal && this.courierRerouteAttempts <= 2) {
              const rerouted = buildRoadRoute(this.courierPos, goal);
              this.courierWaypoints = rerouted.length > 0 ? rerouted : [{ ...goal }];
            } else {
              this.courierRerouteAttempts = 0;
              if (goal) {
                this.courierPos = clampOutOfSolids({ x: goal.x, y: 0, z: goal.z });
              }
              this.courierWaypoints = [];
            }
          }
        } else {
          this.courierPos = next;
          this.courierStuckSec = Math.max(0, this.courierStuckSec - safeDt * 2.0);
        }
        this.courierFacing = Math.atan2(dx, dz);
        moving = true;
      }
    } else if (this.courierPhase === 'delivering_to_master') {
      this.courierPhase = 'handing_off';
      this.handoffRemainingSec = 3.2;
      this.setBubble('Special Delivery!');
    } else if (this.courierPhase === 'fetching_reply') {
      this.courierPhase = 'delivering_reply_to_post';
      this.letterMesh.visible = true;
      this.setBubble(this.pendingReplySummary);
      this.courierWaypoints = buildRoadRoute(this.courierPos, POST_OFFICE_DOOR);
    } else if (this.courierPhase === 'handing_off') {
      this.handoffRemainingSec -= safeDt;
      if (this.handoffRemainingSec <= 0) {
        this.courierPhase = 'returning_to_post';
        this.letterMesh.visible = false;
        this.setBubble('Delivered! Back to Post');
        this.courierWaypoints = buildRoadRoute(this.courierPos, POST_OFFICE_DOOR);
      }
    } else if (this.courierPhase === 'returning_to_post' || this.courierPhase === 'delivering_reply_to_post') {
      this.courierPhase = 'idle_at_post';
      this.courierFacing = Math.PI;
      this.letterMesh.visible = false;
      this.setBubble('');
    }

    // Apply Courier Transform & Run/Wave Animation
    this.courierGroup.position.set(this.courierPos.x, this.courierPos.y, this.courierPos.z);
    this.courierGroup.rotation.y = this.courierFacing;
    if (moving) {
      const swing = Math.sin(elapsed * 12) * 0.65;
      this.courierLeftLeg.rotation.x = swing;
      this.courierRightLeg.rotation.x = -swing;
      this.courierLeftArm.rotation.x = -swing * 0.8;
      this.courierRightArm.rotation.x = this.letterMesh.visible ? -0.9 : swing * 0.8;
    } else if (this.courierPhase === 'handing_off') {
      this.courierLeftLeg.rotation.x = 0;
      this.courierRightLeg.rotation.x = 0;
      this.courierLeftArm.rotation.x = 0;
      this.courierRightArm.rotation.x = -1.3 + Math.sin(elapsed * 8) * 0.25;
    } else {
      this.courierLeftLeg.rotation.x = 0;
      this.courierRightLeg.rotation.x = 0;
      this.courierLeftArm.rotation.x = 0;
      this.courierRightArm.rotation.x = 0;
    }
  }

  dispose(): void {
    const geos = new Set<THREE.BufferGeometry>();
    const mats = new Set<THREE.Material>();
    const texs = new Set<THREE.Texture>();
    this.root.traverse((obj) => {
      const m = obj as THREE.Mesh | THREE.Sprite | THREE.Line;
      const g = (m as THREE.Mesh).geometry;
      if (g && !geos.has(g)) {
        geos.add(g);
        g.dispose();
      }
      const rm = m.material;
      if (!rm) return;
      for (const mat of Array.isArray(rm) ? rm : [rm]) {
        if (!mat || mats.has(mat)) continue;
        mats.add(mat);
        const rec = mat as unknown as Record<string, unknown>;
        for (const k of ['map', 'emissiveMap', 'alphaMap']) {
          const t = rec[k];
          if (t instanceof THREE.Texture && !texs.has(t)) {
            texs.add(t);
            t.dispose();
          }
        }
        mat.dispose();
      }
    });
    this.root.clear();
    this.root.removeFromParent();
    this.vectorBars = [];
    this.graphGlowMats = [];
    this.signGlowMats = [];
    this.accentGlowMats = [];
    this.seenTelegramPackets.clear();
  }
}

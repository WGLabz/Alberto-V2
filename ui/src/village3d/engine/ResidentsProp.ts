import * as THREE from 'three';
import { getRadialGlowTexture } from './LightingTheme';
import {
  BAKERY_POS,
  BISTRO_POS,
  BOOKSHOP_POS,
  NIGHT_MARKET_POS,
  PLAYGROUND_POS,
  POOL_POS,
} from '../props/CommunityProp';
import {
  NORTH_FOOTPATH_Z,
  SOUTH_FOOTPATH_Z,
  buildRoadRoute,
  clampOutOfSolids,
} from '../world/LayoutPlanner';
import { VENUE_DESTINATIONS } from '../world/VenueRegistry';
import type {
  PropMountContext,
  RaycastHit,
  ResidentSummary,
  TimeOfDayPhase,
  Vec3Tuple,
  VillageProp,
  VillageWorldSnapshot,
} from '../types';

// Separate Human Residential City ("Homevale") cleanly EAST of East-Bank Ave (x=98) & between Main Blvd (z=0) and South Park Lane (z=8.6)
export const HOMEVALE_CENTER: Vec3Tuple = { x: 114.0, y: 0, z: 4.7 };
export const FAMILY_APARTMENT_POS: Vec3Tuple = { x: 114.0, y: 0, z: 5.0 };
export const FAMILY_APARTMENT_DOOR: Vec3Tuple = { x: 114.0, y: 0, z: 2.55 };
export const VEGGIE_MARKET_POS: Vec3Tuple = { x: 106.2, y: 0, z: 4.6 };
export const HOMEVALE_CAFE_POS: Vec3Tuple = { x: 121.6, y: 0, z: 4.6 };
export const HOMEVALE_PARK_POS: Vec3Tuple = { x: 126.2, y: 0, z: 4.6 };

// Exterior staircase waypoints on the East flank of Family Residence (prevents floor-clipping!)
const APARTMENT_STAIR_BOTTOM: Vec3Tuple = { x: FAMILY_APARTMENT_POS.x + 3.65, y: 0.08, z: FAMILY_APARTMENT_POS.z - 1.75 };
const APARTMENT_STAIR_TOP: Vec3Tuple = { x: FAMILY_APARTMENT_POS.x + 3.65, y: 2.42, z: FAMILY_APARTMENT_POS.z + 1.2 };
const APARTMENT_FOYER_Z = FAMILY_APARTMENT_POS.z - 1.65;
const APARTMENT_UPPER_HALL_Z = FAMILY_APARTMENT_POS.z - 1.85; // Open North corridor on 2nd floor (avoids bedroom walls/beds)

function disposeObjectTree(root: THREE.Object3D): void {
  const disposedGeos = new Set<THREE.BufferGeometry>();
  const disposedMats = new Set<THREE.Material>();
  const disposedTexs = new Set<THREE.Texture>();
  root.traverse((obj) => {
    const mesh = obj as THREE.Mesh | THREE.Sprite | THREE.Line;
    const geo = (mesh as THREE.Mesh).geometry;
    if (geo && !disposedGeos.has(geo)) {
      disposedGeos.add(geo);
      geo.dispose();
    }
    const rawMat = mesh.material;
    if (!rawMat) return;
    const mats = Array.isArray(rawMat) ? rawMat : [rawMat];
    for (const mat of mats) {
      if (!mat || disposedMats.has(mat)) continue;
      disposedMats.add(mat);
      const anyMat = mat as unknown as Record<string, unknown>;
      for (const key of ['map', 'emissiveMap', 'alphaMap']) {
        const tex = anyMat[key];
        if (tex instanceof THREE.Texture && !disposedTexs.has(tex)) {
          disposedTexs.add(tex);
          tex.dispose();
        }
      }
      mat.dispose();
    }
  });
}

export const OWNER_HOUSE_VISIT_SPOTS: ReadonlyArray<{
  x: number;
  y: number;
  z: number;
  facingAngle: number;
  sit?: boolean;
  indoor?: boolean;
}> = [
  { x: FAMILY_APARTMENT_DOOR.x, y: 0.02, z: FAMILY_APARTMENT_DOOR.z - 0.15, facingAngle: 0, sit: false, indoor: false },
  { x: FAMILY_APARTMENT_DOOR.x - 0.9, y: 0.02, z: FAMILY_APARTMENT_DOOR.z - 0.15, facingAngle: 0, sit: false, indoor: false },
];

export type ResidentActivity =
  | 'chatting_pc'
  | 'dining_home'
  | 'dining_bistro'
  | 'shopping_veggies'
  | 'shopping_bakery'
  | 'strolling_together'
  | 'playground'
  | 'relaxing_room'
  | 'sleeping_room';

interface ResidentRig {
  root: THREE.Group;
  bodyGroup: THREE.Group;
  leftArm: THREE.Object3D;
  rightArm: THREE.Object3D;
  leftLeg: THREE.Object3D;
  rightLeg: THREE.Object3D;
  bubbleSprite: THREE.Sprite;
  bubbleCanvas: HTMLCanvasElement;
  lastBubble: string;
}

interface ResidentState {
  summary: ResidentSummary;
  rig: ResidentRig;
  pos: Vec3Tuple;
  facingAngle: number;
  waypoints: Vec3Tuple[];
  activity: ResidentActivity;
  activityLabel: string;
  targetPos: Vec3Tuple;
  targetFacing: number;
  sitAtTarget: boolean;
  stayRemainingSec: number;
  roomIndex: number;
  pcDeskIndex: number;
  phaseOffset: number;
  lastSoulIntentTs: number;
  activeSoulBubble?: string;
  stuckSec?: number;
  slideSign?: number;
  rerouteAttempts?: number;
  progressAnchorX?: number;
  progressAnchorZ?: number;
  progressStallSec?: number;
}

const APARTMENT_FLOOR_Y = 0.08;
const APARTMENT_UPPER_Y = 2.42;

// Home Office PC desks inside right wing of Family Apartment (ground floor)
export const APARTMENT_PC_SEATS: ReadonlyArray<{
  pos: Vec3Tuple;
  facingAngle: number;
}> = [
  { pos: { x: FAMILY_APARTMENT_POS.x + 1.35, y: APARTMENT_FLOOR_Y, z: FAMILY_APARTMENT_POS.z - 0.55 }, facingAngle: 0 },
  { pos: { x: FAMILY_APARTMENT_POS.x + 2.35, y: APARTMENT_FLOOR_Y, z: FAMILY_APARTMENT_POS.z - 0.55 }, facingAngle: 0 },
];

// Dining table chairs inside left wing of Family Apartment (ground floor)
const APARTMENT_DINING_SEATS: ReadonlyArray<{ pos: Vec3Tuple; facingAngle: number }> = [
  { pos: { x: FAMILY_APARTMENT_POS.x - 2.15, y: APARTMENT_FLOOR_Y, z: FAMILY_APARTMENT_POS.z - 0.55 }, facingAngle: Math.PI / 2 },
  { pos: { x: FAMILY_APARTMENT_POS.x - 1.15, y: APARTMENT_FLOOR_Y, z: FAMILY_APARTMENT_POS.z - 0.55 }, facingAngle: -Math.PI / 2 },
  { pos: { x: FAMILY_APARTMENT_POS.x - 1.65, y: APARTMENT_FLOOR_Y, z: FAMILY_APARTMENT_POS.z - 1.15 }, facingAngle: 0 },
  { pos: { x: FAMILY_APARTMENT_POS.x - 1.65, y: APARTMENT_FLOOR_Y, z: FAMILY_APARTMENT_POS.z + 0.05 }, facingAngle: Math.PI },
];

// Upstairs family bedrooms (second floor)
const APARTMENT_ROOMS: ReadonlyArray<{ name: string; pos: Vec3Tuple; facingAngle: number }> = [
  { name: 'Master Room', pos: { x: FAMILY_APARTMENT_POS.x - 2.0, y: APARTMENT_UPPER_Y, z: FAMILY_APARTMENT_POS.z - 0.2 }, facingAngle: Math.PI },
  { name: 'Family Room', pos: { x: FAMILY_APARTMENT_POS.x, y: APARTMENT_UPPER_Y, z: FAMILY_APARTMENT_POS.z - 0.2 }, facingAngle: Math.PI },
  { name: 'Kids Room', pos: { x: FAMILY_APARTMENT_POS.x + 2.0, y: APARTMENT_UPPER_Y, z: FAMILY_APARTMENT_POS.z - 0.2 }, facingAngle: Math.PI },
];

function drawSignTexture(text: string, bg: string, border: string, fg = '#f8fafc'): THREE.CanvasTexture {
  const canvas = document.createElement('canvas');
  canvas.width = 320;
  canvas.height = 64;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.fillStyle = bg;
    ctx.beginPath();
    ctx.roundRect(4, 6, 312, 52, 10);
    ctx.fill();
    ctx.strokeStyle = border;
    ctx.lineWidth = 3;
    ctx.stroke();
    ctx.fillStyle = fg;
    ctx.font = 'bold 24px sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, 160, 33, 288);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.needsUpdate = true;
  return tex;
}

/** Creates a crisp double-sided signboard that reads left-to-right from BOTH sides (never mirrored). */
function createDoubleSidedSign(width: number, height: number, tex: THREE.Texture): THREE.Group {
  const g = new THREE.Group();
  const geo = new THREE.PlaneGeometry(width, height);
  const mat = new THREE.MeshBasicMaterial({ map: tex, transparent: true, side: THREE.FrontSide });
  const front = new THREE.Mesh(geo, mat);
  front.position.z = 0.015;
  const back = new THREE.Mesh(geo, mat);
  back.position.z = -0.015;
  back.rotation.y = Math.PI;
  g.add(front, back);
  return g;
}

function makeNameplateSprite(label: string, colorHex: string): THREE.Sprite {
  const tex = drawSignTexture(label.slice(0, 18), 'rgba(15, 23, 42, 0.88)', colorHex);
  const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false });
  const sprite = new THREE.Sprite(mat);
  sprite.scale.set(1.28, 0.3, 1);
  return sprite;
}

function createBubbleSprite(): { sprite: THREE.Sprite; canvas: HTMLCanvasElement } {
  const canvas = document.createElement('canvas');
  canvas.width = 320;
  canvas.height = 64;
  const tex = new THREE.CanvasTexture(canvas);
  const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false });
  const sprite = new THREE.Sprite(mat);
  sprite.scale.set(1.42, 0.32, 1);
  sprite.visible = false;
  return { sprite, canvas };
}

function updateBubbleCanvas(
  sprite: THREE.Sprite,
  canvas: HTMLCanvasElement,
  text: string,
  accentHex: string,
): void {
  if (!text) {
    sprite.visible = false;
    return;
  }
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = 'rgba(15, 23, 42, 0.88)';
    ctx.beginPath();
    ctx.roundRect(8, 8, 304, 46, 16);
    ctx.fill();
    ctx.strokeStyle = accentHex;
    ctx.lineWidth = 2.5;
    ctx.stroke();
    ctx.fillStyle = '#f8fafc';
    ctx.font = '600 19px sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, 160, 32, 288);
  }
  const mat = sprite.material as THREE.SpriteMaterial;
  if (mat.map) mat.map.needsUpdate = true;
  sprite.visible = true;
}

function lerpAngle(current: number, target: number, alpha: number): number {
  let diff = target - current;
  while (diff > Math.PI) diff -= Math.PI * 2;
  while (diff < -Math.PI) diff += Math.PI * 2;
  return current + diff * alpha;
}

function buildResidentMesh(r: ResidentSummary): ResidentRig {
  const scale = r.role === 'child' ? 0.92 : 1.22;
  const style = r.avatar_style ?? 'neutral';
  const colorHex =
    r.avatar_color ||
    (r.role === 'owner' ? '#f59e0b' : r.role === 'child' ? '#34d399' : '#38bdf8');
  const outfitColor = new THREE.Color(colorHex);
  const pantsColor = style === 'female' ? outfitColor.clone().multiplyScalar(0.82) : new THREE.Color('#1e293b');
  const hairColor = style === 'female' ? new THREE.Color('#3b2314') : new THREE.Color('#1f2937');
  const skinColor = new THREE.Color('#fde0c2');

  const root = new THREE.Group();
  root.scale.setScalar(scale);

  const hit: RaycastHit = {
    type: 'resident',
    id: r.id,
    label: r.display_name,
    subtitle: `${r.relationship_label || r.role} · ${style}`,
  };
  root.userData.hit = hit;

  const bodyGroup = new THREE.Group();
  root.add(bodyGroup);

  // Generous invisible click hitbox so user avatars are easy to click & follow from any zoom level
  const clickProxy = new THREE.Mesh(
    new THREE.CylinderGeometry(0.55, 0.55, 1.95, 8),
    new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false }),
  );
  clickProxy.position.y = 0.98;
  clickProxy.userData.hit = hit;
  clickProxy.userData.noShadowCast = true;
  root.add(clickProxy);

  const outfitMat = new THREE.MeshStandardMaterial({
    color: outfitColor,
    roughness: 0.56,
    metalness: 0.14,
  });
  const pantsMat = new THREE.MeshStandardMaterial({
    color: pantsColor,
    roughness: 0.68,
    metalness: 0.08,
  });
  const skinMat = new THREE.MeshStandardMaterial({
    color: skinColor,
    roughness: 0.72,
    metalness: 0.04,
  });
  const hairMat = new THREE.MeshStandardMaterial({
    color: hairColor,
    roughness: 0.64,
    metalness: 0.06,
  });
  const eyeDarkMat = new THREE.MeshStandardMaterial({
    color: 0x111827,
    roughness: 0.35,
    metalness: 0.1,
  });

  // Legs
  const leftLeg = new THREE.Group();
  leftLeg.position.set(-0.11, 0.42, 0);
  const lLegMesh = new THREE.Mesh(new THREE.CylinderGeometry(0.065, 0.055, 0.42, 10), pantsMat);
  lLegMesh.position.y = -0.21;
  lLegMesh.userData.noShadowCast = true;
  lLegMesh.userData.hit = hit;
  leftLeg.add(lLegMesh);
  bodyGroup.add(leftLeg);

  const rightLeg = new THREE.Group();
  rightLeg.position.set(0.11, 0.42, 0);
  const rLegMesh = new THREE.Mesh(new THREE.CylinderGeometry(0.065, 0.055, 0.42, 10), pantsMat);
  rLegMesh.position.y = -0.21;
  rLegMesh.userData.noShadowCast = true;
  rLegMesh.userData.hit = hit;
  rightLeg.add(rLegMesh);
  bodyGroup.add(rightLeg);

  // Distinct Torso Silhouette for male / female / neutral
  if (style === 'female') {
    // Tapered dress / flared tunic silhouette
    const skirt = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.30, 0.46, 14), outfitMat);
    skirt.position.y = 0.56;
    skirt.userData.noShadowCast = true;
    skirt.userData.hit = hit;
    bodyGroup.add(skirt);

    const bodice = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.15, 0.32, 14), outfitMat);
    bodice.position.y = 0.90;
    bodice.userData.noShadowCast = true;
    bodice.userData.hit = hit;
    bodyGroup.add(bodice);
  } else if (style === 'male') {
    // Structured broader shoulders + jacket torso
    const torso = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.58, 0.25), outfitMat);
    torso.position.y = 0.72;
    torso.userData.noShadowCast = true;
    torso.userData.hit = hit;
    bodyGroup.add(torso);

    // Subtle collar accent
    const collar = new THREE.Mesh(
      new THREE.BoxGeometry(0.22, 0.09, 0.26),
      new THREE.MeshStandardMaterial({ color: '#e2e8f0', roughness: 0.58, metalness: 0.06 }),
    );
    collar.position.y = 0.98;
    collar.userData.noShadowCast = true;
    bodyGroup.add(collar);
  } else {
    // Modern casual hoodie / neutral tunic
    const torso = new THREE.Mesh(new THREE.CylinderGeometry(0.21, 0.24, 0.60, 14), outfitMat);
    torso.position.y = 0.72;
    torso.userData.noShadowCast = true;
    torso.userData.hit = hit;
    bodyGroup.add(torso);
  }

  // Arms
  const armOffset = style === 'male' ? 0.29 : 0.24;
  const leftArm = new THREE.Group();
  leftArm.position.set(-armOffset, 0.96, 0);
  const lArmMesh = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.048, 0.44, 8), outfitMat);
  lArmMesh.position.y = -0.20;
  lArmMesh.userData.noShadowCast = true;
  leftArm.add(lArmMesh);
  bodyGroup.add(leftArm);

  const rightArm = new THREE.Group();
  rightArm.position.set(armOffset, 0.96, 0);
  const rArmMesh = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.048, 0.44, 8), outfitMat);
  rArmMesh.position.y = -0.20;
  rArmMesh.userData.noShadowCast = true;
  rightArm.add(rArmMesh);
  bodyGroup.add(rightArm);

  // Head + Subtle Eyes + Hair style
  const head = new THREE.Mesh(new THREE.SphereGeometry(0.22, 16, 16), skinMat);
  head.position.y = 1.24;
  head.userData.noShadowCast = true;
  head.userData.hit = hit;
  bodyGroup.add(head);

  const eyeGeo = new THREE.SphereGeometry(0.026, 8, 6);
  const leftEye = new THREE.Mesh(eyeGeo, eyeDarkMat);
  leftEye.position.set(-0.072, 1.26, 0.195);
  leftEye.userData.noShadowCast = true;
  const rightEye = new THREE.Mesh(eyeGeo, eyeDarkMat);
  rightEye.position.set(0.072, 1.26, 0.195);
  rightEye.userData.noShadowCast = true;
  bodyGroup.add(leftEye, rightEye);

  if (style === 'female') {
    const hairTop = new THREE.Mesh(
      new THREE.SphereGeometry(0.235, 14, 12, 0, Math.PI * 2, 0, Math.PI * 0.62),
      hairMat,
    );
    hairTop.position.y = 1.27;
    bodyGroup.add(hairTop);

    // Back long hair / ponytail silhouette
    const ponytail = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.11, 0.34, 10), hairMat);
    ponytail.position.set(0, 1.14, -0.20);
    ponytail.rotation.x = 0.25;
    bodyGroup.add(ponytail);
  } else if (style === 'male') {
    const shortHair = new THREE.Mesh(
      new THREE.SphereGeometry(0.23, 14, 10, 0, Math.PI * 2, 0, Math.PI * 0.48),
      hairMat,
    );
    shortHair.position.y = 1.28;
    bodyGroup.add(shortHair);
  } else {
    const capHair = new THREE.Mesh(
      new THREE.SphereGeometry(0.23, 14, 10, 0, Math.PI * 2, 0, Math.PI * 0.54),
      hairMat,
    );
    capHair.position.y = 1.27;
    bodyGroup.add(capHair);
  }

  // Soft ground contact shadow disc beneath feet
  const shadowMat = new THREE.MeshBasicMaterial({
    map: getRadialGlowTexture('rgba(0, 0, 0, 0.48)'),
    transparent: true,
    opacity: 0.8,
    depthWrite: false,
  });
  const shadow = new THREE.Mesh(new THREE.PlaneGeometry(0.84, 0.84), shadowMat);
  shadow.rotation.x = -Math.PI / 2;
  shadow.position.y = 0.028;
  shadow.userData.noShadowCast = true;
  root.add(shadow);

  // Subtle ground identity ring
  const ringMat = new THREE.MeshBasicMaterial({
    color: outfitColor,
    transparent: true,
    opacity: 0.22,
    depthWrite: false,
    side: THREE.DoubleSide,
  });
  const ring = new THREE.Mesh(new THREE.RingGeometry(0.32, 0.38, 24), ringMat);
  ring.rotation.x = -Math.PI / 2;
  ring.position.y = 0.042;
  ring.userData.noShadowCast = true;
  root.add(ring);

  // Nameplate + Activity bubble
  const plate = makeNameplateSprite(r.display_name, colorHex);
  plate.position.y = 1.78;
  plate.userData.noShadowCast = true;
  root.add(plate);

  const { sprite: bubbleSprite, canvas: bubbleCanvas } = createBubbleSprite();
  bubbleSprite.position.y = 2.24;
  bubbleSprite.userData.noShadowCast = true;
  root.add(bubbleSprite);

  return {
    root,
    bodyGroup,
    leftArm,
    rightArm,
    leftLeg,
    rightLeg,
    bubbleSprite,
    bubbleCanvas,
    lastBubble: '',
  };
}

export class ResidentsProp implements VillageProp {
  readonly id = 'residents';
  private root = new THREE.Group();
  private townshipGroup = new THREE.Group();
  private apartmentGroup = new THREE.Group();
  private marketGroup = new THREE.Group();
  private residentsGroup = new THREE.Group();
  private states = new Map<string, ResidentState>();
  private lastGreetedByAgent = new Map<string, number>();
  private pcMonitorMats: THREE.MeshStandardMaterial[] = [];
  private roomLampMats: THREE.MeshStandardMaterial[] = [];
  private lastSignature = '';
  private currentPhase: TimeOfDayPhase = 'day';
  private currentHour = 12;

  mount(ctx: PropMountContext): void {
    this.root.name = 'cyber-city-family-and-residents';
    this.currentPhase = ctx.phase;
    this.currentHour = ctx.hour;
    this.buildHomevaleTownship();
    this.buildFamilyApartment();
    this.buildVeggieMarket();
    this.root.add(this.townshipGroup);
    this.root.add(this.apartmentGroup);
    this.root.add(this.marketGroup);
    this.root.add(this.residentsGroup);
    ctx.root.add(this.root);
  }

  private buildHomevaleTownship(): void {
    const g = this.townshipGroup;
    g.name = 'homevale-family-city';
    const hit: RaycastHit = {
      type: 'district',
      id: 'homevale',
      label: 'HOMEVALE · FAMILY CITY',
      subtitle: 'Owner & Family Residential Township across the East River',
    };

    // Residential neighborhood plaza & walkway pad (cleanly east of x=98 road, between Main Blvd & South Park Lane)
    const pad = new THREE.Mesh(
      new THREE.BoxGeometry(26.0, 0.08, 5.5),
      new THREE.MeshStandardMaterial({ color: '#64748b', roughness: 0.86, metalness: 0.04 }),
    );
    pad.position.set(115.0, 0.02, 4.65);
    pad.receiveShadow = true;
    pad.userData.hit = hit;
    g.add(pad);

    // Entrance archway sign facing East-Bank Avenue (x = 98)
    const postMat = new THREE.MeshStandardMaterial({ color: '#334155', roughness: 0.5 });
    for (const pz of [2.1, 4.1]) {
      const post = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.09, 3.2, 8), postMat);
      post.position.set(102.2, 1.6, pz);
      g.add(post);
    }
    const archTex = drawSignTexture('HOMEVALE · FAMILY CITY', '#0f172a', '#f59e0b', '#fef3c7');
    const archSign = createDoubleSidedSign(3.4, 0.68, archTex);
    archSign.position.set(102.2, 3.25, 3.1);
    archSign.rotation.y = -Math.PI / 2;
    g.add(archSign);

    // Homevale Neighborhood Café & Dining Patio (east of Family Residence)
    const cafeWood = new THREE.MeshStandardMaterial({ color: '#7c2d12', roughness: 0.78 });
    const cafeAwning = new THREE.MeshStandardMaterial({ color: '#d97706', roughness: 0.88, metalness: 0.02 });
    const cafeBody = new THREE.Mesh(new THREE.BoxGeometry(3.8, 2.2, 2.8), new THREE.MeshStandardMaterial({ color: '#fef3c7', roughness: 0.82 }));
    cafeBody.position.set(HOMEVALE_CAFE_POS.x, 1.1, HOMEVALE_CAFE_POS.z);
    cafeBody.castShadow = true;
    g.add(cafeBody);
    const cafeRoof = new THREE.Mesh(new THREE.BoxGeometry(4.1, 0.16, 3.1), cafeAwning);
    cafeRoof.position.set(HOMEVALE_CAFE_POS.x, 2.28, HOMEVALE_CAFE_POS.z);
    g.add(cafeRoof);
    // Front fascia-mounted café sign (physically anchored above awning edge, not floating on roof)
    const cafeSign = createDoubleSidedSign(2.4, 0.46, drawSignTexture('HOMEVALE CAFE', '#451a03', '#fbbf24', '#fef3c7'));
    cafeSign.position.set(HOMEVALE_CAFE_POS.x, 2.28, HOMEVALE_CAFE_POS.z + 1.59);
    g.add(cafeSign);
    for (const bx of [-0.85, 0.85]) {
      const br = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.12, 0.14), postMat);
      br.position.set(HOMEVALE_CAFE_POS.x + bx, 2.28, HOMEVALE_CAFE_POS.z + 1.52);
      g.add(br);
    }

    // Mini Park Bench & Garden Tree
    const bench = new THREE.Mesh(new THREE.BoxGeometry(1.6, 0.12, 0.45), cafeWood);
    bench.position.set(HOMEVALE_PARK_POS.x, 0.42, HOMEVALE_PARK_POS.z);
    g.add(bench);
  }

  private buildFamilyApartment(): void {
    const g = this.apartmentGroup;
    g.name = 'family-residence-apartment';
    g.position.set(FAMILY_APARTMENT_POS.x, 0, FAMILY_APARTMENT_POS.z);

    const hit: RaycastHit = {
      type: 'family_apartment',
      id: 'family-apartment',
      label: 'Family Residence',
      subtitle: 'Living/Dining, Home Office PC Room & Family Bedrooms',
    };
    g.userData.hit = hit;

    const wallMat = new THREE.MeshStandardMaterial({ color: '#e2e8f0', roughness: 0.82 });
    const trimMat = new THREE.MeshStandardMaterial({ color: '#334155', roughness: 0.86, metalness: 0.05 });
    const floorMat = new THREE.MeshStandardMaterial({ color: '#c49a6c', roughness: 0.7 });
    const glassMat = new THREE.MeshStandardMaterial({
      color: '#bae6fd',
      transparent: true,
      opacity: 0.22,
      depthWrite: false,
      roughness: 0.15,
      metalness: 0.2,
    });
    const woodMat = new THREE.MeshStandardMaterial({ color: '#78350f', roughness: 0.65 });

    // Ground slab & upper floor slab (6.8 wide x 4.4 deep)
    const groundSlab = new THREE.Mesh(new THREE.BoxGeometry(6.8, 0.16, 4.4), floorMat);
    groundSlab.position.y = 0.08;
    groundSlab.receiveShadow = true;
    groundSlab.userData.hit = hit;
    g.add(groundSlab);

    const upperSlab = new THREE.Mesh(new THREE.BoxGeometry(6.9, 0.16, 4.5), floorMat);
    upperSlab.position.y = 2.34;
    upperSlab.castShadow = true;
    upperSlab.receiveShadow = true;
    g.add(upperSlab);

    const roof = new THREE.Mesh(new THREE.BoxGeometry(7.1, 0.22, 4.7), trimMat);
    roof.position.y = 4.65;
    roof.castShadow = true;
    g.add(roof);

    // Open-view glass cutaway back & front walls (visible from BOTH South default camera & North!)
    const southGlass = new THREE.Mesh(new THREE.BoxGeometry(6.6, 4.3, 0.05), glassMat);
    southGlass.position.set(0, 2.32, 2.12);
    g.add(southGlass);

    // Subtle glass front panels (leaving front center doorway open)
    for (const gx of [-2.25, 2.25]) {
      const gfGlass = new THREE.Mesh(new THREE.BoxGeometry(2.1, 2.1, 0.05), glassMat);
      gfGlass.position.set(gx, 1.2, -2.15);
      g.add(gfGlass);
    }
    const upperGlass = new THREE.Mesh(new THREE.BoxGeometry(6.6, 2.1, 0.05), glassMat);
    upperGlass.position.set(0, 3.5, -2.15);
    g.add(upperGlass);

    // Corner structural pillars (sleek modern glass apartment look)
    for (const px of [-3.32, 3.32]) {
      for (const pz of [-2.12, 2.12]) {
        const pillar = new THREE.Mesh(new THREE.BoxGeometry(0.22, 4.5, 0.22), trimMat);
        pillar.position.set(px, 2.32, pz);
        pillar.castShadow = true;
        g.add(pillar);
      }
    }

    // Ground floor room divider (Living/Dining left vs Home Office right)
    const gfDivider = new THREE.Mesh(new THREE.BoxGeometry(0.14, 2.15, 3.4), wallMat);
    gfDivider.position.set(0.35, 1.2, 0.3);
    g.add(gfDivider);

    // Upper floor bedroom dividers (3 rooms: Master, Family, Kids)
    for (const rx of [-1.05, 1.05]) {
      const bedDiv = new THREE.Mesh(new THREE.BoxGeometry(0.12, 2.15, 3.6), wallMat);
      bedDiv.position.set(rx, 3.5, 0.25);
      g.add(bedDiv);
    }

    // Balcony railing on upper floor
    const rail = new THREE.Mesh(new THREE.BoxGeometry(6.8, 0.35, 0.06), trimMat);
    rail.position.set(0, 2.6, -2.28);
    g.add(rail);

    // Physical East-Side Staircase connecting Ground Floor (y=0.08) <-> Second Floor (y=2.42)
    for (let step = 0; step < 8; step++) {
      const t = step / 7;
      const tread = new THREE.Mesh(new THREE.BoxGeometry(0.75, 0.09, 0.42), woodMat);
      tread.position.set(3.65, 0.22 + t * 2.15, -1.6 + t * 2.75);
      tread.castShadow = true;
      g.add(tread);
    }

    // --- Ground Floor Left: Dining Table + Chairs + Sofa ---
    const diningTable = new THREE.Mesh(new THREE.BoxGeometry(1.15, 0.08, 0.85), woodMat);
    diningTable.position.set(-1.65, 0.62, -0.55);
    g.add(diningTable);
    const tableLeg = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.12, 0.56, 8), woodMat);
    tableLeg.position.set(-1.65, 0.32, -0.55);
    g.add(tableLeg);

    const sofaMat = new THREE.MeshStandardMaterial({ color: '#0ea5e9', roughness: 0.7 });
    const sofa = new THREE.Mesh(new THREE.BoxGeometry(1.7, 0.42, 0.65), sofaMat);
    sofa.position.set(-1.65, 0.34, 1.35);
    g.add(sofa);
    const sofaBack = new THREE.Mesh(new THREE.BoxGeometry(1.7, 0.42, 0.16), sofaMat);
    sofaBack.position.set(-1.65, 0.62, 1.62);
    g.add(sofaBack);

    // --- Ground Floor Right: Home Office Room with 2 PC Desks & Chairs ---
    const deskMat = new THREE.MeshStandardMaterial({ color: '#475569', roughness: 0.45 });
    const chairMat = new THREE.MeshStandardMaterial({ color: '#1e293b', roughness: 0.6 });
    this.pcMonitorMats = [];
    for (const dx of [1.35, 2.35]) {
      const desk = new THREE.Mesh(new THREE.BoxGeometry(0.85, 0.07, 0.55), deskMat);
      desk.position.set(dx, 0.64, 0.05);
      g.add(desk);
      for (const lx of [-0.36, 0.36]) {
        const leg = new THREE.Mesh(new THREE.BoxGeometry(0.05, 0.56, 0.45), trimMat);
        leg.position.set(dx + lx, 0.34, 0.05);
        g.add(leg);
      }
      // Glowing PC monitor
      const screenMat = new THREE.MeshStandardMaterial({
        color: '#0f172a',
        emissive: '#38bdf8',
        emissiveIntensity: 0.35,
        roughness: 0.2,
      });
      this.pcMonitorMats.push(screenMat);
      const monitor = new THREE.Mesh(new THREE.BoxGeometry(0.54, 0.32, 0.04), screenMat);
      monitor.position.set(dx, 0.90, 0.15);
      g.add(monitor);

      // Office chair
      const chairSeat = new THREE.Mesh(new THREE.BoxGeometry(0.38, 0.06, 0.38), chairMat);
      chairSeat.position.set(dx, 0.42, -0.55);
      g.add(chairSeat);
      const chairBack = new THREE.Mesh(new THREE.BoxGeometry(0.38, 0.42, 0.06), chairMat);
      chairBack.position.set(dx, 0.64, -0.72);
      g.add(chairBack);
    }

    // --- Second Floor: 3 Family Bedrooms (Beds with Headboards, Pillows + Warm Lamps) ---
    const bedColors = ['#6366f1', '#ec4899', '#10b981'];
    const pillowMat = new THREE.MeshStandardMaterial({ color: '#f8fafc', roughness: 0.85 });
    const headboardMat = new THREE.MeshStandardMaterial({ color: '#451a03', roughness: 0.68 });
    this.roomLampMats = [];
    [-2.05, 0, 2.05].forEach((bx, idx) => {
      const bedBase = new THREE.Mesh(new THREE.BoxGeometry(1.1, 0.26, 1.55), woodMat);
      bedBase.position.set(bx, 2.55, 0.75);
      const headboard = new THREE.Mesh(new THREE.BoxGeometry(1.14, 0.55, 0.1), headboardMat);
      headboard.position.set(bx, 2.86, 0.02);
      const pillow = new THREE.Mesh(new THREE.BoxGeometry(0.76, 0.14, 0.34), pillowMat);
      pillow.position.set(bx, 2.75, 0.26);
      const blanket = new THREE.Mesh(
        new THREE.BoxGeometry(1.04, 0.12, 1.05),
        new THREE.MeshStandardMaterial({ color: bedColors[idx], roughness: 0.7 }),
      );
      blanket.position.set(bx, 2.72, 0.98);
      g.add(bedBase, headboard, pillow, blanket);

      const lampMat = new THREE.MeshStandardMaterial({
        color: '#fef08a',
        emissive: '#f59e0b',
        emissiveIntensity: 0.3,
      });
      this.roomLampMats.push(lampMat);
      const lamp = new THREE.Mesh(new THREE.SphereGeometry(0.11, 10, 10), lampMat);
      lamp.position.set(bx + 0.65, 2.95, 1.25);
      g.add(lamp);
    });

    // Front fascia-mounted residence plaque bolted directly onto the roofline beam (not floating above roof)
    const signTex = drawSignTexture('FAMILY RESIDENCE', '#0f172a', '#38bdf8', '#f8fafc');
    const sign = createDoubleSidedSign(3.4, 0.54, signTex);
    sign.position.set(0, 4.65, 2.40);
    g.add(sign);
    for (const bx of [-1.25, 1.25]) {
      const bracket = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.16, 0.16), trimMat);
      bracket.position.set(bx, 4.65, 2.32);
      g.add(bracket);
    }
  }

  private buildVeggieMarket(): void {
    const g = this.marketGroup;
    g.name = 'fresh-veggie-market';
    g.position.set(VEGGIE_MARKET_POS.x, 0, VEGGIE_MARKET_POS.z);

    const hit: RaycastHit = {
      type: 'veggie_market',
      id: 'veggie-market',
      label: 'Fresh Veggie Market',
      subtitle: 'Neighborhood vegetables, fruits & groceries',
    };
    g.userData.hit = hit;

    const woodMat = new THREE.MeshStandardMaterial({ color: '#92400e', roughness: 0.82 });
    const awningGreen = new THREE.MeshStandardMaterial({ color: '#16a34a', roughness: 0.88, metalness: 0.02 });
    const awningCream = new THREE.MeshStandardMaterial({ color: '#fef9c3', roughness: 0.88, metalness: 0.02 });

    // Market counter & posts
    const counter = new THREE.Mesh(new THREE.BoxGeometry(3.2, 0.82, 1.3), woodMat);
    counter.position.y = 0.41;
    counter.castShadow = true;
    counter.userData.hit = hit;
    g.add(counter);

    for (const px of [-1.48, 1.48]) {
      const post = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.06, 2.2, 8), woodMat);
      post.position.set(px, 1.1, 0.5);
      g.add(post);
    }

    // Striped awning roof
    for (let i = 0; i < 6; i++) {
      const stripe = new THREE.Mesh(
        new THREE.BoxGeometry(0.56, 0.08, 1.75),
        i % 2 === 0 ? awningGreen : awningCream,
      );
      stripe.position.set(-1.4 + i * 0.56, 2.15, 0.0);
      stripe.rotation.x = -0.18;
      g.add(stripe);
    }

    // 4 Colorful vegetable & fruit crates (tomatoes, carrots, leafy greens, citrus)
    const crateColors = ['#ef4444', '#f97316', '#22c55e', '#eab308'];
    crateColors.forEach((col, i) => {
      const cx = -1.05 + i * 0.7;
      const crate = new THREE.Mesh(new THREE.BoxGeometry(0.56, 0.22, 0.56), woodMat);
      crate.position.set(cx, 0.90, -0.18);
      g.add(crate);

      const produceMat = new THREE.MeshStandardMaterial({ color: col, roughness: 0.45 });
      for (let j = 0; j < 4; j++) {
        const veg = new THREE.Mesh(new THREE.SphereGeometry(0.11, 8, 8), produceMat);
        veg.position.set(cx + (j % 2 === 0 ? -0.11 : 0.11), 1.04, -0.18 + (j < 2 ? -0.11 : 0.11));
        g.add(veg);
      }
    });

    // Awning fascia-mounted market sign anchored across the front posts (not floating above awning)
    const signTex = drawSignTexture('FRESH VEGGIES', '#14532d', '#4ade80', '#f0fdf4');
    const sign = createDoubleSidedSign(2.4, 0.42, signTex);
    sign.position.set(0, 2.04, 0.88);
    g.add(sign);
    for (const bx of [-0.95, 0.95]) {
      const br = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.14, 0.24), woodMat);
      br.position.set(bx, 2.04, 0.76);
      g.add(br);
    }
  }

  onEnvironment(phase: TimeOfDayPhase, hour: number): void {
    const prevPhase = this.currentPhase;
    this.currentPhase = phase;
    this.currentHour = hour;
    // Evening (dusk) has warm, bright family home lighting; at night, house lights turn off while residents sleep.
    const lampIntensity = phase === 'dusk' ? 1.65 : phase === 'night' ? 0.06 : 0.22;
    for (const lamp of this.roomLampMats) {
      lamp.emissiveIntensity = lampIntensity;
    }
    if (prevPhase !== phase) {
      for (const st of this.states.values()) {
        if (st.activity === 'chatting_pc') continue;
        if (phase === 'night' && st.activity !== 'sleeping_room') {
          const room = APARTMENT_ROOMS[st.roomIndex];
          this.setDestination(
            st,
            room.pos,
            room.facingAngle,
            'sleeping_room',
            `Sleeping · ${room.name}`,
            true,
            24,
          );
        } else if (prevPhase === 'night' && st.activity === 'sleeping_room') {
          st.stayRemainingSec = Math.min(st.stayRemainingSec, 1.5);
        }
      }
    }
  }

  onSnapshot(snapshot: VillageWorldSnapshot): void {
    const residents = snapshot.residents ?? [];
    const sig = residents
      .map(
        (r) =>
          `${r.id}:${r.display_name}:${r.role}:${r.avatar_color ?? ''}:${r.avatar_style ?? 'neutral'}:${r.relationship_label ?? ''}`,
      )
      .join('|');
    if (sig !== this.lastSignature) {
      this.lastSignature = sig;
      const sameRoster =
        residents.length === this.states.size && residents.every((r) => this.states.has(r.id));
      if (sameRoster) {
        for (const r of residents) {
          const st = this.states.get(r.id);
          if (!st) continue;
          const visualChanged =
            st.summary.avatar_color !== r.avatar_color ||
            st.summary.avatar_style !== r.avatar_style ||
            st.summary.role !== r.role ||
            st.summary.display_name !== r.display_name;
          st.summary = r;
          if (visualChanged) {
            // Rebuild only this resident's rig in place, preserving live position & activity
            const prevPos = { ...st.pos };
            const prevYaw = st.facingAngle;
            disposeObjectTree(st.rig.root);
            this.residentsGroup.remove(st.rig.root);
            const nextRig = buildResidentMesh(r);
            nextRig.root.position.set(prevPos.x, prevPos.y, prevPos.z);
            nextRig.root.rotation.y = prevYaw;
            this.residentsGroup.add(nextRig.root);
            st.rig = nextRig;
          }
        }
      } else {
        this.rebuildResidents(residents);
      }
    }
  }

  private rebuildResidents(residents: ResidentSummary[]): void {
    for (const st of this.states.values()) {
      disposeObjectTree(st.rig.root);
      this.residentsGroup.remove(st.rig.root);
    }
    this.states.clear();

    residents.forEach((r, idx) => {
      const rig = buildResidentMesh(r);
      const spreadX = (idx - (residents.length - 1) / 2) * 1.4;
      const pos: Vec3Tuple = {
        x: FAMILY_APARTMENT_DOOR.x + spreadX,
        y: 0,
        z: FAMILY_APARTMENT_DOOR.z - 0.6,
      };
      rig.root.position.set(pos.x, pos.y, pos.z);
      rig.root.rotation.y = 0;
      this.residentsGroup.add(rig.root);

      const st: ResidentState = {
        summary: r,
        rig,
        pos,
        facingAngle: 0,
        waypoints: [],
        activity: 'strolling_together',
        activityLabel: 'At Homevale',
        targetPos: pos,
        targetFacing: 0,
        sitAtTarget: false,
        stayRemainingSec: 1.2 + idx * 0.8,
        roomIndex: idx % APARTMENT_ROOMS.length,
        pcDeskIndex: idx % APARTMENT_PC_SEATS.length,
        phaseOffset: idx * 1.3,
        lastSoulIntentTs: 0,
      };
      this.states.set(r.id, st);
    });
  }

  private setDestination(
    st: ResidentState,
    dest: Vec3Tuple,
    facingAngle: number,
    activity: ResidentActivity,
    label: string,
    sit: boolean,
    staySec: number,
  ): void {
    st.activity = activity;
    st.activityLabel = label;
    st.targetPos = dest;
    st.targetFacing = facingAngle;
    st.sitAtTarget = sit;
    st.stayRemainingSec = staySec;

    const fromApt = this.isInsideApartment(st.pos);
    const toApt = this.isInsideApartment(dest);
    const path: Vec3Tuple[] = [];
    const fromUpper = st.pos.y > 1.2;
    const toUpper = dest.y > 1.2;

    if (fromApt && toApt) {
      // Navigate realistically around ground-floor divider wall & 2nd-floor North hallway + East staircase
      if (fromUpper && !toUpper) {
        path.push({ x: st.pos.x, y: APARTMENT_UPPER_Y, z: APARTMENT_UPPER_HALL_Z });
        path.push({ x: APARTMENT_STAIR_TOP.x, y: APARTMENT_UPPER_Y, z: APARTMENT_UPPER_HALL_Z });
        path.push({ ...APARTMENT_STAIR_TOP });
        path.push({ ...APARTMENT_STAIR_BOTTOM });
        path.push({ x: dest.x, y: APARTMENT_FLOOR_Y, z: APARTMENT_FOYER_Z });
      } else if (!fromUpper && toUpper) {
        path.push({ x: st.pos.x, y: APARTMENT_FLOOR_Y, z: APARTMENT_FOYER_Z });
        path.push({ ...APARTMENT_STAIR_BOTTOM });
        path.push({ ...APARTMENT_STAIR_TOP });
        path.push({ x: APARTMENT_STAIR_TOP.x, y: APARTMENT_UPPER_Y, z: APARTMENT_UPPER_HALL_Z });
        path.push({ x: dest.x, y: APARTMENT_UPPER_Y, z: APARTMENT_UPPER_HALL_Z });
      } else if (fromUpper && toUpper) {
        path.push({ x: st.pos.x, y: APARTMENT_UPPER_Y, z: APARTMENT_UPPER_HALL_Z });
        path.push({ x: dest.x, y: APARTMENT_UPPER_Y, z: APARTMENT_UPPER_HALL_Z });
      } else {
        // Walk via front foyer so we never clip through the ground-floor center divider wall
        path.push({ x: st.pos.x, y: APARTMENT_FLOOR_Y, z: APARTMENT_FOYER_Z });
        path.push({ x: dest.x, y: APARTMENT_FLOOR_Y, z: APARTMENT_FOYER_Z });
      }
      path.push({ ...dest });
    } else if (fromApt && !toApt) {
      if (fromUpper) {
        path.push({ x: st.pos.x, y: APARTMENT_UPPER_Y, z: APARTMENT_UPPER_HALL_Z });
        path.push({ x: APARTMENT_STAIR_TOP.x, y: APARTMENT_UPPER_Y, z: APARTMENT_UPPER_HALL_Z });
        path.push({ ...APARTMENT_STAIR_TOP });
        path.push({ ...APARTMENT_STAIR_BOTTOM });
      } else {
        path.push({ x: st.pos.x, y: APARTMENT_FLOOR_Y, z: APARTMENT_FOYER_Z });
      }
      path.push({ ...FAMILY_APARTMENT_DOOR });
      const outLane = FAMILY_APARTMENT_DOOR.z + dest.z < 0 ? NORTH_FOOTPATH_Z : SOUTH_FOOTPATH_Z;
      path.push(...buildRoadRoute(FAMILY_APARTMENT_DOOR, dest, outLane));
    } else if (!fromApt && toApt) {
      const inLane = st.pos.z + FAMILY_APARTMENT_DOOR.z < 0 ? NORTH_FOOTPATH_Z : SOUTH_FOOTPATH_Z;
      path.push(...buildRoadRoute(st.pos, FAMILY_APARTMENT_DOOR, inLane));
      if (toUpper) {
        path.push({ ...APARTMENT_STAIR_BOTTOM });
        path.push({ ...APARTMENT_STAIR_TOP });
        path.push({ x: APARTMENT_STAIR_TOP.x, y: APARTMENT_UPPER_Y, z: APARTMENT_UPPER_HALL_Z });
        path.push({ x: dest.x, y: APARTMENT_UPPER_Y, z: APARTMENT_UPPER_HALL_Z });
      } else {
        path.push({ x: dest.x, y: APARTMENT_FLOOR_Y, z: APARTMENT_FOYER_Z });
      }
      path.push({ ...dest });
    } else {
      const walkLane = st.pos.z + dest.z < 0 ? NORTH_FOOTPATH_Z : SOUTH_FOOTPATH_Z;
      path.push(...buildRoadRoute(st.pos, dest, walkLane));
    }
    st.waypoints = path;
  }

  private isInsideApartment(p: Vec3Tuple): boolean {
    return (
      Math.abs(p.x - FAMILY_APARTMENT_POS.x) <= 4.0 &&
      Math.abs(p.z - FAMILY_APARTMENT_POS.z) <= 2.5
    );
  }

  private pickNextRoutine(st: ResidentState, idx: number, total: number, elapsed: number): void {
    st.activeSoulBubble = undefined;
    const hour = this.currentHour;
    const cycle = Math.floor((elapsed / 18 + idx) % 6);

    // Nighttime: household residents naturally sleep in their assigned apartment bedroom
    if (this.currentPhase === 'night') {
      const room = APARTMENT_ROOMS[st.roomIndex];
      this.setDestination(st, room.pos, room.facingAngle, 'sleeping_room', `Sleeping · ${room.name}`, true, 24);
      return;
    }

    // Meal times (Breakfast 7-9, Lunch 12-14, Dinner 19-21) -> family gathers together!
    if ((hour >= 7 && hour < 9) || (hour >= 12 && hour < 14) || (hour >= 19 && hour < 21)) {
      const mealName = hour < 10 ? 'Family Breakfast' : hour < 15 ? 'Family Lunch' : 'Family Dinner';
      if (cycle % 2 === 0) {
        const seat = APARTMENT_DINING_SEATS[idx % APARTMENT_DINING_SEATS.length];
        this.setDestination(st, seat.pos, seat.facingAngle, 'dining_home', mealName, true, 14);
      } else {
        const offsetX = (idx - (total - 1) / 2) * 0.75;
        this.setDestination(
          st,
          { x: HOMEVALE_CAFE_POS.x + offsetX, y: 0, z: HOMEVALE_CAFE_POS.z - 1.9 },
          0,
          'dining_bistro',
          `${mealName} · Homevale Café`,
          false,
          14,
        );
      }
      return;
    }

    // Daytime daily life routines (shopping veggies, bakery, strolling together, playground, room)
    const pairOffset = (idx - (total - 1) / 2) * 0.7;
    if (st.summary.role === 'child' && cycle === 1) {
      this.setDestination(
        st,
        { x: PLAYGROUND_POS.x + pairOffset * 0.6, y: 0, z: PLAYGROUND_POS.z - 1.8 },
        0,
        'playground',
        'Playing at Park',
        false,
        14,
      );
      return;
    }

    switch (cycle) {
      case 0:
        this.setDestination(
          st,
          { x: VEGGIE_MARKET_POS.x + pairOffset * 0.7, y: 0, z: VEGGIE_MARKET_POS.z - 1.45 },
          0,
          'shopping_veggies',
          'Buying veggies',
          false,
          12,
        );
        break;
      case 1:
        this.setDestination(
          st,
          { x: HOMEVALE_CAFE_POS.x + pairOffset * 0.6, y: 0, z: HOMEVALE_CAFE_POS.z - 1.85 },
          0,
          'shopping_bakery',
          'Coffee & treats · Homevale',
          false,
          12,
        );
        break;
      case 2:
        this.setDestination(
          st,
          { x: HOMEVALE_PARK_POS.x + pairOffset * 0.65, y: 0, z: HOMEVALE_PARK_POS.z - 0.65 },
          this.currentPhase === 'dusk' ? Math.PI : 0,
          'strolling_together',
          'Strolling in Homevale',
          false,
          13,
        );
        break;
      case 3:
        // Occasional family outing across the East River Bridge into Cyber City Downtown
        this.setDestination(
          st,
          {
            x: (idx % 2 === 0 ? BISTRO_POS.x : BAKERY_POS.x) + pairOffset * 0.6,
            y: 0,
            z: idx % 2 === 0 ? BISTRO_POS.z - 1.85 : BAKERY_POS.z - 1.85,
          },
          0,
          'dining_bistro',
          'Downtown outing',
          false,
          14,
        );
        break;
      case 4:
        this.setDestination(
          st,
          {
            x: (this.currentPhase === 'dusk' ? NIGHT_MARKET_POS.x : (idx % 2 === 0 ? BOOKSHOP_POS.x : POOL_POS.x)) + pairOffset * 0.5,
            y: 0,
            z: this.currentPhase === 'dusk' ? NIGHT_MARKET_POS.z + 2.1 : (idx % 2 === 0 ? BOOKSHOP_POS.z - 1.8 : POOL_POS.z - 1.9),
          },
          this.currentPhase === 'dusk' ? Math.PI : 0,
          'strolling_together',
          this.currentPhase === 'dusk' ? 'Night Market stroll' : 'Visiting Cyber City',
          false,
          12,
        );
        break;
      default: {
        const room = APARTMENT_ROOMS[st.roomIndex];
        this.setDestination(st, room.pos, room.facingAngle, 'relaxing_room', `Home · ${room.name}`, true, 12);
        break;
      }
    }
  }

  update(dt: number, elapsed: number, snapshot: VillageWorldSnapshot): void {
    const safeDt = Math.min(Math.max(dt, 0.001), 0.1);
    const chattingUid = snapshot.chattingUserId ?? null;
    const allStates = Array.from(this.states.values());
    const activePcDesks = new Set<number>();

    // Homevale Greeting: when Master Butler (or any agent) visits owner_house, send a resident to greet them!
    if (snapshot.soulIntents && allStates.length > 0) {
      for (const [agentId, intent] of Object.entries(snapshot.soulIntents)) {
        if (intent.target_venue !== 'owner_house') continue;
        const ts = intent.ts ?? 1;
        if (this.lastGreetedByAgent.get(agentId) === ts) continue;
        this.lastGreetedByAgent.set(agentId, ts);
        const host =
          allStates.find((r) => r.summary.role === 'owner' && r.summary.id !== chattingUid) ??
          allStates.find((r) => r.summary.id !== chattingUid) ??
          allStates[0];
        if (host) {
          const visitorLabel = agentId === 'master' ? 'Alberto' : agentId;
          this.setDestination(
            host,
            { x: FAMILY_APARTMENT_POS.x, y: 0, z: FAMILY_APARTMENT_POS.z - 2.4 },
            Math.PI,
            'relaxing_room',
            `Welcome, ${visitorLabel}!`,
            false,
            28,
          );
        }
      }
    }

    allStates.forEach((st, idx) => {
      const isChatting = Boolean(chattingUid && st.summary.id === chattingUid);
      if (isChatting) {
        activePcDesks.add(st.pcDeskIndex);
        if (st.activity !== 'chatting_pc') {
          const desk = APARTMENT_PC_SEATS[st.pcDeskIndex];
          this.setDestination(
            st,
            desk.pos,
            desk.facingAngle,
            'chatting_pc',
            'Chatting with Alberto',
            true,
            999,
          );
        }
      } else if (st.activity === 'chatting_pc') {
        st.waypoints = [];
        st.stayRemainingSec = 0;
        this.pickNextRoutine(st, idx, allStates.length, elapsed);
      }

      // Apply fresh SoulDirector venue directive when resident is not chatting at PC
      const soulIntent = snapshot.soulIntents?.[st.summary.id];
      if (!isChatting && soulIntent && (soulIntent.ts ?? 0) > st.lastSoulIntentTs) {
        st.lastSoulIntentTs = soulIntent.ts ?? Date.now();
        st.activeSoulBubble = soulIntent.bubble?.trim() || undefined;
        const stay = Math.max(12, Math.min(90, Number(soulIntent.stay_sec ?? 35)));
        const pairOffset = (idx - (allStates.length - 1) / 2) * 0.65;
        const venue = soulIntent.target_venue;
        if (venue === 'music_plaza' && this.currentPhase !== 'dusk') {
          // Amphitheater hosts live shows in the evening (dusk) only
        } else if (venue === 'home' || venue === 'owner_house') {
          const room = APARTMENT_ROOMS[st.roomIndex];
          this.setDestination(st, room.pos, room.facingAngle, 'relaxing_room', soulIntent.bubble || `Home · ${room.name}`, true, stay);
        } else {
          const spec = VENUE_DESTINATIONS[venue];
          if (spec) {
            const dest: Vec3Tuple =
              spec.offsetAxis === 'z'
                ? { x: spec.pos.x, y: spec.pos.y, z: spec.pos.z + pairOffset }
                : { x: spec.pos.x + pairOffset, y: spec.pos.y, z: spec.pos.z };
            this.setDestination(
              st,
              dest,
              spec.facingAngle,
              spec.activity,
              soulIntent.bubble || spec.defaultLabel,
              false,
              stay,
            );
          }
        }
      }

      // Move along waypoints
      let moving = false;
      if (st.waypoints.length > 0) {
        const wp = st.waypoints[0];
        const dx = wp.x - st.pos.x;
        const dy = wp.y - st.pos.y;
        const dz = wp.z - st.pos.z;
        const dist = Math.hypot(dx, dy, dz);
        const speed = isChatting ? 3.8 : 2.1;
        // Allow walking through Family Residence front door (where y interpolates 0 -> 0.08 across minZ=2.7)
        const allowApartment =
          this.isInsideApartment(st.pos) ||
          this.isInsideApartment(wp) ||
          this.isInsideApartment(st.targetPos);
        if (dist <= speed * safeDt + 0.005) {
          const leftover = Math.max(0, speed * safeDt - dist);
          st.pos = { ...wp };
          st.waypoints.shift();
          if (st.waypoints.length > 0 && leftover > 1e-4) {
            const nextWp = st.waypoints[0];
            const ndx = nextWp.x - st.pos.x;
            const ndy = nextWp.y - st.pos.y;
            const ndz = nextWp.z - st.pos.z;
            const ndist = Math.hypot(ndx, ndy, ndz);
            if (ndist > leftover && Math.abs(ndy) <= 0.15) {
              const nr = leftover / ndist;
              st.pos = clampOutOfSolids(
                {
                  x: st.pos.x + ndx * nr,
                  y: st.pos.y + ndy * nr,
                  z: st.pos.z + ndz * nr,
                },
                { allowApartment },
              );
            }
          }
        } else {
          const step = (speed * safeDt) / dist;
          const prevX = st.pos.x;
          const prevZ = st.pos.z;
          const next = clampOutOfSolids(
            {
              x: st.pos.x + dx * step,
              y: st.pos.y + dy * step,
              z: st.pos.z + dz * step,
            },
            { allowApartment },
          );
          const moved = Math.hypot(next.x - prevX, next.z - prevZ);
          // Track net displacement across frames (catches crowd/doorway/separation deadlocks too)
          if (
            st.progressAnchorX === undefined ||
            st.progressAnchorZ === undefined ||
            Math.hypot(st.pos.x - st.progressAnchorX, st.pos.z - st.progressAnchorZ) >= 0.35
          ) {
            st.progressAnchorX = st.pos.x;
            st.progressAnchorZ = st.pos.z;
            st.progressStallSec = 0;
          } else if (dist > 0.3 && st.pos.y <= 0.5) {
            st.progressStallSec = (st.progressStallSec ?? 0) + safeDt;
          }
          const netStalled = (st.progressStallSec ?? 0) > 2.2 && dist > 0.3 && st.pos.y <= 0.5;
          if (netStalled || (moved < speed * safeDt * 0.15 && dist > 0.25 && st.pos.y <= 0.5)) {
            if (netStalled) {
              st.progressStallSec = 0;
              st.stuckSec = 1.1;
            }
            // Slide tangentially around wall corner; flip sign if corner-blocked; escalate if stuck > 1.0s
            const sign = st.slideSign ?? 1;
            const slide = clampOutOfSolids(
              {
                x: prevX + sign * (-dz / dist) * speed * safeDt,
                y: next.y,
                z: prevZ + sign * (dx / dist) * speed * safeDt,
              },
              { allowApartment },
            );
            const slid = Math.hypot(slide.x - prevX, slide.z - prevZ);
            if (slid < speed * safeDt * 0.15) {
              st.slideSign = -sign;
              st.stuckSec = (st.stuckSec ?? 0) + safeDt;
            } else {
              st.pos = slide;
              st.stuckSec = (st.stuckSec ?? 0) + safeDt * 0.65;
            }
            if ((st.stuckSec ?? 0) > 1.0) {
              st.stuckSec = 0;
              st.progressStallSec = 0;
              st.progressAnchorX = st.pos.x;
              st.progressAnchorZ = st.pos.z;
              st.rerouteAttempts = (st.rerouteAttempts ?? 0) + 1;
              const goal = st.waypoints[st.waypoints.length - 1];
              if (goal && st.rerouteAttempts <= 2) {
                const nudge = clampOutOfSolids(
                  {
                    x: prevX - (dx / dist) * 0.6 + sign * (-dz / dist) * 0.45,
                    y: next.y,
                    z: prevZ - (dz / dist) * 0.6 + sign * (dx / dist) * 0.45,
                  },
                  { allowApartment },
                );
                st.slideSign = -sign;
                st.pos = nudge;
                if (this.isInsideApartment(goal) || this.isInsideApartment(st.pos)) {
                  this.setDestination(
                    st,
                    st.targetPos,
                    st.targetFacing,
                    st.activity,
                    st.activityLabel,
                    st.sitAtTarget,
                    st.stayRemainingSec,
                  );
                } else {
                  const walkLane = st.pos.z + goal.z < 0 ? NORTH_FOOTPATH_Z : SOUTH_FOOTPATH_Z;
                  const rerouted = buildRoadRoute(st.pos, goal, walkLane);
                  st.waypoints = rerouted.length > 0 ? rerouted : [];
                }
              } else {
                // Escalation: snap cleanly to destination if indoor/chatting, or pick a fresh venue immediately
                st.rerouteAttempts = 0;
                st.waypoints = [];
                if (isChatting || this.isInsideApartment(st.targetPos)) {
                  st.pos = { ...st.targetPos };
                } else {
                  st.stayRemainingSec = 0.2;
                }
              }
            }
          } else {
            st.pos = next;
            st.stuckSec = Math.max(0, (st.stuckSec ?? 0) - safeDt * 2.0);
            if (st.stuckSec === 0) st.rerouteAttempts = 0;
          }
          const yawBlend = 1 - Math.exp(-10 * safeDt);
          if (Math.hypot(dx, dz) > 0.05) {
            st.facingAngle = lerpAngle(st.facingAngle, Math.atan2(dx, dz), yawBlend);
          }
          moving = true;
        }
      } else {
        const yawBlend = 1 - Math.exp(-10 * safeDt);
        st.facingAngle = lerpAngle(st.facingAngle, st.targetFacing, yawBlend);
        if (!isChatting) {
          st.stayRemainingSec -= safeDt;
          if (st.stayRemainingSec <= 0) {
            this.pickNextRoutine(st, idx, allStates.length, elapsed);
          }
        }
      }

      // Apply transform & smooth pose animation
      const sleeping = !moving && st.activity === 'sleeping_room';
      const seated = !moving && !sleeping && st.sitAtTarget;
      const poseBlend = 1 - Math.exp(-12 * safeDt);
      st.rig.root.position.set(st.pos.x, st.pos.y, st.pos.z);
      st.rig.root.rotation.y = st.facingAngle;

      let targetBodyY = 0;
      let targetBodyZ = 0;
      let targetBodyRotX = 0;
      let targetLeftLegX = 0;
      let targetRightLegX = 0;
      let targetLeftArmX = 0;
      let targetRightArmX = 0;

      if (moving) {
        const swing = Math.sin(elapsed * 8.5 + st.phaseOffset) * 0.55;
        targetBodyY = Math.abs(Math.sin(elapsed * 8.5 + st.phaseOffset)) * 0.04;
        targetBodyRotX = 0.04;
        targetLeftLegX = swing;
        targetRightLegX = -swing;
        targetLeftArmX = -swing * 0.7;
        targetRightArmX = swing * 0.7;
      } else if (sleeping) {
        // Lie horizontally on the bedroom mattress instead of sitting upright in bed
        targetBodyY = 0.36;
        targetBodyZ = -0.22;
        targetBodyRotX = -Math.PI / 2;
        targetLeftLegX = 0;
        targetRightLegX = 0;
        targetLeftArmX = 0.08;
        targetRightArmX = 0.08;
      } else if (seated) {
        targetBodyY = -0.18;
        targetLeftLegX = -1.25;
        targetRightLegX = -1.25;
        if (st.activity === 'chatting_pc') {
          // Typing on keyboard in front of glowing PC monitor
          targetLeftArmX = -0.95 + Math.sin(elapsed * 14 + st.phaseOffset) * 0.14;
          targetRightArmX = -0.95 + Math.cos(elapsed * 14 + st.phaseOffset) * 0.14;
        } else {
          targetLeftArmX = -0.35;
          targetRightArmX = -0.35;
        }
      } else {
        targetBodyY = Math.sin(elapsed * 2.0 + st.phaseOffset) * 0.025;
        targetLeftArmX = Math.sin(elapsed * 2.2 + st.phaseOffset) * 0.08;
        targetRightArmX = -Math.sin(elapsed * 2.2 + st.phaseOffset) * 0.08;
      }

      st.rig.bodyGroup.position.y += (targetBodyY - st.rig.bodyGroup.position.y) * poseBlend;
      st.rig.bodyGroup.position.z += (targetBodyZ - st.rig.bodyGroup.position.z) * poseBlend;
      st.rig.bodyGroup.rotation.x += (targetBodyRotX - st.rig.bodyGroup.rotation.x) * poseBlend;
      st.rig.leftLeg.rotation.x += (targetLeftLegX - st.rig.leftLeg.rotation.x) * poseBlend;
      st.rig.rightLeg.rotation.x += (targetRightLegX - st.rig.rightLeg.rotation.x) * poseBlend;
      st.rig.leftArm.rotation.x += (targetLeftArmX - st.rig.leftArm.rotation.x) * poseBlend;
      st.rig.rightArm.rotation.x += (targetRightArmX - st.rig.rightArm.rotation.x) * poseBlend;

      // Update speech/activity bubble (show SoulDirector bubble only during its active intent)
      const bubbleText = isChatting
        ? moving
          ? 'Heading to PC desk...'
          : st.activityLabel
        : st.activeSoulBubble || st.activityLabel;
      if (bubbleText !== st.rig.lastBubble) {
        st.rig.lastBubble = bubbleText;
        const accent = isChatting ? '#38bdf8' : st.summary.avatar_color || '#f59e0b';
        updateBubbleCanvas(st.rig.bubbleSprite, st.rig.bubbleCanvas, bubbleText, accent);
      }
    });

    // Sync Family Apartment room lights: off at night when everyone sleeps, on if someone is up chatting at PC
    if (this.currentPhase === 'night') {
      const targetLamp = activePcDesks.size > 0 ? 1.35 : 0.06;
      for (const lamp of this.roomLampMats) {
        lamp.emissiveIntensity = targetLamp;
      }
    }

    // Brighten PC monitors when someone is actively chatting at that desk
    this.pcMonitorMats.forEach((mat, i) => {
      mat.emissiveIntensity = activePcDesks.has(i) ? 1.55 : 0.25;
    });
  }

  /** Returns live world positions of all residents for unified human/agent collision avoidance. */
  getCrowdPositions(): Array<{ id: string; x: number; y: number; z: number }> {
    const out: Array<{ id: string; x: number; y: number; z: number }> = [];
    for (const st of this.states.values()) {
      out.push({ id: `res:${st.summary.id}`, x: st.pos.x, y: st.pos.y, z: st.pos.z });
    }
    return out;
  }

  /** Smooth personal-space separation so human residents step around agents, townspeople, and each other. */
  applySeparation(
    crowd: ReadonlyArray<{ id: string; x: number; y: number; z: number }>,
    dt: number,
  ): void {
    const safeDt = Math.min(dt, 0.05);
    const minDist = 0.95;
    for (const st of this.states.values()) {
      // Skip seated residents and residents mid-staircase
      if (st.waypoints.length === 0 && st.sitAtTarget) continue;
      if (st.pos.x > FAMILY_APARTMENT_POS.x + 3.1 && st.pos.y > 0.25 && st.pos.y < 2.2) continue;

      const selfId = `res:${st.summary.id}`;
      let pushX = 0;
      let pushZ = 0;
      for (let i = 0; i < crowd.length; i++) {
        const c = crowd[i];
        if (c.id === selfId || Math.abs(st.pos.y - c.y) > 1.0) continue;
        const dx = st.pos.x - c.x;
        const dz = st.pos.z - c.z;
        const d = Math.hypot(dx, dz);
        if (d < minDist) {
          if (d < 0.02) {
            pushX += Math.cos(st.phaseOffset + i) * 0.7;
            pushZ += Math.sin(st.phaseOffset + i) * 0.7;
          } else {
            const strength = (minDist - d) / minDist;
            const nx = dx / d;
            const nz = dz / d;
            // Radial separation + gentle right-hand sidestep so head-on pedestrians pass smoothly
            pushX += (nx - nz * 0.35) * strength;
            pushZ += (nz + nx * 0.35) * strength;
          }
        }
      }
      if (pushX !== 0 || pushZ !== 0) {
        const mag = Math.hypot(pushX, pushZ);
        const scale = mag > 1.5 ? 1.5 / mag : 1;
        const raw = {
          x: st.pos.x + pushX * scale * safeDt * 2.0,
          y: st.pos.y,
          z: st.pos.z + pushZ * scale * safeDt * 2.0,
        };
        st.pos = this.isInsideApartment(st.pos)
          ? {
              x: Math.max(
                FAMILY_APARTMENT_POS.x - 3.6,
                Math.min(FAMILY_APARTMENT_POS.x + 3.6, raw.x),
              ),
              y: raw.y,
              z: Math.max(
                FAMILY_APARTMENT_POS.z - 2.1,
                Math.min(FAMILY_APARTMENT_POS.z + 2.1, raw.z),
              ),
            }
          : clampOutOfSolids(raw);
        st.rig.root.position.set(st.pos.x, st.pos.y, st.pos.z);
      }
    }
  }

  /** Returns live world position of a single resident (used by camera follow). */
  getResidentPosition(userId: string): Vec3Tuple | null {
    const st = this.states.get(userId);
    return st ? { x: st.pos.x, y: st.pos.y, z: st.pos.z } : null;
  }

  /** Trigger a household resident to greet an autonomous visitor (e.g. Master's daily owner_house visit). */
  notifyOwnerHouseVisitor(agentId: string): void {
    if (this.lastGreetedByAgent.get(`auto:${agentId}`) === -1) return;
    this.lastGreetedByAgent.set(`auto:${agentId}`, -1);
    const allStates = Array.from(this.states.values());
    const host =
      allStates.find((r) => r.summary.role === 'owner' && r.activity !== 'chatting_pc' && r.activity !== 'sleeping_room') ??
      allStates.find((r) => r.activity !== 'chatting_pc' && r.activity !== 'sleeping_room');
    if (!host) return;
    const visitorLabel = agentId === 'master' ? 'Alberto' : agentId;
    host.activeSoulBubble = undefined;
    this.setDestination(
      host,
      { x: FAMILY_APARTMENT_POS.x, y: 0, z: FAMILY_APARTMENT_POS.z - 2.4 },
      Math.PI,
      'relaxing_room',
      `Welcome, ${visitorLabel}!`,
      false,
      28,
    );
  }

  /** Exposed for unit tests & inspection. */
  getResidentActivity(userId: string): ResidentActivity | null {
    return this.states.get(userId)?.activity ?? null;
  }

  dispose(): void {
    disposeObjectTree(this.root);
    this.root.clear();
    this.root.removeFromParent();
    this.pcMonitorMats = [];
    this.roomLampMats = [];
    this.lastGreetedByAgent.clear();
    this.lastSignature = '';
    this.states.clear();
  }
}

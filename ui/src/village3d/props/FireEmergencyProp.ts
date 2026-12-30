import * as THREE from 'three';
import { OFFICE_CENTER, OFFICE_FLOORS, OFFICE_FLOOR_HEIGHT } from '../world/LayoutPlanner';
import type {
  PropMountContext,
  RaycastHit,
  VillageProp,
  VillageWorldSnapshot,
} from '../types';

// Derived directly from OfficeBuilder / LayoutPlanner so fire always sits on the real HQ roof slab
export const OFFICE_ROOF_TOP_Y = 0.28 + OFFICE_FLOORS * OFFICE_FLOOR_HEIGHT + 0.3;
const FIRE_POS = new THREE.Vector3(OFFICE_CENTER.x + 1.0, OFFICE_ROOF_TOP_Y, OFFICE_CENTER.z + 1.4);
export const FIRE_STATION_POS = new THREE.Vector3(37.8, 0, -4.9);
const TRUCK_PARK_X = OFFICE_CENTER.x + 2.3;
const TRUCK_Z = -0.2;
const TRUCK_BAY_Z = FIRE_STATION_POS.z + 0.6;
const TRUCK_SPEED = 7.5;
const CREW_SPEED = 2.6;

// Auto-extinguish lifecycle so a stuck/persistent error never leaves the office blazing forever
export const FIRE_EXTINGUISH_START_SEC = 32.0;
export const FIRE_CONTAINED_SEC = 46.0;

interface SmokePuff {
  mesh: THREE.Mesh;
  mat: THREE.MeshBasicMaterial;
  age: number;
  life: number;
  driftX: number;
  driftZ: number;
}

interface SplashDrop {
  mesh: THREE.Mesh;
  pos: THREE.Vector3;
  vel: THREE.Vector3;
  age: number;
  life: number;
}

interface StreamParticle {
  mesh: THREE.Mesh;
  age: number;
  life: number;
  crewIdx: number;
}

interface FirefighterRig {
  group: THREE.Group;
  leftLeg: THREE.Mesh;
  rightLeg: THREE.Mesh;
  spawnPos: THREE.Vector3;
  standPos: THREE.Vector3;
  nozzleOffset: THREE.Vector3;
  hoseLine: THREE.Mesh[];
  jetMesh: THREE.Mesh;
}

export type FirePhase = 'idle' | 'burning' | 'extinguishing' | 'contained';

/**
 * Pure helper so error detection is shared & unit-testable.
 * Triggers only on real errors (not deliberately sleeping/offline agents).
 */
export function hasOfficeError(snapshot: VillageWorldSnapshot): boolean {
  if (snapshot.maintenanceStatus === 'error') return true;
  if (snapshot.lastErrorEvent) return true;
  return snapshot.agents.some((a) => {
    const st = String(a.status || '').toLowerCase();
    return st === 'error' || st === 'failed';
  });
}

/** Pure lifecycle helper returning phase + flame intensity (0..1) for a given elapsed incident time. */
export function resolveFirePhase(
  hasError: boolean,
  incidentElapsedSec: number,
): { phase: FirePhase; intensity: number } {
  if (!hasError) return { phase: 'idle', intensity: 0 };
  if (incidentElapsedSec < FIRE_EXTINGUISH_START_SEC) {
    return { phase: 'burning', intensity: 1 };
  }
  if (incidentElapsedSec < FIRE_CONTAINED_SEC) {
    const u =
      (incidentElapsedSec - FIRE_EXTINGUISH_START_SEC) /
      Math.max(1, FIRE_CONTAINED_SEC - FIRE_EXTINGUISH_START_SEC);
    return { phase: 'extinguishing', intensity: Math.max(0, 1 - u) };
  }
  return { phase: 'contained', intensity: 0 };
}

/**
 * Builds a permanent Fire Station Terminal (Bay 1) + responding red fire truck/bus
 * with connected hoses, pressurized water jets, gravity splash droplets, and an
 * auto-extinguishing rooftop fire at Central HQ whenever system/agent errors occur.
 */
export interface FireEmergencyOptions {
  onDispatch?: () => void;
}

export class FireEmergencyProp implements VillageProp {
  readonly id = 'office-fire-emergency';
  private onDispatch?: () => void;
  private group = new THREE.Group();
  private stationGroup = new THREE.Group();
  private fireGroup = new THREE.Group();
  private truckGroup = new THREE.Group();
  private crewGroup = new THREE.Group();
  private flames: Array<{ mesh: THREE.Mesh; baseScaleY: number; phase: number }> = [];
  private smokePuffs: SmokePuff[] = [];
  private streamParticles: StreamParticle[] = [];
  private splashDrops: SplashDrop[] = [];
  private crew: FirefighterRig[] = [];
  private wheelMeshes: THREE.Mesh[] = [];
  private wheelSpin = 0;
  private sirenRedMat: THREE.MeshStandardMaterial | null = null;
  private sirenBlueMat: THREE.MeshStandardMaterial | null = null;
  private stationBeaconMat: THREE.MeshStandardMaterial | null = null;
  private fireLight: THREE.PointLight | null = null;
  private jetMat: THREE.MeshBasicMaterial | null = null;
  private emergencyHit: RaycastHit = {
    type: 'office',
    id: 'central-office-hq',
    label: 'Office Emergency — Active Error',
    subtitle: 'Fire crew responding to rooftop alert',
  };
  private disposables: Array<{ dispose(): void }> = [];

  private hasError = false;
  private drillActive = false;
  private errorSig = '';
  private incidentElapsed = 0;
  private lastDispatchedActive = false;
  private truckProgress = 0; // 0 = parked inside Fire Station bay, 0..0.3 = pull out, 0.3..1 = boulevard to HQ
  private crewProgress = 0; // 0 = in truck, 1 = at nozzle positions

  constructor(options: FireEmergencyOptions = {}) {
    this.onDispatch = options.onDispatch;
  }

  triggerDrill(enable?: boolean) {
    const next = enable ?? !this.drillActive;
    this.drillActive = next;
    if (next) {
      this.incidentElapsed = 0;
      this.fireGroup.visible = true;
      if (!this.hasError) {
        this.emergencyHit.subtitle = 'Fire drill in progress';
      }
      if (!this.lastDispatchedActive) {
        this.lastDispatchedActive = true;
        this.onDispatch?.();
      }
    } else if (!this.hasError) {
      this.incidentElapsed = 0;
      this.lastDispatchedActive = false;
    }
  }

  private readonly tmpA = new THREE.Vector3();
  private readonly tmpB = new THREE.Vector3();
  private readonly tmpMid = new THREE.Vector3();
  private readonly tmpUp = new THREE.Vector3(0, 1, 0);
  private readonly tmpDir = new THREE.Vector3();
  private readonly tmpNozzleWorld = new THREE.Vector3();

  get isActive(): boolean {
    return resolveFirePhase(this.hasError || this.drillActive, this.incidentElapsed).intensity > 0;
  }

  get phase(): FirePhase {
    return resolveFirePhase(this.hasError || this.drillActive, this.incidentElapsed).phase;
  }

  get state(): { active: boolean; phase: FirePhase; truckProgress: number; crewProgress: number } {
    const info = resolveFirePhase(this.hasError || this.drillActive, this.incidentElapsed);
    return {
      active: info.intensity > 0,
      phase: info.phase,
      truckProgress: this.truckProgress,
      crewProgress: this.crewProgress,
    };
  }

  private makeStationSignTexture(): THREE.CanvasTexture {
    const canvas = document.createElement('canvas');
    canvas.width = 512;
    canvas.height = 112;
    const ctx = canvas.getContext('2d');
    if (ctx) {
      ctx.fillStyle = '#450a0a';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.strokeStyle = '#ef4444';
      ctx.lineWidth = 6;
      ctx.strokeRect(4, 4, canvas.width - 8, canvas.height - 8);
      ctx.fillStyle = '#f8fafc';
      ctx.font = 'bold 46px system-ui, sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText('FIRE STATION', canvas.width / 2, 46);
      ctx.fillStyle = '#fca5a5';
      ctx.font = '600 22px system-ui, sans-serif';
      ctx.fillText('EMERGENCY RESPONSE · BAY 1', canvas.width / 2, 86);
    }
    const tex = new THREE.CanvasTexture(canvas);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = 4;
    tex.needsUpdate = true;
    this.disposables.push(tex);
    return tex;
  }

  private buildFireStation(stationHit: RaycastHit) {
    this.stationGroup.name = 'fire-station-terminal';
    this.stationGroup.position.copy(FIRE_STATION_POS);

    const brickMat = new THREE.MeshStandardMaterial({ color: 0x991b1b, roughness: 0.88, metalness: 0.03 });
    const slateRoofMat = new THREE.MeshStandardMaterial({ color: 0x263140, roughness: 0.86, metalness: 0.06 });
    const concreteMat = new THREE.MeshStandardMaterial({ color: 0x94a3b8, roughness: 0.9, metalness: 0.02 });
    const trimMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.72, metalness: 0.14 });
    const bayFloorMat = new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.88, metalness: 0.04 });
    this.stationBeaconMat = new THREE.MeshStandardMaterial({
      color: 0xef4444,
      emissive: 0xef4444,
      emissiveIntensity: 0.18,
      roughness: 0.3,
    });

    const apronGeo = new THREE.BoxGeometry(4.4, 0.06, 4.9);
    const apron = new THREE.Mesh(apronGeo, concreteMat);
    apron.position.set(0, 0.03, 2.55);
    apron.receiveShadow = true;

    const floorGeo = new THREE.BoxGeometry(5.8, 0.1, 4.0);
    const floor = new THREE.Mesh(floorGeo, bayFloorMat);
    floor.position.set(0, 0.05, 0);
    floor.receiveShadow = true;

    const sideWallGeo = new THREE.BoxGeometry(0.42, 2.75, 4.0);
    const wallL = new THREE.Mesh(sideWallGeo, brickMat);
    wallL.position.set(-2.69, 1.42, 0);
    wallL.castShadow = true;
    wallL.userData.hit = stationHit;
    const wallR = new THREE.Mesh(sideWallGeo, brickMat);
    wallR.position.set(2.69, 1.42, 0);
    wallR.castShadow = true;
    wallR.userData.hit = stationHit;

    const backWallGeo = new THREE.BoxGeometry(5.8, 2.75, 0.42);
    const backWall = new THREE.Mesh(backWallGeo, brickMat);
    backWall.position.set(0, 1.42, -1.79);
    backWall.castShadow = true;
    backWall.userData.hit = stationHit;

    const lintelGeo = new THREE.BoxGeometry(5.8, 0.52, 0.44);
    const lintel = new THREE.Mesh(lintelGeo, trimMat);
    lintel.position.set(0, 2.54, 1.78);
    lintel.castShadow = true;

    const roofGeo = new THREE.BoxGeometry(6.3, 0.24, 4.5);
    const roof = new THREE.Mesh(roofGeo, slateRoofMat);
    roof.position.set(0, 2.92, 0);
    roof.castShadow = true;
    roof.userData.hit = stationHit;

    const towerGeo = new THREE.BoxGeometry(1.45, 2.0, 1.45);
    const tower = new THREE.Mesh(towerGeo, brickMat);
    tower.position.set(1.95, 3.9, -0.95);
    tower.castShadow = true;
    tower.userData.hit = stationHit;

    const towerCapGeo = new THREE.BoxGeometry(1.72, 0.2, 1.72);
    const towerCap = new THREE.Mesh(towerCapGeo, slateRoofMat);
    towerCap.position.set(1.95, 4.98, -0.95);

    const beaconGeo = new THREE.SphereGeometry(0.2, 10, 10);
    const beacon = new THREE.Mesh(beaconGeo, this.stationBeaconMat);
    beacon.position.set(1.95, 5.26, -0.95);

    const signTex = this.makeStationSignTexture();
    const signFaceMat = new THREE.MeshStandardMaterial({
      map: signTex,
      roughness: 0.5,
      metalness: 0.08,
    });
    const signGeo = new THREE.BoxGeometry(3.8, 0.78, 0.14);
    const sign = new THREE.Mesh(signGeo, [trimMat, trimMat, trimMat, trimMat, signFaceMat, trimMat]);
    sign.position.set(0, 2.6, 2.08);
    sign.userData.hit = stationHit;
    const bracketGeo = new THREE.BoxGeometry(0.1, 0.16, 0.16);
    for (const bx of [-1.45, 1.45]) {
      const br = new THREE.Mesh(bracketGeo, trimMat);
      br.position.set(bx, 2.6, 1.98);
      this.stationGroup.add(br);
    }

    this.stationGroup.add(
      apron,
      floor,
      wallL,
      wallR,
      backWall,
      lintel,
      roof,
      tower,
      towerCap,
      beacon,
      sign,
    );
    this.group.add(this.stationGroup);
    this.disposables.push(
      brickMat,
      slateRoofMat,
      concreteMat,
      trimMat,
      bayFloorMat,
      this.stationBeaconMat,
      signFaceMat,
      apronGeo,
      floorGeo,
      sideWallGeo,
      backWallGeo,
      lintelGeo,
      roofGeo,
      towerGeo,
      towerCapGeo,
      beaconGeo,
      signGeo,
      bracketGeo,
    );
  }

  private alignCylinder(mesh: THREE.Mesh, from: THREE.Vector3, to: THREE.Vector3) {
    this.tmpDir.subVectors(to, from);
    const len = this.tmpDir.length();
    if (len < 0.01) {
      mesh.visible = false;
      return;
    }
    mesh.visible = true;
    mesh.position.copy(from).add(to).multiplyScalar(0.5);
    mesh.scale.set(1, len, 1);
    mesh.quaternion.setFromUnitVectors(this.tmpUp, this.tmpDir.normalize());
  }

  private buildJetGeometry(start: THREE.Vector3, end: THREE.Vector3): THREE.TubeGeometry {
    // High parabolic arc so the water clears the 4th-floor roof parapet cleanly from above
    this.tmpMid.copy(start).lerp(end, 0.5);
    this.tmpMid.y = Math.max(start.y, end.y) + 2.6;
    const curve = new THREE.QuadraticBezierCurve3(start.clone(), this.tmpMid.clone(), end.clone());
    return new THREE.TubeGeometry(curve, 18, 0.075, 6, false);
  }

  private respawnSplashDrop(drop: SplashDrop, idx: number) {
    const spread = 0.85;
    const ang = ((idx * 137.5) % 360) * (Math.PI / 180);
    drop.pos.set(
      FIRE_POS.x + Math.cos(ang) * 0.25,
      FIRE_POS.y + 0.35 + (idx % 3) * 0.14,
      FIRE_POS.z + Math.sin(ang) * 0.25,
    );
    const speed = 1.6 + (idx % 5) * 0.45;
    drop.vel.set(
      Math.cos(ang) * speed * spread,
      2.6 + (idx % 4) * 0.65,
      Math.sin(ang) * speed * spread + 0.6,
    );
    drop.age = 0;
    drop.life = 0.75 + (idx % 4) * 0.15;
  }

  mount(ctx: PropMountContext) {
    this.group.name = 'office-fire-emergency';
    this.group.visible = true;

    const hit = this.emergencyHit;
    const stationHit: RaycastHit = {
      type: 'district',
      id: 'fire-station',
      label: 'Fire Station Terminal',
      subtitle: 'Emergency response bay · auto-dispatches on office errors',
    };

    this.buildFireStation(stationHit);

    // 1. Rooftop Fire (anchored directly on OFFICE_ROOF_TOP_Y = 10.38!)
    this.fireGroup.visible = false;
    this.fireGroup.position.copy(FIRE_POS);
    const flameSpecs: Array<[number, number, number, number, number, number]> = [
      [0, 0.7, 0, 0.68, 1.55, 0xf97316],
      [-0.38, 0.52, 0.1, 0.45, 1.15, 0xfb923c],
      [0.36, 0.5, -0.1, 0.46, 1.1, 0xea580c],
      [0, 0.56, 0.04, 0.36, 1.0, 0xfef08a],
    ];
    flameSpecs.forEach(([x, y, z, r, h, color], idx) => {
      const geo = new THREE.ConeGeometry(r, h, 7);
      const mat = new THREE.MeshBasicMaterial({
        color,
        transparent: true,
        opacity: idx === 3 ? 0.92 : 0.78,
        depthWrite: false,
      });
      const mesh = new THREE.Mesh(geo, mat);
      mesh.position.set(x, y, z);
      mesh.userData.hit = hit;
      this.fireGroup.add(mesh);
      this.flames.push({ mesh, baseScaleY: 1, phase: idx * 1.37 });
      this.disposables.push(geo, mat);
    });

    this.fireLight = new THREE.PointLight(0xff7b29, 0, 16, 1.5);
    this.fireLight.position.set(0, 1.2, 0.6);
    this.fireGroup.add(this.fireLight);

    const smokeGeo = new THREE.IcosahedronGeometry(0.4, 0);
    this.disposables.push(smokeGeo);
    for (let i = 0; i < 6; i++) {
      const mat = new THREE.MeshBasicMaterial({
        color: 0x334155,
        transparent: true,
        opacity: 0,
        depthWrite: false,
      });
      const mesh = new THREE.Mesh(smokeGeo, mat);
      this.fireGroup.add(mesh);
      this.smokePuffs.push({
        mesh,
        mat,
        age: (i / 6) * 2.6,
        life: 2.6,
        driftX: ((i % 3) - 1) * 0.28,
        driftZ: (i % 2 === 0 ? 1 : -1) * 0.2,
      });
      this.disposables.push(mat);
    }
    this.group.add(this.fireGroup);

    // 2. Red Fire Truck / Bus (parked inside Fire Station bay facing south +Z when idle)
    this.truckGroup.position.set(FIRE_STATION_POS.x, 0, TRUCK_BAY_Z);
    this.truckGroup.rotation.y = Math.PI / 2;
    const bodyRed = new THREE.MeshStandardMaterial({ color: 0xdc2626, roughness: 0.45, metalness: 0.22 });
    const stripeWhite = new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.65, metalness: 0.05 });
    const darkTrim = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.72, metalness: 0.18 });
    const glassMat = new THREE.MeshStandardMaterial({ color: 0xbae6fd, roughness: 0.18, metalness: 0.25 });
    const ladderMat = new THREE.MeshStandardMaterial({ color: 0xcbd5e1, roughness: 0.48, metalness: 0.45 });
    this.sirenRedMat = new THREE.MeshStandardMaterial({ color: 0xef4444, emissive: 0xef4444, emissiveIntensity: 0 });
    this.sirenBlueMat = new THREE.MeshStandardMaterial({ color: 0x3b82f6, emissive: 0x3b82f6, emissiveIntensity: 0 });

    const chassisGeo = new THREE.BoxGeometry(3.6, 0.95, 1.42);
    const chassis = new THREE.Mesh(chassisGeo, bodyRed);
    chassis.position.set(0.2, 0.82, 0);
    chassis.castShadow = true;
    chassis.userData.hit = hit;

    const cabGeo = new THREE.BoxGeometry(1.15, 1.15, 1.42);
    const cab = new THREE.Mesh(cabGeo, bodyRed);
    cab.position.set(-1.15, 1.12, 0);
    cab.castShadow = true;
    cab.userData.hit = hit;

    const stripeGeo = new THREE.BoxGeometry(3.64, 0.18, 1.45);
    const stripe = new THREE.Mesh(stripeGeo, stripeWhite);
    stripe.position.set(0.2, 0.88, 0);

    const windshieldGeo = new THREE.BoxGeometry(0.12, 0.5, 1.24);
    const windshield = new THREE.Mesh(windshieldGeo, glassMat);
    windshield.position.set(-1.72, 1.28, 0);

    const ladderGeo = new THREE.BoxGeometry(2.6, 0.12, 0.5);
    const ladder = new THREE.Mesh(ladderGeo, ladderMat);
    ladder.position.set(0.55, 1.42, 0);

    // Side pump reel valve where flexible hoses connect
    const reelGeo = new THREE.CylinderGeometry(0.2, 0.2, 0.18, 10);
    reelGeo.rotateX(Math.PI / 2);
    const reel = new THREE.Mesh(reelGeo, ladderMat);
    reel.position.set(0.35, 0.65, -0.74);

    const wheelGeo = new THREE.CylinderGeometry(0.32, 0.32, 0.24, 12);
    wheelGeo.rotateX(Math.PI / 2);
    for (const [wx, wz] of [
      [-1.05, 0.72],
      [-1.05, -0.72],
      [1.15, 0.72],
      [1.15, -0.72],
    ]) {
      const wheel = new THREE.Mesh(wheelGeo, darkTrim);
      wheel.position.set(wx, 0.32, wz);
      this.truckGroup.add(wheel);
      this.wheelMeshes.push(wheel);
    }

    const beaconGeo = new THREE.BoxGeometry(0.22, 0.16, 0.32);
    const sirenRed = new THREE.Mesh(beaconGeo, this.sirenRedMat);
    sirenRed.position.set(-1.15, 1.76, 0.26);
    const sirenBlue = new THREE.Mesh(beaconGeo, this.sirenBlueMat);
    sirenBlue.position.set(-1.15, 1.76, -0.26);

    this.truckGroup.add(chassis, cab, stripe, windshield, ladder, reel, sirenRed, sirenBlue);
    this.group.add(this.truckGroup);
    this.disposables.push(
      bodyRed,
      stripeWhite,
      darkTrim,
      glassMat,
      ladderMat,
      this.sirenRedMat,
      this.sirenBlueMat,
      chassisGeo,
      cabGeo,
      stripeGeo,
      windshieldGeo,
      ladderGeo,
      reelGeo,
      wheelGeo,
      beaconGeo,
    );

    // 3. Firefighters + flexible segmented hoses + pressurized continuous water jet tubes
    const coatMat = new THREE.MeshStandardMaterial({ color: 0xb91c1c, roughness: 0.78 });
    const vestMat = new THREE.MeshStandardMaterial({ color: 0xfacc15, roughness: 0.7 });
    const headMat = new THREE.MeshStandardMaterial({ color: 0xfde68a, roughness: 0.72 });
    const helmetMat = new THREE.MeshStandardMaterial({ color: 0xeab308, roughness: 0.55, metalness: 0.1 });
    const hoseMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.85, metalness: 0.08 });
    this.jetMat = new THREE.MeshBasicMaterial({
      color: 0x7dd3fc,
      transparent: true,
      opacity: 0.62,
      depthWrite: false,
    });
    const bodyGeo = new THREE.BoxGeometry(0.38, 0.58, 0.28);
    const legGeo = new THREE.BoxGeometry(0.14, 0.34, 0.16);
    const stripeCrewGeo = new THREE.BoxGeometry(0.4, 0.12, 0.3);
    const headGeo = new THREE.SphereGeometry(0.18, 10, 10);
    const helmetGeo = new THREE.CylinderGeometry(0.16, 0.24, 0.14, 10);
    const nozzleGeo = new THREE.CylinderGeometry(0.04, 0.04, 0.44, 6);
    nozzleGeo.rotateX(Math.PI / 2);
    const hoseSegGeo = new THREE.CylinderGeometry(0.036, 0.036, 1, 6);

    const crewSpecs: Array<{ spawn: THREE.Vector3; stand: THREE.Vector3 }> = [
      {
        spawn: new THREE.Vector3(TRUCK_PARK_X - 1.1, 0, TRUCK_Z - 0.85),
        stand: new THREE.Vector3(OFFICE_CENTER.x + 0.1, 0, -0.85),
      },
      {
        spawn: new THREE.Vector3(TRUCK_PARK_X + 0.2, 0, TRUCK_Z - 0.85),
        stand: new THREE.Vector3(OFFICE_CENTER.x + 2.0, 0, -0.85),
      },
    ];
    for (const spec of crewSpecs) {
      const fg = new THREE.Group();
      const leftLeg = new THREE.Mesh(legGeo, darkTrim);
      leftLeg.position.set(-0.095, 0.17, 0);
      leftLeg.castShadow = true;
      const rightLeg = new THREE.Mesh(legGeo, darkTrim);
      rightLeg.position.set(0.095, 0.17, 0);
      rightLeg.castShadow = true;
      const torso = new THREE.Mesh(bodyGeo, coatMat);
      torso.position.y = 0.62;
      torso.castShadow = true;
      torso.userData.hit = hit;
      const vest = new THREE.Mesh(stripeCrewGeo, vestMat);
      vest.position.y = 0.58;
      const head = new THREE.Mesh(headGeo, headMat);
      head.position.y = 1.08;
      const helmet = new THREE.Mesh(helmetGeo, helmetMat);
      helmet.position.y = 1.24;
      const nozzle = new THREE.Mesh(nozzleGeo, darkTrim);
      nozzle.position.set(0.14, 0.78, -0.26);
      nozzle.rotation.x = 0.65; // angled upward toward rooftop fire
      fg.add(leftLeg, rightLeg, torso, vest, head, helmet, nozzle);
      fg.position.copy(spec.stand);
      fg.lookAt(FIRE_POS.x, 0, FIRE_POS.z);
      fg.rotateY(Math.PI);
      fg.updateMatrixWorld(true);

      const nozzleOffset = new THREE.Vector3(0.14, 0.92, -0.44);
      const jetStart = nozzleOffset.clone().applyQuaternion(fg.quaternion).add(spec.stand);
      const jetGeo = this.buildJetGeometry(jetStart, FIRE_POS);
      const jetMesh = new THREE.Mesh(jetGeo, this.jetMat);
      jetMesh.visible = false;
      this.group.add(jetMesh);
      this.disposables.push(jetGeo);

      fg.position.copy(spec.spawn);
      fg.visible = false;
      this.crewGroup.add(fg);

      // 8-segment sagging hose connecting truck side pump to firefighter nozzle
      const hoseLine: THREE.Mesh[] = [];
      for (let s = 0; s < 8; s++) {
        const seg = new THREE.Mesh(hoseSegGeo, hoseMat);
        seg.visible = false;
        this.group.add(seg);
        hoseLine.push(seg);
      }

      this.crew.push({
        group: fg,
        leftLeg,
        rightLeg,
        spawnPos: spec.spawn,
        standPos: spec.stand,
        nozzleOffset,
        hoseLine,
        jetMesh,
      });
    }
    this.group.add(this.crewGroup);
    this.disposables.push(
      coatMat,
      vestMat,
      headMat,
      helmetMat,
      hoseMat,
      this.jetMat,
      bodyGeo,
      legGeo,
      stripeCrewGeo,
      headGeo,
      helmetGeo,
      nozzleGeo,
      hoseSegGeo,
    );

    // 4. Pooled fast stream droplets + gravity-driven rooftop splash/mist droplets
    const streamGeo = new THREE.SphereGeometry(0.095, 6, 6);
    const streamMat = new THREE.MeshBasicMaterial({
      color: 0xe0f2fe,
      transparent: true,
      opacity: 0.9,
      depthWrite: false,
    });
    this.disposables.push(streamGeo, streamMat);
    for (let i = 0; i < 16; i++) {
      const mesh = new THREE.Mesh(streamGeo, streamMat);
      mesh.visible = false;
      this.group.add(mesh);
      this.streamParticles.push({
        mesh,
        age: (i / 16) * 0.52,
        life: 0.52,
        crewIdx: i % this.crew.length,
      });
    }

    const splashGeo = new THREE.SphereGeometry(0.07, 5, 5);
    const splashMat = new THREE.MeshBasicMaterial({
      color: 0xbae6fd,
      transparent: true,
      opacity: 0.78,
      depthWrite: false,
    });
    this.disposables.push(splashGeo, splashMat);
    for (let i = 0; i < 24; i++) {
      const mesh = new THREE.Mesh(splashGeo, splashMat);
      mesh.visible = false;
      this.group.add(mesh);
      const drop: SplashDrop = {
        mesh,
        pos: new THREE.Vector3(),
        vel: new THREE.Vector3(),
        age: 0,
        life: 0.9,
      };
      this.respawnSplashDrop(drop, i);
      drop.age = (i / 24) * drop.life;
      this.splashDrops.push(drop);
    }

    ctx.root.add(this.group);
  }

  onSnapshot(snapshot: VillageWorldSnapshot) {
    const errNow = hasOfficeError(snapshot);
    const sig = errNow
      ? `${snapshot.maintenanceStatus ?? 'clean'}:${snapshot.lastErrorEvent?.ts ?? 0}:${snapshot.agents
          .filter((a) => {
            const st = String(a.status || '').toLowerCase();
            return st === 'error' || st === 'failed';
          })
          .map((a) => a.id)
          .sort()
          .join(',')}`
      : '';
    const currentPhase = resolveFirePhase(this.hasError || this.drillActive, this.incidentElapsed).phase;
    // Debounce noisy alert spam: only start a fresh cycle when idle or already contained
    if (errNow && sig !== this.errorSig && (currentPhase === 'idle' || currentPhase === 'contained')) {
      this.incidentElapsed = 0;
      this.onDispatch?.();
      this.lastDispatchedActive = true;
    }
    if (!errNow && !this.drillActive) {
      this.incidentElapsed = 0;
      this.lastDispatchedActive = false;
    }
    if (errNow) {
      const errAgent = snapshot.agents.find((a) => {
        const st = String(a.status || '').toLowerCase();
        return st === 'error' || st === 'failed';
      });
      this.emergencyHit.subtitle =
        snapshot.lastErrorEvent?.summary ||
        (snapshot.maintenanceStatus === 'error'
          ? 'System maintenance error'
          : errAgent
            ? `${errAgent.name || errAgent.id}: ${errAgent.status}`
            : 'Fire crew responding to rooftop alert');
    } else if (this.drillActive) {
      this.emergencyHit.subtitle = 'Fire drill in progress';
    }
    this.hasError = errNow;
    this.errorSig = sig;
  }

  update(dt: number, elapsed: number) {
    this.group.visible = true;
    const activeErr = this.hasError || this.drillActive;
    if (activeErr) {
      this.incidentElapsed += dt;
    }
    const { phase, intensity } = resolveFirePhase(activeErr, this.incidentElapsed);
    if (phase === 'contained' && this.drillActive) {
      this.drillActive = false;
      this.lastDispatchedActive = false;
    }
    const responding = phase === 'burning' || phase === 'extinguishing';
    const isIdleParked =
      !responding && this.truckProgress <= 0.001 && this.crewProgress <= 0.001;

    this.fireGroup.visible = phase !== 'idle' && (intensity > 0.01 || phase === 'contained');

    if (isIdleParked) {
      if (this.sirenRedMat) this.sirenRedMat.emissiveIntensity = 0.08;
      if (this.sirenBlueMat) this.sirenBlueMat.emissiveIntensity = 0.08;
      if (this.stationBeaconMat) this.stationBeaconMat.emissiveIntensity = 0.14;
      if (this.fireLight) this.fireLight.intensity = 0;
      if (phase === 'contained') {
        // Gentle calm steam wisp on roof if error still lingering after fire is put out
        for (const f of this.flames) f.mesh.visible = false;
        for (const s of this.smokePuffs) {
          s.age += dt;
          if (s.age >= s.life) s.age -= s.life;
          const t = s.age / s.life;
          s.mesh.position.set(s.driftX * t * 1.4, 0.35 + t * 2.2, s.driftZ * t * 1.4);
          s.mesh.scale.setScalar(0.45 + t * 0.9);
          s.mat.color.setHex(0xe2e8f0);
          s.mat.opacity = Math.sin(t * Math.PI) * 0.18;
        }
      }
      return;
    }

    // 1. Drive fire truck out of Fire Station bay -> west along boulevard -> HQ (backs into bay on return)
    const prevTruckProgress = this.truckProgress;
    const driveRate = 0.22 * (TRUCK_SPEED / 7.5);
    if (responding) {
      this.truckProgress = Math.min(1, this.truckProgress + dt * driveRate);
      if (this.truckProgress >= 0.99) {
        this.crewProgress = Math.min(1, this.crewProgress + (dt * CREW_SPEED) / 2.2);
      }
    } else {
      if (this.crewProgress > 0) {
        this.crewProgress = Math.max(0, this.crewProgress - (dt * CREW_SPEED) / 2.2);
      } else {
        this.truckProgress = Math.max(0, this.truckProgress - dt * driveRate);
      }
    }

    const dProgress = this.truckProgress - prevTruckProgress;
    if (Math.abs(dProgress) > 1e-5) {
      // Wheel radius = 0.32 -> spin matches forward/reverse travel direction
      this.wheelSpin += (dProgress * 16.0) / 0.32;
      for (const wheel of this.wheelMeshes) {
        wheel.rotation.z = this.wheelSpin;
      }
    }

    if (this.truckProgress <= 0.3) {
      const u = this.truckProgress / 0.3;
      const ease = u * u * (3 - 2 * u);
      this.truckGroup.position.set(
        FIRE_STATION_POS.x,
        0,
        TRUCK_BAY_Z + ease * (TRUCK_Z - TRUCK_BAY_Z),
      );
      this.truckGroup.rotation.y = (Math.PI / 2) * (1 - ease);
    } else {
      const u = (this.truckProgress - 0.3) / 0.7;
      const ease = u * u * (3 - 2 * u);
      this.truckGroup.position.set(
        FIRE_STATION_POS.x - ease * (FIRE_STATION_POS.x - TRUCK_PARK_X),
        0,
        TRUCK_Z,
      );
      this.truckGroup.rotation.y = 0;
    }

    // Flashing red/blue siren beacons + station tower alarm
    const flash = Math.sin(elapsed * 14) > 0;
    if (this.sirenRedMat && this.sirenBlueMat) {
      this.sirenRedMat.emissiveIntensity = responding && flash ? 2.4 : 0.1;
      this.sirenBlueMat.emissiveIntensity = responding && !flash ? 2.4 : 0.1;
    }
    if (this.stationBeaconMat) {
      this.stationBeaconMat.emissiveIntensity = responding ? (flash ? 2.2 : 0.25) : 0.14;
    }

    // 2. Animate flames scaled by live extinguish intensity + smoke turning to white steam
    for (const f of this.flames) {
      f.mesh.visible = intensity > 0.02;
      if (f.mesh.visible) {
        const flicker =
          0.78 + 0.34 * Math.sin(elapsed * 11 + f.phase) + 0.12 * Math.cos(elapsed * 19 + f.phase);
        f.mesh.scale.set(
          (0.9 + 0.12 * Math.sin(elapsed * 9 + f.phase)) * Math.max(0.2, intensity),
          f.baseScaleY * flicker * intensity,
          (0.9 + 0.12 * Math.cos(elapsed * 10 + f.phase)) * Math.max(0.2, intensity),
        );
      }
    }
    if (this.fireLight) {
      this.fireLight.intensity = intensity > 0.02 ? (2.8 + Math.sin(elapsed * 13) * 0.9) * intensity : 0;
    }
    for (const s of this.smokePuffs) {
      s.age += dt;
      if (s.age >= s.life) s.age -= s.life;
      const t = s.age / s.life;
      s.mesh.position.set(s.driftX * t * 2.4, 0.75 + t * 3.8, s.driftZ * t * 2.4);
      s.mesh.scale.setScalar(0.6 + t * 1.5);
      // Dark soot when burning -> bright steam when extinguishing/contained
      s.mat.color.setHex(phase === 'burning' ? 0x1e293b : 0xe2e8f0);
      s.mat.opacity = Math.sin(t * Math.PI) * (phase === 'burning' ? 0.44 : 0.26);
    }

    // 3. Position firefighters + update flexible sagging hoses from truck pump valve
    const crewVisible = this.crewProgress > 0.02;
    const pumpX = this.truckGroup.position.x + 0.35;
    const pumpZ = this.truckGroup.position.z - 0.74;
    const spraying = responding && this.crewProgress >= 0.92;

    const isWalkingCrew = this.crewProgress > 0.02 && this.crewProgress < 0.98;
    for (const c of this.crew) {
      c.group.visible = crewVisible;
      if (crewVisible) {
        c.group.position.lerpVectors(c.spawnPos, c.standPos, this.crewProgress);
        if (isWalkingCrew) {
          const walkSwing = Math.sin(elapsed * 12) * 0.45;
          c.leftLeg.rotation.x = walkSwing;
          c.rightLeg.rotation.x = -walkSwing;
          c.group.position.y = Math.abs(Math.sin(elapsed * 12)) * 0.05;
        } else {
          c.leftLeg.rotation.x = 0;
          c.rightLeg.rotation.x = 0;
          c.group.position.y = 0;
        }
        c.group.lookAt(FIRE_POS.x, 0, FIRE_POS.z);
        c.group.rotateY(Math.PI);

        // Compute rotated world-space nozzle anchor so hose attaches cleanly from any facing angle
        this.tmpNozzleWorld.set(0.14, 0.66, -0.18).applyQuaternion(c.group.quaternion).add(c.group.position);

        // Flexible sagging hose from truck side pump to firefighter waist/nozzle
        const segs = c.hoseLine.length;
        for (let s = 0; s < segs; s++) {
          const u0 = s / segs;
          const u1 = (s + 1) / segs;
          this.tmpA.set(
            pumpX + (this.tmpNozzleWorld.x - pumpX) * u0,
            Math.max(0.05, 0.65 * (1 - u0) + this.tmpNozzleWorld.y * u0 - Math.sin(u0 * Math.PI) * 0.55),
            pumpZ + (this.tmpNozzleWorld.z - pumpZ) * u0,
          );
          this.tmpB.set(
            pumpX + (this.tmpNozzleWorld.x - pumpX) * u1,
            Math.max(0.05, 0.65 * (1 - u1) + this.tmpNozzleWorld.y * u1 - Math.sin(u1 * Math.PI) * 0.55),
            pumpZ + (this.tmpNozzleWorld.z - pumpZ) * u1,
          );
          this.alignCylinder(c.hoseLine[s], this.tmpA, this.tmpB);
        }
      } else {
        for (const seg of c.hoseLine) seg.visible = false;
      }
      c.jetMesh.visible = spraying;
    }

    if (this.jetMat && spraying) {
      this.jetMat.opacity = 0.48 + 0.16 * Math.sin(elapsed * 22);
    }

    // 4. Pressurized stream droplets riding the exact rotated parabolic jet -> rooftop fire
    for (const p of this.streamParticles) {
      if (!spraying) {
        p.mesh.visible = false;
        continue;
      }
      p.age += dt;
      if (p.age >= p.life) p.age -= p.life;
      const t = p.age / p.life;
      const shooter = this.crew[p.crewIdx];
      this.tmpA.copy(shooter.nozzleOffset).applyQuaternion(shooter.group.quaternion).add(shooter.group.position);
      this.tmpMid.copy(this.tmpA).lerp(FIRE_POS, 0.5);
      this.tmpMid.y = Math.max(this.tmpA.y, FIRE_POS.y) + 2.6;
      const inv = 1 - t;
      p.mesh.visible = true;
      p.mesh.position.set(
        inv * inv * this.tmpA.x + 2 * inv * t * this.tmpMid.x + t * t * FIRE_POS.x,
        inv * inv * this.tmpA.y + 2 * inv * t * this.tmpMid.y + t * t * FIRE_POS.y,
        inv * inv * this.tmpA.z + 2 * inv * t * this.tmpMid.z + t * t * FIRE_POS.z,
      );
    }

    // 5. Gravity-driven splash & mist droplets bursting off the rooftop impact point
    for (let i = 0; i < this.splashDrops.length; i++) {
      const d = this.splashDrops[i];
      if (!spraying) {
        d.mesh.visible = false;
        continue;
      }
      d.age += dt;
      if (d.age >= d.life) {
        this.respawnSplashDrop(d, i);
      }
      d.vel.y -= 9.8 * dt;
      d.pos.addScaledVector(d.vel, dt);
      if (d.pos.y < OFFICE_ROOF_TOP_Y - 0.1) {
        d.pos.y = OFFICE_ROOF_TOP_Y - 0.1;
        d.vel.y = Math.abs(d.vel.y) * 0.25;
      }
      d.mesh.visible = true;
      d.mesh.position.copy(d.pos);
    }
  }

  dispose() {
    for (const d of this.disposables) d.dispose();
    this.disposables = [];
    this.flames = [];
    this.smokePuffs = [];
    this.streamParticles = [];
    this.splashDrops = [];
    this.crew = [];
    this.wheelMeshes = [];
    this.group.removeFromParent();
  }
}

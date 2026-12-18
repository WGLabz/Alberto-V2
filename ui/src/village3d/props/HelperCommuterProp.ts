import * as THREE from 'three';
import { getRadialGlowTexture } from '../engine/LightingTheme';
import { NORTH_FOOTPATH_Z, SOUTH_FOOTPATH_Z } from '../world/LayoutPlanner';
import type {
  PropMountContext,
  TimeOfDayPhase,
  VillageProp,
  VillageWorldSnapshot,
} from '../types';

const ARTISAN_QUARTER_POS = { x: -54.0, z: -8.5 } as const;
const ARTISAN_GATE_POS = { x: -54.0, z: -3.7 } as const;
const WORKSHOP_DOOR_POS = { x: 5.6, z: 2.6 } as const;
const TRAVEL_SPEED_TO_WORKSHOP = 18.0; // world units / sec
const TRAVEL_SPEED_RETURN = 14.0;

function lerpAngle(current: number, target: number, alpha: number): number {
  let diff = target - current;
  while (diff > Math.PI) diff -= Math.PI * 2;
  while (diff < -Math.PI) diff += Math.PI * 2;
  return current + diff * alpha;
}

interface HelperCommuter {
  id: string;
  group: THREE.Group;
  shadow: THREE.Mesh;
  sparkRing: THREE.Mesh;
  homeX: number;
  homeZ: number;
  yaw: number;
  state: 'at_home' | 'to_workshop' | 'working' | 'returning';
  progress: number;
  workTimer: number;
  phase: number;
}

/**
 * Animated Helper Commuters:
 * Visible Artisan Helper bots living in the Artisan Quarter (Helper Colony, x = -54)
 * who zip down Main Boulevard to the Tool Shed Workshop (x = 5.6) whenever invoked via `lastHelperSpark`.
 */
export class HelperCommuterProp implements VillageProp {
  readonly id = 'helper-commuters';

  private group = new THREE.Group();
  private commuters = new Map<string, HelperCommuter>();
  private lastSparkTs = 0;
  private sharedBodyGeo = new THREE.CylinderGeometry(0.16, 0.22, 0.28, 12);
  private sharedHeadGeo = new THREE.SphereGeometry(0.16, 12, 8);
  private sharedTrimGeo = new THREE.TorusGeometry(0.2, 0.025, 6, 14);
  private sharedVisorGeo = new THREE.BoxGeometry(0.2, 0.07, 0.05);
  private sharedSparkGeo = new THREE.TorusGeometry(0.36, 0.04, 6, 16);
  private sharedShadowGeo = new THREE.PlaneGeometry(0.68, 0.68);
  private sharedBodyMat = new THREE.MeshStandardMaterial({
    color: 0xf97316,
    roughness: 0.36,
    metalness: 0.45,
  });
  private sharedTrimMat = new THREE.MeshStandardMaterial({
    color: 0x1e293b,
    roughness: 0.28,
    metalness: 0.72,
  });
  private sharedVisorMat = new THREE.MeshStandardMaterial({
    color: 0xfef08a,
    emissive: 0xf59e0b,
    emissiveIntensity: 1.1,
    roughness: 0.2,
    metalness: 0.15,
  });
  private sharedSparkMat = new THREE.MeshBasicMaterial({
    color: 0x38bdf8,
    transparent: true,
    opacity: 0.78,
    depthWrite: false,
  });
  private sharedShadowMat = new THREE.MeshBasicMaterial({
    map: getRadialGlowTexture('rgba(0, 0, 0, 0.48)'),
    transparent: true,
    opacity: 0.78,
    depthWrite: false,
  });
  private disposables: Array<{ dispose(): void }> = [];

  mount(ctx: PropMountContext): void {
    this.disposables.push(
      this.sharedBodyGeo,
      this.sharedHeadGeo,
      this.sharedTrimGeo,
      this.sharedVisorGeo,
      this.sharedSparkGeo,
      this.sharedShadowGeo,
      this.sharedBodyMat,
      this.sharedTrimMat,
      this.sharedVisorMat,
      this.sharedSparkMat,
      this.sharedShadowMat,
    );
    ctx.root.add(this.group);
  }

  onSnapshot(snapshot: VillageWorldSnapshot): void {
    const visibleHelpers = snapshot.helpers;
    const keepIds = new Set(visibleHelpers.map((h) => h.id));

    for (const [id, c] of this.commuters.entries()) {
      if (!keepIds.has(id)) {
        this.group.remove(c.group);
        this.commuters.delete(id);
      }
    }

    visibleHelpers.forEach((h, idx) => {
      if (this.commuters.has(h.id)) return;
      const g = new THREE.Group();

      const body = new THREE.Mesh(this.sharedBodyGeo, this.sharedBodyMat);
      body.position.y = 0.28;
      const trim = new THREE.Mesh(this.sharedTrimGeo, this.sharedTrimMat);
      trim.rotation.x = Math.PI / 2;
      trim.position.y = 0.22;
      const head = new THREE.Mesh(this.sharedHeadGeo, this.sharedBodyMat);
      head.position.y = 0.5;
      const visor = new THREE.Mesh(this.sharedVisorGeo, this.sharedVisorMat);
      visor.position.set(0, 0.52, 0.14);
      const sparkRing = new THREE.Mesh(this.sharedSparkGeo, this.sharedSparkMat);
      sparkRing.rotation.x = Math.PI / 2;
      sparkRing.position.y = 0.36;
      sparkRing.visible = false;
      const shadow = new THREE.Mesh(this.sharedShadowGeo, this.sharedShadowMat);
      shadow.rotation.x = -Math.PI / 2;
      shadow.position.y = -0.11;
      shadow.userData.noShadowCast = true;

      g.add(body, trim, head, visor, sparkRing, shadow);
      // Place helpers cleanly along the Artisan Quarter central promenade (clear of studios & road)
      const col = idx % 6;
      const row = Math.floor(idx / 6);
      const homeX = ARTISAN_QUARTER_POS.x - 5.5 + col * 2.2;
      const homeZ = ARTISAN_QUARTER_POS.z + (row % 2 === 0 ? -0.45 : 0.45);
      g.position.set(homeX, 0.14, homeZ);
      this.group.add(g);

      this.commuters.set(h.id, {
        id: h.id,
        group: g,
        shadow,
        sparkRing,
        homeX,
        homeZ,
        yaw: 0,
        state: 'at_home',
        progress: 0,
        workTimer: 0,
        phase: idx * 1.1,
      });
    });

    const spark = snapshot.lastHelperSpark;
    if (spark && spark.ts > this.lastSparkTs) {
      this.lastSparkTs = spark.ts;
      const target = this.commuters.get(spark.helperId);
      if (target) {
        target.state = 'to_workshop';
        target.progress = 0;
        target.workTimer = 2.6;
        target.sparkRing.visible = true;
      }
    }
  }

  onEnvironment(_phase: TimeOfDayPhase, _hour: number): void {
    // Visor emissive stays bright day & night
  }

  private sampleRoadPath(
    startX: number,
    startZ: number,
    endX: number,
    endZ: number,
    roadZ: number,
    t: number,
  ): { x: number; z: number; yaw: number; totalLen: number } {
    // Route via Artisan Quarter front gate (-54, -3.7) so commuters never walk through the perimeter wall
    const pts: Array<[number, number]> =
      startX < -40
        ? [
            [startX, startZ],
            [ARTISAN_GATE_POS.x, startZ],
            [ARTISAN_GATE_POS.x, ARTISAN_GATE_POS.z],
            [ARTISAN_GATE_POS.x, roadZ],
            [endX, roadZ],
            [endX, endZ],
          ]
        : [
            [startX, startZ],
            [startX, roadZ],
            [ARTISAN_GATE_POS.x, roadZ],
            [ARTISAN_GATE_POS.x, ARTISAN_GATE_POS.z],
            [ARTISAN_GATE_POS.x, endZ],
            [endX, endZ],
          ];
    const segLens: number[] = [];
    let total = 0;
    for (let i = 0; i < pts.length - 1; i++) {
      const l = Math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]);
      segLens.push(l);
      total += l;
    }
    const safeTotal = Math.max(0.01, total);
    let d = Math.max(0, Math.min(1, t)) * safeTotal;
    for (let i = 0; i < segLens.length; i++) {
      const l = segLens[i];
      if (d <= l || i === segLens.length - 1) {
        const f = l > 0.001 ? Math.min(1, d / l) : 1;
        const dx = pts[i + 1][0] - pts[i][0];
        const dz = pts[i + 1][1] - pts[i][1];
        return {
          x: pts[i][0] + dx * f,
          z: pts[i][1] + dz * f,
          yaw: Math.hypot(dx, dz) > 0.001 ? Math.atan2(dx, dz) : 0,
          totalLen: safeTotal,
        };
      }
      d -= l;
    }
    return { x: endX, z: endZ, yaw: 0, totalLen: safeTotal };
  }

  update(dt: number, elapsed: number, _snapshot: VillageWorldSnapshot): void {
    const safeDt = Math.min(Math.max(dt, 0.001), 0.1);
    const yawBlend = 1 - Math.exp(-10 * safeDt);
    for (const c of this.commuters.values()) {
      if (c.state === 'at_home') {
        // Gentle idle hover on the Artisan Quarter central promenade facing Main Boulevard
        const hoverY = 0.14 + Math.abs(Math.sin(elapsed * 2.2 + c.phase)) * 0.05;
        c.group.position.x = c.homeX + Math.sin(elapsed * 0.6 + c.phase) * 0.35;
        c.group.position.z = c.homeZ;
        c.group.position.y = hoverY;
        c.shadow.position.y = 0.03 - hoverY;
        c.yaw = lerpAngle(c.yaw, 0, yawBlend);
        c.group.rotation.y = c.yaw;
        c.sparkRing.visible = false;
      } else if (c.state === 'to_workshop') {
        const cur = this.sampleRoadPath(
          c.homeX,
          c.homeZ,
          WORKSHOP_DOOR_POS.x,
          WORKSHOP_DOOR_POS.z,
          SOUTH_FOOTPATH_Z,
          c.progress,
        );
        c.progress = Math.min(1, c.progress + (TRAVEL_SPEED_TO_WORKSHOP * safeDt) / cur.totalLen);
        const pt = this.sampleRoadPath(
          c.homeX,
          c.homeZ,
          WORKSHOP_DOOR_POS.x,
          WORKSHOP_DOOR_POS.z,
          SOUTH_FOOTPATH_Z,
          c.progress,
        );
        const hoverY = 0.14 + Math.abs(Math.sin(elapsed * 10)) * 0.06;
        c.group.position.set(pt.x, hoverY, pt.z);
        c.shadow.position.y = 0.03 - hoverY;
        c.yaw = lerpAngle(c.yaw, pt.yaw, yawBlend);
        c.group.rotation.y = c.yaw;
        c.sparkRing.rotation.z += safeDt * 6;
        if (c.progress >= 1) {
          c.state = 'working';
        }
      } else if (c.state === 'working') {
        c.workTimer -= safeDt;
        const hoverY = 0.14 + Math.abs(Math.sin(elapsed * 9)) * 0.06;
        c.group.position.set(WORKSHOP_DOOR_POS.x, hoverY, WORKSHOP_DOOR_POS.z);
        c.shadow.position.y = 0.03 - hoverY;
        c.sparkRing.rotation.z += safeDt * 10;
        if (c.workTimer <= 0) {
          c.state = 'returning';
          c.progress = 0;
        }
      } else if (c.state === 'returning') {
        const cur = this.sampleRoadPath(
          WORKSHOP_DOOR_POS.x,
          WORKSHOP_DOOR_POS.z,
          c.homeX,
          c.homeZ,
          NORTH_FOOTPATH_Z,
          c.progress,
        );
        c.progress = Math.min(1, c.progress + (TRAVEL_SPEED_RETURN * safeDt) / cur.totalLen);
        const pt = this.sampleRoadPath(
          WORKSHOP_DOOR_POS.x,
          WORKSHOP_DOOR_POS.z,
          c.homeX,
          c.homeZ,
          NORTH_FOOTPATH_Z,
          c.progress,
        );
        const hoverY = 0.12 + Math.abs(Math.sin(elapsed * 9)) * 0.05;
        c.group.position.set(pt.x, hoverY, pt.z);
        c.shadow.position.y = 0.03 - hoverY;
        c.yaw = lerpAngle(c.yaw, pt.yaw, yawBlend);
        c.group.rotation.y = c.yaw;
        c.sparkRing.visible = false;
        if (c.progress >= 1) {
          c.state = 'at_home';
        }
      }
    }
  }

  dispose(): void {
    for (const d of this.disposables) d.dispose();
    this.disposables = [];
    this.commuters.clear();
    this.group.clear();
    this.group.removeFromParent();
  }
}

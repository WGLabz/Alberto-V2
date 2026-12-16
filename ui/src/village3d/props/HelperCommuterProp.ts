import * as THREE from 'three';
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

interface HelperCommuter {
  id: string;
  group: THREE.Group;
  sparkRing: THREE.Mesh;
  homeX: number;
  homeZ: number;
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
  private sharedBodyGeo = new THREE.BoxGeometry(0.36, 0.38, 0.32);
  private sharedHeadGeo = new THREE.BoxGeometry(0.28, 0.24, 0.26);
  private sharedVisorGeo = new THREE.BoxGeometry(0.22, 0.08, 0.04);
  private sharedSparkGeo = new THREE.TorusGeometry(0.38, 0.05, 6, 14);
  private sharedBodyMat = new THREE.MeshLambertMaterial({ color: 0xf97316 });
  private sharedVisorMat = new THREE.MeshLambertMaterial({
    color: 0xfacc15,
    emissive: 0xf59e0b,
    emissiveIntensity: 0.9,
  });
  private sharedSparkMat = new THREE.MeshBasicMaterial({
    color: 0x38bdf8,
    transparent: true,
    opacity: 0.85,
  });
  private disposables: Array<{ dispose(): void }> = [];

  mount(ctx: PropMountContext): void {
    this.disposables.push(
      this.sharedBodyGeo,
      this.sharedHeadGeo,
      this.sharedVisorGeo,
      this.sharedSparkGeo,
      this.sharedBodyMat,
      this.sharedVisorMat,
      this.sharedSparkMat,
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
      body.position.y = 0.26;
      const head = new THREE.Mesh(this.sharedHeadGeo, this.sharedBodyMat);
      head.position.y = 0.58;
      const visor = new THREE.Mesh(this.sharedVisorGeo, this.sharedVisorMat);
      visor.position.set(0, 0.59, 0.14);
      const sparkRing = new THREE.Mesh(this.sharedSparkGeo, this.sharedSparkMat);
      sparkRing.rotation.x = Math.PI / 2;
      sparkRing.position.y = 0.42;
      sparkRing.visible = false;

      g.add(body, head, visor, sparkRing);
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
        sparkRing,
        homeX,
        homeZ,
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
  ): { x: number; z: number; yaw: number } {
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
    let d = Math.max(0, Math.min(1, t)) * Math.max(0.01, total);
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
        };
      }
      d -= l;
    }
    return { x: endX, z: endZ, yaw: 0 };
  }

  update(dt: number, elapsed: number, _snapshot: VillageWorldSnapshot): void {
    for (const c of this.commuters.values()) {
      if (c.state === 'at_home') {
        // Gentle idle bob on the Artisan Quarter central promenade facing Main Boulevard
        c.group.position.x = c.homeX + Math.sin(elapsed * 0.6 + c.phase) * 0.35;
        c.group.position.z = c.homeZ;
        c.group.position.y = 0.14 + Math.abs(Math.sin(elapsed * 2.2 + c.phase)) * 0.05;
        c.group.rotation.y = 0;
        c.sparkRing.visible = false;
      } else if (c.state === 'to_workshop') {
        c.progress = Math.min(1, c.progress + dt * 0.42);
        const pt = this.sampleRoadPath(c.homeX, c.homeZ, WORKSHOP_DOOR_POS.x, WORKSHOP_DOOR_POS.z, SOUTH_FOOTPATH_Z, c.progress);
        c.group.position.set(pt.x, 0.1 + Math.abs(Math.sin(elapsed * 12)) * 0.08, pt.z);
        c.group.rotation.y = pt.yaw;
        c.sparkRing.rotation.z += dt * 6;
        if (c.progress >= 1) {
          c.state = 'working';
        }
      } else if (c.state === 'working') {
        c.workTimer -= dt;
        c.group.position.set(WORKSHOP_DOOR_POS.x, 0.1 + Math.abs(Math.sin(elapsed * 10)) * 0.08, WORKSHOP_DOOR_POS.z);
        c.sparkRing.rotation.z += dt * 10;
        if (c.workTimer <= 0) {
          c.state = 'returning';
          c.progress = 0;
        }
      } else if (c.state === 'returning') {
        c.progress = Math.min(1, c.progress + dt * 0.36);
        const pt = this.sampleRoadPath(WORKSHOP_DOOR_POS.x, WORKSHOP_DOOR_POS.z, c.homeX, c.homeZ, NORTH_FOOTPATH_Z, c.progress);
        c.group.position.set(pt.x, 0.08 + Math.abs(Math.sin(elapsed * 10)) * 0.06, pt.z);
        c.group.rotation.y = pt.yaw;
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

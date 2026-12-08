import * as THREE from 'three';
import {
  BOULEVARD_Z,
  EAST_CROSS_ST_X,
  OFFICE_CENTER,
  SOUTH_PARK_LANE_Z,
  UPTOWN_AVE_Z,
  WEST_CROSS_ST_X,
} from './LayoutPlanner';
import {
  ENVIRONMENT_PALETTES,
  getCobblestoneRoadTexture,
  getGrassTexture,
  getPlazaSealTexture,
} from '../engine/LightingTheme';
import type { BuildingSlot, TimeOfDayPhase } from '../types';

export interface TerrainRig {
  group: THREE.Group;
  updateLayout(slots: BuildingSlot[], halfWidthX: number): void;
  setEnvironment(phase: TimeOfDayPhase): void;
  dispose(): void;
}

export function createTerrain(initialPhase: TimeOfDayPhase): TerrainRig {
  const palette = ENVIRONMENT_PALETTES[initialPhase];
  const group = new THREE.Group();
  group.name = 'village-terrain';

  const disposables: Array<{ dispose(): void }> = [];

  // Expansive circular meadow terrain dissolving smoothly into distant fog (never looks squarish!)
  const groundGeo = new THREE.CylinderGeometry(96, 98, 1.1, 36);
  const groundMat = new THREE.MeshLambertMaterial({
    map: getGrassTexture(initialPhase),
  });
  const ground = new THREE.Mesh(groundGeo, groundMat);
  ground.position.set(0, -0.56, -4.5);
  group.add(ground);
  disposables.push(groundGeo, groundMat);

  // Main East-West Natural Cobblestone Village Road (z = 0)
  const roadGeo = new THREE.BoxGeometry(1, 0.08, 3.1);
  const roadMat = new THREE.MeshLambertMaterial({
    map: getCobblestoneRoadTexture(initialPhase),
  });
  const road = new THREE.Mesh(roadGeo, roadMat);
  road.position.set(0, 0.02, BOULEVARD_Z);
  group.add(road);
  disposables.push(roadGeo, roadMat);

  // Natural stone curbs flanking North & South edges of the boulevard
  const curbGeo = new THREE.BoxGeometry(1, 0.13, 0.22);
  const curbMat = new THREE.MeshLambertMaterial({ color: palette.plaza });
  const northCurb = new THREE.Mesh(curbGeo, curbMat);
  northCurb.position.set(0, 0.05, BOULEVARD_Z - 1.62);
  const southCurb = new THREE.Mesh(curbGeo, curbMat);
  southCurb.position.set(0, 0.05, BOULEVARD_Z + 1.62);
  group.add(northCurb, southCurb);
  disposables.push(curbGeo, curbMat);

  // Multi-Road City Grid: Uptown Avenue (North E-W), West & East Cross Streets (N-S), South Park Lane (South E-W)
  const uptownGeo = new THREE.BoxGeometry(52, 0.08, 2.3);
  const uptownAve = new THREE.Mesh(uptownGeo, roadMat);
  uptownAve.position.set(0, 0.02, UPTOWN_AVE_Z);

  const crossStGeo = new THREE.BoxGeometry(2.3, 0.08, 19.2);
  const westCrossSt = new THREE.Mesh(crossStGeo, roadMat);
  westCrossSt.position.set(WEST_CROSS_ST_X, 0.02, 0.2);
  const eastCrossSt = new THREE.Mesh(crossStGeo, roadMat);
  eastCrossSt.position.set(EAST_CROSS_ST_X, 0.02, 0.2);

  const southLaneGeo = new THREE.BoxGeometry(29.8, 0.08, 2.0);
  const southLane = new THREE.Mesh(southLaneGeo, roadMat);
  southLane.position.set(-0.5, 0.02, SOUTH_PARK_LANE_Z);

  // Master Manor Estate Driveway connecting porch (10.2, -9.8) directly onto Uptown Avenue (-8.2)
  const manorDriveGeo = new THREE.BoxGeometry(2.1, 0.08, 2.4);
  const manorDrive = new THREE.Mesh(manorDriveGeo, roadMat);
  manorDrive.position.set(10.2, 0.02, -9.4);

  // Office Campus Entrance Road connecting East Outskirts Office Gate (24.5, -1.65) to Main Boulevard
  const officeDriveGeo = new THREE.BoxGeometry(2.4, 0.08, 2.2);
  const officeDrive = new THREE.Mesh(officeDriveGeo, roadMat);
  officeDrive.position.set(OFFICE_CENTER.x, 0.02, -1.6);

  // Town Square North-South Walkways connecting Uptown Ave <-> Main Boulevard
  const sidePromGeo = new THREE.BoxGeometry(1.25, 0.08, 8.2);
  const westProm = new THREE.Mesh(sidePromGeo, roadMat);
  westProm.position.set(-3.8, 0.02, -4.1);
  const eastProm = new THREE.Mesh(sidePromGeo, roadMat);
  eastProm.position.set(3.8, 0.02, -4.1);
  group.add(uptownAve, westCrossSt, eastCrossSt, southLane, manorDrive, officeDrive, westProm, eastProm);

  // Paved South Community Venue Footpaths connecting Boulevard curb cleanly to Bistro, Bakery, Bookshop, Pool & Playground
  const shortWalkGeo = new THREE.BoxGeometry(1.3, 0.07, 1.8);
  const bistroWalk = new THREE.Mesh(shortWalkGeo, roadMat);
  bistroWalk.position.set(9.4, 0.02, 2.45);
  const bakeryWalk = new THREE.Mesh(shortWalkGeo, roadMat);
  bakeryWalk.position.set(16.4, 0.02, 2.45);
  const bookshopWalk = new THREE.Mesh(shortWalkGeo, roadMat);
  bookshopWalk.position.set(-11.0, 0.02, 2.45);
  // Paved Minion Township entrance road connecting South Park Lane (z = 8.6) -> Township Gateway (z = 10.0)
  const minionGateWalk = new THREE.Mesh(shortWalkGeo, roadMat);
  minionGateWalk.position.set(-2.0, 0.02, 9.45);
  minionGateWalk.scale.x = 1.9;
  // Paved Pool Access Road + Viewing Apron in East Outskirts (x = 21.2)
  const poolWalkGeo = new THREE.BoxGeometry(1.3, 0.07, 2.25);
  const poolWalk = new THREE.Mesh(poolWalkGeo, roadMat);
  poolWalk.position.set(21.2, 0.02, 2.68);
  const poolApronGeo = new THREE.BoxGeometry(3.4, 0.07, 0.65);
  const poolApron = new THREE.Mesh(poolApronGeo, roadMat);
  poolApron.position.set(21.2, 0.02, 3.45);
  // Paved Playground Park Footpath in West Outskirts (x = -20.2)
  const pgWalkGeo = new THREE.BoxGeometry(1.25, 0.07, 2.65);
  const pgWalk = new THREE.Mesh(pgWalkGeo, roadMat);
  pgWalk.position.set(-20.2, 0.02, 2.88);
  group.add(bistroWalk, bakeryWalk, bookshopWalk, minionGateWalk, poolWalk, poolApron, pgWalk);

  // Subtle center lane stripe along Main Boulevard & Uptown Avenue
  const laneGeo = new THREE.BoxGeometry(1, 0.02, 0.08);
  const laneMat = new THREE.MeshLambertMaterial({ color: 0xe2e8f0 });
  const laneLine = new THREE.Mesh(laneGeo, laneMat);
  laneLine.position.set(0, 0.065, BOULEVARD_Z);
  const uptownLaneGeo = new THREE.BoxGeometry(49, 0.02, 0.07);
  const uptownLane = new THREE.Mesh(uptownLaneGeo, laneMat);
  uptownLane.position.set(0, 0.065, UPTOWN_AVE_Z);
  group.add(laneLine, uptownLane);

  // Paved North-West Cinema & North-East Clocktower walkways
  const northWalkGeo = new THREE.BoxGeometry(1.4, 0.07, 1.6);
  const cinemaWalk = new THREE.Mesh(northWalkGeo, roadMat);
  cinemaWalk.position.set(-18.2, 0.02, -2.2);
  const clockWalk = new THREE.Mesh(northWalkGeo, roadMat);
  clockWalk.position.set(17.2, 0.02, -2.2);
  group.add(cinemaWalk, clockWalk);

  // Crisp zebra crosswalk stripes at major intersections & Office Campus Gate
  const stripeGeo = new THREE.BoxGeometry(0.9, 0.02, 0.22);
  const crosswalkXs = [-20.2, -18.2, -14.2, 0, 9.4, 13.2, 17.2, 21.2, OFFICE_CENTER.x];
  const crosswalkMesh = new THREE.InstancedMesh(stripeGeo, laneMat, crosswalkXs.length * 5);
  const cwDummy = new THREE.Object3D();
  let cwIdx = 0;
  for (const cx of crosswalkXs) {
    for (let s = -2; s <= 2; s++) {
      cwDummy.position.set(cx, 0.068, BOULEVARD_Z + s * 0.5);
      cwDummy.updateMatrix();
      crosswalkMesh.setMatrixAt(cwIdx++, cwDummy.matrix);
    }
  }
  crosswalkMesh.instanceMatrix.needsUpdate = true;
  group.add(crosswalkMesh);

  disposables.push(
    uptownGeo,
    crossStGeo,
    southLaneGeo,
    manorDriveGeo,
    officeDriveGeo,
    sidePromGeo,
    shortWalkGeo,
    northWalkGeo,
    poolWalkGeo,
    poolApronGeo,
    pgWalkGeo,
    laneGeo,
    uptownLaneGeo,
    laneMat,
    stripeGeo,
  );

  // Central HQ Square Plaza Pad
  const plazaGeo = new THREE.BoxGeometry(7.2, 0.12, 5.4);
  const plazaMat = new THREE.MeshLambertMaterial({ color: palette.plaza });
  const plaza = new THREE.Mesh(plazaGeo, plazaMat);
  plaza.position.set(OFFICE_CENTER.x, 0.04, OFFICE_CENTER.z);
  group.add(plaza);
  disposables.push(plazaGeo, plazaMat);

  // Etched Plaza Hub Seal Decal
  const sealGeo = new THREE.PlaneGeometry(6.9, 5.1);
  const sealMat = new THREE.MeshBasicMaterial({
    map: getPlazaSealTexture(),
    transparent: true,
    opacity: 0.65,
    depthWrite: false,
  });
  const seal = new THREE.Mesh(sealGeo, sealMat);
  seal.rotation.x = -Math.PI / 2;
  seal.position.set(OFFICE_CENTER.x, 0.11, OFFICE_CENTER.z);
  group.add(seal);
  disposables.push(sealGeo, sealMat);

  // Instanced paved driveways / walkways connecting every agent house & workshop cleanly to the Boulevard curb
  const driveGeo = new THREE.BoxGeometry(1.05, 0.07, 1.0);
  const MAX_DRIVES = 64;
  const drivesMesh = new THREE.InstancedMesh(driveGeo, roadMat, MAX_DRIVES);
  drivesMesh.count = 0;
  group.add(drivesMesh);
  disposables.push(driveGeo);

  const dummy = new THREE.Object3D();

  function updateLayout(slots: BuildingSlot[], _halfWidthX: number) {
    // Main Boulevard terminates cleanly inside the West & East Valley Highway Tunnels (x = ±41)
    const roadLen = 82;
    road.scale.x = roadLen;
    northCurb.scale.x = roadLen;
    southCurb.scale.x = roadLen;
    laneLine.scale.x = roadLen - 2;

    let idx = 0;
    for (const slot of slots) {
      if (slot.kind === 'master' || slot.kind === 'minion' || idx >= MAX_DRIVES) continue;
      const startZ = slot.porchPos.z;
      const endZ =
        startZ < -6.8
          ? UPTOWN_AVE_Z
          : startZ < BOULEVARD_Z
            ? BOULEVARD_Z - 1.55
            : BOULEVARD_Z + 1.55;
      const midZ = (startZ + endZ) * 0.5;
      const len = Math.max(0.8, Math.abs(endZ - startZ) + 0.45);
      const width = slot.id === 'workshop' ? 1.45 : 1.15;
      dummy.position.set(slot.porchPos.x, 0.02, midZ);
      dummy.rotation.set(0, 0, 0);
      dummy.scale.set(width, 1, len);
      dummy.updateMatrix();
      drivesMesh.setMatrixAt(idx++, dummy.matrix);
    }
    drivesMesh.count = idx;
    drivesMesh.instanceMatrix.needsUpdate = true;
  }

  function setEnvironment(phase: TimeOfDayPhase) {
    const p = ENVIRONMENT_PALETTES[phase];
    groundMat.map = getGrassTexture(phase);
    groundMat.needsUpdate = true;
    roadMat.map = getCobblestoneRoadTexture(phase);
    roadMat.needsUpdate = true;
    plazaMat.color.setHex(p.plaza);
    curbMat.color.setHex(p.plaza);
  }

  function dispose() {
    for (const d of disposables) d.dispose();
  }

  return { group, updateLayout, setEnvironment, dispose };
}

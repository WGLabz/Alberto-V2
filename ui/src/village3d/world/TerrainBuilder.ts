import * as THREE from 'three';
import { BOULEVARD_Z, OFFICE_CENTER } from './LayoutPlanner';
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

  // Rectangular terraced village park ground with natural mottled grass texture
  const groundGeo = new THREE.BoxGeometry(1, 1.1, 24);
  const groundMat = new THREE.MeshLambertMaterial({
    map: getGrassTexture(initialPhase),
  });
  const ground = new THREE.Mesh(groundGeo, groundMat);
  ground.position.set(0, -0.56, -2.0);
  group.add(ground);
  disposables.push(groundGeo, groundMat);

  // Subtle underside dark rock plinth
  const plinthGeo = new THREE.BoxGeometry(1, 1.4, 22.4);
  const plinthMat = new THREE.MeshLambertMaterial({ color: palette.groundRim });
  const plinth = new THREE.Mesh(plinthGeo, plinthMat);
  plinth.position.set(0, -1.78, -2.0);
  group.add(plinth);
  disposables.push(plinthGeo, plinthMat);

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

  // North-South Royal Stone Avenue from Master Manor to North Promenade (stops North of Office!)
  const royalGeo = new THREE.BoxGeometry(2.1, 0.08, 3.6);
  const royalAve = new THREE.Mesh(royalGeo, roadMat);
  royalAve.position.set(0, 0.02, -7.8);
  group.add(royalAve);

  // Paved Perimeter Promenade wrapping around Central Office HQ (prevents walking through back/side walls!)
  const northPromGeo = new THREE.BoxGeometry(8.8, 0.08, 1.3);
  const northProm = new THREE.Mesh(northPromGeo, roadMat);
  northProm.position.set(0, 0.02, -6.2);
  const sidePromGeo = new THREE.BoxGeometry(1.25, 0.08, 6.4);
  const westProm = new THREE.Mesh(sidePromGeo, roadMat);
  westProm.position.set(-3.8, 0.02, -3.1);
  const eastProm = new THREE.Mesh(sidePromGeo, roadMat);
  eastProm.position.set(3.8, 0.02, -3.1);
  group.add(northProm, westProm, eastProm);

  // Paved South Community Venue Footpaths connecting Boulevard curb cleanly to Bistro, Bakery, Bookshop, Pool & Playground
  const shortWalkGeo = new THREE.BoxGeometry(1.3, 0.07, 1.8);
  const bistroWalk = new THREE.Mesh(shortWalkGeo, roadMat);
  bistroWalk.position.set(10.8, 0.02, 2.45);
  const bakeryWalk = new THREE.Mesh(shortWalkGeo, roadMat);
  bakeryWalk.position.set(15.0, 0.02, 2.45);
  const bookshopWalk = new THREE.Mesh(shortWalkGeo, roadMat);
  bookshopWalk.position.set(-12.4, 0.02, 2.45);
  // Paved Pool Access Road + Viewing Apron (stops cleanly outside Pool wire fence at z = 3.78!)
  const poolWalkGeo = new THREE.BoxGeometry(1.25, 0.07, 2.15);
  const poolWalk = new THREE.Mesh(poolWalkGeo, roadMat);
  poolWalk.position.set(1.9, 0.02, 2.65);
  const poolApronGeo = new THREE.BoxGeometry(3.4, 0.07, 0.65);
  const poolApron = new THREE.Mesh(poolApronGeo, roadMat);
  poolApron.position.set(1.9, 0.02, 3.4);
  // Playground Footpath at x = -0.65 (cleanly between Mobility Dock maxX=-1.15 and Pool fence minX=+0.18!)
  const pgWalkGeo = new THREE.BoxGeometry(0.95, 0.07, 5.1);
  const pgWalk = new THREE.Mesh(pgWalkGeo, roadMat);
  pgWalk.position.set(-0.65, 0.02, 4.1);
  group.add(bistroWalk, bakeryWalk, bookshopWalk, poolWalk, poolApron, pgWalk);

  // Subtle center lane stripe along the Main Boulevard
  const laneGeo = new THREE.BoxGeometry(1, 0.02, 0.08);
  const laneMat = new THREE.MeshLambertMaterial({ color: 0xe2e8f0 });
  const laneLine = new THREE.Mesh(laneGeo, laneMat);
  laneLine.position.set(0, 0.065, BOULEVARD_Z);
  group.add(laneLine);

  disposables.push(
    royalGeo,
    northPromGeo,
    sidePromGeo,
    shortWalkGeo,
    poolWalkGeo,
    poolApronGeo,
    pgWalkGeo,
    laneGeo,
    laneMat,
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

  function updateLayout(slots: BuildingSlot[], halfWidthX: number) {
    const fullW = halfWidthX * 2;
    ground.scale.x = fullW;
    plinth.scale.x = Math.max(10, fullW - 1.6);
    const roadLen = Math.max(10, fullW - 2.4);
    road.scale.x = roadLen;
    northCurb.scale.x = roadLen;
    southCurb.scale.x = roadLen;
    laneLine.scale.x = Math.max(8, roadLen - 1.5);

    let idx = 0;
    for (const slot of slots) {
      if (slot.kind === 'master' || idx >= MAX_DRIVES) continue;
      const startZ = slot.porchPos.z;
      const endZ = startZ < BOULEVARD_Z ? BOULEVARD_Z - 1.55 : BOULEVARD_Z + 1.55;
      const midZ = (startZ + endZ) * 0.5;
      const len = Math.max(0.8, Math.abs(endZ - startZ) + 0.45);
      const width = slot.id === 'workshop' ? 1.45 : slot.kind === 'minion' ? 0.92 : 1.15;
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
    plinthMat.color.setHex(p.groundRim);
    plazaMat.color.setHex(p.plaza);
    curbMat.color.setHex(p.plaza);
  }

  function dispose() {
    for (const d of disposables) d.dispose();
  }

  return { group, updateLayout, setEnvironment, dispose };
}

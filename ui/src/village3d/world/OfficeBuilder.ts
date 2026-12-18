import * as THREE from 'three';
import {
  ENVIRONMENT_PALETTES,
  createCivicSignTexture,
  createFramedSignMaterials,
  getRadialGlowTexture,
  getSurfaceBumpTexture,
  getSurfaceTexture,
} from '../engine/LightingTheme';
import {
  OFFICE_CENTER,
  OFFICE_FLOORS,
  OFFICE_FLOOR_HEIGHT,
  OFFICE_LOUNGE_FLOOR,
} from './LayoutPlanner';
import { batchStaticMeshes } from '../engine/StaticBatcher';
import type { RaycastHit, TimeOfDayPhase } from '../types';

export interface OfficeRig {
  group: THREE.Group;
  update(
    dt: number,
    elapsed: number,
    workingCount: number,
    hasPackets: boolean,
    activeLiftY?: number | null,
  ): void;
  setEnvironment(phase: TimeOfDayPhase): void;
  dispose(): void;
}

function createOfficeSignTexture(): THREE.CanvasTexture {
  return createCivicSignTexture('CENTRAL HQ', 'MESH HUB · OPERATIONS', '#38BDF8');
}

export function createCentralOffice(initialPhase: TimeOfDayPhase): OfficeRig {
  const group = new THREE.Group();
  group.name = 'central-office';
  group.position.set(OFFICE_CENTER.x, OFFICE_CENTER.y, OFFICE_CENTER.z);

  const hit: RaycastHit = {
    type: 'office',
    id: 'central-office',
    label: 'Central Office HQ',
    subtitle: 'Mesh Hub · Active Workstations',
  };

  const disposables: Array<{ dispose(): void }> = [];

  const baseGeo = new THREE.BoxGeometry(5.2, 0.28, 3.8);
  const baseMat = new THREE.MeshStandardMaterial({
    color: 0x2c384a,
    map: getSurfaceTexture('stone'),
    bumpMap: getSurfaceBumpTexture('stone'),
    bumpScale: 0.02,
    roughness: 0.65,
    metalness: 0.15,
  });
  const base = new THREE.Mesh(baseGeo, baseMat);
  base.position.y = 0.14;
  base.userData.hit = hit;
  group.add(base);

  // Grounded contact AO shadow skirt beneath Central HQ foundation (above y = 0.10 plaza slab)
  const aoGeo = new THREE.PlaneGeometry(6.8, 5.2);
  const aoMat = new THREE.MeshBasicMaterial({
    map: getRadialGlowTexture('rgba(0, 0, 0, 0.56)'),
    transparent: true,
    opacity: 0.9,
    depthWrite: false,
  });
  const aoSkirt = new THREE.Mesh(aoGeo, aoMat);
  aoSkirt.rotation.x = -Math.PI / 2;
  aoSkirt.position.y = 0.106;
  group.add(aoSkirt);
  disposables.push(aoGeo, aoMat);

  const stepGeo = new THREE.BoxGeometry(2.0, 0.14, 0.6);
  const step = new THREE.Mesh(stepGeo, baseMat);
  step.position.set(0, 0.14, 2.15);
  group.add(step);
  disposables.push(baseGeo, baseMat, stepGeo);

  const glowGeo = new THREE.PlaneGeometry(5.8, 4.4);
  const glowMat = new THREE.MeshBasicMaterial({
    map: getRadialGlowTexture('rgba(79, 140, 255, 0.6)'),
    transparent: true,
    opacity: 0.45,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });
  const glow = new THREE.Mesh(glowGeo, glowMat);
  glow.rotation.x = -Math.PI / 2;
  glow.position.y = 0.29;
  group.add(glow);
  disposables.push(glowGeo, glowMat);

  const totalH = OFFICE_FLOORS * OFFICE_FLOOR_HEIGHT;
  const pillarGeo = new THREE.BoxGeometry(0.26, totalH, 0.26);
  const pillarMat = new THREE.MeshStandardMaterial({
    color: 0x475569,
    map: getSurfaceTexture('metal_panel'),
    roughness: 0.38,
    metalness: 0.58,
  });
  const pillarCoords: Array<[number, number]> = [
    [-2.4, -1.7],
    [2.4, -1.7],
    [-2.4, 1.7],
    [2.4, 1.7],
    [-0.95, 1.7],
    [0.95, 1.7],
  ];
  for (const [px, pz] of pillarCoords) {
    const p = new THREE.Mesh(pillarGeo, pillarMat);
    p.position.set(px, 0.28 + totalH * 0.5, pz);
    p.userData.hit = hit;
    group.add(p);
  }
  disposables.push(pillarGeo, pillarMat);

  const slabGeo = new THREE.BoxGeometry(5.15, 0.16, 3.75);
  const floorTrimGeo = new THREE.BoxGeometry(5.32, 0.07, 3.92);
  const backGlassGeo = new THREE.BoxGeometry(4.7, totalH - 0.15, 0.08);
  const glassMat = new THREE.MeshStandardMaterial({
    color: 0x93c5fd,
    transparent: true,
    opacity: 0.34,
    roughness: 0.08,
    metalness: 0.15,
  });
  const backWall = new THREE.Mesh(backGlassGeo, glassMat);
  backWall.position.set(0, 0.28 + totalH * 0.5, -1.7);
  backWall.userData.hit = hit;
  group.add(backWall);

  const sideGlassGeo = new THREE.BoxGeometry(0.08, totalH - 0.15, 3.3);
  const leftWall = new THREE.Mesh(sideGlassGeo, glassMat);
  leftWall.position.set(-2.4, 0.28 + totalH * 0.5, 0);
  leftWall.userData.hit = hit;
  const rightWall = new THREE.Mesh(sideGlassGeo, glassMat);
  rightWall.position.set(2.4, 0.28 + totalH * 0.5, 0);
  rightWall.userData.hit = hit;
  group.add(leftWall, rightWall);

  // Front glass facade on upper floors (keeps ground floor entrance wide open)
  const upperFrontGlassGeo = new THREE.BoxGeometry(4.7, (OFFICE_FLOORS - 1) * OFFICE_FLOOR_HEIGHT - 0.15, 0.08);
  const upperFrontWall = new THREE.Mesh(upperFrontGlassGeo, glassMat);
  upperFrontWall.position.set(0, 0.28 + OFFICE_FLOOR_HEIGHT + ((OFFICE_FLOORS - 1) * OFFICE_FLOOR_HEIGHT) * 0.5, 1.7);
  upperFrontWall.userData.hit = hit;
  group.add(upperFrontWall);

  // Architectural vertical curtain-wall mullions for crisp Neo-Civic glass facade rhythm
  const mullionGeo = new THREE.BoxGeometry(0.06, (OFFICE_FLOORS - 1) * OFFICE_FLOOR_HEIGHT, 0.11);
  for (const mx of [-1.65, -0.55, 0.55, 1.65]) {
    const fm = new THREE.Mesh(mullionGeo, pillarMat);
    fm.position.set(mx, 0.28 + OFFICE_FLOOR_HEIGHT + ((OFFICE_FLOORS - 1) * OFFICE_FLOOR_HEIGHT) * 0.5, 1.72);
    const bm = new THREE.Mesh(mullionGeo, pillarMat);
    bm.position.set(mx, 0.28 + OFFICE_FLOOR_HEIGHT + ((OFFICE_FLOORS - 1) * OFFICE_FLOOR_HEIGHT) * 0.5, -1.72);
    group.add(fm, bm);
  }
  disposables.push(mullionGeo);

  // Corner glass lift shaft + vertical guide rails + animated lift cabin (South-East corner: x = +1.92, z = +1.22)
  const liftX = 1.92;
  const liftZ = 1.22;
  const elevShaftGeo = new THREE.BoxGeometry(0.88, totalH - 0.06, 0.88);
  const elevShaftMat = new THREE.MeshStandardMaterial({
    color: 0x38bdf8,
    transparent: true,
    opacity: 0.16,
    roughness: 0.1,
    metalness: 0.15,
  });
  const elevShaft = new THREE.Mesh(elevShaftGeo, elevShaftMat);
  elevShaft.position.set(liftX, 0.28 + totalH * 0.5, liftZ);
  group.add(elevShaft);

  const railGeo = new THREE.BoxGeometry(0.06, totalH, 0.06);
  const railL = new THREE.Mesh(railGeo, pillarMat);
  railL.position.set(liftX - 0.42, 0.28 + totalH * 0.5, liftZ - 0.42);
  const railR = new THREE.Mesh(railGeo, pillarMat);
  railR.position.set(liftX + 0.42, 0.28 + totalH * 0.5, liftZ - 0.42);
  const railF = new THREE.Mesh(railGeo, pillarMat);
  railF.position.set(liftX + 0.42, 0.28 + totalH * 0.5, liftZ + 0.42);
  group.add(railL, railR, railF);

  const liftCabin = new THREE.Group();
  liftCabin.position.set(liftX, 0.28, liftZ);
  const cabFloorGeo = new THREE.BoxGeometry(0.78, 0.09, 0.78);
  const cabFloorMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.48, metalness: 0.45 });
  const cabFloor = new THREE.Mesh(cabFloorGeo, cabFloorMat);
  cabFloor.position.y = -0.02;
  const cabRoof = new THREE.Mesh(cabFloorGeo, cabFloorMat);
  cabRoof.position.y = 1.66;
  const cabLightGeo = new THREE.BoxGeometry(0.82, 0.07, 0.82);
  const cabLightMat = new THREE.MeshStandardMaterial({
    color: 0x38bdf8,
    emissive: 0x38bdf8,
    emissiveIntensity: 1.2,
    roughness: 0.25,
    metalness: 0.2,
  });
  const cabLight = new THREE.Mesh(cabLightGeo, cabLightMat);
  cabLight.position.y = 1.6;
  const cabEdge = new THREE.Mesh(cabLightGeo, cabLightMat);
  cabEdge.position.y = 0.03;
  // Glass cabin enclosure so the moving elevator car is unmistakable across all 4 floors
  const cabGlassGeo = new THREE.BoxGeometry(0.76, 1.54, 0.76);
  const cabGlassMat = new THREE.MeshStandardMaterial({
    color: 0x7dd3fc,
    transparent: true,
    opacity: 0.26,
    roughness: 0.1,
    metalness: 0.15,
  });
  const cabGlass = new THREE.Mesh(cabGlassGeo, cabGlassMat);
  cabGlass.position.y = 0.82;
  liftCabin.add(cabFloor, cabRoof, cabLight, cabEdge, cabGlass);
  group.add(liftCabin);

  disposables.push(
    slabGeo,
    floorTrimGeo,
    backGlassGeo,
    sideGlassGeo,
    upperFrontGlassGeo,
    elevShaftGeo,
    elevShaftMat,
    railGeo,
    cabFloorGeo,
    cabFloorMat,
    cabLightGeo,
    cabLightMat,
    cabGlassGeo,
    cabGlassMat,
    glassMat,
  );

  const deskGeo = new THREE.BoxGeometry(0.85, 0.52, 0.42);
  const deskMat = new THREE.MeshStandardMaterial({ color: 0x3b485e, roughness: 0.58, metalness: 0.14 });
  const monitorGeo = new THREE.BoxGeometry(0.45, 0.24, 0.06);
  const monitorMat = new THREE.MeshStandardMaterial({
    color: 0x38bdf8,
    emissive: 0x38bdf8,
    emissiveIntensity: 0.65,
    roughness: 0.2,
    metalness: 0.2,
  });
  const deskSpots: Array<[number, number]> = [
    [0, -1.15],
    [-1.55, -1.0],
    [1.55, -1.0],
    [-1.55, 0.25],
    [1.35, 0.05],
  ];
  const chairSeatGeo = new THREE.BoxGeometry(0.42, 0.07, 0.38);
  const chairBackGeo = new THREE.BoxGeometry(0.42, 0.42, 0.07);
  const chairLegGeo = new THREE.CylinderGeometry(0.035, 0.045, 0.26, 6);
  const chairMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.55, metalness: 0.25 });
  const trimMat = new THREE.MeshStandardMaterial({
    color: 0x4f8cff,
    emissive: 0x4f8cff,
    emissiveIntensity: 0.75,
    roughness: 0.28,
    metalness: 0.35,
  });

  // Shared Café & Play Area materials/geometries for the Office Lounge Floor (Floor 2)
  const cafeWoodMat = new THREE.MeshStandardMaterial({
    color: 0x92400e,
    bumpMap: getSurfaceBumpTexture('wood'),
    bumpScale: 0.02,
    roughness: 0.72,
    metalness: 0.05,
  });
  const cafeAccentMat = new THREE.MeshStandardMaterial({
    color: 0xf59e0b,
    emissive: 0xf59e0b,
    emissiveIntensity: 0.9,
    roughness: 0.3,
    metalness: 0.25,
  });
  const playTableMat = new THREE.MeshStandardMaterial({ color: 0x0ea5e9, roughness: 0.45, metalness: 0.1 });
  const playNetMat = new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.85, metalness: 0.0 });
  const arcadeMat = new THREE.MeshStandardMaterial({ color: 0x7c3aed, roughness: 0.42, metalness: 0.22 });
  const arcadeScreenMat = new THREE.MeshStandardMaterial({
    color: 0x22d3ee,
    emissive: 0x22d3ee,
    emissiveIntensity: 1.25,
    roughness: 0.18,
    metalness: 0.15,
  });
  const beanbagMatA = new THREE.MeshStandardMaterial({ color: 0xf43f5e, roughness: 0.88, metalness: 0.0 });
  const beanbagMatB = new THREE.MeshStandardMaterial({ color: 0x10b981, roughness: 0.88, metalness: 0.0 });

  const barGeo = new THREE.BoxGeometry(1.5, 0.52, 0.48);
  const espressoGeo = new THREE.BoxGeometry(0.36, 0.34, 0.28);
  const cafeTableGeo = new THREE.CylinderGeometry(0.34, 0.34, 0.06, 10);
  const cafeLegGeo = new THREE.CylinderGeometry(0.05, 0.07, 0.44, 6);
  const stoolGeo = new THREE.CylinderGeometry(0.14, 0.12, 0.3, 8);
  const pingPongGeo = new THREE.BoxGeometry(1.25, 0.08, 0.72);
  const pingNetGeo = new THREE.BoxGeometry(0.04, 0.14, 0.74);
  const arcadeGeo = new THREE.BoxGeometry(0.46, 1.08, 0.44);
  const arcadeScreenGeo = new THREE.PlaneGeometry(0.34, 0.34);
  const beanbagGeo = new THREE.SphereGeometry(0.28, 8, 6);

  // Crisp white internal LED ceiling panels + soft white floor wash for every office floor
  const ceilingLightGeo = new THREE.BoxGeometry(3.4, 0.05, 0.34);
  const ceilingLightMat = new THREE.MeshStandardMaterial({
    color: 0xffffff,
    emissive: 0xffffff,
    emissiveIntensity: 1.15,
    roughness: 0.2,
    metalness: 0.0,
  });
  const floorWashGeo = new THREE.PlaneGeometry(4.6, 3.3);
  const floorWashMat = new THREE.MeshBasicMaterial({
    map: getRadialGlowTexture('rgba(255, 255, 255, 0.55)'),
    transparent: true,
    opacity: 0.28,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });

  const floorWash = new THREE.InstancedMesh(floorWashGeo, floorWashMat, OFFICE_FLOORS);
  floorWash.userData.noShadowCast = true;
  const workstationCount = (OFFICE_FLOORS - 1) * deskSpots.length;
  const desksInst = new THREE.InstancedMesh(deskGeo, deskMat, workstationCount);
  const monsInst = new THREE.InstancedMesh(monitorGeo, monitorMat, workstationCount);
  const seatsInst = new THREE.InstancedMesh(chairSeatGeo, chairMat, workstationCount);
  const backsInst = new THREE.InstancedMesh(chairBackGeo, chairMat, workstationCount);
  const legsInst = new THREE.InstancedMesh(chairLegGeo, chairMat, workstationCount);
  const wsDummy = new THREE.Object3D();
  let wsIdx = 0;

  // 4 glowing Lift Floor Indicator LED bars on the SE corner lift exterior (G / 1F / 2F / 3F)
  const liftLedGeo = new THREE.BoxGeometry(0.32, 0.1, 0.08);
  const liftLedMats: THREE.MeshStandardMaterial[] = [];

  for (let floor = 0; floor < OFFICE_FLOORS; floor++) {
    const floorY = 0.28 + floor * OFFICE_FLOOR_HEIGHT;
    if (floor > 0) {
      const slab = new THREE.Mesh(slabGeo, baseMat);
      slab.position.set(0, floorY - 0.08, 0);
      slab.userData.hit = hit;
      const fTrim = new THREE.Mesh(floorTrimGeo, floor === OFFICE_LOUNGE_FLOOR ? cafeAccentMat : trimMat);
      fTrim.position.set(0, floorY - 0.08, 0);
      group.add(slab, fTrim);
    }

    // Lift exterior floor indicator LED
    const ledMat = new THREE.MeshStandardMaterial({
      color: 0x334155,
      emissive: 0x38bdf8,
      emissiveIntensity: floor === 0 ? 1.5 : 0.15,
      roughness: 0.3,
      metalness: 0.2,
    });
    const ledBar = new THREE.Mesh(liftLedGeo, ledMat);
    ledBar.position.set(liftX, floorY + 1.85, liftZ + 0.46);
    ledBar.userData.noShadowCast = true;
    group.add(ledBar);
    liftLedMats.push(ledMat);
    disposables.push(ledMat);

    // Twin bright white LED ceiling light strips + instanced white floor wash on every floor
    const ledFront = new THREE.Mesh(ceilingLightGeo, ceilingLightMat);
    ledFront.position.set(-0.2, floorY + OFFICE_FLOOR_HEIGHT - 0.19, 0.45);
    ledFront.userData.noShadowCast = true;
    const ledBack = new THREE.Mesh(ceilingLightGeo, ceilingLightMat);
    ledBack.position.set(-0.2, floorY + OFFICE_FLOOR_HEIGHT - 0.19, -0.85);
    ledBack.userData.noShadowCast = true;
    group.add(ledFront, ledBack);

    wsDummy.position.set(0, floorY + 0.015, 0);
    wsDummy.rotation.set(-Math.PI / 2, 0, 0);
    wsDummy.updateMatrix();
    floorWash.setMatrixAt(floor, wsDummy.matrix);
    wsDummy.rotation.set(0, 0, 0);

    if (floor === OFFICE_LOUNGE_FLOOR) {
      // West Wing: Office Café (espresso bar, coffee machine, 2 round café tables & stools)
      const bar = new THREE.Mesh(barGeo, cafeWoodMat);
      bar.position.set(-1.45, floorY + 0.26, -1.25);
      const espresso = new THREE.Mesh(espressoGeo, chairMat);
      espresso.position.set(-1.45, floorY + 0.69, -1.28);
      const cafeGlow = new THREE.Mesh(cabLightGeo, cafeAccentMat);
      cafeGlow.position.set(-1.45, floorY + 2.18, -0.2);
      cafeGlow.userData.noShadowCast = true;
      group.add(bar, espresso, cafeGlow);

      for (const [tx, tz] of [
        [-1.7, 0.05],
        [-1.15, 0.85],
      ]) {
        const top = new THREE.Mesh(cafeTableGeo, cafeWoodMat);
        top.position.set(tx, floorY + 0.46, tz);
        const tLeg = new THREE.Mesh(cafeLegGeo, chairMat);
        tLeg.position.set(tx, floorY + 0.22, tz);
        const s1 = new THREE.Mesh(stoolGeo, cafeAccentMat);
        s1.position.set(tx - 0.42, floorY + 0.15, tz);
        const s2 = new THREE.Mesh(stoolGeo, cafeAccentMat);
        s2.position.set(tx + 0.42, floorY + 0.15, tz);
        group.add(top, tLeg, s1, s2);
      }

      // East Wing: Office Play Area (ping-pong table, neon arcade cabinet, lounge beanbags)
      const ppTop = new THREE.Mesh(pingPongGeo, playTableMat);
      ppTop.position.set(1.42, floorY + 0.46, 0.18);
      const ppLeg = new THREE.Mesh(cafeLegGeo, chairMat);
      ppLeg.position.set(1.42, floorY + 0.22, 0.18);
      const ppNet = new THREE.Mesh(pingNetGeo, playNetMat);
      ppNet.position.set(1.42, floorY + 0.56, 0.18);
      group.add(ppTop, ppLeg, ppNet);

      const arcade = new THREE.Mesh(arcadeGeo, arcadeMat);
      arcade.position.set(1.78, floorY + 0.54, -1.25);
      const screen = new THREE.Mesh(arcadeScreenGeo, arcadeScreenMat);
      screen.position.set(1.78, floorY + 0.78, -1.02);
      const bb1 = new THREE.Mesh(beanbagGeo, beanbagMatA);
      bb1.scale.set(1.15, 0.68, 1.15);
      bb1.position.set(1.05, floorY + 0.18, -1.05);
      const bb2 = new THREE.Mesh(beanbagGeo, beanbagMatB);
      bb2.scale.set(1.15, 0.68, 1.15);
      bb2.position.set(0.55, floorY + 0.18, 1.05);
      group.add(arcade, screen, bb1, bb2);
      continue;
    }

    for (const [dx, dz] of deskSpots) {
      wsDummy.position.set(dx, floorY + 0.26, dz);
      wsDummy.updateMatrix();
      desksInst.setMatrixAt(wsIdx, wsDummy.matrix);

      wsDummy.position.set(dx, floorY + 0.64, dz - 0.1);
      wsDummy.updateMatrix();
      monsInst.setMatrixAt(wsIdx, wsDummy.matrix);

      wsDummy.position.set(dx, floorY + 0.28, dz + 0.4);
      wsDummy.updateMatrix();
      seatsInst.setMatrixAt(wsIdx, wsDummy.matrix);

      wsDummy.position.set(dx, floorY + 0.5, dz + 0.57);
      wsDummy.updateMatrix();
      backsInst.setMatrixAt(wsIdx, wsDummy.matrix);

      wsDummy.position.set(dx, floorY + 0.13, dz + 0.4);
      wsDummy.updateMatrix();
      legsInst.setMatrixAt(wsIdx, wsDummy.matrix);

      wsIdx++;
    }
  }
  for (const m of [floorWash, desksInst, monsInst, seatsInst, backsInst, legsInst]) {
    m.instanceMatrix.needsUpdate = true;
    group.add(m);
  }
  disposables.push(
    liftLedGeo,
    floorWash,
    desksInst,
    monsInst,
    seatsInst,
    backsInst,
    legsInst,
  );
  disposables.push(
    cafeWoodMat,
    cafeAccentMat,
    playTableMat,
    playNetMat,
    arcadeMat,
    arcadeScreenMat,
    beanbagMatA,
    beanbagMatB,
    barGeo,
    espressoGeo,
    cafeTableGeo,
    cafeLegGeo,
    stoolGeo,
    pingPongGeo,
    pingNetGeo,
    arcadeGeo,
    arcadeScreenGeo,
    beanbagGeo,
    ceilingLightGeo,
    ceilingLightMat,
    floorWashGeo,
    floorWashMat,
  );
  disposables.push(
    deskGeo,
    deskMat,
    monitorGeo,
    monitorMat,
    chairSeatGeo,
    chairBackGeo,
    chairLegGeo,
    chairMat,
  );

  // Office Campus Perimeter Boundary Wall & Fence (open front gate at z = +2.45, x ∈ [-1.2, +1.2])
  const boundCurbMat = new THREE.MeshStandardMaterial({
    color: 0x475569,
    map: getSurfaceTexture('stone'),
    bumpMap: getSurfaceBumpTexture('stone'),
    bumpScale: 0.02,
    roughness: 0.78,
    metalness: 0.08,
  });
  const boundRailMat = new THREE.MeshStandardMaterial({
    color: 0x1e293b,
    roughness: 0.36,
    metalness: 0.65,
  });
  const gateGlowMat = new THREE.MeshStandardMaterial({
    color: 0x38bdf8,
    emissive: 0x38bdf8,
    emissiveIntensity: 1.0,
    roughness: 0.25,
    metalness: 0.2,
  });
  const backCurbGeo = new THREE.BoxGeometry(7.2, 0.24, 0.16);
  const sideCurbGeo = new THREE.BoxGeometry(0.16, 0.24, 5.2);
  const frontCurbGeo = new THREE.BoxGeometry(2.3, 0.24, 0.16);
  const backRailGeo = new THREE.BoxGeometry(7.2, 0.06, 0.06);
  const sideRailGeo = new THREE.BoxGeometry(0.06, 0.06, 5.2);
  const frontRailGeo = new THREE.BoxGeometry(2.3, 0.06, 0.06);
  const fencePostGeo = new THREE.BoxGeometry(0.06, 0.42, 0.06);
  const gatePostGeo = new THREE.BoxGeometry(0.22, 0.95, 0.22);
  const gateCapGeo = new THREE.BoxGeometry(0.26, 0.12, 0.26);

  // Back & side perimeter walls + top security rail
  const bCurb = new THREE.Mesh(backCurbGeo, boundCurbMat);
  bCurb.position.set(0, 0.12, -2.55);
  const bRail = new THREE.Mesh(backRailGeo, boundRailMat);
  bRail.position.set(0, 0.62, -2.55);
  const lCurb = new THREE.Mesh(sideCurbGeo, boundCurbMat);
  lCurb.position.set(-3.55, 0.12, 0);
  const lRail = new THREE.Mesh(sideRailGeo, boundRailMat);
  lRail.position.set(-3.55, 0.62, 0);
  const rCurb = new THREE.Mesh(sideCurbGeo, boundCurbMat);
  rCurb.position.set(3.55, 0.12, 0);
  const rRail = new THREE.Mesh(sideRailGeo, boundRailMat);
  rRail.position.set(3.55, 0.62, 0);
  // Front perimeter flanking open entrance gate
  const fCurbL = new THREE.Mesh(frontCurbGeo, boundCurbMat);
  fCurbL.position.set(-2.4, 0.12, 2.55);
  const fRailL = new THREE.Mesh(frontRailGeo, boundRailMat);
  fRailL.position.set(-2.4, 0.62, 2.55);
  const fCurbR = new THREE.Mesh(frontCurbGeo, boundCurbMat);
  fCurbR.position.set(2.4, 0.12, 2.55);
  const fRailR = new THREE.Mesh(frontRailGeo, boundRailMat);
  fRailR.position.set(2.4, 0.62, 2.55);

  // Vertical steel balusters supporting all perimeter security rails
  const fencePostCoords: Array<[number, number]> = [
    [-3.55, -2.55], [-2.4, -2.55], [-1.2, -2.55], [0, -2.55], [1.2, -2.55], [2.4, -2.55], [3.55, -2.55],
    [-3.55, -1.3], [-3.55, 0], [-3.55, 1.3], [-3.55, 2.55],
    [3.55, -1.3], [3.55, 0], [3.55, 1.3], [3.55, 2.55],
    [-2.4, 2.55], [2.4, 2.55],
  ];
  for (const [fx, fz] of fencePostCoords) {
    const post = new THREE.Mesh(fencePostGeo, boundRailMat);
    post.position.set(fx, 0.41, fz);
    group.add(post);
  }

  // Twin illuminated front entrance gate pillars
  const gPostL = new THREE.Mesh(gatePostGeo, boundRailMat);
  gPostL.position.set(-1.25, 0.48, 2.55);
  const gCapL = new THREE.Mesh(gateCapGeo, gateGlowMat);
  gCapL.position.set(-1.25, 1.0, 2.55);
  const gPostR = new THREE.Mesh(gatePostGeo, boundRailMat);
  gPostR.position.set(1.25, 0.48, 2.55);
  const gCapR = new THREE.Mesh(gateCapGeo, gateGlowMat);
  gCapR.position.set(1.25, 1.0, 2.55);
  group.add(
    bCurb,
    bRail,
    lCurb,
    lRail,
    rCurb,
    rRail,
    fCurbL,
    fRailL,
    fCurbR,
    fRailR,
    gPostL,
    gCapL,
    gPostR,
    gCapR,
  );
  disposables.push(
    boundCurbMat,
    boundRailMat,
    gateGlowMat,
    backCurbGeo,
    sideCurbGeo,
    frontCurbGeo,
    backRailGeo,
    sideRailGeo,
    frontRailGeo,
    fencePostGeo,
    gatePostGeo,
    gateCapGeo,
  );

  // Front-curb Bike & E-Scooter Parking Racks right outside the Office Campus front gate (raised cleanly above y = 0.10 plaza slab)
  const rackPadGeo = new THREE.BoxGeometry(1.1, 0.06, 0.9);
  const rackPadMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.78, metalness: 0.12 });
  const rackBarGeo = new THREE.BoxGeometry(0.95, 0.05, 0.05);
  const rackBarMat = new THREE.MeshStandardMaterial({ color: 0x38bdf8, roughness: 0.3, metalness: 0.6 });
  const rackPostGeo = new THREE.CylinderGeometry(0.025, 0.025, 0.3, 6);
  for (const rx of [-2.0, 2.0]) {
    const pad = new THREE.Mesh(rackPadGeo, rackPadMat);
    pad.position.set(rx, 0.132, 2.1);
    const bar = new THREE.Mesh(rackBarGeo, rackBarMat);
    bar.position.set(rx, 0.42, 1.88);
    const pL = new THREE.Mesh(rackPostGeo, rackBarMat);
    pL.position.set(rx - 0.42, 0.27, 1.88);
    const pR = new THREE.Mesh(rackPostGeo, rackBarMat);
    pR.position.set(rx + 0.42, 0.27, 1.88);
    group.add(pad, bar, pL, pR);
  }
  disposables.push(rackPadGeo, rackPadMat, rackBarGeo, rackBarMat, rackPostGeo);

  const holoGeo = new THREE.TorusGeometry(0.65, 0.035, 8, 24);
  const holoMat = new THREE.MeshBasicMaterial({
    color: 0x38bdf8,
    transparent: true,
    opacity: 0.5,
  });
  const holoRing = new THREE.Mesh(holoGeo, holoMat);
  holoRing.position.set(0, 1.85, 0);
  group.add(holoRing);
  disposables.push(holoGeo, holoMat);

  const roofY = 0.28 + totalH + 0.15;
  const roofGeo = new THREE.BoxGeometry(5.55, 0.3, 4.15);
  const roofMat = new THREE.MeshStandardMaterial({
    color: 0x1e293b,
    map: getSurfaceTexture('metal_panel'),
    roughness: 0.42,
    metalness: 0.55,
  });
  const roof = new THREE.Mesh(roofGeo, roofMat);
  roof.position.y = roofY;
  roof.userData.hit = hit;
  group.add(roof);

  // Architectural rooftop solar louver deck
  const solarGeo = new THREE.BoxGeometry(2.8, 0.08, 2.2);
  const solarMat = new THREE.MeshStandardMaterial({
    color: 0x0f172a,
    roughness: 0.22,
    metalness: 0.72,
  });
  const solarPanel = new THREE.Mesh(solarGeo, solarMat);
  solarPanel.position.set(-0.85, roofY + 0.24, -0.2);
  solarPanel.rotation.x = 0.14;
  group.add(solarPanel);
  disposables.push(roofGeo, roofMat, solarGeo, solarMat);

  const trimGeo = new THREE.BoxGeometry(5.65, 0.09, 4.25);
  const trim = new THREE.Mesh(trimGeo, trimMat);
  trim.position.y = roofY + 0.16;
  group.add(trim);
  disposables.push(trimGeo, trimMat);

  const signTex = createOfficeSignTexture();
  const signGeo = new THREE.BoxGeometry(2.35, 0.56, 0.1);
  const signMat = new THREE.MeshBasicMaterial({ map: signTex });
  const signFrameMat = new THREE.MeshStandardMaterial({
    color: 0x1e293b,
    roughness: 0.38,
    metalness: 0.62,
  });
  const sign = new THREE.Mesh(signGeo, createFramedSignMaterials(signMat, signFrameMat));
  sign.position.set(0, roofY + 0.52, 1.98);
  sign.userData.hit = hit;
  const signStrutGeo = new THREE.BoxGeometry(0.08, 0.36, 0.08);
  const signStrutL = new THREE.Mesh(signStrutGeo, signFrameMat);
  signStrutL.position.set(-0.82, roofY + 0.24, 1.98);
  const signStrutR = new THREE.Mesh(signStrutGeo, signFrameMat);
  signStrutR.position.set(0.82, roofY + 0.24, 1.98);
  group.add(sign, signStrutL, signStrutR);
  disposables.push(signTex, signGeo, signMat, signFrameMat, signStrutGeo);

  const radarPivot = new THREE.Group();
  radarPivot.position.set(1.65, roofY + 0.24, -0.75);
  const mastGeo = new THREE.CylinderGeometry(0.08, 0.11, 0.65, 8);
  const mastMat = new THREE.MeshStandardMaterial({ color: 0x94a3b8, roughness: 0.35, metalness: 0.65 });
  const mast = new THREE.Mesh(mastGeo, mastMat);
  mast.position.y = 0.32;
  radarPivot.add(mast);

  const dishGeo = new THREE.ConeGeometry(0.55, 0.3, 12, 1, true);
  const dishMat = new THREE.MeshStandardMaterial({
    color: 0xe2e8f0,
    roughness: 0.32,
    metalness: 0.55,
    side: THREE.DoubleSide,
  });
  const dish = new THREE.Mesh(dishGeo, dishMat);
  dish.position.set(0, 0.72, 0.12);
  dish.rotation.x = Math.PI * 0.35;
  radarPivot.add(dish);

  const tipGeo = new THREE.SphereGeometry(0.1, 8, 8);
  const tipMat = new THREE.MeshStandardMaterial({
    color: 0x38bdf8,
    emissive: 0x38bdf8,
    emissiveIntensity: 1.2,
    roughness: 0.2,
    metalness: 0.2,
  });
  const tip = new THREE.Mesh(tipGeo, tipMat);
  tip.position.set(0, 0.78, 0.22);
  radarPivot.add(tip);
  group.add(radarPivot);
  disposables.push(mastGeo, mastMat, dishGeo, dishMat, tipGeo, tipMat);

  const crystalGeo = new THREE.OctahedronGeometry(0.32, 0);
  const crystalMat = new THREE.MeshStandardMaterial({
    color: 0x4f8cff,
    emissive: 0x4f8cff,
    emissiveIntensity: 0.95,
    roughness: 0.18,
    metalness: 0.35,
  });
  const crystalBaseY = roofY + 0.7;
  const crystal = new THREE.Mesh(crystalGeo, crystalMat);
  crystal.position.set(-1.65, crystalBaseY, -0.7);
  group.add(crystal);
  disposables.push(crystalGeo, crystalMat);

  let currentPhase: TimeOfDayPhase = initialPhase;

  function setEnvironment(phase: TimeOfDayPhase) {
    currentPhase = phase;
    const isDark = ENVIRONMENT_PALETTES[phase].isDarkSky;
    const isEvening = phase === 'dusk';
    const isNight = phase === 'night';
    baseMat.color.setHex(isDark ? 0x2c384a : 0xdbe2ea);
    roofMat.color.setHex(isDark ? 0x1e293b : 0x334155);
    pillarMat.color.setHex(isDark ? 0x43536b : 0x64748b);
    deskMat.color.setHex(isDark ? 0x3b485e : 0x94a3b8);
    glassMat.opacity = isDark ? 0.26 : 0.34;
    // Evening: brightly lit office; Night: powered down to dim security lighting unless agents are working
    ceilingLightMat.emissiveIntensity = isEvening ? 1.75 : isNight ? 0.18 : 0.95;
    floorWashMat.opacity = isEvening ? 0.42 : isNight ? 0.06 : 0.16;
  }
  setEnvironment(initialPhase);

  // Batch repeated static frame pillars, rails, perimeter fence & lounge furniture
  const batchedOffice = batchStaticMeshes(group, [liftCabin, radarPivot, crystal, holoRing]);
  disposables.push(...batchedOffice.instancedMeshes);

  function update(
    dt: number,
    elapsed: number,
    workingCount: number,
    hasPackets: boolean,
    activeLiftY: number | null = null,
  ) {
    const busy = workingCount > 0 || hasPackets;
    if (currentPhase === 'night') {
      ceilingLightMat.emissiveIntensity = busy ? 1.55 : 0.18;
      floorWashMat.opacity = busy ? 0.34 : 0.06;
    }
    const targetLiftY = activeLiftY !== null ? activeLiftY : 0.28;
    liftCabin.position.y += (targetLiftY - liftCabin.position.y) * Math.min(1, dt * 16);
    cabLightMat.color.setHex(activeLiftY !== null ? 0xfbbf24 : 0x38bdf8);
    cabLightMat.emissive.setHex(activeLiftY !== null ? 0xfbbf24 : 0x38bdf8);
    cabLightMat.emissiveIntensity = activeLiftY !== null ? 2.1 : 0.7;
    cabGlassMat.opacity = activeLiftY !== null ? 0.38 : 0.22;
    const currentFloor = Math.max(
      0,
      Math.min(OFFICE_FLOORS - 1, Math.round((liftCabin.position.y - 0.28) / OFFICE_FLOOR_HEIGHT)),
    );
    for (let f = 0; f < liftLedMats.length; f++) {
      const active = f === currentFloor;
      liftLedMats[f].emissive.setHex(active && activeLiftY !== null ? 0xfbbf24 : 0x38bdf8);
      liftLedMats[f].emissiveIntensity = active ? 1.8 : 0.15;
    }
    radarPivot.rotation.y += dt * (busy ? 3.4 : 0.65);
    crystal.rotation.y += dt * (busy ? 2.4 : 0.7);
    crystal.position.y = crystalBaseY + Math.sin(elapsed * (busy ? 3.5 : 1.8)) * 0.12;
    holoRing.rotation.x = Math.PI * 0.32 + Math.sin(elapsed * 1.4) * 0.2;
    holoRing.rotation.y += dt * (busy ? 2.6 : 0.6);
    holoMat.opacity = busy ? 0.85 : 0.25;
    glowMat.opacity = busy ? 0.72 + Math.sin(elapsed * 4) * 0.14 : 0.34;
    trimMat.emissiveIntensity = hasPackets
      ? 1.55 + Math.sin(elapsed * 8) * 0.35
      : busy
        ? 1.25
        : 0.55;
    monitorMat.emissiveIntensity = busy ? 1.25 : 0.45;
  }

  function dispose() {
    for (const d of disposables) d.dispose();
  }

  return { group, update, setEnvironment, dispose };
}

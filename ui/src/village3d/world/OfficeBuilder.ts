import * as THREE from 'three';
import {
  ENVIRONMENT_PALETTES,
  getRadialGlowTexture,
  getSurfaceTexture,
} from '../engine/LightingTheme';
import { OFFICE_CENTER } from './LayoutPlanner';
import type { RaycastHit, TimeOfDayPhase } from '../types';

export interface OfficeRig {
  group: THREE.Group;
  update(dt: number, elapsed: number, workingCount: number, hasPackets: boolean): void;
  setEnvironment(phase: TimeOfDayPhase): void;
  dispose(): void;
}

function createOfficeSignTexture(): THREE.CanvasTexture {
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 64;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.fillStyle = '#0F172A';
    ctx.fillRect(0, 0, 256, 64);
    ctx.strokeStyle = '#38BDF8';
    ctx.lineWidth = 4;
    ctx.strokeRect(4, 4, 248, 56);
    ctx.fillStyle = '#E2E8F0';
    ctx.font = 'bold 26px ui-monospace, monospace';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText('CENTRAL HQ', 128, 34);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.minFilter = THREE.LinearFilter;
  tex.needsUpdate = true;
  return tex;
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
  const baseMat = new THREE.MeshLambertMaterial({
    color: 0x2c384a,
    map: getSurfaceTexture('stone'),
  });
  const base = new THREE.Mesh(baseGeo, baseMat);
  base.position.y = 0.14;
  base.userData.hit = hit;
  group.add(base);

  const stepGeo = new THREE.BoxGeometry(2.0, 0.14, 0.6);
  const step = new THREE.Mesh(stepGeo, baseMat);
  step.position.set(0, 0.07, 2.15);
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

  const pillarGeo = new THREE.BoxGeometry(0.26, 2.25, 0.26);
  const pillarMat = new THREE.MeshLambertMaterial({
    color: 0x43536b,
    map: getSurfaceTexture('metal_panel'),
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
    p.position.set(px, 1.4, pz);
    p.userData.hit = hit;
    group.add(p);
  }
  disposables.push(pillarGeo, pillarMat);

  const backGlassGeo = new THREE.BoxGeometry(4.7, 2.0, 0.08);
  const glassMat = new THREE.MeshLambertMaterial({
    color: 0x60a5fa,
    transparent: true,
    opacity: 0.22,
  });
  const backWall = new THREE.Mesh(backGlassGeo, glassMat);
  backWall.position.set(0, 1.3, -1.7);
  backWall.userData.hit = hit;
  group.add(backWall);

  const sideGlassGeo = new THREE.BoxGeometry(0.08, 2.0, 3.3);
  const leftWall = new THREE.Mesh(sideGlassGeo, glassMat);
  leftWall.position.set(-2.4, 1.3, 0);
  leftWall.userData.hit = hit;
  const rightWall = new THREE.Mesh(sideGlassGeo, glassMat);
  rightWall.position.set(2.4, 1.3, 0);
  rightWall.userData.hit = hit;
  group.add(leftWall, rightWall);
  disposables.push(backGlassGeo, sideGlassGeo, glassMat);

  const deskGeo = new THREE.BoxGeometry(0.85, 0.32, 0.42);
  const deskMat = new THREE.MeshLambertMaterial({ color: 0x3b485e });
  const monitorGeo = new THREE.BoxGeometry(0.45, 0.24, 0.06);
  const monitorMat = new THREE.MeshLambertMaterial({
    color: 0x38bdf8,
    emissive: 0x38bdf8,
    emissiveIntensity: 0.65,
  });
  const deskSpots: Array<[number, number]> = [
    [0, -1.15],
    [-1.55, -1.0],
    [1.55, -1.0],
    [-1.55, 0.25],
    [1.55, 0.25],
  ];
  const chairSeatGeo = new THREE.BoxGeometry(0.42, 0.07, 0.38);
  const chairBackGeo = new THREE.BoxGeometry(0.42, 0.42, 0.07);
  const chairLegGeo = new THREE.CylinderGeometry(0.035, 0.045, 0.26, 6);
  const chairMat = new THREE.MeshLambertMaterial({ color: 0x1e293b });
  for (const [dx, dz] of deskSpots) {
    const desk = new THREE.Mesh(deskGeo, deskMat);
    desk.position.set(dx, 0.44, dz);
    group.add(desk);

    const mon = new THREE.Mesh(monitorGeo, monitorMat);
    mon.position.set(dx, 0.72, dz - 0.1);
    group.add(mon);

    // Office swivel chair positioned behind desk (facing North toward monitor)
    const seat = new THREE.Mesh(chairSeatGeo, chairMat);
    seat.position.set(dx, 0.56, dz + 0.4);
    const back = new THREE.Mesh(chairBackGeo, chairMat);
    back.position.set(dx, 0.78, dz + 0.57);
    const leg = new THREE.Mesh(chairLegGeo, chairMat);
    leg.position.set(dx, 0.41, dz + 0.4);
    group.add(seat, back, leg);
  }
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
  const boundCurbMat = new THREE.MeshLambertMaterial({
    color: 0x475569,
    map: getSurfaceTexture('stone'),
  });
  const boundRailMat = new THREE.MeshLambertMaterial({ color: 0x1e293b });
  const gateGlowMat = new THREE.MeshLambertMaterial({
    color: 0x38bdf8,
    emissive: 0x38bdf8,
    emissiveIntensity: 1.0,
  });
  const backCurbGeo = new THREE.BoxGeometry(7.2, 0.24, 0.16);
  const sideCurbGeo = new THREE.BoxGeometry(0.16, 0.24, 5.2);
  const frontCurbGeo = new THREE.BoxGeometry(2.3, 0.24, 0.16);
  const backRailGeo = new THREE.BoxGeometry(7.2, 0.06, 0.06);
  const sideRailGeo = new THREE.BoxGeometry(0.06, 0.06, 5.2);
  const frontRailGeo = new THREE.BoxGeometry(2.3, 0.06, 0.06);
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
    gatePostGeo,
    gateCapGeo,
  );

  // Front-curb Bike & E-Scooter Parking Racks right outside the Office Campus front gate
  const rackPadGeo = new THREE.BoxGeometry(1.1, 0.06, 0.9);
  const rackPadMat = new THREE.MeshLambertMaterial({ color: 0x334155 });
  const rackBarGeo = new THREE.BoxGeometry(0.95, 0.05, 0.05);
  const rackBarMat = new THREE.MeshLambertMaterial({ color: 0x38bdf8 });
  const rackPostGeo = new THREE.CylinderGeometry(0.025, 0.025, 0.3, 6);
  for (const rx of [-2.0, 2.0]) {
    const pad = new THREE.Mesh(rackPadGeo, rackPadMat);
    pad.position.set(rx, 0.03, 2.95);
    const bar = new THREE.Mesh(rackBarGeo, rackBarMat);
    bar.position.set(rx, 0.32, 2.68);
    const pL = new THREE.Mesh(rackPostGeo, rackBarMat);
    pL.position.set(rx - 0.42, 0.17, 2.68);
    const pR = new THREE.Mesh(rackPostGeo, rackBarMat);
    pR.position.set(rx + 0.42, 0.17, 2.68);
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

  const roofGeo = new THREE.BoxGeometry(5.55, 0.3, 4.15);
  const roofMat = new THREE.MeshLambertMaterial({
    color: 0x1e293b,
    map: getSurfaceTexture('metal_panel'),
  });
  const roof = new THREE.Mesh(roofGeo, roofMat);
  roof.position.y = 2.6;
  roof.userData.hit = hit;
  group.add(roof);
  disposables.push(roofGeo, roofMat);

  const trimGeo = new THREE.BoxGeometry(5.65, 0.09, 4.25);
  const trimMat = new THREE.MeshLambertMaterial({
    color: 0x4f8cff,
    emissive: 0x4f8cff,
    emissiveIntensity: 0.75,
  });
  const trim = new THREE.Mesh(trimGeo, trimMat);
  trim.position.y = 2.76;
  group.add(trim);
  disposables.push(trimGeo, trimMat);

  const signTex = createOfficeSignTexture();
  const signGeo = new THREE.PlaneGeometry(2.35, 0.56);
  const signMat = new THREE.MeshBasicMaterial({ map: signTex });
  const sign = new THREE.Mesh(signGeo, signMat);
  sign.position.set(0, 3.06, 1.98);
  sign.userData.hit = hit;
  group.add(sign);
  disposables.push(signTex, signGeo, signMat);

  const radarPivot = new THREE.Group();
  radarPivot.position.set(1.65, 2.84, -0.75);
  const mastGeo = new THREE.CylinderGeometry(0.08, 0.11, 0.65, 8);
  const mastMat = new THREE.MeshLambertMaterial({ color: 0x94a3b8 });
  const mast = new THREE.Mesh(mastGeo, mastMat);
  mast.position.y = 0.32;
  radarPivot.add(mast);

  const dishGeo = new THREE.ConeGeometry(0.55, 0.3, 12, 1, true);
  const dishMat = new THREE.MeshLambertMaterial({
    color: 0xe2e8f0,
    side: THREE.DoubleSide,
  });
  const dish = new THREE.Mesh(dishGeo, dishMat);
  dish.position.set(0, 0.72, 0.12);
  dish.rotation.x = Math.PI * 0.35;
  radarPivot.add(dish);

  const tipGeo = new THREE.SphereGeometry(0.1, 8, 8);
  const tipMat = new THREE.MeshLambertMaterial({
    color: 0x38bdf8,
    emissive: 0x38bdf8,
    emissiveIntensity: 1.2,
  });
  const tip = new THREE.Mesh(tipGeo, tipMat);
  tip.position.set(0, 0.78, 0.22);
  radarPivot.add(tip);
  group.add(radarPivot);
  disposables.push(mastGeo, mastMat, dishGeo, dishMat, tipGeo, tipMat);

  const crystalGeo = new THREE.OctahedronGeometry(0.32, 0);
  const crystalMat = new THREE.MeshLambertMaterial({
    color: 0x4f8cff,
    emissive: 0x4f8cff,
    emissiveIntensity: 0.95,
  });
  const crystal = new THREE.Mesh(crystalGeo, crystalMat);
  crystal.position.set(-1.65, 3.3, -0.7);
  group.add(crystal);
  disposables.push(crystalGeo, crystalMat);

  function setEnvironment(phase: TimeOfDayPhase) {
    const isDark = ENVIRONMENT_PALETTES[phase].isDarkSky;
    baseMat.color.setHex(isDark ? 0x2c384a : 0xdbe2ea);
    roofMat.color.setHex(isDark ? 0x1e293b : 0x334155);
    pillarMat.color.setHex(isDark ? 0x43536b : 0x64748b);
    deskMat.color.setHex(isDark ? 0x3b485e : 0x94a3b8);
    glassMat.opacity = isDark ? 0.22 : 0.28;
  }
  setEnvironment(initialPhase);

  function update(dt: number, elapsed: number, workingCount: number, hasPackets: boolean) {
    const busy = workingCount > 0 || hasPackets;
    radarPivot.rotation.y += dt * (busy ? 3.4 : 0.65);
    crystal.rotation.y += dt * (busy ? 2.4 : 0.7);
    crystal.position.y = 3.3 + Math.sin(elapsed * (busy ? 3.5 : 1.8)) * 0.12;
    holoRing.rotation.x = Math.PI * 0.32 + Math.sin(elapsed * 1.4) * 0.2;
    holoRing.rotation.y += dt * (busy ? 2.6 : 0.6);
    holoMat.opacity = busy ? 0.85 : 0.25;
    glowMat.opacity = busy ? 0.72 + Math.sin(elapsed * 4) * 0.14 : 0.34;
    trimMat.emissiveIntensity = busy ? 1.3 : 0.55;
    monitorMat.emissiveIntensity = busy ? 1.25 : 0.45;
  }

  function dispose() {
    for (const d of disposables) d.dispose();
  }

  return { group, update, setEnvironment, dispose };
}

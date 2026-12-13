import * as THREE from 'three';
import {
  ENVIRONMENT_PALETTES,
  getRadialGlowTexture,
  getSurfaceTexture,
  getZzzTexture,
} from '../engine/LightingTheme';
import type { BuildingSlot, RaycastHit, SoulTraits, TimeOfDayPhase } from '../types';

export interface HomeRig {
  id: string;
  group: THREE.Group;
  setAwake(awake: boolean, phase: TimeOfDayPhase): void;
  setSpark(active: boolean): void;
  setSoulAccent(accentHex?: string): void;
  update(elapsed: number): void;
  dispose(): void;
}

function hashString(s: string): number {
  let hash = 0;
  for (let i = 0; i < s.length; i++) hash = (hash * 31 + s.charCodeAt(i)) | 0;
  return Math.abs(hash);
}

function accentColorFor(slot: BuildingSlot): number {
  switch (slot.kind) {
    case 'master':
      return 0xf59e0b;
    case 'browser':
      return 0x38bdf8;
    case 'memory':
      return 0x2ea043;
    case 'scout': {
      const scoutPalette = [0xf59e0b, 0x14b8a6, 0x10b981, 0x38bdf8, 0xf97316, 0x84cc16];
      return scoutPalette[hashString(slot.id) % scoutPalette.length];
    }
    case 'minion': {
      // Distinct per-minion accent colors across Minion Township!
      const minionPalette = [0xa855f7, 0x06b6d4, 0xf59e0b, 0x10b981, 0xf43f5e, 0x6366f1];
      return minionPalette[hashString(slot.id) % minionPalette.length];
    }
    case 'helper':
      return 0xf97316;
    default: {
      const palette = [0x4f8cff, 0x14b8a6, 0xec4899, 0x8b5cf6, 0x22c55e];
      return palette[hashString(slot.id) % palette.length];
    }
  }
}

interface SharedHomeGeos {
  minionRing: THREE.TorusGeometry;
  m0Pod: THREE.CylinderGeometry;
  m0Dome: THREE.SphereGeometry;
  m0Visor: THREE.BoxGeometry;
  m1Hex: THREE.CylinderGeometry;
  m1Cap: THREE.CylinderGeometry;
  m1Ant: THREE.CylinderGeometry;
  m1Visor: THREE.BoxGeometry;
  m2Body: THREE.BoxGeometry;
  m2Roof: THREE.ConeGeometry;
  m2Port: THREE.CylinderGeometry;
  botWall: THREE.BoxGeometry;
  botRoof: THREE.ConeGeometry;
  botAnt: THREE.CylinderGeometry;
  botOrb: THREE.SphereGeometry;
  botChim: THREE.BoxGeometry;
  botDoor: THREE.BoxGeometry;
  botStep: THREE.BoxGeometry;
  botWin: THREE.BoxGeometry;
  botSideWin: THREE.BoxGeometry;
}

let sharedHomeGeos: SharedHomeGeos | null = null;

function getSharedHomeGeos(): SharedHomeGeos {
  if (sharedHomeGeos) return sharedHomeGeos;
  const m2Port = new THREE.CylinderGeometry(0.28, 0.28, 0.14, 12);
  m2Port.rotateX(Math.PI / 2);
  sharedHomeGeos = {
    minionRing: new THREE.TorusGeometry(0.92, 0.04, 6, 18),
    m0Pod: new THREE.CylinderGeometry(0.76, 0.88, 1.15, 12),
    m0Dome: new THREE.SphereGeometry(0.76, 12, 7, 0, Math.PI * 2, 0, Math.PI / 2),
    m0Visor: new THREE.BoxGeometry(0.85, 0.32, 0.25),
    m1Hex: new THREE.CylinderGeometry(0.78, 0.86, 1.45, 6),
    m1Cap: new THREE.CylinderGeometry(0.54, 0.82, 0.42, 6),
    m1Ant: new THREE.CylinderGeometry(0.025, 0.03, 0.45, 5),
    m1Visor: new THREE.BoxGeometry(0.76, 0.36, 0.18),
    m2Body: new THREE.BoxGeometry(1.5, 1.12, 1.35),
    m2Roof: new THREE.ConeGeometry(1.22, 0.88, 4),
    m2Port,
    botWall: new THREE.BoxGeometry(2.15, 1.48, 1.9),
    botRoof: new THREE.ConeGeometry(1.78, 0.98, 4),
    botAnt: new THREE.CylinderGeometry(0.03, 0.04, 0.5, 6),
    botOrb: new THREE.SphereGeometry(0.11, 8, 8),
    botChim: new THREE.BoxGeometry(0.24, 0.55, 0.24),
    botDoor: new THREE.BoxGeometry(0.46, 0.78, 0.1),
    botStep: new THREE.BoxGeometry(0.7, 0.1, 0.32),
    botWin: new THREE.BoxGeometry(0.42, 0.42, 0.1),
    botSideWin: new THREE.BoxGeometry(0.1, 0.42, 0.56),
  };
  return sharedHomeGeos;
}

export function disposeSharedHomeGeometries() {
  if (!sharedHomeGeos) return;
  for (const geo of Object.values(sharedHomeGeos)) {
    (geo as THREE.BufferGeometry).dispose();
  }
  sharedHomeGeos = null;
}

export function createAgentHome(
  slot: BuildingSlot,
  label: string,
  initialPhase: TimeOfDayPhase,
  homeStyle?: SoulTraits['home_style'],
): HomeRig {
  const group = new THREE.Group();
  group.name = `home-${slot.id}`;
  group.position.set(slot.homePos.x, slot.homePos.y, slot.homePos.z);
  const idHash = hashString(slot.id);
  // Subtle organic micro-variation for neighborhood homes (keeps porch alignment intact while breaking ruler symmetry!)
  const yawJitter = slot.kind === 'master' ? 0 : (((idHash % 9) - 4) / 4) * 0.045;
  group.rotation.y = slot.facingAngle + yawJitter;
  if (slot.kind !== 'master' && slot.kind !== 'helper') {
    const sx = 0.95 + ((idHash >> 3) % 5) * 0.025;
    const sy = 0.93 + ((idHash >> 6) % 6) * 0.032;
    const sz = 0.96 + ((idHash >> 9) % 4) * 0.025;
    group.scale.set(sx, sy, sz);
  }

  const hit: RaycastHit = {
    type: slot.kind === 'helper' ? 'helper' : 'agent',
    id: slot.id,
    label,
    subtitle: `${slot.kind.toUpperCase()} HOME`,
  };

  const disposables: Array<{ dispose(): void }> = [];
  const accent = accentColorFor(slot);
  const envColors = ENVIRONMENT_PALETTES[initialPhase];

  // Shared window material per home so flipping awake/asleep is O(1)
  const windowMat = new THREE.MeshLambertMaterial({
    color: envColors.windowOffColor,
    emissive: 0x000000,
    emissiveIntensity: 0,
  });
  disposables.push(windowMat);

  // Roof/porch status beacon orb (glows in accent color when awake)
  const beaconMat = new THREE.MeshLambertMaterial({
    color: 0x475569,
    emissive: 0x000000,
    emissiveIntensity: 0,
  });
  disposables.push(beaconMat);

  // Soft warm ground light spill decal (visible ONLY when awake — zero PointLights!)
  const spillSize =
    slot.kind === 'master' ? 5.6 : slot.kind === 'minion' ? 2.7 : slot.kind === 'scout' ? 2.45 : slot.kind === 'helper' ? 2.0 : 3.8;
  const spillGeo = new THREE.PlaneGeometry(spillSize, spillSize);
  const spillMat = new THREE.MeshBasicMaterial({
    map: getRadialGlowTexture('rgba(255, 209, 102, 0.58)'),
    transparent: true,
    opacity: 0,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });
  const padLift = slot.homePos.z >= 9.6 ? 0.082 : 0;
  const spill = new THREE.Mesh(spillGeo, spillMat);
  spill.rotation.x = -Math.PI / 2;
  spill.position.y = padLift + 0.04;
  group.add(spill);
  disposables.push(spillGeo, spillMat);

  // Soft contact shadow pad under house
  const shadowGeo = new THREE.CircleGeometry(spillSize * 0.42, 16);
  const shadowMat = new THREE.MeshBasicMaterial({
    map: getRadialGlowTexture('rgba(0, 0, 0, 0.45)'),
    transparent: true,
    opacity: 0.78,
    depthWrite: false,
  });
  const shadow = new THREE.Mesh(shadowGeo, shadowMat);
  shadow.rotation.x = -Math.PI / 2;
  shadow.position.y = padLift + 0.02;
  group.add(shadow);
  disposables.push(shadowGeo, shadowMat);

  let sparkMat: THREE.MeshBasicMaterial | null = null;
  let zzzHeight = 2.6;
  const smokePuffs: THREE.Mesh[] = [];
  let smokeBase: { x: number; y: number; z: number } | null = null;

  if (slot.kind === 'master') {
    // === MASTER MANOR (Largest 2-story stately home with porch columns & chimney) ===
    zzzHeight = 4.9;
    const wallGeo = new THREE.BoxGeometry(3.4, 2.3, 2.8);
    const wallMat = new THREE.MeshLambertMaterial({
      color: 0x3b495e,
      map: getSurfaceTexture('stone'),
    });
    const walls = new THREE.Mesh(wallGeo, wallMat);
    walls.position.y = 1.15;
    walls.userData.hit = hit;
    group.add(walls);

    const upperGeo = new THREE.BoxGeometry(2.4, 1.0, 2.1);
    const upper = new THREE.Mesh(upperGeo, wallMat);
    upper.position.y = 2.75;
    upper.userData.hit = hit;
    group.add(upper);

    // Grand pitched roof with slate shingle texture
    const roofGeo = new THREE.ConeGeometry(2.6, 1.25, 4);
    const roofMat = new THREE.MeshLambertMaterial({
      color: 0x1e3a8a,
      map: getSurfaceTexture('shingles'),
    });
    const roof = new THREE.Mesh(roofGeo, roofMat);
    roof.position.y = 3.85;
    roof.rotation.y = Math.PI / 4;
    roof.userData.hit = hit;
    group.add(roof);

    // Brick chimney
    const chimGeo = new THREE.BoxGeometry(0.38, 1.05, 0.38);
    const chimMat = new THREE.MeshLambertMaterial({
      color: 0x7c3f2c,
      map: getSurfaceTexture('brick'),
    });
    const chim = new THREE.Mesh(chimGeo, chimMat);
    chim.position.set(1.0, 3.65, -0.55);
    group.add(chim);
    smokeBase = { x: 1.0, y: 4.25, z: -0.55 };

    // Golden crown finial on roof
    const crownGeo = new THREE.OctahedronGeometry(0.28, 0);
    const crownMat = new THREE.MeshLambertMaterial({
      color: accent,
      emissive: accent,
      emissiveIntensity: 0.65,
    });
    const crown = new THREE.Mesh(crownGeo, crownMat);
    crown.position.y = 4.65;
    group.add(crown);

    // Twin front porch pillars + canopy + warm lantern
    const colGeo = new THREE.CylinderGeometry(0.08, 0.09, 1.35, 8);
    const colMat = new THREE.MeshLambertMaterial({ color: 0xe2e8f0 });
    const colL = new THREE.Mesh(colGeo, colMat);
    colL.position.set(-0.62, 0.68, 1.72);
    const colR = new THREE.Mesh(colGeo, colMat);
    colR.position.set(0.62, 0.68, 1.72);
    const canopyGeo = new THREE.BoxGeometry(1.55, 0.14, 0.72);
    const canopy = new THREE.Mesh(canopyGeo, roofMat);
    canopy.position.set(0, 1.4, 1.65);
    const lanternGeo = new THREE.SphereGeometry(0.11, 8, 8);
    const lantern = new THREE.Mesh(lanternGeo, beaconMat);
    lantern.position.set(0, 1.25, 1.78);
    group.add(colL, colR, canopy, lantern);

    const doorGeo = new THREE.BoxGeometry(0.68, 1.1, 0.12);
    const doorMat = new THREE.MeshLambertMaterial({ color: accent });
    const door = new THREE.Mesh(doorGeo, doorMat);
    door.position.set(0, 0.55, 1.42);
    group.add(door);

    // 6 windows
    const winGeo = new THREE.BoxGeometry(0.54, 0.54, 0.1);
    const winCoords: Array<[number, number, number]> = [
      [-1.05, 1.2, 1.41],
      [1.05, 1.2, 1.41],
      [-0.62, 2.75, 1.06],
      [0.62, 2.75, 1.06],
    ];
    for (const [wx, wy, wz] of winCoords) {
      const w = new THREE.Mesh(winGeo, windowMat);
      w.position.set(wx, wy, wz);
      group.add(w);
    }
    const sideWinGeo = new THREE.BoxGeometry(0.1, 0.54, 0.7);
    const lw = new THREE.Mesh(sideWinGeo, windowMat);
    lw.position.set(-1.71, 1.25, 0);
    const rw = new THREE.Mesh(sideWinGeo, windowMat);
    rw.position.set(1.71, 1.25, 0);
    group.add(lw, rw);

    disposables.push(
      wallGeo,
      wallMat,
      upperGeo,
      roofGeo,
      roofMat,
      chimGeo,
      chimMat,
      crownGeo,
      crownMat,
      colGeo,
      colMat,
      canopyGeo,
      lanternGeo,
      doorGeo,
      doorMat,
      winGeo,
      sideWinGeo,
    );
  } else if (slot.kind === 'minion') {
    // === MINION PODS: 3 distinct futuristic silhouettes + textured tech cladding + unique accent per minion ===
    zzzHeight = 2.45;
    const style =
      homeStyle === 'minimal_pod'
        ? 0
        : homeStyle === 'neon_loft'
          ? 1
          : homeStyle === 'archivist_cottage' || homeStyle === 'cyber_townhouse'
            ? 2
            : hashString(slot.id) % 3;
    const hullColors = [0x3b3355, 0x2a3b4f, 0x3d354b];
    const podMat = new THREE.MeshLambertMaterial({
      color: hullColors[style],
      map: getSurfaceTexture('metal_panel'),
    });
    const domeMat = new THREE.MeshLambertMaterial({
      color: accent,
      map: getSurfaceTexture('metal_panel'),
    });

    const geos = getSharedHomeGeos();
    // Base glowing energy ring
    const ring = new THREE.Mesh(geos.minionRing, beaconMat);
    ring.rotation.x = Math.PI / 2;
    ring.position.y = 0.08;
    group.add(ring);

    if (style === 0) {
      // Style 0: Geodesic Dome Pod + side fin
      const pod = new THREE.Mesh(geos.m0Pod, podMat);
      pod.position.y = 0.58;
      pod.userData.hit = hit;
      const dome = new THREE.Mesh(geos.m0Dome, domeMat);
      dome.position.y = 1.15;
      dome.userData.hit = hit;
      const visor = new THREE.Mesh(geos.m0Visor, windowMat);
      visor.position.set(0, 0.78, 0.7);
      group.add(pod, dome, visor);
    } else if (style === 1) {
      // Style 1: Hexagonal Tech Tower Pod + twin antennae
      const hex = new THREE.Mesh(geos.m1Hex, podMat);
      hex.position.y = 0.73;
      hex.userData.hit = hit;
      const cap = new THREE.Mesh(geos.m1Cap, domeMat);
      cap.position.y = 1.66;
      cap.userData.hit = hit;
      const antL = new THREE.Mesh(geos.m1Ant, domeMat);
      antL.position.set(-0.26, 2.02, 0);
      const antR = new THREE.Mesh(geos.m1Ant, domeMat);
      antR.position.set(0.26, 2.02, 0);
      const visor = new THREE.Mesh(geos.m1Visor, windowMat);
      visor.position.set(0, 0.86, 0.74);
      group.add(hex, cap, antL, antR, visor);
    } else {
      // Style 2: A-Frame Tech Cabin + porthole window + sloped solar roof
      const body = new THREE.Mesh(geos.m2Body, podMat);
      body.position.y = 0.56;
      body.userData.hit = hit;
      const roof = new THREE.Mesh(geos.m2Roof, domeMat);
      roof.position.y = 1.56;
      roof.rotation.y = Math.PI / 4;
      roof.userData.hit = hit;
      const port = new THREE.Mesh(geos.m2Port, windowMat);
      port.position.set(0, 0.72, 0.68);
      group.add(body, roof, port);
    }

    disposables.push(podMat, domeMat);
  } else if (slot.kind === 'helper') {
    // === HELPER MICRO-SHED (Workshop kiosk with awning & spark ring) ===
    zzzHeight = 1.6;
    const shedGeo = new THREE.BoxGeometry(1.05, 0.88, 0.95);
    const shedMat = new THREE.MeshLambertMaterial({ color: 0x475569 });
    const shed = new THREE.Mesh(shedGeo, shedMat);
    shed.position.y = 0.44;
    shed.userData.hit = hit;
    group.add(shed);

    const roofGeo = new THREE.BoxGeometry(1.26, 0.16, 1.18);
    const roofMat = new THREE.MeshLambertMaterial({ color: accent });
    const roof = new THREE.Mesh(roofGeo, roofMat);
    roof.position.y = 0.94;
    roof.rotation.x = 0.15;
    roof.userData.hit = hit;
    group.add(roof);

    // Mini awning overhang
    const awnGeo = new THREE.BoxGeometry(0.85, 0.07, 0.32);
    const awnMat = new THREE.MeshLambertMaterial({ color: 0xe2e8f0 });
    const awn = new THREE.Mesh(awnGeo, awnMat);
    awn.position.set(0, 0.76, 0.62);
    awn.rotation.x = 0.28;
    group.add(awn);

    const winGeo = new THREE.BoxGeometry(0.64, 0.32, 0.08);
    const win = new THREE.Mesh(winGeo, windowMat);
    win.position.set(0, 0.5, 0.49);
    group.add(win);

    const sparkGeo = new THREE.RingGeometry(0.64, 0.96, 16);
    sparkMat = new THREE.MeshBasicMaterial({
      color: 0x38bdf8,
      transparent: true,
      opacity: 0,
      side: THREE.DoubleSide,
    });
    const sparkRing = new THREE.Mesh(sparkGeo, sparkMat);
    sparkRing.rotation.x = -Math.PI / 2;
    sparkRing.position.y = 0.08;
    group.add(sparkRing);

    disposables.push(shedGeo, shedMat, roofGeo, roofMat, awnGeo, awnMat, winGeo, sparkGeo, sparkMat);
  } else {
    // === BOT COTTAGE (Stylized studio home with per-bot distinct wall texture & shingled roof) ===
    zzzHeight = 3.1;
    const botTexOrder = ['stucco', 'wood', 'brick'] as const;
    const botTexKind =
      homeStyle === 'archivist_cottage'
        ? 'wood'
        : homeStyle === 'neon_loft'
          ? 'stucco'
          : homeStyle === 'minimal_pod'
            ? 'metal_panel'
            : homeStyle === 'cyber_townhouse'
              ? 'brick'
              : slot.kind === 'memory'
                ? 'wood'
                : slot.kind === 'browser'
                  ? 'stucco'
                  : botTexOrder[hashString(slot.id) % botTexOrder.length];
    const botWallColor =
      homeStyle === 'archivist_cottage'
        ? 0x3b4f45
        : homeStyle === 'neon_loft'
          ? 0x28354d
          : homeStyle === 'minimal_pod'
            ? 0x334155
            : homeStyle === 'cyber_townhouse'
              ? 0x3d4d63
              : slot.kind === 'memory'
                ? 0x3b4f45
                : slot.kind === 'browser'
                  ? 0x3d4d63
                  : 0x454f63;
    const geos = getSharedHomeGeos();
    const wallMat = new THREE.MeshLambertMaterial({
      color: botWallColor,
      map: getSurfaceTexture(botTexKind),
    });
    const walls = new THREE.Mesh(geos.botWall, wallMat);
    walls.position.y = 0.74;
    walls.userData.hit = hit;
    group.add(walls);

    const roofMat = new THREE.MeshLambertMaterial({
      color: accent,
      map: getSurfaceTexture('shingles'),
    });
    const roof = new THREE.Mesh(geos.botRoof, roofMat);
    roof.position.y = 1.96;
    roof.rotation.y = Math.PI / 4;
    roof.userData.hit = hit;
    group.add(roof);

    // Rooftop antenna + glowing status orb + cozy chimney
    const antMat = new THREE.MeshLambertMaterial({ color: 0xcbd5e1 });
    const ant = new THREE.Mesh(geos.botAnt, antMat);
    ant.position.set(0, 2.65, 0);
    const orb = new THREE.Mesh(geos.botOrb, beaconMat);
    orb.position.set(0, 2.94, 0);
    const cChimMat = new THREE.MeshLambertMaterial({ color: 0x475569 });
    const cChim = new THREE.Mesh(geos.botChim, cChimMat);
    cChim.position.set(0.62, 1.98, -0.35);
    smokeBase = { x: 0.62, y: 2.3, z: -0.35 };
    group.add(ant, orb, cChim);
    disposables.push(cChimMat);

    // Door + stone doorstep
    const doorMat = new THREE.MeshLambertMaterial({ color: 0x1e293b });
    const door = new THREE.Mesh(geos.botDoor, doorMat);
    door.position.set(0, 0.39, 0.96);
    const stepMat = new THREE.MeshLambertMaterial({ color: 0x64748b });
    const step = new THREE.Mesh(geos.botStep, stepMat);
    step.position.set(0, 0.05, 1.12);
    group.add(door, step);

    const wLeft = new THREE.Mesh(geos.botWin, windowMat);
    wLeft.position.set(-0.62, 0.85, 0.96);
    const wRight = new THREE.Mesh(geos.botWin, windowMat);
    wRight.position.set(0.62, 0.85, 0.96);
    group.add(wLeft, wRight);

    const sLeft = new THREE.Mesh(geos.botSideWin, windowMat);
    sLeft.position.set(-1.08, 0.85, 0);
    const sRight = new THREE.Mesh(geos.botSideWin, windowMat);
    sRight.position.set(1.08, 0.85, 0);
    group.add(sLeft, sRight);

    disposables.push(wallMat, roofMat, antMat, doorMat, stepMat);
  }

  // Cozy floating "zZZ" sprite visible when agent home is sleeping
  const zzzMat = new THREE.SpriteMaterial({
    map: getZzzTexture(),
    transparent: true,
    opacity: 0.85,
    depthWrite: false,
  });
  const zzzSprite = new THREE.Sprite(zzzMat);
  zzzSprite.position.set(0, zzzHeight, 0);
  zzzSprite.scale.set(1.05, 0.52, 1);
  zzzSprite.visible = false;
  group.add(zzzSprite);
  disposables.push(zzzMat);

  // Subtle rising chimney smoke puffs (visible only when home is awake!)
  if (smokeBase) {
    const puffGeo = new THREE.IcosahedronGeometry(0.12, 0);
    for (let i = 0; i < 3; i++) {
      const puffMat = new THREE.MeshBasicMaterial({
        color: 0xe2e8f0,
        transparent: true,
        opacity: 0.4,
        depthWrite: false,
      });
      const puff = new THREE.Mesh(puffGeo, puffMat);
      puff.position.set(smokeBase.x, smokeBase.y + i * 0.35, smokeBase.z);
      puff.visible = false;
      group.add(puff);
      smokePuffs.push(puff);
      disposables.push(puffMat);
    }
    disposables.push(puffGeo);
  }

  let currentAwake = false;
  let lastAwakeState: boolean | null = null;
  let lastAwakePhase: TimeOfDayPhase | null = null;

  function setAwake(awake: boolean, phase: TimeOfDayPhase) {
    if (lastAwakeState === awake && lastAwakePhase === phase) return;
    lastAwakeState = awake;
    lastAwakePhase = phase;
    currentAwake = awake;
    const tc = ENVIRONMENT_PALETTES[phase];
    if (awake) {
      windowMat.color.setHex(tc.windowOnEmissive);
      windowMat.emissive.setHex(tc.windowOnEmissive);
      windowMat.emissiveIntensity = tc.windowOnIntensity;
      beaconMat.color.setHex(accent);
      beaconMat.emissive.setHex(accent);
      beaconMat.emissiveIntensity = 1.1;
      spillMat.opacity = tc.isDarkSky ? 0.62 : 0.24;
      zzzSprite.visible = false;
    } else {
      windowMat.color.setHex(tc.windowOffColor);
      windowMat.emissive.setHex(0x000000);
      windowMat.emissiveIntensity = 0;
      beaconMat.color.setHex(0x475569);
      beaconMat.emissive.setHex(0x000000);
      beaconMat.emissiveIntensity = 0;
      spillMat.opacity = 0;
      zzzSprite.visible = slot.kind !== 'helper';
    }
  }

  function setSpark(active: boolean) {
    if (sparkMat) {
      sparkMat.opacity = active ? 0.95 : 0;
    }
    if (!currentAwake) {
      windowMat.emissive.setHex(active ? 0x38bdf8 : 0x000000);
      windowMat.emissiveIntensity = active ? 1.4 : 0;
    }
  }

  function update(elapsed: number) {
    if (zzzSprite.visible) {
      zzzSprite.position.y = zzzHeight + Math.sin(elapsed * 1.9) * 0.16;
      zzzMat.opacity = 0.55 + Math.sin(elapsed * 1.9) * 0.25;
    }
    if (smokeBase && smokePuffs.length > 0) {
      for (let i = 0; i < smokePuffs.length; i++) {
        const puff = smokePuffs[i];
        puff.visible = currentAwake;
        if (!currentAwake) continue;
        const cycle = (elapsed * 0.38 + i / smokePuffs.length) % 1;
        puff.position.set(
          smokeBase.x + Math.sin(elapsed * 1.1 + i * 2) * 0.12 * cycle,
          smokeBase.y + cycle * 1.15,
          smokeBase.z + cycle * 0.16,
        );
        const s = 0.65 + cycle * 1.35;
        puff.scale.setScalar(s);
        const mat = puff.material as THREE.MeshBasicMaterial;
        mat.opacity = Math.sin(cycle * Math.PI) * 0.42;
      }
    }
  }

  function setSoulAccent(accentHex?: string) {
    if (accentHex && /^#[0-9a-f]{6}$/i.test(accentHex)) {
      beaconMat.color.set(accentHex);
      beaconMat.emissive.set(accentHex);
      spillMat.color.set(accentHex);
    }
  }

  function dispose() {
    for (const d of disposables) d.dispose();
  }

  return { id: slot.id, group, setAwake, setSpark, setSoulAccent, update, dispose };
}

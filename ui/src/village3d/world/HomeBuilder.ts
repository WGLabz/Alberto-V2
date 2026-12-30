import * as THREE from 'three';
import {
  ENVIRONMENT_PALETTES,
  getRadialGlowTexture,
  getSurfaceBumpTexture,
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
  botPlinth: THREE.BoxGeometry;
  botRoof: THREE.BoxGeometry;
  botRoofCap: THREE.BoxGeometry;
  botGableSlope: THREE.BoxGeometry;
  botGableRidge: THREE.BoxGeometry;
  botParapet: THREE.BoxGeometry;
  botCanopy: THREE.BoxGeometry;
  botAnt: THREE.CylinderGeometry;
  botOrb: THREE.SphereGeometry;
  botDoor: THREE.BoxGeometry;
  botStep: THREE.BoxGeometry;
  botWin: THREE.BoxGeometry;
  botWinFrame: THREE.BoxGeometry;
  botWinSill: THREE.BoxGeometry;
  botSideWin: THREE.BoxGeometry;
  botSideWinFrame: THREE.BoxGeometry;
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
    botWall: new THREE.BoxGeometry(2.15, 1.56, 1.9),
    botPlinth: new THREE.BoxGeometry(2.28, 0.14, 2.02),
    botRoof: new THREE.BoxGeometry(2.42, 0.18, 2.16),
    botRoofCap: new THREE.BoxGeometry(1.55, 0.22, 1.35),
    botGableSlope: new THREE.BoxGeometry(2.46, 0.12, 1.38),
    botGableRidge: new THREE.BoxGeometry(2.48, 0.14, 0.16),
    botParapet: new THREE.BoxGeometry(2.44, 0.28, 0.14),
    botCanopy: new THREE.BoxGeometry(0.96, 0.08, 0.46),
    botAnt: new THREE.CylinderGeometry(0.03, 0.04, 0.55, 6),
    botOrb: new THREE.SphereGeometry(0.11, 8, 8),
    botDoor: new THREE.BoxGeometry(0.46, 0.82, 0.1),
    botStep: new THREE.BoxGeometry(0.76, 0.1, 0.36),
    botWin: new THREE.BoxGeometry(0.44, 0.4, 0.08),
    botWinFrame: new THREE.BoxGeometry(0.56, 0.52, 0.07),
    botWinSill: new THREE.BoxGeometry(0.6, 0.06, 0.14),
    botSideWin: new THREE.BoxGeometry(0.08, 0.4, 0.64),
    botSideWinFrame: new THREE.BoxGeometry(0.07, 0.52, 0.76),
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
  const windowMat = new THREE.MeshStandardMaterial({
    color: envColors.windowOffColor,
    emissive: 0x000000,
    emissiveIntensity: 0,
    roughness: 0.18,
    metalness: 0.25,
  });
  disposables.push(windowMat);

  // Roof/porch status beacon orb (glows in accent color when awake)
  const beaconMat = new THREE.MeshStandardMaterial({
    color: 0x475569,
    emissive: 0x000000,
    emissiveIntensity: 0,
    roughness: 0.28,
    metalness: 0.35,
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
  // Single clean grounded contact AO shadow skirt beneath home foundation
  const aoSize = spillSize * 0.88;
  const aoGeo = new THREE.PlaneGeometry(aoSize, aoSize);
  const aoMat = new THREE.MeshBasicMaterial({
    map: getRadialGlowTexture('rgba(0, 0, 0, 0.5)'),
    transparent: true,
    opacity: 0.86,
    depthWrite: false,
  });
  const aoSkirt = new THREE.Mesh(aoGeo, aoMat);
  aoSkirt.rotation.x = -Math.PI / 2;
  aoSkirt.position.y = padLift + 0.006;
  group.add(aoSkirt);
  disposables.push(aoGeo, aoMat);

  const spill = new THREE.Mesh(spillGeo, spillMat);
  spill.rotation.x = -Math.PI / 2;
  spill.position.y = padLift + 0.012;
  group.add(spill);
  disposables.push(spillGeo, spillMat);

  let sparkMat: THREE.MeshBasicMaterial | null = null;
  let zzzHeight = 2.6;

  if (slot.kind === 'master') {
    // === MASTER RESIDENCE (Stately 2-story Neo-Civic Villa with cantilevered terrace & golden telemetry finial) ===
    zzzHeight = 4.6;
    const wallGeo = new THREE.BoxGeometry(3.4, 2.3, 2.8);
    const wallMat = new THREE.MeshStandardMaterial({
      color: 0x334155,
      map: getSurfaceTexture('stone'),
      bumpMap: getSurfaceBumpTexture('stone'),
      bumpScale: 0.02,
      roughness: 0.58,
      metalness: 0.16,
    });
    const walls = new THREE.Mesh(wallGeo, wallMat);
    walls.position.y = 1.15;
    walls.userData.hit = hit;
    group.add(walls);

    const upperGeo = new THREE.BoxGeometry(2.5, 1.05, 2.2);
    const upper = new THREE.Mesh(upperGeo, wallMat);
    upper.position.y = 2.82;
    upper.userData.hit = hit;
    group.add(upper);

    // Cantilevered architectural lower terrace + upper flat matte-slate roof deck
    const roofGeo = new THREE.BoxGeometry(3.75, 0.18, 3.15);
    const roofMat = new THREE.MeshStandardMaterial({
      color: 0x263140,
      map: getSurfaceTexture('shingles'),
      bumpMap: getSurfaceBumpTexture('asphalt'),
      bumpScale: 0.03,
      roughness: 0.84,
      metalness: 0.08,
    });
    const lowerRoof = new THREE.Mesh(roofGeo, roofMat);
    lowerRoof.position.y = 2.35;
    const upperRoofGeo = new THREE.BoxGeometry(2.85, 0.2, 2.55);
    const upperRoof = new THREE.Mesh(upperRoofGeo, roofMat);
    upperRoof.position.y = 3.44;
    upperRoof.userData.hit = hit;
    group.add(lowerRoof, upperRoof);

    // Golden crown finial grounded cleanly onto upperRoof via pedestal
    const crownPedestalGeo = new THREE.CylinderGeometry(0.18, 0.24, 0.16, 8);
    const crownPedestal = new THREE.Mesh(crownPedestalGeo, roofMat);
    crownPedestal.position.y = 3.62;
    const crownGeo = new THREE.OctahedronGeometry(0.28, 0);
    const crownMat = new THREE.MeshStandardMaterial({
      color: accent,
      emissive: accent,
      emissiveIntensity: 0.55,
      roughness: 0.28,
      metalness: 0.45,
    });
    const crown = new THREE.Mesh(crownGeo, crownMat);
    crown.position.y = 3.94;
    group.add(crownPedestal, crown);

    // Twin front porch pillars + canopy + warm lantern
    const colGeo = new THREE.CylinderGeometry(0.08, 0.09, 1.35, 8);
    const colMat = new THREE.MeshStandardMaterial({ color: 0xe2e8f0, roughness: 0.4, metalness: 0.4 });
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
    const doorMat = new THREE.MeshStandardMaterial({ color: accent, roughness: 0.42, metalness: 0.35 });
    const door = new THREE.Mesh(doorGeo, doorMat);
    door.position.set(0, 0.55, 1.42);
    group.add(door);

    // 6 windows
    const winGeo = new THREE.BoxGeometry(0.54, 0.54, 0.1);
    const winCoords: Array<[number, number, number]> = [
      [-1.05, 1.2, 1.41],
      [1.05, 1.2, 1.41],
      [-0.62, 2.82, 1.11],
      [0.62, 2.82, 1.11],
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
      upperRoofGeo,
      roofMat,
      crownPedestalGeo,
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
    // === MINION PODS: 3 distinct futuristic silhouettes + PBR metallic cladding + unique accent per minion ===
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
    const podMat = new THREE.MeshStandardMaterial({
      color: hullColors[style],
      map: getSurfaceTexture('metal_panel'),
      roughness: 0.72,
      metalness: 0.16,
    });
    const domeMat = new THREE.MeshStandardMaterial({
      color: accent,
      map: getSurfaceTexture('metal_panel'),
      roughness: 0.68,
      metalness: 0.18,
    });

    const geos = getSharedHomeGeos();
    const podBaseY = padLift + 0.02;
    // Base glowing energy ring cleanly above shadow decal
    const ring = new THREE.Mesh(geos.minionRing, beaconMat);
    ring.rotation.x = Math.PI / 2;
    ring.position.y = padLift + 0.05;
    group.add(ring);

    if (style === 0) {
      // Style 0: Geodesic Dome Pod + side fin
      const pod = new THREE.Mesh(geos.m0Pod, podMat);
      pod.position.y = podBaseY + 0.58;
      pod.userData.hit = hit;
      const dome = new THREE.Mesh(geos.m0Dome, domeMat);
      dome.position.y = podBaseY + 1.15;
      dome.userData.hit = hit;
      const visor = new THREE.Mesh(geos.m0Visor, windowMat);
      visor.position.set(0, podBaseY + 0.78, 0.7);
      group.add(pod, dome, visor);
    } else if (style === 1) {
      // Style 1: Hexagonal Tech Tower Pod + twin antennae
      const hex = new THREE.Mesh(geos.m1Hex, podMat);
      hex.position.y = podBaseY + 0.73;
      hex.userData.hit = hit;
      const cap = new THREE.Mesh(geos.m1Cap, domeMat);
      cap.position.y = podBaseY + 1.66;
      cap.userData.hit = hit;
      const antL = new THREE.Mesh(geos.m1Ant, domeMat);
      antL.position.set(-0.26, podBaseY + 2.02, 0);
      const antR = new THREE.Mesh(geos.m1Ant, domeMat);
      antR.position.set(0.26, podBaseY + 2.02, 0);
      const visor = new THREE.Mesh(geos.m1Visor, windowMat);
      visor.position.set(0, podBaseY + 0.86, 0.74);
      group.add(hex, cap, antL, antR, visor);
    } else {
      // Style 2: A-Frame Tech Cabin + porthole window + sloped solar roof
      const body = new THREE.Mesh(geos.m2Body, podMat);
      body.position.y = podBaseY + 0.56;
      body.userData.hit = hit;
      const roof = new THREE.Mesh(geos.m2Roof, domeMat);
      roof.position.y = podBaseY + 1.56;
      roof.rotation.y = Math.PI / 4;
      roof.userData.hit = hit;
      const port = new THREE.Mesh(geos.m2Port, windowMat);
      port.position.set(0, podBaseY + 0.72, 0.68);
      group.add(body, roof, port);
    }

    disposables.push(podMat, domeMat);
  } else {
    // === BOT / SCOUT COTTAGE (Differentiated homeStyle silhouettes + foundation plinth + recessed framed windows) ===
    zzzHeight = 3.25;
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
    const roofStyle =
      homeStyle === 'archivist_cottage'
        ? 0
        : homeStyle === 'cyber_townhouse' || homeStyle === 'neon_loft'
          ? 1
          : homeStyle === 'minimal_pod'
            ? 2
            : idHash % 3;

    const geos = getSharedHomeGeos();
    const baseY = padLift + 0.014;
    const floorTop = baseY + 0.14;

    // Grounded stone foundation plinth cleanly above contact shadow
    const plinthMat = new THREE.MeshStandardMaterial({
      color: 0x475569,
      map: getSurfaceTexture('stone'),
      bumpMap: getSurfaceBumpTexture('stone'),
      bumpScale: 0.025,
      roughness: 0.84,
      metalness: 0.06,
    });
    const plinth = new THREE.Mesh(geos.botPlinth, plinthMat);
    plinth.position.y = baseY + 0.07;
    plinth.userData.hit = hit;
    group.add(plinth);

    const wallBump =
      botTexKind === 'wood'
        ? getSurfaceBumpTexture('wood')
        : botTexKind === 'stucco'
          ? getSurfaceBumpTexture('stucco')
          : getSurfaceBumpTexture('stone');
    const wallMat = new THREE.MeshStandardMaterial({
      color: botWallColor,
      map: getSurfaceTexture(botTexKind),
      bumpMap: wallBump,
      bumpScale: 0.02,
      roughness: 0.64,
      metalness: botTexKind === 'metal_panel' ? 0.42 : 0.14,
    });
    const walls = new THREE.Mesh(geos.botWall, wallMat);
    walls.position.y = floorTop + 0.78;
    walls.userData.hit = hit;
    group.add(walls);

    const roofMat = new THREE.MeshStandardMaterial({
      color: roofStyle === 0 ? 0x334155 : 0x273240,
      map: getSurfaceTexture(roofStyle === 0 ? 'shingles' : 'metal_panel'),
      bumpMap: getSurfaceBumpTexture(roofStyle === 0 ? 'asphalt' : 'stone'),
      bumpScale: roofStyle === 0 ? 0.045 : 0.025,
      roughness: roofStyle === 0 ? 0.90 : 0.80,
      metalness: roofStyle === 0 ? 0.03 : 0.12,
    });
    const roofCapMat = new THREE.MeshStandardMaterial({
      color: accent,
      roughness: 0.72,
      metalness: 0.14,
    });

    if (roofStyle === 0) {
      // Pitched gable cottage roof with ridge beam
      const slopeF = new THREE.Mesh(geos.botGableSlope, roofMat);
      slopeF.position.set(0, floorTop + 1.82, 0.54);
      slopeF.rotation.x = 0.42;
      slopeF.userData.hit = hit;
      const slopeB = new THREE.Mesh(geos.botGableSlope, roofMat);
      slopeB.position.set(0, floorTop + 1.82, -0.54);
      slopeB.rotation.x = -0.42;
      slopeB.userData.hit = hit;
      const ridge = new THREE.Mesh(geos.botGableRidge, roofCapMat);
      ridge.position.set(0, floorTop + 2.1, 0);
      ridge.userData.hit = hit;
      group.add(slopeF, slopeB, ridge);
    } else if (roofStyle === 1) {
      // Modern sloped shed roof with architectural front parapet fascia
      const roof = new THREE.Mesh(geos.botRoof, roofMat);
      roof.position.set(0, floorTop + 1.68, 0);
      roof.rotation.x = -0.09;
      roof.userData.hit = hit;
      const parapet = new THREE.Mesh(geos.botParapet, roofCapMat);
      parapet.position.set(0, floorTop + 1.82, 1.02);
      parapet.userData.hit = hit;
      group.add(roof, parapet);
    } else {
      // Cantilevered flat architectural roof + recessed solar penthouse cap
      const roof = new THREE.Mesh(geos.botRoof, roofMat);
      roof.position.y = floorTop + 1.65;
      roof.userData.hit = hit;
      const roofCap = new THREE.Mesh(geos.botRoofCap, roofCapMat);
      roofCap.position.set(0, floorTop + 1.84, -0.08);
      roofCap.userData.hit = hit;
      group.add(roof, roofCap);
    }
    disposables.push(plinthMat, roofCapMat);

    // Front entry canopy over doorway
    const canopy = new THREE.Mesh(geos.botCanopy, roofMat);
    canopy.position.set(0, floorTop + 0.94, 1.12);
    group.add(canopy);

    // Rooftop telemetry antenna + glowing status orb
    const antMat = new THREE.MeshStandardMaterial({ color: 0xcbd5e1, roughness: 0.3, metalness: 0.7 });
    const ant = new THREE.Mesh(geos.botAnt, antMat);
    ant.position.set(0.42, floorTop + 2.22, -0.25);
    const orb = new THREE.Mesh(geos.botOrb, beaconMat);
    orb.position.set(0.42, floorTop + 2.54, -0.25);
    group.add(ant, orb);

    // Door + stone doorstep (lifted cleanly above padLift + 0.01)
    const doorMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.52, metalness: 0.25 });
    const door = new THREE.Mesh(geos.botDoor, doorMat);
    door.position.set(0, floorTop + 0.41, 0.96);
    const stepMat = new THREE.MeshStandardMaterial({
      color: 0x64748b,
      bumpMap: getSurfaceBumpTexture('stone'),
      bumpScale: 0.02,
      roughness: 0.84,
      metalness: 0.06,
    });
    const step = new THREE.Mesh(geos.botStep, stepMat);
    step.position.set(0, baseY + 0.05, 1.14);
    group.add(door, step);

    // Recessed dark window frames + projecting stone sills
    const frameMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.45, metalness: 0.4 });
    for (const wx of [-0.62, 0.62]) {
      const wFrame = new THREE.Mesh(geos.botWinFrame, frameMat);
      wFrame.position.set(wx, floorTop + 0.86, 0.95);
      const wGlass = new THREE.Mesh(geos.botWin, windowMat);
      wGlass.position.set(wx, floorTop + 0.86, 0.965);
      const wSill = new THREE.Mesh(geos.botWinSill, stepMat);
      wSill.position.set(wx, floorTop + 0.59, 0.99);
      group.add(wFrame, wGlass, wSill);
    }

    for (const sx of [-1.07, 1.07]) {
      const sFrame = new THREE.Mesh(geos.botSideWinFrame, frameMat);
      sFrame.position.set(sx, floorTop + 0.86, 0);
      const sGlass = new THREE.Mesh(geos.botSideWin, windowMat);
      sGlass.position.set(sx + Math.sign(sx) * 0.015, floorTop + 0.86, 0);
      group.add(sFrame, sGlass);
    }

    disposables.push(wallMat, roofMat, antMat, doorMat, stepMat, frameMat);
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

  let currentAwake = false;
  let lastAwakeState: boolean | null = null;
  let lastAwakePhase: TimeOfDayPhase | null = null;
  let activeAccentColor: number | string = accent;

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
      beaconMat.color.set(activeAccentColor);
      beaconMat.emissive.set(activeAccentColor);
      beaconMat.emissiveIntensity = tc.isDarkSky ? 1.05 : 0.25;
      spillMat.opacity = tc.isDarkSky ? 0.52 : 0.0;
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
  }

  function setSoulAccent(accentHex?: string) {
    if (accentHex && /^#[0-9a-f]{6}$/i.test(accentHex)) {
      activeAccentColor = accentHex;
      if (currentAwake) {
        beaconMat.color.set(accentHex);
        beaconMat.emissive.set(accentHex);
      }
      spillMat.color.set(accentHex);
    }
  }

  function dispose() {
    for (const d of disposables) d.dispose();
  }

  return { id: slot.id, group, setAwake, setSpark, setSoulAccent, update, dispose };
}

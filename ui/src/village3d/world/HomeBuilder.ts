import * as THREE from 'three';
import {
  ENVIRONMENT_PALETTES,
  getRadialGlowTexture,
  getZzzTexture,
} from '../engine/LightingTheme';
import type { BuildingSlot, RaycastHit, TimeOfDayPhase } from '../types';

export interface HomeRig {
  id: string;
  group: THREE.Group;
  setAwake(awake: boolean, phase: TimeOfDayPhase): void;
  setSpark(active: boolean): void;
  update(elapsed: number): void;
  dispose(): void;
}

function accentColorFor(slot: BuildingSlot): number {
  switch (slot.kind) {
    case 'master':
      return 0xf59e0b;
    case 'browser':
      return 0x38bdf8;
    case 'memory':
      return 0x2ea043;
    case 'minion':
      return 0xa855f7;
    case 'helper':
      return 0xf97316;
    default: {
      const palette = [0x4f8cff, 0x14b8a6, 0xec4899, 0x8b5cf6, 0x22c55e];
      let hash = 0;
      for (let i = 0; i < slot.id.length; i++) hash = (hash * 31 + slot.id.charCodeAt(i)) | 0;
      return palette[Math.abs(hash) % palette.length];
    }
  }
}

export function createAgentHome(
  slot: BuildingSlot,
  label: string,
  initialPhase: TimeOfDayPhase,
): HomeRig {
  const group = new THREE.Group();
  group.name = `home-${slot.id}`;
  group.position.set(slot.homePos.x, slot.homePos.y, slot.homePos.z);
  group.rotation.y = slot.facingAngle;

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
    slot.kind === 'master' ? 5.6 : slot.kind === 'minion' ? 2.7 : slot.kind === 'helper' ? 2.0 : 3.8;
  const spillGeo = new THREE.PlaneGeometry(spillSize, spillSize);
  const spillMat = new THREE.MeshBasicMaterial({
    map: getRadialGlowTexture('rgba(255, 209, 102, 0.58)'),
    transparent: true,
    opacity: 0,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });
  const spill = new THREE.Mesh(spillGeo, spillMat);
  spill.rotation.x = -Math.PI / 2;
  spill.position.y = 0.04;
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
  shadow.position.y = 0.02;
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
    const wallMat = new THREE.MeshLambertMaterial({ color: 0x334155 });
    const walls = new THREE.Mesh(wallGeo, wallMat);
    walls.position.y = 1.15;
    walls.userData.hit = hit;
    group.add(walls);

    const upperGeo = new THREE.BoxGeometry(2.4, 1.0, 2.1);
    const upper = new THREE.Mesh(upperGeo, wallMat);
    upper.position.y = 2.75;
    upper.userData.hit = hit;
    group.add(upper);

    // Grand pitched roof
    const roofGeo = new THREE.ConeGeometry(2.6, 1.25, 4);
    const roofMat = new THREE.MeshLambertMaterial({ color: 0x1e3a8a });
    const roof = new THREE.Mesh(roofGeo, roofMat);
    roof.position.y = 3.85;
    roof.rotation.y = Math.PI / 4;
    roof.userData.hit = hit;
    group.add(roof);

    // Chimney
    const chimGeo = new THREE.BoxGeometry(0.38, 1.05, 0.38);
    const chimMat = new THREE.MeshLambertMaterial({ color: 0x475569 });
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
    // === MINION POD (Compact futuristic tech cabin with glowing ring) ===
    zzzHeight = 2.35;
    const podGeo = new THREE.CylinderGeometry(0.76, 0.88, 1.15, 12);
    const podMat = new THREE.MeshLambertMaterial({ color: 0x3b3355 });
    const pod = new THREE.Mesh(podGeo, podMat);
    pod.position.y = 0.58;
    pod.userData.hit = hit;
    group.add(pod);

    const domeGeo = new THREE.SphereGeometry(0.76, 12, 7, 0, Math.PI * 2, 0, Math.PI / 2);
    const domeMat = new THREE.MeshLambertMaterial({ color: accent });
    const dome = new THREE.Mesh(domeGeo, domeMat);
    dome.position.y = 1.15;
    dome.userData.hit = hit;
    group.add(dome);

    // Base energy ring
    const ringGeo = new THREE.TorusGeometry(0.92, 0.04, 6, 18);
    const ring = new THREE.Mesh(ringGeo, beaconMat);
    ring.rotation.x = Math.PI / 2;
    ring.position.y = 0.08;
    group.add(ring);

    const visorGeo = new THREE.BoxGeometry(0.85, 0.32, 0.25);
    const visor = new THREE.Mesh(visorGeo, windowMat);
    visor.position.set(0, 0.78, 0.7);
    group.add(visor);

    disposables.push(podGeo, podMat, domeGeo, domeMat, ringGeo, visorGeo);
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
    // === BOT COTTAGE (Medium stylized studio home with roof antenna & doorstep) ===
    zzzHeight = 3.1;
    const wallGeo = new THREE.BoxGeometry(2.15, 1.48, 1.9);
    const wallMat = new THREE.MeshLambertMaterial({ color: 0x3b485e });
    const walls = new THREE.Mesh(wallGeo, wallMat);
    walls.position.y = 0.74;
    walls.userData.hit = hit;
    group.add(walls);

    const roofGeo = new THREE.ConeGeometry(1.78, 0.98, 4);
    const roofMat = new THREE.MeshLambertMaterial({ color: accent });
    const roof = new THREE.Mesh(roofGeo, roofMat);
    roof.position.y = 1.96;
    roof.rotation.y = Math.PI / 4;
    roof.userData.hit = hit;
    group.add(roof);

    // Rooftop antenna + glowing status orb + cozy chimney
    const antGeo = new THREE.CylinderGeometry(0.03, 0.04, 0.5, 6);
    const antMat = new THREE.MeshLambertMaterial({ color: 0xcbd5e1 });
    const ant = new THREE.Mesh(antGeo, antMat);
    ant.position.set(0, 2.65, 0);
    const orbGeo = new THREE.SphereGeometry(0.11, 8, 8);
    const orb = new THREE.Mesh(orbGeo, beaconMat);
    orb.position.set(0, 2.94, 0);
    const cChimGeo = new THREE.BoxGeometry(0.24, 0.55, 0.24);
    const cChimMat = new THREE.MeshLambertMaterial({ color: 0x475569 });
    const cChim = new THREE.Mesh(cChimGeo, cChimMat);
    cChim.position.set(0.62, 1.98, -0.35);
    smokeBase = { x: 0.62, y: 2.3, z: -0.35 };
    group.add(ant, orb, cChim);
    disposables.push(cChimGeo, cChimMat);

    // Door + stone doorstep
    const doorGeo = new THREE.BoxGeometry(0.46, 0.78, 0.1);
    const doorMat = new THREE.MeshLambertMaterial({ color: 0x1e293b });
    const door = new THREE.Mesh(doorGeo, doorMat);
    door.position.set(0, 0.39, 0.96);
    const stepGeo = new THREE.BoxGeometry(0.7, 0.1, 0.32);
    const stepMat = new THREE.MeshLambertMaterial({ color: 0x64748b });
    const step = new THREE.Mesh(stepGeo, stepMat);
    step.position.set(0, 0.05, 1.12);
    group.add(door, step);

    const winGeo = new THREE.BoxGeometry(0.42, 0.42, 0.1);
    const wLeft = new THREE.Mesh(winGeo, windowMat);
    wLeft.position.set(-0.62, 0.85, 0.96);
    const wRight = new THREE.Mesh(winGeo, windowMat);
    wRight.position.set(0.62, 0.85, 0.96);
    group.add(wLeft, wRight);

    const sideWinGeo = new THREE.BoxGeometry(0.1, 0.42, 0.56);
    const sLeft = new THREE.Mesh(sideWinGeo, windowMat);
    sLeft.position.set(-1.08, 0.85, 0);
    const sRight = new THREE.Mesh(sideWinGeo, windowMat);
    sRight.position.set(1.08, 0.85, 0);
    group.add(sLeft, sRight);

    disposables.push(
      wallGeo,
      wallMat,
      roofGeo,
      roofMat,
      antGeo,
      antMat,
      orbGeo,
      doorGeo,
      doorMat,
      stepGeo,
      stepMat,
      winGeo,
      sideWinGeo,
    );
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

  function setAwake(awake: boolean, phase: TimeOfDayPhase) {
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
    if (active && !currentAwake) {
      windowMat.emissive.setHex(0x38bdf8);
      windowMat.emissiveIntensity = 1.4;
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

  function dispose() {
    for (const d of disposables) d.dispose();
  }

  return { id: slot.id, group, setAwake, setSpark, update, dispose };
}

import * as THREE from 'three';
import { createNameplateTexture, getRadialGlowTexture } from '../engine/LightingTheme';
import type { AgentKind, RaycastHit } from '../types';

export type SittingActivity = 'working' | 'eating' | 'relaxing';

export interface CharacterMeshRig {
  group: THREE.Group;
  body: THREE.Group;
  setVisualState(opts: {
    status: string;
    hasHitl: boolean;
    label: string;
    theme: 'dark' | 'light';
    activityBadge?: string;
  }): void;
  setRiding(riding: boolean): void;
  setSoulAppearance(accessory?: string, accentHex?: string): void;
  setUmbrella(open: boolean): void;
  setNameplateOpacity(alpha: number): void;
  animate(
    dt: number,
    elapsed: number,
    walking: boolean,
    working: boolean,
    speed?: number,
    sitting?: boolean,
    activity?: SittingActivity,
  ): void;
  dispose(): void;
}

function statusAccentHex(status: string, hasHitl: boolean): string {
  if (hasHitl || status === 'input_required') return '#F59E0B';
  if (status === 'working') return '#38BDF8';
  if (status === 'online') return '#2EA043';
  return '#6E7681';
}

export function createCharacterMesh(
  id: string,
  kind: AgentKind,
  label: string,
  initialTheme: 'dark' | 'light',
): CharacterMeshRig {
  const group = new THREE.Group();
  group.name = `char-${id}`;

  const body = new THREE.Group();
  group.add(body);

  const hit: RaycastHit = {
    type: kind === 'helper' ? 'helper' : 'agent',
    id,
    label,
    subtitle: kind.toUpperCase(),
  };

  const disposables: Array<{ dispose(): void }> = [];
  const orbiters: THREE.Object3D[] = [];
  let leftArm: THREE.Object3D | null = null;
  let rightArm: THREE.Object3D | null = null;
  let leftLeg: THREE.Object3D | null = null;
  let rightLeg: THREE.Object3D | null = null;
  let isRiding = false;

  // Grounded contact-shadow disc beneath feet
  const shadowSize =
    kind === 'master' ? 1.05 : kind === 'minion' ? 0.65 : kind === 'helper' ? 0.55 : 0.88;
  const shadowGeo = new THREE.PlaneGeometry(shadowSize, shadowSize);
  const shadowMat = new THREE.MeshBasicMaterial({
    map: getRadialGlowTexture('rgba(0, 0, 0, 0.5)'),
    transparent: true,
    opacity: 0.85,
    depthWrite: false,
  });
  const shadow = new THREE.Mesh(shadowGeo, shadowMat);
  shadow.rotation.x = -Math.PI / 2;
  shadow.position.y = 0.03;
  group.add(shadow);
  disposables.push(shadowGeo, shadowMat);

  // Subtle status badge / eye accent material
  const accentMat = new THREE.MeshLambertMaterial({
    color: 0x38bdf8,
    emissive: 0x38bdf8,
    emissiveIntensity: 0.9,
  });
  disposables.push(accentMat);

  const skinMat = new THREE.MeshLambertMaterial({ color: 0xf1c27d });
  const eyeDarkMat = new THREE.MeshLambertMaterial({ color: 0x111827 });
  disposables.push(skinMat, eyeDarkMat);

  const makePivotLimb = (
    geo: THREE.BufferGeometry,
    mat: THREE.Material,
    pivotX: number,
    pivotY: number,
    length: number,
  ): THREE.Group => {
    const pivot = new THREE.Group();
    pivot.position.set(pivotX, pivotY, 0);
    const mesh = new THREE.Mesh(geo, mat);
    mesh.position.y = -length * 0.5;
    pivot.add(mesh);
    body.add(pivot);
    return pivot;
  };

  if (kind === 'master') {
    // === MASTER: Matured, Dignified Person (Tallest ~1.68u, tailored suit, silver hair & mustache) ===
    const pantsMat = new THREE.MeshLambertMaterial({ color: 0x111827 });
    const coatMat = new THREE.MeshLambertMaterial({ color: 0x1e293b });
    const shirtMat = new THREE.MeshLambertMaterial({ color: 0xf8fafc });
    const tieMat = new THREE.MeshLambertMaterial({ color: 0xf59e0b });
    const hairMat = new THREE.MeshLambertMaterial({ color: 0xcbd5e1 }); // Distinguished silver-grey

    // Hip-pivoted legs
    const legGeo = new THREE.BoxGeometry(0.16, 0.52, 0.16);
    leftLeg = makePivotLimb(legGeo, pantsMat, -0.12, 0.52, 0.52);
    rightLeg = makePivotLimb(legGeo, pantsMat, 0.12, 0.52, 0.52);

    // Broad tailored suit torso + dress shirt front + gold tie
    const torsoGeo = new THREE.BoxGeometry(0.5, 0.62, 0.3);
    const torso = new THREE.Mesh(torsoGeo, coatMat);
    torso.position.y = 0.83;
    torso.userData.hit = hit;
    body.add(torso);

    const shirtGeo = new THREE.BoxGeometry(0.18, 0.44, 0.04);
    const shirt = new THREE.Mesh(shirtGeo, shirtMat);
    shirt.position.set(0, 0.88, 0.15);
    const tieGeo = new THREE.BoxGeometry(0.07, 0.34, 0.05);
    const tie = new THREE.Mesh(tieGeo, tieMat);
    tie.position.set(0, 0.86, 0.165);
    const pinGeo = new THREE.SphereGeometry(0.045, 6, 6);
    const pin = new THREE.Mesh(pinGeo, accentMat);
    pin.position.set(0.15, 0.96, 0.16);
    body.add(shirt, tie, pin);

    // Shoulder-pivoted arms
    const armGeo = new THREE.BoxGeometry(0.14, 0.52, 0.14);
    leftArm = makePivotLimb(armGeo, coatMat, -0.33, 1.1, 0.52);
    rightArm = makePivotLimb(armGeo, coatMat, 0.33, 1.1, 0.52);

    // Head, silver hair, dignified mustache & glasses
    const headGeo = new THREE.BoxGeometry(0.36, 0.38, 0.34);
    const head = new THREE.Mesh(headGeo, skinMat);
    head.position.y = 1.35;
    head.userData.hit = hit;
    body.add(head);

    const hairTopGeo = new THREE.BoxGeometry(0.39, 0.13, 0.37);
    const hairTop = new THREE.Mesh(hairTopGeo, hairMat);
    hairTop.position.set(0, 1.56, -0.02);
    const hairBackGeo = new THREE.BoxGeometry(0.38, 0.24, 0.1);
    const hairBack = new THREE.Mesh(hairBackGeo, hairMat);
    hairBack.position.set(0, 1.4, -0.16);
    const stacheGeo = new THREE.BoxGeometry(0.18, 0.05, 0.06);
    const stache = new THREE.Mesh(stacheGeo, hairMat);
    stache.position.set(0, 1.25, 0.18);
    body.add(hairTop, hairBack, stache);

    const eyeGeo = new THREE.BoxGeometry(0.06, 0.05, 0.04);
    const lEye = new THREE.Mesh(eyeGeo, eyeDarkMat);
    lEye.position.set(-0.08, 1.37, 0.17);
    const rEye = new THREE.Mesh(eyeGeo, eyeDarkMat);
    rEye.position.set(0.08, 1.37, 0.17);
    body.add(lEye, rEye);

    disposables.push(
      pantsMat,
      coatMat,
      shirtMat,
      tieMat,
      hairMat,
      legGeo,
      torsoGeo,
      shirtGeo,
      tieGeo,
      pinGeo,
      armGeo,
      headGeo,
      hairTopGeo,
      hairBackGeo,
      stacheGeo,
      eyeGeo,
    );
  } else if (kind === 'minion') {
    // === MINION: Small Energetic Kid (~0.88u tall, oversized cheerful head, cap & backpack) ===
    const shortsMat = new THREE.MeshLambertMaterial({ color: 0x312e81 });
    const hoodieMat = new THREE.MeshLambertMaterial({ color: 0xa855f7 });
    const capMat = new THREE.MeshLambertMaterial({ color: 0xf59e0b });
    const packMat = new THREE.MeshLambertMaterial({ color: 0x38bdf8 });

    // Hip-pivoted kid legs
    const legGeo = new THREE.BoxGeometry(0.11, 0.24, 0.11);
    leftLeg = makePivotLimb(legGeo, shortsMat, -0.08, 0.24, 0.24);
    rightLeg = makePivotLimb(legGeo, shortsMat, 0.08, 0.24, 0.24);

    // Small kid torso + tiny backpack
    const torsoGeo = new THREE.BoxGeometry(0.3, 0.3, 0.22);
    const torso = new THREE.Mesh(torsoGeo, hoodieMat);
    torso.position.y = 0.39;
    torso.userData.hit = hit;
    body.add(torso);

    const packGeo = new THREE.BoxGeometry(0.22, 0.24, 0.12);
    const pack = new THREE.Mesh(packGeo, packMat);
    pack.position.set(0, 0.4, -0.15);
    body.add(pack);

    // Shoulder-pivoted little arms
    const armGeo = new THREE.BoxGeometry(0.09, 0.24, 0.09);
    leftArm = makePivotLimb(armGeo, hoodieMat, -0.2, 0.52, 0.24);
    rightArm = makePivotLimb(armGeo, hoodieMat, 0.2, 0.52, 0.24);

    // Slightly oversized cheerful kid head + baseball cap
    const headGeo = new THREE.BoxGeometry(0.32, 0.3, 0.3);
    const head = new THREE.Mesh(headGeo, skinMat);
    head.position.y = 0.7;
    head.userData.hit = hit;
    body.add(head);

    const capDomeGeo = new THREE.BoxGeometry(0.34, 0.11, 0.32);
    const capDome = new THREE.Mesh(capDomeGeo, capMat);
    capDome.position.set(0, 0.88, 0);
    const capBrimGeo = new THREE.BoxGeometry(0.28, 0.04, 0.14);
    const capBrim = new THREE.Mesh(capBrimGeo, capMat);
    capBrim.position.set(0, 0.84, 0.2);
    body.add(capDome, capBrim);

    const eyeGeo = new THREE.BoxGeometry(0.055, 0.055, 0.04);
    const lEye = new THREE.Mesh(eyeGeo, eyeDarkMat);
    lEye.position.set(-0.075, 0.71, 0.155);
    const rEye = new THREE.Mesh(eyeGeo, eyeDarkMat);
    rEye.position.set(0.075, 0.71, 0.155);
    body.add(lEye, rEye);

    disposables.push(
      shortsMat,
      hoodieMat,
      capMat,
      packMat,
      legGeo,
      torsoGeo,
      packGeo,
      armGeo,
      headGeo,
      capDomeGeo,
      capBrimGeo,
      eyeGeo,
    );
  } else if (kind === 'helper') {
    // === HELPER: Tiny Workshop Mechanic Bot ===
    const boxGeo = new THREE.BoxGeometry(0.28, 0.3, 0.26);
    const boxMat = new THREE.MeshLambertMaterial({ color: 0xf97316 });
    const box = new THREE.Mesh(boxGeo, boxMat);
    box.position.y = 0.24;
    box.userData.hit = hit;
    body.add(box);

    const eyeGeo = new THREE.BoxGeometry(0.16, 0.06, 0.04);
    const eye = new THREE.Mesh(eyeGeo, accentMat);
    eye.position.set(0, 0.28, 0.14);
    body.add(eye);

    disposables.push(boxGeo, boxMat, eyeGeo);
  } else {
    // === BOTS (Memory / Browser / Generic): Bigger Adult Specialist (~1.34u tall) ===
    const jacketColor =
      kind === 'memory' ? 0x15803d : kind === 'browser' ? 0x0284c7 : 0x3b82f6;
    const hairColor =
      kind === 'memory' ? 0x1e293b : kind === 'browser' ? 0x7c2d12 : 0x334155;

    const pantsMat = new THREE.MeshLambertMaterial({ color: 0x1e293b });
    const jacketMat = new THREE.MeshLambertMaterial({ color: jacketColor });
    const hairMat = new THREE.MeshLambertMaterial({ color: hairColor });

    // Hip-pivoted adult legs
    const legGeo = new THREE.BoxGeometry(0.14, 0.42, 0.14);
    leftLeg = makePivotLimb(legGeo, pantsMat, -0.1, 0.42, 0.42);
    rightLeg = makePivotLimb(legGeo, pantsMat, 0.1, 0.42, 0.42);

    // Adult jacket torso + glowing chest badge
    const torsoGeo = new THREE.BoxGeometry(0.42, 0.5, 0.26);
    const torso = new THREE.Mesh(torsoGeo, jacketMat);
    torso.position.y = 0.67;
    torso.userData.hit = hit;
    body.add(torso);

    const badgeGeo = new THREE.BoxGeometry(0.12, 0.07, 0.04);
    const badge = new THREE.Mesh(badgeGeo, accentMat);
    badge.position.set(0.1, 0.78, 0.14);
    body.add(badge);

    // Shoulder-pivoted arms
    const armGeo = new THREE.BoxGeometry(0.12, 0.42, 0.12);
    leftArm = makePivotLimb(armGeo, jacketMat, -0.28, 0.89, 0.42);
    rightArm = makePivotLimb(armGeo, jacketMat, 0.28, 0.89, 0.42);

    // Head + hair
    const headGeo = new THREE.BoxGeometry(0.34, 0.34, 0.32);
    const head = new THREE.Mesh(headGeo, skinMat);
    head.position.y = 1.1;
    head.userData.hit = hit;
    body.add(head);

    const hairGeo = new THREE.BoxGeometry(0.36, 0.12, 0.34);
    const hair = new THREE.Mesh(hairGeo, hairMat);
    hair.position.set(0, 1.28, -0.01);
    body.add(hair);

    const eyeGeo = new THREE.BoxGeometry(0.055, 0.055, 0.04);
    const lEye = new THREE.Mesh(eyeGeo, eyeDarkMat);
    lEye.position.set(-0.075, 1.11, 0.165);
    const rEye = new THREE.Mesh(eyeGeo, eyeDarkMat);
    rEye.position.set(0.075, 1.11, 0.165);
    body.add(lEye, rEye);

    // Specialty accessories
    if (kind === 'memory') {
      const shardGeo = new THREE.OctahedronGeometry(0.08, 0);
      const shardMat = new THREE.MeshLambertMaterial({
        color: 0x38bdf8,
        emissive: 0x38bdf8,
        emissiveIntensity: 0.8,
      });
      for (let i = 0; i < 2; i++) {
        const s = new THREE.Mesh(shardGeo, shardMat);
        s.position.set(i === 0 ? 0.42 : -0.42, 1.16, 0);
        body.add(s);
        orbiters.push(s);
      }
      disposables.push(shardGeo, shardMat);
    } else if (kind === 'browser') {
      const visorGeo = new THREE.BoxGeometry(0.36, 0.09, 0.08);
      const visor = new THREE.Mesh(visorGeo, accentMat);
      visor.position.set(0, 1.2, 0.16);
      body.add(visor);
      disposables.push(visorGeo);
    }

    disposables.push(
      pantsMat,
      jacketMat,
      hairMat,
      legGeo,
      torsoGeo,
      badgeGeo,
      armGeo,
      headGeo,
      hairGeo,
      eyeGeo,
    );
  }

  // HITL amber alert diamond above character
  const hitlGeo = new THREE.OctahedronGeometry(0.16, 0);
  const hitlMat = new THREE.MeshLambertMaterial({
    color: 0xf59e0b,
    emissive: 0xf59e0b,
    emissiveIntensity: 1.4,
  });
  const hitlBeacon = new THREE.Mesh(hitlGeo, hitlMat);
  const hitlBaseY = kind === 'master' ? 1.88 : kind === 'minion' ? 1.18 : 1.56;
  hitlBeacon.position.y = hitlBaseY;
  hitlBeacon.visible = false;
  group.add(hitlBeacon);
  disposables.push(hitlGeo, hitlMat);

  // Floating Nameplate Sprite (cleanly above HITL beacon and below AgentActor speech bubble)
  let nameplateTex: THREE.CanvasTexture | null = null;
  const spriteMat = new THREE.SpriteMaterial({ transparent: true, depthTest: false });
  const nameplate = new THREE.Sprite(spriteMat);
  const plateHeight =
    kind === 'master' ? 2.02 : kind === 'minion' ? 1.38 : kind === 'helper' ? 0.94 : 1.74;
  nameplate.position.set(0, plateHeight, 0);
  nameplate.scale.set(kind === 'helper' ? 0.96 : 1.32, kind === 'helper' ? 0.27 : 0.36, 1);
  group.add(nameplate);
  disposables.push(spriteMat);

  let lastPlateKey = '';

  function setVisualState(opts: {
    status: string;
    hasHitl: boolean;
    label: string;
    theme: 'dark' | 'light';
    activityBadge?: string;
  }) {
    const awake =
      opts.status === 'online' || opts.status === 'working' || opts.status === 'input_required';
    const accent = statusAccentHex(opts.status, opts.hasHitl);
    const colorNum = parseInt(accent.slice(1), 16);

    accentMat.color.setHex(awake ? colorNum : 0x475569);
    accentMat.emissive.setHex(awake ? colorNum : 0x000000);
    accentMat.emissiveIntensity = awake ? 1.0 : 0;

    hitlBeacon.visible = opts.hasHitl || opts.status === 'input_required';

    const badge =
      opts.hasHitl || opts.status === 'input_required'
        ? 'APPROVAL NEEDED'
        : opts.status === 'working'
          ? 'AT OFFICE · WORKING'
          : opts.status === 'sleeping'
            ? opts.activityBadge ?? 'ZZZ · SLEEPING'
            : opts.status === 'offline'
              ? opts.activityBadge ?? 'OFFLINE'
              : opts.activityBadge ?? 'ROAMING · AWAKE';

    const plateKey = `${opts.label}|${badge}|${accent}|${opts.theme}`;
    if (plateKey !== lastPlateKey) {
      lastPlateKey = plateKey;
      nameplateTex?.dispose();
      nameplateTex = createNameplateTexture(opts.label, badge, accent, opts.theme === 'dark');
      spriteMat.map = nameplateTex;
      spriteMat.needsUpdate = true;
    }
  }

  setVisualState({ status: 'online', hasHitl: false, label, theme: initialTheme });

  function setRiding(riding: boolean) {
    isRiding = riding && kind !== 'helper';
  }

  function animate(
    dt: number,
    elapsed: number,
    walking: boolean,
    working: boolean,
    speed = 2.0,
    sitting = false,
    activity: SittingActivity = working ? 'working' : 'relaxing',
  ) {
    // Kids patter faster & bouncier; Master strides calmly; Bots walk steadily
    const speedFactor = Math.max(0.75, Math.min(1.5, speed / 2.2));
    const strideFreq = (kind === 'minion' ? 13.5 : kind === 'master' ? 8.0 : 10.5) * speedFactor;
    const bounceAmp = kind === 'minion' ? 0.11 : kind === 'master' ? 0.05 : 0.075;

    if (isRiding) {
      // Mounted cleanly on shared world bicycle seat or scooter deck
      body.position.y = kind === 'minion' ? 0.16 : 0.24;
      body.rotation.z = Math.sin(elapsed * 4.5) * 0.03;
      if (leftArm && rightArm) {
        leftArm.rotation.x = -0.95;
        rightArm.rotation.x = -0.95;
      }
      if (leftLeg && rightLeg) {
        leftLeg.position.z = 0;
        rightLeg.position.z = 0;
        const pedal = kind === 'minion' ? 0 : Math.sin(elapsed * 11.0) * 0.35;
        leftLeg.rotation.x = pedal;
        rightLeg.rotation.x = -pedal;
      }
    } else if (walking) {
      body.position.y = Math.abs(Math.sin(elapsed * strideFreq)) * bounceAmp;
      body.rotation.z = Math.sin(elapsed * strideFreq) * (kind === 'minion' ? 0.08 : 0.04);
      const swing = Math.sin(elapsed * strideFreq) * (kind === 'minion' ? 0.72 : 0.52);
      if (leftArm && rightArm) {
        leftArm.rotation.x = swing;
        rightArm.rotation.x = -swing;
      }
      if (leftLeg && rightLeg) {
        leftLeg.position.z = 0;
        rightLeg.position.z = 0;
        leftLeg.rotation.x = -swing;
        rightLeg.rotation.x = swing;
      }
    } else if (sitting) {
      // Seated cleanly on café or office chair with legs bent forward
      const seatDrop = kind === 'minion' ? -0.06 : kind === 'master' ? -0.14 : -0.1;
      body.position.y = seatDrop + Math.sin(elapsed * 2.4) * 0.012;
      body.rotation.z = 0;
      if (leftLeg && rightLeg) {
        leftLeg.rotation.x = -1.35;
        rightLeg.rotation.x = -1.35;
        leftLeg.position.z = 0;
        rightLeg.position.z = 0;
      }
      if (leftArm && rightArm) {
        if (activity === 'working') {
          leftArm.rotation.x = -0.85 + Math.sin(elapsed * 15.0) * 0.14;
          rightArm.rotation.x = -0.85 + Math.cos(elapsed * 15.0) * 0.14;
        } else if (activity === 'eating') {
          const sip = Math.max(0, Math.sin(elapsed * 2.2));
          leftArm.rotation.x = -0.55;
          rightArm.rotation.x = -0.65 - sip * 0.65;
        } else {
          leftArm.rotation.x = -0.45;
          rightArm.rotation.x = -0.45;
        }
      }
    } else if (working) {
      body.position.y = Math.sin(elapsed * 6.0) * 0.03;
      body.rotation.z = 0;
      if (leftArm && rightArm) {
        leftArm.rotation.x = -0.85 + Math.sin(elapsed * 15.0) * 0.16;
        rightArm.rotation.x = -0.85 + Math.cos(elapsed * 15.0) * 0.16;
      }
      if (leftLeg && rightLeg) {
        leftLeg.position.z = 0;
        rightLeg.position.z = 0;
        leftLeg.rotation.x = 0;
        rightLeg.rotation.x = 0;
      }
    } else {
      body.position.y = Math.sin(elapsed * 2.0) * 0.02;
      body.rotation.z = 0;
      if (leftArm && rightArm) {
        leftArm.rotation.x = Math.sin(elapsed * 1.4) * 0.05;
        rightArm.rotation.x = -Math.sin(elapsed * 1.4) * 0.05;
      }
      if (leftLeg && rightLeg) {
        leftLeg.position.z = 0;
        rightLeg.position.z = 0;
        leftLeg.rotation.x = 0;
        rightLeg.rotation.x = 0;
      }
    }

    if (orbiters.length > 0) {
      const orbSpeed = working ? 4.2 : 1.6;
      orbiters.forEach((o, i) => {
        const a = elapsed * orbSpeed + i * Math.PI;
        o.position.x = Math.cos(a) * 0.42;
        o.position.z = Math.sin(a) * 0.42;
        o.position.y = 1.16 + Math.sin(elapsed * 3 + i) * 0.06;
      });
    }

    if (hitlBeacon.visible) {
      hitlBeacon.rotation.y += dt * 3.0;
      hitlBeacon.position.y = hitlBaseY + Math.sin(elapsed * 5.0) * 0.06;
    }
  }

  // Optional Soul Accessory mount + Rain Umbrella rig (aligned to each rig's real head center)
  const soulAccGroup = new THREE.Group();
  const headY =
    kind === 'master' ? 1.35 : kind === 'minion' ? 0.78 : kind === 'helper' ? 0.38 : 1.16;
  soulAccGroup.position.set(0, headY, 0);
  body.add(soulAccGroup);
  let lastAccessory = '';
  let lastAccentHex = '';

  const umbrellaGroup = new THREE.Group();
  const umbStickGeo = new THREE.CylinderGeometry(0.02, 0.02, 0.85, 6);
  const umbStickMat = new THREE.MeshLambertMaterial({ color: 0x334155 });
  const umbStick = new THREE.Mesh(umbStickGeo, umbStickMat);
  const umbX = kind === 'master' ? 0.36 : kind === 'minion' ? 0.24 : 0.32;
  umbStick.position.set(umbX, headY + 0.12, 0.08);
  const umbCanopyGeo = new THREE.ConeGeometry(0.55, 0.24, 8);
  const umbCanopyMat = new THREE.MeshLambertMaterial({ color: 0x38bdf8 });
  const umbCanopy = new THREE.Mesh(umbCanopyGeo, umbCanopyMat);
  umbCanopy.position.set(umbX, headY + 0.56, 0.08);
  umbrellaGroup.add(umbStick, umbCanopy);
  umbrellaGroup.visible = false;
  body.add(umbrellaGroup);
  disposables.push(umbStickGeo, umbStickMat, umbCanopyGeo, umbCanopyMat);

  function setUmbrella(open: boolean) {
    umbrellaGroup.visible = open;
  }

  function setSoulAppearance(accessory?: string, accentHex?: string) {
    const validHex = accentHex && /^#[0-9a-f]{6}$/i.test(accentHex) ? accentHex : '';
    if (validHex) {
      umbCanopyMat.color.set(validHex);
    }
    const acc = accessory || 'none';
    if (acc === lastAccessory && validHex === lastAccentHex) return;
    lastAccessory = acc;
    lastAccentHex = validHex;
    const oldGeos = new Set<THREE.BufferGeometry>();
    const oldMats = new Set<THREE.Material>();
    while (soulAccGroup.children.length > 0) {
      const child = soulAccGroup.children.pop()! as THREE.Mesh;
      if (child.geometry) oldGeos.add(child.geometry);
      if (child.material && !Array.isArray(child.material)) oldMats.add(child.material);
      soulAccGroup.remove(child);
    }
    for (const g of oldGeos) g.dispose();
    for (const m of oldMats) m.dispose();
    if (acc === 'none') return;
    const mat = new THREE.MeshStandardMaterial({
      color: validHex || 0x38bdf8,
      emissive: validHex || 0x38bdf8,
      emissiveIntensity: 0.45,
      roughness: 0.25,
    });
    disposables.push(mat);
    if (acc === 'visor' || acc === 'shades') {
      const g = new THREE.BoxGeometry(0.32, 0.09, 0.06);
      disposables.push(g);
      const m = new THREE.Mesh(g, mat);
      m.position.set(0, 0.02, 0.17);
      soulAccGroup.add(m);
    } else if (acc === 'monocle' || acc === 'glasses') {
      const g = new THREE.TorusGeometry(0.055, 0.014, 6, 12);
      disposables.push(g);
      const r = new THREE.Mesh(g, mat);
      r.position.set(0.075, 0.02, 0.17);
      soulAccGroup.add(r);
      if (acc === 'glasses') {
        const l = r.clone();
        l.position.x = -0.075;
        soulAccGroup.add(l);
      }
    } else if (acc === 'headphones') {
      const bandG = new THREE.TorusGeometry(0.18, 0.022, 6, 14, Math.PI);
      const cupG = new THREE.CylinderGeometry(0.065, 0.065, 0.05, 8);
      cupG.rotateZ(Math.PI / 2);
      disposables.push(bandG, cupG);
      const band = new THREE.Mesh(bandG, mat);
      band.position.y = 0.06;
      const cupL = new THREE.Mesh(cupG, mat);
      cupL.position.set(-0.18, 0.02, 0);
      const cupR = cupL.clone();
      cupR.position.x = 0.18;
      soulAccGroup.add(band, cupL, cupR);
    } else if (acc === 'antenna') {
      const stemG = new THREE.CylinderGeometry(0.012, 0.016, 0.24, 6);
      const tipG = new THREE.SphereGeometry(0.045, 8, 6);
      disposables.push(stemG, tipG);
      const stem = new THREE.Mesh(stemG, mat);
      stem.position.y = 0.24;
      const tip = new THREE.Mesh(tipG, mat);
      tip.position.y = 0.37;
      soulAccGroup.add(stem, tip);
    }
  }

  function setNameplateOpacity(alpha: number) {
    const clamped = Math.max(0, Math.min(1, alpha));
    spriteMat.opacity = clamped;
    nameplate.visible = clamped > 0.04;
  }

  function dispose() {
    nameplateTex?.dispose();
    for (const d of disposables) d.dispose();
  }

  return {
    group,
    body,
    setVisualState,
    setRiding,
    setSoulAppearance,
    setUmbrella,
    setNameplateOpacity,
    animate,
    dispose,
  };
}

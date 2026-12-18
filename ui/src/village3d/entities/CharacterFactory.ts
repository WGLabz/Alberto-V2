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
  setNameplateOffsetY(offsetY: number): void;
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
  let soulAccDisposables: Array<{ dispose(): void }> = [];
  const orbiters: THREE.Object3D[] = [];
  let leftArm: THREE.Object3D | null = null;
  let rightArm: THREE.Object3D | null = null;
  let leftLeg: THREE.Object3D | null = null;
  let rightLeg: THREE.Object3D | null = null;
  let leftKnee: THREE.Object3D | null = null;
  let rightKnee: THREE.Object3D | null = null;
  let isRiding = false;
  let walkPhase = 0;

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

  // Subtle role-aura ground ring so AI agents stay refined and legible without arcade glow
  const auraOuterR =
    kind === 'master' ? 0.56 : kind === 'minion' ? 0.38 : kind === 'helper' ? 0.34 : 0.46;
  const auraGeo = new THREE.RingGeometry(auraOuterR - 0.055, auraOuterR, 24);
  const auraMat = new THREE.MeshBasicMaterial({
    color: 0x38bdf8,
    transparent: true,
    opacity: 0.24,
    side: THREE.DoubleSide,
    depthWrite: false,
  });
  const auraRing = new THREE.Mesh(auraGeo, auraMat);
  auraRing.rotation.x = -Math.PI / 2;
  auraRing.position.y = 0.042;
  group.add(auraRing);
  disposables.push(auraGeo, auraMat);

  // Subtle status badge / eye accent material
  const accentMat = new THREE.MeshStandardMaterial({
    color: 0x38bdf8,
    emissive: 0x38bdf8,
    emissiveIntensity: 1.05,
    roughness: 0.25,
    metalness: 0.35,
  });
  disposables.push(accentMat);

  // Holographic floating work tablet (visible only while actively working at HQ)
  const holoGeo = new THREE.PlaneGeometry(0.42, 0.24);
  const holoMat = new THREE.MeshBasicMaterial({
    color: 0x38bdf8,
    transparent: true,
    opacity: 0.62,
    side: THREE.DoubleSide,
    depthWrite: false,
  });
  const holoScreen = new THREE.Mesh(holoGeo, holoMat);
  const holoY = kind === 'master' ? 1.02 : kind === 'minion' ? 0.62 : 0.88;
  holoScreen.position.set(0, holoY, 0.46);
  holoScreen.rotation.x = -0.35;
  holoScreen.visible = false;
  body.add(holoScreen);
  disposables.push(holoGeo, holoMat);

  const skinMat = new THREE.MeshStandardMaterial({ color: 0xf1c27d, roughness: 0.72, metalness: 0.04 });
  const eyeDarkMat = new THREE.MeshStandardMaterial({ color: 0x111827, roughness: 0.35, metalness: 0.1 });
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

  const makeJointedLeg = (
    thighGeo: THREE.BufferGeometry,
    shinGeo: THREE.BufferGeometry,
    mat: THREE.Material,
    pivotX: number,
    pivotY: number,
    length: number,
  ): { hip: THREE.Group; knee: THREE.Group } => {
    const halfLen = length * 0.5;
    const hip = new THREE.Group();
    hip.position.set(pivotX, pivotY, 0);
    const thigh = new THREE.Mesh(thighGeo, mat);
    thigh.position.y = -halfLen * 0.5;
    hip.add(thigh);

    const knee = new THREE.Group();
    knee.position.set(0, -halfLen * 0.5, 0);
    const shin = new THREE.Mesh(shinGeo, mat);
    shin.position.y = -halfLen * 0.5;
    knee.add(shin);
    thigh.add(knee);

    body.add(hip);
    return { hip, knee };
  };

  if (kind === 'master') {
    // === MASTER: Matured, Dignified Person (Tallest ~1.68u, tailored suit, silver hair & mustache) ===
    const pantsMat = new THREE.MeshStandardMaterial({ color: 0x111827, roughness: 0.68, metalness: 0.1 });
    const coatMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.56, metalness: 0.16 });
    const shirtMat = new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.65 });
    const tieMat = new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.42, metalness: 0.25 });
    const hairMat = new THREE.MeshStandardMaterial({ color: 0xcbd5e1, roughness: 0.62 }); // Distinguished silver-grey

    // Hip-pivoted articulated capsule legs for natural stride & knee-bend sitting
    const thighGeo = new THREE.CapsuleGeometry(0.08, 0.14, 4, 8);
    const shinGeo = new THREE.CapsuleGeometry(0.072, 0.14, 4, 8);
    const lLeg = makeJointedLeg(thighGeo, shinGeo, pantsMat, -0.12, 0.52, 0.52);
    const rLeg = makeJointedLeg(thighGeo, shinGeo, pantsMat, 0.12, 0.52, 0.52);
    leftLeg = lLeg.hip;
    leftKnee = lLeg.knee;
    rightLeg = rLeg.hip;
    rightKnee = rLeg.knee;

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

    // Shoulder-pivoted capsule arms
    const armGeo = new THREE.CapsuleGeometry(0.068, 0.38, 4, 8);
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
      thighGeo,
      shinGeo,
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
    const shortsMat = new THREE.MeshStandardMaterial({ color: 0x312e81, roughness: 0.62, metalness: 0.14 });
    const hoodieMat = new THREE.MeshStandardMaterial({ color: 0xa855f7, roughness: 0.48, metalness: 0.2 });
    const capMat = new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.45, metalness: 0.25 });
    const packMat = new THREE.MeshStandardMaterial({ color: 0x38bdf8, roughness: 0.38, metalness: 0.35 });

    // Hip-pivoted articulated capsule legs
    const thighGeo = new THREE.CapsuleGeometry(0.055, 0.04, 4, 8);
    const shinGeo = new THREE.CapsuleGeometry(0.05, 0.04, 4, 8);
    const lLeg = makeJointedLeg(thighGeo, shinGeo, shortsMat, -0.08, 0.24, 0.24);
    const rLeg = makeJointedLeg(thighGeo, shinGeo, shortsMat, 0.08, 0.24, 0.24);
    leftLeg = lLeg.hip;
    leftKnee = lLeg.knee;
    rightLeg = rLeg.hip;
    rightKnee = rLeg.knee;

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

    // Shoulder-pivoted capsule arms
    const armGeo = new THREE.CapsuleGeometry(0.045, 0.15, 4, 8);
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
      thighGeo,
      shinGeo,
      torsoGeo,
      packGeo,
      armGeo,
      headGeo,
      capDomeGeo,
      capBrimGeo,
      eyeGeo,
    );
  } else if (kind === 'helper') {
    // === HELPER: Sleek Rounded Micro-Artisan Bot ===
    const boxGeo = new THREE.CylinderGeometry(0.15, 0.17, 0.3, 12);
    const boxMat = new THREE.MeshStandardMaterial({ color: 0xf97316, roughness: 0.42, metalness: 0.35 });
    const box = new THREE.Mesh(boxGeo, boxMat);
    box.position.y = 0.24;
    box.userData.hit = hit;
    body.add(box);

    const eyeGeo = new THREE.BoxGeometry(0.16, 0.06, 0.04);
    const eye = new THREE.Mesh(eyeGeo, accentMat);
    eye.position.set(0, 0.28, 0.15);
    body.add(eye);

    disposables.push(boxGeo, boxMat, eyeGeo);
  } else {
    // === BOTS (Memory / Browser / Generic): Bigger Adult Specialist (~1.34u tall) ===
    const jacketColor =
      kind === 'memory' ? 0x15803d : kind === 'browser' ? 0x0284c7 : 0x3b82f6;
    const hairColor =
      kind === 'memory' ? 0x1e293b : kind === 'browser' ? 0x7c2d12 : 0x334155;

    const pantsMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.68, metalness: 0.1 });
    const jacketMat = new THREE.MeshStandardMaterial({ color: jacketColor, roughness: 0.54, metalness: 0.18 });
    const hairMat = new THREE.MeshStandardMaterial({ color: hairColor, roughness: 0.65 });

    // Hip-pivoted articulated capsule legs
    const thighGeo = new THREE.CapsuleGeometry(0.068, 0.1, 4, 8);
    const shinGeo = new THREE.CapsuleGeometry(0.062, 0.1, 4, 8);
    const lLeg = makeJointedLeg(thighGeo, shinGeo, pantsMat, -0.1, 0.42, 0.42);
    const rLeg = makeJointedLeg(thighGeo, shinGeo, pantsMat, 0.1, 0.42, 0.42);
    leftLeg = lLeg.hip;
    leftKnee = lLeg.knee;
    rightLeg = rLeg.hip;
    rightKnee = rLeg.knee;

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

    // Shoulder-pivoted capsule arms
    const armGeo = new THREE.CapsuleGeometry(0.058, 0.3, 4, 8);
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
      thighGeo,
      shinGeo,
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
    auraMat.color.setHex(awake ? colorNum : 0x64748b);
    auraMat.opacity =
      opts.status === 'working' || opts.hasHitl || opts.status === 'input_required'
        ? 0.55
        : awake
          ? 0.24
          : 0.14;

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
    hit.label = opts.label;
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

  let nameplateOffsetY = 0;
  let wasHidden = false;
  let wakeBounceT = 1;

  function animate(
    dt: number,
    elapsed: number,
    walking: boolean,
    working: boolean,
    speed = 2.0,
    sitting = false,
    activity: SittingActivity = working ? 'working' : 'relaxing',
  ) {
    // Detect wake-up transition (hidden -> visible) for subtle spring bounce
    if (!group.visible) {
      wasHidden = true;
    } else if (wasHidden) {
      wasHidden = false;
      wakeBounceT = 0;
    }
    if (wakeBounceT < 1) {
      wakeBounceT = Math.min(1, wakeBounceT + dt * 2.8);
      const s = 1 + Math.sin(wakeBounceT * Math.PI) * 0.14;
      body.scale.set(s, 1 / Math.sqrt(s), s);
    } else if (body.scale.x !== 1) {
      body.scale.set(1, 1, 1);
    }

    // Smooth ground aura ring pulse
    const auraPulse = working
      ? 1 + Math.sin(elapsed * 5.2) * 0.1
      : 1 + Math.sin(elapsed * 2.1) * 0.04;
    auraRing.scale.set(auraPulse, auraPulse, 1);

    // Holographic work screen only while actively working
    const showHolo = working || (sitting && activity === 'working');
    holoScreen.visible = showHolo;
    if (showHolo) {
      holoScreen.position.y = holoY + Math.sin(elapsed * 4.5) * 0.025;
      holoMat.opacity = 0.48 + Math.sin(elapsed * 6.0) * 0.16;
    }

    // Distance-integrated walk cycle phase prevents foot-sliding at sprint speeds (7.4-8.4 u/s)
    const safeDt = Math.min(Math.max(dt, 0.001), 0.1);
    const blend = 1 - Math.exp(-12 * safeDt);
    const phaseScale = kind === 'minion' ? 4.4 : kind === 'master' ? 3.3 : 3.8;
    if (walking && !isRiding) {
      walkPhase += Math.max(0.4, speed) * safeDt * phaseScale;
    }

    const bounceAmp = kind === 'minion' ? 0.095 : kind === 'master' ? 0.045 : 0.065;
    let targetBodyY = 0;
    let targetBodyRotX = 0;
    let targetBodyRotZ = 0;
    let targetLeftArmX = 0;
    let targetRightArmX = 0;
    let targetLeftLegX = 0;
    let targetRightLegX = 0;
    let targetLeftKneeX = 0;
    let targetRightKneeX = 0;

    if (isRiding) {
      // Mounted cleanly on shared world bicycle seat or scooter deck with forward cycling posture
      targetBodyY = kind === 'minion' ? 0.16 : 0.24;
      targetBodyRotX = 0.16;
      targetBodyRotZ = Math.sin(elapsed * 4.5) * 0.03;
      targetLeftArmX = -1.05;
      targetRightArmX = -1.05;
      const pedal = kind === 'minion' ? 0 : Math.sin(elapsed * 11.0) * 0.35;
      targetLeftLegX = -0.35 + pedal;
      targetRightLegX = -0.35 - pedal;
      targetLeftKneeX = kind === 'minion' ? 0.15 : 0.55 + Math.max(0, -pedal) * 0.45;
      targetRightKneeX = kind === 'minion' ? 0.15 : 0.55 + Math.max(0, pedal) * 0.45;
    } else if (walking) {
      targetBodyY = Math.abs(Math.sin(walkPhase)) * bounceAmp;
      targetBodyRotX = Math.min(0.12, 0.03 + speed * 0.01);
      targetBodyRotZ = Math.sin(walkPhase) * (kind === 'minion' ? 0.07 : 0.035);
      const strideAmp = (kind === 'minion' ? 0.7 : 0.52) * Math.min(1.25, 0.78 + speed * 0.08);
      const swing = Math.sin(walkPhase) * strideAmp;
      targetLeftArmX = swing;
      targetRightArmX = -swing;
      targetLeftLegX = -swing;
      targetRightLegX = swing;
      targetLeftKneeX = Math.max(0, Math.sin(walkPhase)) * 0.42;
      targetRightKneeX = Math.max(0, -Math.sin(walkPhase)) * 0.42;
    } else if (sitting) {
      // Seated cleanly on café or office chair with natural bent-knee posture
      const seatDrop = kind === 'minion' ? -0.06 : kind === 'master' ? -0.14 : -0.1;
      targetBodyY = seatDrop + Math.sin(elapsed * 2.4) * 0.012;
      targetBodyRotX = activity === 'working' ? 0.08 : 0.02;
      targetBodyRotZ = 0;
      targetLeftLegX = -1.32;
      targetRightLegX = -1.32;
      targetLeftKneeX = 1.24;
      targetRightKneeX = 1.24;
      if (activity === 'working') {
        targetLeftArmX = -0.85 + Math.sin(elapsed * 15.0) * 0.14;
        targetRightArmX = -0.85 + Math.cos(elapsed * 15.0) * 0.14;
      } else if (activity === 'eating') {
        const sip = Math.max(0, Math.sin(elapsed * 2.2));
        targetLeftArmX = -0.55;
        targetRightArmX = -0.65 - sip * 0.65;
      } else {
        targetLeftArmX = -0.45;
        targetRightArmX = -0.45;
      }
    } else if (working) {
      targetBodyY = Math.sin(elapsed * 6.0) * 0.03;
      targetBodyRotX = 0.08;
      targetBodyRotZ = 0;
      targetLeftArmX = -0.85 + Math.sin(elapsed * 15.0) * 0.16;
      targetRightArmX = -0.85 + Math.cos(elapsed * 15.0) * 0.16;
    } else {
      targetBodyY = Math.sin(elapsed * 2.0) * 0.02;
      targetBodyRotX = 0;
      targetBodyRotZ = Math.sin(elapsed * 0.7) * 0.015;
      targetLeftArmX = Math.sin(elapsed * 1.4) * 0.05;
      targetRightArmX = -Math.sin(elapsed * 1.4) * 0.05;
    }

    body.position.y += (targetBodyY - body.position.y) * blend;
    body.rotation.x += (targetBodyRotX - body.rotation.x) * blend;
    body.rotation.z += (targetBodyRotZ - body.rotation.z) * blend;
    if (leftArm && rightArm) {
      leftArm.rotation.x += (targetLeftArmX - leftArm.rotation.x) * blend;
      rightArm.rotation.x += (targetRightArmX - rightArm.rotation.x) * blend;
    }
    if (leftLeg && rightLeg) {
      leftLeg.position.z = 0;
      rightLeg.position.z = 0;
      leftLeg.rotation.x += (targetLeftLegX - leftLeg.rotation.x) * blend;
      rightLeg.rotation.x += (targetRightLegX - rightLeg.rotation.x) * blend;
    }
    if (leftKnee && rightKnee) {
      leftKnee.rotation.x += (targetLeftKneeX - leftKnee.rotation.x) * blend;
      rightKnee.rotation.x += (targetRightKneeX - rightKnee.rotation.x) * blend;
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
    while (soulAccGroup.children.length > 0) {
      const child = soulAccGroup.children.pop()!;
      soulAccGroup.remove(child);
    }
    for (const d of soulAccDisposables) d.dispose();
    soulAccDisposables = [];
    if (acc === 'none') return;
    const mat = new THREE.MeshLambertMaterial({
      color: validHex || 0x38bdf8,
      emissive: validHex || 0x38bdf8,
      emissiveIntensity: 0.45,
    });
    soulAccDisposables.push(mat);
    if (acc === 'visor' || acc === 'shades') {
      const g = new THREE.BoxGeometry(0.32, 0.09, 0.06);
      soulAccDisposables.push(g);
      const m = new THREE.Mesh(g, mat);
      m.position.set(0, 0.02, 0.17);
      soulAccGroup.add(m);
    } else if (acc === 'monocle' || acc === 'glasses') {
      const g = new THREE.TorusGeometry(0.055, 0.014, 6, 12);
      soulAccDisposables.push(g);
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
      soulAccDisposables.push(bandG, cupG);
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
      soulAccDisposables.push(stemG, tipG);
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

  function setNameplateOffsetY(offsetY: number) {
    if (Math.abs(offsetY - nameplateOffsetY) < 0.005) return;
    nameplateOffsetY += (offsetY - nameplateOffsetY) * 0.25;
    nameplate.position.y = plateHeight + nameplateOffsetY;
  }

  function dispose() {
    nameplateTex?.dispose();
    for (const d of soulAccDisposables) d.dispose();
    soulAccDisposables = [];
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
    setNameplateOffsetY,
    animate,
    dispose,
  };
}

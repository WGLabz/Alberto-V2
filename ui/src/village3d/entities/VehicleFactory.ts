import * as THREE from 'three';

export type VehicleKind = 'bicycle' | 'scooter';

export interface VehicleRig {
  group: THREE.Group;
  spinWheels(dt: number, speed: number): void;
  dispose(): void;
}

/**
 * Lightweight procedural low-poly Bicycle or Electric Scooter (~6 primitives).
 * Reused both for parked boulevard dock props and mounted under riding agents.
 */
export function createVehicleMesh(kind: VehicleKind, colorHex: number): VehicleRig {
  const group = new THREE.Group();
  group.name = `vehicle-${kind}`;

  const disposables: Array<{ dispose(): void }> = [];
  const wheels: THREE.Mesh[] = [];

  const tireMat = new THREE.MeshLambertMaterial({ color: 0x111827 });
  const frameMat = new THREE.MeshLambertMaterial({ color: colorHex });
  const chromeMat = new THREE.MeshLambertMaterial({ color: 0xe2e8f0 });
  const lampMat = new THREE.MeshLambertMaterial({
    color: 0xfef08a,
    emissive: 0xfef08a,
    emissiveIntensity: 1.0,
  });
  disposables.push(tireMat, frameMat, chromeMat, lampMat);

  if (kind === 'scooter') {
    // === ELECTRIC SCOOTER (zippy deck + stem + T-handlebars + twin small wheels) ===
    const wheelGeo = new THREE.CylinderGeometry(0.11, 0.11, 0.07, 10);
    wheelGeo.rotateZ(Math.PI / 2);
    const frontWheel = new THREE.Mesh(wheelGeo, tireMat);
    frontWheel.position.set(0, 0.11, 0.34);
    const backWheel = new THREE.Mesh(wheelGeo, tireMat);
    backWheel.position.set(0, 0.11, -0.32);
    group.add(frontWheel, backWheel);
    wheels.push(frontWheel, backWheel);

    const deckGeo = new THREE.BoxGeometry(0.22, 0.05, 0.66);
    const deck = new THREE.Mesh(deckGeo, frameMat);
    deck.position.set(0, 0.14, 0.0);

    const stemGeo = new THREE.CylinderGeometry(0.028, 0.032, 0.68, 6);
    const stem = new THREE.Mesh(stemGeo, chromeMat);
    stem.position.set(0, 0.48, 0.3);
    stem.rotation.x = -0.14;

    const barGeo = new THREE.CylinderGeometry(0.022, 0.022, 0.38, 6);
    barGeo.rotateZ(Math.PI / 2);
    const bar = new THREE.Mesh(barGeo, tireMat);
    bar.position.set(0, 0.8, 0.25);

    const lampGeo = new THREE.SphereGeometry(0.045, 6, 6);
    const lamp = new THREE.Mesh(lampGeo, lampMat);
    lamp.position.set(0, 0.72, 0.31);

    group.add(deck, stem, bar, lamp);
    disposables.push(wheelGeo, deckGeo, stemGeo, barGeo, lampGeo);
  } else {
    // === VILLAGE BICYCLE (classic diamond frame + twin wheels + handlebars + front light) ===
    const wheelGeo = new THREE.TorusGeometry(0.2, 0.04, 6, 14);
    wheelGeo.rotateY(Math.PI / 2);
    const frontWheel = new THREE.Mesh(wheelGeo, tireMat);
    frontWheel.position.set(0, 0.22, 0.44);
    const backWheel = new THREE.Mesh(wheelGeo, tireMat);
    backWheel.position.set(0, 0.22, -0.42);
    group.add(frontWheel, backWheel);
    wheels.push(frontWheel, backWheel);

    const topTubeGeo = new THREE.BoxGeometry(0.06, 0.06, 0.78);
    const topTube = new THREE.Mesh(topTubeGeo, frameMat);
    topTube.position.set(0, 0.46, 0.02);

    const forkGeo = new THREE.CylinderGeometry(0.025, 0.025, 0.56, 6);
    const fork = new THREE.Mesh(forkGeo, chromeMat);
    fork.position.set(0, 0.44, 0.39);
    fork.rotation.x = -0.18;

    const seatPostGeo = new THREE.CylinderGeometry(0.025, 0.025, 0.42, 6);
    const seatPost = new THREE.Mesh(seatPostGeo, chromeMat);
    seatPost.position.set(0, 0.42, -0.2);
    const seatGeo = new THREE.BoxGeometry(0.16, 0.05, 0.22);
    const seat = new THREE.Mesh(seatGeo, tireMat);
    seat.position.set(0, 0.63, -0.22);

    const barGeo = new THREE.CylinderGeometry(0.022, 0.022, 0.48, 6);
    barGeo.rotateZ(Math.PI / 2);
    const bar = new THREE.Mesh(barGeo, chromeMat);
    bar.position.set(0, 0.7, 0.34);

    const lampGeo = new THREE.SphereGeometry(0.05, 6, 6);
    const lamp = new THREE.Mesh(lampGeo, lampMat);
    lamp.position.set(0, 0.62, 0.44);

    group.add(topTube, fork, seatPost, seat, bar, lamp);
    disposables.push(wheelGeo, topTubeGeo, forkGeo, seatPostGeo, seatGeo, barGeo, lampGeo);
  }

  function spinWheels(dt: number, speed: number) {
    const spin = dt * speed * (kind === 'scooter' ? 6.5 : 4.2);
    for (const w of wheels) {
      w.rotation.x += spin;
    }
  }

  function dispose() {
    for (const d of disposables) d.dispose();
  }

  return { group, spinWheels, dispose };
}

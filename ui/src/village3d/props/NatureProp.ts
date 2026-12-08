import * as THREE from 'three';
import { ENVIRONMENT_PALETTES } from '../engine/LightingTheme';
import type { PropMountContext, TimeOfDayPhase, VillageProp } from '../types';

/**
 * Natural village greenery & funky boulevard landmarks:
 * - Organic broadleaf Oak trees (tapered trunks + 3 asymmetric leafy clusters w/ per-tree green shades)
 * - 3-tier varied Pine trees (staggered canopies w/ natural tilt & tint variation)
 * - Grounding bushes & low-poly mossy boulders along park borders (instanced)
 * - Plaza Crystal Fountain, Duck Pond (with swimming rubber duck), and Dev Coffee Cart
 */
export class NatureProp implements VillageProp {
  readonly id = 'village-nature';
  private group = new THREE.Group();
  private spireCrystal: THREE.Mesh | null = null;
  private duckGroup: THREE.Group | null = null;
  private oakLeafMat: THREE.MeshLambertMaterial | null = null;
  private pineLeafMat: THREE.MeshLambertMaterial | null = null;
  private bushMat: THREE.MeshLambertMaterial | null = null;
  private grassTuftMat: THREE.MeshLambertMaterial | null = null;
  private poolLightMat: THREE.MeshLambertMaterial | null = null;
  private poolGlowMat: THREE.MeshBasicMaterial | null = null;
  private disposables: Array<{ dispose(): void }> = [];

  mount(ctx: PropMountContext) {
    this.group.name = 'village-nature';
    const palette = ENVIRONMENT_PALETTES[ctx.phase];
    const dummy = new THREE.Object3D();
    const color = new THREE.Color();

    // 1. Broadleaf Organic Oak Trees (tapered trunk + 3 asymmetric leafy icosahedron puffs)
    const oakCoords: Array<[number, number, number]> = [
      [-13.8, -11.2, 1.15],
      [-7.2, -11.5, 1.22],
      [4.5, -11.6, 1.05],
      [11.2, -11.5, 1.18],
      [-15.0, -7.0, 1.0],
      [15.0, -7.2, 1.08],
      [-10.8, 8.2, 1.1],
      [10.8, 8.2, 1.05],
      [-4.8, 8.5, 0.95],
      [9.4, 7.6, 0.92],
    ];

    const oakTrunkGeo = new THREE.CylinderGeometry(0.11, 0.22, 1.25, 7);
    const trunkMat = new THREE.MeshLambertMaterial({ color: 0x5b4030 });
    const puffGeo = new THREE.IcosahedronGeometry(0.82, 1);
    this.oakLeafMat = new THREE.MeshLambertMaterial({ color: palette.treeColor });

    const oakTrunks = new THREE.InstancedMesh(oakTrunkGeo, trunkMat, oakCoords.length);
    const oakPuffs = new THREE.InstancedMesh(puffGeo, this.oakLeafMat, oakCoords.length * 3);

    oakCoords.forEach(([x, z, s], i) => {
      const tiltX = ((i % 3) - 1) * 0.06;
      const tiltZ = (((i + 1) % 3) - 1) * 0.06;
      dummy.position.set(x, 0.62 * s, z);
      dummy.rotation.set(tiltX, i * 1.1, tiltZ);
      dummy.scale.set(s, s, s);
      dummy.updateMatrix();
      oakTrunks.setMatrixAt(i, dummy.matrix);

      // 3 overlapping asymmetric foliage clusters per oak
      const offsets: Array<[number, number, number, number]> = [
        [0, 1.75, 0, 1.0],
        [0.48, 1.48, 0.25, 0.78],
        [-0.44, 1.52, -0.28, 0.74],
      ];
      offsets.forEach(([ox, oy, oz, ps], j) => {
        const idx = i * 3 + j;
        dummy.position.set(x + ox * s, oy * s, z + oz * s);
        dummy.rotation.set(j * 0.5, i * 1.3 + j, j * 0.3);
        dummy.scale.set(s * ps, s * ps * 0.85, s * ps);
        dummy.updateMatrix();
        oakPuffs.setMatrixAt(idx, dummy.matrix);

        // Subtle per-cluster sunlit / shaded green variation
        const luma = 0.86 + ((i * 7 + j * 13) % 5) * 0.07;
        color.setRGB(luma, Math.min(1.12, luma * 1.05), luma * 0.92);
        oakPuffs.setColorAt(idx, color);
      });
    });
    oakTrunks.instanceMatrix.needsUpdate = true;
    oakPuffs.instanceMatrix.needsUpdate = true;
    if (oakPuffs.instanceColor) oakPuffs.instanceColor.needsUpdate = true;
    this.group.add(oakTrunks, oakPuffs);
    this.disposables.push(oakTrunkGeo, trunkMat, puffGeo, this.oakLeafMat);

    // 2. 3-Tier Natural Pine Trees (staggered canopies + gentle lean)
    const pineCoords: Array<[number, number, number]> = [
      [-10.6, -11.8, 1.12],
      [-4.2, -11.9, 1.02],
      [7.6, -11.6, 1.18],
      [14.4, -11.3, 1.24],
      [-14.6, 8.1, 1.15],
      [14.6, 8.1, 1.08],
      [-6.8, 8.4, 0.96],
      [6.4, 8.4, 1.02],
    ];

    const pineTrunkGeo = new THREE.CylinderGeometry(0.1, 0.18, 0.95, 6);
    const tier1Geo = new THREE.ConeGeometry(0.95, 1.15, 7);
    const tier2Geo = new THREE.ConeGeometry(0.74, 1.05, 7);
    const tier3Geo = new THREE.ConeGeometry(0.5, 0.95, 7);
    this.pineLeafMat = new THREE.MeshLambertMaterial({ color: palette.treeColor });

    const pTrunks = new THREE.InstancedMesh(pineTrunkGeo, trunkMat, pineCoords.length);
    const t1 = new THREE.InstancedMesh(tier1Geo, this.pineLeafMat, pineCoords.length);
    const t2 = new THREE.InstancedMesh(tier2Geo, this.pineLeafMat, pineCoords.length);
    const t3 = new THREE.InstancedMesh(tier3Geo, this.pineLeafMat, pineCoords.length);

    pineCoords.forEach(([x, z, s], i) => {
      dummy.position.set(x, 0.48 * s, z);
      dummy.rotation.set(0, i * 0.8, 0);
      dummy.scale.set(s, s, s);
      dummy.updateMatrix();
      pTrunks.setMatrixAt(i, dummy.matrix);

      const shade = 0.82 + (i % 4) * 0.06;
      color.setRGB(shade * 0.9, shade, shade * 0.96);

      dummy.position.set(x, 1.25 * s, z);
      dummy.rotation.set(0, i * 0.9, 0);
      dummy.updateMatrix();
      t1.setMatrixAt(i, dummy.matrix);
      t1.setColorAt(i, color);

      dummy.position.set(x, 1.92 * s, z);
      dummy.rotation.set(0, i * 0.9 + 0.55, 0);
      dummy.updateMatrix();
      t2.setMatrixAt(i, dummy.matrix);
      t2.setColorAt(i, color);

      dummy.position.set(x, 2.52 * s, z);
      dummy.rotation.set(0, i * 0.9 + 1.1, 0);
      dummy.updateMatrix();
      t3.setMatrixAt(i, dummy.matrix);
      t3.setColorAt(i, color);
    });
    for (const m of [pTrunks, t1, t2, t3]) {
      m.instanceMatrix.needsUpdate = true;
      if (m.instanceColor) m.instanceColor.needsUpdate = true;
      this.group.add(m);
    }
    this.disposables.push(pineTrunkGeo, tier1Geo, tier2Geo, tier3Geo, this.pineLeafMat);

    // 3. Low Bushes & Mossy Boulders grounding the trees & corners (2 instanced draw calls)
    const bushCoords: Array<[number, number, number]> = [
      [-12.2, -10.8, 0.65],
      [-5.6, -11.2, 0.58],
      [6.1, -11.2, 0.62],
      [12.8, -10.9, 0.7],
      [-3.4, 5.2, 0.48],
      [4.2, 6.9, 0.52],
      [-13.0, 7.6, 0.68],
      [13.0, 7.6, 0.64],
      [-8.5, 7.8, 0.56],
      [8.5, 7.8, 0.54],
    ];
    const bushGeo = new THREE.DodecahedronGeometry(0.55, 0);
    this.bushMat = new THREE.MeshLambertMaterial({ color: palette.treeColor });
    const bushes = new THREE.InstancedMesh(bushGeo, this.bushMat, bushCoords.length);
    bushCoords.forEach(([x, z, s], i) => {
      dummy.position.set(x, 0.24 * s, z);
      dummy.rotation.set(0, i * 1.4, 0);
      dummy.scale.set(s * 1.25, s * 0.72, s);
      dummy.updateMatrix();
      bushes.setMatrixAt(i, dummy.matrix);
    });
    bushes.instanceMatrix.needsUpdate = true;
    this.group.add(bushes);

    const rockCoords: Array<[number, number, number]> = [
      [-14.2, -8.5, 0.55],
      [14.2, -8.6, 0.5],
      [-3.6, 6.2, 0.4],
      [4.3, 6.2, 0.38],
      [-12.0, 8.6, 0.48],
      [12.2, 8.5, 0.52],
    ];
    const rockGeo = new THREE.DodecahedronGeometry(0.45, 0);
    const rockMat = new THREE.MeshLambertMaterial({ color: 0x64748b });
    const rocks = new THREE.InstancedMesh(rockGeo, rockMat, rockCoords.length);
    rockCoords.forEach(([x, z, s], i) => {
      dummy.position.set(x, 0.16 * s, z);
      dummy.rotation.set(i * 0.5, i * 1.1, i * 0.3);
      dummy.scale.set(s * 1.3, s * 0.68, s);
      dummy.updateMatrix();
      rocks.setMatrixAt(i, dummy.matrix);
    });
    rocks.instanceMatrix.needsUpdate = true;
    this.group.add(rocks);
    this.disposables.push(bushGeo, this.bushMat, rockGeo, rockMat);

    // 3b. Instanced 3D Green Grass Tufts scattered across the park lawn (1 draw call!)
    const tuftGeo = new THREE.ConeGeometry(0.11, 0.34, 4);
    this.grassTuftMat = new THREE.MeshLambertMaterial({ color: palette.ground });
    const tuftPositions: Array<[number, number, number]> = [];
    for (let i = 0; i < 240 && tuftPositions.length < 130; i++) {
      const gx = -15.5 + ((i * 73) % 310) * 0.1;
      const gz = -12.5 + ((i * 119) % 220) * 0.1;
      // Skip main boulevard road, Royal Avenue, Central HQ plaza + perimeter walkways, Duck Pool, Playground & footpaths
      if (Math.abs(gz) < 2.2) continue;
      if (Math.abs(gx) < 1.5 && gz < 0 && gz > -10.5) continue;
      if (Math.abs(gx) < 4.7 && gz > -7.0 && gz < -0.5) continue;
      if (gx > -7.1 && gx < -4.1 && gz > -4.9 && gz < -1.9) continue; // Fountain clearance
      if (gx > -1.3 && gx < 4.0 && gz > 2.0 && gz < 6.8) continue; // Pool + pool path + playground path
      if (gx > -4.2 && gx < 1.2 && gz > 6.3 && gz < 9.9) continue; // Playground
      if (gz > 1.6 && gz < 5.8 && (Math.abs(gx - 10.8) < 2.1 || Math.abs(gx - 15.0) < 1.8 || Math.abs(gx + 12.4) < 1.8)) continue;
      tuftPositions.push([gx, gz, 0.75 + (i % 5) * 0.14]);
    }
    const grassTufts = new THREE.InstancedMesh(tuftGeo, this.grassTuftMat, tuftPositions.length);
    tuftPositions.forEach(([x, z, s], i) => {
      dummy.position.set(x, 0.14 * s, z);
      dummy.rotation.set(((i % 3) - 1) * 0.12, i * 1.1, (((i + 1) % 3) - 1) * 0.12);
      dummy.scale.set(s, s, s);
      dummy.updateMatrix();
      grassTufts.setMatrixAt(i, dummy.matrix);
      const v = 0.88 + (i % 4) * 0.09;
      color.setRGB(v * 0.85, Math.min(1.25, v * 1.15), v * 0.8);
      grassTufts.setColorAt(i, color);
    });
    grassTufts.instanceMatrix.needsUpdate = true;
    if (grassTufts.instanceColor) grassTufts.instanceColor.needsUpdate = true;
    this.group.add(grassTufts);
    this.disposables.push(tuftGeo, this.grassTuftMat);

    // 4. Plaza Crystal Fountain (West HQ shoulder — clean clearance from West Perimeter Walkway at x = -3.8)
    const fountain = new THREE.Group();
    fountain.position.set(-5.6, 0, -3.4);

    const basinGeo = new THREE.CylinderGeometry(1.05, 1.2, 0.35, 12);
    const basinMat = new THREE.MeshLambertMaterial({ color: 0x475569 });
    const basin = new THREE.Mesh(basinGeo, basinMat);
    basin.position.y = 0.18;
    fountain.add(basin);

    const waterGeo = new THREE.CylinderGeometry(0.88, 0.88, 0.08, 12);
    const waterMat = new THREE.MeshLambertMaterial({
      color: 0x38bdf8,
      emissive: 0x0284c7,
      emissiveIntensity: 0.55,
    });
    const water = new THREE.Mesh(waterGeo, waterMat);
    water.position.y = 0.36;
    fountain.add(water);

    const spireGeo = new THREE.OctahedronGeometry(0.35, 0);
    const spireMat = new THREE.MeshLambertMaterial({
      color: 0x38bdf8,
      emissive: 0x38bdf8,
      emissiveIntensity: 0.95,
    });
    this.spireCrystal = new THREE.Mesh(spireGeo, spireMat);
    this.spireCrystal.position.y = 1.15;
    fountain.add(this.spireCrystal);

    this.group.add(fountain);
    this.disposables.push(basinGeo, basinMat, waterGeo, waterMat, spireGeo, spireMat);

    // 5. Village Duck Pool (Set cleanly back from Boulevard roadside at z = 5.1, with wire safety fence & pool lights!)
    const pond = new THREE.Group();
    pond.position.set(1.9, 0, 5.1);

    const pondRimGeo = new THREE.BoxGeometry(3.1, 0.22, 2.3);
    const pondRim = new THREE.Mesh(pondRimGeo, basinMat);
    pondRim.position.y = 0.09;
    pond.add(pondRim);

    const pondWaterGeo = new THREE.BoxGeometry(2.68, 0.14, 1.88);
    const pondWater = new THREE.Mesh(pondWaterGeo, waterMat);
    pondWater.position.y = 0.14;
    pond.add(pondWater);

    // Underwater aqua LED strip lights + soft surface glow (brightens at dusk/night)
    this.poolLightMat = new THREE.MeshLambertMaterial({
      color: 0x7dd3fc,
      emissive: 0x38bdf8,
      emissiveIntensity: palette.isDarkSky ? 1.5 : 0.65,
    });
    const ledHGeo = new THREE.BoxGeometry(2.58, 0.05, 0.05);
    const ledN = new THREE.Mesh(ledHGeo, this.poolLightMat);
    ledN.position.set(0, 0.19, -0.92);
    const ledS = new THREE.Mesh(ledHGeo, this.poolLightMat);
    ledS.position.set(0, 0.19, 0.92);
    const ledVGeo = new THREE.BoxGeometry(0.05, 0.05, 1.78);
    const ledW = new THREE.Mesh(ledVGeo, this.poolLightMat);
    ledW.position.set(-1.32, 0.19, 0);
    const ledE = new THREE.Mesh(ledVGeo, this.poolLightMat);
    ledE.position.set(1.32, 0.19, 0);
    pond.add(ledN, ledS, ledW, ledE);

    const poolGlowGeo = new THREE.PlaneGeometry(4.2, 3.3);
    this.poolGlowMat = new THREE.MeshBasicMaterial({
      color: 0x38bdf8,
      transparent: true,
      opacity: palette.isDarkSky ? 0.24 : 0.06,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    const poolGlow = new THREE.Mesh(poolGlowGeo, this.poolGlowMat);
    poolGlow.rotation.x = -Math.PI / 2;
    poolGlow.position.y = 0.22;
    pond.add(poolGlow);

    // Safety Wire Boundary Fence around the Pool + 4 Corner Pool Bollard Lights
    const fencePostGeo = new THREE.CylinderGeometry(0.032, 0.036, 0.56, 6);
    const fencePostMat = new THREE.MeshLambertMaterial({ color: 0x1e293b });
    const wireMat = new THREE.MeshLambertMaterial({ color: 0x94a3b8 });
    const cornerOrbGeo = new THREE.SphereGeometry(0.085, 8, 8);
    const fx = 1.72;
    const fz = 1.32;
    const postPositions: Array<[number, number, boolean]> = [
      [-fx, -fz, true],
      [0, -fz, false],
      [fx, -fz, true],
      [-fx, fz, true],
      [0, fz, false],
      [fx, fz, true],
      [-fx, 0, false],
      [fx, 0, false],
    ];
    for (const [px, pz, isCorner] of postPositions) {
      const post = new THREE.Mesh(fencePostGeo, fencePostMat);
      post.position.set(px, 0.28, pz);
      pond.add(post);
      if (isCorner) {
        const orb = new THREE.Mesh(cornerOrbGeo, this.poolLightMat);
        orb.position.set(px, 0.6, pz);
        pond.add(orb);
      }
    }
    const wireHGeo = new THREE.CylinderGeometry(0.012, 0.012, fx * 2, 5);
    wireHGeo.rotateZ(Math.PI / 2);
    const wireVGeo = new THREE.CylinderGeometry(0.012, 0.012, fz * 2, 5);
    wireVGeo.rotateX(Math.PI / 2);
    for (const wy of [0.24, 0.44]) {
      const wN = new THREE.Mesh(wireHGeo, wireMat);
      wN.position.set(0, wy, -fz);
      const wS = new THREE.Mesh(wireHGeo, wireMat);
      wS.position.set(0, wy, fz);
      const wW = new THREE.Mesh(wireVGeo, wireMat);
      wW.position.set(-fx, wy, 0);
      const wE = new THREE.Mesh(wireVGeo, wireMat);
      wE.position.set(fx, wy, 0);
      pond.add(wN, wS, wW, wE);
    }

    this.duckGroup = new THREE.Group();
    this.duckGroup.position.set(0.3, 0.24, 0.1);
    const duckBodyGeo = new THREE.BoxGeometry(0.34, 0.2, 0.42);
    const duckMat = new THREE.MeshLambertMaterial({ color: 0xfacc15 });
    const duckBody = new THREE.Mesh(duckBodyGeo, duckMat);
    const duckHeadGeo = new THREE.BoxGeometry(0.22, 0.2, 0.22);
    const duckHead = new THREE.Mesh(duckHeadGeo, duckMat);
    duckHead.position.set(0, 0.17, 0.16);
    const beakGeo = new THREE.BoxGeometry(0.12, 0.06, 0.12);
    const beakMat = new THREE.MeshLambertMaterial({ color: 0xf97316 });
    const beak = new THREE.Mesh(beakGeo, beakMat);
    beak.position.set(0, 0.15, 0.3);
    this.duckGroup.add(duckBody, duckHead, beak);
    pond.add(this.duckGroup);

    this.group.add(pond);
    this.disposables.push(
      pondRimGeo,
      pondWaterGeo,
      this.poolLightMat,
      ledHGeo,
      ledVGeo,
      poolGlowGeo,
      this.poolGlowMat,
      fencePostGeo,
      fencePostMat,
      wireMat,
      cornerOrbGeo,
      wireHGeo,
      wireVGeo,
      duckBodyGeo,
      duckMat,
      duckHeadGeo,
      beakGeo,
      beakMat,
    );

    // 6. Cozy Dev Coffee Cart on Boulevard South-East corner (clear of Pool path & Workshop)
    const cart = new THREE.Group();
    cart.position.set(3.45, 0, 2.35);
    cart.rotation.y = Math.PI - 0.3;

    const cartBodyGeo = new THREE.BoxGeometry(1.15, 0.72, 0.65);
    const cartBodyMat = new THREE.MeshLambertMaterial({ color: 0x7c2d12 });
    const cartBody = new THREE.Mesh(cartBodyGeo, cartBodyMat);
    cartBody.position.y = 0.42;
    cart.add(cartBody);

    const cartRoofGeo = new THREE.BoxGeometry(1.3, 0.12, 0.85);
    const cartRoofMat = new THREE.MeshLambertMaterial({ color: 0xf59e0b });
    const cartRoof = new THREE.Mesh(cartRoofGeo, cartRoofMat);
    cartRoof.position.y = 1.38;
    cart.add(cartRoof);

    const poleGeo = new THREE.CylinderGeometry(0.03, 0.03, 0.7, 6);
    const poleMat = new THREE.MeshLambertMaterial({ color: 0xe2e8f0 });
    const p1 = new THREE.Mesh(poleGeo, poleMat);
    p1.position.set(-0.52, 1.05, 0.28);
    const p2 = new THREE.Mesh(poleGeo, poleMat);
    p2.position.set(0.52, 1.05, 0.28);
    cart.add(p1, p2);

    const cupGeo = new THREE.CylinderGeometry(0.14, 0.1, 0.22, 8);
    const cupMat = new THREE.MeshLambertMaterial({
      color: 0xfef3c7,
      emissive: 0xf59e0b,
      emissiveIntensity: 0.5,
    });
    const cup = new THREE.Mesh(cupGeo, cupMat);
    cup.position.y = 1.55;
    cart.add(cup);

    this.group.add(cart);
    this.disposables.push(
      cartBodyGeo,
      cartBodyMat,
      cartRoofGeo,
      cartRoofMat,
      poleGeo,
      poleMat,
      cupGeo,
      cupMat,
    );

    ctx.root.add(this.group);
  }

  onEnvironment(phase: TimeOfDayPhase) {
    const p = ENVIRONMENT_PALETTES[phase];
    this.oakLeafMat?.color.setHex(p.treeColor);
    this.pineLeafMat?.color.setHex(p.treeColor);
    this.bushMat?.color.setHex(p.treeColor);
    this.grassTuftMat?.color.setHex(p.ground);
    if (this.poolLightMat) {
      this.poolLightMat.emissiveIntensity = p.isDarkSky ? 1.5 : 0.65;
    }
    if (this.poolGlowMat) {
      this.poolGlowMat.opacity = p.isDarkSky ? 0.24 : 0.06;
    }
  }

  update(dt: number, elapsed: number) {
    if (this.spireCrystal) {
      this.spireCrystal.rotation.y += dt * 1.1;
      this.spireCrystal.position.y = 1.15 + Math.sin(elapsed * 2.4) * 0.12;
    }
    if (this.duckGroup) {
      const angle = elapsed * 0.45;
      this.duckGroup.position.x = Math.cos(angle) * 0.58;
      this.duckGroup.position.z = Math.sin(angle) * 0.58;
      this.duckGroup.position.y = 0.22 + Math.sin(elapsed * 3.0) * 0.035;
      this.duckGroup.rotation.y = -angle;
    }
  }

  dispose() {
    for (const d of this.disposables) d.dispose();
  }
}

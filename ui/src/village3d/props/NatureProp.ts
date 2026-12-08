import * as THREE from 'three';
import { ENVIRONMENT_PALETTES, getSurfaceTexture } from '../engine/LightingTheme';
import type { PropMountContext, TimeOfDayPhase, VillageProp } from '../types';

/**
 * Generates an organic faceted low-poly mountain peak with displaced ridges,
 * asymmetric shoulders, and altitude-blended vertex colors (mossy skirt -> granite -> jagged snowline).
 */
function createNaturalMountainGeometry(
  radius: number,
  height: number,
  seed: number,
  hasSnow: boolean,
): THREE.BufferGeometry {
  const raw = new THREE.ConeGeometry(radius, height, 11, 5, false);
  raw.translate(0, height * 0.5, 0);
  const pos = raw.attributes.position;

  // Deterministic organic ridge & shoulder displacement
  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i);
    const y = pos.getY(i);
    const z = pos.getZ(i);
    const hNorm = Math.max(0, Math.min(1, y / height));
    const angle = Math.atan2(z, x);

    // Zero displacement at ground skirt so mountain sits flush; craggy ridges on slopes
    const radialScale =
      1 +
      Math.sin(angle * 3 + seed * 1.7) * 0.22 * (1 - hNorm * 0.5) +
      Math.cos(angle * 5 - seed * 2.3 + hNorm * 3.2) * 0.14 * (1 - hNorm * 0.35);
    const leanX = Math.sin(seed * 1.9) * radius * 0.16 * hNorm;
    const leanZ = Math.cos(seed * 1.3) * radius * 0.14 * hNorm;
    const ny =
      hNorm > 0.05 && hNorm < 0.96
        ? y + Math.sin(angle * 4 + hNorm * 6 + seed) * height * 0.045
        : y;

    pos.setXYZ(i, x * radialScale + leanX, ny, z * radialScale + leanZ);
  }

  const geo = raw.toNonIndexed();
  raw.dispose();
  geo.computeVertexNormals();

  // Per-vertex natural alpine coloring (grassy foothill -> granite rock -> jagged snowline)
  const gPos = geo.attributes.position;
  const colors = new Float32Array(gPos.count * 3);
  const cFoot = new THREE.Color(0x4b6b4f);
  const cRockDark = new THREE.Color(0x526071);
  const cRockLight = new THREE.Color(0x6e7d8f);
  const cSnow = new THREE.Color(0xf1f5f9);
  const tmp = new THREE.Color();

  for (let i = 0; i < gPos.count; i += 3) {
    // Average face height & angle for crisp flat-shaded per-facet natural color
    const cy = (gPos.getY(i) + gPos.getY(i + 1) + gPos.getY(i + 2)) / 3;
    const cx = (gPos.getX(i) + gPos.getX(i + 1) + gPos.getX(i + 2)) / 3;
    const cz = (gPos.getZ(i) + gPos.getZ(i + 1) + gPos.getZ(i + 2)) / 3;
    const hNorm = Math.max(0, Math.min(1, cy / height));
    const ang = Math.atan2(cz, cx);
    const snowLine = 0.66 + Math.sin(ang * 4 + seed) * 0.08 + Math.cos(ang * 2 - seed) * 0.05;

    if (hasSnow && hNorm >= snowLine) {
      tmp.copy(cSnow);
    } else if (hNorm < 0.24) {
      tmp.copy(cFoot).lerp(cRockDark, hNorm / 0.24);
    } else {
      const rockMix = ((Math.sin(ang * 3 + cy * 0.5 + seed) + 1) * 0.5) * 0.7;
      tmp.copy(cRockDark).lerp(cRockLight, rockMix);
    }
    for (let k = 0; k < 3; k++) {
      colors[(i + k) * 3] = tmp.r;
      colors[(i + k) * 3 + 1] = tmp.g;
      colors[(i + k) * 3 + 2] = tmp.b;
    }
  }
  geo.setAttribute('color', new THREE.BufferAttribute(colors, 3));
  return geo;
}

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
  private mountainMat: THREE.MeshLambertMaterial | null = null;
  private hillMat: THREE.MeshLambertMaterial | null = null;
  private tunnelLampMat: THREE.MeshLambertMaterial | null = null;
  private poolLightMat: THREE.MeshLambertMaterial | null = null;
  private poolGlowMat: THREE.MeshBasicMaterial | null = null;
  private birdsGroup: THREE.Group | null = null;
  private birds: Array<{
    group: THREE.Group;
    wingL: THREE.Mesh;
    wingR: THREE.Mesh;
    cx: number;
    cz: number;
    rx: number;
    rz: number;
    y: number;
    speed: number;
    phase: number;
  }> = [];
  private critters: Array<{
    group: THREE.Group;
    tail?: THREE.Mesh;
    kind: 'dog' | 'bunny' | 'sheep' | 'chicken';
    cx: number;
    cz: number;
    radius: number;
    speed: number;
    phase: number;
  }> = [];
  private disposables: Array<{ dispose(): void }> = [];

  mount(ctx: PropMountContext) {
    this.group.name = 'village-nature';
    const palette = ENVIRONMENT_PALETTES[ctx.phase];
    const dummy = new THREE.Object3D();
    const color = new THREE.Color();

    // 0. Natural Sculpted Alpine Mountain Range + Rolling Grassy Foothills framing the Valley
    this.mountainMat = new THREE.MeshLambertMaterial({
      color: palette.isDarkSky ? 0x64748b : 0xffffff,
      vertexColors: true,
      flatShading: true,
    });
    this.hillMat = new THREE.MeshLambertMaterial({
      color: palette.ground,
      flatShading: true,
    });

    // Soft organic rolling hills blending flat meadow into mountain foothills & flanks
    const hillSpecs: Array<[number, number, number, number, number]> = [
      [-32, -22, 12, 3.2, 1.3],
      [-18, -21, 10, 2.8, 1.1],
      [-4, -22, 11, 3.0, 1.2],
      [12, -21.5, 11, 2.9, 1.15],
      [26, -21, 12, 3.3, 1.25],
      [-36, -12.5, 9.0, 2.8, 1.3],
      [36, -12.5, 9.0, 2.9, 1.3],
      [-32, 14, 11, 2.2, 1.2],
      [32, 14, 11, 2.3, 1.2],
    ];
    for (let i = 0; i < hillSpecs.length; i++) {
      const [hx, hz, rad, bh, stretch] = hillSpecs[i];
      const hGeo = new THREE.SphereGeometry(rad, 9, 5, 0, Math.PI * 2, 0, Math.PI * 0.5);
      hGeo.scale(stretch, bh / rad, 0.85);
      const hill = new THREE.Mesh(hGeo, this.hillMat);
      hill.position.set(hx, -0.15, hz);
      hill.rotation.y = i * 0.8;
      this.group.add(hill);
      this.disposables.push(hGeo);
    }
    this.disposables.push(this.hillMat);

    // Sweeping 16-peak sculpted alpine range (foreground ridges + tall snow-capped back peaks)
    // [x, z, radius, height, hasSnow]
    const mountainSpecs: Array<[number, number, number, number, boolean]> = [
      // Main North-West to North-East alpine range
      [-42, -22, 10.5, 14.5, true],
      [-31, -28, 12.0, 18.5, true],
      [-20, -30, 11.5, 17.0, true],
      [-9, -32, 13.0, 20.5, true],
      [3, -33, 13.5, 22.0, true],
      [15, -31, 12.2, 19.0, true],
      [27, -29, 11.8, 17.5, true],
      [39, -24, 11.0, 15.0, true],
      // Secondary lower shoulder ridges (adds natural overlapping silhouettes)
      [-46, -16, 8.5, 10.2, false],
      [-25, -24, 8.2, 11.0, false],
      [-13, -25, 8.6, 11.8, false],
      [-1, -26, 9.0, 12.4, false],
      [11, -25, 8.4, 11.5, false],
      [23, -24, 8.2, 11.2, false],
      [45, -16, 8.8, 10.6, false],
      [0, -40, 15.0, 25.0, true],
    ];
    for (let i = 0; i < mountainSpecs.length; i++) {
      const [mx, mz, rad, h, snow] = mountainSpecs[i];
      const peakGeo = createNaturalMountainGeometry(rad, h, i + 1.3, snow);
      const peak = new THREE.Mesh(peakGeo, this.mountainMat);
      peak.position.set(mx, -0.15, mz);
      this.group.add(peak);
      this.disposables.push(peakGeo);
    }
    this.disposables.push(this.mountainMat);

    // 0b. Arched Stone Hillside Highway Tunnels at West & East Valley Passes (x = ±36, z = 0)
    // Cars & motorbikes pass cleanly through the open arched bore instead of clipping through hills!
    this.mountHighwayTunnels(palette);

    // 1. Broadleaf Organic Oak Trees (Curated parks + Extended 360° Deep Woodland Ring)
    const oakCoords: Array<[number, number, number]> = [
      // North foothills & behind Master Manor
      [-13.8, -11.8, 1.15],
      [-7.2, -12.2, 1.22],
      [4.5, -12.2, 1.05],
      [11.2, -12.0, 1.18],
      [-19.5, -14.2, 1.28],
      [-10.2, -16.2, 1.2],
      [8.4, -16.0, 1.25],
      [18.8, -14.0, 1.22],
      // West forest flanking West Playground
      [-16.2, -7.2, 1.08],
      [-23.2, -6.5, 1.24],
      [-24.8, 1.8, 1.18],
      [-24.2, 8.8, 1.22],
      [-16.5, 10.6, 1.14],
      // East forest flanking East Lakeside Pool & Office Campus (clear of Office at x=24.5, z=-4.4)
      [16.2, -7.2, 1.1],
      [29.8, -6.5, 1.22],
      [25.8, 2.6, 1.15],
      [24.5, 8.6, 1.25],
      [17.2, 10.4, 1.16],
      // South park & woodland belt (clear of expanded Minion Township x ∈ [-16.5, +12.5], z ∈ [9.5, 25.5])
      [14.8, 12.6, 1.15],
      [14.2, 18.2, 1.22],
      [-18.2, 13.8, 1.18],
      [-18.0, 20.2, 1.22],
      [-2.0, 27.4, 1.24],
      [7.5, 27.2, 1.2],
    ];

    // Procedurally extend deep oak woodland ring out to r = 52 (same single InstancedMesh draw call!)
    for (let i = 0; i < 65; i++) {
      const ang = (i * 2.39996) % (Math.PI * 2); // Golden-angle natural forest distribution
      const rad = 25.5 + ((i * 19) % 27);
      const ox = Math.cos(ang) * rad;
      const oz = Math.sin(ang) * rad - 2.0;
      if (oz < -20.5) continue; // Keep clear of mountain cliffs
      if (Math.abs(oz) < 3.0) continue; // Keep extended forest highway corridor clear!
      if (Math.abs(oz + 8.2) < 2.2 && Math.abs(ox) < 27.0) continue; // Keep Uptown Ave clear
      if (ox > -17.5 && ox < 13.5 && oz > 9.2 && oz < 26.5) continue; // Keep Expanded Minion Township clear
      if (ox > 19.5 && ox < 29.5 && oz > -8.2 && oz < -0.5) continue; // Keep East Outskirts Office Campus clear
      if (ox > 18.2 && ox < 24.2 && oz > 1.5 && oz < 7.8) continue; // Keep East Pool clear
      if (ox > -23.7 && ox < -17.0 && oz > 1.5 && oz < 8.0) continue; // Keep West Playground clear
      if (oz < -1.2 && oz > -7.2 && (Math.abs(ox + 18.2) < 3.4 || Math.abs(ox - 17.2) < 3.0)) continue; // Cinema & Clocktower
      oakCoords.push([ox, oz, 1.05 + (i % 5) * 0.14]);
    }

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

    // 2. 3-Tier Natural Pine Trees (Dense Mountain Foothills + East/West/South Forest)
    const pineCoords: Array<[number, number, number]> = [
      // Mountain foothills
      [-21.5, -16.8, 1.32],
      [-16.2, -17.5, 1.26],
      [-12.6, -15.8, 1.18],
      [-6.4, -17.2, 1.3],
      [-2.2, -17.8, 1.24],
      [3.8, -17.5, 1.28],
      [12.2, -16.6, 1.22],
      [16.8, -17.2, 1.3],
      [21.6, -16.4, 1.28],
      // Outer North-East & North-West flanks
      [-10.6, -12.4, 1.12],
      [-4.2, -12.5, 1.02],
      [7.6, -12.2, 1.18],
      [14.4, -12.0, 1.24],
      [-21.8, -10.5, 1.25],
      [21.8, -10.2, 1.25],
      // West Playground Forest backdrop
      [-24.6, -2.8, 1.18],
      [-25.4, 5.2, 1.3],
      [-22.5, 11.4, 1.26],
      [-18.8, 12.2, 1.2],
      // East Pool Forest backdrop (clear of Office Campus front steps & road)
      [29.6, -2.6, 1.2],
      [25.2, 5.4, 1.28],
      [22.6, 11.2, 1.24],
      [19.2, 12.0, 1.2],
      // South woodland perimeter (clear of expanded Minion Township x ∈ [-16.5, +12.5], z ∈ [9.5, 25.5])
      [-18.2, 11.4, 1.15],
      [15.6, 11.4, 1.12],
      [-18.5, 17.8, 1.28],
      [15.4, 17.6, 1.26],
      [-9.5, 27.6, 1.24],
      [5.5, 27.8, 1.22],
    ];

    // Procedurally extend deep alpine pine forest across foothills & 360° outskirts (zero extra draw calls!)
    for (let i = 0; i < 130; i++) {
      const ang = (i * 2.39996 + 0.55) % (Math.PI * 2);
      const rad = 24.0 + ((i * 23) % 34);
      const px = Math.cos(ang) * rad;
      const pz = Math.sin(ang) * rad - 3.5;
      if (pz < -24.5) continue;
      if (Math.abs(pz) < 3.0) continue; // Keep extended forest highway corridor clear!
      if (Math.abs(pz + 8.2) < 2.2 && Math.abs(px) < 27.0) continue; // Keep Uptown Ave clear
      if (px > -17.5 && px < 13.5 && pz > 9.2 && pz < 26.5) continue; // Keep Expanded Minion Township clear
      if (px > 19.5 && px < 29.5 && pz > -8.2 && pz < -0.5) continue; // Keep Office Campus clear
      if (px > 18.2 && px < 24.2 && pz > 1.5 && pz < 7.8) continue;
      if (px > -23.7 && px < -17.0 && pz > 1.5 && pz < 8.0) continue;
      if (pz < -1.2 && pz > -7.2 && (Math.abs(px + 18.2) < 3.4 || Math.abs(px - 17.2) < 3.0)) continue;
      pineCoords.push([px, pz, 1.08 + (i % 6) * 0.13]);
    }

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
      [-11.8, 6.9, 0.62],
      [11.4, 6.9, 0.6],
      [-8.5, 7.1, 0.54],
      [8.5, 7.1, 0.52],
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
      [-16.4, -10.2, 0.55],
      [15.4, -10.2, 0.5],
      [-3.6, 6.2, 0.4],
      [4.3, 6.2, 0.38],
      [-11.4, 10.3, 0.48],
      [11.4, 10.3, 0.52],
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

    // 3b. Instanced 3D Green Grass Tufts scattered across the valley lawn (1 draw call!)
    const tuftGeo = new THREE.ConeGeometry(0.11, 0.34, 4);
    this.grassTuftMat = new THREE.MeshLambertMaterial({ color: palette.ground });
    const tuftPositions: Array<[number, number, number]> = [];
    for (let i = 0; i < 340 && tuftPositions.length < 180; i++) {
      const gx = -24.5 + ((i * 73) % 490) * 0.1;
      const gz = -16.5 + ((i * 119) % 290) * 0.1;
      // Skip main boulevard road, Royal Avenue, Central HQ plaza + perimeter walkways, Fountain, East Pool, West Playground & venues
      if (Math.abs(gz) < 2.2) continue;
      if (Math.abs(gx) < 1.5 && gz < 0 && gz > -10.5) continue;
      if (Math.abs(gx) < 4.7 && gz > -7.0 && gz < -0.5) continue;
      if (gx > -7.1 && gx < -4.1 && gz > -4.9 && gz < -1.9) continue; // Fountain clearance
      if (gx > 18.2 && gx < 22.8 && gz > 1.8 && gz < 7.0) continue; // East Outskirts Pool + path
      if (gx > -22.2 && gx < -16.8 && gz > 1.8 && gz < 7.6) continue; // West Outskirts Playground + path
      if (gz > 1.6 && gz < 5.8 && (Math.abs(gx - 10.8) < 2.1 || Math.abs(gx - 15.0) < 1.8 || Math.abs(gx + 12.4) < 1.8 || Math.abs(gx - 5.6) < 2.0)) continue;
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

    // 5. Countryside Duck Pool (Outside city in East Outskirts at x = 21.2, z = 5.2, with wire safety fence & pool lights!)
    const pond = new THREE.Group();
    pond.position.set(21.2, 0, 5.2);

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

    // 7. Wooden Park Benches (Central Lawn, East Pool Viewing Apron, West Playground, Fountain Plaza)
    const benchWoodMat = new THREE.MeshLambertMaterial({ color: 0x78350f });
    const benchLegMat = new THREE.MeshLambertMaterial({ color: 0x1e293b });
    const bSeatGeo = new THREE.BoxGeometry(1.15, 0.07, 0.36);
    const bBackGeo = new THREE.BoxGeometry(1.15, 0.28, 0.06);
    const bLegGeo = new THREE.BoxGeometry(0.08, 0.28, 0.3);
    const benchSpecs: Array<[number, number, number]> = [
      [0.8, 3.3, Math.PI],        // Central South Park Lawn facing Boulevard
      [21.2, 3.18, 0],            // East Lakeside Pool Viewing Bench facing Pool
      [-17.8, 4.1, -Math.PI / 2], // West Playground Bench facing Play Area
      [-5.6, -1.95, Math.PI],     // Plaza Fountain Bench facing Fountain
    ];
    for (const [bx, bz, rot] of benchSpecs) {
      const b = new THREE.Group();
      b.position.set(bx, 0, bz);
      b.rotation.y = rot;
      const seat = new THREE.Mesh(bSeatGeo, benchWoodMat);
      seat.position.y = 0.28;
      const back = new THREE.Mesh(bBackGeo, benchWoodMat);
      back.position.set(0, 0.44, -0.15);
      const l1 = new THREE.Mesh(bLegGeo, benchLegMat);
      l1.position.set(-0.44, 0.14, 0);
      const l2 = new THREE.Mesh(bLegGeo, benchLegMat);
      l2.position.set(0.44, 0.14, 0);
      b.add(seat, back, l1, l2);
      this.group.add(b);
    }
    this.disposables.push(benchWoodMat, benchLegMat, bSeatGeo, bBackGeo, bLegGeo);

    // 8. Daytime Soaring Flock of Birds (visible dawn/day/dusk, roosting at night!)
    this.birdsGroup = new THREE.Group();
    this.birdsGroup.visible = ctx.phase !== 'night';
    const birdBodyGeo = new THREE.BoxGeometry(0.14, 0.08, 0.28);
    const birdWingGeo = new THREE.BoxGeometry(0.32, 0.03, 0.14);
    const birdMat = new THREE.MeshLambertMaterial({ color: 0xf8fafc });
    const birdSpecs: Array<[number, number, number, number, number, number]> = [
      [-6, -8, 12, 7, 8.8, 0.32],
      [-4, -6, 13, 8, 9.4, 0.29],
      [8, -10, 14, 7, 10.2, 0.26],
      [12, 2, 10, 6, 8.4, 0.34],
      [-14, 1, 11, 6, 9.0, 0.31],
      [0, -14, 16, 8, 11.0, 0.24],
    ];
    birdSpecs.forEach(([cx, cz, rx, rz, y, speed], idx) => {
      const bg = new THREE.Group();
      const bBody = new THREE.Mesh(birdBodyGeo, birdMat);
      const wingL = new THREE.Mesh(birdWingGeo, birdMat);
      wingL.position.set(-0.18, 0.02, 0);
      const wingR = new THREE.Mesh(birdWingGeo, birdMat);
      wingR.position.set(0.18, 0.02, 0);
      bg.add(bBody, wingL, wingR);
      this.birdsGroup!.add(bg);
      this.birds.push({ group: bg, wingL, wingR, cx, cz, rx, rz, y, speed, phase: idx * 1.15 });
    });
    this.group.add(this.birdsGroup);
    this.disposables.push(birdBodyGeo, birdWingGeo, birdMat);

    // 9. Friendly Village Animals (1 Park Dog + 2 Meadow Bunnies + 2 Grazing Sheep — clear of all roads & water!)
    const dogMat = new THREE.MeshLambertMaterial({ color: 0xb45309 });
    const earMat = new THREE.MeshLambertMaterial({ color: 0x78350f });
    const dogGroup = new THREE.Group();
    const dBodyGeo = new THREE.BoxGeometry(0.24, 0.2, 0.44);
    const dHeadGeo = new THREE.BoxGeometry(0.2, 0.18, 0.2);
    const dLegGeo = new THREE.BoxGeometry(0.06, 0.16, 0.06);
    const dTailGeo = new THREE.BoxGeometry(0.05, 0.16, 0.05);
    const dBody = new THREE.Mesh(dBodyGeo, dogMat);
    dBody.position.y = 0.22;
    const dHead = new THREE.Mesh(dHeadGeo, dogMat);
    dHead.position.set(0, 0.32, 0.24);
    const dTail = new THREE.Mesh(dTailGeo, earMat);
    dTail.position.set(0, 0.32, -0.22);
    dTail.rotation.x = -0.5;
    for (const [lx, lz] of [
      [-0.08, 0.14],
      [0.08, 0.14],
      [-0.08, -0.14],
      [0.08, -0.14],
    ]) {
      const leg = new THREE.Mesh(dLegGeo, earMat);
      leg.position.set(lx, 0.08, lz);
      dogGroup.add(leg);
    }
    dogGroup.add(dBody, dHead, dTail);
    this.group.add(dogGroup);
    this.critters.push({
      group: dogGroup,
      tail: dTail,
      kind: 'dog',
      cx: 0.4,
      cz: 5.4,
      radius: 1.4,
      speed: 0.55,
      phase: 0,
    });

    // 2 Grazing Fluffy Sheep in the West & East Meadows
    const woolMat = new THREE.MeshLambertMaterial({ color: 0xf8fafc });
    const faceMat = new THREE.MeshLambertMaterial({ color: 0x334155 });
    const sBodyGeo = new THREE.BoxGeometry(0.42, 0.34, 0.56);
    const sHeadGeo = new THREE.BoxGeometry(0.22, 0.22, 0.24);
    const sheepPlots: Array<[number, number, number]> = [
      [-15.5, 8.2, 0.0],
      [16.2, 8.6, 2.1],
    ];
    for (const [sx, sz, ph] of sheepPlots) {
      const sg = new THREE.Group();
      const sb = new THREE.Mesh(sBodyGeo, woolMat);
      sb.position.y = 0.34;
      const sh = new THREE.Mesh(sHeadGeo, faceMat);
      sh.position.set(0, 0.38, 0.32);
      for (const [lx, lz] of [
        [-0.14, 0.18],
        [0.14, 0.18],
        [-0.14, -0.18],
        [0.14, -0.18],
      ]) {
        const leg = new THREE.Mesh(dLegGeo, faceMat);
        leg.position.set(lx, 0.1, lz);
        sg.add(leg);
      }
      sg.add(sb, sh);
      this.group.add(sg);
      this.critters.push({ group: sg, kind: 'sheep', cx: sx, cz: sz, radius: 0.9, speed: 0.22, phase: ph });
    }

    // Hopping Park Bunnies near Playground, South Meadow & Minion Township Playground!
    const bunnyGeo = new THREE.BoxGeometry(0.18, 0.16, 0.24);
    const bunnyEarGeo = new THREE.BoxGeometry(0.05, 0.14, 0.05);
    const bunnyMat = new THREE.MeshLambertMaterial({ color: 0xe2e8f0 });
    const bunnyPlots: Array<[number, number, number]> = [
      [-16.8, 3.2, 0.7],
      [6.2, 8.4, 3.1],
      [-5.1, 16.4, 1.4],
      [-2.8, 17.6, 4.2],
    ];
    for (const [bx, bz, ph] of bunnyPlots) {
      const bg = new THREE.Group();
      const bb = new THREE.Mesh(bunnyGeo, bunnyMat);
      bb.position.y = 0.1;
      const eL = new THREE.Mesh(bunnyEarGeo, bunnyMat);
      eL.position.set(-0.05, 0.22, 0.06);
      const eR = new THREE.Mesh(bunnyEarGeo, bunnyMat);
      eR.position.set(0.05, 0.22, 0.06);
      bg.add(bb, eL, eR);
      this.group.add(bg);
      this.critters.push({ group: bg, kind: 'bunny', cx: bx, cz: bz, radius: 0.75, speed: 0.45, phase: ph });
    }

    // 3 Strutting Chickens pecking around Minion Township & Mini-Playground!
    const chickBodyGeo = new THREE.BoxGeometry(0.16, 0.14, 0.2);
    const chickHeadGeo = new THREE.BoxGeometry(0.1, 0.1, 0.1);
    const chickBeakGeo = new THREE.ConeGeometry(0.03, 0.07, 4);
    chickBeakGeo.rotateX(Math.PI / 2);
    const chickCombGeo = new THREE.BoxGeometry(0.03, 0.05, 0.07);
    const chickWhiteMat = new THREE.MeshLambertMaterial({ color: 0xfefce8 });
    const chickAmberMat = new THREE.MeshLambertMaterial({ color: 0xd97706 });
    const chickCombMat = new THREE.MeshLambertMaterial({ color: 0xef4444 });
    const chickBeakMat = new THREE.MeshLambertMaterial({ color: 0xf59e0b });
    const chickenPlots: Array<[number, number, number, boolean]> = [
      [-4.2, 16.1, 0.4, true],
      [-3.1, 15.6, 2.3, false],
      [-5.6, 15.5, 4.5, true],
    ];
    for (const [cx, cz, ph, isWhite] of chickenPlots) {
      const cg = new THREE.Group();
      const featherMat = isWhite ? chickWhiteMat : chickAmberMat;
      const cb = new THREE.Mesh(chickBodyGeo, featherMat);
      cb.position.y = 0.13;
      const ch = new THREE.Mesh(chickHeadGeo, featherMat);
      ch.position.set(0, 0.23, 0.11);
      const beak = new THREE.Mesh(chickBeakGeo, chickBeakMat);
      beak.position.set(0, 0.22, 0.18);
      const comb = new THREE.Mesh(chickCombGeo, chickCombMat);
      comb.position.set(0, 0.3, 0.11);
      cg.add(cb, ch, beak, comb);
      this.group.add(cg);
      this.critters.push({ group: cg, kind: 'chicken', cx, cz, radius: 0.65, speed: 0.58, phase: ph });
    }

    this.disposables.push(
      chickBodyGeo,
      chickHeadGeo,
      chickBeakGeo,
      chickCombGeo,
      chickWhiteMat,
      chickAmberMat,
      chickCombMat,
      chickBeakMat,
    );

    this.disposables.push(
      dogMat,
      earMat,
      dBodyGeo,
      dHeadGeo,
      dLegGeo,
      dTailGeo,
      woolMat,
      faceMat,
      sBodyGeo,
      sHeadGeo,
      bunnyGeo,
      bunnyEarGeo,
      bunnyMat,
    );

    ctx.root.add(this.group);
  }

  private mountHighwayTunnels(palette: (typeof ENVIRONMENT_PALETTES)[TimeOfDayPhase]) {
    // Twin stone-arched hillside highway tunnels at West (-36) & East (+36) ends of Main Boulevard (z = 0).
    // Cars & motorbikes enter the dark arched bore and emerge cleanly from the opposite valley pass!
    const stoneMat = new THREE.MeshLambertMaterial({
      color: 0x64748b,
      map: getSurfaceTexture('stone'),
    });
    const trimStoneMat = new THREE.MeshLambertMaterial({
      color: 0x94a3b8,
      map: getSurfaceTexture('stone'),
    });
    const interiorMat = new THREE.MeshLambertMaterial({
      color: 0x0f172a,
      side: THREE.DoubleSide,
    });
    this.tunnelLampMat = new THREE.MeshLambertMaterial({
      color: 0xfef08a,
      emissive: 0xf59e0b,
      emissiveIntensity: palette.isDarkSky ? 1.6 : 0.75,
    });

    const tunnelLen = 8.4;
    const archRadius = 2.05;
    const archBaseY = 1.05;

    // Open arched tunnel barrel along X axis
    const barrelGeo = new THREE.CylinderGeometry(
      archRadius,
      archRadius,
      tunnelLen,
      14,
      1,
      true,
      0,
      Math.PI,
    );
    barrelGeo.rotateZ(Math.PI / 2);

    // Outer stone shell slightly larger than dark interior barrel
    const outerShellGeo = new THREE.CylinderGeometry(
      archRadius + 0.24,
      archRadius + 0.24,
      tunnelLen + 0.1,
      14,
      1,
      true,
      0,
      Math.PI,
    );
    outerShellGeo.rotateZ(Math.PI / 2);

    // Stone portal arch rings framing tunnel mouth
    const portalArchGeo = new THREE.TorusGeometry(archRadius + 0.12, 0.24, 6, 14, Math.PI);
    portalArchGeo.rotateY(Math.PI / 2);

    // Side concrete retaining walls flanking road curbs (inner face at |z| = 1.82, clear of curbs at ±1.73)
    const sideWallGeo = new THREE.BoxGeometry(tunnelLen + 0.2, 1.25, 0.48);
    const portalPillarGeo = new THREE.BoxGeometry(0.55, 1.55, 0.62);
    // Dark backplate deep inside the outer end of the tunnel so traffic disappears into darkness
    const backWallGeo = new THREE.PlaneGeometry(4.4, 3.3);
    backWallGeo.rotateY(Math.PI / 2);

    // Curved grassy turf shell wrapping OVER the outer stone arch (never intrudes into inner tunnel bore)
    const ridgeCapGeo = new THREE.CylinderGeometry(
      archRadius + 0.46,
      archRadius + 0.46,
      tunnelLen + 0.25,
      12,
      1,
      false,
      0,
      Math.PI,
    );
    ridgeCapGeo.rotateZ(Math.PI / 2);
    const flankHillGeo = new THREE.SphereGeometry(4.4, 9, 5, 0, Math.PI * 2, 0, Math.PI * 0.5);
    flankHillGeo.scale(1.35, 0.85, 0.9);
    const backMoundGeo = new THREE.SphereGeometry(5.6, 10, 6, 0, Math.PI * 2, 0, Math.PI * 0.5);
    backMoundGeo.scale(0.85, 0.95, 1.15);

    const lampGeo = new THREE.BoxGeometry(0.45, 0.08, 0.22);
    const beaconGeo = new THREE.SphereGeometry(0.11, 6, 6);

    const hillMat = this.hillMat ?? stoneMat;

    for (const side of [-1, 1] as const) {
      const tGroup = new THREE.Group();
      const centerX = side * 37.5;
      tGroup.position.set(centerX, 0, 0);

      const barrel = new THREE.Mesh(barrelGeo, interiorMat);
      barrel.position.y = archBaseY;
      const outerShell = new THREE.Mesh(outerShellGeo, stoneMat);
      outerShell.position.y = archBaseY;
      tGroup.add(barrel, outerShell);

      // Left & right retaining walls
      const wallN = new THREE.Mesh(sideWallGeo, stoneMat);
      wallN.position.set(0, 0.62, -2.06);
      const wallS = new THREE.Mesh(sideWallGeo, stoneMat);
      wallS.position.set(0, 0.62, 2.06);
      tGroup.add(wallN, wallS);

      // Town-facing stone portal arch + buttress pillars + glowing marker beacons
      const mouthX = -side * (tunnelLen * 0.5);
      const arch = new THREE.Mesh(portalArchGeo, trimStoneMat);
      arch.position.set(mouthX, archBaseY, 0);
      const pN = new THREE.Mesh(portalPillarGeo, trimStoneMat);
      pN.position.set(mouthX, 0.78, -2.14);
      const pS = new THREE.Mesh(portalPillarGeo, trimStoneMat);
      pS.position.set(mouthX, 0.78, 2.14);
      const bN = new THREE.Mesh(beaconGeo, this.tunnelLampMat);
      bN.position.set(mouthX - side * 0.26, 1.62, -2.14);
      const bS = new THREE.Mesh(beaconGeo, this.tunnelLampMat);
      bS.position.set(mouthX - side * 0.26, 1.62, 2.14);
      tGroup.add(arch, pN, pS, bN, bS);

      // Dark back wall + mountain hillside capping the far end of the tunnel (behind farX = 4.1)
      const farX = side * (tunnelLen * 0.5 - 0.1);
      const backPlane = new THREE.Mesh(backWallGeo, interiorMat);
      backPlane.position.set(farX, 1.6, 0);
      const backMound = new THREE.Mesh(backMoundGeo, hillMat);
      backMound.position.set(side * (tunnelLen * 0.5 + 4.9), -0.15, 0);
      tGroup.add(backPlane, backMound);

      // Grassy hillside flanking North & South + curved turf shell over tunnel arch
      const ridgeCap = new THREE.Mesh(ridgeCapGeo, hillMat);
      ridgeCap.position.set(side * 0.15, archBaseY, 0);
      const flankN = new THREE.Mesh(flankHillGeo, hillMat);
      flankN.position.set(side * 0.4, -0.15, -6.1);
      const flankS = new THREE.Mesh(flankHillGeo, hillMat);
      flankS.position.set(side * 0.4, -0.15, 6.1);
      tGroup.add(ridgeCap, flankN, flankS);

      // Warm ceiling lamps inside tunnel bore
      for (const lx of [-2.2, 0, 2.2]) {
        const lamp = new THREE.Mesh(lampGeo, this.tunnelLampMat);
        lamp.position.set(lx, archBaseY + archRadius - 0.14, 0);
        tGroup.add(lamp);
      }

      this.group.add(tGroup);
    }

    this.disposables.push(
      stoneMat,
      trimStoneMat,
      interiorMat,
      this.tunnelLampMat,
      barrelGeo,
      outerShellGeo,
      portalArchGeo,
      sideWallGeo,
      portalPillarGeo,
      backWallGeo,
      ridgeCapGeo,
      flankHillGeo,
      backMoundGeo,
      lampGeo,
      beaconGeo,
    );
  }

  onEnvironment(phase: TimeOfDayPhase) {
    const p = ENVIRONMENT_PALETTES[phase];
    this.oakLeafMat?.color.setHex(p.treeColor);
    this.pineLeafMat?.color.setHex(p.treeColor);
    this.bushMat?.color.setHex(p.treeColor);
    this.grassTuftMat?.color.setHex(p.ground);
    if (this.mountainMat) {
      // Tint vertex-colored alpine mountains cleanly by time of day
      const mTint =
        phase === 'night'
          ? 0x56657a
          : phase === 'dusk'
            ? 0xd8b4a0
            : phase === 'dawn'
              ? 0xe8d5c4
              : 0xffffff;
      this.mountainMat.color.setHex(mTint);
    }
    if (this.hillMat) {
      this.hillMat.color.setHex(p.ground);
    }
    if (this.tunnelLampMat) {
      this.tunnelLampMat.emissiveIntensity = p.isDarkSky ? 1.6 : 0.75;
    }
    if (this.poolLightMat) {
      this.poolLightMat.emissiveIntensity = p.isDarkSky ? 1.5 : 0.65;
    }
    if (this.poolGlowMat) {
      this.poolGlowMat.opacity = p.isDarkSky ? 0.24 : 0.06;
    }
    if (this.birdsGroup) {
      this.birdsGroup.visible = phase !== 'night';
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
    if (this.birdsGroup && this.birdsGroup.visible) {
      for (const b of this.birds) {
        const a = elapsed * b.speed + b.phase;
        const x = b.cx + Math.cos(a) * b.rx;
        const z = b.cz + Math.sin(a) * b.rz;
        const dx = -Math.sin(a) * b.rx;
        const dz = Math.cos(a) * b.rz;
        b.group.position.set(x, b.y + Math.sin(elapsed * 1.3 + b.phase) * 0.45, z);
        b.group.rotation.y = Math.atan2(dx, dz);
        const flap = Math.sin(elapsed * 8.5 + b.phase * 2) * 0.45;
        b.wingL.rotation.z = flap;
        b.wingR.rotation.z = -flap;
      }
    }
    for (const c of this.critters) {
      const a = elapsed * c.speed + c.phase;
      const x = c.cx + Math.cos(a) * c.radius;
      const z = c.cz + Math.sin(a) * c.radius;
      const dx = -Math.sin(a) * c.radius;
      const dz = Math.cos(a) * c.radius;
      const hop =
        c.kind === 'bunny'
          ? Math.abs(Math.sin(elapsed * 4.5 + c.phase)) * 0.18
          : c.kind === 'chicken'
            ? Math.abs(Math.sin(elapsed * 8.0 + c.phase)) * 0.05
            : c.kind === 'dog'
              ? Math.abs(Math.sin(elapsed * 7.0)) * 0.05
              : 0;
      c.group.position.set(x, c.kind === 'chicken' || (c.kind === 'bunny' && c.cz > 12) ? 0.08 + hop : hop, z);
      c.group.rotation.y = Math.atan2(dx, dz);
      if (c.kind === 'chicken') {
        c.group.rotation.x = Math.max(0, Math.sin(elapsed * 3.2 + c.phase * 2)) * 0.28;
      }
      if (c.tail) {
        c.tail.rotation.z = Math.sin(elapsed * 12.0) * 0.45;
      }
    }
  }

  dispose() {
    for (const d of this.disposables) d.dispose();
  }
}

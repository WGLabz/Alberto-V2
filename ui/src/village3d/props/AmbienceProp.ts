import * as THREE from 'three';
import {
  ENVIRONMENT_PALETTES,
  getRadialGlowTexture,
  getSkyGradientTexture,
  paintSkyGradientCanvas,
  resolveBlendedEnvironment,
  sunPositionForHour,
} from '../engine/LightingTheme';
import { resolveCityClock } from '../engine/CityClock';
import type { PropMountContext, TimeOfDayPhase, VillageProp } from '../types';

/**
 * Real-time Day/Night Atmosphere:
 * - Procedural gradient Sky Dome + Celestial Sun / Moon orb
 * - Starfield + Slow-drifting low-poly clouds
 * - Vintage overhanging wrought-iron village lantern streetlamps (instanced!)
 *   with flared plinth, arm facing inward onto road, hanging lantern, light cone & ground pool
 * - Single-draw-call drifting fireflies
 */
export class AmbienceProp implements VillageProp {
  readonly id = 'village-ambience';
  private group = new THREE.Group();
  private skyMat: THREE.MeshBasicMaterial | null = null;
  private skyCanvas: HTMLCanvasElement | null = null;
  private skyTex: THREE.CanvasTexture | null = null;
  private celestialMesh: THREE.Mesh | null = null;
  private celestialMat: THREE.MeshBasicMaterial | null = null;
  private starMat: THREE.PointsMaterial | null = null;
  private cloudMat: THREE.MeshLambertMaterial | null = null;
  private clouds: THREE.Group[] = [];
  private bulbMat: THREE.MeshLambertMaterial | null = null;
  private coneMat: THREE.MeshBasicMaterial | null = null;
  private haloMat: THREE.MeshBasicMaterial | null = null;
  private fireflyMat: THREE.PointsMaterial | null = null;
  private fireflies: THREE.Points | null = null;
  private basePositions: Float32Array | null = null;
  private disposables: Array<{ dispose(): void }> = [];

  mount(ctx: PropMountContext) {
    this.group.name = 'village-ambience';
    const palette = ENVIRONMENT_PALETTES[ctx.phase];

    // 1. Gradient Sky Dome (smooth 32-segment dome enclosing the full Mega-Metropolis & distant sun)
    const skyGeo = new THREE.SphereGeometry(340, 32, 20);
    if (typeof document !== 'undefined') {
      const sc = document.createElement('canvas');
      sc.width = 4;
      sc.height = 128;
      paintSkyGradientCanvas(sc, palette.skyTop, palette.skyHorizon);
      const st = new THREE.CanvasTexture(sc);
      st.colorSpace = THREE.SRGBColorSpace;
      st.needsUpdate = true;
      this.skyCanvas = sc;
      this.skyTex = st;
      this.disposables.push(st);
    }
    this.skyMat = new THREE.MeshBasicMaterial({
      map: this.skyTex ?? getSkyGradientTexture(ctx.phase),
      side: THREE.BackSide,
      depthWrite: false,
      fog: false,
    });
    const skyMesh = new THREE.Mesh(skyGeo, this.skyMat);
    skyMesh.userData.noShadowCast = true;
    this.group.add(skyMesh);
    this.disposables.push(skyGeo, this.skyMat);

    // 2. Celestial Sun / Moon Orb (smooth sphere so it never looks like a jagged polygon from any angle)
    const celGeo = new THREE.SphereGeometry(3.6, 24, 16);
    this.celestialMat = new THREE.MeshBasicMaterial({
      color: ctx.phase === 'night' ? 0xe2e8f0 : ctx.phase === 'dusk' ? 0xff8c5a : 0xfff3b0,
      fog: false,
    });
    this.celestialMesh = new THREE.Mesh(celGeo, this.celestialMat);
    this.celestialMesh.userData.noShadowCast = true;
    this.celestialMesh.position.copy(sunPositionForHour(ctx.hour));
    this.group.add(this.celestialMesh);
    this.disposables.push(celGeo, this.celestialMat);

    // 3. Starfield
    const STAR_COUNT = 95;
    const starPos = new Float32Array(STAR_COUNT * 3);
    for (let i = 0; i < STAR_COUNT; i++) {
      const theta = ((i * 137.5) % 360) * (Math.PI / 180);
      const phi = 0.2 + ((i * 29) % 55) * 0.018;
      const r = 96;
      starPos[i * 3] = r * Math.sin(phi) * Math.cos(theta);
      starPos[i * 3 + 1] = Math.abs(r * Math.cos(phi)) + 6;
      starPos[i * 3 + 2] = r * Math.sin(phi) * Math.sin(theta);
    }
    const starGeo = new THREE.BufferGeometry();
    starGeo.setAttribute('position', new THREE.BufferAttribute(starPos, 3));
    this.starMat = new THREE.PointsMaterial({
      color: 0xe2e8f0,
      size: 0.36,
      transparent: true,
      opacity: palette.starOpacity,
      depthWrite: false,
      fog: false,
    });
    this.group.add(new THREE.Points(starGeo, this.starMat));
    this.disposables.push(starGeo, this.starMat);

    // 4. Drifting Low-Poly Clouds
    const puffGeo = new THREE.IcosahedronGeometry(1.1, 0);
    this.cloudMat = new THREE.MeshLambertMaterial({
      color: palette.cloudColor,
      transparent: true,
      opacity: palette.cloudOpacity,
    });
    const cloudConfigs: Array<[number, number, number, number]> = [
      [-32, 29.5, -22, 1.35],
      [18, 32.0, -18, 1.15],
      [-28, 27.5, 16, 1.1],
      [44, 30.2, 14, 1.25],
    ];
    for (const [cx, cy, cz, scale] of cloudConfigs) {
      const cg = new THREE.Group();
      cg.position.set(cx, cy, cz);
      cg.scale.setScalar(scale);
      const p1 = new THREE.Mesh(puffGeo, this.cloudMat);
      const p2 = new THREE.Mesh(puffGeo, this.cloudMat);
      p2.position.set(1.1, -0.15, 0.2);
      p2.scale.setScalar(0.78);
      const p3 = new THREE.Mesh(puffGeo, this.cloudMat);
      p3.position.set(-1.0, -0.2, -0.15);
      p3.scale.setScalar(0.72);
      cg.add(p1, p2, p3);
      this.group.add(cg);
      this.clouds.push(cg);
    }
    this.disposables.push(puffGeo, this.cloudMat);

    // 5. Vintage Overhanging Village Lantern Streetlamps (all InstancedMesh!)
    // [x, z, armYaw] where armYaw points the hanging lantern inward over the road
    const lampSpecs: Array<[number, number, number]> = [
      // Far-West Grand Memory Library & Roastery Campus (outer edge of twin footpaths at z = ±2.66)
      [-84.0, -2.66, 0],
      [-72.0, -2.66, 0],
      [-62.0, -2.66, 0],            // West outer boulevard (clear of Artisan Quarter connector at x=-54)
      [-46.0, -2.66, 0],
      [-37.5, -2.66, 0],
      [-84.0, 2.66, Math.PI],
      [-72.0, 2.66, Math.PI],
      [-62.0, 2.66, Math.PI],
      [-46.0, 2.66, Math.PI],
      [-37.5, 2.66, Math.PI],
      // Downtown & Boulevard (outer edge of twin footpaths at z = ±2.66)
      [-25.0, -2.66, 0],            // Far West Forest Highway lamp
      [-15.6, -2.66, 0],            // Clear of Cinema bike racks & bench
      [-12.5, -2.66, 0],            // North footpath outer edge -> overhangs South (+Z)
      [-6.8, -2.66, 0],
      [6.8, -2.66, 0],
      [11.6, -2.66, 0],             // Clear of East Cross Street asphalt
      [18.0, -2.66, 0],             // East Outskirts North footpath (lights Clocktower & Pool road)
      [29.2, -2.66, 0],             // East Highway lamp (clear of Office Campus driveway at x=24.5)
      [-25.0, 2.66, Math.PI],
      [-18.0, 2.66, Math.PI],       // West Outskirts South footpath
      [-10.2, 2.66, Math.PI],       // South footpath outer edge -> overhangs North (-Z), clear of Bookshop path
      [-6.8, 2.66, Math.PI],
      [6.8, 2.66, Math.PI],
      [12.2, 2.66, Math.PI],        // Clear of Bistro bike parking & East Cross Street
      [18.7, 2.66, Math.PI],        // Clear of Bakery bike parking
      [29.2, 2.66, Math.PI],
      [-2.85, -6.78, Math.PI],      // Uptown Ave South curb -> clear of Uptown benches
      [2.85, -6.78, Math.PI],       // Uptown Ave South curb -> clear of Uptown benches
      // Midtown Cyber Arcade & Grand Central Park North curb along South Park Lane
      [-5.0, 9.8, Math.PI],
      [1.0, 9.8, Math.PI],
      [10.5, 9.8, Math.PI],
      [25.5, 9.8, Math.PI],
      // Minion Valley Expressway (x = -20) & dual Minion Avenues
      [-21.4, 13.5, Math.PI / 2],
      [-18.6, 20.5, -Math.PI / 2],
      [-28.0, 26.8, 0],
      [-12.0, 26.8, 0],
      [-28.0, 30.2, Math.PI],
      [-12.0, 30.2, Math.PI],
      [-28.0, 34.4, 0],
      [-12.0, 34.4, 0],
      [-28.0, 37.8, Math.PI],
      [-12.0, 37.8, Math.PI],
      // Bot Heights Parkway (x = 56) & dual Bot Avenues
      [54.6, 13.5, Math.PI / 2],
      [57.4, 19.5, -Math.PI / 2],
      [48.0, 24.8, 0],
      [64.0, 24.8, 0],
      [48.0, 28.0, Math.PI],
      [64.0, 28.0, Math.PI],
      [48.0, 33.8, 0],
      [64.0, 33.8, 0],
      [48.0, 37.0, Math.PI],
      [64.0, 37.0, Math.PI],
      // East Boulevard approach to East River Cable Bridge (clear of Far East Cross St at x=56)
      [40.0, -2.66, 0],
      [50.0, -2.66, 0],
      [62.0, -2.66, 0],
      [70.2, -2.66, 0],
      [40.0, 2.66, Math.PI],
      [50.0, 2.66, Math.PI],
      [62.0, 2.66, Math.PI],
      [70.2, 2.66, Math.PI],
      // East Bank: Bridge east approach, Homevale, Neon Fitness & NE Parkland Drive (z = -4.2)
      [85.8, -2.66, 0],             // East River Bridge east approach (clear of East-Bank Ave at x=98)
      [93.0, -2.66, 0],
      [85.8, 2.66, Math.PI],
      [93.0, 2.66, Math.PI],
      [104.0, -2.66, 0],
      [120.0, -2.66, 0],
      [137.0, -2.66, 0],
      [104.0, 2.66, Math.PI],
      [114.0, 2.66, Math.PI],
      [124.0, 2.66, Math.PI],
      [137.0, 2.66, Math.PI],
      [116.0, -5.3, 0],
      [128.0, -5.3, 0],
      [140.0, -5.3, 0],
      [152.0, -5.3, 0],
      // South Park Lane East (Riverside Boardwalk & Neon Amphitheater)
      [86.0, 7.4, 0],
      [104.0, 7.4, 0],
      [124.0, 7.4, 0],
      [142.0, 7.4, 0],
      [128.0, 9.8, Math.PI],
      [136.0, 9.8, Math.PI],
      // East Gate: Town Planning Office, Scout Town & East Pass approach
      [152.0, -2.66, 0],
      [162.0, -2.66, 0],
      [176.0, -2.66, 0],
      [190.0, -2.66, 0],
      [152.0, 2.66, Math.PI],
      [164.0, 2.66, Math.PI],
      [178.0, 2.66, Math.PI],
      [190.0, 2.66, Math.PI],
      [160.0, 12.8, 0],
      [171.0, 12.8, 0],
      [182.0, 12.8, 0],
    ];

    const ironMat = new THREE.MeshLambertMaterial({ color: 0x1e293b });
    const plinthGeo = new THREE.CylinderGeometry(0.1, 0.16, 0.32, 6);
    const poleGeo = new THREE.CylinderGeometry(0.045, 0.075, 2.25, 6);
    const armGeo = new THREE.BoxGeometry(0.06, 0.06, 0.62);
    const capGeo = new THREE.ConeGeometry(0.22, 0.16, 6);
    const lanternGeo = new THREE.CylinderGeometry(0.13, 0.09, 0.28, 6);

    this.bulbMat = new THREE.MeshLambertMaterial({
      color: 0xffd97d,
      emissive: 0xffc857,
      emissiveIntensity: palette.lampEmissiveIntensity,
    });

    // Subtle volumetric warm light cone beneath lantern at Dusk/Night
    const coneGeo = new THREE.ConeGeometry(0.95, 1.85, 12, 1, true);
    this.coneMat = new THREE.MeshBasicMaterial({
      color: 0xffd166,
      transparent: true,
      opacity: palette.lampHaloOpacity * 0.22,
      side: THREE.DoubleSide,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });

    const haloGeo = new THREE.PlaneGeometry(3.2, 3.2);
    this.haloMat = new THREE.MeshBasicMaterial({
      map: getRadialGlowTexture('rgba(255, 209, 102, 0.58)'),
      transparent: true,
      opacity: palette.lampHaloOpacity,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });

    const n = lampSpecs.length;
    const plinths = new THREE.InstancedMesh(plinthGeo, ironMat, n);
    const poles = new THREE.InstancedMesh(poleGeo, ironMat, n);
    const arms = new THREE.InstancedMesh(armGeo, ironMat, n);
    const caps = new THREE.InstancedMesh(capGeo, ironMat, n);
    const lanterns = new THREE.InstancedMesh(lanternGeo, this.bulbMat, n);
    const cones = new THREE.InstancedMesh(coneGeo, this.coneMat, n);
    const halos = new THREE.InstancedMesh(haloGeo, this.haloMat, n);
    const dummy = new THREE.Object3D();

    lampSpecs.forEach(([x, z, yaw], i) => {
      const dx = Math.sin(yaw);
      const dz = Math.cos(yaw);
      const armOffset = 0.28;
      const tipOffset = 0.54;

      // Cast-iron base plinth
      dummy.position.set(x, 0.16, z);
      dummy.rotation.set(0, yaw, 0);
      dummy.updateMatrix();
      plinths.setMatrixAt(i, dummy.matrix);

      // Tapered iron post
      dummy.position.set(x, 1.32, z);
      dummy.updateMatrix();
      poles.setMatrixAt(i, dummy.matrix);

      // Overhanging arm
      dummy.position.set(x + dx * armOffset, 2.42, z + dz * armOffset);
      dummy.rotation.set(0, yaw, 0);
      dummy.updateMatrix();
      arms.setMatrixAt(i, dummy.matrix);

      // Lantern hood cap
      const lx = x + dx * tipOffset;
      const lz = z + dz * tipOffset;
      dummy.position.set(lx, 2.34, lz);
      dummy.rotation.set(0, yaw, 0);
      dummy.updateMatrix();
      caps.setMatrixAt(i, dummy.matrix);

      // Hanging glowing glass lantern
      dummy.position.set(lx, 2.12, lz);
      dummy.updateMatrix();
      lanterns.setMatrixAt(i, dummy.matrix);

      // Soft downward light cone
      dummy.position.set(lx, 1.12, lz);
      dummy.rotation.set(0, 0, 0);
      dummy.updateMatrix();
      cones.setMatrixAt(i, dummy.matrix);

      // Ground warm halo pool
      dummy.position.set(lx, 0.07, lz);
      dummy.rotation.set(-Math.PI / 2, 0, 0);
      dummy.updateMatrix();
      halos.setMatrixAt(i, dummy.matrix);
    });

    for (const m of [plinths, poles, arms, caps, lanterns, cones, halos]) {
      m.instanceMatrix.needsUpdate = true;
      this.group.add(m);
    }
    this.disposables.push(
      ironMat,
      plinthGeo,
      poleGeo,
      armGeo,
      capGeo,
      lanternGeo,
      this.bulbMat,
      coneGeo,
      this.coneMat,
      haloGeo,
      this.haloMat,
      plinths,
      poles,
      arms,
      caps,
      lanterns,
      cones,
      halos,
    );

    // 6. 64 Ambient Fireflies across Central Park, Zoo, Riverbanks, Woodland & Outer Parklands
    const COUNT = 64;
    const positions = new Float32Array(COUNT * 3);
    this.basePositions = new Float32Array(COUNT * 3);
    const ffZones: Array<[number, number, number, number]> = [
      [8.5, 27.5, 11.0, 21.0],     // Grand Central Park
      [6.5, 30.0, 25.0, 40.0],     // City Zoo
      [71.0, 88.0, -24.0, 42.0],   // East Riverbanks & Boardwalk
      [-58.0, 48.0, -14.0, 24.0],  // Central & Woodland glades
      [118.0, 152.0, -15.0, -5.0], // North-East Parkland (Zen Garden & Observatory)
      [124.0, 144.0, 14.0, 26.0],  // East-Bank Leisure Lawn (Neon Amphitheater)
    ];
    for (let i = 0; i < COUNT; i++) {
      const [xMin, xMax, zMin, zMax] = ffZones[i % ffZones.length];
      const u = ((i * 37 + 13) % 97) / 97;
      const v = ((i * 53 + 29) % 89) / 89;
      const x = xMin + u * (xMax - xMin);
      const y = 1.0 + ((i * 13) % 22) * 0.1;
      const z = zMin + v * (zMax - zMin);
      positions[i * 3] = x;
      positions[i * 3 + 1] = y;
      positions[i * 3 + 2] = z;
      this.basePositions[i * 3] = x;
      this.basePositions[i * 3 + 1] = y;
      this.basePositions[i * 3 + 2] = z;
    }

    const ffGeo = new THREE.BufferGeometry();
    ffGeo.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    this.fireflyMat = new THREE.PointsMaterial({
      color: 0x7dd3fc,
      size: 0.22,
      transparent: true,
      opacity: palette.fireflyOpacity,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });
    this.fireflies = new THREE.Points(ffGeo, this.fireflyMat);
    this.group.add(this.fireflies);
    this.disposables.push(ffGeo, this.fireflyMat);

    ctx.root.add(this.group);
  }

  onEnvironment(phase: TimeOfDayPhase, hour: number, dramaticSeasons = false) {
    const clock = resolveCityClock('auto', new Date(), { dramaticSeasons });
    const palette = resolveBlendedEnvironment(hour, clock.season, clock.sunriseHour, clock.sunsetHour);
    if (this.skyCanvas && this.skyTex) {
      paintSkyGradientCanvas(this.skyCanvas, palette.skyTop, palette.skyHorizon);
      this.skyTex.needsUpdate = true;
    } else if (this.skyMat) {
      this.skyMat.map = getSkyGradientTexture(phase);
      this.skyMat.needsUpdate = true;
    }
    if (this.celestialMesh && this.celestialMat) {
      this.celestialMesh.position.copy(sunPositionForHour(hour, clock.sunriseHour, clock.sunsetHour));
      this.celestialMat.color.setHex(palette.sunColor);
    }
    if (this.starMat) this.starMat.opacity = palette.starOpacity;
    if (this.cloudMat) {
      this.cloudMat.color.setHex(palette.cloudColor);
      this.cloudMat.opacity = palette.cloudOpacity;
    }
    if (this.bulbMat) this.bulbMat.emissiveIntensity = palette.lampEmissiveIntensity;
    if (this.coneMat) this.coneMat.opacity = palette.lampHaloOpacity * 0.22;
    if (this.haloMat) this.haloMat.opacity = palette.lampHaloOpacity;
    if (this.fireflyMat) this.fireflyMat.opacity = palette.fireflyOpacity;
  }

  update(dt: number, elapsed: number) {
    for (let i = 0; i < this.clouds.length; i++) {
      const c = this.clouds[i];
      c.position.x += dt * (0.28 + i * 0.06);
      if (c.position.x > 185) c.position.x = -165;
    }

    if (!this.fireflies || !this.basePositions) return;
    const attr = this.fireflies.geometry.getAttribute('position') as THREE.BufferAttribute;
    const arr = attr.array as Float32Array;
    const count = arr.length / 3;
    for (let i = 0; i < count; i++) {
      const bx = this.basePositions[i * 3];
      const by = this.basePositions[i * 3 + 1];
      const bz = this.basePositions[i * 3 + 2];
      arr[i * 3] = bx + Math.sin(elapsed * 0.7 + i) * 0.45;
      arr[i * 3 + 1] = by + Math.sin(elapsed * 1.3 + i * 1.7) * 0.28;
      arr[i * 3 + 2] = bz + Math.cos(elapsed * 0.6 + i) * 0.45;
    }
    attr.needsUpdate = true;
  }

  dispose() {
    for (const d of this.disposables) d.dispose();
    this.disposables = [];
    this.clouds = [];
    this.group.removeFromParent();
  }
}

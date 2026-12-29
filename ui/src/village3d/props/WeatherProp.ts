import * as THREE from 'three';
import { resolveCityClock } from '../engine/CityClock';
import { getRadialGlowTexture } from '../engine/LightingTheme';
import type {
  PropMountContext,
  TimeOfDayPhase,
  VillageProp,
  VillageWorldSnapshot,
  WeatherMode,
} from '../types';

export type ActiveWeather = 'clear' | 'rain' | 'snow';

export function resolveActiveWeather(
  mode: WeatherMode | undefined,
  now: Date = new Date(),
  dramaticSeasons = false,
): ActiveWeather {
  if (mode && mode !== 'auto') return mode;
  const clock = resolveCityClock('auto', now, { dramaticSeasons });
  // Gentle 3-minute weather windows so clear skies dominate (~67%) with occasional rain or winter snow (~33%)
  const bucket = Math.floor(now.getTime() / 180_000) % 3;
  if (bucket !== 2) return 'clear';
  return clock.season === 'winter' ? 'snow' : 'rain';
}

/**
 * Dynamic Cyber Weather Prop:
 * - Occasional Cyber Rain (fast angled cyan-slate streaks)
 * - Seasonal Winter Snowflakes (soft drifting white flakes)
 * Zero per-frame allocations — reuses two lightweight Points buffers.
 */
export class WeatherProp implements VillageProp {
  readonly id = 'cyber-weather';

  private group = new THREE.Group();
  private rainLines: THREE.LineSegments | null = null;
  private snowPoints: THREE.Points | null = null;
  private rainMat: THREE.LineBasicMaterial | null = null;
  private snowMat: THREE.PointsMaterial | null = null;
  private activeWeather: ActiveWeather = 'clear';
  private lastWeatherCheckMs = 0;
  private lastWeatherMode: WeatherMode | undefined = undefined;
  private lastDramaticSeasons = false;
  private focusX = 12;
  private focusZ = 2;
  private spanScale = 1;
  private disposables: Array<{ dispose(): void }> = [];

  setFocusCenter(x: number, z: number, cameraDistance = 40): void {
    this.focusX = x;
    this.focusZ = z;
    // Smoothly widen weather volume when zoomed out so no hard cutoff box appears in overview
    this.spanScale = Math.max(1, Math.min(3.4, cameraDistance / 42));
  }

  getActiveWeather(): ActiveWeather {
    return this.activeWeather;
  }

  mount(ctx: PropMountContext): void {
    const COUNT = 760;
    const SPAN = 76;
    const HALF = SPAN * 0.5;
    const RAIN_STREAK_DX = 0.14;
    const RAIN_STREAK_DY = -1.45;
    const rainPos = new Float32Array(COUNT * 6);
    const snowPos = new Float32Array(COUNT * 3);
    for (let i = 0; i < COUNT; i++) {
      const rx = -HALF + ((i * 73.13) % SPAN);
      const ry = 0.5 + ((i * 29.71) % 34);
      const rz = -HALF + ((i * 59.37) % SPAN);
      const rIdx = i * 6;
      rainPos[rIdx] = rx;
      rainPos[rIdx + 1] = ry;
      rainPos[rIdx + 2] = rz;
      rainPos[rIdx + 3] = rx + RAIN_STREAK_DX;
      rainPos[rIdx + 4] = ry + RAIN_STREAK_DY;
      rainPos[rIdx + 5] = rz;

      snowPos[i * 3] = rx;
      snowPos[i * 3 + 1] = ry;
      snowPos[i * 3 + 2] = rz;
    }

    const rainGeo = new THREE.BufferGeometry();
    rainGeo.setAttribute('position', new THREE.BufferAttribute(rainPos, 3));
    this.rainMat = new THREE.LineBasicMaterial({
      color: 0xcbd5e1,
      transparent: true,
      opacity: 0.42,
      depthWrite: false,
    });
    this.rainLines = new THREE.LineSegments(rainGeo, this.rainMat);
    this.rainLines.frustumCulled = false;
    this.rainLines.visible = false;

    const snowGeo = new THREE.BufferGeometry();
    snowGeo.setAttribute('position', new THREE.BufferAttribute(snowPos, 3));
    this.snowMat = new THREE.PointsMaterial({
      color: 0xf8fafc,
      map: getRadialGlowTexture('rgba(248, 250, 252, 0.92)'),
      size: 0.42,
      transparent: true,
      opacity: 0.85,
      depthWrite: false,
    });
    this.snowPoints = new THREE.Points(snowGeo, this.snowMat);
    this.snowPoints.frustumCulled = false;
    this.snowPoints.visible = false;

    this.group.add(this.rainLines, this.snowPoints);
    this.disposables.push(rainGeo, this.rainMat, snowGeo, this.snowMat);
    ctx.root.add(this.group);
  }

  onEnvironment(phase: TimeOfDayPhase, _hour: number): void {
    const isNight = phase === 'night';
    const isTwilight = phase === 'dusk' || phase === 'dawn';
    if (this.rainMat) {
      this.rainMat.color.setHex(isNight ? 0x64748b : isTwilight ? 0xa8b5c8 : 0xcbd5e1);
      this.rainMat.opacity = isNight ? 0.32 : 0.44;
    }
    if (this.snowMat) {
      this.snowMat.color.setHex(isNight ? 0x94a3b8 : isTwilight ? 0xe2d4cc : 0xf8fafc);
      this.snowMat.opacity = isNight ? 0.65 : 0.86;
    }
  }

  update(dt: number, elapsed: number, snapshot: VillageWorldSnapshot): void {
    const nowMs = Date.now();
    const dramatic = Boolean(snapshot.dramaticSeasons);
    if (
      snapshot.weatherMode !== this.lastWeatherMode ||
      dramatic !== this.lastDramaticSeasons ||
      nowMs - this.lastWeatherCheckMs >= 1000
    ) {
      this.lastWeatherMode = snapshot.weatherMode;
      this.lastDramaticSeasons = dramatic;
      this.lastWeatherCheckMs = nowMs;
      this.activeWeather = resolveActiveWeather(snapshot.weatherMode, new Date(nowMs), dramatic);
    }
    if (this.rainLines) this.rainLines.visible = this.activeWeather === 'rain';
    if (this.snowPoints) this.snowPoints.visible = this.activeWeather === 'snow';

    this.group.position.set(this.focusX, 0, this.focusZ);
    if (this.activeWeather !== 'clear') {
      const s = this.activeWeather === 'rain' ? Math.min(this.spanScale, 2.0) : this.spanScale;
      this.group.scale.set(s, 1, s);
    }
    const SPAN = 76;
    const HALF = SPAN * 0.5;
    const stepDt = Math.min(dt, 0.1);
    if (this.activeWeather === 'rain' && this.rainLines) {
      const attr = this.rainLines.geometry.getAttribute('position') as THREE.BufferAttribute;
      const arr = attr.array as Float32Array;
      const dx = stepDt * 2.4;
      const dy = stepDt * 24.0;
      for (let i = 0; i < arr.length; i += 6) {
        arr[i] += dx;
        arr[i + 1] -= dy;
        if (arr[i] > HALF) arr[i] -= SPAN;
        if (arr[i + 1] < 0.2) {
          arr[i + 1] = 33.5;
          arr[i] = -HALF + ((i * 12.35 + elapsed * 11) % SPAN);
        }
        arr[i + 3] = arr[i] + 0.14;
        arr[i + 4] = arr[i + 1] - 1.45;
        arr[i + 5] = arr[i + 2];
      }
      attr.needsUpdate = true;
    } else if (this.activeWeather === 'snow' && this.snowPoints) {
      const attr = this.snowPoints.geometry.getAttribute('position') as THREE.BufferAttribute;
      const arr = attr.array as Float32Array;
      for (let i = 0; i < arr.length; i += 3) {
        arr[i] += Math.sin(elapsed * 0.9 + i) * stepDt * 1.1;
        arr[i + 1] -= stepDt * 3.0;
        if (arr[i + 1] < 0.2) {
          arr[i + 1] = 33.5;
        }
      }
      attr.needsUpdate = true;
    }
  }

  dispose(): void {
    for (const d of this.disposables) d.dispose();
    this.disposables = [];
    this.group.clear();
    this.group.removeFromParent();
  }
}

import * as THREE from 'three';
import { resolveCityClock } from '../engine/CityClock';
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
  private rainPoints: THREE.Points | null = null;
  private snowPoints: THREE.Points | null = null;
  private rainMat: THREE.PointsMaterial | null = null;
  private snowMat: THREE.PointsMaterial | null = null;
  private activeWeather: ActiveWeather = 'clear';
  private lastWeatherCheckMs = 0;
  private lastWeatherMode: WeatherMode | undefined = undefined;
  private lastDramaticSeasons = false;
  private disposables: Array<{ dispose(): void }> = [];

  mount(ctx: PropMountContext): void {
    const COUNT = 420;
    const rainPos = new Float32Array(COUNT * 3);
    const snowPos = new Float32Array(COUNT * 3);
    for (let i = 0; i < COUNT; i++) {
      const rx = -105 + ((i * 73.1) % 315);
      const ry = 1 + ((i * 29.7) % 34);
      const rz = -48 + ((i * 59.3) % 112);
      rainPos[i * 3] = rx;
      rainPos[i * 3 + 1] = ry;
      rainPos[i * 3 + 2] = rz;

      snowPos[i * 3] = rx;
      snowPos[i * 3 + 1] = ry;
      snowPos[i * 3 + 2] = rz;
    }

    const rainGeo = new THREE.BufferGeometry();
    rainGeo.setAttribute('position', new THREE.BufferAttribute(rainPos, 3));
    this.rainMat = new THREE.PointsMaterial({
      color: 0x7dd3fc,
      size: 0.32,
      transparent: true,
      opacity: 0.58,
      depthWrite: false,
    });
    this.rainPoints = new THREE.Points(rainGeo, this.rainMat);
    this.rainPoints.visible = false;

    const snowGeo = new THREE.BufferGeometry();
    snowGeo.setAttribute('position', new THREE.BufferAttribute(snowPos, 3));
    this.snowMat = new THREE.PointsMaterial({
      color: 0xf8fafc,
      size: 0.44,
      transparent: true,
      opacity: 0.82,
      depthWrite: false,
    });
    this.snowPoints = new THREE.Points(snowGeo, this.snowMat);
    this.snowPoints.visible = false;

    this.group.add(this.rainPoints, this.snowPoints);
    this.disposables.push(rainGeo, this.rainMat, snowGeo, this.snowMat);
    ctx.root.add(this.group);
  }

  onEnvironment(_phase: TimeOfDayPhase, _hour: number): void {
    // Rain/snow tint stays crisp across day & night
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
    if (this.rainPoints) this.rainPoints.visible = this.activeWeather === 'rain';
    if (this.snowPoints) this.snowPoints.visible = this.activeWeather === 'snow';

    const stepDt = Math.min(dt, 0.1);
    if (this.activeWeather === 'rain' && this.rainPoints) {
      const attr = this.rainPoints.geometry.getAttribute('position') as THREE.BufferAttribute;
      const arr = attr.array as Float32Array;
      for (let i = 0; i < arr.length; i += 3) {
        arr[i] += stepDt * 2.4;
        arr[i + 1] -= stepDt * 24.0;
        if (arr[i + 1] < 0.2) {
          arr[i + 1] = 33.0;
          arr[i] = -105 + ((i * 24.7 + elapsed * 11) % 315);
        }
      }
      attr.needsUpdate = true;
    } else if (this.activeWeather === 'snow' && this.snowPoints) {
      const attr = this.snowPoints.geometry.getAttribute('position') as THREE.BufferAttribute;
      const arr = attr.array as Float32Array;
      for (let i = 0; i < arr.length; i += 3) {
        arr[i] += Math.sin(elapsed * 0.9 + i) * stepDt * 1.1;
        arr[i + 1] -= stepDt * 3.2;
        if (arr[i + 1] < 0.2) {
          arr[i + 1] = 33.0;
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

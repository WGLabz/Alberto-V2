import * as THREE from 'three';
import type { SeasonKind, SkyMode, TimeOfDayPhase } from '../types';
import { resolveCityClock, type CityClockOptions } from './CityClock';

export interface EnvironmentColors {
  sky: number;
  skyTop: string;
  skyHorizon: string;
  fog: number;
  ground: number;
  groundRim: number;
  plaza: number;
  road: number;
  hemiSky: number;
  hemiGround: number;
  hemiIntensity: number;
  sunColor: number;
  sunIntensity: number;
  lampEmissiveIntensity: number;
  lampHaloOpacity: number;
  windowOnEmissive: number;
  windowOnIntensity: number;
  windowOffColor: number;
  fireflyOpacity: number;
  starOpacity: number;
  cloudColor: number;
  cloudOpacity: number;
  treeColor: number;
  isDarkSky: boolean;
}

export const ENVIRONMENT_PALETTES: Record<TimeOfDayPhase, EnvironmentColors> = {
  dawn: {
    sky: 0x3b3556,
    skyTop: '#1e2545',
    skyHorizon: '#e89e7c',
    fog: 0xe29f82,
    ground: 0x3e6850,
    groundRim: 0x2b4b39,
    plaza: 0x7c8798,
    road: 0x4b5566,
    hemiSky: 0xffc7a6,
    hemiGround: 0x2a3346,
    hemiIntensity: 0.68,
    sunColor: 0xffb380,
    sunIntensity: 0.95,
    lampEmissiveIntensity: 1.05,
    lampHaloOpacity: 0.30,
    windowOnEmissive: 0xffd166,
    windowOnIntensity: 1.15,
    windowOffColor: 0x2c3647,
    fireflyOpacity: 0.35,
    starOpacity: 0.25,
    cloudColor: 0xffd7ba,
    cloudOpacity: 0.72,
    treeColor: 0x24614b,
    isDarkSky: false,
  },
  day: {
    sky: 0xb8d8f4,
    skyTop: '#3574c4',
    skyHorizon: '#e2eefb',
    fog: 0xe2eefb,
    ground: 0x4d7c5f,
    groundRim: 0x365b45,
    plaza: 0xd4dce6,
    road: 0x64748b,
    hemiSky: 0xf4f8ff,
    hemiGround: 0x6b7f78,
    hemiIntensity: 0.86,
    sunColor: 0xfff5e4,
    sunIntensity: 1.25,
    lampEmissiveIntensity: 0.0,
    lampHaloOpacity: 0,
    windowOnEmissive: 0xffc857,
    windowOnIntensity: 0.18,
    windowOffColor: 0x334155,
    fireflyOpacity: 0.08,
    starOpacity: 0,
    cloudColor: 0xffffff,
    cloudOpacity: 0.88,
    treeColor: 0x2b6e52,
    isDarkSky: false,
  },
  dusk: {
    sky: 0x2e2a4a,
    skyTop: '#161d3d',
    skyHorizon: '#df8568',
    fog: 0xc97b68,
    ground: 0x355c4a,
    groundRim: 0x244235,
    plaza: 0x5c6980,
    road: 0x414d61,
    hemiSky: 0xffb085,
    hemiGround: 0x303a52,
    hemiIntensity: 0.82,
    sunColor: 0xff9466,
    sunIntensity: 1.10,
    lampEmissiveIntensity: 2.10,
    lampHaloOpacity: 0.58,
    windowOnEmissive: 0xffd166,
    windowOnIntensity: 1.95,
    windowOffColor: 0x243044,
    fireflyOpacity: 0.68,
    starOpacity: 0.42,
    cloudColor: 0xf4a261,
    cloudOpacity: 0.62,
    treeColor: 0x225a48,
    isDarkSky: true,
  },
  night: {
    sky: 0x0f1a33,
    skyTop: '#081022',
    skyHorizon: '#1c3154',
    fog: 0x1c3154,
    ground: 0x243b35,
    groundRim: 0x192b27,
    plaza: 0x3f5068,
    road: 0x37465c,
    hemiSky: 0x5274a8,
    hemiGround: 0x1e2a42,
    hemiIntensity: 0.56,
    sunColor: 0x9bbce8,
    sunIntensity: 0.52,
    lampEmissiveIntensity: 2.75,
    lampHaloOpacity: 0.82,
    windowOnEmissive: 0xffd166,
    windowOnIntensity: 1.45,
    windowOffColor: 0x233147,
    fireflyOpacity: 0.95,
    starOpacity: 0.92,
    cloudColor: 0x3e4c63,
    cloudOpacity: 0.36,
    treeColor: 0x1e4b3f,
    isDarkSky: true,
  },
};

export function resolveTimeOfDay(
  mode: SkyMode,
  now: Date = new Date(),
  options: CityClockOptions = {},
): {
  phase: TimeOfDayPhase;
  hour: number;
  season: SeasonKind;
  formattedTime: string;
  daylightMinutes: number;
  nightMinutes: number;
  sunriseHour: number;
  sunsetHour: number;
} {
  const c = resolveCityClock(mode, now, options);
  return {
    phase: c.phase,
    hour: c.hour,
    season: c.season,
    formattedTime: c.formattedTime,
    daylightMinutes: c.daylightMinutes,
    nightMinutes: c.nightMinutes,
    sunriseHour: c.sunriseHour,
    sunsetHour: c.sunsetHour,
  };
}

export function getSeasonalPalette(
  phase: TimeOfDayPhase,
  season: SeasonKind,
): EnvironmentColors {
  const base = ENVIRONMENT_PALETTES[phase];
  if (season === 'summer') return base;
  if (season === 'spring') {
    return {
      ...base,
      treeColor: phase === 'night' ? 0x26544a : 0x3da86e,
      ground: phase === 'day' ? 0x5bb362 : base.ground,
    };
  }
  if (season === 'autumn') {
    return {
      ...base,
      treeColor: phase === 'night' ? 0x4d3324 : 0xc26d2d,
      ground: phase === 'day' ? 0x6b8e4e : base.ground,
      fog: phase === 'dusk' ? 0x4a2f3e : base.fog,
    };
  }
  // winter — crisp frosty tones + slightly warmer glowing windows
  return {
    ...base,
    treeColor: phase === 'night' ? 0x1e3a4c : 0x3b6e78,
    ground: phase === 'day' ? 0x9cb4c2 : phase === 'night' ? 0x1b2c3d : 0x5c7585,
    groundRim: phase === 'day' ? 0x7b95a6 : base.groundRim,
    windowOnIntensity: base.windowOnIntensity + 0.18,
  };
}

const _tmpColorA = new THREE.Color();
const _tmpColorB = new THREE.Color();

function smoothstep01(t: number): number {
  const x = Math.max(0, Math.min(1, t));
  return x * x * (3 - 2 * x);
}

function lerpHex(a: number, b: number, t: number): number {
  _tmpColorA.setHex(a);
  _tmpColorB.setHex(b);
  return _tmpColorA.lerp(_tmpColorB, t).getHex();
}

function lerpCssHex(a: string, b: string, t: number): string {
  _tmpColorA.set(a);
  _tmpColorB.set(b);
  return `#${_tmpColorA.lerp(_tmpColorB, t).getHexString()}`;
}

function lerpNum(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

export function lerpEnvironmentColors(
  a: EnvironmentColors,
  b: EnvironmentColors,
  rawT: number,
): EnvironmentColors {
  const t = smoothstep01(rawT);
  return {
    sky: lerpHex(a.sky, b.sky, t),
    skyTop: lerpCssHex(a.skyTop, b.skyTop, t),
    skyHorizon: lerpCssHex(a.skyHorizon, b.skyHorizon, t),
    fog: lerpHex(a.fog, b.fog, t),
    ground: lerpHex(a.ground, b.ground, t),
    groundRim: lerpHex(a.groundRim, b.groundRim, t),
    plaza: lerpHex(a.plaza, b.plaza, t),
    road: lerpHex(a.road, b.road, t),
    hemiSky: lerpHex(a.hemiSky, b.hemiSky, t),
    hemiGround: lerpHex(a.hemiGround, b.hemiGround, t),
    hemiIntensity: lerpNum(a.hemiIntensity, b.hemiIntensity, t),
    sunColor: lerpHex(a.sunColor, b.sunColor, t),
    sunIntensity: lerpNum(a.sunIntensity, b.sunIntensity, t),
    lampEmissiveIntensity: lerpNum(a.lampEmissiveIntensity, b.lampEmissiveIntensity, t),
    lampHaloOpacity: lerpNum(a.lampHaloOpacity, b.lampHaloOpacity, t),
    windowOnEmissive: lerpHex(a.windowOnEmissive, b.windowOnEmissive, t),
    windowOnIntensity: lerpNum(a.windowOnIntensity, b.windowOnIntensity, t),
    windowOffColor: lerpHex(a.windowOffColor, b.windowOffColor, t),
    fireflyOpacity: lerpNum(a.fireflyOpacity, b.fireflyOpacity, t),
    starOpacity: lerpNum(a.starOpacity, b.starOpacity, t),
    cloudColor: lerpHex(a.cloudColor, b.cloudColor, t),
    cloudOpacity: lerpNum(a.cloudOpacity, b.cloudOpacity, t),
    treeColor: lerpHex(a.treeColor, b.treeColor, t),
    isDarkSky: t < 0.5 ? a.isDarkSky : b.isDarkSky,
  };
}

/**
 * Continuous sun-driven environment palette that smoothly blends night -> dawn -> day -> dusk -> night
 * according to the exact seasonal sunrise/sunset hours with zero abrupt binary jumps.
 */
export function resolveBlendedEnvironment(
  hour: number,
  season: SeasonKind,
  sunriseHour = 6.0,
  sunsetHour = 18.0,
): EnvironmentColors {
  const night = getSeasonalPalette('night', season);
  const dawn = getSeasonalPalette('dawn', season);
  const day = getSeasonalPalette('day', season);
  const dusk = getSeasonalPalette('dusk', season);

  const dawnStart = sunriseHour - 1.25;
  const dawnPeak = sunriseHour + 0.15;
  const dayFull = sunriseHour + 1.85;
  const duskStart = sunsetHour - 1.85;
  const duskPeak = sunsetHour - 0.15;
  const nightFull = sunsetHour + 1.35;

  if (hour < dawnStart || hour >= nightFull) return night;
  if (hour < dawnPeak) {
    return lerpEnvironmentColors(night, dawn, (hour - dawnStart) / (dawnPeak - dawnStart));
  }
  if (hour < dayFull) {
    return lerpEnvironmentColors(dawn, day, (hour - dawnPeak) / (dayFull - dawnPeak));
  }
  if (hour < duskStart) {
    return day;
  }
  if (hour < duskPeak) {
    return lerpEnvironmentColors(day, dusk, (hour - duskStart) / (duskPeak - duskStart));
  }
  return lerpEnvironmentColors(dusk, night, (hour - duskPeak) / (nightFull - duskPeak));
}

export function paintSkyGradientCanvas(
  canvas: HTMLCanvasElement,
  skyTop: string,
  skyHorizon: string,
): void {
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  const grad = ctx.createLinearGradient(0, 0, 0, canvas.height);
  grad.addColorStop(0.0, skyTop);
  grad.addColorStop(0.36, skyTop);
  grad.addColorStop(0.54, skyHorizon);
  grad.addColorStop(0.68, skyHorizon);
  grad.addColorStop(1.0, skyTop);
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, canvas.width, canvas.height);
}

export function sunPositionForHour(
  hour: number,
  sunriseHour = 6.0,
  sunsetHour = 18.0,
): THREE.Vector3 {
  // Sun sweeps smoothly East (+115) -> Zenith (0) -> West (-115) behind the alpine range
  const dawnStart = sunriseHour - 1.0;
  const duskEnd = sunsetHour + 1.0;
  if (hour >= dawnStart && hour <= duskEnd) {
    const t = (hour - dawnStart) / Math.max(2, duskEnd - dawnStart); // 0 at dawn, 0.5 at midday, 1 at dusk
    const elevation = Math.sin(t * Math.PI); // Smooth 0 -> 1 -> 0 arc
    const x = Math.cos(t * Math.PI) * 115; // East (+115) -> Zenith (0) -> West (-115)
    const y = 14 + elevation * 58; // Smoothly rises from 14 at horizon up to 72 at midday
    return new THREE.Vector3(x, y, -92);
  }
  // Gentle moonlight arc across the night sky
  const nightLen = 24 - (duskEnd - dawnStart);
  const nightElapsed = hour > duskEnd ? hour - duskEnd : hour + (24 - duskEnd);
  const nt = Math.max(0, Math.min(1, nightElapsed / Math.max(2, nightLen)));
  const mx = Math.cos(nt * Math.PI) * 85;
  const my = 32 + Math.sin(nt * Math.PI) * 30;
  return new THREE.Vector3(mx, my, -95);
}

const glowCache = new Map<string, THREE.CanvasTexture>();
const skyCache = new Map<string, THREE.CanvasTexture>();
let zzzCache: THREE.CanvasTexture | null = null;
let plazaSealCache: THREE.CanvasTexture | null = null;
const roadTexCache = new Map<string, THREE.CanvasTexture>();
const asphaltTexCache = new Map<string, THREE.CanvasTexture>();
const grassTexCache = new Map<string, THREE.CanvasTexture>();
const surfaceTexCache = new Map<string, THREE.CanvasTexture>();

export type SurfaceTextureKind =
  | 'brick'
  | 'stone'
  | 'stucco'
  | 'shingles'
  | 'wood'
  | 'metal_panel';

export function getRadialGlowTexture(
  rgbaInner: string,
  rgbaOuter = 'rgba(0,0,0,0)',
): THREE.CanvasTexture {
  const key = `${rgbaInner}|${rgbaOuter}`;
  const cached = glowCache.get(key);
  if (cached) return cached;

  const canvas = document.createElement('canvas');
  canvas.width = 64;
  canvas.height = 64;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    const grad = ctx.createRadialGradient(32, 32, 2, 32, 32, 30);
    grad.addColorStop(0, rgbaInner);
    const midStop = /^rgba\(/i.test(rgbaInner)
      ? rgbaInner.replace(/[\d.]+\s*\)$/, '0.26)')
      : rgbaInner;
    grad.addColorStop(0.52, midStop);
    grad.addColorStop(1, rgbaOuter);
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, 64, 64);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.needsUpdate = true;
  glowCache.set(key, tex);
  return tex;
}

export function getSkyGradientTexture(phase: TimeOfDayPhase): THREE.CanvasTexture {
  const cached = skyCache.get(phase);
  if (cached) return cached;

  const p = ENVIRONMENT_PALETTES[phase];
  const canvas = document.createElement('canvas');
  canvas.width = 4;
  canvas.height = 128;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    // 4-stop atmospheric scattering gradient (deep zenith -> mid sky -> horizon glow -> ground bounce)
    const grad = ctx.createLinearGradient(0, 0, 0, 128);
    grad.addColorStop(0.0, p.skyTop);
    grad.addColorStop(0.36, p.skyTop);
    grad.addColorStop(0.54, p.skyHorizon);
    grad.addColorStop(0.68, p.skyHorizon);
    grad.addColorStop(1.0, p.skyTop);
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, 4, 128);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  skyCache.set(phase, tex);
  return tex;
}

export function getZzzTexture(): THREE.CanvasTexture {
  if (zzzCache) return zzzCache;
  const canvas = document.createElement('canvas');
  canvas.width = 128;
  canvas.height = 64;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.clearRect(0, 0, 128, 64);
    ctx.font = 'bold 28px ui-monospace, monospace';
    ctx.fillStyle = '#94A3B8';
    ctx.fillText('z', 24, 46);
    ctx.font = 'bold 34px ui-monospace, monospace';
    ctx.fillStyle = '#CBD5E1';
    ctx.fillText('Z', 50, 38);
    ctx.font = 'bold 40px ui-monospace, monospace';
    ctx.fillStyle = '#E2E8F0';
    ctx.fillText('Z', 82, 32);
  }
  zzzCache = new THREE.CanvasTexture(canvas);
  zzzCache.minFilter = THREE.LinearFilter;
  zzzCache.colorSpace = THREE.SRGBColorSpace;
  zzzCache.needsUpdate = true;
  return zzzCache;
}

export function getPlazaSealTexture(): THREE.CanvasTexture {
  if (plazaSealCache) return plazaSealCache;
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 256;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.clearRect(0, 0, 256, 256);
    ctx.strokeStyle = 'rgba(79, 140, 255, 0.42)';
    ctx.lineWidth = 4;
    ctx.strokeRect(18, 18, 220, 220);

    ctx.strokeStyle = 'rgba(56, 189, 248, 0.25)';
    ctx.lineWidth = 2;
    ctx.setLineDash([10, 8]);
    ctx.strokeRect(34, 34, 188, 188);
  }
  plazaSealCache = new THREE.CanvasTexture(canvas);
  plazaSealCache.minFilter = THREE.LinearFilter;
  plazaSealCache.colorSpace = THREE.SRGBColorSpace;
  plazaSealCache.needsUpdate = true;
  return plazaSealCache;
}

export function createNameplateTexture(
  label: string,
  badgeText: string,
  accentHex: string,
  dark: boolean,
): THREE.CanvasTexture {
  const canvas = document.createElement('canvas');
  canvas.width = 480;
  canvas.height = 132;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.scale(1.5, 1.5);
    ctx.clearRect(0, 0, 320, 88);
    const x = 10;
    const y = 8;
    const w = 300;
    const h = 68;
    const r = 18;

    // Soft subtle drop shadow
    ctx.save();
    ctx.shadowColor = dark ? 'rgba(0, 0, 0, 0.45)' : 'rgba(15, 23, 42, 0.18)';
    ctx.shadowBlur = 8;
    ctx.shadowOffsetY = 3;
    ctx.fillStyle = dark ? 'rgba(13, 19, 31, 0.92)' : 'rgba(255, 255, 255, 0.96)';
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
    ctx.fill();
    ctx.restore();

    // Crisp colored accent border
    ctx.strokeStyle = accentHex;
    ctx.lineWidth = 3.5;
    ctx.stroke();

    // Cute glowing status dot
    ctx.save();
    ctx.fillStyle = accentHex;
    ctx.shadowColor = accentHex;
    ctx.shadowBlur = 8;
    ctx.beginPath();
    ctx.arc(34, 34, 8, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();

    // Crisp bold name
    ctx.fillStyle = dark ? '#F8FAFC' : '#0F172A';
    ctx.font = '700 26px "Plus Jakarta Sans", Inter, system-ui, sans-serif';
    ctx.textBaseline = 'middle';
    const trimmed = label.length > 15 ? `${label.slice(0, 14)}…` : label;
    ctx.fillText(trimmed, 52, 33, 244);

    // Compact status subtitle
    ctx.fillStyle = dark ? '#94A3B8' : '#475569';
    ctx.font = '600 16px ui-monospace, monospace';
    ctx.fillText(badgeText.toUpperCase().slice(0, 20), 52, 58, 244);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.minFilter = THREE.LinearFilter;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  return tex;
}

export function getCobblestoneRoadTexture(phase: TimeOfDayPhase): THREE.CanvasTexture {
  const cached = roadTexCache.get(phase);
  if (cached) return cached;

  const isDark = ENVIRONMENT_PALETTES[phase].isDarkSky;
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 128;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    // Base mortar / earth bed
    ctx.fillStyle = isDark ? '#344052' : '#8d96a0';
    ctx.fillRect(0, 0, 256, 128);

    // Organic staggered cobblestone pavers
    const rows = 6;
    const rowH = 128 / rows;
    for (let r = 0; r < rows; r++) {
      const offset = (r % 2) * 16;
      for (let x = -16; x < 272; x += 32) {
        const seed = (r * 37 + x * 13) & 255;
        const shade = isDark
          ? 68 + (seed % 24)
          : 158 + (seed % 26);
        const warm = seed % 9;
        ctx.fillStyle = `rgb(${shade + warm}, ${shade + Math.floor(warm / 2)}, ${shade + (isDark ? 10 : -2)})`;
        const px = x + offset + 2;
        const py = r * rowH + 2;
        const pw = 28 - (seed % 3);
        const ph = rowH - 4;
        ctx.beginPath();
        ctx.roundRect(px, py, pw, ph, 4);
        ctx.fill();
      }
    }

    // Soft natural dirt/curb shoulders on top & bottom edges of the road
    const topGrad = ctx.createLinearGradient(0, 0, 0, 14);
    topGrad.addColorStop(0, isDark ? 'rgba(15, 23, 32, 0.7)' : 'rgba(110, 118, 108, 0.55)');
    topGrad.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = topGrad;
    ctx.fillRect(0, 0, 256, 14);

    const botGrad = ctx.createLinearGradient(0, 114, 0, 128);
    botGrad.addColorStop(0, 'rgba(0,0,0,0)');
    botGrad.addColorStop(1, isDark ? 'rgba(15, 23, 32, 0.7)' : 'rgba(110, 118, 108, 0.55)');
    ctx.fillStyle = botGrad;
    ctx.fillRect(0, 114, 256, 14);
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.ClampToEdgeWrapping;
  tex.repeat.set(10, 1);
  tex.anisotropy = 4;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  roadTexCache.set(phase, tex);
  return tex;
}

export function getAsphaltRoadTexture(phase: TimeOfDayPhase): THREE.CanvasTexture {
  const cached = asphaltTexCache.get(phase);
  if (cached) return cached;

  const isDark = ENVIRONMENT_PALETTES[phase].isDarkSky;
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 128;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    // Moonlit blue-slate asphalt at night (prevents crushing to pure black under night lighting)
    ctx.fillStyle = isDark ? '#2e3748' : '#1b1f26';
    ctx.fillRect(0, 0, 256, 128);

    // Subtle dual-lane tire-wear sheen bands
    ctx.fillStyle = isDark ? 'rgba(255, 255, 255, 0.085)' : 'rgba(255, 255, 255, 0.045)';
    ctx.fillRect(0, 22, 256, 26);
    ctx.fillRect(0, 80, 256, 26);

    // Fine mineral aggregate bitumen grain
    for (let i = 0; i < 650; i++) {
      const x = (i * 73 + (i % 11) * 7) % 256;
      const y = (i * 41 + (i % 7) * 13) % 128;
      const v = isDark ? 56 + (i % 30) : 36 + (i % 26);
      ctx.fillStyle = `rgba(${v}, ${v + 4}, ${v + 10}, 0.55)`;
      ctx.fillRect(x, y, 2, 2);
    }

    // Crisp shoulder bevels along North & South curb edges
    const topGrad = ctx.createLinearGradient(0, 0, 0, 10);
    topGrad.addColorStop(0, isDark ? 'rgba(18, 24, 34, 0.45)' : 'rgba(5, 8, 12, 0.72)');
    topGrad.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = topGrad;
    ctx.fillRect(0, 0, 256, 10);

    const botGrad = ctx.createLinearGradient(0, 118, 0, 128);
    botGrad.addColorStop(0, 'rgba(0,0,0,0)');
    botGrad.addColorStop(1, isDark ? 'rgba(18, 24, 34, 0.45)' : 'rgba(5, 8, 12, 0.72)');
    ctx.fillStyle = botGrad;
    ctx.fillRect(0, 118, 256, 10);
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.ClampToEdgeWrapping;
  tex.repeat.set(36, 1);
  tex.anisotropy = 4;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  asphaltTexCache.set(phase, tex);
  return tex;
}

export function getGrassTexture(phase: TimeOfDayPhase): THREE.CanvasTexture {
  const cached = grassTexCache.get(phase);
  if (cached) return cached;

  const baseHex = ENVIRONMENT_PALETTES[phase].ground;
  const baseColor = new THREE.Color(baseHex);
  const r0 = Math.round(baseColor.r * 255);
  const g0 = Math.round(baseColor.g * 255);
  const b0 = Math.round(baseColor.b * 255);

  const size = 512;
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    const clamp = (v: number) => Math.max(0, Math.min(255, Math.round(v)));
    const hash = (n: number) => {
      const s = Math.sin(n * 127.1 + 311.7) * 43758.5453;
      return s - Math.floor(s);
    };

    ctx.fillStyle = `rgb(${r0},${g0},${b0})`;
    ctx.fillRect(0, 0, size, size);

    // 1. Seamless macro meadow patches (sunlit olive, lush clover, deep moss, subtle earth)
    for (let i = 0; i < 140; i++) {
      const cx = hash(i * 3 + 1) * size;
      const cy = hash(i * 3 + 2) * size;
      const rad = 26 + hash(i * 3 + 3) * 58;
      const tone = hash(i * 7 + 5);
      const dr = tone < 0.35 ? -18 : tone < 0.72 ? 15 : 22;
      const dg = tone < 0.35 ? -13 : tone < 0.72 ? 22 : 10;
      const db = tone < 0.35 ? -15 : tone < 0.72 ? -8 : -16;
      const alpha = 0.2 + hash(i * 5 + 4) * 0.16;

      // Wrap across all 9 tile neighbors so edges are 100% seamless
      for (const ox of [-size, 0, size]) {
        for (const oy of [-size, 0, size]) {
          const px = cx + ox;
          const py = cy + oy;
          if (px + rad < 0 || px - rad > size || py + rad < 0 || py - rad > size) continue;
          const grad = ctx.createRadialGradient(px, py, rad * 0.1, px, py, rad);
          grad.addColorStop(0, `rgba(${clamp(r0 + dr)},${clamp(g0 + dg)},${clamp(b0 + db)},${alpha})`);
          grad.addColorStop(1, `rgba(${clamp(r0 + dr)},${clamp(g0 + dg)},${clamp(b0 + db)},0)`);
          ctx.fillStyle = grad;
          ctx.beginPath();
          ctx.arc(px, py, rad, 0, Math.PI * 2);
          ctx.fill();
        }
      }
    }

    // 2. Medium organic turf grain & shaded root pockets
    for (let i = 0; i < 900; i++) {
      const x = hash(i * 11 + 2) * size;
      const y = hash(i * 11 + 3) * size;
      const rad = 2.5 + hash(i * 11 + 4) * 7.5;
      const dark = i % 2 === 0;
      const delta = dark ? -18 : 14;
      ctx.fillStyle = `rgba(${clamp(r0 + delta * 0.7)},${clamp(g0 + delta)},${clamp(b0 + delta * 0.5)},0.16)`;
      ctx.beginPath();
      ctx.arc(x, y, rad, 0, Math.PI * 2);
      ctx.fill();
    }

    // 3. Dense multi-angled grass blade strokes (fine organic lawn texture)
    ctx.lineCap = 'round';
    for (let i = 0; i < 2800; i++) {
      const x = hash(i * 13 + 7) * size;
      const y = hash(i * 13 + 9) * size;
      const len = 3.5 + hash(i * 13 + 11) * 6.5;
      const ang = (hash(i * 13 + 13) - 0.5) * 1.15 - Math.PI / 2;
      const shade = hash(i * 13 + 17);
      const dr = shade > 0.6 ? 18 : shade < 0.3 ? -22 : 4;
      const dg = shade > 0.6 ? 28 : shade < 0.3 ? -18 : 14;
      const db = shade > 0.6 ? 4 : shade < 0.3 ? -16 : -4;
      ctx.strokeStyle = `rgba(${clamp(r0 + dr)},${clamp(g0 + dg)},${clamp(b0 + db)},${0.28 + shade * 0.24})`;
      ctx.lineWidth = 0.8 + hash(i * 13 + 19) * 0.9;
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.lineTo(x + Math.cos(ang) * len, y + Math.sin(ang) * len);
      ctx.stroke();
    }

    // 4. Tiny natural wildflower / dry-grass flecks (very subtle)
    for (let i = 0; i < 160; i++) {
      const x = hash(i * 19 + 3) * size;
      const y = hash(i * 19 + 5) * size;
      ctx.fillStyle =
        i % 5 === 0
          ? `rgba(${clamp(r0 + 55)},${clamp(g0 + 58)},${clamp(b0 + 25)},0.22)`
          : `rgba(${clamp(r0 + 28)},${clamp(g0 + 22)},${clamp(b0 - 8)},0.20)`;
      ctx.fillRect(x, y, 1.5, 1.5);
    }
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(42, 42);
  tex.anisotropy = 8;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  grassTexCache.set(phase, tex);
  return tex;
}

export function getSurfaceTexture(kind: SurfaceTextureKind): THREE.CanvasTexture {
  const cached = surfaceTexCache.get(kind);
  if (cached) return cached;

  const canvas = document.createElement('canvas');
  canvas.width = 128;
  canvas.height = 128;
  const ctx = canvas.getContext('2d');

  if (ctx) {
    if (kind === 'brick') {
      // Staggered brick courses with mortar lines & subtle top/bottom bevel relief
      ctx.fillStyle = '#9a9a9a';
      ctx.fillRect(0, 0, 128, 128);
      const rows = 8;
      const rh = 128 / rows;
      for (let r = 0; r < rows; r++) {
        const off = (r % 2) * 16;
        for (let x = -16; x < 144; x += 32) {
          const v = 212 + ((r * 19 + x * 7) & 31);
          const bx = x + off + 2;
          const by = r * rh + 2;
          const bw = 28;
          const bh = rh - 4;
          ctx.fillStyle = `rgb(${v},${v - 4},${v - 8})`;
          ctx.fillRect(bx, by, bw, bh);
          ctx.fillStyle = 'rgba(255,255,255,0.22)';
          ctx.fillRect(bx, by, bw, 1.5);
          ctx.fillStyle = 'rgba(60,60,60,0.22)';
          ctx.fillRect(bx, by + bh - 1.5, bw, 1.5);
        }
      }
    } else if (kind === 'stone') {
      // Cut ashlar stone blocks with recessed seams, top bevel & subtle speckle
      ctx.fillStyle = '#969696';
      ctx.fillRect(0, 0, 128, 128);
      const rows = 4;
      const rh = 128 / rows;
      for (let r = 0; r < rows; r++) {
        const off = (r % 2) * 24;
        for (let x = -24; x < 152; x += 48) {
          const v = 210 + ((r * 23 + x * 11) & 31);
          const bx = x + off + 2;
          const by = r * rh + 2;
          const bw = 44;
          const bh = rh - 4;
          ctx.fillStyle = `rgb(${v},${v},${v})`;
          ctx.fillRect(bx, by, bw, bh);
          ctx.fillStyle = 'rgba(255,255,255,0.24)';
          ctx.fillRect(bx, by, bw, 2);
          ctx.fillStyle = 'rgba(55,55,55,0.2)';
          ctx.fillRect(bx, by + bh - 2, bw, 2);
        }
      }
      for (let i = 0; i < 90; i++) {
        const sx = (i * 37) % 128;
        const sy = (i * 73) % 128;
        ctx.fillStyle = i % 2 === 0 ? 'rgba(255,255,255,0.16)' : 'rgba(90,90,90,0.16)';
        ctx.fillRect(sx, sy, 3, 2);
      }
    } else if (kind === 'stucco') {
      // Soft textured plaster / stucco finish
      ctx.fillStyle = '#ececec';
      ctx.fillRect(0, 0, 128, 128);
      for (let i = 0; i < 240; i++) {
        const sx = (i * 47) % 128;
        const sy = (i * 89) % 128;
        const rad = 2 + (i % 5);
        ctx.fillStyle = i % 2 === 0 ? 'rgba(255,255,255,0.22)' : 'rgba(155,155,155,0.18)';
        ctx.beginPath();
        ctx.arc(sx, sy, rad, 0, Math.PI * 2);
        ctx.fill();
      }
    } else if (kind === 'shingles') {
      // Overlapping roof shingles / slate tiles with drop-shadow lip
      ctx.fillStyle = '#8f8f8f';
      ctx.fillRect(0, 0, 128, 128);
      const rows = 8;
      const rh = 128 / rows;
      for (let r = 0; r < rows; r++) {
        const off = (r % 2) * 12;
        for (let x = -12; x < 140; x += 24) {
          const v = 205 + ((r * 29 + x * 13) & 35);
          const bx = x + off + 1;
          const by = r * rh + 1;
          ctx.fillStyle = `rgb(${v},${v},${v})`;
          ctx.fillRect(bx, by, 22, rh - 3);
          ctx.fillStyle = 'rgba(255,255,255,0.2)';
          ctx.fillRect(bx, by, 22, 1.5);
          ctx.fillStyle = 'rgba(40,40,40,0.28)';
          ctx.fillRect(bx, by + rh - 4.5, 22, 1.5);
        }
      }
    } else if (kind === 'wood') {
      // Horizontal timber siding planks with bevel seams & subtle woodgrain streaks
      ctx.fillStyle = '#a4a4a4';
      ctx.fillRect(0, 0, 128, 128);
      const planks = 8;
      const ph = 128 / planks;
      for (let p = 0; p < planks; p++) {
        const v = 216 + ((p * 17) & 27);
        const py = p * ph + 1;
        ctx.fillStyle = `rgb(${v},${v - 2},${v - 5})`;
        ctx.fillRect(0, py, 128, ph - 2);
        ctx.fillStyle = 'rgba(255,255,255,0.2)';
        ctx.fillRect(0, py, 128, 1.5);
        ctx.fillStyle = 'rgba(90,70,50,0.2)';
        ctx.fillRect(0, py + Math.floor(ph * 0.45), 128, 1);
      }
    } else {
      // metal_panel: crisp tech/sci-fi ribbed cladding with beveled edges & corner rivets
      ctx.fillStyle = '#a8a8a8';
      ctx.fillRect(0, 0, 128, 128);
      for (let y = 0; y < 128; y += 32) {
        for (let x = 0; x < 128; x += 64) {
          const v = 224 + (((x + y) * 7) & 23);
          ctx.fillStyle = `rgb(${v},${v},${v})`;
          ctx.fillRect(x + 2, y + 2, 60, 28);
          ctx.fillStyle = 'rgba(255,255,255,0.28)';
          ctx.fillRect(x + 2, y + 2, 60, 2);
          ctx.fillStyle = 'rgba(80,90,105,0.25)';
          ctx.fillRect(x + 2, y + 28, 60, 2);
          ctx.fillStyle = 'rgba(95,95,95,0.48)';
          ctx.fillRect(x + 5, y + 5, 3, 3);
          ctx.fillRect(x + 56, y + 5, 3, 3);
          ctx.fillRect(x + 5, y + 24, 3, 3);
          ctx.fillRect(x + 56, y + 24, 3, 3);
        }
      }
    }
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(2, 2);
  tex.anisotropy = 4;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  surfaceTexCache.set(kind, tex);
  return tex;
}

/**
 * Unified Neo-Civic high-DPI signage generator shared across HQ, Landmarks,
 * Soul Venues, and District Totems for consistent typography and visual grammar.
 */
export function createCivicSignTexture(
  title: string,
  subtitle: string,
  accentHex = '#38BDF8',
  opts?: { bgHex?: string; titleHex?: string; width?: number; height?: number },
): THREE.CanvasTexture {
  const width = opts?.width ?? 512;
  const height = opts?.height ?? 128;
  const bgHex = opts?.bgHex ?? '#0F172A';
  const titleHex = opts?.titleHex ?? '#F8FAFC';

  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    // Sleek matte dark-slate architectural backing with subtle vertical gradient
    const grad = ctx.createLinearGradient(0, 0, 0, height);
    grad.addColorStop(0, bgHex);
    grad.addColorStop(1, '#090E1A');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, width, height);

    // Subtle hairline architectural frame
    ctx.strokeStyle = 'rgba(148, 163, 184, 0.35)';
    ctx.lineWidth = 3;
    ctx.strokeRect(4, 4, width - 8, height - 8);

    // Left telemetry accent bar
    ctx.fillStyle = accentHex;
    ctx.fillRect(10, 14, 10, height - 28);

    // Top-right subtle accent rule
    ctx.fillStyle = accentHex;
    ctx.globalAlpha = 0.55;
    ctx.fillRect(28, 14, width - 44, 3);
    ctx.globalAlpha = 1;

    // Title
    const hasSub = subtitle.trim().length > 0;
    ctx.fillStyle = titleHex;
    ctx.font = `700 ${hasSub ? 40 : 48}px "Plus Jakarta Sans", ui-sans-serif, system-ui, sans-serif`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(title, width * 0.52, hasSub ? height * 0.41 : height * 0.52, width - 56);

    // Telemetry subtitle
    if (hasSub) {
      ctx.fillStyle = accentHex;
      ctx.font = '600 22px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(subtitle, width * 0.52, height * 0.76, width - 56);
    }
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.minFilter = THREE.LinearFilter;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  tex.needsUpdate = true;
  return tex;
}

const bumpTexCache = new Map<string, THREE.CanvasTexture>();
let waterNormalCache: THREE.CanvasTexture | null = null;

/**
 * Generates a tileable grayscale micro-relief bump/roughness map for PBR materials
 * (asphalt aggregate, architectural concrete/plaster, stone pavers, or brickwork).
 */
export function getSurfaceBumpTexture(kind: 'asphalt' | 'stucco' | 'stone' | 'wood'): THREE.CanvasTexture {
  const cached = bumpTexCache.get(kind);
  if (cached) return cached;
  const size = 256;
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.fillStyle = '#808080';
    ctx.fillRect(0, 0, size, size);
    let s = kind.charCodeAt(0) * 9137 + 17;
    const rand = () => {
      s = (s * 1664525 + 1013904223) >>> 0;
      return s / 4294967296;
    };
    if (kind === 'asphalt') {
      for (let i = 0; i < 4200; i++) {
        const v = Math.floor(88 + rand() * 96);
        ctx.fillStyle = `rgb(${v},${v},${v})`;
        ctx.fillRect(rand() * size, rand() * size, 1.8, 1.8);
      }
    } else if (kind === 'stone') {
      const tile = 32;
      for (let y = 0; y < size; y += tile) {
        const off = ((y / tile) % 2) * (tile / 2);
        for (let x = -tile; x < size + tile; x += tile) {
          const v = Math.floor(138 + rand() * 36);
          ctx.fillStyle = `rgb(${v},${v},${v})`;
          ctx.fillRect(x + off + 2, y + 2, tile - 4, tile - 4);
        }
      }
      ctx.strokeStyle = '#383838';
      ctx.lineWidth = 2;
      for (let y = 0; y < size; y += tile) {
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(size, y);
        ctx.stroke();
      }
    } else if (kind === 'wood') {
      for (let y = 0; y < size; y += 2) {
        const v = Math.floor(110 + Math.sin(y * 0.25) * 18 + rand() * 20);
        ctx.fillStyle = `rgb(${v},${v},${v})`;
        ctx.fillRect(0, y, size, 2);
      }
    } else {
      for (let i = 0; i < 2400; i++) {
        const v = Math.floor(108 + rand() * 44);
        ctx.fillStyle = `rgb(${v},${v},${v})`;
        ctx.fillRect(rand() * size, rand() * size, 2.5, 2.5);
      }
    }
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(kind === 'asphalt' ? 4 : 2, kind === 'asphalt' ? 4 : 2);
  tex.anisotropy = 4;
  tex.needsUpdate = true;
  bumpTexCache.set(kind, tex);
  return tex;
}

/**
 * Seamless tileable tangent-space normal map for animated river/pond water ripples.
 */
export function getWaterNormalTexture(): THREE.CanvasTexture {
  if (waterNormalCache) return waterNormalCache;
  const size = 256;
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    const img = ctx.createImageData(size, size);
    const data = img.data;
    const TWO_PI = Math.PI * 2;
    for (let y = 0; y < size; y++) {
      const v = y / size;
      for (let x = 0; x < size; x++) {
        const u = x / size;
        // Layered periodic Gerstner-like wave derivatives (tileable seamlessly)
        const dHx =
          Math.cos(TWO_PI * (u * 3 + v * 1)) * 0.45 +
          Math.cos(TWO_PI * (u * 5 - v * 3)) * 0.30 +
          Math.cos(TWO_PI * (u * 9 + v * 7)) * 0.15;
        const dHy =
          Math.cos(TWO_PI * (v * 4 - u * 2)) * 0.45 +
          Math.cos(TWO_PI * (v * 6 + u * 3)) * 0.30 +
          Math.cos(TWO_PI * (v * 11 - u * 5)) * 0.15;
        const nx = -dHx * 0.38;
        const ny = -dHy * 0.38;
        const nz = Math.sqrt(Math.max(0.01, 1 - nx * nx - ny * ny));
        const idx = (y * size + x) * 4;
        data[idx] = Math.round((nx * 0.5 + 0.5) * 255);
        data[idx + 1] = Math.round((ny * 0.5 + 0.5) * 255);
        data[idx + 2] = Math.round((nz * 0.5 + 0.5) * 255);
        data[idx + 3] = 255;
      }
    }
    ctx.putImageData(img, 0, 0);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(16, 4);
  tex.anisotropy = 4;
  tex.needsUpdate = true;
  waterNormalCache = tex;
  return tex;
}

/**
 * Returns a 6-material array for BoxGeometry signage so the sign graphic only renders
 * on front (+Z) and back (-Z) faces while side/top/bottom edges use a clean architectural frame.
 */
export function createFramedSignMaterials(
  faceMat: THREE.Material,
  frameMat: THREE.Material,
): THREE.Material[] {
  return [frameMat, frameMat, frameMat, frameMat, faceMat, faceMat];
}

/**
 * Reusable ground contact ambient-occlusion skirt to anchor buildings & landmarks flush to terrain.
 */
export function createContactAoSkirt(
  width: number,
  depth: number,
  y = 0.014,
  opacity = 0.78,
): THREE.Mesh {
  const geo = new THREE.PlaneGeometry(width, depth);
  const mat = new THREE.MeshBasicMaterial({
    map: getRadialGlowTexture('rgba(0, 0, 0, 0.52)'),
    transparent: true,
    opacity,
    depthWrite: false,
  });
  const mesh = new THREE.Mesh(geo, mat);
  mesh.rotation.x = -Math.PI / 2;
  mesh.position.y = y;
  mesh.userData.noShadowCast = true;
  mesh.userData.noBatch = true;
  return mesh;
}

export function disposeSharedTextures() {
  for (const tex of glowCache.values()) tex.dispose();
  glowCache.clear();
  for (const tex of skyCache.values()) tex.dispose();
  skyCache.clear();
  for (const tex of roadTexCache.values()) tex.dispose();
  roadTexCache.clear();
  for (const tex of asphaltTexCache.values()) tex.dispose();
  asphaltTexCache.clear();
  for (const tex of grassTexCache.values()) tex.dispose();
  grassTexCache.clear();
  for (const tex of surfaceTexCache.values()) tex.dispose();
  surfaceTexCache.clear();
  for (const tex of bumpTexCache.values()) tex.dispose();
  bumpTexCache.clear();
  waterNormalCache?.dispose();
  waterNormalCache = null;
  zzzCache?.dispose();
  zzzCache = null;
  plazaSealCache?.dispose();
  plazaSealCache = null;
}

import * as THREE from 'three';
import type { SkyMode, TimeOfDayPhase } from '../types';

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
    skyTop: '#24294f',
    skyHorizon: '#f4a27e',
    fog: 0x5c4b66,
    ground: 0x468857,
    groundRim: 0x2f5f3c,
    plaza: 0x737e91,
    road: 0x5a6578,
    hemiSky: 0xffd2b3,
    hemiGround: 0x3d4b5c,
    hemiIntensity: 0.92,
    sunColor: 0xffb380,
    sunIntensity: 1.15,
    lampEmissiveIntensity: 0.95,
    lampHaloOpacity: 0.26,
    windowOnEmissive: 0xffd166,
    windowOnIntensity: 1.1,
    windowOffColor: 0x2c3647,
    fireflyOpacity: 0.35,
    starOpacity: 0.25,
    cloudColor: 0xffd7ba,
    cloudOpacity: 0.72,
    treeColor: 0x246b50,
    isDarkSky: false,
  },
  day: {
    sky: 0xbfe0ff,
    skyTop: '#60a5fa',
    skyHorizon: '#e8f4ff',
    fog: 0xdbeafe,
    ground: 0x59b25e,
    groundRim: 0x3e8444,
    plaza: 0xdbe2ec,
    road: 0xbac5d4,
    hemiSky: 0xffffff,
    hemiGround: 0x86a392,
    hemiIntensity: 1.15,
    sunColor: 0xfff7e6,
    sunIntensity: 1.32,
    lampEmissiveIntensity: 0.12,
    lampHaloOpacity: 0,
    windowOnEmissive: 0xffc857,
    windowOnIntensity: 0.85,
    windowOffColor: 0x475569,
    fireflyOpacity: 0.08,
    starOpacity: 0,
    cloudColor: 0xffffff,
    cloudOpacity: 0.88,
    treeColor: 0x2d8a5e,
    isDarkSky: false,
  },
  dusk: {
    sky: 0x2a2444,
    skyTop: '#161b3a',
    skyHorizon: '#e07a5f',
    fog: 0x3d2e4c,
    ground: 0x2f5e43,
    groundRim: 0x1f402e,
    plaza: 0x475166,
    road: 0x3b4457,
    hemiSky: 0xffb085,
    hemiGround: 0x242c3d,
    hemiIntensity: 0.86,
    sunColor: 0xff8c5a,
    sunIntensity: 1.1,
    lampEmissiveIntensity: 1.45,
    lampHaloOpacity: 0.4,
    windowOnEmissive: 0xffd166,
    windowOnIntensity: 1.25,
    windowOffColor: 0x1e2738,
    fireflyOpacity: 0.65,
    starOpacity: 0.45,
    cloudColor: 0xf4a261,
    cloudOpacity: 0.58,
    treeColor: 0x1f5946,
    isDarkSky: true,
  },
  night: {
    sky: 0x090e1c,
    skyTop: '#050812',
    skyHorizon: '#15223c',
    fog: 0x0d1528,
    ground: 0x1c3d2d,
    groundRim: 0x10241b,
    plaza: 0x243145,
    road: 0x334155,
    hemiSky: 0x8bb4ff,
    hemiGround: 0x1a2334,
    hemiIntensity: 0.76,
    sunColor: 0xc2d8ff,
    sunIntensity: 0.96,
    lampEmissiveIntensity: 1.85,
    lampHaloOpacity: 0.5,
    windowOnEmissive: 0xffd166,
    windowOnIntensity: 1.38,
    windowOffColor: 0x161f2e,
    fireflyOpacity: 0.92,
    starOpacity: 0.88,
    cloudColor: 0x334155,
    cloudOpacity: 0.34,
    treeColor: 0x19573f,
    isDarkSky: true,
  },
};

export function resolveTimeOfDay(
  mode: SkyMode,
  now: Date = new Date(),
): { phase: TimeOfDayPhase; hour: number } {
  if (mode !== 'auto') {
    const presetHours: Record<TimeOfDayPhase, number> = {
      dawn: 6.5,
      day: 13.0,
      dusk: 18.25,
      night: 22.5,
    };
    return { phase: mode, hour: presetHours[mode] };
  }

  const hour = now.getHours() + now.getMinutes() / 60;
  if (hour >= 5.5 && hour < 8.0) return { phase: 'dawn', hour };
  if (hour >= 8.0 && hour < 17.0) return { phase: 'day', hour };
  if (hour >= 17.0 && hour < 19.5) return { phase: 'dusk', hour };
  return { phase: 'night', hour };
}

export function sunPositionForHour(hour: number): THREE.Vector3 {
  // Daytime arc East (+X) -> High -> West (-X); Nighttime moon arc softly elevated
  if (hour >= 5.5 && hour <= 19.5) {
    const t = (hour - 5.5) / 14.0; // 0 at sunrise, 0.5 at noon, 1 at sunset
    const angle = t * Math.PI;
    return new THREE.Vector3(Math.cos(angle) * 28, Math.max(5, Math.sin(angle) * 26), -14);
  }
  return new THREE.Vector3(-16, 20, -16);
}

const glowCache = new Map<string, THREE.CanvasTexture>();
const skyCache = new Map<string, THREE.CanvasTexture>();
let zzzCache: THREE.CanvasTexture | null = null;
let plazaSealCache: THREE.CanvasTexture | null = null;
const roadTexCache = new Map<string, THREE.CanvasTexture>();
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
    grad.addColorStop(0.52, rgbaInner.replace(/[\d.]+\)$/, '0.26)'));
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
    const grad = ctx.createLinearGradient(0, 0, 0, 128);
    grad.addColorStop(0, p.skyTop);
    grad.addColorStop(0.55, p.skyHorizon);
    grad.addColorStop(1, p.skyTop);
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
  canvas.width = 256;
  canvas.height = 72;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.clearRect(0, 0, 256, 72);
    const r = 10;
    ctx.fillStyle = dark ? 'rgba(13, 19, 31, 0.9)' : 'rgba(255, 255, 255, 0.94)';
    ctx.strokeStyle = accentHex;
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(8 + r, 8);
    ctx.lineTo(248 - r, 8);
    ctx.quadraticCurveTo(248, 8, 248, 8 + r);
    ctx.lineTo(248, 64 - r);
    ctx.quadraticCurveTo(248, 64, 248 - r, 64);
    ctx.lineTo(8 + r, 64);
    ctx.quadraticCurveTo(8, 64, 8, 64 - r);
    ctx.lineTo(8, 8 + r);
    ctx.quadraticCurveTo(8, 8, 8 + r, 8);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = accentHex;
    ctx.beginPath();
    ctx.arc(26, 28, 6, 0, Math.PI * 2);
    ctx.fill();

    ctx.fillStyle = dark ? '#E6EDF3' : '#1F2328';
    ctx.font = 'bold 20px Inter, system-ui, sans-serif';
    ctx.textBaseline = 'middle';
    const trimmed = label.length > 15 ? `${label.slice(0, 14)}…` : label;
    ctx.fillText(trimmed, 40, 28);

    ctx.fillStyle = dark ? '#8B949E' : '#59636E';
    ctx.font = '600 14px ui-monospace, monospace';
    ctx.fillText(badgeText.toUpperCase().slice(0, 20), 40, 50);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.minFilter = THREE.LinearFilter;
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
    ctx.fillStyle = isDark ? '#1e2633' : '#8d96a0';
    ctx.fillRect(0, 0, 256, 128);

    // Organic staggered cobblestone pavers
    const rows = 6;
    const rowH = 128 / rows;
    for (let r = 0; r < rows; r++) {
      const offset = (r % 2) * 16;
      for (let x = -16; x < 272; x += 32) {
        const seed = (r * 37 + x * 13) & 255;
        const shade = isDark
          ? 44 + (seed % 18)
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
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  roadTexCache.set(phase, tex);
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

  const canvas = document.createElement('canvas');
  canvas.width = 128;
  canvas.height = 128;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.fillStyle = `rgb(${r0},${g0},${b0})`;
    ctx.fillRect(0, 0, 128, 128);

    // Subtle mottled natural lawn variation + tiny grass blade strokes
    for (let i = 0; i < 200; i++) {
      const x = (i * 53) % 128;
      const y = (i * 97) % 128;
      const delta = ((i * 29) % 22) - 10;
      const rad = 4 + (i % 7);
      ctx.fillStyle = `rgba(${Math.max(0, Math.min(255, r0 + delta - 4))},${Math.max(0, Math.min(255, g0 + delta + 10))},${Math.max(0, Math.min(255, b0 + delta - 4))},0.38)`;
      ctx.beginPath();
      ctx.arc(x, y, rad, 0, Math.PI * 2);
      ctx.fill();
    }
    for (let i = 0; i < 120; i++) {
      const x = (i * 41 + 7) % 128;
      const y = (i * 83 + 11) % 128;
      ctx.fillStyle = `rgba(${Math.min(255, r0 + 10)},${Math.min(255, g0 + 28)},${Math.min(255, b0 + 6)},0.45)`;
      ctx.fillRect(x, y, 2, 5);
    }
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(24, 24);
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
      // Staggered brick courses with mortar lines (grayscale so material color tints cleanly)
      ctx.fillStyle = '#a8a8a8';
      ctx.fillRect(0, 0, 128, 128);
      const rows = 8;
      const rh = 128 / rows;
      for (let r = 0; r < rows; r++) {
        const off = (r % 2) * 16;
        for (let x = -16; x < 144; x += 32) {
          const v = 212 + ((r * 19 + x * 7) & 31);
          ctx.fillStyle = `rgb(${v},${v - 4},${v - 8})`;
          ctx.fillRect(x + off + 2, r * rh + 2, 28, rh - 4);
        }
      }
    } else if (kind === 'stone') {
      // Cut ashlar stone blocks with recessed seams & subtle speckle
      ctx.fillStyle = '#a4a4a4';
      ctx.fillRect(0, 0, 128, 128);
      const rows = 4;
      const rh = 128 / rows;
      for (let r = 0; r < rows; r++) {
        const off = (r % 2) * 24;
        for (let x = -24; x < 152; x += 48) {
          const v = 210 + ((r * 23 + x * 11) & 31);
          ctx.fillStyle = `rgb(${v},${v},${v})`;
          ctx.fillRect(x + off + 2, r * rh + 2, 44, rh - 4);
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
      // Overlapping roof shingles / slate tiles
      ctx.fillStyle = '#9c9c9c';
      ctx.fillRect(0, 0, 128, 128);
      const rows = 8;
      const rh = 128 / rows;
      for (let r = 0; r < rows; r++) {
        const off = (r % 2) * 12;
        for (let x = -12; x < 140; x += 24) {
          const v = 205 + ((r * 29 + x * 13) & 35);
          ctx.fillStyle = `rgb(${v},${v},${v})`;
          ctx.fillRect(x + off + 1, r * rh + 1, 22, rh - 3);
        }
      }
    } else if (kind === 'wood') {
      // Horizontal timber siding planks with subtle woodgrain streaks
      ctx.fillStyle = '#b4b4b4';
      ctx.fillRect(0, 0, 128, 128);
      const planks = 8;
      const ph = 128 / planks;
      for (let p = 0; p < planks; p++) {
        const v = 216 + ((p * 17) & 27);
        ctx.fillStyle = `rgb(${v},${v - 2},${v - 5})`;
        ctx.fillRect(0, p * ph + 1, 128, ph - 2);
        ctx.fillStyle = 'rgba(120,120,120,0.16)';
        ctx.fillRect(0, p * ph + Math.floor(ph * 0.45), 128, 1);
      }
    } else {
      // metal_panel: crisp tech/sci-fi ribbed cladding with subtle corner rivets
      ctx.fillStyle = '#b8b8b8';
      ctx.fillRect(0, 0, 128, 128);
      for (let y = 0; y < 128; y += 32) {
        for (let x = 0; x < 128; x += 64) {
          const v = 224 + (((x + y) * 7) & 23);
          ctx.fillStyle = `rgb(${v},${v},${v})`;
          ctx.fillRect(x + 2, y + 2, 60, 28);
          ctx.fillStyle = 'rgba(100,100,100,0.45)';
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
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  surfaceTexCache.set(kind, tex);
  return tex;
}

export function disposeSharedTextures() {
  for (const tex of glowCache.values()) tex.dispose();
  glowCache.clear();
  for (const tex of skyCache.values()) tex.dispose();
  skyCache.clear();
  for (const tex of roadTexCache.values()) tex.dispose();
  roadTexCache.clear();
  for (const tex of grassTexCache.values()) tex.dispose();
  grassTexCache.clear();
  for (const tex of surfaceTexCache.values()) tex.dispose();
  surfaceTexCache.clear();
  zzzCache?.dispose();
  zzzCache = null;
  plazaSealCache?.dispose();
  plazaSealCache = null;
}

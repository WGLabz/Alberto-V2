import * as THREE from 'three';
import {
  ENVIRONMENT_PALETTES,
  createFramedSignMaterials,
  getRadialGlowTexture,
  getSurfaceBumpTexture,
  getSurfaceTexture,
} from '../engine/LightingTheme';
import { createCharacterMesh, type CharacterMeshRig } from '../entities/CharacterFactory';
import type {
  BuildingSlot,
  HelperSpark,
  HelperSummary,
  RaycastHit,
  TimeOfDayPhase,
} from '../types';

export interface WorkshopRig {
  group: THREE.Group;
  setEnvironment(phase: TimeOfDayPhase): void;
  syncHelpers(
    helpers: HelperSummary[],
    spark: HelperSpark | null,
    phase: TimeOfDayPhase,
    mcpToolCount?: number,
    maintenanceStatus?: 'clean' | 'drifted' | 'error' | 'pending' | 'off',
  ): void;
  update(dt: number, elapsed: number): void;
  dispose(): void;
}

function createWorkshopSignTexture(): THREE.CanvasTexture {
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 64;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.fillStyle = '#1E1B18';
    ctx.fillRect(0, 0, 256, 64);
    ctx.strokeStyle = '#F97316';
    ctx.lineWidth = 4;
    ctx.strokeRect(4, 4, 248, 56);
    ctx.fillStyle = '#FED7AA';
    ctx.font = 'bold 26px ui-monospace, monospace';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText('WORKSHOP', 128, 34);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.minFilter = THREE.LinearFilter;
  tex.needsUpdate = true;
  return tex;
}

function toolGlyphFor(id: string, name: string): { glyph: string; color: string } {
  const key = `${id} ${name}`.toLowerCase();
  if (key.includes('calc') || key.includes('math') || key.includes('sum')) {
    return { glyph: '∑', color: '#38BDF8' };
  }
  if (key.includes('time') || key.includes('date') || key.includes('clock')) {
    return { glyph: '◷', color: '#F59E0B' };
  }
  if (key.includes('json') || key.includes('parse') || key.includes('format') || key.includes('code')) {
    return { glyph: '{}', color: '#A855F7' };
  }
  if (key.includes('url') || key.includes('web') || key.includes('slug') || key.includes('text')) {
    return { glyph: 'Aa', color: '#2EA043' };
  }
  if (key.includes('hash') || key.includes('uuid') || key.includes('id') || key.includes('crypt')) {
    return { glyph: '#', color: '#EC4899' };
  }
  return { glyph: '⚙', color: '#F97316' };
}

function drawToolPegboard(
  canvas: HTMLCanvasElement,
  helpers: HelperSummary[],
  activeSparkId: string | null,
  mcpToolCount = 0,
) {
  const ctx = canvas.getContext('2d');
  if (!ctx) return;

  // Pegboard backing
  ctx.fillStyle = '#161C26';
  ctx.fillRect(0, 0, 512, 224);

  // Subtle pegboard holes
  ctx.fillStyle = '#263042';
  for (let y = 14; y < 216; y += 18) {
    for (let x = 14; x < 504; x += 18) {
      ctx.fillRect(x, y, 3, 3);
    }
  }

  // Header strip
  ctx.fillStyle = '#1E2736';
  ctx.fillRect(0, 0, 512, 34);
  ctx.fillStyle = '#F97316';
  ctx.font = 'bold 16px ui-monospace, monospace';
  ctx.textAlign = 'left';
  ctx.textBaseline = 'middle';
  ctx.fillText(
    mcpToolCount > 0
      ? `TOOLS RACK · ${helpers.length} JS · ${mcpToolCount} MCP`
      : `TOOLS RACK (${helpers.length})`,
    16,
    17,
  );

  // Up to 8 tool tiles (4 columns x 2 rows)
  const shown =
    helpers.length > 0
      ? helpers.slice(0, 8)
      : [
          { id: 'calc', name: 'Calculator' },
          { id: 'json', name: 'JSON Tool' },
          { id: 'time', name: 'Time Util' },
          { id: 'text', name: 'Text Util' },
        ];

  shown.forEach((h, i) => {
    const col = i % 4;
    const row = Math.floor(i / 4);
    const x = 16 + col * 122;
    const y = 46 + row * 84;
    const active = activeSparkId === h.id;
    const { glyph, color } = toolGlyphFor(h.id, h.name);

    ctx.fillStyle = active ? '#0E2A3F' : '#1E293B';
    ctx.fillRect(x, y, 112, 74);
    ctx.strokeStyle = active ? '#38BDF8' : color;
    ctx.lineWidth = active ? 3 : 2;
    ctx.strokeRect(x, y, 112, 74);

    // Tool icon glyph
    ctx.fillStyle = active ? '#38BDF8' : color;
    ctx.font = 'bold 28px Inter, system-ui, sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText(glyph, x + 56, y + 30);

    // Tool name
    ctx.fillStyle = '#E2E8F0';
    ctx.font = '600 13px ui-monospace, monospace';
    const shortName = h.name.length > 11 ? `${h.name.slice(0, 10)}…` : h.name;
    ctx.fillText(shortName, x + 56, y + 58);
  });
}

export function createToolShedWorkshop(
  slot: BuildingSlot,
  initialPhase: TimeOfDayPhase,
): WorkshopRig {
  const group = new THREE.Group();
  group.name = 'tool-shed-workshop';
  group.position.set(slot.homePos.x, slot.homePos.y, slot.homePos.z);
  group.rotation.y = slot.facingAngle;

  const hit: RaycastHit = {
    type: 'helper',
    id: 'workshop',
    label: 'Tool Shed Workshop',
    subtitle: 'Sandboxed JS Helpers · Click to open',
  };

  const disposables: Array<{ dispose(): void }> = [];
  const palette = ENVIRONMENT_PALETTES[initialPhase];

  // Ground contact shadow
  const shadowGeo = new THREE.CircleGeometry(2.35, 16);
  const shadowMat = new THREE.MeshBasicMaterial({
    map: getRadialGlowTexture('rgba(0, 0, 0, 0.45)'),
    transparent: true,
    opacity: 0.78,
    depthWrite: false,
  });
  const shadow = new THREE.Mesh(shadowGeo, shadowMat);
  shadow.rotation.x = -Math.PI / 2;
  shadow.position.y = 0.02;
  group.add(shadow);
  disposables.push(shadowGeo, shadowMat);

  // Warm workshop floor glow spill
  const spillGeo = new THREE.PlaneGeometry(4.6, 4.2);
  const spillMat = new THREE.MeshBasicMaterial({
    map: getRadialGlowTexture('rgba(249, 115, 22, 0.55)'),
    transparent: true,
    opacity: palette.isDarkSky ? 0.52 : 0.16,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });
  const spill = new THREE.Mesh(spillGeo, spillMat);
  spill.rotation.x = -Math.PI / 2;
  spill.position.set(0, 0.04, 0.45);
  group.add(spill);
  disposables.push(spillGeo, spillMat);

  // Concrete foundation slab
  const baseGeo = new THREE.BoxGeometry(3.5, 0.2, 2.7);
  const baseMat = new THREE.MeshStandardMaterial({
    color: 0x334155,
    map: getSurfaceTexture('stone'),
    bumpMap: getSurfaceBumpTexture('stone'),
    bumpScale: 0.025,
    roughness: 0.84,
    metalness: 0.06,
  });
  const base = new THREE.Mesh(baseGeo, baseMat);
  base.position.y = 0.1;
  base.userData.hit = hit;
  group.add(base);
  disposables.push(baseGeo, baseMat);

  // Main workshop walls (open front garage bay with timber wood siding; raised to seal cleanly into sloped roof)
  const wallMat = new THREE.MeshStandardMaterial({
    color: 0x574c44,
    map: getSurfaceTexture('wood'),
    bumpMap: getSurfaceBumpTexture('wood'),
    bumpScale: 0.025,
    roughness: 0.78,
    metalness: 0.05,
  });
  const backGeo = new THREE.BoxGeometry(3.2, 1.96, 0.22);
  const backWall = new THREE.Mesh(backGeo, wallMat);
  backWall.position.set(0, 1.18, -1.05);
  backWall.userData.hit = hit;

  const sideGeo = new THREE.BoxGeometry(0.22, 1.98, 2.3);
  const leftWall = new THREE.Mesh(sideGeo, wallMat);
  leftWall.position.set(-1.5, 1.19, 0);
  leftWall.userData.hit = hit;
  const rightWall = new THREE.Mesh(sideGeo, wallMat);
  rightWall.position.set(1.5, 1.19, 0);
  rightWall.userData.hit = hit;
  group.add(backWall, leftWall, rightWall);
  disposables.push(wallMat, backGeo, sideGeo);

  // Live Tools Pegboard Wall mounted inside the open bay!
  const pegCanvas = document.createElement('canvas');
  pegCanvas.width = 512;
  pegCanvas.height = 224;
  drawToolPegboard(pegCanvas, [], null);
  const pegTex = new THREE.CanvasTexture(pegCanvas);
  pegTex.colorSpace = THREE.SRGBColorSpace;
  pegTex.minFilter = THREE.LinearFilter;
  const pegGeo = new THREE.PlaneGeometry(2.75, 1.2);
  const pegMat = new THREE.MeshBasicMaterial({ map: pegTex });
  const pegboard = new THREE.Mesh(pegGeo, pegMat);
  pegboard.position.set(0, 1.32, -0.92);
  pegboard.userData.hit = hit;
  group.add(pegboard);
  disposables.push(pegTex, pegGeo, pegMat);

  // Interior workbench + mini red toolbox + glowing work lamp
  const benchGeo = new THREE.BoxGeometry(2.6, 0.5, 0.6);
  const benchMat = new THREE.MeshStandardMaterial({
    color: 0x78350f,
    bumpMap: getSurfaceBumpTexture('wood'),
    bumpScale: 0.02,
    roughness: 0.74,
    metalness: 0.05,
  });
  const bench = new THREE.Mesh(benchGeo, benchMat);
  bench.position.set(0, 0.45, -0.58);
  group.add(bench);

  const toolboxGeo = new THREE.BoxGeometry(0.42, 0.24, 0.26);
  const toolboxMat = new THREE.MeshStandardMaterial({ color: 0xdc2626, roughness: 0.36, metalness: 0.52 });
  const toolbox = new THREE.Mesh(toolboxGeo, toolboxMat);
  toolbox.position.set(-0.85, 0.82, -0.52);
  group.add(toolbox);

  const termGeo = new THREE.BoxGeometry(0.45, 0.28, 0.08);
  const termMat = new THREE.MeshStandardMaterial({
    color: 0x38bdf8,
    emissive: 0x38bdf8,
    emissiveIntensity: 0.75,
    roughness: 0.2,
    metalness: 0.2,
  });
  const term = new THREE.Mesh(termGeo, termMat);
  term.position.set(0.75, 0.84, -0.58);
  group.add(term);

  const lampGeo = new THREE.BoxGeometry(1.6, 0.1, 0.22);
  const lampMat = new THREE.MeshStandardMaterial({
    color: 0xffd166,
    emissive: 0xffd166,
    emissiveIntensity: 1.1,
    roughness: 0.25,
    metalness: 0.1,
  });
  const lamp = new THREE.Mesh(lampGeo, lampMat);
  lamp.position.set(0, 1.96, -0.35);
  group.add(lamp);

  // Glowing side windows
  const winGeo = new THREE.BoxGeometry(0.1, 0.5, 0.9);
  const winMat = new THREE.MeshStandardMaterial({
    color: palette.windowOnEmissive,
    emissive: palette.windowOnEmissive,
    emissiveIntensity: palette.windowOnIntensity,
    roughness: 0.2,
    metalness: 0.2,
  });
  const lw = new THREE.Mesh(winGeo, winMat);
  lw.position.set(-1.62, 1.18, 0);
  const rw = new THREE.Mesh(winGeo, winMat);
  rw.position.set(1.62, 1.18, 0);
  group.add(lw, rw);
  disposables.push(
    benchGeo,
    benchMat,
    toolboxGeo,
    toolboxMat,
    termGeo,
    termMat,
    lampGeo,
    lampMat,
    winGeo,
    winMat,
  );

  // Sloped industrial workshop roof (tilted slightly toward rear so open front bay is cleanly framed)
  const roofGeo = new THREE.BoxGeometry(3.75, 0.24, 2.95);
  const roofMat = new THREE.MeshStandardMaterial({
    color: 0xea580c,
    map: getSurfaceTexture('metal_panel'),
    roughness: 0.42,
    metalness: 0.45,
  });
  const roof = new THREE.Mesh(roofGeo, roofMat);
  roof.position.set(0, 2.18, 0);
  roof.rotation.x = -0.09;
  roof.userData.hit = hit;
  group.add(roof);
  disposables.push(roofGeo, roofMat);

  // Illuminated framed "WORKSHOP" rooftop sign with vertical steel mounting brackets
  const signTex = createWorkshopSignTexture();
  const signGeo = new THREE.BoxGeometry(1.95, 0.48, 0.08);
  const signMat = new THREE.MeshBasicMaterial({ map: signTex });
  const signFrameMat = new THREE.MeshStandardMaterial({
    color: 0x1e293b,
    roughness: 0.36,
    metalness: 0.65,
  });
  const sign = new THREE.Mesh(signGeo, createFramedSignMaterials(signMat, signFrameMat));
  sign.position.set(0, 2.74, 1.25);
  sign.userData.hit = hit;
  const bracketGeo = new THREE.BoxGeometry(0.07, 0.28, 0.07);
  const bracketL = new THREE.Mesh(bracketGeo, signFrameMat);
  bracketL.position.set(-0.68, 2.46, 1.25);
  const bracketR = new THREE.Mesh(bracketGeo, signFrameMat);
  bracketR.position.set(0.68, 2.46, 1.25);
  group.add(sign, bracketL, bracketR);
  disposables.push(signTex, signGeo, signMat, signFrameMat, bracketGeo);

  // Spinning Rooftop Gear (grounded onto sloped roof deck)
  const gearPivot = new THREE.Group();
  gearPivot.position.set(1.15, 2.33, -0.35);
  const hubGeo = new THREE.CylinderGeometry(0.24, 0.24, 0.16, 10);
  const gearMat = new THREE.MeshStandardMaterial({ color: 0xfbbf24, roughness: 0.3, metalness: 0.72 });
  const hub = new THREE.Mesh(hubGeo, gearMat);
  gearPivot.add(hub);
  const toothGeo = new THREE.BoxGeometry(0.74, 0.12, 0.14);
  for (let i = 0; i < 3; i++) {
    const tooth = new THREE.Mesh(toothGeo, gearMat);
    tooth.rotation.y = (i * Math.PI) / 3;
    gearPivot.add(tooth);
  }
  group.add(gearPivot);
  disposables.push(hubGeo, gearMat, toothGeo);

  // Electric cyan spark ring on ground
  const sparkGeo = new THREE.RingGeometry(1.55, 1.9, 24);
  const sparkMat = new THREE.MeshBasicMaterial({
    color: 0x38bdf8,
    transparent: true,
    opacity: 0,
    side: THREE.DoubleSide,
    depthWrite: false,
  });
  const sparkRing = new THREE.Mesh(sparkGeo, sparkMat);
  sparkRing.rotation.x = -Math.PI / 2;
  sparkRing.position.set(0, 0.08, 0.35);
  group.add(sparkRing);
  disposables.push(sparkGeo, sparkMat);

  // Pop-out Helper Wrench-Bot
  const helperBot: CharacterMeshRig = createCharacterMesh(
    'workshop-helper',
    'helper',
    'Helper',
    palette.isDarkSky ? 'dark' : 'light',
  );
  helperBot.group.position.set(0, 0.2, 1.35);
  helperBot.group.visible = false;
  group.add(helperBot.group);

  let isSparking = false;
  let lastPegKey = '';

  function setEnvironment(phase: TimeOfDayPhase) {
    const p = ENVIRONMENT_PALETTES[phase];
    winMat.color.setHex(p.windowOnEmissive);
    winMat.emissive.setHex(p.windowOnEmissive);
    winMat.emissiveIntensity = p.windowOnIntensity;
    spillMat.opacity = p.isDarkSky ? 0.52 : 0.16;
  }

  function syncHelpers(
    helpers: HelperSummary[],
    spark: HelperSpark | null,
    phase: TimeOfDayPhase,
    mcpToolCount = 0,
    maintenanceStatus: 'clean' | 'drifted' | 'error' | 'pending' | 'off' = 'clean',
  ) {
    const helperText = `${helpers.length} Helper${helpers.length === 1 ? '' : 's'}`;
    const mcpText = mcpToolCount > 0 ? ` · ${mcpToolCount} MCP Tool${mcpToolCount === 1 ? '' : 's'}` : '';
    const maintText =
      maintenanceStatus === 'error'
        ? ' · MCP ERROR'
        : maintenanceStatus === 'drifted'
          ? ' · Drift detected'
          : '';
    hit.subtitle = `${helperText}${mcpText}${maintText} · Click to open`;
    isSparking = Boolean(spark);
    if (isSparking) {
      sparkMat.color.setHex(0x38bdf8);
      sparkMat.opacity = 0.92;
    } else if (maintenanceStatus === 'error') {
      sparkMat.color.setHex(0xf85149);
      sparkMat.opacity = 0.55;
    } else if (maintenanceStatus === 'drifted') {
      sparkMat.color.setHex(0xf59e0b);
      sparkMat.opacity = 0.45;
    } else {
      sparkMat.color.setHex(0x38bdf8);
      sparkMat.opacity = 0;
    }
    helperBot.group.visible = isSparking;

    const pegKey = `${helpers.map((h) => `${h.id}:${h.name}`).join('|')}#${mcpToolCount}#${spark?.helperId ?? ''}`;
    if (pegKey !== lastPegKey) {
      lastPegKey = pegKey;
      drawToolPegboard(pegCanvas, helpers, spark?.helperId ?? null, mcpToolCount);
      pegTex.needsUpdate = true;
    }

    if (spark) {
      helperBot.setVisualState({
        status: spark.ok ? 'working' : 'input_required',
        hasHitl: !spark.ok,
        label: spark.helperId,
        theme: ENVIRONMENT_PALETTES[phase].isDarkSky ? 'dark' : 'light',
      });
    }
  }

  function update(dt: number, elapsed: number) {
    gearPivot.rotation.y += dt * (isSparking ? 7.5 : 0.85);
    if (isSparking) {
      const s = 1 + Math.sin(elapsed * 12) * 0.08;
      sparkRing.scale.set(s, s, 1);
      helperBot.animate(dt, elapsed, false, true);
    }
  }

  function dispose() {
    helperBot.dispose();
    for (const d of disposables) d.dispose();
  }

  return { group, setEnvironment, syncHelpers, update, dispose };
}

import * as THREE from 'three';
import { getSurfaceBumpTexture } from '../engine/LightingTheme';
import type {
  PropMountContext,
  RaycastHit,
  TimeOfDayPhase,
  VillageProp,
  VillageWorldSnapshot,
} from '../types';

/**
 * Live 3D Village Billboard near the Central Plaza.
 * Redraws its CanvasTexture ONLY when telemetry/events change (0ms per-frame cost).
 */
export class BillboardProp implements VillageProp {
  readonly id = 'village-billboard';
  private group = new THREE.Group();
  private canvas: HTMLCanvasElement | null = null;
  private texture: THREE.CanvasTexture | null = null;
  private screenMat: THREE.MeshStandardMaterial | null = null;
  private barMat: THREE.MeshStandardMaterial | null = null;
  private disposables: Array<{ dispose(): void }> = [];
  private lastDrawKey = '';
  private lastPhase: TimeOfDayPhase | null = null;
  private lastSnapshot: VillageWorldSnapshot | null = null;

  mount(ctx: PropMountContext) {
    this.canvas = document.createElement('canvas');
    this.canvas.width = 512;
    this.canvas.height = 256;
    this.texture = new THREE.CanvasTexture(this.canvas);
    this.texture.minFilter = THREE.LinearFilter;
    this.texture.colorSpace = THREE.SRGBColorSpace;
    this.screenMat = new THREE.MeshStandardMaterial({
      map: this.texture,
      emissive: 0xffffff,
      emissiveMap: this.texture,
      emissiveIntensity: 0.55,
      roughness: 0.35,
      metalness: 0.08,
    });
    this.group.name = 'village-billboard';
    // Positioned cleanly on the East shoulder of Central HQ (clear of East Perimeter Walkway)
    this.group.position.set(6.35, 0, -3.4);
    this.group.rotation.y = -0.22;

    const hit: RaycastHit = {
      type: 'billboard',
      id: 'billboard',
      label: 'Village Telemetry Billboard',
      subtitle: 'Live Mesh Status & Activity Ticker',
    };

    // Concrete base footings + bolted steel collar flanges under twin support legs
    const footingGeo = new THREE.BoxGeometry(0.46, 0.24, 0.46);
    const footingMat = new THREE.MeshStandardMaterial({
      color: 0x64748b,
      roughness: 0.85,
      metalness: 0.05,
      bumpMap: getSurfaceBumpTexture('stone'),
      bumpScale: 0.03,
    });
    const flangeGeo = new THREE.CylinderGeometry(0.17, 0.19, 0.08, 10);
    const postGeo = new THREE.CylinderGeometry(0.1, 0.12, 2.4, 10);
    const postMat = new THREE.MeshStandardMaterial({
      color: 0x334155,
      roughness: 0.45,
      metalness: 0.55,
    });
    for (const px of [-1.35, 1.35]) {
      const footing = new THREE.Mesh(footingGeo, footingMat);
      footing.position.set(px, 0.12, 0);
      const flange = new THREE.Mesh(flangeGeo, postMat);
      flange.position.set(px, 0.26, 0);
      const post = new THREE.Mesh(postGeo, postMat);
      post.position.set(px, 1.32, 0);
      this.group.add(footing, flange, post);
    }

    // Billboard cabinet frame
    const frameGeo = new THREE.BoxGeometry(3.8, 2.05, 0.24);
    const frameMat = new THREE.MeshStandardMaterial({
      color: 0x1e293b,
      roughness: 0.48,
      metalness: 0.45,
    });
    const frame = new THREE.Mesh(frameGeo, frameMat);
    frame.position.set(0, 2.75, 0);
    frame.userData.hit = hit;
    this.group.add(frame);

    // Dark metallic rear structural backing, ribs & service panel so orbiting never shows a blank back
    const rearMat = new THREE.MeshStandardMaterial({
      color: 0x0f172a,
      roughness: 0.52,
      metalness: 0.58,
    });
    const hBraceGeo = new THREE.BoxGeometry(3.56, 0.1, 0.08);
    for (const by of [2.05, 2.75, 3.45]) {
      const hBrace = new THREE.Mesh(hBraceGeo, rearMat);
      hBrace.position.set(0, by, -0.15);
      this.group.add(hBrace);
    }
    const vBraceGeo = new THREE.BoxGeometry(0.12, 1.88, 0.1);
    for (const bx of [-1.35, 0, 1.35]) {
      const vBrace = new THREE.Mesh(vBraceGeo, rearMat);
      vBrace.position.set(bx, 2.75, -0.16);
      this.group.add(vBrace);
    }
    const servicePanelGeo = new THREE.BoxGeometry(0.95, 0.72, 0.06);
    const servicePanel = new THREE.Mesh(servicePanelGeo, postMat);
    servicePanel.position.set(0, 2.75, -0.15);
    this.group.add(servicePanel);

    // Top architectural telemetry accent strip
    const barGeo = new THREE.BoxGeometry(3.86, 0.1, 0.28);
    this.barMat = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x38bdf8,
      emissiveIntensity: 0.85,
      roughness: 0.3,
      metalness: 0.25,
    });
    const bar = new THREE.Mesh(barGeo, this.barMat);
    bar.position.set(0, 3.82, 0);
    this.group.add(bar);

    // Front glowing CanvasTexture screen
    const screenGeo = new THREE.PlaneGeometry(3.52, 1.76);
    const screen = new THREE.Mesh(screenGeo, this.screenMat);
    screen.position.set(0, 2.75, 0.13);
    screen.userData.hit = hit;
    this.group.add(screen);

    this.disposables.push(
      footingGeo,
      footingMat,
      flangeGeo,
      postGeo,
      postMat,
      frameGeo,
      frameMat,
      rearMat,
      hBraceGeo,
      vBraceGeo,
      servicePanelGeo,
      barGeo,
      this.barMat,
      screenGeo,
    );
    ctx.root.add(this.group);

    this.onEnvironment(ctx.phase);
    this.redraw({
      agents: [],
      helpers: [],
      pendingAgentIds: new Set(),
      activePackets: {},
      lastHelperSpark: null,
      theme: ctx.phase === 'day' || ctx.phase === 'dawn' ? 'light' : 'dark',
      skyMode: 'auto',
    });
  }

  onSnapshot(snapshot: VillageWorldSnapshot) {
    this.lastSnapshot = snapshot;
    this.redraw(snapshot);
  }

  onEnvironment(phase: TimeOfDayPhase) {
    // Dim screen & top accent emissive cleanly during daytime so billboard never blows out at noon
    const screenEmissive =
      phase === 'day' ? 0.26 : phase === 'dawn' ? 0.55 : phase === 'dusk' ? 0.88 : 0.96;
    const barEmissive =
      phase === 'day' ? 0.22 : phase === 'dawn' ? 0.58 : phase === 'dusk' ? 0.95 : 1.1;
    if (this.screenMat) {
      this.screenMat.emissiveIntensity = screenEmissive;
    }
    if (this.barMat) {
      this.barMat.emissiveIntensity = barEmissive;
    }
    if (this.lastPhase === phase) return;
    this.lastPhase = phase;
    this.lastDrawKey = '';
    if (this.lastSnapshot) {
      this.redraw({
        ...this.lastSnapshot,
        theme: phase === 'day' || phase === 'dawn' ? 'light' : 'dark',
      });
    }
  }

  private redraw(snapshot: VillageWorldSnapshot) {
    let online = 0;
    let working = 0;
    let sleeping = 0;
    for (const a of snapshot.agents) {
      if (a.status === 'working') working++;
      else if (a.status === 'online' || a.status === 'input_required') online++;
      else if (a.status === 'sleeping') sleeping++;
    }
    const hitl = snapshot.pendingAgentIds.size;
    const attention = snapshot.unreadAttentionCount ?? 0;
    const vecCount = snapshot.memoryStats?.vectors ?? 0;
    const toolCount = snapshot.mcpToolCount ?? 0;
    const maint = snapshot.maintenanceStatus ?? 'clean';
    const pktList = Object.values(snapshot.activePackets);
    const activeLine =
      pktList.length > 0
        ? `${pktList[0].from} -> ${pktList[0].to}${pktList[0].label ? ` (${pktList[0].label})` : ''}`
        : snapshot.lastHelperSpark
          ? `HELPER: ${snapshot.lastHelperSpark.helperId} (${snapshot.lastHelperSpark.durationMs}ms)`
          : snapshot.tickerHeadline
            ? snapshot.tickerHeadline
            : attention > 0
              ? `${attention} UNREAD IN ATTENTION HUB`
              : maint === 'error'
                ? 'MCP DRIFT CHECK: ERROR DETECTED'
                : working > 0
                  ? `${working} AGENT${working > 1 ? 'S' : ''} AT CENTRAL OFFICE`
                  : `MEM ${vecCount} VEC · ${toolCount} MCP TOOLS`;

    const masterAgent = snapshot.agents.find((a) => a.id === 'master' || a.role === 'master');
    const modelTag = masterAgent?.model_name ? ` · ${masterAgent.model_name.slice(0, 18)}` : '';
    const drawKey = `${online}|${working}|${sleeping}|${hitl}|${attention}|${maint}|${vecCount}|${toolCount}|${modelTag}|${activeLine}|${snapshot.theme}`;
    if (drawKey === this.lastDrawKey) return;
    this.lastDrawKey = drawKey;

    if (!this.canvas || !this.texture) return;
    const ctx = this.canvas.getContext('2d');
    if (!ctx) return;

    const isDark = snapshot.theme === 'dark';
    ctx.fillStyle = isDark ? '#0B1220' : '#0F172A';
    ctx.fillRect(0, 0, 512, 256);

    // Subtle scanline / grid border
    ctx.strokeStyle = maint === 'error' ? '#F85149' : attention > 0 ? '#F43F5E' : '#38BDF8';
    ctx.lineWidth = 4;
    ctx.strokeRect(8, 8, 496, 240);

    // Header with active model badge
    ctx.fillStyle = '#38BDF8';
    ctx.font = 'bold 23px ui-monospace, monospace';
    ctx.fillText(`ALBERTO HQ${modelTag}`, 26, 44, 460);

    // Status pills
    const stats = [
      { label: 'AWAKE', val: String(online), color: '#2EA043' },
      { label: 'OFFICE', val: String(working), color: '#38BDF8' },
      { label: 'ATTN', val: String(attention), color: attention > 0 ? '#F43F5E' : '#8B949E' },
      { label: 'HITL', val: String(hitl), color: hitl > 0 ? '#F59E0B' : '#64748B' },
    ];
    stats.forEach((s, i) => {
      const x = 26 + i * 118;
      ctx.fillStyle = '#162033';
      ctx.fillRect(x, 68, 108, 84);
      ctx.strokeStyle = s.color;
      ctx.lineWidth = 2;
      ctx.strokeRect(x, 68, 108, 84);

      ctx.fillStyle = s.color;
      ctx.font = 'bold 34px Inter, system-ui, sans-serif';
      ctx.fillText(s.val, x + 14, 114);

      ctx.fillStyle = '#94A3B8';
      ctx.font = 'bold 13px ui-monospace, monospace';
      ctx.fillText(s.label, x + 14, 140);
    });

    // Bottom ticker strip
    ctx.fillStyle = '#162033';
    ctx.fillRect(26, 174, 460, 52);
    ctx.fillStyle = pktList.length > 0 ? '#38BDF8' : '#E2E8F0';
    ctx.font = '600 18px ui-monospace, monospace';
    ctx.fillText(activeLine.slice(0, 42), 40, 206, 432);

    this.texture.needsUpdate = true;
  }

  dispose() {
    this.texture?.dispose();
    this.texture = null;
    this.screenMat?.dispose();
    this.screenMat = null;
    this.barMat = null;
    this.canvas = null;
    for (const d of this.disposables) d.dispose();
    this.disposables = [];
    this.group.removeFromParent();
  }
}

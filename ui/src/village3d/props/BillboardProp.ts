import * as THREE from 'three';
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
  private screenMat: THREE.MeshBasicMaterial | null = null;
  private disposables: Array<{ dispose(): void }> = [];
  private lastDrawKey = '';
  private lastSnapshot: VillageWorldSnapshot | null = null;

  mount(ctx: PropMountContext) {
    this.canvas = document.createElement('canvas');
    this.canvas.width = 512;
    this.canvas.height = 256;
    this.texture = new THREE.CanvasTexture(this.canvas);
    this.texture.minFilter = THREE.LinearFilter;
    this.texture.colorSpace = THREE.SRGBColorSpace;
    this.screenMat = new THREE.MeshBasicMaterial({ map: this.texture });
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

    // Twin steel support posts
    const postGeo = new THREE.CylinderGeometry(0.1, 0.12, 2.4, 8);
    const postMat = new THREE.MeshLambertMaterial({ color: 0x334155 });
    const leftPost = new THREE.Mesh(postGeo, postMat);
    leftPost.position.set(-1.35, 1.2, 0);
    const rightPost = new THREE.Mesh(postGeo, postMat);
    rightPost.position.set(1.35, 1.2, 0);
    this.group.add(leftPost, rightPost);

    // Billboard cabinet frame
    const frameGeo = new THREE.BoxGeometry(3.8, 2.05, 0.24);
    const frameMat = new THREE.MeshLambertMaterial({ color: 0x1e293b });
    const frame = new THREE.Mesh(frameGeo, frameMat);
    frame.position.set(0, 2.75, 0);
    frame.userData.hit = hit;
    this.group.add(frame);

    // Top neon accent strip
    const barGeo = new THREE.BoxGeometry(3.86, 0.1, 0.28);
    const barMat = new THREE.MeshLambertMaterial({
      color: 0x38bdf8,
      emissive: 0x38bdf8,
      emissiveIntensity: 1.0,
    });
    const bar = new THREE.Mesh(barGeo, barMat);
    bar.position.set(0, 3.82, 0);
    this.group.add(bar);

    // Front glowing CanvasTexture screen
    const screenGeo = new THREE.PlaneGeometry(3.52, 1.76);
    const screen = new THREE.Mesh(screenGeo, this.screenMat);
    screen.position.set(0, 2.75, 0.13);
    screen.userData.hit = hit;
    this.group.add(screen);

    this.disposables.push(postGeo, postMat, frameGeo, frameMat, barGeo, barMat, screenGeo);
    ctx.root.add(this.group);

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
    const pktList = Object.values(snapshot.activePackets);
    const activeLine =
      pktList.length > 0
        ? `${pktList[0].from} -> ${pktList[0].to}${pktList[0].label ? ` (${pktList[0].label})` : ''}`
        : snapshot.lastHelperSpark
          ? `HELPER: ${snapshot.lastHelperSpark.helperId} (${snapshot.lastHelperSpark.durationMs}ms)`
          : working > 0
            ? `${working} AGENT${working > 1 ? 'S' : ''} AT CENTRAL OFFICE`
            : 'VILLAGE CALM · READY FOR ORDERS';

    const drawKey = `${online}|${working}|${sleeping}|${hitl}|${snapshot.helpers.length}|${activeLine}|${snapshot.theme}`;
    if (drawKey === this.lastDrawKey) return;
    this.lastDrawKey = drawKey;

    if (!this.canvas || !this.texture) return;
    const ctx = this.canvas.getContext('2d');
    if (!ctx) return;

    const isDark = snapshot.theme === 'dark';
    ctx.fillStyle = isDark ? '#0B1220' : '#0F172A';
    ctx.fillRect(0, 0, 512, 256);

    // Subtle scanline / grid border
    ctx.strokeStyle = '#38BDF8';
    ctx.lineWidth = 4;
    ctx.strokeRect(8, 8, 496, 240);

    // Header with active model badge
    const masterAgent = snapshot.agents.find((a) => a.id === 'master' || a.role === 'master');
    const modelTag = masterAgent?.model_name ? ` · ${masterAgent.model_name.slice(0, 18)}` : '';
    ctx.fillStyle = '#38BDF8';
    ctx.font = 'bold 23px ui-monospace, monospace';
    ctx.fillText(`ALBERTO HQ${modelTag}`, 26, 44, 460);

    // Status pills
    const stats = [
      { label: 'AWAKE', val: String(online), color: '#2EA043' },
      { label: 'OFFICE', val: String(working), color: '#38BDF8' },
      { label: 'SLEEP', val: String(sleeping), color: '#8B949E' },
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
    this.canvas = null;
    for (const d of this.disposables) d.dispose();
    this.disposables = [];
    this.group.removeFromParent();
  }
}

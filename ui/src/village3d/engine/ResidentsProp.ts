import * as THREE from 'three';
import type {
  PropMountContext,
  RaycastHit,
  ResidentSummary,
  VillageProp,
  VillageWorldSnapshot,
} from '../types';

interface ResidentNode {
  id: string;
  group: THREE.Group;
  baseY: number;
  phaseOffset: number;
}

function makeNameplateSprite(label: string, colorHex: string): THREE.Sprite {
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 64;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.fillStyle = 'rgba(15, 23, 42, 0.82)';
    ctx.beginPath();
    ctx.roundRect(8, 10, 240, 44, 14);
    ctx.fill();
    ctx.strokeStyle = colorHex;
    ctx.lineWidth = 3;
    ctx.stroke();

    ctx.fillStyle = '#f8fafc';
    ctx.font = 'bold 22px sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(label.slice(0, 18), 128, 33);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.needsUpdate = true;
  const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false });
  const sprite = new THREE.Sprite(mat);
  sprite.scale.set(2.2, 0.55, 1);
  return sprite;
}

export class ResidentsProp implements VillageProp {
  readonly id = 'residents';
  private group = new THREE.Group();
  private nodes = new Map<string, ResidentNode>();
  private lastSignature = '';

  mount(ctx: PropMountContext): void {
    this.group.name = 'cyber-city-residents';
    ctx.root.add(this.group);
  }

  onSnapshot(snapshot: VillageWorldSnapshot): void {
    const residents = snapshot.residents ?? [];
    const sig = residents
      .map((r) => `${r.id}:${r.display_name}:${r.role}:${r.avatar_color ?? ''}:${r.relationship_label ?? ''}`)
      .join('|');
    if (sig === this.lastSignature) return;
    this.lastSignature = sig;
    this.rebuild(residents);
  }

  private rebuild(residents: ResidentSummary[]): void {
    for (const node of this.nodes.values()) {
      this.group.remove(node.group);
    }
    this.nodes.clear();

    const count = residents.length;
    if (count === 0) return;

    const centerX = 0;
    const centerZ = 5.5;
    const radius = Math.max(3.2, Math.min(6.0, 2.2 + count * 0.65));

    residents.forEach((r, idx) => {
      const angle = (idx / count) * Math.PI * 2 - Math.PI / 2;
      const x = centerX + Math.cos(angle) * radius;
      const z = centerZ + Math.sin(angle) * radius;
      const scale = r.role === 'child' ? 0.78 : 1.0;
      const colorHex = r.avatar_color || (r.role === 'owner' ? '#f59e0b' : r.role === 'child' ? '#34d399' : '#38bdf8');
      const color = new THREE.Color(colorHex);

      const g = new THREE.Group();
      g.position.set(x, 0, z);
      g.scale.setScalar(scale);

      const hit: RaycastHit = {
        type: 'resident',
        id: r.id,
        label: r.display_name,
        subtitle: r.relationship_label || r.role,
      };
      g.userData.hit = hit;

      const bodyMat = new THREE.MeshStandardMaterial({
        color,
        roughness: 0.45,
        metalness: 0.15,
      });
      const body = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.34, 0.95, 14), bodyMat);
      body.position.y = 0.48;
      body.castShadow = true;
      body.userData.hit = hit;
      g.add(body);

      const headMat = new THREE.MeshStandardMaterial({
        color: 0xfde68a,
        roughness: 0.6,
      });
      const head = new THREE.Mesh(new THREE.SphereGeometry(0.26, 16, 16), headMat);
      head.position.y = 1.15;
      head.castShadow = true;
      head.userData.hit = hit;
      g.add(head);

      const ringMat = new THREE.MeshBasicMaterial({
        color,
        transparent: true,
        opacity: 0.75,
        side: THREE.DoubleSide,
      });
      const ring = new THREE.Mesh(new THREE.RingGeometry(0.38, 0.46, 24), ringMat);
      ring.rotation.x = -Math.PI / 2;
      ring.position.y = 0.03;
      ring.userData.noShadowCast = true;
      g.add(ring);

      const plate = makeNameplateSprite(r.display_name, colorHex);
      plate.position.y = 1.85;
      plate.userData.noShadowCast = true;
      g.add(plate);

      this.group.add(g);
      this.nodes.set(r.id, { id: r.id, group: g, baseY: 0, phaseOffset: idx * 1.1 });
    });
  }

  update(_dt: number, elapsed: number): void {
    for (const node of this.nodes.values()) {
      node.group.position.y = node.baseY + Math.sin(elapsed * 2.0 + node.phaseOffset) * 0.04;
    }
  }

  dispose(): void {
    this.nodes.clear();
  }
}

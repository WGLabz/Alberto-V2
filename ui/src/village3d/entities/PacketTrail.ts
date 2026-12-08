import * as THREE from 'three';
import type { ActivePacket } from '@/composables/useVillageWs';
import { OFFICE_CENTER } from '../world/LayoutPlanner';

interface OrbSlot {
  mesh: THREE.Mesh;
  mat: THREE.MeshBasicMaterial;
}

const MAX_ORBS = 16;

export class PacketTrailSystem {
  readonly group = new THREE.Group();
  private orbs: OrbSlot[] = [];
  private orbGeo: THREE.SphereGeometry;
  private activeCount = 0;

  constructor() {
    this.group.name = 'packet-trails';
    this.orbGeo = new THREE.SphereGeometry(0.18, 8, 8);
    for (let i = 0; i < MAX_ORBS; i++) {
      const mat = new THREE.MeshBasicMaterial({ color: 0x38bdf8 });
      const mesh = new THREE.Mesh(this.orbGeo, mat);
      mesh.visible = false;
      this.group.add(mesh);
      this.orbs.push({ mesh, mat });
    }
  }

  get hasActivePackets(): boolean {
    return this.activeCount > 0;
  }

  update(
    elapsed: number,
    packets: Record<string, ActivePacket>,
    resolvePos: (id: string) => THREE.Vector3 | null,
  ) {
    const list = Object.values(packets);
    this.activeCount = list.length;

    for (let i = 0; i < MAX_ORBS; i++) {
      const slot = this.orbs[i];
      const pkt = list[i];
      if (!pkt) {
        slot.mesh.visible = false;
        continue;
      }

      const fromPos = resolvePos(pkt.from) ?? new THREE.Vector3(OFFICE_CENTER.x, 1.0, OFFICE_CENTER.z);
      const toPos = resolvePos(pkt.to) ?? new THREE.Vector3(OFFICE_CENTER.x, 1.0, OFFICE_CENTER.z);

      // Smooth parabolic arc between sender and receiver
      const t = (elapsed * 1.45 + i * 0.23) % 1;
      const x = THREE.MathUtils.lerp(fromPos.x, toPos.x, t);
      const z = THREE.MathUtils.lerp(fromPos.z, toPos.z, t);
      const arcY = 1.15 + Math.sin(t * Math.PI) * 2.1;

      slot.mesh.position.set(x, arcY, z);
      slot.mat.color.setHex(
        pkt.phase === 'failed' ? 0xf85149 : pkt.direction === 'inbound' ? 0x2ea043 : 0x38bdf8,
      );
      slot.mesh.visible = true;
    }
  }

  dispose() {
    this.orbGeo.dispose();
    for (const o of this.orbs) o.mat.dispose();
  }
}

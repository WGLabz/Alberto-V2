import * as THREE from 'three';
import type { ActivePacket } from '@/composables/useVillageWs';

interface BeamSlot {
  beam: THREE.Mesh;
  beamMat: THREE.MeshBasicMaterial;
  pulse: THREE.Mesh;
  pulseMat: THREE.MeshBasicMaterial;
}

const MAX_BEAMS = 16;
const UP_AXIS = new THREE.Vector3(0, 1, 0);

export class PacketTrailSystem {
  readonly group = new THREE.Group();
  private slots: BeamSlot[] = [];
  private beamGeo: THREE.CylinderGeometry;
  private pulseGeo: THREE.CylinderGeometry;
  private activeCount = 0;

  private readonly startVec = new THREE.Vector3();
  private readonly endVec = new THREE.Vector3();
  private readonly midVec = new THREE.Vector3();
  private readonly dirVec = new THREE.Vector3();

  constructor() {
    this.group.name = 'packet-trails';
    this.beamGeo = new THREE.CylinderGeometry(0.028, 0.028, 1, 6, 1, true);
    this.pulseGeo = new THREE.CylinderGeometry(0.055, 0.055, 0.5, 6);

    for (let i = 0; i < MAX_BEAMS; i++) {
      const beamMat = new THREE.MeshBasicMaterial({
        color: 0x38bdf8,
        transparent: true,
        opacity: 0.42,
        side: THREE.DoubleSide,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
      });
      const beam = new THREE.Mesh(this.beamGeo, beamMat);
      beam.visible = false;
      beam.userData.noShadowCast = true;

      const pulseMat = new THREE.MeshBasicMaterial({
        color: 0x7dd3fc,
        transparent: true,
        opacity: 0.92,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
      });
      const pulse = new THREE.Mesh(this.pulseGeo, pulseMat);
      pulse.visible = false;
      pulse.userData.noShadowCast = true;

      this.group.add(beam, pulse);
      this.slots.push({ beam, beamMat, pulse, pulseMat });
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
    let hasAny = false;
    for (const _k in packets) {
      hasAny = true;
      break;
    }
    if (!hasAny) {
      if (this.activeCount > 0) {
        this.activeCount = 0;
        for (let i = 0; i < MAX_BEAMS; i++) {
          this.slots[i].beam.visible = false;
          this.slots[i].pulse.visible = false;
        }
      }
      return;
    }
    const list = Object.values(packets);
    this.activeCount = list.length;

    for (let i = 0; i < MAX_BEAMS; i++) {
      const slot = this.slots[i];
      const pkt = list[i];
      if (!pkt) {
        slot.beam.visible = false;
        slot.pulse.visible = false;
        continue;
      }

      const fromPos = resolvePos(pkt.from);
      const toPos = resolvePos(pkt.to);
      if (!fromPos || !toPos) {
        slot.beam.visible = false;
        slot.pulse.visible = false;
        continue;
      }

      this.startVec.set(fromPos.x, fromPos.y + 0.95, fromPos.z);
      this.endVec.set(toPos.x, toPos.y + 0.95, toPos.z);
      this.dirVec.subVectors(this.endVec, this.startVec);
      const dist = this.dirVec.length();
      if (dist < 0.2) {
        slot.beam.visible = false;
        slot.pulse.visible = false;
        continue;
      }

      this.dirVec.divideScalar(dist);
      this.midVec.addVectors(this.startVec, this.endVec).multiplyScalar(0.5);

      const colorHex =
        pkt.phase === 'failed' ? 0xf85149 : pkt.direction === 'inbound' ? 0x2ea043 : 0x38bdf8;
      slot.beamMat.color.setHex(colorHex);
      slot.pulseMat.color.setHex(colorHex);

      // Direct glowing delegation beam connecting exact sender -> receiver positions
      slot.beam.position.copy(this.midVec);
      slot.beam.scale.set(1, dist, 1);
      slot.beam.quaternion.setFromUnitVectors(UP_AXIS, this.dirVec);
      slot.beam.visible = true;

      // Sleek directional data pulse gliding directly along the beam
      const t = (elapsed * 1.45 + i * 0.23) % 1;
      slot.pulse.position.lerpVectors(this.startVec, this.endVec, t);
      slot.pulse.quaternion.copy(slot.beam.quaternion);
      slot.pulse.scale.set(1, Math.min(1, dist * 0.35), 1);
      slot.pulse.visible = true;
    }
  }

  dispose() {
    this.beamGeo.dispose();
    this.pulseGeo.dispose();
    for (const s of this.slots) {
      s.beamMat.dispose();
      s.pulseMat.dispose();
    }
    this.slots = [];
    this.group.clear();
  }
}

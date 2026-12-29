import * as THREE from 'three';
import type { ActivePacket } from '@/composables/useVillageWs';

interface BeamSlot {
  arc: THREE.Mesh;
  arcMat: THREE.MeshBasicMaterial;
  pulse: THREE.Mesh;
  pulseMat: THREE.MeshBasicMaterial;
  label: THREE.Sprite;
  labelMat: THREE.SpriteMaterial;
  lastLabelKey: string;
  curve: THREE.QuadraticBezierCurve3;
  lastStart: THREE.Vector3;
  lastEnd: THREE.Vector3;
  hasGeo: boolean;
  pulseT: number;
}

const MAX_BEAMS = 32;
const UP_AXIS = new THREE.Vector3(0, 1, 0);
const PULSE_SPEED = 18.0; // World units per second (distance-normalized)

export class PacketTrailSystem {
  readonly group = new THREE.Group();
  private slots: BeamSlot[] = [];
  private placeholderGeo: THREE.BufferGeometry;
  private pulseGeo: THREE.CapsuleGeometry;
  private activeCount = 0;
  private lastElapsed = 0;
  private labelTexCache = new Map<string, THREE.CanvasTexture>();

  private getLabelTexture(text: string, colorHex: number): THREE.CanvasTexture {
    const key = `${colorHex}:${text}`;
    const existing = this.labelTexCache.get(key);
    if (existing) return existing;
    const canvas = document.createElement('canvas');
    canvas.width = 256;
    canvas.height = 48;
    const ctx = canvas.getContext('2d');
    if (ctx) {
      const hex = `#${colorHex.toString(16).padStart(6, '0')}`;
      ctx.fillStyle = 'rgba(11, 18, 32, 0.86)';
      ctx.strokeStyle = hex;
      ctx.lineWidth = 3;
      ctx.beginPath();
      ctx.roundRect(6, 6, 244, 36, 10);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = '#E2E8F0';
      ctx.font = 'bold 17px ui-monospace, monospace';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(text.slice(0, 22), 128, 25, 224);
    }
    const tex = new THREE.CanvasTexture(canvas);
    tex.colorSpace = THREE.SRGBColorSpace;
    if (this.labelTexCache.size > 48) {
      const oldest = this.labelTexCache.keys().next().value;
      if (oldest) {
        this.labelTexCache.get(oldest)?.dispose();
        this.labelTexCache.delete(oldest);
      }
    }
    this.labelTexCache.set(key, tex);
    return tex;
  }

  private readonly startVec = new THREE.Vector3();
  private readonly endVec = new THREE.Vector3();
  private readonly ctrlVec = new THREE.Vector3();
  private readonly ptVec = new THREE.Vector3();
  private readonly tanVec = new THREE.Vector3();

  constructor() {
    this.group.name = 'packet-trails';
    this.placeholderGeo = new THREE.BufferGeometry();
    this.pulseGeo = new THREE.CapsuleGeometry(0.06, 0.42, 4, 8);

    for (let i = 0; i < MAX_BEAMS; i++) {
      const arcMat = new THREE.MeshBasicMaterial({
        color: 0x38bdf8,
        transparent: true,
        opacity: 0.36,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
      });
      const arc = new THREE.Mesh(this.placeholderGeo, arcMat);
      arc.visible = false;
      arc.userData.noShadowCast = true;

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

      const labelMat = new THREE.SpriteMaterial({
        transparent: true,
        opacity: 0.9,
        depthWrite: false,
      });
      const label = new THREE.Sprite(labelMat);
      label.visible = false;
      label.scale.set(3.2, 0.6, 1);

      this.group.add(arc, pulse, label);
      this.slots.push({
        arc,
        arcMat,
        pulse,
        pulseMat,
        label,
        labelMat,
        lastLabelKey: '',
        curve: new THREE.QuadraticBezierCurve3(
          new THREE.Vector3(),
          new THREE.Vector3(),
          new THREE.Vector3(),
        ),
        lastStart: new THREE.Vector3(NaN, NaN, NaN),
        lastEnd: new THREE.Vector3(NaN, NaN, NaN),
        hasGeo: false,
        pulseT: (i * 0.23) % 1,
      });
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
    const dt =
      this.lastElapsed > 0
        ? Math.min(0.1, Math.max(0.001, elapsed - this.lastElapsed))
        : 0.016;
    this.lastElapsed = elapsed;

    let hasAny = false;
    for (const _k in packets) {
      hasAny = true;
      break;
    }
    if (!hasAny) {
      if (this.activeCount > 0) {
        this.activeCount = 0;
        for (let i = 0; i < MAX_BEAMS; i++) {
          this.slots[i].arc.visible = false;
          this.slots[i].pulse.visible = false;
          this.slots[i].label.visible = false;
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
        slot.arc.visible = false;
        slot.pulse.visible = false;
        slot.label.visible = false;
        continue;
      }

      const fromPos = resolvePos(pkt.from);
      const toPos = resolvePos(pkt.to);
      if (!fromPos || !toPos) {
        slot.arc.visible = false;
        slot.pulse.visible = false;
        slot.label.visible = false;
        continue;
      }

      this.startVec.set(fromPos.x, fromPos.y + 1.15, fromPos.z);
      this.endVec.set(toPos.x, toPos.y + 1.15, toPos.z);
      const dist = this.startVec.distanceTo(this.endVec);
      if (dist < 0.2) {
        slot.arc.visible = false;
        slot.pulse.visible = false;
        slot.label.visible = false;
        continue;
      }

      const movedEnough =
        !slot.hasGeo ||
        slot.lastStart.distanceToSquared(this.startVec) > 0.0144 ||
        slot.lastEnd.distanceToSquared(this.endVec) > 0.0144;

      if (movedEnough) {
        const arcHeight = Math.min(14, Math.max(4.5, dist * 0.28));
        this.ctrlVec
          .addVectors(this.startVec, this.endVec)
          .multiplyScalar(0.5);
        this.ctrlVec.y = Math.max(this.startVec.y, this.endVec.y) + arcHeight;

        slot.curve.v0.copy(this.startVec);
        slot.curve.v1.copy(this.ctrlVec);
        slot.curve.v2.copy(this.endVec);

        if (slot.hasGeo) {
          slot.arc.geometry.dispose();
        }
        slot.arc.geometry = new THREE.TubeGeometry(slot.curve, 22, 0.032, 6, false);
        slot.lastStart.copy(this.startVec);
        slot.lastEnd.copy(this.endVec);
        slot.hasGeo = true;
      }

      const colorHex =
        pkt.phase === 'failed' ? 0xf85149 : pkt.direction === 'inbound' ? 0x2ea043 : 0x38bdf8;
      slot.arcMat.color.setHex(colorHex);
      slot.pulseMat.color.setHex(colorHex);
      slot.arc.visible = true;

      // Distance-normalized overhead pulse gliding smoothly along the parabolic arc with endpoint fade
      slot.pulseT = (slot.pulseT + (PULSE_SPEED / Math.max(dist, 4)) * dt) % 1;
      const t = slot.pulseT;
      slot.curve.getPoint(t, this.ptVec);
      slot.curve.getTangent(t, this.tanVec).normalize();

      const edgeFade = Math.min(1, Math.sin(t * Math.PI) * 3.0);
      slot.pulseMat.opacity = 0.92 * edgeFade;
      slot.pulse.position.copy(this.ptVec);
      slot.pulse.quaternion.setFromUnitVectors(UP_AXIS, this.tanVec);
      if (pkt.label) {
        const lkey = `${colorHex}:${pkt.label}`;
        if (slot.lastLabelKey !== lkey) {
          slot.lastLabelKey = lkey;
          slot.labelMat.map = this.getLabelTexture(pkt.label, colorHex);
          slot.labelMat.needsUpdate = true;
        }
        slot.label.position.set(this.ptVec.x, this.ptVec.y + 0.55, this.ptVec.z);
        slot.labelMat.opacity = 0.9 * edgeFade;
        slot.label.visible = edgeFade > 0.1;
      } else {
        slot.label.visible = false;
      }
      const pulseScaleY = Math.min(1.1, Math.max(0.45, dist * 0.04)) * (0.65 + 0.35 * edgeFade);
      slot.pulse.scale.set(1, pulseScaleY, 1);
      slot.pulse.visible = true;
    }
  }

  dispose() {
    this.placeholderGeo.dispose();
    this.pulseGeo.dispose();
    for (const s of this.slots) {
      if (s.hasGeo) {
        s.arc.geometry.dispose();
      }
      s.arcMat.dispose();
      s.pulseMat.dispose();
      s.labelMat.dispose();
    }
    for (const tex of this.labelTexCache.values()) {
      tex.dispose();
    }
    this.labelTexCache.clear();
    this.slots = [];
    this.group.clear();
  }
}

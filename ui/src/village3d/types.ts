import type * as THREE from 'three';
import type { ActivePacket, VillageAgent } from '@/composables/useVillageWs';

export type AgentKind = 'master' | 'browser' | 'memory' | 'bot' | 'minion' | 'helper';
export type TimeOfDayPhase = 'dawn' | 'day' | 'dusk' | 'night';
export type SkyMode = 'auto' | TimeOfDayPhase;

export interface HelperSummary {
  id: string;
  name: string;
  summary?: string;
  lifecycle_status?: string;
}

export interface HelperSpark {
  helperId: string;
  ok: boolean;
  durationMs: number;
  ts: number;
}

export interface VillageWorldSnapshot {
  agents: VillageAgent[];
  helpers: HelperSummary[];
  pendingAgentIds: Set<string>;
  activePackets: Record<string, ActivePacket>;
  lastHelperSpark: HelperSpark | null;
  theme: 'dark' | 'light';
  skyMode: SkyMode;
}

export interface Vec3Tuple {
  x: number;
  y: number;
  z: number;
}

export interface BuildingSlot {
  id: string;
  kind: AgentKind;
  homePos: Vec3Tuple;
  porchPos: Vec3Tuple;
  facingAngle: number;
  officeDeskPos: Vec3Tuple;
}

export interface PropMountContext {
  scene: THREE.Scene;
  root: THREE.Group;
  phase: TimeOfDayPhase;
  hour: number;
}

export interface VillageProp {
  readonly id: string;
  mount(ctx: PropMountContext): void;
  update?(dt: number, elapsed: number, snapshot: VillageWorldSnapshot): void;
  onSnapshot?(snapshot: VillageWorldSnapshot): void;
  onEnvironment?(phase: TimeOfDayPhase, hour: number): void;
  dispose(): void;
}

export interface RaycastHit {
  type: 'agent' | 'helper' | 'office' | 'billboard';
  id: string;
  label: string;
  subtitle?: string;
}

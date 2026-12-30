import type * as THREE from 'three';
import type { ActivePacket, VillageAgent } from '@/composables/useVillageWs';

export type AgentKind = 'master' | 'browser' | 'memory' | 'bot' | 'minion' | 'scout' | 'helper';
export type TimeOfDayPhase = 'dawn' | 'day' | 'dusk' | 'night';
export type SkyMode = 'auto' | 'realtime' | TimeOfDayPhase;
export type SeasonKind = 'spring' | 'summer' | 'autumn' | 'winter';
export type WeatherMode = 'auto' | 'clear' | 'rain' | 'snow';
export type SoulDirectorMode = 'off' | 'events_only' | 'live';

export interface SoulTraits {
  archetype: string;
  accent_color: string;
  chronotype: 'early_bird' | 'day_walker' | 'night_owl';
  sociability: number;
  commute_mode: 'walk' | 'bike' | 'scooter' | 'car';
  home_style: 'cyber_townhouse' | 'neon_loft' | 'archivist_cottage' | 'minimal_pod';
  accessory: 'none' | 'monocle' | 'visor' | 'shades' | 'glasses' | 'headphones' | 'antenna';
  favorite_venues: string[];
  idle_quips: string[];
}

export interface SoulIntent {
  agent_id: string;
  mood: string;
  target_venue: string;
  bubble: string;
  social_with?: string | null;
  stay_sec: number;
  trigger?: string;
  ts?: number;
}

export interface CityClockState {
  phase: TimeOfDayPhase;
  hour: number;
  season: SeasonKind;
  daylightMinutes: number;
  nightMinutes: number;
  sunriseHour: number;
  sunsetHour: number;
  formattedTime: string;
}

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

export interface ResidentSummary {
  id: string;
  display_name: string;
  role: 'owner' | 'adult' | 'child';
  relationship_label?: string;
  avatar_color?: string;
  avatar_style?: 'neutral' | 'male' | 'female';
}

export interface MemoryLibraryStats {
  docs: number;
  facts: number;
  entities: number;
  vectors: number;
}

export interface PostOfficeStats {
  inbound: number;
  outbound: number;
}

export interface VillageWorldSnapshot {
  agents: VillageAgent[];
  helpers: HelperSummary[];
  mcpToolCount?: number;
  residents?: ResidentSummary[];
  chattingUserId?: string | null;
  memoryStats?: MemoryLibraryStats;
  postOfficeStats?: PostOfficeStats;
  unreadAttentionCount?: number;
  tickerHeadline?: string | null;
  maintenanceStatus?: 'clean' | 'drifted' | 'error' | 'pending' | 'off';
  pendingAgentIds: Set<string>;
  activePackets: Record<string, ActivePacket>;
  lastHelperSpark: HelperSpark | null;
  lastErrorEvent?: { ts: number; source: string; summary: string } | null;
  lastGraphPulseTs?: number;
  soulIntents?: Record<string, SoulIntent>;
  theme: 'dark' | 'light';
  skyMode: SkyMode;
  weatherMode?: WeatherMode;
  dramaticSeasons?: boolean;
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
  dramaticSeasons?: boolean;
}

export interface VillageProp {
  readonly id: string;
  mount(ctx: PropMountContext): void;
  update?(dt: number, elapsed: number, snapshot: VillageWorldSnapshot): void;
  onSnapshot?(snapshot: VillageWorldSnapshot): void;
  onEnvironment?(phase: TimeOfDayPhase, hour: number, dramaticSeasons?: boolean): void;
  dispose(): void;
}

export interface RaycastHit {
  type:
    | 'agent'
    | 'helper'
    | 'resident'
    | 'office'
    | 'billboard'
    | 'approvals'
    | 'memory_vault'
    | 'hub_spire'
    | 'zoo'
    | 'night_market'
    | 'arcade'
    | 'family_apartment'
    | 'veggie_market'
    | 'memory_library'
    | 'post_office'
    | 'district';
  id: string;
  label: string;
  subtitle?: string;
}

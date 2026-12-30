import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { EffectComposer } from 'three/examples/jsm/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/examples/jsm/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/examples/jsm/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/examples/jsm/postprocessing/OutputPass.js';
import {
  disposeSharedTextures,
  ENVIRONMENT_PALETTES,
  getSkyGradientTexture,
  resolveBlendedEnvironment,
  resolveTimeOfDay,
  sunPositionForHour,
} from './LightingTheme';
import {
  BOT_GATE_X,
  computeVillageLayout,
  isInsideOffice,
  MINION_GATE_X,
  OFFICE_CENTER,
  OFFICE_ELEVATOR_POS,
  OFFICE_FLOOR_HEIGHT,
  OFFICE_FLOORS,
  SCOUT_GATE_X,
  setDynamicHomeObstacles,
  setDynamicPropObstacles,
  type WorldObstacleBox,
} from '../world/LayoutPlanner';
import { createTerrain, type TerrainRig } from '../world/TerrainBuilder';
import { createCentralOffice, type OfficeRig } from '../world/OfficeBuilder';
import { createAgentHome, disposeSharedHomeGeometries, type HomeRig } from '../world/HomeBuilder';
import { createToolShedWorkshop, type WorkshopRig } from '../world/WorkshopBuilder';
import {
  AgentActor,
  disposeActivityBubbleTextures,
  type AgentStorySnapshot,
  type BistroSeatRegistry,
} from '../entities/AgentActor';
import {
  VehicleManager,
  type VehicleStorySnapshot,
} from '../entities/VehicleManager';
import { PacketTrailSystem } from '../entities/PacketTrail';
import { PropRegistry } from '../props/PropRegistry';
import { ResidentsProp } from './ResidentsProp';
import { BillboardProp } from '../props/BillboardProp';
import { BISTRO_SEATS, BOT_COLONY_POS, CommunityProp, MINION_TOWNSHIP_POS } from '../props/CommunityProp';
import { CyberCityLandmarksProp } from '../props/CyberCityLandmarksProp';
import { SoulVenuesProp } from '../props/SoulVenuesProp';
import {
  MemoryLibraryAndPostOfficeProp,
  POST_OFFICE_POS,
} from '../props/MemoryLibraryAndPostOfficeProp';
import { ZooAndRiverProp } from '../props/ZooAndRiverProp';
import { WeatherProp, resolveActiveWeather, type ActiveWeather } from '../props/WeatherProp';
import { HelperCommuterProp } from '../props/HelperCommuterProp';
import { FireEmergencyProp } from '../props/FireEmergencyProp';
import { NatureProp } from '../props/NatureProp';
import { AmbienceProp } from '../props/AmbienceProp';
import { VillageAudio } from './VillageAudio';
import type { BuildingSlot, RaycastHit, TimeOfDayPhase, VillageWorldSnapshot } from '../types';

const STORY_STORAGE_KEY = 'alberto_village_story_v1';

interface PersistedVillageStory {
  vehicles?: VehicleStorySnapshot[];
  agents?: Record<string, AgentStorySnapshot>;
}

function loadPersistedStory(): PersistedVillageStory | null {
  try {
    const raw = localStorage.getItem(STORY_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as PersistedVillageStory;
    return parsed && typeof parsed === 'object' ? parsed : null;
  } catch {
    return null;
  }
}

export interface MinimapState {
  cameraTarget: { x: number; z: number };
  cameraYaw: number;
  agents: Array<{
    id: string;
    name: string;
    x: number;
    z: number;
    status: string;
    kind: string;
  }>;
}

export type GraphicsQuality = 'low' | 'balanced' | 'high';

export interface MovieShot {
  title: string;
  subtitle: string;
  kind: 'overview' | 'district' | 'agent';
}

export interface SoulMovieCandidate {
  key: string;
  kind: 'overview' | 'district' | 'agent';
  x: number;
  z: number;
  baseWeight: number;
  /** Live activity score: 0 = empty/all asleep (skipped when busier areas exist). */
  liveActivity?: number;
}

const DUSK_NIGHT_BOOST_IDS = new Set([
  'night-market',
  'neon-stage',
  'neon-dojo',
  'observatory',
  'office',
  'homevale',
]);
const DAY_BOOST_IDS = new Set([
  'central-park',
  'zoo',
  'farmlands',
  'coffee-lab',
  'river-pier',
  'zen-garden',
  'overview',
]);

/**
 * Pure Soul Director shot picker: no fixed loop order.
 * Scores candidates by spatial cohesion (smooth zero-jolt flights),
 * recency penalty (avoids repeats), and mood/time-of-day weight,
 * then draws randomly from the weighted top pool.
 */
export function pickSoulDirectedShot(
  candidates: ReadonlyArray<SoulMovieCandidate>,
  currentTarget: { x: number; z: number },
  recentKeys: ReadonlyArray<string>,
  phase: TimeOfDayPhase,
  rng: () => number = Math.random,
): SoulMovieCandidate | null {
  if (candidates.length === 0) return null;
  const recentSet = new Set(recentKeys);
  const lastKey = recentKeys.length > 0 ? recentKeys[recentKeys.length - 1] : null;
  const nonRepeat = candidates.length > 1 && lastKey
    ? candidates.filter((c) => c.key !== lastKey)
    : candidates;
  // Prioritize active areas: skip dead/sleeping zones (liveActivity === 0) whenever
  // at least one other candidate has live activity happening.
  const activePool = nonRepeat.filter((c) => (c.liveActivity ?? 1) > 0);
  const pool = activePool.length > 0 ? activePool : nonRepeat;

  const isDark = phase === 'dusk' || phase === 'night';
  const scored = pool.map((c) => {
    const dist = Math.hypot(c.x - currentTarget.x, c.z - currentTarget.z);
    // Smooth cohesion curve: nearby places feel connected, distant places still reachable organically
    const cohesion = 1 / (1 + Math.pow(dist / 75, 1.35));
    const recency = recentSet.has(c.key) ? 0.14 : 1.0;
    const activity = Math.max(0.25, 1 + (c.liveActivity ?? 0) * 0.65);
    const id = c.key.startsWith('district:') ? c.key.slice(9) : c.key;
    const moodBoost =
      c.kind === 'agent'
        ? 1.35
        : isDark && DUSK_NIGHT_BOOST_IDS.has(id)
          ? 1.55
          : !isDark && DAY_BOOST_IDS.has(id)
            ? 1.35
            : 1.0;
    const weight = Math.max(0.01, c.baseWeight * activity * cohesion * recency * moodBoost);
    return { candidate: c, weight };
  });

  scored.sort((a, b) => b.weight - a.weight);
  const top = scored.slice(0, Math.min(7, scored.length));
  const totalWeight = top.reduce((sum, item) => sum + item.weight, 0);
  let pick = rng() * totalWeight;
  for (const item of top) {
    pick -= item.weight;
    if (pick <= 0) return item.candidate;
  }
  return top[top.length - 1]?.candidate ?? pool[0];
}

export interface MovieSceneSpec {
  id: string;
  title: string;
  subtitle: string;
  kind: 'overview' | 'district';
  target: [number, number, number];
  radius: number;
  height: number;
  heightDrift: number;
  startAngle: number;
  sweepAngle: number;
  camPos?: [number, number, number];
}

const MOVIE_SHOT_DURATION = 11.0;
const MOVIE_AGENT_DURATION = 9.0;
const MOVIE_CUT_MIN_SEC = 2.8;
const MOVIE_CUT_MAX_SEC = 6.0;
const MOVIE_CUT_SPEED = 22.0; // world units per second average flight speed

// Ordered as a continuous geographical loop (Overview -> West -> Center -> East -> South return)
// so neighboring shots flow smoothly without cross-map whip-pans.
// Also acts as the single source of truth for district focus targets.
export const MOVIE_SCENES: ReadonlyArray<MovieSceneSpec> = [
  { id: 'overview', title: 'Cyber City', subtitle: 'City Overview', kind: 'overview', target: [14.0, 1.5, 12.0], radius: 92.0, height: 48.0, heightDrift: -8.0, startAngle: 0.25, sweepAngle: 0.42, camPos: [14.0, 56.0, 84.0] },
  // West wing
  { id: 'memory-library', title: 'Memory Library', subtitle: 'Archive & Knowledge Vault', kind: 'district', target: [-78.0, 2.2, 6.5], radius: 22.0, height: 13.8, heightDrift: -1.6, startAngle: -0.25, sweepAngle: 0.65, camPos: [-78.0, 16.5, 29.0] },
  { id: 'coffee-lab', title: 'Coffee Lab', subtitle: 'Roastery & Hangout', kind: 'district', target: [-78.0, 1.2, -5.2], radius: 14.5, height: 8.6, heightDrift: 1.0, startAngle: -0.15, sweepAngle: 0.68, camPos: [-78.0, 9.5, 6.5] },
  { id: 'toolworks', title: 'Toolworks', subtitle: 'Artisan Quarter · Helpers & MCP', kind: 'district', target: [-54.0, 1.0, -8.5], radius: 20.0, height: 13.5, heightDrift: -1.6, startAngle: -0.3, sweepAngle: 0.65, camPos: [-54.0, 15.0, 10.0] },
  { id: 'night-market', title: 'Night Market', subtitle: 'Neon Stalls & Lantern Lane', kind: 'district', target: [-33.2, 1.2, -4.2], radius: 16.5, height: 9.2, heightDrift: 1.2, startAngle: 0.05, sweepAngle: 0.68, camPos: [-33.2, 11.0, 10.5] },
  { id: 'minions', title: 'Minion Township', subtitle: 'Worker District', kind: 'district', target: [MINION_TOWNSHIP_POS.x, 0.8, MINION_TOWNSHIP_POS.z], radius: 22.0, height: 14.5, heightDrift: -1.8, startAngle: -0.35, sweepAngle: 0.66, camPos: [MINION_TOWNSHIP_POS.x - 5.5, 16.5, MINION_TOWNSHIP_POS.z + 19.5] },
  // Central campus
  { id: 'office', title: 'Central HQ', subtitle: 'Master Campus & Star Hub', kind: 'district', target: [OFFICE_CENTER.x, 4.4, OFFICE_CENTER.z], radius: 22.0, height: 12.8, heightDrift: -1.8, startAngle: 0.35, sweepAngle: 0.72, camPos: [OFFICE_CENTER.x + 9.5, 12.2, OFFICE_CENTER.z + 17.5] },
  { id: 'fire-station', title: 'Fire Station', subtitle: 'Emergency Response · Bay 1', kind: 'district', target: [37.8, 1.8, -4.9], radius: 14.0, height: 8.6, heightDrift: 1.0, startAngle: 0.15, sweepAngle: 0.65, camPos: [37.8, 8.8, 6.2] },
  { id: 'post-office', title: 'Post Office', subtitle: 'Inbound & Outbound Relay', kind: 'district', target: [POST_OFFICE_POS.x, 1.6, POST_OFFICE_POS.z - 0.5], radius: 13.5, height: 7.8, heightDrift: 1.1, startAngle: 2.5, sweepAngle: 0.68, camPos: [POST_OFFICE_POS.x + 4.5, 8.2, POST_OFFICE_POS.z - 9.8] },
  { id: 'central-park', title: 'Central Park', subtitle: 'Fountain & Promenades', kind: 'district', target: [18.0, 0.8, 16.0], radius: 18.0, height: 12.5, heightDrift: -1.4, startAngle: 0.15, sweepAngle: 0.66, camPos: [18.0, 14.5, 30.5] },
  { id: 'zoo', title: 'Riverfront Zoo', subtitle: 'Wildlife Sanctuary', kind: 'district', target: [18.0, 1.0, 33.5], radius: 21.0, height: 15.0, heightDrift: -1.8, startAngle: -0.35, sweepAngle: 0.64, camPos: [18.0, 17.5, 52.5] },
  // East bank & frontier
  { id: 'bots', title: 'Bot Colony', subtitle: 'Specialist Residences', kind: 'district', target: [BOT_COLONY_POS.x, 0.8, BOT_COLONY_POS.z], radius: 22.0, height: 14.8, heightDrift: -1.6, startAngle: 0.2, sweepAngle: 0.66, camPos: [BOT_COLONY_POS.x + 4.5, 16.8, BOT_COLONY_POS.z + 19.5] },
  { id: 'river-pier', title: 'River Pier', subtitle: 'Waterfront Crossing', kind: 'district', target: [84.8, 1.0, 14.5], radius: 15.0, height: 8.8, heightDrift: 1.2, startAngle: 0.6, sweepAngle: 0.68, camPos: [96.0, 10.5, 23.0] },
  { id: 'riverside-bots', title: 'Riverside Bots', subtitle: 'East Bank District', kind: 'district', target: [98.0, 1.0, 26.5], radius: 22.0, height: 15.5, heightDrift: -1.8, startAngle: -0.2, sweepAngle: 0.62, camPos: [98.0, 18.0, 46.0] },
  { id: 'homevale', title: 'Homevale', subtitle: 'Resident Neighborhood', kind: 'district', target: [114.0, 1.8, 5.0], radius: 18.0, height: 10.5, heightDrift: 1.4, startAngle: 0.05, sweepAngle: 0.68, camPos: [114.0, 11.5, 19.0] },
  { id: 'zen-garden', title: 'Zen Garden', subtitle: 'Quiet Courtyard', kind: 'district', target: [124.0, 1.2, -10.4], radius: 15.0, height: 9.8, heightDrift: -1.0, startAngle: 0.15, sweepAngle: 0.66, camPos: [124.0, 11.5, 2.5] },
  { id: 'observatory', title: 'Observatory', subtitle: 'Hilltop Dome', kind: 'district', target: [145.0, 2.2, -10.8], radius: 16.5, height: 10.8, heightDrift: 1.6, startAngle: -0.25, sweepAngle: 0.72, camPos: [145.0, 12.5, 3.0] },
  { id: 'neon-dojo', title: 'Neon Dojo', subtitle: 'Training Grounds', kind: 'district', target: [137.0, 1.2, 4.8], radius: 14.5, height: 8.6, heightDrift: 1.0, startAngle: 0.2, sweepAngle: 0.66, camPos: [137.0, 9.5, 16.5] },
  { id: 'neon-stage', title: 'Neon Stage', subtitle: 'Music Plaza', kind: 'district', target: [132.0, 1.4, 20.5], radius: 16.5, height: 11.2, heightDrift: -1.4, startAngle: -0.35, sweepAngle: 0.7, camPos: [132.0, 13.5, 34.0] },
  { id: 'scout-town', title: 'Scout Town', subtitle: 'Frontier Outpost', kind: 'district', target: [171.0, 1.4, 14.0], radius: 18.0, height: 10.8, heightDrift: 1.4, startAngle: 0.3, sweepAngle: 0.65, camPos: [171.0, 15.0, 32.0] },
  // South return loop
  { id: 'farmlands', title: 'Farmlands', subtitle: 'South Agricultural Belt', kind: 'district', target: [48.0, 1.2, 62.5], radius: 24.0, height: 16.0, heightDrift: -1.8, startAngle: 0.1, sweepAngle: 0.62, camPos: [48.0, 18.0, 82.0] },
];

export interface VillageEngineCallbacks {
  onSelect: (hit: RaycastHit) => void;
  onDoubleClick: (hit: RaycastHit) => void;
  onHover: (hit: RaycastHit | null, screenX: number, screenY: number) => void;
  onFollowChange?: (agentId: string | null) => void;
  onResidentFollowChange?: (residentId: string | null) => void;
  onMovieModeChange?: (enabled: boolean) => void;
  onMovieShotChange?: (shot: MovieShot | null) => void;
  onDistrictsLoadProgress?: (loaded: number, total: number) => void;
  onMinimapUpdate?: (state: MinimapState) => void;
  onContextLostChange?: (lost: boolean) => void;
}

// Default & Reset: balanced hero vantage framing Central HQ + Approvals Beacon + Hub Spire + Tool Shed & Star-Topology Conduits
const DEFAULT_CAM_POS = new THREE.Vector3(OFFICE_CENTER.x - 1.5, 18.5, OFFICE_CENTER.z + 28.0);
const DEFAULT_CAM_TARGET = new THREE.Vector3(OFFICE_CENTER.x - 3.5, 1.8, OFFICE_CENTER.z + 0.5);

interface CameraTransition {
  startPos: THREE.Vector3;
  endPos: THREE.Vector3;
  startTarget: THREE.Vector3;
  endTarget: THREE.Vector3;
  progress: number;
  duration: number;
}

function applyShadowFlags(
  root: THREE.Object3D,
  cast: boolean,
  receive: boolean,
  selectiveProps = false,
) {
  root.traverse((obj) => {
    if (obj instanceof THREE.Mesh) {
      const mat = obj.material;
      const isTransparent =
        !Array.isArray(mat) && Boolean((mat as THREE.Material).transparent);
      const skipCast = Boolean(obj.userData?.noShadowCast);
      let shouldCast = cast && !isTransparent && !skipCast;
      if (shouldCast && selectiveProps) {
        // Only cast shadows from vertical/volumetric structures (buildings, landmarks, trees, piers, trains)
        const geo = obj.geometry;
        if (!geo.boundingBox) geo.computeBoundingBox();
        const bb = geo.boundingBox;
        if (bb) {
          const sx = (bb.max.x - bb.min.x) * Math.abs(obj.scale.x);
          const sy = (bb.max.y - bb.min.y) * Math.abs(obj.scale.y);
          const sz = (bb.max.z - bb.min.z) * Math.abs(obj.scale.z);
          if (sy < 0.25 && Math.max(sx, sz) > 1.2) shouldCast = false;
          if (Math.max(sx, sy, sz) < 0.22) shouldCast = false;
        }
      }
      obj.castShadow = shouldCast;
      obj.receiveShadow = receive && !isTransparent;
    }
  });
}

export const WORLD_MIN_X = -112;
export const WORLD_MAX_X = 232;
export const WORLD_MIN_Z = -58;
export const WORLD_MAX_Z = 66;

export class VillageEngine {
  private container: HTMLElement;
  private callbacks: VillageEngineCallbacks;

  private scene: THREE.Scene;
  private camera: THREE.PerspectiveCamera;
  private renderer: THREE.WebGLRenderer;
  private controls: OrbitControls;
  private hemiLight: THREE.HemisphereLight;
  private sunLight: THREE.DirectionalLight;
  private nightPlazaLights: THREE.PointLight[] = [];
  private envRT: THREE.WebGLRenderTarget | null = null;
  private envPhase: TimeOfDayPhase | null = null;
  private composer: EffectComposer | null = null;
  private bloomPass: UnrealBloomPass | null = null;
  private readonly sunOffsetVec = new THREE.Vector3();
  private readonly shadowRightVec = new THREE.Vector3();
  private readonly shadowUpVec = new THREE.Vector3();
  private readonly shadowDirVec = new THREE.Vector3();
  private shadowHalfExtent = 55;
  private weatherProp = new WeatherProp();

  private worldRoot = new THREE.Group();
  private homesRoot = new THREE.Group();
  private actorsRoot = new THREE.Group();
  private propsRoot = new THREE.Group();
  private pickablePropTargets: THREE.Object3D[] = [];

  private terrain: TerrainRig;
  private office: OfficeRig;
  private workshop: WorkshopRig | null = null;
  private vehicleManager = new VehicleManager();
  private communityProp = new CommunityProp();
  private fireEmergencyProp = new FireEmergencyProp({
    onDispatch: () => this.audio.playFireSirenBlip(),
  });
  private residentsProp = new ResidentsProp();
  private zooAndRiverProp = new ZooAndRiverProp();
  private libraryAndPostProp!: MemoryLibraryAndPostOfficeProp;
  private packetTrails = new PacketTrailSystem();
  private propRegistry = new PropRegistry();
  private audio = new VillageAudio();
  private lastMinimapTs = 0;
  private minimapVisible = false;
  private lastPickableSig = '';
  private persistTimer: ReturnType<typeof setInterval> | null = null;
  private deferredMountRaf: number | null = null;
  private deferredPropsQueue: import('../types').VillageProp[] = [];
  private deferredPropsTotal = 0;
  private deferredPropsLoaded = 0;
  private pendingFollowResidentId: string | null = null;
  private pendingTelegramSummary: string | null | undefined = undefined;
  private quality: GraphicsQuality = 'balanced';

  private seatByAgent = new Map<string, number>();
  private venueSpotByAgent = new Map<string, { venue: string; idx: number }>();
  private seatRegistry: BistroSeatRegistry = {
    claimSeat: (agentId: string, preferredIndex?: number): number => {
      const taken = new Set<number>();
      for (const [aid, idx] of this.seatByAgent.entries()) {
        if (aid !== agentId) taken.add(idx);
      }
      if (
        preferredIndex !== undefined &&
        preferredIndex >= 0 &&
        preferredIndex < BISTRO_SEATS.length &&
        !taken.has(preferredIndex)
      ) {
        this.seatByAgent.set(agentId, preferredIndex);
        return preferredIndex;
      }
      for (let i = 0; i < BISTRO_SEATS.length; i++) {
        if (!taken.has(i)) {
          this.seatByAgent.set(agentId, i);
          return i;
        }
      }
      const fallback = 0;
      this.seatByAgent.set(agentId, fallback);
      return fallback;
    },
    releaseSeat: (agentId: string) => {
      this.seatByAgent.delete(agentId);
    },
    claimVenueSpot: (agentId: string, venue: string, count: number, preferredIndex?: number): number => {
      const safeCount = Math.max(1, count);
      const taken = new Set<number>();
      for (const [aid, entry] of this.venueSpotByAgent.entries()) {
        if (aid !== agentId && entry.venue === venue) taken.add(entry.idx);
      }
      if (
        preferredIndex !== undefined &&
        preferredIndex >= 0 &&
        preferredIndex < safeCount &&
        !taken.has(preferredIndex)
      ) {
        this.venueSpotByAgent.set(agentId, { venue, idx: preferredIndex });
        return preferredIndex;
      }
      for (let i = 0; i < safeCount; i++) {
        if (!taken.has(i)) {
          this.venueSpotByAgent.set(agentId, { venue, idx: i });
          return i;
        }
      }
      const fallback = preferredIndex !== undefined && preferredIndex >= 0 ? preferredIndex % safeCount : 0;
      this.venueSpotByAgent.set(agentId, { venue, idx: fallback });
      return fallback;
    },
    releaseVenueSpot: (agentId: string) => {
      this.venueSpotByAgent.delete(agentId);
    },
  };
  private persistedAgentCache: Record<string, AgentStorySnapshot> = {};

  private hoverRing: THREE.Mesh;
  private hoverRingGeo: THREE.RingGeometry;
  private hoverRingMat: THREE.MeshBasicMaterial;
  private hoverRingBaseScale = 1;
  private lastHoveredHit: RaycastHit | null = null;
  private lastRebalanceTs = 0;
  private contextLost = false;
  private telegramPostVec = new THREE.Vector3(POST_OFFICE_POS.x, 1.5, POST_OFFICE_POS.z);
  private liftRidersBuf: AgentActor[] = [];
  private extraCrowdBuf: Array<{ id: string; x: number; y: number; z: number }> = [];
  private fullCrowdBuf: Array<{ id: string; x: number; y: number; z: number }> = [];
  private actorCrowdPool: Array<{ id: string; x: number; y: number; z: number }> = [];
  private reducedMotionMql: MediaQueryList | null =
    typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia('(prefers-reduced-motion: reduce)')
      : null;
  private prefersReducedMotion = Boolean(this.reducedMotionMql?.matches);
  private onReducedMotionChange = (ev: MediaQueryListEvent) => {
    this.prefersReducedMotion = ev.matches;
  };
  private resolvePacketTarget = (id: string): THREE.Vector3 | null => {
    if (id === 'telegram-post') return this.telegramPostVec;
    const actor = this.actors.get(id);
    return actor ? actor.currentPosition : null;
  };
  private visibleLabeledActorsBuf: AgentActor[] = [];
  private lastPersistedStoryJson = '';

  get isContextLost(): boolean {
    return this.contextLost;
  }
  private dustGroup = new THREE.Group();
  private dustGeo: THREE.IcosahedronGeometry;
  private dustPuffs: Array<{
    mesh: THREE.Mesh;
    mat: THREE.MeshBasicMaterial;
    age: number;
    life: number;
    vx: number;
    vy: number;
    vz: number;
  }> = [];
  private dustSpawnCooldown = 0;
  private pressedKeys = new Set<string>();
  private readonly keyPanForward = new THREE.Vector3();
  private readonly keyPanRight = new THREE.Vector3();
  private readonly keyPanDelta = new THREE.Vector3();

  private homes = new Map<string, HomeRig>();
  private actors = new Map<string, AgentActor>();
  private lastTopologyKey = '';
  private currentPhase: TimeOfDayPhase;
  private currentHour: number;
  private snapshot: VillageWorldSnapshot;
  private cachedWeather: ActiveWeather = 'clear';
  private lastWeatherCheckMs = 0;
  private lastWeatherMode: VillageWorldSnapshot['weatherMode'] = undefined;
  private lastWeatherDramatic = false;

  // Performance & adaptive loop state
  private rafId: number | null = null;
  private clockTimer: ReturnType<typeof setInterval> | null = null;
  private paused = false;
  private inViewport = true;
  private lastFrameTs = 0;
  private elapsed = 0;
  private lastOrbitTs = 0;
  private camTransition: CameraTransition | null = null;
  private movieModeEnabled = false;
  private movieShotElapsed = 0;
  private movieShotDuration = MOVIE_SHOT_DURATION;
  private movieActiveScene: MovieSceneSpec | null = null;
  private movieActiveAgentId: string | null = null;
  private movieRecentKeys: string[] = [];
  private movieAgentAngleStart = 0.4;
  private movieOrbitDir = 1;
  private movieRadiusScale = 1;
  private movieHeightOffset = 0;
  private movieCutFromPos = new THREE.Vector3();
  private movieCutFromTarget = new THREE.Vector3();
  private movieCutProgress = 1;
  private movieCutDuration = MOVIE_CUT_MIN_SEC;
  private movieCutArcHeight = 0;
  private movieGoalPos = new THREE.Vector3();
  private movieGoalTarget = new THREE.Vector3();
  private followingAgentId: string | null = null;
  private followingResidentId: string | null = null;
  private readonly followTargetVec = new THREE.Vector3();
  private readonly followDeltaVec = new THREE.Vector3();
  private disposed = false;

  // Raycasting & pointer tracking
  private raycaster = new THREE.Raycaster();
  private pointerNdc = new THREE.Vector2();
  private pointerDownPos = { x: 0, y: 0 };
  private lastHoverCheckTs = 0;

  private resizeObserver: ResizeObserver;
  private intersectionObserver: IntersectionObserver | null = null;

  constructor(
    container: HTMLElement,
    initialSnapshot: VillageWorldSnapshot,
    callbacks: VillageEngineCallbacks,
  ) {
    this.container = container;
    this.callbacks = callbacks;
    this.snapshot = initialSnapshot;

    const initialEnv = resolveTimeOfDay(initialSnapshot.skyMode, new Date(), {
      dramaticSeasons: initialSnapshot.dramaticSeasons,
    });
    this.currentPhase = initialEnv.phase;
    this.currentHour = initialEnv.hour;
    const palette = resolveBlendedEnvironment(
      initialEnv.hour,
      initialEnv.season,
      initialEnv.sunriseHour,
      initialEnv.sunsetHour,
    );

    // 1. Scene & smooth exponential atmospheric horizon haze
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(palette.sky);
    this.scene.fog = new THREE.FogExp2(palette.fog, 0.0046);

    // 2. Camera (extended far plane for large multi-district Cyber City & distant skyline)
    const width = Math.max(container.clientWidth, 320);
    const height = Math.max(container.clientHeight, 240);
    this.camera = new THREE.PerspectiveCamera(40, width / height, 0.8, 900);
    this.camera.position.copy(DEFAULT_CAM_POS);

    // 3. Fast WebGLRenderer with standard hardware depth buffer (early-Z) + Filmic ACES Tone Mapping
    this.renderer = new THREE.WebGLRenderer({
      antialias: true,
      alpha: false,
      powerPreference: 'high-performance',
      stencil: false,
      preserveDrawingBuffer: false,
    });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    this.renderer.setSize(width, height);
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = palette.isDarkSky ? 0.92 : 0.94;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFShadowMap;
    container.appendChild(this.renderer.domElement);

    // 3b. Sky-synced PMREM IBL environment map + lazy HDR bloom (only allocated when dark-sky bloom is active)
    this.rebuildSkyEnvironment(this.currentPhase);
    if (palette.lampHaloOpacity > 0.05) {
      this.ensureComposer(palette.isDarkSky ? 0.30 : 0.0);
      if (this.bloomPass) this.bloomPass.enabled = true;
    }

    // 4. OrbitControls (full interactive ground-plane pan, orbit, zoom anywhere in town!)
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.target.copy(DEFAULT_CAM_TARGET);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.08;
    this.controls.screenSpacePanning = false;
    this.controls.panSpeed = 1.2;
    this.controls.zoomSpeed = 1.15;
    this.controls.maxPolarAngle = Math.PI * 0.435;
    this.controls.minPolarAngle = 0.2;
    this.controls.minDistance = 5.5;
    this.controls.maxDistance = 320;
    this.controls.addEventListener('start', this.onOrbitStart);
    this.controls.addEventListener('change', this.onOrbitChange);
    this.controls.update();

    // 5. Scene lighting synced to real-time Sun/Moon + 4 warm civic plaza night PointLights
    this.hemiLight = new THREE.HemisphereLight(
      palette.hemiSky,
      palette.hemiGround,
      palette.hemiIntensity,
    );
    this.sunLight = new THREE.DirectionalLight(palette.sunColor, palette.sunIntensity);
    this.sunOffsetVec.copy(sunPositionForHour(this.currentHour));
    this.sunLight.castShadow = true;
    this.sunLight.shadow.mapSize.set(2048, 2048);
    this.sunLight.shadow.camera.near = 2;
    this.sunLight.shadow.camera.far = 340;
    const d = this.shadowHalfExtent;
    this.sunLight.shadow.camera.left = -d;
    this.sunLight.shadow.camera.right = d;
    this.sunLight.shadow.camera.top = d;
    this.sunLight.shadow.camera.bottom = -d;
    this.sunLight.shadow.bias = -0.0004;
    this.sunLight.shadow.normalBias = 0.018;
    this.scene.add(this.hemiLight, this.sunLight, this.sunLight.target);

    const plazaLightCoords: Array<[number, number, number, number]> = [
      [OFFICE_CENTER.x, 4.5, OFFICE_CENTER.z + 2.4, 0xffd79a],
      [0, 4.2, 0.5, 0xffd166],
      [-33.2, 3.8, -6.5, 0xffb76b],
      [78.0, 4.5, 0.0, 0x93c5fd],
      // Extended East/West district night fill so outer districts match HQ warmth
      [-78.0, 5.2, 4.0, 0xa7f3d0],   // Grand Memory Library & Coffee Lab
      [114.0, 4.5, 4.0, 0xffd6a5],   // Homevale Family City
      [134.0, 4.5, -10.5, 0xbae6fd], // Zen Garden & Sky Observatory
      [169.0, 4.5, 4.0, 0xfde68a],   // Town Planning & Scout Town
    ];
    const nightGlow = Math.max(0, palette.lampHaloOpacity);
    for (const [lx, ly, lz, col] of plazaLightCoords) {
      const pl = new THREE.PointLight(col, nightGlow * 2.0, 26, 1.75);
      pl.position.set(lx, ly, lz);
      this.scene.add(pl);
      this.nightPlazaLights.push(pl);
    }
    this.updateShadowFrustum();

    // 6. Tactile ground hover ring
    this.hoverRingGeo = new THREE.RingGeometry(0.95, 1.15, 28);
    this.hoverRingMat = new THREE.MeshBasicMaterial({
      color: 0x38bdf8,
      transparent: true,
      opacity: 0.85,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    this.hoverRing = new THREE.Mesh(this.hoverRingGeo, this.hoverRingMat);
    this.hoverRing.rotation.x = -Math.PI / 2;
    this.hoverRing.position.y = 0.09;
    this.hoverRing.visible = false;

    // 6b. Pooled lightweight dust puffs for sprinting commuters & riding bikes/scooters
    this.dustGeo = new THREE.IcosahedronGeometry(0.14, 0);
    for (let i = 0; i < 16; i++) {
      const mat = new THREE.MeshBasicMaterial({
        color: 0xe2e8f0,
        transparent: true,
        opacity: 0,
        depthWrite: false,
      });
      const mesh = new THREE.Mesh(this.dustGeo, mat);
      mesh.visible = false;
      this.dustGroup.add(mesh);
      this.dustPuffs.push({ mesh, mat, age: 1, life: 0.48, vx: 0, vy: 0, vz: 0 });
    }

    // 7. Scene groups
    this.worldRoot.add(
      this.homesRoot,
      this.actorsRoot,
      this.vehicleManager.group,
      this.propsRoot,
      this.packetTrails.group,
      this.dustGroup,
      this.hoverRing,
    );
    this.scene.add(this.worldRoot);

    // 7b. Restore persistent world story (last locations of vehicles & agents)
    const savedStory = loadPersistedStory();
    if (savedStory?.vehicles) {
      this.vehicleManager.hydrate(savedStory.vehicles);
    }
    if (savedStory?.agents) {
      this.persistedAgentCache = { ...savedStory.agents };
    }

    // 8. Linear Boulevard Terrain + Central Office
    this.terrain = createTerrain(this.currentPhase);
    this.office = createCentralOffice(this.currentPhase);
    applyShadowFlags(this.terrain.group, false, true);
    applyShadowFlags(this.office.group, true, true);
    applyShadowFlags(this.vehicleManager.group, true, false);
    this.worldRoot.add(this.terrain.group, this.office.group);

    // 9. Pluggable Props — mount lightweight core props on Frame 0 so the hero HQ renders instantly,
    // then stagger heavy outer-district props 1 per rAF tick so the main thread never stalls.
    this.propRegistry.register(new BillboardProp());
    this.propRegistry.register(this.fireEmergencyProp);
    this.propRegistry.register(this.weatherProp);
    this.propRegistry.register(new HelperCommuterProp());
    this.libraryAndPostProp = new MemoryLibraryAndPostOfficeProp({
      getMasterPos: () => {
        const master = this.actors.get('master');
        if (master) {
          return { x: master.currentPosition.x, y: 0, z: master.currentPosition.z };
        }
        return { x: 10.2, y: 0, z: -9.8 };
      },
      getAgentPos: (agentId: string) => {
        const actor = this.actors.get(agentId);
        if (actor) {
          return { x: actor.currentPosition.x, y: 0, z: actor.currentPosition.z };
        }
        return null;
      },
    });
    this.propRegistry.mountAll({
      scene: this.scene,
      root: this.propsRoot,
      phase: this.currentPhase,
      hour: this.currentHour,
      dramaticSeasons: Boolean(initialSnapshot.dramaticSeasons),
    });
    applyShadowFlags(this.propsRoot, true, true, true);
    this.syncDynamicPropObstacles();
    this.refreshPickablePropTargets();

    this.deferredPropsQueue = [
      this.communityProp,
      this.libraryAndPostProp,
      this.residentsProp,
      new CyberCityLandmarksProp(),
      new SoulVenuesProp(),
      new NatureProp(),
      new AmbienceProp(),
      this.zooAndRiverProp,
    ];
    this.deferredPropsTotal = this.deferredPropsQueue.length;
    this.deferredPropsLoaded = 0;
    this.callbacks.onDistrictsLoadProgress?.(0, this.deferredPropsTotal);
    this.scheduleNextDeferredProp();

    // 10. Initial snapshot sync
    this.audio.setPhase(this.currentPhase);
    this.syncSnapshot(initialSnapshot);
    this.emitMinimapState();

    // 11. Smooth continuous 10-minute seasonal CityClock gradient refresh (2x/sec, never steals RAF frames)
    this.clockTimer = setInterval(() => {
      if (this.disposed || this.paused || this.contextLost || document.hidden || !this.inViewport) {
        return;
      }
      if (this.snapshot.skyMode === 'auto' || this.snapshot.skyMode === 'realtime') {
        const nextEnv = resolveTimeOfDay(this.snapshot.skyMode, new Date(), {
          dramaticSeasons: this.snapshot.dramaticSeasons,
        });
        if (nextEnv.phase !== this.currentPhase || Math.abs(nextEnv.hour - this.currentHour) > 0.08) {
          this.applyEnvironment(nextEnv.phase, nextEnv.hour, nextEnv);
        }
      }
    }, 1500);

    // 11b. Persist story off the RAF hot path (every 5s while active)
    this.persistTimer = setInterval(() => {
      if (this.disposed || this.paused || document.hidden) return;
      this.persistStoryNow();
    }, 5000);

    // 12. Listeners & observers
    this.resizeObserver = new ResizeObserver(this.onResize);
    this.resizeObserver.observe(container);

    if (typeof IntersectionObserver !== 'undefined') {
      this.intersectionObserver = new IntersectionObserver(
        (entries) => {
          this.inViewport = entries[0]?.isIntersecting ?? true;
          this.evaluateLoopState();
        },
        { threshold: 0.02 },
      );
      this.intersectionObserver.observe(container);
    }

    document.addEventListener('visibilitychange', this.onVisibilityChange);
    window.addEventListener('beforeunload', this.onBeforeUnload);
    window.addEventListener('keydown', this.onKeyDown);
    window.addEventListener('keyup', this.onKeyUp);
    window.addEventListener('blur', this.onWindowBlur);
    this.reducedMotionMql?.addEventListener?.('change', this.onReducedMotionChange);
    const dom = this.renderer.domElement;
    dom.addEventListener('pointerdown', this.onPointerDown);
    dom.addEventListener('pointerup', this.onPointerUp);
    dom.addEventListener('pointermove', this.onPointerMove);
    dom.addEventListener('pointerleave', this.onPointerLeave);
    dom.addEventListener('dblclick', this.onDoubleClick);
    dom.addEventListener('webglcontextlost', this.onContextLost);
    dom.addEventListener('webglcontextrestored', this.onContextRestored);

    this.renderFrame();
    this.evaluateLoopState();
  }

  syncSnapshot(next: VillageWorldSnapshot) {
    this.snapshot = next;

    const env = resolveTimeOfDay(next.skyMode, new Date(), {
      dramaticSeasons: next.dramaticSeasons,
    });
    if (env.phase !== this.currentPhase || Math.abs(env.hour - this.currentHour) > 0.04) {
      this.applyEnvironment(env.phase, env.hour, env);
    }

    const topoKey = next.agents.map((a) => `${a.id}:${a.category ?? ''}:${a.role}`).join('|');

    if (topoKey !== this.lastTopologyKey) {
      this.lastTopologyKey = topoKey;
      this.rebuildRoster(next);
    }

    const activeIds = new Set<string>();
    for (const pkt of Object.values(next.activePackets)) {
      activeIds.add(pkt.from);
      activeIds.add(pkt.to);
    }

    const plateTheme = ENVIRONMENT_PALETTES[this.currentPhase].isDarkSky ? 'dark' : 'light';

    for (const agent of next.agents) {
      const awake =
        agent.status === 'online' ||
        agent.status === 'working' ||
        agent.status === 'input_required';
      this.homes.get(agent.id)?.setAwake(awake, this.currentPhase);
      this.homes.get(agent.id)?.setSoulAccent(agent.soul?.accent_color);

      this.actors.get(agent.id)?.syncState({
        status: agent.status,
        isPacketActive: activeIds.has(agent.id),
        hasHitl: next.pendingAgentIds.has(agent.id),
        label: agent.name,
        theme: plateTheme,
        phase: this.currentPhase,
        soul: agent.soul,
        soulIntent: next.soulIntents?.[agent.id],
      });
    }

    this.workshop?.syncHelpers(
      next.helpers,
      next.lastHelperSpark,
      this.currentPhase,
      next.mcpToolCount ?? 0,
      next.maintenanceStatus ?? 'clean',
    );

    this.propRegistry.notifySnapshot(next);
    const pickableSig = `${next.helpers.length}:${(next.residents ?? []).map((r) => r.id).join(',')}`;
    if (pickableSig !== this.lastPickableSig) {
      this.lastPickableSig = pickableSig;
      this.refreshPickablePropTargets();
    }
  }

  setPaused(paused: boolean) {
    this.paused = paused;
    this.evaluateLoopState();
  }

  setMinimapVisible(visible: boolean) {
    this.minimapVisible = visible;
    if (visible) {
      this.emitMinimapState();
    }
  }

  setSoundEnabled(enabled: boolean) {
    this.audio.setEnabled(enabled);
  }

  flyToWorldPoint(x: number, z: number) {
    const target = new THREE.Vector3(
      Math.max(WORLD_MIN_X, Math.min(WORLD_MAX_X, x)),
      0.8,
      Math.max(WORLD_MIN_Z, Math.min(WORLD_MAX_Z, z)),
    );
    const offset = this.camera.position.clone().sub(this.controls.target);
    const desiredDist = Math.min(Math.max(offset.length(), 10.0), 18.0);
    if (offset.lengthSq() > 0.1) {
      offset.setLength(desiredDist);
    } else {
      offset.set(0, 11.0, 14.0);
    }
    this.flyTo(target.clone().add(offset), target, 0.45);
  }

  flyTo(endPos: THREE.Vector3, endTarget: THREE.Vector3, duration = 0.45) {
    if (this.movieModeEnabled) {
      this.setMovieMode(false);
    }
    this.setFollowing(null);
    this.camTransition = {
      startPos: this.camera.position.clone(),
      endPos: endPos.clone(),
      startTarget: this.controls.target.clone(),
      endTarget: endTarget.clone(),
      progress: 0,
      duration,
    };
    this.lastOrbitTs = performance.now();
  }

  private setFollowingResident(residentId: string | null) {
    if (this.followingResidentId !== residentId) {
      this.followingResidentId = residentId;
      this.callbacks.onResidentFollowChange?.(residentId);
    }
  }

  private setFollowing(agentId: string | null) {
    if (agentId !== null) this.setFollowingResident(null);
    if (this.followingAgentId !== agentId) {
      this.followingAgentId = agentId;
      this.callbacks.onFollowChange?.(agentId);
    }
  }

  followResident(residentId: string | null) {
    if (!residentId) {
      this.pendingFollowResidentId = null;
      this.setFollowingResident(null);
      return;
    }
    const p = this.residentsProp.getResidentPosition(residentId);
    if (!p) {
      if (this.deferredPropsQueue.includes(this.residentsProp)) {
        this.pendingFollowResidentId = residentId;
      } else {
        this.setFollowingResident(null);
      }
      return;
    }
    this.pendingFollowResidentId = null;
    this.setFollowing(null);
    this.camTransition = null;
    this.controls.target.set(p.x, p.y + 0.9, p.z);
    this.camera.position.set(p.x + 5.8, p.y + 5.8, p.z + 7.6);
    this.controls.update();
    this.setFollowingResident(residentId);
    this.lastOrbitTs = performance.now();
  }

  followAgent(agentId: string | null) {
    if (!agentId || !this.actors.has(agentId)) {
      this.setFollowing(null);
      return;
    }
    const actor = this.actors.get(agentId)!;
    const p = actor.currentPosition;
    // Frame nicely around the agent on initial lock; user can freely orbit & zoom around them afterwards!
    this.camTransition = null;
    this.controls.target.set(p.x, p.y + 0.9, p.z);
    this.camera.position.set(p.x + 6.2, p.y + 6.4, p.z + 8.2);
    this.controls.update();
    this.setFollowing(agentId);
    this.lastOrbitTs = performance.now();
  }

  resetCamera() {
    this.flyTo(DEFAULT_CAM_POS, DEFAULT_CAM_TARGET);
  }

  focusDistrict(id: string) {
    const spec = MOVIE_SCENES.find((s) => s.id === id);
    if (!spec) return;
    const target = new THREE.Vector3(spec.target[0], spec.target[1], spec.target[2]);
    const pos = spec.camPos
      ? new THREE.Vector3(spec.camPos[0], spec.camPos[1], spec.camPos[2])
      : new THREE.Vector3(
          spec.target[0] + Math.sin(spec.startAngle) * spec.radius,
          spec.height,
          spec.target[2] + Math.cos(spec.startAngle) * spec.radius,
        );
    this.flyTo(pos, target);
  }

  focusOverview() {
    this.focusDistrict('overview');
  }

  focusOffice() {
    this.focusDistrict('office');
  }

  focusOfficeFloor(floor: number) {
    const f = Math.max(0, Math.min(OFFICE_FLOORS - 1, Math.floor(floor)));
    const fy = 0.28 + f * OFFICE_FLOOR_HEIGHT + 1.0;
    this.flyTo(
      new THREE.Vector3(OFFICE_CENTER.x + 6.4, fy + 2.6, OFFICE_CENTER.z + 9.8),
      new THREE.Vector3(OFFICE_CENTER.x, fy, OFFICE_CENTER.z),
    );
  }

  focusMinions() {
    this.focusDistrict('minions');
  }

  focusBots() {
    this.focusDistrict('bots');
  }

  focusZoo() {
    this.focusDistrict('zoo');
  }

  focusFamilyCity() {
    this.focusDistrict('homevale');
  }

  focusMemoryLibrary() {
    this.focusDistrict('memory-library');
  }

  focusPostOffice() {
    this.focusDistrict('post-office');
  }

  dispatchTelegramCourier(summary?: string) {
    if (this.deferredPropsQueue.includes(this.libraryAndPostProp)) {
      this.pendingTelegramSummary = summary ?? null;
      return;
    }
    this.libraryAndPostProp?.dispatchDelivery(summary);
  }

  triggerFireDrill(enable?: boolean) {
    this.fireEmergencyProp.triggerDrill(enable);
    this.focusDistrict('office');
  }

  focusCentralPark() {
    this.focusDistrict('central-park');
  }

  focusNightMarket() {
    this.focusDistrict('night-market');
  }

  focusArtisanQuarter() {
    this.focusDistrict('toolworks');
  }

  focusToolShed() {
    this.flyTo(new THREE.Vector3(5.6, 7.6, -4.8), new THREE.Vector3(5.6, 1.2, 4.5));
  }

  focusRiversideBots() {
    this.focusDistrict('riverside-bots');
  }

  focusFarmlands() {
    this.focusDistrict('farmlands');
  }

  focusTechCoffeeLab() {
    this.focusDistrict('coffee-lab');
  }

  focusZenGarden() {
    this.focusDistrict('zen-garden');
  }

  focusObservatory() {
    this.focusDistrict('observatory');
  }

  focusCyberGym() {
    this.focusDistrict('neon-dojo');
  }

  focusMusicPlaza() {
    this.focusDistrict('neon-stage');
  }

  focusRiverPier() {
    this.focusDistrict('river-pier');
  }

  setMovieMode(enabled: boolean) {
    const changed = this.movieModeEnabled !== enabled;
    this.movieModeEnabled = enabled;
    this.movieShotElapsed = 0;
    this.movieCutProgress = 1;
    if (!enabled) {
      this.movieActiveScene = null;
      this.movieActiveAgentId = null;
      if (changed) {
        this.callbacks.onMovieShotChange?.(null);
        this.callbacks.onMovieModeChange?.(false);
      }
      return;
    }
    this.camTransition = null;
    this.setFollowing(null);
    this.setFollowingResident(null);
    this.movieRecentKeys = [];
    if (changed) {
      this.callbacks.onMovieModeChange?.(true);
    }
    this.advanceMovieShot(true);
    if (this.prefersReducedMotion) {
      this.movieCutProgress = 1;
      this.computeMovieCameraPose(this.movieGoalPos, this.movieGoalTarget);
      this.camera.position.copy(this.movieGoalPos);
      this.controls.target.copy(this.movieGoalTarget);
    }
  }

  private advanceMovieShot(preferScenic = false) {
    this.movieCutFromPos.copy(this.camera.position);
    this.movieCutFromTarget.copy(this.controls.target);
    this.movieCutProgress = 0;
    this.movieShotElapsed = 0;

    // Measure real live activity near every district so empty/all-asleep zones are skipped
    const hasPackets = this.packetTrails.hasActivePackets;
    const isDark = this.currentPhase === 'dusk' || this.currentPhase === 'night';
    const resCrowd = this.residentsProp.getCrowdPositions();
    const candidates: SoulMovieCandidate[] = MOVIE_SCENES.map((s) => {
      let activity = 0;
      const zoneRadiusSq = 28 * 28;
      if (s.kind === 'overview') {
        activity = hasPackets ? 1.5 : 0.4;
      } else {
        for (const ag of this.snapshot.agents) {
          if (ag.status === 'sleeping' || ag.status === 'offline') continue;
          const actor = this.actors.get(ag.id);
          if (!actor) continue;
          const dx = actor.currentPosition.x - s.target[0];
          const dz = actor.currentPosition.z - s.target[2];
          if (dx * dx + dz * dz <= zoneRadiusSq) {
            activity += ag.status === 'working' ? 3 : actor.isCommuting || actor.isMoving ? 2 : 1;
          }
        }
        if (s.id === 'office' || s.id === 'post-office') {
          if (hasPackets) activity += 2.5;
        }
        if (s.id === 'office' && this.fireEmergencyProp.isActive) {
          activity += 6.0;
        }
        if (s.id === 'homevale') {
          let residentsNear = 0;
          for (const rp of resCrowd) {
            const dx = rp.x - s.target[0];
            const dz = rp.z - s.target[2];
            if (dx * dx + dz * dz <= zoneRadiusSq) residentsNear++;
          }
          if (residentsNear > 0 && this.currentPhase !== 'night') {
            activity += Math.min(3, residentsNear * 0.8);
          }
        }
        // Evening entertainment venues only count as active during dusk/night (or when agents visit)
        if ((s.id === 'neon-stage' || s.id === 'night-market') && isDark) {
          activity += 1.5;
        }
      }
      return {
        key: `district:${s.id}`,
        kind: s.kind,
        x: s.target[0],
        z: s.target[2],
        baseWeight: s.kind === 'overview' ? 0.85 : 1.0,
        liveActivity: activity,
      };
    });

    if (!preferScenic) {
      for (const ag of this.snapshot.agents) {
        const actor = this.actors.get(ag.id);
        if (!actor) continue;
        const isWorking = ag.status === 'working';
        const isCommuting = actor.isCommuting;
        if (!isWorking && !isCommuting) continue;
        candidates.push({
          key: `agent:${ag.id}`,
          kind: 'agent',
          x: actor.currentPosition.x,
          z: actor.currentPosition.z,
          baseWeight: isWorking ? (hasPackets ? 2.4 : 1.8) : 1.25,
          liveActivity: isWorking ? (hasPackets ? 4 : 3) : 2,
        });
      }
    }

    const picked = pickSoulDirectedShot(
      candidates,
      { x: this.controls.target.x, z: this.controls.target.z },
      this.movieRecentKeys,
      this.currentPhase,
    );

    // Randomize camera personality slightly so returning later never feels canned
    this.movieOrbitDir = Math.random() < 0.5 ? 1 : -1;
    this.movieRadiusScale = 0.88 + Math.random() * 0.24;
    this.movieHeightOffset = (Math.random() - 0.5) * 2.2;

    if (picked?.kind === 'agent') {
      const agentId = picked.key.slice(6);
      const ag = this.snapshot.agents.find((a) => a.id === agentId);
      const actorPos = this.actors.get(agentId)?.currentPosition;
      this.movieActiveAgentId = agentId;
      this.movieActiveScene = null;
      this.movieShotDuration = MOVIE_AGENT_DURATION * (0.85 + Math.random() * 0.35);
      // Start orbit facing from our current direction to avoid spinning 180° around the agent
      this.movieAgentAngleStart = actorPos
        ? Math.atan2(this.camera.position.x - actorPos.x, this.camera.position.z - actorPos.z)
        : 0.4;
      const roleLabel = ag?.status === 'working' ? 'Soul Director · Live' : 'Soul Director · En Route';
      this.callbacks.onMovieShotChange?.({
        title: ag?.name || agentId,
        subtitle: roleLabel,
        kind: 'agent',
      });
    } else {
      const sceneId = picked ? picked.key.slice(9) : 'overview';
      const scene = MOVIE_SCENES.find((s) => s.id === sceneId) ?? MOVIE_SCENES[0];
      this.movieActiveScene = scene;
      this.movieActiveAgentId = null;
      this.movieShotDuration = MOVIE_SHOT_DURATION * (0.8 + Math.random() * 0.35);
      this.callbacks.onMovieShotChange?.({
        title: scene.title,
        subtitle: scene.subtitle,
        kind: scene.kind,
      });
    }

    if (picked) {
      this.movieRecentKeys.push(picked.key);
      if (this.movieRecentKeys.length > 8) {
        this.movieRecentKeys.shift();
      }
    }

    // Distance-scaled duration + subtle aerial arc so every transition glides smoothly over rooftops
    this.computeMovieCameraPose(this.movieGoalPos, this.movieGoalTarget);
    const dist = this.movieCutFromPos.distanceTo(this.movieGoalPos);
    this.movieCutDuration = Math.max(
      MOVIE_CUT_MIN_SEC,
      Math.min(MOVIE_CUT_MAX_SEC, dist / MOVIE_CUT_SPEED),
    );
    this.movieCutArcHeight = Math.max(0, Math.min(14.0, dist * 0.14));
  }

  private computeMovieCameraPose(outPos: THREE.Vector3, outTarget: THREE.Vector3) {
    const rawT = Math.min(1, this.movieShotElapsed / Math.max(this.movieShotDuration, 0.1));
    // Quintic smootherstep for buttery zero-jerk acceleration/deceleration
    const t = rawT * rawT * rawT * (rawT * (rawT * 6 - 15) + 10);

    if (this.movieActiveAgentId) {
      const actor = this.actors.get(this.movieActiveAgentId);
      if (actor) {
        const p = actor.currentPosition;
        outTarget.set(
          Math.max(WORLD_MIN_X, Math.min(WORLD_MAX_X, p.x)),
          Math.max(0.8, Math.min(12.0, p.y + 1.0)),
          Math.max(WORLD_MIN_Z, Math.min(WORLD_MAX_Z, p.z)),
        );
        const angle = this.movieAgentAngleStart + t * 0.8 * this.movieOrbitDir;
        const radius = (10.5 + Math.sin(t * Math.PI) * 1.4) * this.movieRadiusScale;
        const height = Math.max(3.6, 5.8 + Math.cos(t * Math.PI) * 0.7 + this.movieHeightOffset * 0.4);
        outPos.set(
          outTarget.x + Math.sin(angle) * radius,
          outTarget.y + height,
          outTarget.z + Math.cos(angle) * radius,
        );
        return;
      }
      // Agent disappeared mid-shot; advance cleanly next tick
      this.movieShotElapsed = this.movieShotDuration;
    }

    const sc = this.movieActiveScene ?? MOVIE_SCENES[0];
    outTarget.set(sc.target[0], sc.target[1], sc.target[2]);
    const angle = sc.startAngle + t * sc.sweepAngle * this.movieOrbitDir;
    const radius = sc.radius * this.movieRadiusScale * (1.0 - 0.06 * Math.sin(t * Math.PI));
    const height = Math.max(3.8, sc.height + sc.heightDrift * t + this.movieHeightOffset);
    outPos.set(
      outTarget.x + Math.sin(angle) * radius,
      height,
      outTarget.z + Math.cos(angle) * radius,
    );
  }

  focusMaster() {
    if (this.actors.has('master')) {
      this.followAgent('master');
      return;
    }
    const masterHome = this.homes.get('master');
    if (masterHome) {
      const p = masterHome.group.position;
      this.flyTo(new THREE.Vector3(p.x + 5.5, 6.2, p.z + 7.5), new THREE.Vector3(p.x, 1.4, p.z));
    } else {
      this.resetCamera();
    }
  }

  private applyEnvironment(
    phase: TimeOfDayPhase,
    hour: number,
    precomputedEnv?: ReturnType<typeof resolveTimeOfDay>,
  ) {
    const phaseChanged = phase !== this.currentPhase;
    this.currentPhase = phase;
    this.currentHour = hour;
    const envMeta =
      precomputedEnv ??
      resolveTimeOfDay(this.snapshot.skyMode, new Date(), {
        dramaticSeasons: this.snapshot.dramaticSeasons,
      });
    const p = resolveBlendedEnvironment(
      hour,
      envMeta.season,
      envMeta.sunriseHour,
      envMeta.sunsetHour,
    );
    const activeWeather = this.weatherProp.getActiveWeather();
    const isOvercast = activeWeather !== 'clear';
    const fogDensity = activeWeather === 'rain' ? 0.0072 : activeWeather === 'snow' ? 0.0068 : 0.0044;
    const sunWeatherScale = activeWeather === 'rain' ? 0.62 : activeWeather === 'snow' ? 0.72 : 1.0;

    if (this.scene.background instanceof THREE.Color) {
      this.scene.background.setHex(p.sky);
    } else {
      this.scene.background = new THREE.Color(p.sky);
    }
    if (this.scene.fog instanceof THREE.FogExp2) {
      this.scene.fog.color.setHex(p.fog);
      if (isOvercast) {
        this.scene.fog.color.lerp(new THREE.Color(p.isDarkSky ? 0x1e293b : 0x94a3b8), 0.35);
      }
      this.scene.fog.density = fogDensity;
    } else if (this.scene.fog instanceof THREE.Fog) {
      this.scene.fog.color.setHex(p.fog);
    }
    this.renderer.toneMappingExposure = p.isDarkSky ? 0.94 : 0.96;
    if (phaseChanged) {
      this.rebuildSkyEnvironment(phase);
    }
    if (this.envRT) {
      this.scene.environmentIntensity =
        phase === 'day' ? 0.62 : phase === 'night' ? 0.28 : 0.44;
    }
    const bloomWeight = Math.min(1, Math.max(0, p.lampHaloOpacity / 0.74));
    if (this.quality !== 'low' && bloomWeight > 0.05 && !this.composer) {
      this.ensureComposer(0.32 * bloomWeight);
    }
    if (this.bloomPass) {
      this.bloomPass.enabled = this.quality !== 'low' && bloomWeight > 0.05;
      this.bloomPass.strength = 0.32 * bloomWeight;
    }
    for (const pl of this.nightPlazaLights) {
      pl.intensity = Math.max(0, p.lampHaloOpacity) * 2.0;
    }
    this.hemiLight.color.setHex(p.hemiSky);
    this.hemiLight.groundColor.setHex(p.hemiGround);
    this.hemiLight.intensity = p.hemiIntensity * (isOvercast ? 0.92 : 1.0);
    this.sunLight.color.setHex(p.sunColor);
    this.sunLight.intensity = p.sunIntensity * sunWeatherScale;
    this.sunOffsetVec.copy(sunPositionForHour(hour, envMeta.sunriseHour, envMeta.sunsetHour));
    this.updateShadowFrustum();

    if (phaseChanged) {
      this.terrain.setEnvironment(phase);
      this.office.setEnvironment(phase);
      this.workshop?.setEnvironment(phase);
      this.audio.setPhase(phase);
    }
    this.propRegistry.notifyEnvironment(phase, hour, Boolean(this.snapshot.dramaticSeasons));

    if (!phaseChanged) {
      if (this.rafId === null) this.renderSingleFrame();
      return;
    }

    // Refresh home windows & actor nameplates/meal badges for the new sky phase
    const plateTheme = p.isDarkSky ? 'dark' : 'light';
    const activeIds = new Set<string>();
    for (const pkt of Object.values(this.snapshot.activePackets)) {
      activeIds.add(pkt.from);
      activeIds.add(pkt.to);
    }
    for (const agent of this.snapshot.agents) {
      const awake =
        agent.status === 'online' ||
        agent.status === 'working' ||
        agent.status === 'input_required';
      this.homes.get(agent.id)?.setAwake(awake, phase);
      this.actors.get(agent.id)?.syncState({
        status: agent.status,
        isPacketActive: activeIds.has(agent.id),
        hasHitl: this.snapshot.pendingAgentIds.has(agent.id),
        label: agent.name,
        theme: plateTheme,
        phase,
        soul: agent.soul,
        soulIntent: this.snapshot.soulIntents?.[agent.id],
      });
    }
    this.renderSingleFrame();
  }

  private captureStorySnapshot(): PersistedVillageStory {
    const agents: Record<string, AgentStorySnapshot> = { ...this.persistedAgentCache };
    for (const [id, actor] of this.actors.entries()) {
      agents[id] = actor.serialize();
    }
    this.persistedAgentCache = agents;
    return {
      vehicles: this.vehicleManager.serialize(),
      agents,
    };
  }

  private persistStoryNow() {
    const serialized = JSON.stringify(this.captureStorySnapshot());
    if (serialized === this.lastPersistedStoryJson) return;
    this.lastPersistedStoryJson = serialized;
    try {
      localStorage.setItem(STORY_STORAGE_KEY, serialized);
    } catch {
      // Ignore storage quota/privacy errors
    }
  }

  private rebuildRoster(snap: VillageWorldSnapshot) {
    // Preserve live actor positions & activities before rebuilding topology
    if (this.actors.size > 0) {
      this.captureStorySnapshot();
    }

    for (const h of this.homes.values()) {
      this.homesRoot.remove(h.group);
      h.dispose();
    }
    this.homes.clear();

    for (const a of this.actors.values()) {
      this.actorsRoot.remove(a.mesh.group);
      a.dispose();
    }
    this.actors.clear();
    this.seatByAgent.clear();
    this.venueSpotByAgent.clear();

    if (this.workshop) {
      this.homesRoot.remove(this.workshop.group);
      this.workshop.dispose();
      this.workshop = null;
    }

    const { agentSlots, workshopSlot, halfWidthX } = computeVillageLayout(
      snap.agents,
      snap.helpers,
    );
    // Register dynamic home obstacles so agents & residents never walk through Bot Cottages, Minion Pods, or Scout Houses
    const homeBoxes: WorldObstacleBox[] = [];
    for (const slot of agentSlots.values()) {
      if (slot.kind === 'master' || slot.id === 'soul-agent') continue; // Already in static SOLID_BUILDING_OBSTACLES
      const halfW = slot.kind === 'minion' ? 0.92 : 1.08;
      const halfD = slot.kind === 'minion' ? 0.92 : 0.96;
      homeBoxes.push({
        id: `home:${slot.id}`,
        minX: slot.homePos.x - halfW,
        maxX: slot.homePos.x + halfW,
        minZ: slot.homePos.z - halfD,
        maxZ: slot.homePos.z + halfD,
      });
    }
    setDynamicHomeObstacles(homeBoxes);
    this.vehicleManager.pruneUnknownOwners(new Set(snap.agents.map((a) => a.id)));
    const allSlots: BuildingSlot[] = [workshopSlot];
    const plateTheme = ENVIRONMENT_PALETTES[this.currentPhase].isDarkSky ? 'dark' : 'light';

    for (const agent of snap.agents) {
      const slot = agentSlots.get(agent.id);
      if (!slot) continue;
      allSlots.push(slot);

      const home = createAgentHome(slot, agent.name, this.currentPhase, agent.soul?.home_style);
      this.homes.set(agent.id, home);
      this.homesRoot.add(home.group);

      const actor = new AgentActor(
        slot,
        agent.name,
        plateTheme,
        this.vehicleManager,
        this.seatRegistry,
      );
      const saved = this.persistedAgentCache[agent.id];
      if (saved) {
        actor.hydrate(saved);
      }
      this.actors.set(agent.id, actor);
      this.actorsRoot.add(actor.mesh.group);
    }

    this.workshop = createToolShedWorkshop(workshopSlot, this.currentPhase);
    this.homesRoot.add(this.workshop.group);
    applyShadowFlags(this.homesRoot, true, true);
    applyShadowFlags(this.actorsRoot, true, false);

    this.terrain.updateLayout(allSlots, halfWidthX);
  }

  private onOrbitStart = () => {
    this.camTransition = null;
    if (this.movieModeEnabled) {
      this.setMovieMode(false);
    }
    // Keep followingAgentId active so user can freely rotate/zoom around Master (or any followed villager)!
  };

  private onOrbitChange = () => {
    this.lastOrbitTs = performance.now();
  };

  private onVisibilityChange = () => {
    if (document.hidden) {
      this.persistStoryNow();
    }
    this.evaluateLoopState();
  };

  private onBeforeUnload = () => {
    this.persistStoryNow();
  };

  private onContextLost = (ev: Event) => {
    ev.preventDefault();
    this.contextLost = true;
    this.callbacks.onContextLostChange?.(true);
    this.evaluateLoopState();
  };

  private onContextRestored = () => {
    this.contextLost = false;
    this.callbacks.onContextLostChange?.(false);
    // Rebuild GPU render targets invalidated by WebGL context loss
    this.envPhase = null;
    this.rebuildSkyEnvironment(this.currentPhase);
    if (this.composer) {
      try {
        const w = Math.max(this.container.clientWidth, 1);
        const h = Math.max(this.container.clientHeight, 1);
        const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
        this.renderer.setPixelRatio(dpr);
        this.composer.setPixelRatio(dpr);
        this.composer.setSize(w, h);
        this.bloomPass?.resolution.set(Math.max(1, Math.floor(w / 4)), Math.max(1, Math.floor(h / 4)));
      } catch {
        this.composer = null;
        this.bloomPass = null;
      }
    }
    this.evaluateLoopState();
    this.renderSingleFrame();
  };

  private scheduleNextDeferredProp() {
    if (this.disposed || this.deferredPropsQueue.length === 0) return;
    this.deferredMountRaf = requestAnimationFrame(() => {
      this.deferredMountRaf = null;
      if (this.disposed) return;
      const next = this.deferredPropsQueue.shift();
      if (!next) return;
      this.propRegistry.register(next);
      next.onEnvironment?.(
        this.currentPhase,
        this.currentHour,
        Boolean(this.snapshot.dramaticSeasons),
      );
      next.onSnapshot?.(this.snapshot);
      applyShadowFlags(this.propsRoot, true, true, true);
      this.syncDynamicPropObstacles();
      this.refreshPickablePropTargets();

      // Replay any early-frame actions invoked before the prop mounted
      if (next === this.residentsProp && this.pendingFollowResidentId) {
        const rid = this.pendingFollowResidentId;
        this.pendingFollowResidentId = null;
        this.followResident(rid);
      }
      if (next === this.libraryAndPostProp && this.pendingTelegramSummary !== undefined) {
        const summary = this.pendingTelegramSummary;
        this.pendingTelegramSummary = undefined;
        this.libraryAndPostProp.dispatchDelivery(summary ?? undefined);
      }

      this.deferredPropsLoaded++;
      this.callbacks.onDistrictsLoadProgress?.(
        this.deferredPropsLoaded,
        this.deferredPropsTotal,
      );
      this.scheduleNextDeferredProp();
    });
  }

  private getDprCap(): number {
    if (this.quality === 'low') return 1.0;
    if (this.quality === 'high') return 2.0;
    return 1.5;
  }

  setQuality(quality: GraphicsQuality) {
    this.quality = quality;
    const dpr = Math.min(window.devicePixelRatio || 1, this.getDprCap());
    const w = Math.max(this.container.clientWidth, 1);
    const h = Math.max(this.container.clientHeight, 1);
    this.renderer.setPixelRatio(dpr);
    this.renderer.setSize(w, h);
    this.composer?.setPixelRatio(dpr);
    this.composer?.setSize(w, h);
    this.bloomPass?.resolution.set(Math.max(1, Math.floor(w / 4)), Math.max(1, Math.floor(h / 4)));

    const shadowEnabled = quality !== 'low';
    const shadowSize = quality === 'high' ? 2048 : 1024;
    this.renderer.shadowMap.enabled = shadowEnabled;
    if (shadowEnabled && this.sunLight.shadow.mapSize.x !== shadowSize) {
      this.sunLight.shadow.mapSize.set(shadowSize, shadowSize);
      this.sunLight.shadow.map?.dispose();
      this.sunLight.shadow.map = null;
    }
    this.sunLight.castShadow = shadowEnabled;

    if (this.bloomPass) {
      const darkSky = this.currentPhase === 'dusk' || this.currentPhase === 'night';
      this.bloomPass.enabled = shadowEnabled && darkSky;
    }
    this.renderSingleFrame();
  }

  private evaluateLoopState() {
    if (this.disposed) return;
    const shouldRun = !this.paused && !this.contextLost && !document.hidden && this.inViewport;
    if (shouldRun && this.rafId === null) {
      this.lastFrameTs = performance.now();
      this.rafId = requestAnimationFrame(this.tick);
    } else if (!shouldRun && this.rafId !== null) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
  }

  private isHighActivity(now: number): boolean {
    if (this.movieModeEnabled) return true;
    if (this.camTransition !== null) return true;
    if (this.followingAgentId !== null || this.followingResidentId !== null) return true;
    if (this.pressedKeys.size > 0) return true;
    if (now - this.lastOrbitTs < 700) return true;
    if (this.packetTrails.hasActivePackets) return true;
    if (this.fireEmergencyProp.isActive) return true;
    if (this.snapshot.lastHelperSpark) return true;
    for (const actor of this.actors.values()) {
      if (actor.isCommuting || (actor.mesh.group.visible && actor.isMoving)) return true;
    }
    return false;
  }

  private tick = (now: number) => {
    if (this.disposed) return;
    this.rafId = requestAnimationFrame(this.tick);

    const highActivity = this.isHighActivity(now);
    const minFrameMs = highActivity ? (this.prefersReducedMotion ? 33 : 0) : this.prefersReducedMotion ? 66 : 40;
    const rawDtMs = now - this.lastFrameTs;
    if (rawDtMs < minFrameMs) return;

    this.lastFrameTs = now;
    const dt = Math.min(Math.max(rawDtMs / 1000, 0), 0.1);
    this.elapsed += dt;

    if (this.movieModeEnabled) {
      if (this.prefersReducedMotion) {
        // Static cut mode under reduced motion — still cycles shots without dizzying camera motion
        this.movieCutProgress = 1;
        this.movieShotElapsed += dt;
        if (this.movieShotElapsed >= this.movieShotDuration) {
          this.advanceMovieShot();
          this.computeMovieCameraPose(this.movieGoalPos, this.movieGoalTarget);
          this.camera.position.copy(this.movieGoalPos);
          this.controls.target.copy(this.movieGoalTarget);
        }
      } else {
        if (this.movieCutProgress < 1) {
          this.movieCutProgress = Math.min(1, this.movieCutProgress + dt / Math.max(this.movieCutDuration, 0.1));
          // Advance shot orbit slowly while flying in so the camera arrives smoothly into motion
          this.movieShotElapsed += dt * 0.25;
        } else {
          this.movieShotElapsed += dt;
        }
        if (this.movieShotElapsed >= this.movieShotDuration) {
          this.advanceMovieShot();
        }
      }
    }

    let workingCount = 0;
    for (const a of this.snapshot.agents) {
      if (a.status === 'working') workingCount++;
    }
    const nowMs = Date.now();
    const dramatic = Boolean(this.snapshot.dramaticSeasons);
    if (
      this.snapshot.weatherMode !== this.lastWeatherMode ||
      dramatic !== this.lastWeatherDramatic ||
      nowMs - this.lastWeatherCheckMs >= 1000
    ) {
      this.lastWeatherMode = this.snapshot.weatherMode;
      this.lastWeatherDramatic = dramatic;
      this.lastWeatherCheckMs = nowMs;
      this.cachedWeather = resolveActiveWeather(this.snapshot.weatherMode, new Date(nowMs), dramatic);
    }
    const isRaining = this.cachedWeather === 'rain';

    for (const home of this.homes.values()) {
      home.update(this.elapsed);
    }

    let anyPlayingAtPlayground = false;
    this.dustSpawnCooldown = Math.max(0, this.dustSpawnCooldown - dt);
    const visibleLabeledActors = this.visibleLabeledActorsBuf;
    visibleLabeledActors.length = 0;
    for (const actor of this.actors.values()) {
      actor.setRaining(isRaining);
      actor.update(dt, this.elapsed);
      if (actor.mesh.group.visible) {
        const isPinned =
          actor.id === this.followingAgentId ||
          actor.id === this.lastHoveredHit?.id ||
          this.snapshot.pendingAgentIds.has(actor.id);
        const isActive =
          actor.currentMode === 'working_office' ||
          actor.currentMode === 'commuting_to_office';
        let alpha = 1;
        if (!isPinned) {
          const camDist = this.camera.position.distanceTo(actor.currentPosition);
          const near = isActive ? 42 : 20;
          const far = isActive ? 72 : 34;
          alpha = camDist <= near ? 1 : camDist >= far ? 0 : 1 - (camDist - near) / (far - near);
        }
        actor.mesh.setNameplateOpacity(alpha);
        if (alpha > 0.1) visibleLabeledActors.push(actor);
      }
      if (actor.isPlayingAtPlayground) anyPlayingAtPlayground = true;
      if (actor.isVisitingOwnerHouse) {
        this.residentsProp.notifyOwnerHouseVisitor(actor.id);
      }
      if (
        this.dustSpawnCooldown <= 0 &&
        actor.mesh.group.visible &&
        actor.isMoving &&
        (actor.isCommuting || actor.currentRidingVehicleId !== null)
      ) {
        this.spawnDustPuff(actor.currentPosition);
        this.dustSpawnCooldown = 0.085;
      }
    }
    // Smoothly stagger vertical nameplate offset when visible agents are close together
    for (let i = 0; i < visibleLabeledActors.length; i++) {
      const a = visibleLabeledActors[i];
      let stackTier = 0;
      for (let j = 0; j < i; j++) {
        const b = visibleLabeledActors[j];
        const dx = a.currentPosition.x - b.currentPosition.x;
        const dz = a.currentPosition.z - b.currentPosition.z;
        const dy = Math.abs(a.currentPosition.y - b.currentPosition.y);
        if (dy < 1.2 && dx * dx + dz * dz < 5.76) {
          stackTier++;
        }
      }
      a.mesh.setNameplateOffsetY(stackTier * 0.56);
    }
    this.updateDustPuffs(dt);
    // Unified crowd separation: agents, human residents, and ambient townspeople/NPCs all avoid each other
    const extraCrowd = this.extraCrowdBuf;
    extraCrowd.length = 0;
    const resCrowd = this.residentsProp.getCrowdPositions();
    for (let i = 0; i < resCrowd.length; i++) extraCrowd.push(resCrowd[i]);
    const townCrowd = this.communityProp.getTownspeoplePositions();
    for (let i = 0; i < townCrowd.length; i++) extraCrowd.push(townCrowd[i]);
    const zooCrowd = this.zooAndRiverProp.getCrowdPositions();
    for (let i = 0; i < zooCrowd.length; i++) extraCrowd.push(zooCrowd[i]);
    for (const actor of this.actors.values()) {
      actor.applySeparation(this.actors.values(), dt, extraCrowd);
      const home = this.homes.get(actor.id);
      if (home) {
        home.setAwake(!actor.isActuallySleepingInside, this.currentPhase);
      }
    }
    const fullCrowd = this.fullCrowdBuf;
    fullCrowd.length = 0;
    for (let i = 0; i < extraCrowd.length; i++) fullCrowd.push(extraCrowd[i]);
    let poolIdx = 0;
    for (const actor of this.actors.values()) {
      if (!actor.mesh.group.visible) continue;
      const ap = actor.currentPosition;
      let entry = this.actorCrowdPool[poolIdx];
      if (!entry) {
        entry = { id: actor.id, x: ap.x, y: ap.y, z: ap.z };
        this.actorCrowdPool[poolIdx] = entry;
      } else {
        entry.id = actor.id;
        entry.x = ap.x;
        entry.y = ap.y;
        entry.z = ap.z;
      }
      poolIdx++;
      fullCrowd.push(entry);
    }
    this.residentsProp.applySeparation(fullCrowd, dt);
    this.communityProp.applyTownspeopleSeparation(fullCrowd, dt);
    this.communityProp.setPlaygroundOccupied(anyPlayingAtPlayground);
    this.workshop?.update(dt, this.elapsed);

    if (this.hoverRing.visible) {
      const pulse = this.hoverRingBaseScale * (1 + Math.sin(this.elapsed * 5.0) * 0.06);
      this.hoverRing.scale.set(pulse, pulse, 1);
    }

    if (now - this.lastRebalanceTs > 5000) {
      this.lastRebalanceTs = now;
      this.vehicleManager.rebalanceIdleVehicles(5.0);
    }

    this.packetTrails.update(this.elapsed, this.snapshot.activePackets, this.resolvePacketTarget);

    const liftRiders = this.liftRidersBuf;
    liftRiders.length = 0;
    let minionGateOpen = false;
    let botGateOpen = false;
    let scoutGateOpen = false;
    for (const actor of this.actors.values()) {
      if (!actor.mesh.group.visible) continue;
      const p = actor.currentPosition;
      if (
        Math.hypot(p.x - OFFICE_ELEVATOR_POS.x, p.z - OFFICE_ELEVATOR_POS.z) < 0.6 &&
        p.y >= 0.24
      ) {
        liftRiders.push(actor);
      }
      if (!minionGateOpen && Math.hypot(p.x - MINION_GATE_X, p.z - 23.2) < 2.8) {
        minionGateOpen = true;
      }
      if (!botGateOpen && Math.hypot(p.x - BOT_GATE_X, p.z - 21.5) < 2.8) {
        botGateOpen = true;
      }
      if (!scoutGateOpen && Math.hypot(p.x - SCOUT_GATE_X, p.z - 7.2) < 2.8) {
        scoutGateOpen = true;
      }
    }
    let activeLiftY: number | null = null;
    if (liftRiders.length > 0) {
      const lead = liftRiders.find((r) => r.isMoving) ?? liftRiders[0];
      activeLiftY = lead.currentPosition.y;
    }
    this.communityProp.setSecurityGateOpen(minionGateOpen, botGateOpen, scoutGateOpen);

    this.office.update(
      dt,
      this.elapsed,
      workingCount,
      this.packetTrails.hasActivePackets,
      activeLiftY,
    );
    this.weatherProp.setFocusCenter(
      this.controls.target.x,
      this.controls.target.z,
      this.camera.position.distanceTo(this.controls.target),
    );
    this.propRegistry.update(dt, this.elapsed, this.snapshot);

    // Update camera AFTER actors, separation, and props so pinned follow stays phase-locked to rendered positions
    if (this.movieModeEnabled && !this.prefersReducedMotion) {
      this.computeMovieCameraPose(this.movieGoalPos, this.movieGoalTarget);
      if (this.movieCutProgress < 1) {
        const p = this.movieCutProgress;
        // Quintic smootherstep + gentle aerial arc so long hops glide above rooftops
        const ease = p * p * p * (p * (p * 6 - 15) + 10);
        this.camera.position.lerpVectors(this.movieCutFromPos, this.movieGoalPos, ease);
        this.camera.position.y += Math.sin(ease * Math.PI) * this.movieCutArcHeight;
        this.controls.target.lerpVectors(this.movieCutFromTarget, this.movieGoalTarget, ease);
      } else {
        // Gentle exponential damping keeps live agent turns velvety with zero jitter
        const alpha = 1 - Math.exp(-dt * 4.5);
        this.camera.position.lerp(this.movieGoalPos, alpha);
        this.controls.target.lerp(this.movieGoalTarget, alpha);
      }
    } else if (this.camTransition) {
      this.camTransition.progress = Math.min(
        1,
        this.camTransition.progress + dt / this.camTransition.duration,
      );
      const t = 1 - Math.pow(1 - this.camTransition.progress, 3);
      this.camera.position.lerpVectors(
        this.camTransition.startPos,
        this.camTransition.endPos,
        t,
      );
      this.controls.target.lerpVectors(
        this.camTransition.startTarget,
        this.camTransition.endTarget,
        t,
      );
      if (this.camTransition.progress >= 1) {
        this.camTransition = null;
      }
    } else if (this.followingAgentId) {
      const targetActor = this.actors.get(this.followingAgentId);
      if (targetActor) {
        const p = targetActor.currentPosition;
        // Clamp follow target to the exact same world bounds BEFORE delta so camera never runs away on Floor 3!
        this.followTargetVec.set(
          Math.max(WORLD_MIN_X, Math.min(WORLD_MAX_X, p.x)),
          Math.max(0.2, Math.min(12.0, p.y + 0.9)),
          Math.max(WORLD_MIN_Z, Math.min(WORLD_MAX_Z, p.z)),
        );
        const alpha = 1 - Math.exp(-dt * 10.0);
        // Translate both target & camera by the same delta so OrbitControls rotation/zoom around the agent stays 100% free!
        this.followDeltaVec.subVectors(this.followTargetVec, this.controls.target).multiplyScalar(alpha);
        this.controls.target.add(this.followDeltaVec);
        this.camera.position.add(this.followDeltaVec);
      } else {
        this.setFollowing(null);
      }
    } else if (this.followingResidentId) {
      const rp = this.residentsProp.getResidentPosition(this.followingResidentId);
      if (rp) {
        this.followTargetVec.set(
          Math.max(WORLD_MIN_X, Math.min(WORLD_MAX_X, rp.x)),
          Math.max(0.2, Math.min(12.0, rp.y + 0.9)),
          Math.max(WORLD_MIN_Z, Math.min(WORLD_MAX_Z, rp.z)),
        );
        const alpha = 1 - Math.exp(-dt * 10.0);
        this.followDeltaVec.subVectors(this.followTargetVec, this.controls.target).multiplyScalar(alpha);
        this.controls.target.add(this.followDeltaVec);
        this.camera.position.add(this.followDeltaVec);
      } else {
        this.setFollowingResident(null);
      }
    }

    if (this.pressedKeys.size > 0) {
      if (this.movieModeEnabled) {
        this.setMovieMode(false);
      }
      this.camTransition = null;
      this.setFollowing(null);
      this.setFollowingResident(null);
      this.camera.getWorldDirection(this.keyPanForward);
      this.keyPanForward.y = 0;
      if (this.keyPanForward.lengthSq() > 1e-4) this.keyPanForward.normalize();
      this.keyPanRight.crossVectors(this.keyPanForward, THREE.Object3D.DEFAULT_UP).normalize();
      this.keyPanDelta.set(0, 0, 0);
      const panDist = dt * 16.0;
      if (this.pressedKeys.has('w') || this.pressedKeys.has('arrowup')) {
        this.keyPanDelta.addScaledVector(this.keyPanForward, panDist);
      }
      if (this.pressedKeys.has('s') || this.pressedKeys.has('arrowdown')) {
        this.keyPanDelta.addScaledVector(this.keyPanForward, -panDist);
      }
      if (this.pressedKeys.has('d') || this.pressedKeys.has('arrowright')) {
        this.keyPanDelta.addScaledVector(this.keyPanRight, panDist);
      }
      if (this.pressedKeys.has('a') || this.pressedKeys.has('arrowleft')) {
        this.keyPanDelta.addScaledVector(this.keyPanRight, -panDist);
      }
      const prevTx = this.controls.target.x;
      const prevTz = this.controls.target.z;
      const nextTx = Math.max(WORLD_MIN_X, Math.min(WORLD_MAX_X, prevTx + this.keyPanDelta.x));
      const nextTz = Math.max(WORLD_MIN_Z, Math.min(WORLD_MAX_Z, prevTz + this.keyPanDelta.z));
      this.controls.target.set(nextTx, this.controls.target.y, nextTz);
      this.camera.position.x += nextTx - prevTx;
      this.camera.position.z += nextTz - prevTz;
      this.lastOrbitTs = now;
    }

    // Keep camera target cleanly inside expanded valley bounds & above ground
    this.controls.target.x = Math.max(WORLD_MIN_X, Math.min(WORLD_MAX_X, this.controls.target.x));
    this.controls.target.z = Math.max(WORLD_MIN_Z, Math.min(WORLD_MAX_Z, this.controls.target.z));
    this.controls.target.y = Math.max(0.2, Math.min(12.0, this.controls.target.y));

    this.controls.update();

    if (this.minimapVisible && now - this.lastMinimapTs > 250) {
      this.lastMinimapTs = now;
      this.emitMinimapState();
    }

    this.updateShadowFrustum();
    this.renderFrame();
  };

  /** Lazily initializes Half-Float HDR selective bloom only when dark-sky bloom is active. */
  private ensureComposer(initialStrength = 0) {
    if (this.composer) return;
    try {
      const width = Math.max(this.container.clientWidth, 320);
      const height = Math.max(this.container.clientHeight, 240);
      const rt = new THREE.WebGLRenderTarget(width, height, {
        type: THREE.HalfFloatType,
        samples: 0,
      });
      const composer = new EffectComposer(this.renderer, rt);
      composer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
      composer.setSize(width, height);
      composer.addPass(new RenderPass(this.scene, this.camera));
      const bloom = new UnrealBloomPass(
        new THREE.Vector2(Math.max(1, Math.floor(width / 4)), Math.max(1, Math.floor(height / 4))),
        initialStrength,
        0.42,
        1.08,
      );
      bloom.enabled = initialStrength > 0;
      composer.addPass(bloom);
      composer.addPass(new OutputPass());
      this.composer = composer;
      this.bloomPass = bloom;
    } catch {
      this.composer = null;
      this.bloomPass = null;
    }
  }

  /** Generates a lightweight sky-synced PMREM environment map for natural outdoor PBR reflections. */
  private rebuildSkyEnvironment(phase: TimeOfDayPhase) {
    if (this.envPhase === phase && this.envRT) return;
    try {
      const pmrem = new THREE.PMREMGenerator(this.renderer);
      const envScene = new THREE.Scene();
      const skyDomeGeo = new THREE.SphereGeometry(20, 16, 12);
      const skyDomeMat = new THREE.MeshBasicMaterial({
        map: getSkyGradientTexture(phase),
        side: THREE.BackSide,
      });
      envScene.add(new THREE.Mesh(skyDomeGeo, skyDomeMat));
      const p = ENVIRONMENT_PALETTES[phase];
      const groundGeo = new THREE.SphereGeometry(19.5, 12, 8, 0, Math.PI * 2, Math.PI * 0.5, Math.PI * 0.5);
      const groundMat = new THREE.MeshBasicMaterial({ color: p.hemiGround, side: THREE.BackSide });
      envScene.add(new THREE.Mesh(groundGeo, groundMat));

      const nextRT = pmrem.fromScene(envScene, 0.04);
      if (this.envRT) this.envRT.dispose();
      this.envRT = nextRT;
      this.envPhase = phase;
      this.scene.environment = nextRT.texture;
      this.scene.environmentIntensity =
        phase === 'day' ? 0.62 : phase === 'night' ? 0.28 : 0.44;
      skyDomeGeo.dispose();
      skyDomeMat.dispose();
      groundGeo.dispose();
      groundMat.dispose();
      pmrem.dispose();
    } catch {
      if (this.envRT) this.envRT.dispose();
      this.envRT = null;
      this.scene.environment = null;
    }
  }

  /** Anchors the shadow frustum to camera target with light-view-space texel snapping to eliminate shimmer. */
  private updateShadowFrustum() {
    const camDist = this.camera.position.distanceTo(this.controls.target);
    const nextExtent = Math.min(92, Math.max(46, Math.round(camDist * 0.85)));
    if (Math.abs(nextExtent - this.shadowHalfExtent) >= 6) {
      this.shadowHalfExtent = nextExtent;
      const sc = this.sunLight.shadow.camera;
      sc.left = -nextExtent;
      sc.right = nextExtent;
      sc.top = nextExtent;
      sc.bottom = -nextExtent;
      sc.updateProjectionMatrix();
    }
    const texelSize = (this.shadowHalfExtent * 2) / 2048;
    // Project camera target onto the light's orthonormal basis and snap in light-view space
    this.shadowDirVec.copy(this.sunOffsetVec).normalize();
    this.shadowRightVec.set(0, 1, 0).cross(this.shadowDirVec);
    if (this.shadowRightVec.lengthSq() < 1e-4) this.shadowRightVec.set(1, 0, 0);
    this.shadowRightVec.normalize();
    this.shadowUpVec.crossVectors(this.shadowDirVec, this.shadowRightVec).normalize();

    const tx = this.controls.target.x;
    const tz = this.controls.target.z;
    const u = tx * this.shadowRightVec.x + tz * this.shadowRightVec.z;
    const v = tx * this.shadowUpVec.x + tz * this.shadowUpVec.z;
    const su = Math.round(u / texelSize) * texelSize;
    const sv = Math.round(v / texelSize) * texelSize;
    const du = su - u;
    const dv = sv - v;
    const snapX = tx + this.shadowRightVec.x * du + this.shadowUpVec.x * dv;
    const snapZ = tz + this.shadowRightVec.z * du + this.shadowUpVec.z * dv;

    this.sunLight.target.position.set(snapX, 0, snapZ);
    this.sunLight.position.set(
      snapX + this.sunOffsetVec.x,
      this.sunOffsetVec.y,
      snapZ + this.sunOffsetVec.z,
    );
    this.sunLight.target.updateMatrixWorld();
  }

  private renderFrame() {
    if (this.scene.fog instanceof THREE.FogExp2 && this.cachedWeather === 'clear') {
      const dist = this.camera.position.distanceTo(this.controls.target);
      const t = Math.max(0, Math.min(1, (dist - 90) / 170));
      this.scene.fog.density = 0.0044 * (1 - t) + 0.0018 * t;
    }
    if (this.composer && this.bloomPass?.enabled) {
      this.composer.render();
    } else {
      this.renderer.render(this.scene, this.camera);
    }
  }

  private emitMinimapState() {
    if (!this.callbacks.onMinimapUpdate) return;
    const statusById = new Map(this.snapshot.agents.map((a) => [a.id, a]));
    const agents: MinimapState['agents'] = [];
    for (const [id, actor] of this.actors.entries()) {
      const meta = statusById.get(id);
      agents.push({
        id,
        name: meta?.name ?? id,
        x: actor.currentPosition.x,
        z: actor.currentPosition.z,
        status: meta?.status ?? 'online',
        kind: actor.slot.kind,
      });
    }
    const dx = this.controls.target.x - this.camera.position.x;
    const dz = this.controls.target.z - this.camera.position.z;
    this.callbacks.onMinimapUpdate({
      cameraTarget: { x: this.controls.target.x, z: this.controls.target.z },
      cameraYaw: Math.atan2(dx, -dz),
      agents,
    });
  }

  private renderSingleFrame() {
    if (this.disposed || this.contextLost) return;
    this.updateShadowFrustum();
    this.renderFrame();
  }

  private onResize = () => {
    if (this.disposed) return;
    const w = Math.max(this.container.clientWidth, 1);
    const h = Math.max(this.container.clientHeight, 1);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    const dpr = Math.min(window.devicePixelRatio || 1, this.getDprCap());
    this.renderer.setPixelRatio(dpr);
    this.renderer.setSize(w, h);
    this.composer?.setPixelRatio(dpr);
    this.composer?.setSize(w, h);
    this.bloomPass?.resolution.set(Math.max(1, Math.floor(w / 4)), Math.max(1, Math.floor(h / 4)));
    this.renderSingleFrame();
  };

  private updateHoverRing(hit: RaycastHit | null) {
    this.lastHoveredHit = hit;
    if (!hit) {
      this.hoverRing.visible = false;
      return;
    }
    if (hit.type === 'office') {
      this.hoverRing.position.set(OFFICE_CENTER.x, 0.16, OFFICE_CENTER.z);
      this.hoverRingBaseScale = 3.2;
      this.hoverRing.scale.set(3.2, 3.2, 1);
      this.hoverRing.visible = true;
      return;
    }
    if (hit.type === 'agent') {
      const actor = this.actors.get(hit.id);
      const home = this.homes.get(hit.id);
      if (actor && actor.mesh.group.visible) {
        this.hoverRing.position.set(
          actor.currentPosition.x,
          actor.currentPosition.y + 0.09,
          actor.currentPosition.z,
        );
        this.hoverRingBaseScale = 0.85;
        this.hoverRing.scale.set(0.85, 0.85, 1);
        this.hoverRing.visible = true;
      } else if (home) {
        this.hoverRing.position.set(home.group.position.x, 0.09, home.group.position.z);
        this.hoverRingBaseScale = 1.65;
        this.hoverRing.scale.set(1.65, 1.65, 1);
        this.hoverRing.visible = true;
      }
      return;
    }
    if (hit.type === 'resident') {
      const rp = this.residentsProp.getResidentPosition(hit.id);
      if (rp) {
        this.hoverRing.position.set(rp.x, rp.y + 0.09, rp.z);
        this.hoverRingBaseScale = 0.85;
        this.hoverRing.scale.set(0.85, 0.85, 1);
        this.hoverRing.visible = true;
      } else {
        this.hoverRing.visible = false;
      }
      return;
    }
    if (hit.type === 'helper' && this.workshop) {
      this.hoverRing.position.set(
        this.workshop.group.position.x,
        0.09,
        this.workshop.group.position.z,
      );
      this.hoverRingBaseScale = 2.1;
      this.hoverRing.scale.set(2.1, 2.1, 1);
      this.hoverRing.visible = true;
      return;
    }
    this.hoverRing.visible = false;
  }

  /** Extracts solid building AABBs directly from mounted prop meshes tagged with userData.hit so obstacles never drift. */
  private syncDynamicPropObstacles() {
    this.propsRoot.updateMatrixWorld(true);
    const box = new THREE.Box3();
    const byId = new Map<string, WorldObstacleBox>();
    const skipTypes = new Set(['agent', 'resident', 'helper', 'office']);
    const skipIds = new Set(['river-pier-shelter', 'zen-garden', 'station-archive-west', 'station-central-hub', 'station-homevale-east']);
    this.propsRoot.traverse((obj) => {
      if (!(obj instanceof THREE.Mesh)) return;
      const hit = obj.userData?.hit as RaycastHit | undefined;
      if (!hit || !hit.id || skipTypes.has(hit.type) || skipIds.has(hit.id)) return;
      box.setFromObject(obj);
      const sx = box.max.x - box.min.x;
      const sz = box.max.z - box.min.z;
      const sy = box.max.y - box.min.y;
      // Only solid ground-level building cores (ignore flat pads, floating signs & giant park lawns)
      if (box.min.y > 0.7 || sy < 1.2 || sx < 0.8 || sz < 0.8 || sx > 22 || sz > 16) return;
      const prev = byId.get(hit.id);
      if (!prev) {
        byId.set(hit.id, { id: hit.id, minX: box.min.x, maxX: box.max.x, minZ: box.min.z, maxZ: box.max.z });
      } else {
        prev.minX = Math.min(prev.minX, box.min.x);
        prev.maxX = Math.max(prev.maxX, box.max.x);
        prev.minZ = Math.min(prev.minZ, box.min.z);
        prev.maxZ = Math.max(prev.maxZ, box.max.z);
      }
    });
    setDynamicPropObstacles(Array.from(byId.values()));
  }

  private refreshPickablePropTargets() {
    const pickable: THREE.Object3D[] = [];
    const collect = (obj: THREE.Object3D) => {
      if (obj.userData?.hit) {
        pickable.push(obj);
        return;
      }
      for (const child of obj.children) {
        collect(child);
      }
    };
    collect(this.propsRoot);
    this.pickablePropTargets = pickable;
  }

  private pickAtEvent(ev: PointerEvent | MouseEvent, precomputedRect?: DOMRect): RaycastHit | null {
    const rect = precomputedRect ?? this.renderer.domElement.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return null;
    this.pointerNdc.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
    this.pointerNdc.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
    this.raycaster.setFromCamera(this.pointerNdc, this.camera);

    const targets: THREE.Object3D[] = [
      this.actorsRoot,
      this.homesRoot,
      this.office.group,
      ...this.pickablePropTargets,
    ];
    const hits = this.raycaster.intersectObjects(targets, true);
    let fallbackHit: RaycastHit | null = null;
    for (const h of hits) {
      // Skip invisible meshes (e.g. sleeping_inside / at_home_inside agents hidden inside homes)
      let visCheck: THREE.Object3D | null = h.object;
      let isVisible = true;
      while (visCheck) {
        if (!visCheck.visible) {
          isVisible = false;
          break;
        }
        visCheck = visCheck.parent;
      }
      if (!isVisible) continue;
      let obj: THREE.Object3D | null = h.object;
      while (obj) {
        if (obj.userData?.hit) {
          const hit = obj.userData.hit as RaycastHit;
          // Prioritize character clicks (agents & human residents) even when inside glass buildings
          if (hit.type === 'agent' || hit.type === 'resident') {
            return hit;
          }
          if (!fallbackHit) {
            if (hit.type === 'office') {
              const counts = [0, 0, 0, 0];
              for (const actor of this.actors.values()) {
                if (!actor.mesh.group.visible) continue;
                const p = actor.currentPosition;
                if (isInsideOffice(p)) {
                  const fl = Math.max(0, Math.min(3, Math.round((p.y - 0.28) / OFFICE_FLOOR_HEIGHT)));
                  counts[fl]++;
                }
              }
              fallbackHit = {
                ...hit,
                subtitle: `G:${counts[0]} Minions · 1F:${counts[1]} Bots · 2F:${counts[2]} Café/Play · 3F:${counts[3]} Master`,
              };
            } else {
              fallbackHit = hit;
            }
          }
          break;
        }
        obj = obj.parent;
      }
    }
    return fallbackHit;
  }

  private onPointerDown = (ev: PointerEvent) => {
    this.pointerDownPos = { x: ev.clientX, y: ev.clientY };
  };

  private onPointerUp = (ev: PointerEvent) => {
    if (ev.button !== 0) return;
    const dist = Math.hypot(
      ev.clientX - this.pointerDownPos.x,
      ev.clientY - this.pointerDownPos.y,
    );
    if (dist > 6) return;
    const hit = this.pickAtEvent(ev);
    if (hit) this.callbacks.onSelect(hit);
  };

  private spawnDustPuff(pos: THREE.Vector3) {
    for (const p of this.dustPuffs) {
      if (p.age >= p.life) {
        p.age = 0;
        p.life = 0.42 + Math.random() * 0.16;
        p.mesh.position.set(
          pos.x + (Math.random() - 0.5) * 0.22,
          pos.y + 0.12,
          pos.z + (Math.random() - 0.5) * 0.22,
        );
        p.mesh.scale.setScalar(0.55);
        p.vx = (Math.random() - 0.5) * 0.35;
        p.vy = 0.55 + Math.random() * 0.25;
        p.vz = (Math.random() - 0.5) * 0.35;
        p.mat.opacity = 0.42;
        p.mesh.visible = true;
        return;
      }
    }
  }

  private updateDustPuffs(dt: number) {
    for (const p of this.dustPuffs) {
      if (!p.mesh.visible) continue;
      p.age += dt;
      if (p.age >= p.life) {
        p.mesh.visible = false;
        p.mat.opacity = 0;
        continue;
      }
      const t = p.age / p.life;
      p.mesh.position.x += p.vx * dt;
      p.mesh.position.y += p.vy * dt;
      p.mesh.position.z += p.vz * dt;
      p.mesh.scale.setScalar(0.55 + t * 1.15);
      p.mat.opacity = (1 - t) * 0.42;
    }
  }

  private onKeyDown = (ev: KeyboardEvent) => {
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    const tag = (ev.target as HTMLElement | null)?.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA' || (ev.target as HTMLElement | null)?.isContentEditable) {
      return;
    }
    const key = ev.key.toLowerCase();
    if (['w', 'a', 's', 'd', 'arrowup', 'arrowdown', 'arrowleft', 'arrowright'].includes(key)) {
      this.pressedKeys.add(key);
    }
  };

  private onKeyUp = (ev: KeyboardEvent) => {
    this.pressedKeys.delete(ev.key.toLowerCase());
  };

  private onWindowBlur = () => {
    this.pressedKeys.clear();
  };

  private pickGroundPoint(ev: MouseEvent): THREE.Vector3 | null {
    const rect = this.renderer.domElement.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return null;
    this.pointerNdc.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
    this.pointerNdc.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
    this.raycaster.setFromCamera(this.pointerNdc, this.camera);
    const hits = this.raycaster.intersectObjects(
      [this.terrain.group, this.propsRoot, this.office.group, this.homesRoot],
      true,
    );
    return hits.length > 0 ? hits[0].point.clone() : null;
  }

  private onDoubleClick = (ev: MouseEvent) => {
    const hit = this.pickAtEvent(ev);
    if (hit && (hit.type === 'agent' || hit.type === 'helper')) {
      this.callbacks.onDoubleClick(hit);
      return;
    }
    // Double-clicking anywhere on the ground, roads, or landmarks smoothly flies the camera right there!
    const pt = this.pickGroundPoint(ev);
    if (pt) {
      const target = new THREE.Vector3(
        Math.max(WORLD_MIN_X, Math.min(WORLD_MAX_X, pt.x)),
        Math.max(0.6, Math.min(2.5, pt.y + 0.6)),
        Math.max(WORLD_MIN_Z, Math.min(WORLD_MAX_Z, pt.z)),
      );
      const offset = this.camera.position.clone().sub(this.controls.target);
      const desiredDist = Math.min(Math.max(offset.length(), 8.5), 14.5);
      if (offset.lengthSq() > 0.1) {
        offset.setLength(desiredDist);
      } else {
        offset.set(0, 8.5, 11.5);
      }
      this.flyTo(target.clone().add(offset), target, 0.5);
    }
  };

  private onPointerMove = (ev: PointerEvent) => {
    // Skip expensive full-scene raycasting while dragging/orbiting/panning
    if (ev.buttons !== 0) {
      if (this.lastHoveredHit || this.hoverRing.visible) {
        this.lastHoveredHit = null;
        this.hoverRing.visible = false;
        this.callbacks.onHover(null, 0, 0);
      }
      return;
    }
    const now = performance.now();
    if (now - this.lastHoverCheckTs < 55) return;
    this.lastHoverCheckTs = now;

    const rect = this.renderer.domElement.getBoundingClientRect();
    const hit = this.pickAtEvent(ev, rect);
    this.renderer.domElement.style.cursor = hit ? 'pointer' : 'grab';
    this.updateHoverRing(hit);
    this.callbacks.onHover(hit, ev.clientX - rect.left, ev.clientY - rect.top);
  };

  private onPointerLeave = () => {
    this.renderer.domElement.style.cursor = 'grab';
    this.lastHoveredHit = null;
    this.hoverRing.visible = false;
    this.callbacks.onHover(null, 0, 0);
  };

  dispose() {
    if (this.disposed) return;
    this.persistStoryNow();
    this.disposed = true;

    if (this.rafId !== null) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
    if (this.deferredMountRaf !== null) {
      cancelAnimationFrame(this.deferredMountRaf);
      this.deferredMountRaf = null;
    }
    this.deferredPropsQueue = [];
    if (this.clockTimer !== null) {
      clearInterval(this.clockTimer);
      this.clockTimer = null;
    }
    if (this.persistTimer !== null) {
      clearInterval(this.persistTimer);
      this.persistTimer = null;
    }

    this.resizeObserver.disconnect();
    this.intersectionObserver?.disconnect();
    document.removeEventListener('visibilitychange', this.onVisibilityChange);
    window.removeEventListener('beforeunload', this.onBeforeUnload);
    window.removeEventListener('keydown', this.onKeyDown);
    window.removeEventListener('keyup', this.onKeyUp);
    window.removeEventListener('blur', this.onWindowBlur);
    this.reducedMotionMql?.removeEventListener?.('change', this.onReducedMotionChange);

    const dom = this.renderer.domElement;
    dom.removeEventListener('pointerdown', this.onPointerDown);
    dom.removeEventListener('pointerup', this.onPointerUp);
    dom.removeEventListener('pointermove', this.onPointerMove);
    dom.removeEventListener('pointerleave', this.onPointerLeave);
    dom.removeEventListener('dblclick', this.onDoubleClick);
    dom.removeEventListener('webglcontextlost', this.onContextLost);
    dom.removeEventListener('webglcontextrestored', this.onContextRestored);

    this.controls.removeEventListener('start', this.onOrbitStart);
    this.controls.removeEventListener('change', this.onOrbitChange);
    this.controls.dispose();

    this.hoverRingGeo.dispose();
    this.hoverRingMat.dispose();
    this.dustGeo.dispose();
    for (const p of this.dustPuffs) p.mat.dispose();
    for (const h of this.homes.values()) h.dispose();
    for (const a of this.actors.values()) a.dispose();
    this.vehicleManager.dispose();
    this.workshop?.dispose();
    this.terrain.dispose();
    this.office.dispose();
    this.packetTrails.dispose();
    this.propRegistry.dispose();
    this.audio.dispose();
    disposeSharedHomeGeometries();
    disposeActivityBubbleTextures();
    disposeSharedTextures();

    this.bloomPass?.dispose();
    this.bloomPass = null;
    this.composer?.dispose();
    this.composer = null;
    if (this.envRT) {
      this.scene.environment = null;
      this.envRT.dispose();
      this.envRT = null;
    }
    this.renderer.dispose();
    dom.remove();
  }
}

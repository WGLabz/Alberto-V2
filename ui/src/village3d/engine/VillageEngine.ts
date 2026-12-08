import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import {
  disposeSharedTextures,
  ENVIRONMENT_PALETTES,
  resolveTimeOfDay,
  sunPositionForHour,
} from './LightingTheme';
import { computeVillageLayout, OFFICE_CENTER } from '../world/LayoutPlanner';
import { createTerrain, type TerrainRig } from '../world/TerrainBuilder';
import { createCentralOffice, type OfficeRig } from '../world/OfficeBuilder';
import { createAgentHome, type HomeRig } from '../world/HomeBuilder';
import { createToolShedWorkshop, type WorkshopRig } from '../world/WorkshopBuilder';
import {
  AgentActor,
  type AgentStorySnapshot,
  type BistroSeatRegistry,
} from '../entities/AgentActor';
import {
  VehicleManager,
  type VehicleStorySnapshot,
} from '../entities/VehicleManager';
import { PacketTrailSystem } from '../entities/PacketTrail';
import { PropRegistry } from '../props/PropRegistry';
import { BillboardProp } from '../props/BillboardProp';
import { BISTRO_SEATS, CommunityProp } from '../props/CommunityProp';
import { NatureProp } from '../props/NatureProp';
import { AmbienceProp } from '../props/AmbienceProp';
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

function savePersistedStory(story: PersistedVillageStory) {
  try {
    localStorage.setItem(STORY_STORAGE_KEY, JSON.stringify(story));
  } catch {
    // Ignore storage quota/privacy errors
  }
}

export interface VillageEngineCallbacks {
  onSelect: (hit: RaycastHit) => void;
  onDoubleClick: (hit: RaycastHit) => void;
  onHover: (hit: RaycastHit | null, screenX: number, screenY: number) => void;
  onFollowChange?: (agentId: string | null) => void;
}

// Default & Reset: elevated panoramic vantage framing Office Campus HQ + Pool + East/Central Town & Mountains
const DEFAULT_CAM_POS = new THREE.Vector3(OFFICE_CENTER.x - 3.5, 18.5, OFFICE_CENTER.z + 26.0);
const DEFAULT_CAM_TARGET = new THREE.Vector3(OFFICE_CENTER.x - 7.0, 0.8, OFFICE_CENTER.z + 1.5);
const OFFICE_CLOSE_POS = new THREE.Vector3(OFFICE_CENTER.x + 7.5, 8.8, OFFICE_CENTER.z + 12.5);
const OFFICE_CLOSE_TARGET = new THREE.Vector3(OFFICE_CENTER.x, 1.0, OFFICE_CENTER.z);
const CITY_OVERVIEW_POS = new THREE.Vector3(2.0, 22.0, 31.0);
const CITY_OVERVIEW_TARGET = new THREE.Vector3(2.0, 0.8, -2.0);

interface CameraTransition {
  startPos: THREE.Vector3;
  endPos: THREE.Vector3;
  startTarget: THREE.Vector3;
  endTarget: THREE.Vector3;
  progress: number;
  duration: number;
}

function applyShadowFlags(root: THREE.Object3D, cast: boolean, receive: boolean) {
  root.traverse((obj) => {
    if (obj instanceof THREE.Mesh) {
      const mat = obj.material;
      const isTransparent =
        !Array.isArray(mat) && Boolean((mat as THREE.Material).transparent);
      obj.castShadow = cast && !isTransparent;
      obj.receiveShadow = receive;
    }
  });
}

export class VillageEngine {
  private container: HTMLElement;
  private callbacks: VillageEngineCallbacks;

  private scene: THREE.Scene;
  private camera: THREE.PerspectiveCamera;
  private renderer: THREE.WebGLRenderer;
  private controls: OrbitControls;
  private hemiLight: THREE.HemisphereLight;
  private sunLight: THREE.DirectionalLight;

  private worldRoot = new THREE.Group();
  private homesRoot = new THREE.Group();
  private actorsRoot = new THREE.Group();
  private propsRoot = new THREE.Group();

  private terrain: TerrainRig;
  private office: OfficeRig;
  private workshop: WorkshopRig | null = null;
  private vehicleManager = new VehicleManager();
  private communityProp = new CommunityProp();
  private packetTrails = new PacketTrailSystem();
  private propRegistry = new PropRegistry();

  private seatByAgent = new Map<string, number>();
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
  };
  private persistedAgentCache: Record<string, AgentStorySnapshot> = {};
  private lastPersistTs = 0;

  private hoverRing: THREE.Mesh;
  private hoverRingGeo: THREE.RingGeometry;
  private hoverRingMat: THREE.MeshBasicMaterial;

  private homes = new Map<string, HomeRig>();
  private actors = new Map<string, AgentActor>();
  private lastTopologyKey = '';
  private currentPhase: TimeOfDayPhase;
  private currentHour: number;
  private snapshot: VillageWorldSnapshot;

  // Performance & adaptive loop state
  private rafId: number | null = null;
  private clockTimer: ReturnType<typeof setInterval> | null = null;
  private paused = false;
  private inViewport = true;
  private lastFrameTs = 0;
  private elapsed = 0;
  private lastOrbitTs = 0;
  private camTransition: CameraTransition | null = null;
  private followingAgentId: string | null = null;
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

    const initialEnv = resolveTimeOfDay(initialSnapshot.skyMode);
    this.currentPhase = initialEnv.phase;
    this.currentHour = initialEnv.hour;
    const palette = ENVIRONMENT_PALETTES[this.currentPhase];

    // 1. Scene & lightweight fog (extended horizon for mountains & outer forest)
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(palette.sky);
    this.scene.fog = new THREE.Fog(palette.fog, 44, 112);

    // 2. Camera
    const width = Math.max(container.clientWidth, 320);
    const height = Math.max(container.clientHeight, 240);
    this.camera = new THREE.PerspectiveCamera(40, width / height, 0.5, 185);
    this.camera.position.copy(DEFAULT_CAM_POS);

    // 3. Fast WebGLRenderer
    this.renderer = new THREE.WebGLRenderer({
      antialias: true,
      alpha: false,
      powerPreference: 'high-performance',
      stencil: false,
      preserveDrawingBuffer: false,
    });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
    this.renderer.setSize(width, height);
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    container.appendChild(this.renderer.domElement);

    // 4. OrbitControls (pan along linear boulevard + orbit + zoom)
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.target.copy(DEFAULT_CAM_TARGET);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.08;
    this.controls.maxPolarAngle = Math.PI * 0.44;
    this.controls.minPolarAngle = 0.25;
    this.controls.minDistance = 7;
    this.controls.maxDistance = 64;
    this.controls.addEventListener('start', this.onOrbitStart);
    this.controls.addEventListener('change', this.onOrbitChange);
    this.controls.update();

    // 5. Exactly 2 scene lights synced to real-time Sun/Moon position
    this.hemiLight = new THREE.HemisphereLight(
      palette.hemiSky,
      palette.hemiGround,
      palette.hemiIntensity,
    );
    this.sunLight = new THREE.DirectionalLight(palette.sunColor, palette.sunIntensity);
    this.sunLight.position.copy(sunPositionForHour(this.currentHour));
    this.sunLight.castShadow = true;
    this.sunLight.shadow.mapSize.set(1024, 1024);
    this.sunLight.shadow.camera.near = 2;
    this.sunLight.shadow.camera.far = 96;
    const d = 30;
    this.sunLight.shadow.camera.left = -d;
    this.sunLight.shadow.camera.right = d;
    this.sunLight.shadow.camera.top = d;
    this.sunLight.shadow.camera.bottom = -d;
    this.sunLight.shadow.bias = -0.0008;
    this.sunLight.shadow.normalBias = 0.03;
    this.scene.add(this.hemiLight, this.sunLight);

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

    // 7. Scene groups
    this.worldRoot.add(
      this.homesRoot,
      this.actorsRoot,
      this.vehicleManager.group,
      this.propsRoot,
      this.packetTrails.group,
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

    // 9. Pluggable Props
    this.propRegistry.register(new BillboardProp());
    this.propRegistry.register(this.communityProp);
    this.propRegistry.register(new NatureProp());
    this.propRegistry.register(new AmbienceProp());
    this.propRegistry.mountAll({
      scene: this.scene,
      root: this.propsRoot,
      phase: this.currentPhase,
      hour: this.currentHour,
    });
    applyShadowFlags(this.propsRoot, true, true);

    // 10. Initial snapshot sync
    this.syncSnapshot(initialSnapshot);

    // 11. Real-time clock refresh every 60s (0% per-frame overhead)
    this.clockTimer = setInterval(() => {
      if (this.snapshot.skyMode === 'auto') {
        const nextEnv = resolveTimeOfDay('auto');
        if (nextEnv.phase !== this.currentPhase || Math.abs(nextEnv.hour - this.currentHour) > 0.15) {
          this.applyEnvironment(nextEnv.phase, nextEnv.hour);
        }
      }
    }, 60_000);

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
    const dom = this.renderer.domElement;
    dom.addEventListener('pointerdown', this.onPointerDown);
    dom.addEventListener('pointerup', this.onPointerUp);
    dom.addEventListener('pointermove', this.onPointerMove);
    dom.addEventListener('pointerleave', this.onPointerLeave);
    dom.addEventListener('dblclick', this.onDoubleClick);

    this.evaluateLoopState();
  }

  syncSnapshot(next: VillageWorldSnapshot) {
    this.snapshot = next;

    const env = resolveTimeOfDay(next.skyMode);
    if (env.phase !== this.currentPhase || Math.abs(env.hour - this.currentHour) > 0.15) {
      this.applyEnvironment(env.phase, env.hour);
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

      this.actors.get(agent.id)?.syncState({
        status: agent.status,
        isPacketActive: activeIds.has(agent.id),
        hasHitl: next.pendingAgentIds.has(agent.id),
        label: agent.name,
        theme: plateTheme,
        phase: this.currentPhase,
      });
    }

    this.workshop?.syncHelpers(
      next.helpers,
      next.lastHelperSpark,
      this.currentPhase,
    );

    this.propRegistry.notifySnapshot(next);
  }

  setPaused(paused: boolean) {
    this.paused = paused;
    this.evaluateLoopState();
  }

  flyTo(endPos: THREE.Vector3, endTarget: THREE.Vector3, duration = 0.45) {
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

  private setFollowing(agentId: string | null) {
    if (this.followingAgentId !== agentId) {
      this.followingAgentId = agentId;
      this.callbacks.onFollowChange?.(agentId);
    }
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

  focusOverview() {
    this.flyTo(CITY_OVERVIEW_POS, CITY_OVERVIEW_TARGET);
  }

  focusOffice() {
    this.flyTo(OFFICE_CLOSE_POS, OFFICE_CLOSE_TARGET);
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

  private applyEnvironment(phase: TimeOfDayPhase, hour: number) {
    this.currentPhase = phase;
    this.currentHour = hour;
    const p = ENVIRONMENT_PALETTES[phase];
    this.scene.background = new THREE.Color(p.sky);
    if (this.scene.fog instanceof THREE.Fog) {
      this.scene.fog.color.setHex(p.fog);
    }
    this.hemiLight.color.setHex(p.hemiSky);
    this.hemiLight.groundColor.setHex(p.hemiGround);
    this.hemiLight.intensity = p.hemiIntensity;
    this.sunLight.color.setHex(p.sunColor);
    this.sunLight.intensity = p.sunIntensity;
    this.sunLight.position.copy(sunPositionForHour(hour));

    this.terrain.setEnvironment(phase);
    this.office.setEnvironment(phase);
    this.workshop?.setEnvironment(phase);
    this.propRegistry.notifyEnvironment(phase, hour);

    // Refresh home window & glow spill intensities for the new sky phase
    for (const agent of this.snapshot.agents) {
      const awake =
        agent.status === 'online' ||
        agent.status === 'working' ||
        agent.status === 'input_required';
      this.homes.get(agent.id)?.setAwake(awake, phase);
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
    savePersistedStory(this.captureStorySnapshot());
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

    if (this.workshop) {
      this.homesRoot.remove(this.workshop.group);
      this.workshop.dispose();
      this.workshop = null;
    }

    const { agentSlots, workshopSlot, halfWidthX } = computeVillageLayout(
      snap.agents,
      snap.helpers,
    );
    this.vehicleManager.pruneUnknownOwners(new Set(snap.agents.map((a) => a.id)));
    const allSlots: BuildingSlot[] = [workshopSlot];
    const plateTheme = ENVIRONMENT_PALETTES[this.currentPhase].isDarkSky ? 'dark' : 'light';

    for (const agent of snap.agents) {
      const slot = agentSlots.get(agent.id);
      if (!slot) continue;
      allSlots.push(slot);

      const home = createAgentHome(slot, agent.name, this.currentPhase);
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

  private evaluateLoopState() {
    if (this.disposed) return;
    const shouldRun = !this.paused && !document.hidden && this.inViewport;
    if (shouldRun && this.rafId === null) {
      this.lastFrameTs = performance.now();
      this.rafId = requestAnimationFrame(this.tick);
    } else if (!shouldRun && this.rafId !== null) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
  }

  private isHighActivity(now: number): boolean {
    if (this.camTransition !== null) return true;
    if (this.followingAgentId !== null) return true;
    if (now - this.lastOrbitTs < 700) return true;
    if (this.packetTrails.hasActivePackets) return true;
    if (this.snapshot.lastHelperSpark) return true;
    for (const actor of this.actors.values()) {
      if (actor.isCommuting) return true;
    }
    return false;
  }

  private tick = (now: number) => {
    if (this.disposed) return;
    this.rafId = requestAnimationFrame(this.tick);

    const highActivity = this.isHighActivity(now);
    const minFrameMs = highActivity ? 0 : 42;
    const rawDtMs = now - this.lastFrameTs;
    if (rawDtMs < minFrameMs) return;

    this.lastFrameTs = now;
    const dt = Math.min(rawDtMs / 1000, 0.1);
    this.elapsed += dt;

    if (this.camTransition) {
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
        this.followTargetVec.set(p.x, p.y + 0.9, p.z);
        const alpha = 1 - Math.exp(-dt * 6.0);
        // Translate both target & camera by the same delta so OrbitControls rotation/zoom around the agent stays 100% free!
        this.followDeltaVec.subVectors(this.followTargetVec, this.controls.target).multiplyScalar(alpha);
        this.controls.target.add(this.followDeltaVec);
        this.camera.position.add(this.followDeltaVec);
      } else {
        this.setFollowing(null);
      }
    }

    this.controls.update();

    let workingCount = 0;
    for (const a of this.snapshot.agents) {
      if (a.status === 'working') workingCount++;
    }

    for (const home of this.homes.values()) {
      home.update(this.elapsed);
    }

    let anyPlayingAtPlayground = false;
    for (const actor of this.actors.values()) {
      actor.update(dt, this.elapsed);
      if (actor.isPlayingAtPlayground) anyPlayingAtPlayground = true;
    }
    for (const actor of this.actors.values()) {
      actor.applySeparation(this.actors.values(), dt);
      const home = this.homes.get(actor.id);
      if (home) {
        home.setAwake(!actor.isActuallySleepingInside, this.currentPhase);
      }
    }
    this.communityProp.setPlaygroundOccupied(anyPlayingAtPlayground);
    this.workshop?.update(dt, this.elapsed);

    if (this.hoverRing.visible) {
      const pulse = 1 + Math.sin(this.elapsed * 5.0) * 0.06;
      this.hoverRing.scale.set(pulse, pulse, 1);
    }

    this.packetTrails.update(this.elapsed, this.snapshot.activePackets, (id) => {
      const actor = this.actors.get(id);
      return actor ? actor.currentPosition : null;
    });

    this.office.update(dt, this.elapsed, workingCount, this.packetTrails.hasActivePackets);
    this.propRegistry.update(dt, this.elapsed, this.snapshot);

    if (now - this.lastPersistTs > 3000) {
      this.lastPersistTs = now;
      this.persistStoryNow();
    }

    this.renderer.render(this.scene, this.camera);
  };

  private renderSingleFrame() {
    if (this.disposed) return;
    this.renderer.render(this.scene, this.camera);
  }

  private onResize = () => {
    if (this.disposed) return;
    const w = Math.max(this.container.clientWidth, 1);
    const h = Math.max(this.container.clientHeight, 1);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(w, h);
    this.renderSingleFrame();
  };

  private updateHoverRing(hit: RaycastHit | null) {
    if (!hit) {
      this.hoverRing.visible = false;
      return;
    }
    if (hit.type === 'office') {
      this.hoverRing.position.set(OFFICE_CENTER.x, 0.16, OFFICE_CENTER.z);
      this.hoverRing.scale.set(3.2, 3.2, 1);
      this.hoverRing.visible = true;
      return;
    }
    if (hit.type === 'agent') {
      const actor = this.actors.get(hit.id);
      const home = this.homes.get(hit.id);
      if (actor && actor.mesh.group.visible) {
        this.hoverRing.position.set(actor.currentPosition.x, 0.09, actor.currentPosition.z);
        this.hoverRing.scale.set(0.85, 0.85, 1);
        this.hoverRing.visible = true;
      } else if (home) {
        this.hoverRing.position.set(home.group.position.x, 0.09, home.group.position.z);
        this.hoverRing.scale.set(1.65, 1.65, 1);
        this.hoverRing.visible = true;
      }
      return;
    }
    if (hit.type === 'helper' && this.workshop) {
      this.hoverRing.position.set(
        this.workshop.group.position.x,
        0.09,
        this.workshop.group.position.z,
      );
      this.hoverRing.scale.set(2.1, 2.1, 1);
      this.hoverRing.visible = true;
      return;
    }
    this.hoverRing.visible = false;
  }

  private pickAtEvent(ev: PointerEvent | MouseEvent): RaycastHit | null {
    const rect = this.renderer.domElement.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return null;
    this.pointerNdc.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
    this.pointerNdc.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
    this.raycaster.setFromCamera(this.pointerNdc, this.camera);

    const targets: THREE.Object3D[] = [
      this.actorsRoot,
      this.homesRoot,
      this.office.group,
      this.propsRoot,
    ];
    const hits = this.raycaster.intersectObjects(targets, true);
    for (const h of hits) {
      let obj: THREE.Object3D | null = h.object;
      while (obj) {
        if (obj.userData?.hit) {
          return obj.userData.hit as RaycastHit;
        }
        obj = obj.parent;
      }
    }
    return null;
  }

  private onPointerDown = (ev: PointerEvent) => {
    this.pointerDownPos = { x: ev.clientX, y: ev.clientY };
  };

  private onPointerUp = (ev: PointerEvent) => {
    const dist = Math.hypot(
      ev.clientX - this.pointerDownPos.x,
      ev.clientY - this.pointerDownPos.y,
    );
    if (dist > 6) return;
    const hit = this.pickAtEvent(ev);
    if (hit) this.callbacks.onSelect(hit);
  };

  private onDoubleClick = (ev: MouseEvent) => {
    const hit = this.pickAtEvent(ev);
    if (hit) this.callbacks.onDoubleClick(hit);
  };

  private onPointerMove = (ev: PointerEvent) => {
    const now = performance.now();
    if (now - this.lastHoverCheckTs < 55) return;
    this.lastHoverCheckTs = now;

    const hit = this.pickAtEvent(ev);
    this.renderer.domElement.style.cursor = hit ? 'pointer' : 'grab';
    this.updateHoverRing(hit);
    const rect = this.container.getBoundingClientRect();
    this.callbacks.onHover(hit, ev.clientX - rect.left, ev.clientY - rect.top);
  };

  private onPointerLeave = () => {
    this.renderer.domElement.style.cursor = 'grab';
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
    if (this.clockTimer !== null) {
      clearInterval(this.clockTimer);
      this.clockTimer = null;
    }

    this.resizeObserver.disconnect();
    this.intersectionObserver?.disconnect();
    document.removeEventListener('visibilitychange', this.onVisibilityChange);
    window.removeEventListener('beforeunload', this.onBeforeUnload);

    const dom = this.renderer.domElement;
    dom.removeEventListener('pointerdown', this.onPointerDown);
    dom.removeEventListener('pointerup', this.onPointerUp);
    dom.removeEventListener('pointermove', this.onPointerMove);
    dom.removeEventListener('pointerleave', this.onPointerLeave);
    dom.removeEventListener('dblclick', this.onDoubleClick);

    this.controls.removeEventListener('start', this.onOrbitStart);
    this.controls.removeEventListener('change', this.onOrbitChange);
    this.controls.dispose();

    this.hoverRingGeo.dispose();
    this.hoverRingMat.dispose();
    for (const h of this.homes.values()) h.dispose();
    for (const a of this.actors.values()) a.dispose();
    this.vehicleManager.dispose();
    this.workshop?.dispose();
    this.terrain.dispose();
    this.office.dispose();
    this.packetTrails.dispose();
    this.propRegistry.dispose();
    disposeSharedTextures();

    this.renderer.dispose();
    dom.remove();
  }
}

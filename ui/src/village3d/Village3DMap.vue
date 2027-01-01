<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import {
  Box,
  CloudRain,
  Eye,
  EyeOff,
  Film,
  Map as MapIcon,
  Pause,
  Play,
  RotateCcw,
  SlidersHorizontal,
  Sparkles,
  Sun,
  Volume2,
  VolumeX,
} from 'lucide-vue-next';
import { useApi } from '@/composables/useApi';
import { useUiStore } from '@/stores/ui';
import { embedHiddenParts } from '@/embed/useEmbedOptions';
import { useVillageWs, type ActivePacket, type VillageAgent } from '@/composables/useVillageWs';
import type {
  CityClockState,
  HelperSummary,
  MemoryLibraryStats,
  PostOfficeStats,
  RaycastHit,
  ResidentSummary,
  SkyMode,
  SoulDirectorMode,
  VillageWorldSnapshot,
  WeatherMode,
} from './types';
import { resolveCityClock } from './engine/CityClock';
import type { GraphicsQuality, MinimapState, MovieShot, VillageEngine } from './engine/VillageEngine';
import {
  getHydroDamSpec,
  getRiverBridgeCrossings,
  getRiverProfileSamples,
  getTributarySamples,
} from './world/RiverAndTerrain';

const VISIBILITY_STORAGE_KEY = 'alberto_village_3d_visible_v1';
const DRAMATIC_SEASONS_KEY = 'alberto_village_dramatic_seasons_v1';
const MINIMAP_STORAGE_KEY = 'alberto_village_minimap_visible_v1';
const SKY_MODE_STORAGE_KEY = 'alberto_village_sky_mode_v1';
const WEATHER_MODE_STORAGE_KEY = 'alberto_village_weather_mode_v1';
const SOUND_ENABLED_STORAGE_KEY = 'alberto_village_sound_enabled_v1';
const QUALITY_STORAGE_KEY = 'alberto_village_quality_v1';
const QUALITY_CYCLE: GraphicsQuality[] = ['low', 'balanced', 'high'];
const SKY_MODE_CYCLE: SkyMode[] = ['auto', 'day', 'dusk', 'night', 'dawn', 'realtime'];
const SOUL_MODE_CYCLE: SoulDirectorMode[] = ['live', 'events_only', 'off'];
const WEATHER_MODE_CYCLE: WeatherMode[] = ['auto', 'clear', 'rain', 'snow'];

const props = withDefaults(
  defineProps<{
    agents: VillageAgent[];
    pendingAgentIds: Set<string>;
    activePackets?: Record<string, ActivePacket>;
    helpers?: HelperSummary[];
    mcpToolCount?: number;
    residents?: ResidentSummary[];
    chattingUserId?: string | null;
    memoryStats?: MemoryLibraryStats;
    postOfficeStats?: PostOfficeStats;
    unreadAttentionCount?: number;
    maintenanceStatus?: 'clean' | 'drifted' | 'error' | 'pending' | 'off';
  }>(),
  {
    activePackets: () => ({}),
    helpers: () => [],
    mcpToolCount: 0,
    residents: () => [],
    chattingUserId: null,
    memoryStats: () => ({ docs: 0, facts: 0, entities: 0, vectors: 0 }),
    postOfficeStats: () => ({ inbound: 0, outbound: 0 }),
    unreadAttentionCount: 0,
    maintenanceStatus: 'clean',
  },
);

const emit = defineEmits<{
  (e: 'select', agent: VillageAgent): void;
  (e: 'chat', agent: VillageAgent): void;
  (e: 'select-resident', residentId: string): void;
}>();

const router = useRouter();
const ui = useUiStore();
const { request } = useApi();
const villageWs = useVillageWs();

const canvasHost = ref<HTMLElement | null>(null);
const show3D = ref<boolean>(localStorage.getItem(VISIBILITY_STORAGE_KEY) !== 'false');
let engineModulePromise: Promise<typeof import('./engine/VillageEngine')> | null = show3D.value
  ? import('./engine/VillageEngine')
  : null;
const paused = ref(false);
const savedSky = localStorage.getItem(SKY_MODE_STORAGE_KEY) as SkyMode | null;
const skyMode = ref<SkyMode>(savedSky && SKY_MODE_CYCLE.includes(savedSky) ? savedSky : 'auto');
const savedWeather = localStorage.getItem(WEATHER_MODE_STORAGE_KEY) as WeatherMode | null;
const weatherMode = ref<WeatherMode>(savedWeather && WEATHER_MODE_CYCLE.includes(savedWeather) ? savedWeather : 'auto');
const movieMode = ref(false);
const movieShot = ref<MovieShot | null>(null);
const savedQuality = localStorage.getItem(QUALITY_STORAGE_KEY) as GraphicsQuality | null;
const quality = ref<GraphicsQuality>(
  savedQuality && QUALITY_CYCLE.includes(savedQuality) ? savedQuality : 'balanced',
);
const districtLoad = ref<{ loaded: number; total: number } | null>(null);
const dramaticSeasons = ref<boolean>(localStorage.getItem(DRAMATIC_SEASONS_KEY) === 'true');
const soulMode = ref<SoulDirectorMode>('live');
const cityClock = ref<CityClockState>(
  resolveCityClock(skyMode.value, new Date(), { dramaticSeasons: dramaticSeasons.value }),
);
let hudClockTimer: ReturnType<typeof setInterval> | null = null;
const webglError = ref<string | null>(null);
const loading3D = ref(show3D.value);
const hoverTooltip = ref<{ hit: RaycastHit; x: number; y: number } | null>(null);
const followingAgentId = ref<string | null>(null);
const followingResidentId = ref<string | null>(null);
const lastClickedAgentId = ref<string | null>(null);
const soundEnabled = ref(localStorage.getItem(SOUND_ENABLED_STORAGE_KEY) === 'true');
const minimap = ref<MinimapState | null>(null);
const showMinimap = ref<boolean>(localStorage.getItem(MINIMAP_STORAGE_KEY) === 'true');
const showZonesMenu = ref(false);
const showSceneMenu = ref(false);
const wrapEl = ref<HTMLElement | null>(null);

const hasSceneOverrides = computed(
  () =>
    paused.value ||
    skyMode.value !== 'auto' ||
    weatherMode.value !== 'auto' ||
    dramaticSeasons.value ||
    soundEnabled.value ||
    quality.value !== 'balanced' ||
    soulMode.value !== 'live' ||
    showMinimap.value,
);

function cycleQuality() {
  const idx = QUALITY_CYCLE.indexOf(quality.value);
  quality.value = QUALITY_CYCLE[(idx + 1) % QUALITY_CYCLE.length];
  localStorage.setItem(QUALITY_STORAGE_KEY, quality.value);
  engine?.setQuality(quality.value);
}

function toggleMinimap() {
  showMinimap.value = !showMinimap.value;
  localStorage.setItem(MINIMAP_STORAGE_KEY, String(showMinimap.value));
}

function toggleZonesMenu() {
  showZonesMenu.value = !showZonesMenu.value;
  if (showZonesMenu.value) showSceneMenu.value = false;
}

function toggleSceneMenu() {
  showSceneMenu.value = !showSceneMenu.value;
  if (showSceneMenu.value) showZonesMenu.value = false;
}

function onDocumentKeyDown(ev: KeyboardEvent) {
  if (ev.key === 'Escape') {
    showZonesMenu.value = false;
    showSceneMenu.value = false;
    if (movieMode.value) {
      exitMovieMode();
    }
    return;
  }
  if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
  const target = ev.target as HTMLElement | null;
  const tag = target?.tagName;
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target?.isContentEditable) return;
  if (!show3D.value || webglError.value) return;

  const key = ev.key.toLowerCase();
  if (key === ' ') {
    ev.preventDefault();
    togglePause();
  } else if (key === 'm') {
    toggleMovieMode();
  } else if (key === 'r') {
    resetCamera();
  }
}

function onDocumentClick(ev: MouseEvent) {
  const target = ev.target as HTMLElement | null;
  if (!target) return;
  if (showZonesMenu.value && !target.closest('.zones-menu-wrap')) {
    showZonesMenu.value = false;
  }
  if (showSceneMenu.value && !target.closest('.scene-menu-wrap')) {
    showSceneMenu.value = false;
  }
}

const MINIMAP_MIN_X = -106;
const MINIMAP_MAX_X = 232;
const MINIMAP_MIN_Z = -56;
const MINIMAP_MAX_Z = 70;

function mapX(x: number): number {
  return ((x - MINIMAP_MIN_X) / (MINIMAP_MAX_X - MINIMAP_MIN_X)) * 160;
}

function mapZ(z: number): number {
  return ((z - MINIMAP_MIN_Z) / (MINIMAP_MAX_Z - MINIMAP_MIN_Z)) * 100;
}

function pointsToSvgPath(pts: ReadonlyArray<[number, number]>): string {
  if (pts.length === 0) return '';
  return pts
    .map(([x, z], idx) => `${idx === 0 ? 'M' : 'L'} ${mapX(x).toFixed(1)} ${mapZ(z).toFixed(1)}`)
    .join(' ');
}

const hydroDamSpec = getHydroDamSpec();
const minimapRiverPath = pointsToSvgPath(
  getRiverProfileSamples(120)
    .filter((_, idx) => idx % 2 === 0)
    .map((s) => [s.x, s.z] as [number, number]),
);
const minimapTribPaths = [...getTributarySamples().entries()].map(([id, list]) => ({
  id,
  d: pointsToSvgPath(list.filter((_, idx) => idx % 4 === 0 || idx === list.length - 1).map((s) => [s.x, s.z] as [number, number])),
}));
const minimapHydroRoadPath = pointsToSvgPath([
  [112.0, -4.2],
  [112.4, -12.0],
  [112.2, -20.0],
  [109.5, -26.5],
  [101.5, -28.8],
  [94.8, -28.6],
  [hydroDamSpec.x + 12.2, hydroDamSpec.z + 3.4],
  [hydroDamSpec.x + 8.8, hydroDamSpec.z + 3.1],
]);
const minimapBridges = getRiverBridgeCrossings().map((b) => {
  const half = b.spanLength * 0.5;
  return b.axis === 'x'
    ? { id: b.id, x1: mapX(b.x - half), y1: mapZ(b.z), x2: mapX(b.x + half), y2: mapZ(b.z) }
    : { id: b.id, x1: mapX(b.x), y1: mapZ(b.z - half), x2: mapX(b.x), y2: mapZ(b.z + half) };
});

function onMinimapClick(ev: MouseEvent) {
  const el = ev.currentTarget as SVGSVGElement | null;
  if (!el || !engine) return;
  const rect = el.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return;
  const u = (ev.clientX - rect.left) / rect.width;
  const v = (ev.clientY - rect.top) / rect.height;
  const wx = MINIMAP_MIN_X + u * (MINIMAP_MAX_X - MINIMAP_MIN_X);
  const wz = MINIMAP_MIN_Z + v * (MINIMAP_MAX_Z - MINIMAP_MIN_Z);
  engine.flyToWorldPoint(wx, wz);
}

function toggleSound() {
  soundEnabled.value = !soundEnabled.value;
  localStorage.setItem(SOUND_ENABLED_STORAGE_KEY, String(soundEnabled.value));
  engine?.setSoundEnabled(soundEnabled.value);
}

let engine: VillageEngine | null = null;
let mountToken = 0;

function isWebGLSupported(): boolean {
  return (
    typeof window !== 'undefined' &&
    (typeof window.WebGL2RenderingContext !== 'undefined' ||
      typeof window.WebGLRenderingContext !== 'undefined')
  );
}

function buildSnapshot(): VillageWorldSnapshot {
  return {
    agents: props.agents,
    helpers: props.helpers,
    mcpToolCount: props.mcpToolCount,
    residents: props.residents,
    chattingUserId: props.chattingUserId ?? null,
    memoryStats: props.memoryStats,
    postOfficeStats: props.postOfficeStats,
    unreadAttentionCount: props.unreadAttentionCount,
    maintenanceStatus: props.maintenanceStatus,
    tickerHeadline: villageWs.tickerItems.value[0]?.text ?? null,
    pendingAgentIds: props.pendingAgentIds,
    activePackets: props.activePackets ?? {},
    lastHelperSpark: villageWs.lastHelperSpark.value,
    lastErrorEvent: villageWs.lastErrorEvent.value,
    lastGraphPulseTs: villageWs.lastGraphPulseTs.value,
    soulIntents: villageWs.soulIntents.value,
    theme: ui.theme,
    skyMode: skyMode.value,
    weatherMode: weatherMode.value,
    dramaticSeasons: dramaticSeasons.value,
  };
}

function cycleWeatherMode() {
  const idx = WEATHER_MODE_CYCLE.indexOf(weatherMode.value);
  weatherMode.value = WEATHER_MODE_CYCLE[(idx + 1) % WEATHER_MODE_CYCLE.length];
  localStorage.setItem(WEATHER_MODE_STORAGE_KEY, weatherMode.value);
}

function toggleMovieMode() {
  const next = !movieMode.value;
  movieMode.value = next;
  showZonesMenu.value = false;
  showSceneMenu.value = false;
  hoverTooltip.value = null;
  if (!next) movieShot.value = null;
  engine?.setMovieMode(next);
}

function postMobileBridge(payload: Record<string, unknown>) {
  const bridge = (window as { AlbertoBridge?: { postMessage(msg: string): void } }).AlbertoBridge;
  if (bridge && typeof bridge.postMessage === 'function') {
    bridge.postMessage(JSON.stringify(payload));
  }
}

function exitMovieMode() {
  if (!movieMode.value) return;
  movieMode.value = false;
  movieShot.value = null;
  engine?.setMovieMode(false);
  postMobileBridge({ type: 'movie_mode', enabled: false });
}

function cycleSkyMode() {
  const idx = SKY_MODE_CYCLE.indexOf(skyMode.value);
  skyMode.value = SKY_MODE_CYCLE[(idx + 1) % SKY_MODE_CYCLE.length];
  localStorage.setItem(SKY_MODE_STORAGE_KEY, skyMode.value);
  cityClock.value = resolveCityClock(skyMode.value, new Date(), {
    dramaticSeasons: dramaticSeasons.value,
  });
}

function toggleDramaticSeasons() {
  dramaticSeasons.value = !dramaticSeasons.value;
  localStorage.setItem(DRAMATIC_SEASONS_KEY, String(dramaticSeasons.value));
  cityClock.value = resolveCityClock(skyMode.value, new Date(), {
    dramaticSeasons: dramaticSeasons.value,
  });
}

async function fetchSoulDirectorMode() {
  try {
    const res = await request<{ mode: SoulDirectorMode }>('/api/v1/village/soul-director');
    if (res?.mode) soulMode.value = res.mode;
  } catch {
    // Ignore when offline/unauthenticated
  }
}

async function cycleSoulMode() {
  const idx = SOUL_MODE_CYCLE.indexOf(soulMode.value);
  const nextMode = SOUL_MODE_CYCLE[(idx + 1) % SOUL_MODE_CYCLE.length];
  soulMode.value = nextMode;
  try {
    await request('/api/v1/village/soul-director', {
      method: 'PUT',
      body: JSON.stringify({ mode: nextMode }),
    });
  } catch {
    // Revert silently if backend unavailable
  }
}

function handleHitSelect(hit: RaycastHit) {
  if (hit.type === 'agent') {
    const found = props.agents.find((a) => a.id === hit.id);
    if (found) {
      lastClickedAgentId.value = found.id;
      toggleFollowAgent(found.id);
      emit('select', found);
    }
  } else if (hit.type === 'resident') {
    // Follow human resident smoothly in 3D — never open a side drawer on character click
    followResident(hit.id);
  } else if (hit.type === 'helper') {
    void router.push('/helpers');
  } else if (hit.type === 'office') {
    engine?.focusOffice();
  } else if (hit.type === 'approvals') {
    void router.push('/approvals');
  } else if (hit.type === 'memory_vault') {
    void router.push('/memory');
  } else if (hit.type === 'hub_spire') {
    void router.push('/settings');
  } else if (hit.type === 'zoo') {
    focusZoo();
  } else if (hit.type === 'family_apartment' || hit.type === 'veggie_market' || hit.id === 'homevale') {
    focusFamilyCity();
  } else if (hit.type === 'memory_library') {
    focusMemoryLibrary();
  } else if (hit.type === 'post_office') {
    focusPostOffice();
  } else if (hit.type === 'night_market') {
    focusNightMarket();
  } else if (hit.type === 'arcade') {
    engine?.flyToWorldPoint(-2.0, 14.5);
  } else if (hit.type === 'district') {
    if (hit.id === 'artisan-quarter') engine?.focusArtisanQuarter();
    else if (hit.id === 'riverside-bot-town') engine?.focusRiversideBots();
    else if (hit.id === 'minion-tech-park') engine?.flyToWorldPoint(-54.0, 31.0);
    else if (hit.id === 'harbor-heights') engine?.flyToWorldPoint(98.0, -9.5);
    else if (hit.id === 'river-farmlands') engine?.focusFarmlands();
    else if (hit.id === 'cyber-hydro-dam') engine?.flyToWorldPoint(hydroDamSpec.x + 4.0, hydroDamSpec.z + 2.0);
    else if (hit.id === 'tech-coffee-lab') engine?.focusTechCoffeeLab();
    else if (hit.id === 'zen-garden') engine?.focusZenGarden();
    else if (hit.id === 'rooftop-observatory') engine?.focusObservatory();
    else if (hit.id === 'cyber-gym') engine?.focusCyberGym();
    else if (hit.id === 'music-plaza') engine?.focusMusicPlaza();
    else if (hit.id === 'river-pier') engine?.focusRiverPier();
  } else if (hit.id === 'minion-township') {
    engine?.focusMinions();
  } else if (hit.id === 'bot-colony') {
    engine?.focusBots();
  }
}

function toggleFollowAgent(agentId: string | null) {
  if (!agentId || followingAgentId.value === agentId) {
    engine?.followAgent(null);
    followingAgentId.value = null;
  } else {
    engine?.followAgent(agentId);
    followingAgentId.value = agentId;
  }
}

const activeFollowAgent = computed(() => {
  const id = followingAgentId.value ?? lastClickedAgentId.value;
  return id ? props.agents.find((a) => a.id === id) ?? null : null;
});

function handleHitDoubleClick(hit: RaycastHit) {
  if (hit.type === 'agent') {
    const found = props.agents.find((a) => a.id === hit.id);
    if (found) {
      if (
        agentTypeKey(found) === 'minion' ||
        agentTypeKey(found) === 'scout' ||
        found.category === 'soul_planner'
      ) {
        emit('select', found);
      } else {
        emit('chat', found);
      }
    }
  }
}

async function mountEngine() {
  const token = ++mountToken;
  if (!show3D.value) return;
  await nextTick();
  if (token !== mountToken || !canvasHost.value) return;

  if (!isWebGLSupported()) {
    loading3D.value = false;
    webglError.value = 'WebGL unavailable — showing compact eco roster.';
    return;
  }

  loading3D.value = true;
  webglError.value = null;
  try {
    const mod = await (engineModulePromise ?? (engineModulePromise = import('./engine/VillageEngine')));
    if (token !== mountToken || !canvasHost.value || !show3D.value) return;

    engine = new mod.VillageEngine(canvasHost.value, buildSnapshot(), {
      onSelect: handleHitSelect,
      onDoubleClick: handleHitDoubleClick,
      onHover: (hit, x, y) => {
        if (!hit || !canvasHost.value) {
          hoverTooltip.value = null;
          return;
        }
        const maxX = Math.max(12, canvasHost.value.clientWidth - 236);
        const maxY = Math.max(48, canvasHost.value.clientHeight - 76);
        hoverTooltip.value = {
          hit,
          x: Math.min(Math.max(0, x), maxX),
          y: Math.min(Math.max(24, y), maxY),
        };
      },
      onFollowChange: (id) => {
        followingAgentId.value = id;
      },
      onResidentFollowChange: (id) => {
        followingResidentId.value = id;
      },
      onMovieModeChange: (enabled) => {
        movieMode.value = enabled;
        if (!enabled) movieShot.value = null;
        postMobileBridge({ type: 'movie_mode', enabled });
      },
      onMovieShotChange: (shot) => {
        movieShot.value = shot;
        postMobileBridge({
          type: 'movie_shot',
          shot: shot ? { kind: shot.kind, title: shot.title, subtitle: shot.subtitle } : null,
        });
      },
      onDistrictsLoadProgress: (loaded, total) => {
        districtLoad.value = loaded < total ? { loaded, total } : null;
      },
      onMinimapUpdate: (state) => {
        minimap.value = state;
      },
      onContextLostChange: (lost) => {
        webglError.value = lost ? 'WebGL context lost — restoring…' : null;
      },
    });
    engine.setPaused(paused.value);
    engine.setQuality(quality.value);
    engine.setSoundEnabled(soundEnabled.value);
    engine.setMinimapVisible(showMinimap.value);
  } catch (err) {
    webglError.value = (err as Error).message || 'Failed to initialize 3D Village';
  } finally {
    if (token === mountToken) {
      await new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      );
      if (token === mountToken) loading3D.value = false;
    }
  }
}

function teardownEngine() {
  mountToken++;
  hoverTooltip.value = null;
  if (engine) {
    engine.dispose();
    engine = null;
  }
}

function toggle3D() {
  show3D.value = !show3D.value;
  localStorage.setItem(VISIBILITY_STORAGE_KEY, String(show3D.value));
  if (show3D.value) {
    void mountEngine();
  } else {
    teardownEngine();
  }
}

function togglePause() {
  paused.value = !paused.value;
  engine?.setPaused(paused.value);
}

function resetCamera() {
  engine?.resetCamera();
}

function focusOverview() {
  engine?.focusOverview();
}

function focusOffice() {
  engine?.focusOffice();
}

function focusOfficeFloor(floor: number) {
  engine?.focusOfficeFloor(floor);
}

function focusMinions() {
  engine?.focusMinions();
}

function focusDistrict(id: string) {
  exitMovieMode();
  engine?.focusDistrict(id);
}

function focusScoutTown() { focusDistrict('scout-town'); }
function focusBots() { focusDistrict('bots'); }
function focusZoo() { focusDistrict('zoo'); }
function focusFamilyCity() { focusDistrict('homevale'); }
function focusMemoryLibrary() { focusDistrict('memory-library'); }
function focusPostOffice() { focusDistrict('post-office'); }
function focusCentralPark() { focusDistrict('central-park'); }
function focusNightMarket() { focusDistrict('night-market'); }
function focusArtisanQuarter() { focusDistrict('toolworks'); }
function triggerFireDrill() {
  showSceneMenu.value = false;
  exitMovieMode();
  engine?.triggerFireDrill();
}

function focusToolShed() { exitMovieMode(); engine?.focusToolShed(); }
function focusRiversideBots() { focusDistrict('riverside-bots'); }
function focusFarmlands() { focusDistrict('farmlands'); }
function focusTechCoffeeLab() { focusDistrict('coffee-lab'); }
function focusZenGarden() { focusDistrict('zen-garden'); }
function focusObservatory() { focusDistrict('observatory'); }
function focusCyberGym() { focusDistrict('neon-dojo'); }
function focusMusicPlaza() { focusDistrict('neon-stage'); }
function focusRiverPier() { focusDistrict('river-pier'); }

defineExpose({ focusFamilyCity, focusMemoryLibrary, focusPostOffice, focusScoutTown });

function followResident(residentId: string) {
  exitMovieMode();
  if (followingResidentId.value === residentId) {
    engine?.followResident(null);
    followingResidentId.value = null;
  } else {
    engine?.followResident(residentId);
    followingResidentId.value = residentId;
  }
}

const activeFollowResident = computed(() =>
  followingResidentId.value
    ? props.residents.find((r) => r.id === followingResidentId.value) ?? null
    : null,
);

function focusMaster() {
  engine?.focusMaster();
}

// Sync live WS, theme, and prop changes into 3D engine without remounting
watch(
  [
    () => props.agents,
    () => props.helpers,
    () => props.mcpToolCount,
    () => props.residents,
    () => props.chattingUserId,
    () => props.memoryStats,
    () => props.postOfficeStats,
    () => props.unreadAttentionCount,
    () => props.maintenanceStatus,
    () => props.pendingAgentIds,
    () => props.activePackets,
    () => villageWs.lastHelperSpark.value,
    () => villageWs.lastErrorEvent.value,
    () => villageWs.lastGraphPulseTs.value,
    () => villageWs.tickerItems.value,
    () => villageWs.soulIntents.value,
    () => ui.theme,
    () => skyMode.value,
    () => weatherMode.value,
    () => dramaticSeasons.value,
  ],
  () => {
    engine?.syncSnapshot(buildSnapshot());
  },
  { deep: false },
);

watch(showMinimap, (visible) => {
  engine?.setMinimapVisible(visible);
});

watch(
  [() => cityClock.value.phase, () => cityClock.value.season],
  ([phase, season]) => {
    villageWs.sendCityClock(phase, season);
  },
  { immediate: true },
);

const statusGroups = computed(() => {
  const online: VillageAgent[] = [];
  const working: VillageAgent[] = [];
  const sleeping: VillageAgent[] = [];
  const offline: VillageAgent[] = [];
  const hitl: VillageAgent[] = [];
  for (const a of props.agents) {
    if (a.status === 'online') online.push(a);
    else if (a.status === 'working') working.push(a);
    else if (a.status === 'sleeping') sleeping.push(a);
    else offline.push(a);
    if (props.pendingAgentIds.has(a.id)) hitl.push(a);
  }
  const byName = (x: VillageAgent, y: VillageAgent) =>
    (x.name || x.id).localeCompare(y.name || y.id);
  online.sort(byName);
  working.sort(byName);
  sleeping.sort(byName);
  offline.sort(byName);
  hitl.sort(byName);
  return { online, working, sleeping, offline, hitl };
});

type AgentTypeKey = 'master' | 'bot' | 'minion' | 'scout';

function agentTypeKey(a: VillageAgent): AgentTypeKey {
  if (a.id === 'master' || a.role === 'master') return 'master';
  if (a.category === 'minion' || a.role === 'minion' || a.id.includes('minion')) return 'minion';
  if (a.category === 'scout' || a.id.startsWith('scout_')) return 'scout';
  return 'bot';
}

function agentTypeBadge(a: VillageAgent): string {
  const k = agentTypeKey(a);
  if (k === 'master') return 'MASTER';
  if (k === 'minion') return 'MINION';
  if (k === 'scout') return 'SCOUT';
  return 'BOT';
}

function groupAgentsByType(
  list: VillageAgent[],
): Array<{ key: AgentTypeKey; label: string; agents: VillageAgent[] }> {
  const buckets: Record<AgentTypeKey, VillageAgent[]> = {
    master: [],
    bot: [],
    minion: [],
    scout: [],
  };
  for (const a of list) buckets[agentTypeKey(a)].push(a);
  const defs: Array<{ key: AgentTypeKey; label: string }> = [
    { key: 'master', label: 'Master' },
    { key: 'bot', label: 'Bots' },
    { key: 'minion', label: 'Minions' },
    { key: 'scout', label: 'Scouts' },
  ];
  return defs
    .filter((d) => buckets[d.key].length > 0)
    .map((d) => ({ key: d.key, label: d.label, agents: buckets[d.key] }));
}

const statusLegendItems = computed(() => {
  const g = statusGroups.value;
  const raw: Array<{ key: string; label: string; dot: string; agents: VillageAgent[] }> = [
    { key: 'online', label: 'online', dot: 'online', agents: g.online },
  ];
  if (g.working.length) raw.push({ key: 'working', label: 'office', dot: 'working', agents: g.working });
  if (g.hitl.length) raw.push({ key: 'hitl', label: 'HITL', dot: 'hitl', agents: g.hitl });
  if (g.sleeping.length) raw.push({ key: 'sleeping', label: 'sleeping', dot: 'offline', agents: g.sleeping });
  if (g.offline.length) raw.push({ key: 'offline', label: 'offline', dot: 'offline', agents: g.offline });
  return raw.map((item) => ({ ...item, groups: groupAgentsByType(item.agents) }));
});

function followFromLegend(agent: VillageAgent) {
  exitMovieMode();
  lastClickedAgentId.value = agent.id;
  engine?.followAgent(agent.id);
}

onMounted(() => {
  void fetchSoulDirectorMode();
  document.addEventListener('click', onDocumentClick);
  document.addEventListener('keydown', onDocumentKeyDown);
  const win = window as unknown as {
    __albertoSetPaused?: (p: boolean) => void;
    __albertoIsContextLost?: () => boolean;
    __albertoFollowAgent?: (agentId: string | null) => void;
    __albertoGetSceneState?: () => Record<string, unknown>;
    __albertoSetSkyMode?: (mode: string) => void;
    __albertoSetWeatherMode?: (mode: string) => void;
    __albertoSetDramaticSeasons?: (enabled: boolean) => void;
    __albertoSetSoulMode?: (mode: string) => void;
    __albertoSetSoundEnabled?: (enabled: boolean) => void;
    __albertoSetQuality?: (q: string) => void;
    __albertoSetMinimap?: (visible: boolean) => void;
    __albertoSetMovieMode?: (enabled: boolean) => void;
    __albertoTriggerFireDrill?: () => void;
    __albertoResetCamera?: () => void;
    __albertoFocusPreset?: (preset: string) => void;
    __albertoFollowResident?: (residentId: string) => void;
  };
  win.__albertoSetPaused = (p: boolean) => {
    paused.value = p;
    engine?.setPaused(p);
  };
  win.__albertoIsContextLost = () => Boolean(engine?.isContextLost);
  win.__albertoFollowAgent = (agentId: string | null) => {
    exitMovieMode();
    if (agentId) {
      lastClickedAgentId.value = agentId;
    }
    engine?.followAgent(agentId);
  };
  win.__albertoGetSceneState = () => ({
    paused: paused.value,
    skyMode: skyMode.value,
    weatherMode: weatherMode.value,
    dramaticSeasons: dramaticSeasons.value,
    soulMode: soulMode.value,
    soundEnabled: soundEnabled.value,
    quality: quality.value,
    movieMode: movieMode.value,
    showMinimap: showMinimap.value,
    followingAgentId: followingAgentId.value,
    followingResidentId: followingResidentId.value,
    residents: props.residents.map((r) => ({
      id: r.id,
      display_name: r.display_name,
      avatar_color: r.avatar_color ?? '#38bdf8',
      relationship_label: r.relationship_label ?? r.role ?? '',
    })),
  });
  win.__albertoSetSkyMode = (mode: string) => {
    if (!SKY_MODE_CYCLE.includes(mode as SkyMode)) return;
    skyMode.value = mode as SkyMode;
    localStorage.setItem(SKY_MODE_STORAGE_KEY, skyMode.value);
    cityClock.value = resolveCityClock(skyMode.value, new Date(), {
      dramaticSeasons: dramaticSeasons.value,
    });
  };
  win.__albertoSetWeatherMode = (mode: string) => {
    if (!WEATHER_MODE_CYCLE.includes(mode as WeatherMode)) return;
    weatherMode.value = mode as WeatherMode;
    localStorage.setItem(WEATHER_MODE_STORAGE_KEY, weatherMode.value);
  };
  win.__albertoSetDramaticSeasons = (enabled: boolean) => {
    dramaticSeasons.value = Boolean(enabled);
    localStorage.setItem(DRAMATIC_SEASONS_KEY, String(dramaticSeasons.value));
    cityClock.value = resolveCityClock(skyMode.value, new Date(), {
      dramaticSeasons: dramaticSeasons.value,
    });
  };
  win.__albertoSetSoulMode = (mode: string) => {
    if (!SOUL_MODE_CYCLE.includes(mode as SoulDirectorMode)) return;
    soulMode.value = mode as SoulDirectorMode;
    void request('/api/v1/village/soul-director', {
      method: 'PUT',
      body: JSON.stringify({ mode }),
    }).catch(() => undefined);
  };
  win.__albertoSetSoundEnabled = (enabled: boolean) => {
    soundEnabled.value = Boolean(enabled);
    localStorage.setItem(SOUND_ENABLED_STORAGE_KEY, String(soundEnabled.value));
    engine?.setSoundEnabled(soundEnabled.value);
  };
  win.__albertoSetQuality = (q: string) => {
    if (!QUALITY_CYCLE.includes(q as GraphicsQuality)) return;
    quality.value = q as GraphicsQuality;
    localStorage.setItem(QUALITY_STORAGE_KEY, quality.value);
    engine?.setQuality(quality.value);
  };
  win.__albertoSetMinimap = (visible: boolean) => {
    showMinimap.value = Boolean(visible);
    localStorage.setItem(MINIMAP_STORAGE_KEY, String(showMinimap.value));
  };
  win.__albertoSetMovieMode = (enabled: boolean) => {
    if (enabled) {
      if (!movieMode.value) toggleMovieMode();
    } else {
      exitMovieMode();
    }
  };
  win.__albertoTriggerFireDrill = () => triggerFireDrill();
  win.__albertoResetCamera = () => resetCamera();
  win.__albertoFocusPreset = (preset: string) => {
    if (preset === 'overview') focusOverview();
    else if (preset === 'office') focusOffice();
    else if (preset === 'master') focusMaster();
    else if (preset === 'tool-shed') focusToolShed();
    else if (preset === 'floor-0') focusOfficeFloor(0);
    else if (preset === 'floor-1') focusOfficeFloor(1);
    else if (preset === 'floor-2') focusOfficeFloor(2);
    else if (preset === 'floor-3') focusOfficeFloor(3);
    else focusDistrict(preset);
  };
  win.__albertoFollowResident = (residentId: string) => followResident(residentId);
  hudClockTimer = setInterval(() => {
    if (paused.value || document.hidden) return;
    if (skyMode.value !== 'auto' && skyMode.value !== 'realtime') return;
    cityClock.value = resolveCityClock(skyMode.value, new Date(), {
      dramaticSeasons: dramaticSeasons.value,
    });
  }, 1000);
  if (show3D.value) {
    void mountEngine();
  }
});

onUnmounted(() => {
  document.removeEventListener('click', onDocumentClick);
  document.removeEventListener('keydown', onDocumentKeyDown);
  const win = window as unknown as Record<string, unknown>;
  for (const key of [
    '__albertoSetPaused',
    '__albertoIsContextLost',
    '__albertoFollowAgent',
    '__albertoGetSceneState',
    '__albertoSetSkyMode',
    '__albertoSetWeatherMode',
    '__albertoSetDramaticSeasons',
    '__albertoSetSoulMode',
    '__albertoSetSoundEnabled',
    '__albertoSetQuality',
    '__albertoSetMinimap',
    '__albertoSetMovieMode',
    '__albertoTriggerFireDrill',
    '__albertoResetCamera',
    '__albertoFocusPreset',
    '__albertoFollowResident',
  ]) {
    delete win[key];
  }
  if (hudClockTimer) {
    clearInterval(hudClockTimer);
    hudClockTimer = null;
  }
  teardownEngine();
});

// Optional controls hidden via ?hide=… (mobile WebView embed); empty on the normal dashboard.
const embedHide = embedHiddenParts().join(' ');
</script>

<template>
  <div
    ref="wrapEl"
    class="village-3d-wrap"
    :class="{ 'movie-mode': movieMode && show3D && !webglError }"
    :data-hide="embedHide || undefined"
  >
    <!-- 3D WebGL Canvas (only mounted & rendering when show3D is true) -->
    <div
      v-if="show3D && !webglError"
      ref="canvasHost"
      class="canvas-host"
      aria-label="Interactive 3D Agents Village"
    />

    <!-- Cinematic Movie Mode Letterbox, Lower-Third & Subtle Exit -->
    <div v-if="show3D && !webglError" class="movie-overlay" :class="{ active: movieMode }">
      <div class="movie-bar movie-bar-top" aria-hidden="true" />
      <div class="movie-bar movie-bar-bottom" aria-hidden="true" />
      <transition name="movie-caption-fade" mode="out-in">
        <div
          v-if="movieMode && movieShot"
          :key="`${movieShot.kind}:${movieShot.title}`"
          class="movie-lower-third"
          role="status"
          aria-live="polite"
        >
          <div class="movie-caption-title">
            <span v-if="movieShot.kind === 'agent'" class="movie-live-dot" aria-hidden="true" />
            <span>{{ movieShot.title }}</span>
          </div>
          <div class="movie-caption-sub mono">{{ movieShot.subtitle }}</div>
        </div>
      </transition>
    </div>
    <button
      v-if="show3D && !webglError && movieMode"
      type="button"
      class="movie-exit-btn mono"
      title="Exit Movie Mode (Esc or drag camera)"
      @click="exitMovieMode"
    >
      Exit Movie · Esc
    </button>

    <!-- Eco / Hidden-on-Demand Roster View (0% GPU/CPU when 3D is hidden or WebGL unavailable) -->
    <div v-else class="eco-view">
      <div class="eco-header">
        <div class="eco-title">
          <Box :size="16" />
          <strong>3D Village Paused (Eco Mode)</strong>
          <span class="muted">{{ webglError ?? '0% GPU · Click Show 3D anytime' }}</span>
        </div>
        <button
          v-if="!webglError"
          type="button"
          class="hud-btn primary"
          @click="toggle3D"
        >
          <Eye :size="13" />
          <span>Show 3D Village</span>
        </button>
      </div>

      <div class="eco-grid">
        <div
          v-for="agent in agents"
          :key="agent.id"
          class="eco-card"
          :class="{ working: agent.status === 'working', sleeping: agent.status === 'sleeping' || agent.status === 'offline' }"
          @click="emit('select', agent)"
        >
          <div class="eco-card-top">
            <span class="eco-dot" :class="agent.status" />
            <strong class="eco-name">{{ agent.name }}</strong>
            <span class="eco-role mono">{{ agentTypeBadge(agent) }}</span>
          </div>
          <div class="eco-card-sub mono">
            <span>{{ agent.status === 'working' ? 'At Central Office' : agent.status }}</span>
            <button
              v-if="agentTypeKey(agent) !== 'minion' && agentTypeKey(agent) !== 'scout' && agent.category !== 'soul_planner'"
              type="button"
              class="eco-chat-btn"
              @click.stop="emit('chat', agent)"
            >
              Chat
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- Opaque frosted cover until Frame 0 WebGL shaders finish compiling -->
    <div v-if="loading3D" class="loading-cover" aria-live="polite">
      <div class="loading-pill mono">Loading 3D Cybercity…</div>
    </div>

    <!-- Subtle non-blocking pill while outer districts finish staggered mounting -->
    <div
      v-else-if="show3D && !webglError && districtLoad"
      class="district-load-pill mono"
      role="status"
      aria-live="polite"
    >
      Loading districts {{ districtLoad.loaded }}/{{ districtLoad.total }}…
    </div>

    <!-- Floating Hover Tooltip -->
    <div
      v-if="hoverTooltip && show3D"
      class="hover-tip"
      :style="{ left: `${hoverTooltip.x + 14}px`, top: `${hoverTooltip.y - 12}px` }"
    >
      <strong>{{ hoverTooltip.hit.label }}</strong>
      <span v-if="hoverTooltip.hit.subtitle" class="muted mono">{{ hoverTooltip.hit.subtitle }}</span>
      <span v-if="hoverTooltip.hit.type === 'agent'" class="tip-hint">Click to follow · Double-click to chat</span>
      <span v-else-if="hoverTooltip.hit.type === 'resident'" class="tip-hint">Click to follow in 3D</span>
    </div>

    <!-- Top HUD Header (flex layout prevents 481–620px collision between clock & telemetry) -->
    <div class="hud-top-bar">
      <!-- Top-Left Compact Clock, Phase & Season Badge (dot-free) -->
      <div class="hud-badge mono" :class="{ paused: !show3D || paused }">
        <span
          class="hud-clock"
          :title="`10-min seasonal cycle: ${cityClock.daylightMinutes}m day / ${cityClock.nightMinutes}m night`"
        >
          <strong>{{ cityClock.formattedTime }}</strong>
          <span class="hud-phase-season">
            <span class="hud-dot-sep">·</span>
            <span>{{ cityClock.phase.charAt(0).toUpperCase() + cityClock.phase.slice(1) }}</span>
            <span class="hud-dot-sep">·</span>
            <span>{{ cityClock.season.charAt(0).toUpperCase() + cityClock.season.slice(1) }}</span>
          </span>
        </span>
      </div>

      <!-- Top-Right Compact Telemetry & Scene Controls (dot-free badges) -->
      <div class="legend-bar" aria-label="Village telemetry summary">
        <div
          v-for="item in statusLegendItems"
          :key="item.key"
          class="leg-item"
          :class="[item.dot, { 'has-pop': item.agents.length > 0 }]"
          tabindex="0"
        >
          <strong>{{ item.agents.length }}</strong>
          <span>{{ item.label }}</span>
          <div v-if="item.agents.length > 0" class="leg-popover" role="tooltip">
            <div class="leg-popover-card">
              <div class="leg-pop-head">
                <span>{{ item.agents.length }} {{ item.label }}</span>
              </div>
              <template v-for="grp in item.groups" :key="grp.key">
                <div class="leg-pop-group">
                  <span>{{ grp.label }}</span>
                  <span class="mono">{{ grp.agents.length }}</span>
                </div>
                <button
                  v-for="ag in grp.agents"
                  :key="ag.id"
                  type="button"
                  class="leg-pop-row"
                  @click.stop="followFromLegend(ag)"
                >
                  <span class="leg-pop-name">{{ ag.name || ag.id }}</span>
                </button>
              </template>
            </div>
          </div>
        </div>

        <span class="hud-sep" aria-hidden="true" />

        <div v-if="show3D && !webglError" class="scene-menu-wrap">
          <button
            type="button"
            class="hud-btn icon-btn top-icon"
            :class="{ primary: showSceneMenu, 'has-dot': hasSceneOverrides && !showSceneMenu }"
            aria-label="Scene and simulation controls"
            :aria-expanded="showSceneMenu"
            title="Scene & simulation controls (Sky, Weather, Seasons, Soul, Sound, Pause, Radar)"
            @click.stop="toggleSceneMenu"
          >
            <SlidersHorizontal :size="12" />
          </button>

          <div v-if="showSceneMenu" class="scene-popover" @click.stop>
            <div class="zones-section-label">Scene &amp; Simulation</div>
            <div class="scene-row">
              <span class="scene-label">Sky</span>
              <button type="button" class="hud-btn" @click="cycleSkyMode">
                <Sun :size="12" />
                <span>{{ skyMode === 'auto' ? 'Auto' : skyMode.toUpperCase() }}</span>
              </button>
            </div>
            <div class="scene-row">
              <span class="scene-label">Weather</span>
              <button
                type="button"
                class="hud-btn"
                :class="{ primary: weatherMode === 'rain' || weatherMode === 'snow' }"
                @click="cycleWeatherMode"
              >
                <CloudRain :size="12" />
                <span>{{ weatherMode === 'auto' ? 'Auto' : weatherMode.toUpperCase() }}</span>
              </button>
            </div>
            <div class="scene-row">
              <span class="scene-label">Seasons</span>
              <button
                type="button"
                class="hud-btn"
                :class="{ primary: dramaticSeasons }"
                :title="`${cityClock.daylightMinutes}m day / ${cityClock.nightMinutes}m night`"
                @click="toggleDramaticSeasons"
              >
                <span>{{ dramaticSeasons ? 'Dramatic' : 'Standard' }}</span>
              </button>
            </div>
            <div class="scene-row">
              <span class="scene-label">Soul Director</span>
              <button
                type="button"
                class="hud-btn"
                :class="{ primary: soulMode !== 'off' }"
                @click="cycleSoulMode"
              >
                <Sparkles :size="12" />
                <span>{{ soulMode === 'live' ? 'Live' : soulMode === 'events_only' ? 'Events' : 'Off' }}</span>
              </button>
            </div>
            <div class="scene-row">
              <span class="scene-label">Ambient Sound</span>
              <button
                type="button"
                class="hud-btn"
                :class="{ primary: soundEnabled }"
                @click="toggleSound"
              >
                <Volume2 v-if="soundEnabled" :size="12" />
                <VolumeX v-else :size="12" />
                <span>{{ soundEnabled ? 'On' : 'Off' }}</span>
              </button>
            </div>
            <div class="scene-row">
              <span class="scene-label">Animation</span>
              <button
                type="button"
                class="hud-btn"
                :class="{ primary: paused }"
                @click="togglePause"
              >
                <Play v-if="paused" :size="12" />
                <Pause v-else :size="12" />
                <span>{{ paused ? 'Paused' : 'Running' }}</span>
              </button>
            </div>
            <div class="scene-row">
              <span class="scene-label">Quality</span>
              <button
                type="button"
                class="hud-btn"
                :class="{ primary: quality !== 'balanced' }"
                title="Cycle 3D rendering quality (Low / Balanced / High)"
                @click="cycleQuality"
              >
                <span>{{ quality.charAt(0).toUpperCase() + quality.slice(1) }}</span>
              </button>
            </div>
            <div class="scene-row">
              <span class="scene-label">Fire Drill</span>
              <button
                type="button"
                class="hud-btn"
                title="Trigger a temporary rooftop fire drill at Central HQ"
                @click="triggerFireDrill"
              >
                <span>Test</span>
              </button>
            </div>
            <div class="scene-row">
              <span class="scene-label">Radar Map</span>
              <button
                type="button"
                class="hud-btn"
                :class="{ primary: showMinimap }"
                @click="toggleMinimap"
              >
                <MapIcon :size="12" />
                <span>{{ showMinimap ? 'On' : 'Off' }}</span>
              </button>
            </div>
          </div>
        </div>

        <button
          v-if="show3D && !webglError"
          type="button"
          class="hud-btn icon-btn top-icon"
          aria-label="Reset camera view"
          title="Reset camera view"
          @click="resetCamera"
        >
          <RotateCcw :size="12" />
        </button>

        <button
          type="button"
          class="hud-btn icon-btn top-icon toggle-3d-btn"
          :aria-label="show3D ? 'Hide 3D canvas (eco mode)' : 'Show 3D Village'"
          :title="show3D ? 'Hide 3D canvas (0% GPU eco mode)' : 'Show 3D Village'"
          @click="toggle3D"
        >
          <EyeOff v-if="show3D" :size="12" />
          <Eye v-else :size="12" />
        </button>
      </div>
    </div>

    <!-- Live City Soul & Event Ticker -->
    <div
      v-if="show3D && !webglError && villageWs.tickerItems.value.length > 0"
      class="city-ticker mono"
      aria-live="polite"
    >
      <span class="ticker-dot" />
      <span class="ticker-text">{{ villageWs.tickerItems.value[0].text }}</span>
    </div>

    <!-- Bottom-Left Camera Presets (compact single-row + Zones popover) -->
    <div v-if="show3D && !webglError" class="cam-bar" aria-label="Camera presets">
      <button type="button" class="hud-btn" title="Wide city overview" @click="focusOverview">
        City
      </button>
      <button type="button" class="hud-btn" title="Focus Office Campus HQ (default)" @click="focusOffice">
        Office
      </button>
      <button
        type="button"
        class="hud-btn"
        :class="{ primary: followingAgentId === 'master' }"
        title="Follow & orbit around Master Agent"
        @click="focusMaster"
      >
        Master
      </button>
      <div class="zones-menu-wrap">
        <button
          type="button"
          class="hud-btn"
          :class="{ primary: showZonesMenu }"
          :aria-expanded="showZonesMenu"
          title="Jump to office floors, city districts, and family residents"
          @click.stop="toggleZonesMenu"
        >
          Zones ▾
        </button>
        <div v-if="showZonesMenu" class="zones-popover" @click="showZonesMenu = false">
          <div class="zones-section-label">Central HQ</div>
          <div class="zones-grid zones-floors">
            <button type="button" class="hud-btn floor-btn" title="Ground Floor · Minions" @click="focusOfficeFloor(0)">G</button>
            <button type="button" class="hud-btn floor-btn" title="1st Floor · Bots" @click="focusOfficeFloor(1)">1F</button>
            <button type="button" class="hud-btn floor-btn" title="2nd Floor · Office Café & Play" @click="focusOfficeFloor(2)">2F</button>
            <button type="button" class="hud-btn floor-btn" title="3rd Floor · Master Penthouse" @click="focusOfficeFloor(3)">3F</button>
          </div>
          <div class="zones-grid">
            <button type="button" class="hud-btn" title="Tool Shed Workshop" @click="focusToolShed">Tool Shed</button>
            <button type="button" class="hud-btn" title="Fire Station Emergency Bay" @click="focusDistrict('fire-station')">Fire Station</button>
            <button type="button" class="hud-btn" @click="focusPostOffice">Post Office</button>
            <button type="button" class="hud-btn" @click="focusMemoryLibrary">Library</button>
          </div>

          <div class="zones-section-label">Core Districts</div>
          <div class="zones-grid">
            <button type="button" class="hud-btn" @click="focusBots">Bots</button>
            <button type="button" class="hud-btn" @click="focusMinions">Minions</button>
            <button type="button" class="hud-btn" @click="focusScoutTown">Scouts</button>
            <button type="button" class="hud-btn" title="Artisan Quarter · Helpers & MCP Hub" @click="focusArtisanQuarter">Toolworks</button>
            <button type="button" class="hud-btn" @click="focusRiversideBots">Riverside</button>
          </div>

          <div class="zones-section-label">Parks &amp; Leisure</div>
          <div class="zones-grid">
            <button type="button" class="hud-btn" @click="focusCentralPark">Park</button>
            <button type="button" class="hud-btn" @click="focusZoo">Zoo</button>
            <button type="button" class="hud-btn" @click="focusNightMarket">Market</button>
            <button type="button" class="hud-btn" @click="focusTechCoffeeLab">Coffee Lab</button>
            <button type="button" class="hud-btn" @click="focusZenGarden">Zen Garden</button>
            <button type="button" class="hud-btn" @click="focusObservatory">Observatory</button>
            <button type="button" class="hud-btn" @click="focusCyberGym">Neon Dojo</button>
            <button type="button" class="hud-btn" @click="focusMusicPlaza">Neon Stage</button>
            <button type="button" class="hud-btn" @click="focusRiverPier">River Pier</button>
            <button type="button" class="hud-btn" @click="focusFarmlands">Farmlands</button>
          </div>

          <div class="zones-section-label">Residents</div>
          <div class="zones-residents" data-testid="cyber-city-residents">
            <button type="button" class="hud-btn" @click="focusFamilyCity">Homevale</button>
            <button
              v-for="r in residents"
              :key="r.id"
              type="button"
              class="hud-btn resident-chip"
              :title="`Follow ${r.display_name} (${r.relationship_label || r.role})`"
              @click="followResident(r.id)"
            >
              <span class="resident-dot" :style="{ background: r.avatar_color || '#38bdf8' }" />
              <span>{{ r.display_name }}</span>
            </button>
          </div>
        </div>
      </div>
      <button
        type="button"
        class="hud-btn"
        :class="{ primary: movieMode }"
        title="Cinematic Movie Mode (M) — letterbox, smooth orbits & live agent cuts"
        @click="toggleMovieMode"
      >
        <Film :size="12" />
        <span>{{ movieMode ? 'Movie On' : 'Movie' }}</span>
      </button>
      <button
        v-if="activeFollowResident"
        type="button"
        class="hud-btn primary"
        title="Stop following resident"
        @click="followResident(activeFollowResident.id)"
      >
        <span>Following {{ activeFollowResident.display_name }} ×</span>
      </button>
      <button
        v-else-if="activeFollowAgent && activeFollowAgent.id !== 'master'"
        type="button"
        class="hud-btn"
        :class="{ primary: followingAgentId === activeFollowAgent.id }"
        :title="followingAgentId === activeFollowAgent.id ? 'Stop following villager' : `Follow ${activeFollowAgent.name}`"
        @click="toggleFollowAgent(activeFollowAgent.id)"
      >
        <span>
          {{
            followingAgentId === activeFollowAgent.id
              ? `Following ${activeFollowAgent.name} ×`
              : `Follow ${activeFollowAgent.name}`
          }}
        </span>
      </button>
    </div>

    <!-- Interactive Mini-Map / Compass (toggleable via Radar button) -->
    <div
      v-if="show3D && !webglError && showMinimap && minimap"
      class="minimap-card"
      title="Click anywhere on radar to fly camera there"
    >
      <div class="minimap-head mono">
        <span>CYBER CITY RADAR</span>
        <span
          class="compass-n"
          :style="{ transform: `rotate(${(-minimap.cameraYaw * 180) / Math.PI}deg)` }"
          title="North compass"
        >
          N↑
        </span>
      </div>
      <svg
        class="minimap-svg"
        viewBox="0 0 160 100"
        role="img"
        aria-label="Interactive Cyber City mini-map"
        @click="onMinimapClick"
      >
        <!-- Feeding & Branching Tributary Streams (live spline-derived) -->
        <path
          v-for="trib in minimapTribPaths"
          :key="trib.id"
          :d="trib.d"
          fill="none"
          stroke="#38BDF8"
          stroke-width="1.9"
          stroke-linecap="round"
          stroke-linejoin="round"
          stroke-opacity="0.58"
        />
        <!-- Winding Cyber River (live spline-derived) -->
        <path
          :d="minimapRiverPath"
          fill="none"
          stroke="#38BDF8"
          stroke-width="3.6"
          stroke-linecap="round"
          stroke-linejoin="round"
          stroke-opacity="0.72"
        />
        <!-- Main roads, Hydro Dam curved access road & bridges -->
        <line :x1="mapX(-106)" :y1="mapZ(0)" :x2="mapX(232)" :y2="mapZ(0)" class="mm-road" stroke-width="2.6" />
        <line :x1="mapX(98.0)" :y1="mapZ(-5.0)" :x2="mapX(98.0)" :y2="mapZ(40.0)" class="mm-road" stroke-width="1.4" />
        <line :x1="mapX(-38)" :y1="mapZ(-8.2)" :x2="mapX(64)" :y2="mapZ(-8.2)" class="mm-road" stroke-width="1.6" />
        <line :x1="mapX(-60)" :y1="mapZ(8.6)" :x2="mapX(148)" :y2="mapZ(8.6)" class="mm-road" stroke-width="1.6" />
        <line :x1="mapX(112)" :y1="mapZ(-4.2)" :x2="mapX(158)" :y2="mapZ(-4.2)" class="mm-road" stroke-width="1.3" />
        <path :d="minimapHydroRoadPath" fill="none" class="mm-road" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round" />
        <line :x1="mapX(146)" :y1="mapZ(0)" :x2="mapX(146)" :y2="mapZ(8.6)" class="mm-road" stroke-width="1.3" />
        <line :x1="mapX(-14.2)" :y1="mapZ(-8.2)" :x2="mapX(-14.2)" :y2="mapZ(8.6)" class="mm-road" stroke-width="1.4" />
        <line :x1="mapX(13.2)" :y1="mapZ(-8.2)" :x2="mapX(13.2)" :y2="mapZ(8.6)" class="mm-road" stroke-width="1.4" />
        <line :x1="mapX(56.0)" :y1="mapZ(-8.2)" :x2="mapX(56.0)" :y2="mapZ(24.0)" class="mm-road" stroke-width="1.4" />
        <line :x1="mapX(-20.0)" :y1="mapZ(8.6)" :x2="mapX(-20.0)" :y2="mapZ(26.0)" class="mm-road" stroke-width="1.4" />
        <line :x1="mapX(171.0)" :y1="mapZ(1.6)" :x2="mapX(171.0)" :y2="mapZ(14.0)" class="mm-road" stroke-width="1.4" />
        <line :x1="mapX(155.0)" :y1="mapZ(14.0)" :x2="mapX(187.0)" :y2="mapZ(14.0)" class="mm-road" stroke-width="1.4" />
        <!-- 4 Arched & Cable-Stayed River Bridges -->
        <line
          v-for="br in minimapBridges"
          :key="br.id"
          :x1="br.x1"
          :y1="br.y1"
          :x2="br.x2"
          :y2="br.y2"
          class="mm-bridge"
          stroke-width="2.1"
          stroke-linecap="round"
        />
        <!-- Cyber Hydroelectric Dam & Powerhouse -->
        <rect
          :x="mapX(hydroDamSpec.x - 5.5)"
          :y="mapZ(hydroDamSpec.z - 2.2)"
          :width="mapX(hydroDamSpec.x + 12.0) - mapX(hydroDamSpec.x - 5.5)"
          :height="mapZ(hydroDamSpec.z + 4.8) - mapZ(hydroDamSpec.z - 2.2)"
          fill="rgba(34, 211, 238, 0.32)"
          stroke="#22D3EE"
          stroke-width="0.75"
          rx="1.2"
        />
        <!-- Harbor Heights Satellite Township -->
        <rect :x="mapX(89.0)" :y="mapZ(-14.3)" :width="mapX(107.0) - mapX(89.0)" :height="mapZ(-4.7) - mapZ(-14.3)" fill="rgba(16, 185, 129, 0.28)" stroke="#10B981" stroke-width="0.6" rx="1.2" />
        <!-- Riverside Farmlands (SW Wheat Fields, SE Windmill Farmstead & East Irrigated Rice Paddies) -->
        <rect :x="mapX(-34.0)" :y="mapZ(59.2)" :width="mapX(-10.0) - mapX(-34.0)" :height="mapZ(66.2) - mapZ(59.2)" fill="rgba(132, 204, 22, 0.30)" stroke="#84CC16" stroke-width="0.6" rx="1.2" />
        <rect :x="mapX(36.0)" :y="mapZ(56.5)" :width="mapX(60.0) - mapX(36.0)" :height="mapZ(67.5) - mapZ(56.5)" fill="rgba(132, 204, 22, 0.32)" stroke="#84CC16" stroke-width="0.65" rx="1.2" />
        <rect :x="mapX(79.5)" :y="mapZ(42.5)" :width="mapX(91.5) - mapX(79.5)" :height="mapZ(54.5) - mapZ(42.5)" fill="rgba(74, 222, 128, 0.32)" stroke="#4ADE80" stroke-width="0.65" rx="1.2" />
        <!-- Irrigation Waterwheel & Aqueduct indicator -->
        <line :x1="mapX(78.6)" :y1="mapZ(43.2)" :x2="mapX(84.2)" :y2="mapZ(44.2)" stroke="#38BDF8" stroke-width="1.1" stroke-linecap="round" />
        <!-- Key districts & landmarks -->
        <rect :x="mapX(21.0)" :y="mapZ(-6.8)" :width="mapX(28.0) - mapX(21.0)" :height="mapZ(-2.0) - mapZ(-6.8)" class="mm-office" rx="1.5" />
        <rect :x="mapX(34.8)" :y="mapZ(-7.0)" :width="mapX(40.8) - mapX(34.8)" :height="mapZ(-2.8) - mapZ(-7.0)" fill="rgba(239, 68, 68, 0.35)" stroke="#EF4444" stroke-width="0.7" rx="1.2" />
        <rect :x="mapX(-63.0)" :y="mapZ(-13.3)" :width="mapX(-45.0) - mapX(-63.0)" :height="mapZ(-3.7) - mapZ(-13.3)" fill="rgba(245, 158, 11, 0.35)" stroke="#F59E0B" stroke-width="0.7" rx="1.5" />
        <rect :x="mapX(154.5)" :y="mapZ(8.5)" :width="mapX(187.5) - mapX(154.5)" :height="mapZ(19.5) - mapZ(8.5)" fill="rgba(20, 184, 166, 0.32)" stroke="#14B8A6" stroke-width="0.8" rx="1.5" />
        <rect :x="mapX(-34.0)" :y="mapZ(24.0)" :width="mapX(-6.0) - mapX(-34.0)" :height="mapZ(39.0) - mapZ(24.0)" class="mm-minions" rx="1.5" />
        <rect :x="mapX(-64.0)" :y="mapZ(24.75)" :width="mapX(-44.0) - mapX(-64.0)" :height="mapZ(37.25) - mapZ(24.75)" class="mm-minions" rx="1.5" />
        <rect :x="mapX(4.0)" :y="mapZ(25.0)" :width="mapX(32.0) - mapX(4.0)" :height="mapZ(42.0) - mapZ(25.0)" fill="rgba(34, 197, 94, 0.3)" stroke="#22C55E" stroke-width="0.7" rx="1.5" />
        <rect :x="mapX(8.0)" :y="mapZ(10.75)" :width="mapX(28.0) - mapX(8.0)" :height="mapZ(21.25) - mapZ(10.75)" fill="rgba(74, 222, 128, 0.22)" rx="1.5" />
        <rect :x="mapX(44.0)" :y="mapZ(22.0)" :width="mapX(68.0) - mapX(44.0)" :height="mapZ(39.0) - mapZ(22.0)" class="mm-bots" rx="1.5" />
        <rect :x="mapX(88.0)" :y="mapZ(20.25)" :width="mapX(108.0) - mapX(88.0)" :height="mapZ(32.75) - mapZ(20.25)" class="mm-bots" rx="1.5" />
        <rect :x="mapX(-88.0)" :y="mapZ(2.2)" :width="mapX(-68.0) - mapX(-88.0)" :height="mapZ(13.8) - mapZ(2.2)" fill="rgba(168, 85, 247, 0.35)" stroke="#A855F7" stroke-width="0.7" rx="1.5" />
        <rect :x="mapX(-30.2)" :y="mapZ(2.7)" :width="mapX(-24.8) - mapX(-30.2)" :height="mapZ(6.8) - mapZ(2.7)" fill="rgba(56, 189, 248, 0.35)" stroke="#38BDF8" stroke-width="0.7" rx="1" />
        <rect :x="mapX(102.0)" :y="mapZ(1.9)" :width="mapX(128.0) - mapX(102.0)" :height="mapZ(7.4) - mapZ(1.9)" fill="rgba(245, 158, 11, 0.35)" stroke="#F59E0B" stroke-width="0.7" rx="1.5" />
        <!-- Option A Outer-District Venues -->
        <rect :x="mapX(-81.0)" :y="mapZ(-7.2)" :width="mapX(-75.0) - mapX(-81.0)" :height="mapZ(-3.2) - mapZ(-7.2)" fill="rgba(245, 158, 11, 0.32)" stroke="#F59E0B" stroke-width="0.6" rx="1" />
        <rect :x="mapX(119.0)" :y="mapZ(-14.0)" :width="mapX(129.0) - mapX(119.0)" :height="mapZ(-6.8) - mapZ(-14.0)" fill="rgba(52, 211, 153, 0.32)" stroke="#34D399" stroke-width="0.6" rx="1" />
        <rect :x="mapX(141.2)" :y="mapZ(-13.8)" :width="mapX(148.8) - mapX(141.2)" :height="mapZ(-7.8) - mapZ(-13.8)" fill="rgba(56, 189, 248, 0.32)" stroke="#38BDF8" stroke-width="0.6" rx="1" />
        <rect :x="mapX(133.8)" :y="mapZ(3.0)" :width="mapX(140.2) - mapX(133.8)" :height="mapZ(6.6) - mapZ(3.0)" fill="rgba(34, 211, 238, 0.32)" stroke="#22D3EE" stroke-width="0.6" rx="1" />
        <rect :x="mapX(126.5)" :y="mapZ(16.5)" :width="mapX(137.5) - mapX(126.5)" :height="mapZ(24.5) - mapZ(16.5)" fill="rgba(236, 72, 153, 0.32)" stroke="#EC4899" stroke-width="0.6" rx="1" />
        <rect :x="mapX(82.2)" :y="mapZ(11.5)" :width="mapX(87.4) - mapX(82.2)" :height="mapZ(17.5) - mapZ(11.5)" fill="rgba(56, 189, 248, 0.32)" stroke="#38BDF8" stroke-width="0.6" rx="1" />
        <text :x="mapX(171.0)" :y="mapZ(7.2)" font-size="6.5" class="mm-label" text-anchor="middle" font-family="monospace">SCOUT</text>
        <text :x="mapX(-78.0)" :y="mapZ(10.0)" font-size="6.8" class="mm-label" text-anchor="middle" font-family="monospace">LIB</text>
        <text :x="mapX(115.0)" :y="mapZ(6.2)" font-size="6.8" class="mm-label" text-anchor="middle" font-family="monospace">HOME</text>
        <text :x="mapX(18.0)" :y="mapZ(35.0)" font-size="7.5" class="mm-label" text-anchor="middle" font-family="monospace">ZOO</text>
        <text :x="mapX(24.5)" :y="mapZ(-8.5)" font-size="7.2" class="mm-label" text-anchor="middle" font-family="monospace">HQ</text>
        <text :x="mapX(37.8)" :y="mapZ(-8.5)" font-size="6.2" class="mm-label" text-anchor="middle" font-family="monospace">FIRE</text>
        <text :x="mapX(-54.0)" :y="mapZ(-7.0)" font-size="6.8" class="mm-label" text-anchor="middle" font-family="monospace">HELP</text>
        <text :x="mapX(98.0)" :y="mapZ(28.0)" font-size="6.8" class="mm-label" text-anchor="middle" font-family="monospace">RIVER</text>
        <text :x="mapX(hydroDamSpec.x + 3.0)" :y="mapZ(hydroDamSpec.z - 4.0)" font-size="6.5" class="mm-label" text-anchor="middle" font-family="monospace">DAM</text>
        <text :x="mapX(48.0)" :y="mapZ(63.8)" font-size="6.5" class="mm-label" text-anchor="middle" font-family="monospace">FARM</text>
        <!-- Live agent dots (click any dot to follow that agent) -->
        <circle
          v-for="a in minimap.agents"
          :key="a.id"
          :cx="mapX(a.x)"
          :cy="mapZ(a.z)"
          :r="a.kind === 'master' ? 3.5 : 2.6"
          class="mm-agent"
          :class="[a.status, { followed: followingAgentId === a.id }]"
          @click.stop="toggleFollowAgent(a.id)"
        >
          <title>{{ a.name }} ({{ a.status }}) · Click to follow</title>
        </circle>
        <!-- Current camera focus reticle -->
        <circle :cx="mapX(minimap.cameraTarget.x)" :cy="mapZ(minimap.cameraTarget.z)" r="4.5" class="mm-cam" />
      </svg>
    </div>
  </div>
</template>

<style scoped>
.village-3d-wrap {
  position: relative;
  container-type: inline-size;
  width: 100%;
  height: 100%;
  min-height: 460px;
  background: var(--bg-canvas);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  overflow: hidden;
}
/* Movie Mode: hide HUD, slide in 2.39:1 letterbox bars & lower-third caption */
.village-3d-wrap.movie-mode .hud-top-bar,
.village-3d-wrap.movie-mode .city-ticker,
.village-3d-wrap.movie-mode .cam-bar,
.village-3d-wrap.movie-mode .minimap-card,
.village-3d-wrap.movie-mode .hover-tip {
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.45s ease;
}
.hud-top-bar,
.city-ticker,
.cam-bar,
.minimap-card {
  transition: opacity 0.4s ease;
}
.movie-overlay {
  position: absolute;
  inset: 0;
  pointer-events: none;
  z-index: 18;
  overflow: hidden;
}
.movie-bar {
  position: absolute;
  left: 0;
  right: 0;
  height: clamp(28px, 10%, 72px);
  background: #000;
  transition: transform 0.65s cubic-bezier(0.22, 1, 0.36, 1);
}
.movie-bar-top {
  top: 0;
  transform: translateY(-100%);
}
.movie-bar-bottom {
  bottom: 0;
  transform: translateY(100%);
}
.movie-overlay.active .movie-bar-top,
.movie-overlay.active .movie-bar-bottom {
  transform: translateY(0);
}
.movie-lower-third {
  position: absolute;
  left: clamp(20px, 4vw, 48px);
  bottom: calc(clamp(28px, 10%, 72px) + 18px);
  display: flex;
  flex-direction: column;
  gap: 2px;
  text-shadow: 0 2px 14px rgba(0, 0, 0, 0.85);
}
.movie-caption-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: clamp(16px, 2.2vw, 24px);
  font-weight: 600;
  letter-spacing: 0.02em;
  color: rgba(255, 255, 255, 0.94);
}
.movie-caption-sub {
  font-size: 11px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: rgba(255, 255, 255, 0.72);
}
.movie-live-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #38bdf8;
  box-shadow: 0 0 10px #38bdf8;
}
.movie-caption-fade-enter-active,
.movie-caption-fade-leave-active {
  transition: opacity 0.5s ease, transform 0.5s ease;
}
.movie-caption-fade-enter-from {
  opacity: 0;
  transform: translateY(6px);
}
.movie-caption-fade-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}
.movie-exit-btn {
  position: absolute;
  top: calc(clamp(28px, 10%, 72px) + 12px);
  right: 16px;
  z-index: 19;
  padding: 5px 10px;
  border: 1px solid rgba(255, 255, 255, 0.22);
  border-radius: 999px;
  background: rgba(10, 12, 18, 0.55);
  backdrop-filter: blur(8px);
  color: rgba(255, 255, 255, 0.72);
  font-size: 11px;
  cursor: pointer;
  opacity: 0.55;
  transition: opacity 0.2s ease, background 0.2s ease;
}
.movie-exit-btn:hover {
  opacity: 1;
  background: rgba(10, 12, 18, 0.82);
  color: #fff;
}
.district-load-pill {
  position: absolute;
  bottom: 52px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 16;
  padding: 4px 10px;
  border-radius: 999px;
  background: var(--bg-glass);
  border: 1px solid var(--border-subtle);
  backdrop-filter: blur(8px);
  color: var(--text-muted);
  font-size: 11px;
  pointer-events: none;
}
.canvas-host {
  width: 100%;
  height: 100%;
  background: var(--village-sky-backdrop);
  cursor: grab;
}
.canvas-host:active {
  cursor: grabbing;
}
.eco-view {
  width: 100%;
  height: 100%;
  padding: 40px var(--space-3) var(--space-3);
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}
.eco-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-3);
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
}
.eco-title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--text-sm);
}
.eco-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: var(--space-3);
}
.eco-card {
  padding: 10px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  transition: border-color var(--transition-fast), background var(--transition-fast);
}
.eco-card:hover {
  border-color: var(--border-strong);
  background: var(--bg-elevated);
}
.eco-card.working {
  border-color: var(--status-working);
}
.eco-card.sleeping {
  opacity: 0.72;
}
.eco-card-top {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.eco-dot {
  width: 8px;
  height: 8px;
  border-radius: var(--radius-full);
  background: var(--status-offline);
  flex-shrink: 0;
}
.eco-dot.online { background: var(--status-online); }
.eco-dot.working { background: var(--status-working); }
.eco-dot.input_required { background: var(--status-approval); }
.eco-name {
  font-size: var(--text-sm);
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.eco-role {
  font-size: 0.6875rem;
  color: var(--text-secondary);
}
.eco-card-sub {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 11px;
  color: var(--text-secondary);
}
.eco-chat-btn {
  padding: 2px 8px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-primary);
  font-size: 11px;
  cursor: pointer;
}
.eco-chat-btn:hover {
  border-color: var(--border-strong);
  background: var(--bg-elevated-hover);
}
.loading-cover {
  position: absolute;
  inset: 0;
  z-index: 12;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--bg-canvas, var(--bg-surface));
}
.loading-pill {
  padding: 8px 14px;
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  font-size: 12px;
  color: var(--text-secondary);
}
.hover-tip {
  position: absolute;
  z-index: 15;
  pointer-events: none;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 6px 10px;
  border-radius: var(--radius-sm);
  background: color-mix(in srgb, var(--bg-surface) 88%, transparent);
  backdrop-filter: blur(10px);
  border: 1px solid var(--accent-primary);
  box-shadow: var(--shadow-md);
  font-size: 12px;
  max-width: 220px;
}
.tip-hint {
  font-size: 0.6875rem;
  color: var(--text-secondary);
}
.hud-top-bar {
  position: absolute;
  top: 8px;
  left: 8px;
  right: 8px;
  z-index: 11;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
  pointer-events: none;
}
.hud-badge {
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
  gap: 5px;
  min-height: 26px;
  padding: 0 9px;
  border-radius: var(--radius-sm);
  background: color-mix(in srgb, var(--bg-surface) 82%, transparent);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--highlight-top), var(--shadow-sm);
  font-size: 0.6875rem;
  font-weight: 500;
  letter-spacing: 0.02em;
  line-height: 1;
  color: var(--text-primary);
  pointer-events: none;
}
.hud-badge.paused {
  opacity: 0.72;
}
.hud-phase-season {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.hud-clock {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--text-secondary);
  font-variant-numeric: tabular-nums;
}
.hud-clock strong {
  color: var(--text-primary);
  font-weight: 600;
}
.hud-dot-sep {
  opacity: 0.45;
}
.cam-bar {
  position: absolute;
  bottom: var(--space-3);
  left: var(--space-3);
  z-index: 20;
  display: inline-flex;
  flex-wrap: wrap;
  max-width: calc(100% - 24px);
  align-items: center;
  gap: 4px;
  padding: 3px 5px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: color-mix(in srgb, var(--bg-surface) 78%, transparent);
  backdrop-filter: blur(10px);
  -webkit-backdrop-filter: blur(10px);
  box-shadow: var(--shadow-sm);
}

.zones-menu-wrap,
.scene-menu-wrap {
  position: relative;
}

.zones-popover {
  position: absolute;
  bottom: calc(100% + 8px);
  left: 0;
  width: 276px;
  max-height: calc(100cqh - 96px);
  overflow-y: auto;
  padding: 10px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  box-shadow: var(--highlight-top), var(--shadow-md);
  display: flex;
  flex-direction: column;
  gap: 8px;
  z-index: 30;
}

.scene-popover {
  position: absolute;
  top: calc(100% + 8px);
  right: 0;
  width: 224px;
  max-height: calc(100cqh - 96px);
  overflow-y: auto;
  padding: 10px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  box-shadow: var(--highlight-top), var(--shadow-md);
  display: flex;
  flex-direction: column;
  gap: 6px;
  z-index: 30;
}

.scene-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.scene-label {
  font-size: 11px;
  color: var(--text-secondary);
}

.zones-residents {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.resident-chip {
  gap: 5px;
}

.resident-dot {
  width: 7px;
  height: 7px;
  border-radius: var(--radius-full);
  flex-shrink: 0;
}

.zones-section-label {
  font-size: 0.6875rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text-secondary);
}

.zones-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 4px;
}

.zones-grid .hud-btn {
  justify-content: center;
  white-space: nowrap;
}

.zones-floors {
  grid-template-columns: repeat(4, 1fr);
}

.city-ticker {
  position: absolute;
  left: var(--space-3);
  bottom: 46px;
  z-index: 9;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: min(380px, calc(100% - 160px));
  padding: 3px 8px;
  border-radius: var(--radius-sm);
  background: color-mix(in srgb, var(--bg-surface) 72%, transparent);
  border: 1px solid var(--border-subtle);
  color: var(--text-secondary);
  font-size: 0.6875rem;
  backdrop-filter: blur(8px);
  pointer-events: none;
}

.ticker-dot {
  width: 5px;
  height: 5px;
  border-radius: var(--radius-full);
  background: var(--accent-primary);
  flex-shrink: 0;
}

.ticker-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.legend-bar {
  margin-left: auto;
  max-width: 100%;
  min-width: 0;
  pointer-events: auto;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 4px;
  min-height: 26px;
  padding: 2px 6px;
  background: color-mix(in srgb, var(--bg-surface) 82%, transparent);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  box-shadow: var(--highlight-top), var(--shadow-sm);
  font-size: 0.6875rem;
  line-height: 1;
  color: var(--text-secondary);
}
.hud-sep {
  width: 1px;
  height: 11px;
  background: var(--border-subtle);
  flex-shrink: 0;
}
.leg-item {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 3px;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
  padding: 2px 4px;
  border-radius: var(--radius-sm);
  cursor: default;
}
.leg-item.has-pop:hover,
.leg-item.has-pop:focus-within {
  background: color-mix(in srgb, var(--bg-elevated) 85%, transparent);
  color: var(--text-primary);
}
.leg-item strong {
  color: var(--text-primary);
  font-weight: 600;
}
.leg-popover {
  position: absolute;
  top: 100%;
  right: 0;
  padding-top: 6px;
  z-index: 40;
  opacity: 0;
  visibility: hidden;
  pointer-events: none;
  transform: translateY(-2px);
  transition: opacity 120ms ease, transform 120ms ease, visibility 120ms ease;
}
.leg-item.has-pop:hover .leg-popover,
.leg-item.has-pop:focus-within .leg-popover {
  opacity: 1;
  visibility: visible;
  pointer-events: auto;
  transform: translateY(0);
}
.leg-popover-card {
  min-width: 170px;
  max-width: 240px;
  max-height: 240px;
  overflow-y: auto;
  padding: 6px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background: color-mix(in srgb, var(--bg-surface) 94%, transparent);
  backdrop-filter: blur(12px);
  box-shadow: var(--shadow-md);
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.leg-pop-head {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 2px 5px 5px;
  margin-bottom: 2px;
  border-bottom: 1px solid var(--border-subtle);
  font-size: 0.6875rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--text-secondary);
}
.leg-pop-group {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 6px 2px;
  font-size: 0.6875rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text-secondary);
  opacity: 0.85;
}
.leg-pop-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  padding: 4px 6px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-primary);
  font-size: 11px;
  text-align: left;
  cursor: pointer;
}
.leg-pop-row:hover {
  background: color-mix(in srgb, var(--accent-primary) 14%, transparent);
}
.leg-pop-name {
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.leg-pop-role {
  font-size: 10px;
  color: var(--text-secondary);
  flex-shrink: 0;
}
.leg-item.working strong { color: var(--status-working); }
.leg-item.hitl strong { color: var(--status-approval); }
.leg-item.online strong { color: var(--text-primary); }
.leg-item.offline { opacity: 0.78; }
.hud-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 7px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: color-mix(in srgb, var(--bg-elevated) 84%, transparent);
  color: var(--text-primary);
  font-size: 11px;
  font-weight: 500;
  cursor: pointer;
  transition: border-color var(--transition-fast), background var(--transition-fast), transform 120ms ease;
}
.hud-btn.icon-btn {
  position: relative;
  padding: 4px 5px;
}
.hud-btn.top-icon {
  padding: 3px;
  border-color: transparent;
  background: transparent;
  color: var(--text-secondary);
}
.hud-btn.top-icon:hover {
  border-color: var(--border-subtle);
  background: color-mix(in srgb, var(--bg-elevated) 90%, transparent);
  color: var(--text-primary);
}
.hud-btn.top-icon.primary {
  border-color: var(--accent-primary);
  background: var(--accent-primary);
  color: var(--text-on-accent);
}
.hud-btn.has-dot::after {
  content: '';
  position: absolute;
  top: 2px;
  right: 2px;
  width: 5px;
  height: 5px;
  border-radius: var(--radius-full);
  background: var(--accent-primary);
}
.hud-btn:hover {
  border-color: var(--border-strong);
  background: var(--bg-elevated-hover);
}
.hud-btn:active {
  transform: translateY(1px);
}
.hud-btn.primary {
  background: var(--accent-primary);
  border-color: var(--accent-primary);
  color: var(--text-on-accent);
}
.floor-group {
  display: inline-flex;
  align-items: center;
  gap: 2px;
}
.floor-btn {
  padding: 3px 5px;
  font-size: 0.6875rem;
}
.minimap-card {
  position: absolute;
  bottom: var(--space-3);
  right: var(--space-3);
  z-index: 10;
  width: 176px;
  padding: 6px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: color-mix(in srgb, var(--bg-surface) 84%, transparent);
  backdrop-filter: blur(10px);
  box-shadow: var(--shadow-md);
}
.minimap-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 0.6875rem;
  letter-spacing: 0.04em;
  color: var(--text-secondary);
  margin-bottom: 4px;
  padding: 0 2px;
}
.compass-n {
  display: inline-block;
  color: var(--accent-primary);
  font-weight: 700;
  transition: transform 150ms linear;
}
.minimap-svg {
  display: block;
  width: 100%;
  height: 102px;
  border-radius: 4px;
  border: 1px solid var(--border-subtle);
  background: color-mix(in srgb, var(--bg-canvas) 92%, var(--bg-surface));
  cursor: crosshair;
}
.mm-bridge {
  stroke: var(--text-secondary);
}
.mm-label {
  fill: var(--text-primary);
  font-weight: 600;
  opacity: 0.85;
  pointer-events: none;
}
.mm-road {
  stroke: var(--border-strong);
  stroke-linecap: round;
}
.mm-office {
  fill: color-mix(in srgb, var(--status-working) 28%, transparent);
  stroke: var(--status-working);
  stroke-width: 1;
}
.mm-minions {
  fill: color-mix(in srgb, var(--accent-primary) 22%, transparent);
  stroke: var(--accent-primary);
  stroke-width: 1;
}
.mm-bots {
  fill: color-mix(in srgb, var(--status-working) 20%, transparent);
  stroke: var(--status-working);
  stroke-width: 1;
}
.mm-venue { fill: var(--status-approval); }
.mm-pool { fill: var(--status-working); }
.mm-agent { stroke: var(--bg-canvas); stroke-width: 0.8; cursor: pointer; }
.mm-agent.followed { stroke: var(--accent-primary); stroke-width: 1.5; }
.mm-agent.online { fill: var(--status-online); }
.mm-agent.working { fill: var(--status-working); }
.mm-agent.input_required { fill: var(--status-approval); }
.mm-agent.sleeping,
.mm-agent.offline { fill: var(--status-offline); }
.mm-cam {
  fill: none;
  stroke: var(--accent-primary);
  stroke-width: 1.3;
  stroke-dasharray: 2 2;
}
/* Embed mode (?hide=...) — see src/embed/useEmbedOptions.ts */
[data-hide] .toggle-3d-btn,
[data-hide~='badge'] .hud-badge,
[data-hide~='legend'] .legend-bar .leg-item,
[data-hide~='legend'] .legend-bar .hud-sep,
[data-hide~='controls'] .legend-bar .hud-btn,
[data-hide~='controls'] .legend-bar .hud-sep,
[data-hide~='controls'] .legend-bar .scene-menu-wrap,
[data-hide~='controls'] .movie-exit-btn,
[data-hide~='controls'] .movie-lower-third,
[data-hide~='camera'] .cam-bar,
[data-hide~='minimap'] .minimap-card,
[data-hide~='toolshed'] .tool-shed-hud {
  display: none !important;
}
@container (max-width: 620px) {
  .hud-phase-season {
    display: none;
  }
}
@container (max-width: 480px) {
  .hud-badge {
    display: none;
  }
  .zones-menu-wrap {
    position: static;
  }
  .zones-popover {
    left: 0;
    width: min(276px, calc(100cqw - 24px));
    max-height: 210px;
  }
  .minimap-card {
    bottom: 84px;
    width: 144px;
  }
  .minimap-svg {
    height: 86px;
  }
}
@media (max-width: 900px) {
  .village-3d-wrap {
    min-height: 0;
  }
}
@media (max-width: 540px) {
  .hud-top-bar {
    top: var(--space-2);
    left: var(--space-2);
    right: var(--space-2);
  }
  .legend-bar {
    padding: 3px 6px;
    gap: 4px;
  }
  .legend-bar .hud-btn {
    padding: 3px 6px;
    font-size: 0.6875rem;
  }
  .legend-bar .leg-item {
    font-size: 0.6875rem;
  }
}
</style>

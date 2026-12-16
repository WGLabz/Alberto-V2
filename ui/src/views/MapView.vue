<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue';
import { useRoute } from 'vue-router';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import {
  Car,
  Bike,
  Footprints,
  Home,
  MapPin,
  Navigation,
  Plus,
  Route,
  Save,
  Search,
  Trash2,
  X,
} from 'lucide-vue-next';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import { useApi } from '@/composables/useApi';
import { useAuthStore } from '@/stores/auth';
import { useUiStore } from '@/stores/ui';

export interface SavedPlace {
  id: string;
  name: string;
  aliases: string[];
  lat: number | null;
  lon: number | null;
  pinned: boolean;
  address: string;
  category: string;
  is_default_origin: boolean;
  pin_source: string;
  scope: string;
  owner_id: string;
  summary: string;
  updated_at: string;
}

interface SearchMatch {
  label: string;
  name: string;
  lat: number;
  lon: number;
  country: string;
}

interface TrafficSection {
  start_index: number;
  end_index: number;
  category: string;
  magnitude: number;
  delay_minutes: number;
}

interface RoutePreview {
  origin: { label: string; lat: number; lon: number };
  destination: { label: string; lat: number; lon: number };
  profile: string;
  provider?: string;
  live_traffic?: boolean;
  traffic_status?: 'light' | 'moderate' | 'heavy';
  traffic_sections?: TrafficSection[];
  distance_km: number;
  duration_minutes: number;
  no_traffic_minutes?: number;
  traffic_delay_minutes?: number;
  geometry: [number, number][];
  key_steps: string[];
}

const { request } = useApi();
const route = useRoute();
const auth = useAuthStore();
const ui = useUiStore();
const isEmbed = computed(() => Boolean(route.meta.embed));

const mapEl = ref<HTMLDivElement | null>(null);
let map: L.Map | null = null;
const markers = new Map<string, L.Marker>();
let draftMarker: L.Marker | null = null;
let routeGroup: L.FeatureGroup | null = null;
let trafficLayer: L.TileLayer | null = null;

const places = ref<SavedPlace[]>([]);
const orsConfigured = ref(false);
const liveTrafficConfigured = ref(false);
const showTrafficLayer = ref(false);
const loading = ref(true);
const saving = ref(false);

const activeTab = ref<'saved' | 'unpinned'>('saved');
const scopeFilter = ref<'all' | 'household' | 'personal'>('all');

// Search state
const searchQuery = ref('');
const searching = ref(false);
const searchResults = ref<SearchMatch[]>([]);

// Editor state (null id = creating new pin, non-null = editing existing place)
const editingId = ref<string | null>(null);
const editorOpen = ref(false);
const attachingUnpinnedId = ref<string | null>(null);
const formName = ref('');
const formAliases = ref('');
const formAddress = ref('');
const formCategory = ref('other');
const formVisibility = ref<'household' | 'personal'>('household');
const formDefaultOrigin = ref(false);
const formLat = ref<number | null>(null);
const formLon = ref<number | null>(null);

// Route preview state
const routeOriginId = ref<string>('');
const routeDestId = ref<string>('');
const routeProfile = ref<'driving-car' | 'foot-walking' | 'cycling-regular'>('driving-car');
const routing = ref(false);
const routePreview = ref<RoutePreview | null>(null);
const stepsExpanded = ref(false);

const pinnedPlaces = computed(() => places.value.filter((p) => p.pinned));
const unpinnedPlaces = computed(() => places.value.filter((p) => !p.pinned));

const filteredSavedPlaces = computed(() =>
  pinnedPlaces.value.filter((p) => {
    if (scopeFilter.value === 'household') return p.scope === 'global';
    if (scopeFilter.value === 'personal') return p.scope !== 'global';
    return true;
  }),
);

const defaultOriginPlace = computed(
  () =>
    pinnedPlaces.value.find((p) => p.is_default_origin) ??
    pinnedPlaces.value.find((p) => p.name.toLowerCase() === 'home') ??
    pinnedPlaces.value[0] ??
    null,
);

function makePinIcon(category: string, isDefault: boolean, isDraft = false): L.DivIcon {
  const cls = isDraft
    ? 'alberto-pin alberto-pin--draft'
    : isDefault
      ? 'alberto-pin alberto-pin--home'
      : `alberto-pin alberto-pin--${category}`;
  return L.divIcon({
    className: 'alberto-pin-wrap',
    html: `<span class="${cls}"></span>`,
    iconSize: [22, 22],
    iconAnchor: [11, 11],
  });
}

function clearDraftMarker(): void {
  if (draftMarker && map) {
    map.removeLayer(draftMarker);
  }
  draftMarker = null;
}

function setDraftMarker(lat: number, lon: number): void {
  if (!map) return;
  if (draftMarker) {
    draftMarker.setLatLng([lat, lon]);
    return;
  }
  draftMarker = L.marker([lat, lon], {
    icon: makePinIcon('other', false, true),
    draggable: true,
  }).addTo(map);
  draftMarker.on('dragend', () => {
    if (!draftMarker) return;
    const pos = draftMarker.getLatLng();
    formLat.value = Number(pos.lat.toFixed(6));
    formLon.value = Number(pos.lng.toFixed(6));
  });
}

function syncMapMarkers(): void {
  if (!map) return;
  for (const m of markers.values()) {
    map.removeLayer(m);
  }
  markers.clear();

  for (const place of pinnedPlaces.value) {
    if (place.lat === null || place.lon === null) continue;
    const canEdit = !(auth.isChild && place.scope === 'global');
    const marker = L.marker([place.lat, place.lon], {
      icon: makePinIcon(place.category, place.is_default_origin),
      draggable: canEdit,
      title: place.name,
    }).addTo(map);
    marker.bindTooltip(
      place.is_default_origin ? `${place.name} (Default Origin)` : place.name,
      { direction: 'top', offset: [0, -10] },
    );
    marker.on('click', () => {
      openEditPlace(place);
    });
    marker.on('dragend', async () => {
      const pos = marker.getLatLng();
      try {
        const updated = await request<SavedPlace>(
          `/api/v1/places/${encodeURIComponent(place.id)}`,
          {
            method: 'PATCH',
            body: JSON.stringify({
              lat: Number(pos.lat.toFixed(6)),
              lon: Number(pos.lng.toFixed(6)),
            }),
          },
        );
        const idx = places.value.findIndex((p) => p.id === place.id);
        if (idx >= 0) places.value[idx] = updated;
        if (editingId.value === place.id) {
          formLat.value = updated.lat;
          formLon.value = updated.lon;
        }
        ui.showToast(`Moved "${place.name}"`, 'success');
      } catch (err) {
        ui.showToast(`Failed to move pin: ${String(err)}`, 'danger');
        if (place.lat !== null && place.lon !== null) {
          marker.setLatLng([place.lat, place.lon]);
        }
      }
    });
    markers.set(place.id, marker);
  }
}

function syncTrafficLayer(): void {
  if (!map) return;
  if (trafficLayer) {
    map.removeLayer(trafficLayer);
    trafficLayer = null;
  }
  if (!liveTrafficConfigured.value || !showTrafficLayer.value || !auth.accessToken) return;
  const tok = encodeURIComponent(auth.accessToken);
  trafficLayer = L.tileLayer(`/api/v1/places/traffic-tiles/{z}/{x}/{y}.png?token=${tok}`, {
    maxZoom: 19,
    opacity: 0.78,
    zIndex: 20,
    attribution: 'Traffic &copy; TomTom',
  }).addTo(map);
}

function toggleTrafficLayer(): void {
  showTrafficLayer.value = !showTrafficLayer.value;
  syncTrafficLayer();
}

async function loadPlaces(): Promise<void> {
  loading.value = true;
  try {
    const res = await request<{
      items: SavedPlace[];
      default_origin_id: string | null;
      ors_configured: boolean;
      live_traffic_configured?: boolean;
    }>('/api/v1/places?include_unpinned=true');
    places.value = res.items;
    orsConfigured.value = res.ors_configured;
    liveTrafficConfigured.value = Boolean(res.live_traffic_configured);
    syncTrafficLayer();
    if (!routeOriginId.value && res.default_origin_id) {
      routeOriginId.value = res.default_origin_id;
    }
    syncMapMarkers();
    if (map && pinnedPlaces.value.length > 0 && !routePreview.value) {
      const def = defaultOriginPlace.value;
      if (def && def.lat !== null && def.lon !== null) {
        map.setView([def.lat, def.lon], 13);
      }
    }
  } catch (err) {
    ui.showToast(`Failed to load places: ${String(err)}`, 'danger');
  } finally {
    loading.value = false;
  }
}

function openNewPin(lat: number, lon: number, name = '', address = ''): void {
  editingId.value = attachingUnpinnedId.value;
  if (attachingUnpinnedId.value) {
    const existing = places.value.find((p) => p.id === attachingUnpinnedId.value);
    formName.value = existing?.name ?? name;
    formAliases.value = existing?.aliases.join(', ') ?? '';
    formAddress.value = address || existing?.address || '';
    formCategory.value = existing?.category || 'other';
    formVisibility.value = existing?.scope === 'global' ? 'household' : 'personal';
    formDefaultOrigin.value = existing?.is_default_origin ?? false;
    attachingUnpinnedId.value = null;
  } else {
    formName.value = name;
    formAliases.value = '';
    formAddress.value = address;
    formCategory.value = name.toLowerCase() === 'home' ? 'home' : 'other';
    formVisibility.value = auth.isChild ? 'personal' : 'household';
    formDefaultOrigin.value = pinnedPlaces.value.length === 0;
  }
  formLat.value = Number(lat.toFixed(6));
  formLon.value = Number(lon.toFixed(6));
  editorOpen.value = true;
  setDraftMarker(formLat.value, formLon.value);
}

function openEditPlace(place: SavedPlace): void {
  clearDraftMarker();
  attachingUnpinnedId.value = null;
  editingId.value = place.id;
  formName.value = place.name;
  formAliases.value = place.aliases.join(', ');
  formAddress.value = place.address;
  formCategory.value = place.category || 'other';
  formVisibility.value = place.scope === 'global' ? 'household' : 'personal';
  formDefaultOrigin.value = place.is_default_origin;
  formLat.value = place.lat;
  formLon.value = place.lon;
  editorOpen.value = true;
  if (map && place.lat !== null && place.lon !== null) {
    map.flyTo([place.lat, place.lon], Math.max(map.getZoom(), 14), { duration: 0.4 });
  }
}

function startPinningUnpinned(place: SavedPlace): void {
  attachingUnpinnedId.value = place.id;
  editorOpen.value = false;
  ui.showToast(`Click anywhere on the map to pin "${place.name}"`, 'info');
}

function pinAtMapCenter(): void {
  const center = map?.getCenter();
  openNewPin(center?.lat ?? 18.5204, center?.lng ?? 73.8567);
}

function handleMapClick(lat: number, lon: number): void {
  if (editorOpen.value && editingId.value) {
    formLat.value = Number(lat.toFixed(6));
    formLon.value = Number(lon.toFixed(6));
    const existingMarker = markers.get(editingId.value);
    if (existingMarker) {
      existingMarker.setLatLng([formLat.value, formLon.value]);
    } else {
      setDraftMarker(formLat.value, formLon.value);
    }
    return;
  }
  openNewPin(lat, lon);
}
function closeEditor(): void {
  editorOpen.value = false;
  editingId.value = null;
  clearDraftMarker();
  syncMapMarkers();
}

async function savePlace(): Promise<void> {
  const name = formName.value.trim();
  if (!name) {
    ui.showToast('Place name is required', 'danger');
    return;
  }
  const aliases = formAliases.value
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
  const payload = {
    name,
    lat: formLat.value,
    lon: formLon.value,
    aliases,
    address: formAddress.value.trim(),
    category: formCategory.value,
    visibility: auth.isChild ? 'personal' : formVisibility.value,
    is_default_origin: formDefaultOrigin.value,
  };
  saving.value = true;
  try {
    if (editingId.value) {
      await request<SavedPlace>(`/api/v1/places/${encodeURIComponent(editingId.value)}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
      });
      ui.showToast(`Updated "${name}"`, 'success');
    } else {
      await request<SavedPlace>('/api/v1/places', {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      ui.showToast(`Saved "${name}"`, 'success');
    }
    closeEditor();
    await loadPlaces();
  } catch (err) {
    ui.showToast(`Save failed: ${String(err)}`, 'danger');
  } finally {
    saving.value = false;
  }
}

async function deletePlace(place: SavedPlace): Promise<void> {
  try {
    await request(`/api/v1/places/${encodeURIComponent(place.id)}`, { method: 'DELETE' });
    ui.showToast(`Deleted "${place.name}"`, 'success');
    if (editingId.value === place.id) closeEditor();
    if (routeOriginId.value === place.id) routeOriginId.value = '';
    if (routeDestId.value === place.id) routeDestId.value = '';
    await loadPlaces();
  } catch (err) {
    ui.showToast(`Delete failed: ${String(err)}`, 'danger');
  }
}

async function runSearch(): Promise<void> {
  const q = searchQuery.value.trim();
  if (!q) {
    searchResults.value = [];
    return;
  }
  searching.value = true;
  try {
    const res = await request<{ matches: SearchMatch[] }>(
      `/api/v1/places/search?q=${encodeURIComponent(q)}&limit=5`,
    );
    searchResults.value = res.matches;
    if (res.matches.length === 0) {
      ui.showToast(`No results for "${q}"`, 'info');
    }
  } catch (err) {
    ui.showToast(`Search failed: ${String(err)}`, 'danger');
  } finally {
    searching.value = false;
  }
}

function selectSearchMatch(m: SearchMatch): void {
  searchResults.value = [];
  if (map) {
    map.flyTo([m.lat, m.lon], 15, { duration: 0.5 });
  }
  openNewPin(m.lat, m.lon, m.name, m.label);
}

function drawRouteWithTraffic(res: RoutePreview): void {
  if (!map) return;
  if (routeGroup) {
    map.removeLayer(routeGroup);
    routeGroup = null;
  }
  if (res.geometry.length === 0) return;

  const group = L.featureGroup();
  const baseColor = res.live_traffic ? '#5FA878' : '#D97757';
  L.polyline(res.geometry, {
    color: baseColor,
    weight: 5,
    opacity: 0.9,
  }).addTo(group);

  for (const sec of res.traffic_sections ?? []) {
    const start = Math.max(0, sec.start_index);
    const end = Math.min(res.geometry.length - 1, sec.end_index);
    if (end <= start) continue;
    const segCoords = res.geometry.slice(start, end + 1);
    const segColor = sec.magnitude >= 3 ? '#E06C65' : '#E5A93B';
    const segLine = L.polyline(segCoords, {
      color: segColor,
      weight: 6,
      opacity: 0.96,
    }).addTo(group);
    const label =
      sec.delay_minutes > 0
        ? `${sec.category} · +${sec.delay_minutes} min`
        : `${sec.category} · slow traffic`;
    segLine.bindTooltip(label, { sticky: true });
  }

  group.addTo(map);
  routeGroup = group;
  map.fitBounds(group.getBounds(), { padding: [36, 36] });
}

function clearRoute(): void {
  routePreview.value = null;
  stepsExpanded.value = false;
  if (routeGroup && map) {
    map.removeLayer(routeGroup);
  }
  routeGroup = null;
}

async function computeRoute(): Promise<void> {
  if (!routeDestId.value) {
    ui.showToast('Select a destination place first', 'info');
    return;
  }
  routing.value = true;
  try {
    const res = await request<RoutePreview>('/api/v1/places/route', {
      method: 'POST',
      body: JSON.stringify({
        origin_place_id: routeOriginId.value || null,
        destination_place_id: routeDestId.value,
        profile: routeProfile.value,
      }),
    });
    routePreview.value = res;
    drawRouteWithTraffic(res);
  } catch (err) {
    ui.showToast(`Route preview failed: ${String(err)}`, 'danger');
  } finally {
    routing.value = false;
  }
}

function routeFromHomeTo(place: SavedPlace): void {
  if (!place.pinned) return;
  routeOriginId.value = defaultOriginPlace.value?.id ?? '';
  routeDestId.value = place.id;
  void computeRoute();
}

watch(
  () => [formLat.value, formLon.value],
  ([lat, lon]) => {
    if (editorOpen.value && !editingId.value && lat !== null && lon !== null) {
      setDraftMarker(lat, lon);
    }
  },
);

watch(
  () => route.query,
  () => {
    if (map) {
      applyDeepLinkQuery();
    }
  },
);

async function computeRouteFromCoords(
  oLat: number,
  oLon: number,
  dLat: number,
  dLon: number,
  profile: string,
): Promise<void> {
  routing.value = true;
  try {
    const res = await request<RoutePreview>('/api/v1/places/route', {
      method: 'POST',
      body: JSON.stringify({
        origin_lat: oLat,
        origin_lon: oLon,
        destination_lat: dLat,
        destination_lon: dLon,
        profile,
      }),
    });
    routePreview.value = res;
    drawRouteWithTraffic(res);
  } catch (err) {
    ui.showToast(`Route preview failed: ${String(err)}`, 'danger');
  } finally {
    routing.value = false;
  }
}

function applyDeepLinkQuery(): void {
  const q = route.query;
  const oLat = Number(q.o_lat);
  const oLon = Number(q.o_lon);
  const dLat = Number(q.d_lat);
  const dLon = Number(q.d_lon);
  if (
    Number.isFinite(oLat) &&
    Number.isFinite(oLon) &&
    Number.isFinite(dLat) &&
    Number.isFinite(dLon) &&
    q.o_lat !== undefined &&
    q.d_lat !== undefined
  ) {
    const prof = String(q.profile || 'driving-car');
    if (prof === 'driving-car' || prof === 'foot-walking' || prof === 'cycling-regular') {
      routeProfile.value = prof;
    }
    void computeRouteFromCoords(oLat, oLon, dLat, dLon, prof);
    return;
  }
  const lat = Number(q.lat);
  const lon = Number(q.lon);
  if (Number.isFinite(lat) && Number.isFinite(lon) && q.lat !== undefined && q.lon !== undefined) {
    clearRoute();
    const label = typeof q.label === 'string' ? q.label : '';
    if (map) {
      map.setView([lat, lon], 15);
    }
    openNewPin(lat, lon, label.split(',')[0]?.trim() ?? '', label);
  }
}

onMounted(() => {
  if (mapEl.value) {
    map = L.map(mapEl.value, {
      center: [18.5204, 73.8567],
      zoom: 12,
      zoomControl: true,
    });
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      className: 'alberto-osm-tiles',
      attribution: '&copy; OpenStreetMap contributors',
    }).addTo(map);
    map.on('click', (e: L.LeafletMouseEvent) => {
      handleMapClick(e.latlng.lat, e.latlng.lng);
    });
  }
  void loadPlaces().then(() => {
    applyDeepLinkQuery();
  });
});

onUnmounted(() => {
  if (map) {
    map.remove();
    map = null;
  }
});
</script>

<template>
  <div class="map-view" :class="{ 'map-view--embed': isEmbed }">
    <aside class="map-sidebar">
      <div class="sidebar-header">
        <div>
          <h2 class="sidebar-title">Saved Places</h2>
          <p class="sidebar-sub">Graph places used by Maps Bot</p>
        </div>
        <BaseButton size="sm" variant="primary" @click="pinAtMapCenter">
          <Plus :size="14" />
          Pin
        </BaseButton>
      </div>

      <div class="tab-bar">
        <button
          class="tab-btn"
          :class="{ active: activeTab === 'saved' }"
          @click="activeTab = 'saved'"
        >
          Saved ({{ pinnedPlaces.length }})
        </button>
        <button
          class="tab-btn"
          :class="{ active: activeTab === 'unpinned' }"
          @click="activeTab = 'unpinned'"
        >
          Unpinned ({{ unpinnedPlaces.length }})
        </button>
      </div>

      <div v-if="activeTab === 'saved'" class="scope-pills">
        <button
          v-for="f in (['all', 'household', 'personal'] as const)"
          :key="f"
          class="scope-pill"
          :class="{ active: scopeFilter === f }"
          @click="scopeFilter = f"
        >
          {{ f === 'all' ? 'All' : f === 'household' ? 'Household' : 'Personal' }}
        </button>
      </div>

      <div class="place-list">
        <div v-if="loading" class="empty-hint">Loading places…</div>

        <template v-else-if="activeTab === 'saved'">
          <div v-if="filteredSavedPlaces.length === 0" class="empty-hint">
            Click anywhere on the map or search above to pin Home, Office, or frequent places.
          </div>
          <div
            v-for="place in filteredSavedPlaces"
            :key="place.id"
            class="place-item"
            :class="{ selected: editingId === place.id }"
            @click="openEditPlace(place)"
          >
            <div class="place-row">
              <div class="place-name-wrap">
                <Home v-if="place.is_default_origin || place.category === 'home'" :size="14" class="pin-ico home" />
                <MapPin v-else :size="14" class="pin-ico" />
                <span class="place-name">{{ place.name }}</span>
              </div>
              <div class="place-actions" @click.stop>
                <button
                  v-if="orsConfigured && defaultOriginPlace && defaultOriginPlace.id !== place.id"
                  class="icon-btn"
                  title="Preview route from Home"
                  @click="routeFromHomeTo(place)"
                >
                  <Route :size="13" />
                </button>
                <button
                  v-if="!(auth.isChild && place.scope === 'global')"
                  class="icon-btn danger"
                  title="Delete place"
                  @click="deletePlace(place)"
                >
                  <Trash2 :size="13" />
                </button>
              </div>
            </div>
            <div class="place-meta">
              <BaseBadge v-if="place.is_default_origin" variant="accent">Default Origin</BaseBadge>
              <BaseBadge variant="neutral">{{ place.scope === 'global' ? 'Household' : 'Personal' }}</BaseBadge>
              <span v-if="place.aliases.length" class="alias-text">
                {{ place.aliases.join(', ') }}
              </span>
            </div>
            <div v-if="place.address" class="place-addr">{{ place.address }}</div>
          </div>
        </template>

        <template v-else>
          <div v-if="unpinnedPlaces.length === 0" class="empty-hint">
            No unpinned Graph places. Places mentioned in chat without coordinates appear here.
          </div>
          <div v-for="place in unpinnedPlaces" :key="place.id" class="place-item">
            <div class="place-row">
              <span class="place-name">{{ place.name }}</span>
              <BaseButton size="sm" variant="secondary" @click="startPinningUnpinned(place)">
                <MapPin :size="12" />
                Pin on map
              </BaseButton>
            </div>
            <div v-if="place.summary" class="place-addr">{{ place.summary }}</div>
          </div>
        </template>
      </div>

      <!-- Place Editor Panel -->
      <div v-if="editorOpen" class="editor-panel">
        <div class="editor-head">
          <strong>{{ editingId ? 'Edit Place' : 'Save Pin' }}</strong>
          <button class="icon-btn" @click="closeEditor"><X :size="14" /></button>
        </div>
        <label class="field">
          <span>Name</span>
          <input v-model="formName" class="txt-input" placeholder="e.g. Home, Office, Gym" />
        </label>
        <label class="field">
          <span>Aliases (comma separated)</span>
          <input v-model="formAliases" class="txt-input" placeholder="e.g. work, desk" />
        </label>
        <label class="field">
          <span>Address / Note</span>
          <input v-model="formAddress" class="txt-input" placeholder="Optional address" />
        </label>
        <div class="field-row">
          <label class="field">
            <span>Category</span>
            <select v-model="formCategory" class="txt-input">
              <option value="home">Home</option>
              <option value="work">Work</option>
              <option value="school">School</option>
              <option value="errand">Errand</option>
              <option value="other">Other</option>
            </select>
          </label>
          <label class="field">
            <span>Visibility</span>
            <select v-model="formVisibility" class="txt-input" :disabled="auth.isChild">
              <option value="household">Household</option>
              <option value="personal">Personal</option>
            </select>
          </label>
        </div>
        <div class="coords-line">
          <span>Coords:</span>
          <code>{{ formLat !== null && formLon !== null ? `${formLat}, ${formLon}` : 'Click map to set' }}</code>
        </div>
        <label class="check-row">
          <input v-model="formDefaultOrigin" type="checkbox" />
          <span>Use as Default Origin (Home)</span>
        </label>
        <div class="editor-actions">
          <BaseButton size="sm" variant="ghost" @click="closeEditor">Cancel</BaseButton>
          <BaseButton
            size="sm"
            variant="primary"
            :disabled="saving || (auth.isChild && Boolean(editingId) && formVisibility === 'household')"
            @click="savePlace"
          >
            <Save :size="13" />
            {{ saving ? 'Saving…' : 'Save' }}
          </BaseButton>
        </div>
      </div>
    </aside>

    <section class="map-stage">
      <!-- Floating Search Bar -->
      <div class="map-topbar">
        <div class="topbar-row">
          <form class="search-box" @submit.prevent="runSearch">
            <Search :size="15" class="search-ico" />
            <input
              v-model="searchQuery"
              class="search-input"
              placeholder="Search address or landmark (biased near Home)…"
            />
            <BaseButton size="sm" variant="secondary" type="submit" :disabled="searching">
              {{ searching ? '…' : 'Search' }}
            </BaseButton>
          </form>
          <button
            v-if="liveTrafficConfigured"
            class="traffic-toggle"
            :class="{ active: showTrafficLayer }"
            title="Toggle live TomTom traffic flow overlay"
            @click="toggleTrafficLayer"
          >
            <Car :size="13" />
            Traffic
          </button>
        </div>

        <div v-if="searchResults.length > 0" class="search-dropdown">
          <button
            v-for="(m, idx) in searchResults"
            :key="idx"
            class="search-result"
            @click="selectSearchMatch(m)"
          >
            <MapPin :size="13" />
            <span class="result-label">{{ m.label }}</span>
          </button>
        </div>
      </div>

      <!-- Pinning banner -->
      <div v-if="attachingUnpinnedId" class="pin-banner">
        Click on the map to set coordinates for this Graph place.
        <button class="banner-cancel" @click="attachingUnpinnedId = null">Cancel</button>
      </div>

      <!-- Leaflet Map Container -->
      <div ref="mapEl" class="leaflet-canvas" />

      <!-- Floating Route Preview Bar -->
      <div class="route-bar">
        <div class="route-controls">
          <Navigation :size="14" class="route-ico" />
          <select v-model="routeOriginId" class="route-select" aria-label="Origin">
            <option value="">Default Origin (Home)</option>
            <option v-for="p in pinnedPlaces" :key="p.id" :value="p.id">{{ p.name }}</option>
          </select>
          <span class="route-arrow">→</span>
          <select v-model="routeDestId" class="route-select" aria-label="Destination">
            <option value="">Destination…</option>
            <option v-for="p in pinnedPlaces" :key="p.id" :value="p.id">{{ p.name }}</option>
          </select>
          <div class="profile-group">
            <button
              class="prof-btn"
              :class="{ active: routeProfile === 'driving-car' }"
              title="Driving"
              @click="routeProfile = 'driving-car'"
            >
              <Car :size="14" />
            </button>
            <button
              class="prof-btn"
              :class="{ active: routeProfile === 'foot-walking' }"
              title="Walking"
              @click="routeProfile = 'foot-walking'"
            >
              <Footprints :size="14" />
            </button>
            <button
              class="prof-btn"
              :class="{ active: routeProfile === 'cycling-regular' }"
              title="Cycling"
              @click="routeProfile = 'cycling-regular'"
            >
              <Bike :size="14" />
            </button>
          </div>
          <BaseButton size="sm" variant="primary" :disabled="routing || !routeDestId" @click="computeRoute">
            {{ routing ? 'Routing…' : 'Route' }}
          </BaseButton>
          <button v-if="routePreview" class="icon-btn" title="Clear route" @click="clearRoute">
            <X :size="14" />
          </button>
        </div>

        <div v-if="routePreview" class="route-summary">
          <span class="route-stat">
            <strong>{{ routePreview.distance_km }} km</strong> ·
            <strong>{{ routePreview.duration_minutes }} min</strong>
            <span
              v-if="routePreview.live_traffic"
              class="traffic-pill"
              :class="`traffic-pill--${routePreview.traffic_status ?? 'light'}`"
            >
              {{
                (routePreview.traffic_delay_minutes ?? 0) > 0
                  ? `${routePreview.traffic_status ?? 'live'} (+${routePreview.traffic_delay_minutes}m)`
                  : `${routePreview.traffic_status ?? 'light'} traffic`
              }}
            </span>
            <span
              v-if="routePreview.live_traffic && routePreview.no_traffic_minutes !== undefined"
              class="freeflow-note"
            >
              (free-flow {{ routePreview.no_traffic_minutes }} min)
            </span>
            · {{ routePreview.origin.label }} → {{ routePreview.destination.label }}
          </span>
          <button
            v-if="routePreview.key_steps.length"
            class="steps-toggle"
            @click="stepsExpanded = !stepsExpanded"
          >
            {{ stepsExpanded ? 'Hide steps' : `Steps (${routePreview.key_steps.length})` }}
          </button>
        </div>
        <ol v-if="routePreview && stepsExpanded" class="route-steps">
          <li v-for="(s, i) in routePreview.key_steps" :key="i">{{ s }}</li>
        </ol>
      </div>
    </section>
  </div>
</template>

<style scoped>
.map-view {
  display: grid;
  grid-template-columns: 320px 1fr;
  height: calc(100vh - 48px);
  overflow: hidden;
  background: var(--bg-canvas);
}

.map-view--embed {
  height: 100vh;
}

.map-sidebar {
  display: flex;
  flex-direction: column;
  border-right: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  overflow: hidden;
}

.sidebar-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 14px 10px;
  border-bottom: 1px solid var(--border-subtle);
}

.sidebar-title {
  margin: 0;
  font-size: var(--text-base);
  font-weight: 600;
  color: var(--text-primary);
}

.sidebar-sub {
  margin: 2px 0 0;
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.tab-bar {
  display: grid;
  grid-template-columns: 1fr 1fr;
  padding: 8px 12px 0;
  gap: 6px;
}

.tab-btn {
  padding: 6px 8px;
  border-radius: 6px;
  border: 1px solid var(--border-subtle);
  background: transparent;
  color: var(--text-secondary);
  font-size: var(--text-xs);
  font-weight: 500;
  cursor: pointer;
}

.tab-btn.active {
  background: var(--accent-soft);
  border-color: var(--accent-primary);
  color: var(--text-primary);
}

.scope-pills {
  display: flex;
  gap: 6px;
  padding: 8px 12px;
}

.scope-pill {
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid var(--border-subtle);
  background: transparent;
  color: var(--text-secondary);
  font-size: var(--text-2xs);
  cursor: pointer;
}

.scope-pill.active {
  background: var(--bg-elevated);
  color: var(--text-primary);
  border-color: var(--border-strong);
}

.place-list {
  flex: 1;
  overflow-y: auto;
  padding: 4px 12px 12px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.empty-hint {
  font-size: var(--text-xs);
  color: var(--text-secondary);
  padding: 14px 6px;
  line-height: 1.5;
}

.place-item {
  padding: 9px 10px;
  border-radius: 8px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  cursor: pointer;
  transition: border-color 0.15s ease;
}

.place-item:hover,
.place-item.selected {
  border-color: var(--accent-primary);
}

.place-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.place-name-wrap {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.pin-ico {
  color: var(--text-secondary);
  flex-shrink: 0;
}

.pin-ico.home {
  color: var(--accent-primary);
}

.place-name {
  font-size: var(--text-sm);
  font-weight: 600;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.place-actions {
  display: flex;
  gap: 4px;
}

.icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: 5px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
}

.icon-btn:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.icon-btn.danger:hover {
  color: var(--status-danger);
}

.place-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  margin-top: 5px;
}

.alias-text {
  font-size: var(--text-2xs);
  color: var(--text-secondary);
}

.place-addr {
  margin-top: 4px;
  font-size: var(--text-2xs);
  color: var(--text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.editor-panel {
  border-top: 1px solid var(--border-strong);
  padding: 12px;
  background: var(--bg-elevated);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.editor-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: var(--text-sm);
  color: var(--text-primary);
}

.field {
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: var(--text-2xs);
  color: var(--text-secondary);
}

.field-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}

.txt-input {
  padding: 6px 8px;
  border-radius: 6px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-input);
  color: var(--text-primary);
  font-size: var(--text-xs);
  font-family: var(--font-sans);
}

.coords-line {
  display: flex;
  justify-content: space-between;
  font-size: var(--text-2xs);
  color: var(--text-secondary);
}

.coords-line code {
  font-family: var(--font-mono);
  color: var(--text-primary);
}

.check-row {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-xs);
  color: var(--text-primary);
  cursor: pointer;
}

.editor-actions {
  display: flex;
  justify-content: flex-end;
  gap: 6px;
  margin-top: 2px;
}

.map-stage {
  position: relative;
  height: 100%;
  width: 100%;
  overflow: hidden;
}

.leaflet-canvas {
  width: 100%;
  height: 100%;
  z-index: 1;
}

.map-topbar {
  position: absolute;
  top: 12px;
  left: 52px;
  right: 16px;
  max-width: 540px;
  z-index: 500;
}

.topbar-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.search-box {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 6px 5px 10px;
  border-radius: 8px;
  border: 1px solid var(--border-strong);
  background: var(--hud-glass);
  backdrop-filter: blur(10px);
  box-shadow: var(--shadow-md);
}

.traffic-toggle {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 7px 11px;
  border-radius: 8px;
  border: 1px solid var(--border-strong);
  background: var(--hud-glass);
  backdrop-filter: blur(10px);
  color: var(--text-secondary);
  font-size: var(--text-xs);
  font-weight: 600;
  cursor: pointer;
  box-shadow: var(--shadow-md);
  white-space: nowrap;
}

.traffic-toggle.active {
  border-color: var(--status-online);
  color: var(--status-online);
}

.search-ico {
  color: var(--text-secondary);
  flex-shrink: 0;
}

.search-input {
  flex: 1;
  border: none;
  background: transparent;
  color: var(--text-primary);
  font-size: var(--text-xs);
  outline: none;
}

.search-dropdown {
  margin-top: 4px;
  border-radius: 8px;
  border: 1px solid var(--border-strong);
  background: var(--bg-surface);
  box-shadow: var(--shadow-md);
  overflow: hidden;
}

.search-result {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border: none;
  border-bottom: 1px solid var(--border-subtle);
  background: transparent;
  color: var(--text-primary);
  font-size: var(--text-xs);
  text-align: left;
  cursor: pointer;
}

.search-result:last-child {
  border-bottom: none;
}

.search-result:hover {
  background: var(--bg-hover);
}

.result-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pin-banner {
  position: absolute;
  top: 62px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 500;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 7px 14px;
  border-radius: 999px;
  background: var(--accent-primary);
  color: var(--text-on-accent);
  font-size: var(--text-xs);
  font-weight: 500;
  box-shadow: var(--shadow-md);
}

.banner-cancel {
  border: none;
  background: rgba(0, 0, 0, 0.22);
  color: var(--text-on-accent);
  border-radius: 999px;
  padding: 2px 8px;
  font-size: var(--text-2xs);
  cursor: pointer;
}

.route-bar {
  position: absolute;
  bottom: 16px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 500;
  width: min(740px, calc(100% - 32px));
  padding: 8px 12px;
  border-radius: 10px;
  border: 1px solid var(--border-strong);
  background: var(--hud-glass);
  backdrop-filter: blur(12px);
  box-shadow: var(--shadow-md);
}

.route-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.route-ico {
  color: var(--accent-primary);
}

.route-select {
  flex: 1;
  min-width: 130px;
  padding: 5px 8px;
  border-radius: 6px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-primary);
  font-size: var(--text-xs);
}

.route-arrow {
  color: var(--text-secondary);
  font-size: var(--text-xs);
}

.profile-group {
  display: flex;
  border: 1px solid var(--border-subtle);
  border-radius: 6px;
  overflow: hidden;
}

.prof-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 26px;
  border: none;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
}

.prof-btn.active {
  background: var(--accent-soft);
  color: var(--accent-primary);
}

.route-summary {
  margin-top: 7px;
  padding-top: 7px;
  border-top: 1px solid var(--border-subtle);
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: var(--text-xs);
  color: var(--text-primary);
}

.traffic-pill {
  display: inline-block;
  margin: 0 4px;
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent-primary);
  font-size: var(--text-2xs);
  font-weight: 600;
  text-transform: capitalize;
}

.traffic-pill--light {
  background: rgba(95, 168, 120, 0.16);
  color: var(--status-online);
}

.traffic-pill--moderate {
  background: rgba(229, 169, 59, 0.18);
  color: var(--status-approval);
}

.traffic-pill--heavy {
  background: rgba(224, 108, 101, 0.18);
  color: var(--status-danger);
}

.freeflow-note {
  color: var(--text-secondary);
  font-size: var(--text-2xs);
}

.steps-toggle {
  border: none;
  background: transparent;
  color: var(--accent-primary);
  font-size: var(--text-xs);
  cursor: pointer;
}

.route-steps {
  margin: 6px 0 0;
  padding-left: 18px;
  max-height: 130px;
  overflow-y: auto;
  font-size: var(--text-2xs);
  color: var(--text-secondary);
  line-height: 1.5;
}

@media (max-width: 820px) {
  .map-view {
    grid-template-columns: 1fr;
    grid-template-rows: 1fr 280px;
  }
  .map-sidebar {
    order: 2;
    border-right: none;
    border-top: 1px solid var(--border-subtle);
  }
}
</style>

<style>
/* Custom CSS pin icons (no broken Leaflet PNG paths in Vite) */
.alberto-pin-wrap {
  background: transparent;
  border: none;
}
.alberto-pin {
  display: block;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  border: 2.5px solid #ffffff;
  background: #6ba4d9;
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.45);
}
.alberto-pin--home {
  background: #d97757;
  width: 20px;
  height: 20px;
}
.alberto-pin--work {
  background: #5fa878;
}
.alberto-pin--draft {
  background: #e5a93b;
  animation: alberto-pin-pulse 1.2s ease-in-out infinite;
}
@keyframes alberto-pin-pulse {
  0%, 100% { transform: scale(1); }
  50% { transform: scale(1.18); }
}

/* Dark theme OSM base tile styling only (keeps TomTom live traffic colors vivid!) */
:root .alberto-osm-tiles,
[data-theme="dark"] .alberto-osm-tiles {
  filter: invert(100%) hue-rotate(180deg) brightness(92%) contrast(88%);
}
[data-theme="light"] .alberto-osm-tiles {
  filter: none;
}
</style>

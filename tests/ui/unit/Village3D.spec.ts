import { describe, it, expect, beforeAll, beforeEach, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import {
  OFFICE_CENTER,
  OFFICE_DOOR_POS,
  OFFICE_ELEVATOR_POS,
  OFFICE_FLOORS,
  OFFICE_FLOOR_HEIGHT,
  WATER_OBSTACLES,
  buildRoadRoute,
  clampOutOfWater,
  classifyAgentKind,
  computeVillageLayout,
  isInWaterObstacle,
  isInsideBistro,
  isInsideOffice,
  segmentHitsWater,
} from '../../../ui/src/village3d/world/LayoutPlanner';
import {
  disposeSharedTextures,
  getAsphaltRoadTexture,
  resolveTimeOfDay,
  sunPositionForHour,
} from '../../../ui/src/village3d/engine/LightingTheme';
import { VehicleManager } from '../../../ui/src/village3d/entities/VehicleManager';
import { AgentActor } from '../../../ui/src/village3d/entities/AgentActor';
import {
  BISTRO_DOOR_POS,
  BISTRO_SEATS,
  PLAYGROUND_POS,
  PLAYGROUND_SPOTS,
  ROADSIDE_BENCHES,
  computeAnalogClockAngles,
} from '../../../ui/src/village3d/props/CommunityProp';
import Village3DMap from '../../../ui/src/village3d/Village3DMap.vue';

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn() }),
}));

describe('3D Agents Village (Linear Boulevard + Real-Time Sky + Eco Mode)', () => {
  beforeAll(() => {
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null);
  });

  beforeEach(() => {
    localStorage.clear();
    setActivePinia(createPinia());
  });

  it('LayoutPlanner arranges agents along an extensible linear boulevard with shared Workshop', () => {
    const { agentSlots, workshopSlot, halfWidthX } = computeVillageLayout(
      [
        { id: 'master', name: 'Butler Master', role: 'master', status: 'online' },
        { id: 'memory-agent', name: 'Memory Agent', role: 'specialist', category: 'memory', status: 'online' },
        { id: 'browser-agent', name: 'Browser Agent', role: 'specialist', category: 'browser', status: 'working' },
        { id: 'graph-minion', name: 'Graph Minion', role: 'specialist', category: 'minion', status: 'sleeping' },
      ],
      [
        { id: 'calc', name: 'Calculator', lifecycle_status: 'active' },
        { id: 'slug', name: 'Slugify', lifecycle_status: 'active' },
      ],
    );

    const master = agentSlots.get('master');
    expect(master?.kind).toBe('master');
    expect(master?.homePos.z).toBeLessThan(-8); // Grand North estate

    // Bots live in the dedicated Far South-East Bot Colony (x ∈ [26, 50], z > 10), far from Minion Township
    const mem = agentSlots.get('memory-agent');
    const brw = agentSlots.get('browser-agent');
    expect(classifyAgentKind({ id: 'memory-agent', role: 'specialist', category: 'memory' })).toBe('memory');
    expect(classifyAgentKind({ id: 'browser-agent', role: 'specialist', category: 'browser' })).toBe('browser');
    expect(mem!.homePos.x).toBeGreaterThan(26);
    expect(mem!.homePos.z).toBeGreaterThan(10);
    expect(brw!.homePos.x).toBeGreaterThan(26);
    expect(brw!.homePos.z).toBeGreaterThan(10);
    expect(Math.hypot(mem!.homePos.x - brw!.homePos.x, mem!.homePos.z - brw!.homePos.z)).toBeGreaterThan(2.5);

    // 20 Bots all receive unique, non-overlapping plots inside Far East Bot Colony
    const twentyBots = Array.from({ length: 20 }, (_, i) => ({
      id: `bot-${i}`,
      name: `Bot ${i}`,
      role: 'specialist',
      status: 'online',
    }));
    const colonyLayout = computeVillageLayout(twentyBots);
    const coords = twentyBots.map((b) => colonyLayout.agentSlots.get(b.id)!.homePos);
    for (let i = 0; i < coords.length; i++) {
      expect(coords[i].x).toBeGreaterThan(44);
      expect(coords[i].x).toBeLessThan(68);
      expect(coords[i].z).toBeGreaterThan(22);
      expect(coords[i].z).toBeLessThan(39);
      for (let j = i + 1; j < coords.length; j++) {
        expect(Math.hypot(coords[i].x - coords[j].x, coords[i].z - coords[j].z)).toBeGreaterThan(2.2);
      }
    }

    // Minions sit in a linear South-West row; Workshop anchors the South-East boulevard
    const minion = agentSlots.get('graph-minion');
    expect(minion?.kind).toBe('minion');
    expect(minion?.homePos.x).toBeLessThan(0);
    expect(minion?.homePos.z).toBeGreaterThan(3);

    expect(workshopSlot.id).toBe('workshop');
    expect(workshopSlot.kind).toBe('helper');
    expect(workshopSlot.homePos.x).toBeGreaterThan(3);
    expect(workshopSlot.homePos.z).toBeGreaterThan(3);
    expect(halfWidthX).toBeGreaterThanOrEqual(17);
  });

  it('resolveTimeOfDay maps real local clock hours to dawn, day, dusk, and night', () => {
    expect(resolveTimeOfDay('realtime', new Date(2026, 2, 21, 6, 30)).phase).toBe('dawn');
    expect(resolveTimeOfDay('realtime', new Date(2026, 2, 21, 13, 0)).phase).toBe('day');
    expect(resolveTimeOfDay('realtime', new Date(2026, 2, 21, 18, 15)).phase).toBe('dusk');
    expect(resolveTimeOfDay('realtime', new Date(2026, 2, 21, 22, 30)).phase).toBe('night');
    expect(resolveTimeOfDay('dusk').phase).toBe('dusk');

    // Watchtower analog clock hand angles (clockwise negative Z rotation)
    const threeOClock = computeAnalogClockAngles(new Date(2026, 0, 1, 3, 0, 0, 0));
    expect(threeOClock.hourZ).toBeCloseTo(-Math.PI / 2, 5);
    expect(threeOClock.minuteZ).toBeCloseTo(0, 5);
    expect(threeOClock.secondZ).toBeCloseTo(0, 5);

    const sixThirty = computeAnalogClockAngles(new Date(2026, 0, 1, 18, 30, 15, 0));
    expect(sixThirty.minuteZ).toBeCloseTo(-Math.PI - (15 / 3600) * Math.PI * 2, 4);
    expect(sixThirty.secondZ).toBeCloseTo(-Math.PI / 2, 5);
    expect(sixThirty.hourZ).toBeCloseTo(-((6.5 + 15 / 3600) / 12) * Math.PI * 2, 4);
  });

  it('Village3DMap supports on-demand Hide 3D eco roster and emits select/chat', async () => {
    localStorage.setItem('alberto_village_3d_visible_v1', 'false');

    const wrapper = mount(Village3DMap, {
      props: {
        agents: [
          { id: 'master', name: 'Butler Master', role: 'master', status: 'online' },
          { id: 'browser-agent', name: 'Browser Agent', role: 'specialist', category: 'browser', status: 'working' },
          { id: 'graph-minion', name: 'Graph Minion', role: 'specialist', category: 'minion', status: 'sleeping' },
        ],
        helpers: [{ id: 'calc', name: 'Calculator' }],
        pendingAgentIds: new Set<string>(),
      },
      global: {
        stubs: {
          RouterLink: { template: '<a><slot /></a>' },
        },
      },
    });

    expect(wrapper.find('.hud-badge').exists()).toBe(true);
    expect(wrapper.text()).not.toContain('ALBERTO HQ · CYBER CITY');
    expect(wrapper.text()).toContain('1 online');
    expect(wrapper.text()).toContain('1 office');
    expect(wrapper.text()).toContain('1 sleeping');
    expect(wrapper.text()).toContain('3D Village Paused (Eco Mode)');
    expect(wrapper.find('.tool-shed-hud').exists()).toBe(false);

    const cards = wrapper.findAll('.eco-card');
    expect(cards).toHaveLength(3);
    await cards[0].trigger('click');
    expect(wrapper.emitted('select')?.[0]?.[0]).toMatchObject({ id: 'master' });

    const chatBtns = wrapper.findAll('.eco-chat-btn');
    expect(chatBtns).toHaveLength(2);
    await chatBtns[1].trigger('click');
    expect(wrapper.emitted('chat')?.[0]?.[0]).toMatchObject({ id: 'browser-agent' });
  });

  it('buildRoadRoute obeys office boundaries, doorways, and multi-road city grid', () => {
    // Master lives on Uptown Avenue (not behind office!) and routes via Cross Street + Office Gate to East Outskirts Office
    const masterPorch = { x: 10.2, y: 0, z: -9.8 };
    const officeDesk = { x: OFFICE_CENTER.x, y: 0.28, z: OFFICE_CENTER.z - 0.75 };
    const route = buildRoadRoute(masterPorch, officeDesk);
    const usesOfficeDoor = route.some(
      (p) => Math.abs(p.x - OFFICE_DOOR_POS.x) < 0.2 && Math.abs(p.z - OFFICE_DOOR_POS.z) < 0.2,
    );
    expect(OFFICE_CENTER.x).toBeGreaterThan(20); // Office sits on East outskirts of city
    expect(usesOfficeDoor).toBe(true);

    // Entering Bistro indoor chair must pass through Bistro front doorway
    const indoorSeat = BISTRO_SEATS[0];
    expect(isInsideBistro(indoorSeat)).toBe(true);
    const cafeRoute = buildRoadRoute({ x: -8.6, y: 0, z: -1.65 }, indoorSeat);
    const usesBistroDoor = cafeRoute.some(
      (p) => Math.abs(p.x - BISTRO_DOOR_POS.x) < 0.2 && Math.abs(p.z - BISTRO_DOOR_POS.z) < 0.2,
    );
    expect(usesBistroDoor).toBe(true);

    // Minion leaving Avenue 2 (z = 37.4) routes via Avenue 2 (z = 36.2) -> Central Spine (x = -20.0) -> Gate
    const minionAve2Route = buildRoadRoute({ x: -26.8, y: 0, z: 37.4 }, { x: 9.4, y: 0, z: 4.15 });
    expect(minionAve2Route.some((p) => Math.abs(p.x - -20.0) < 0.1 && Math.abs(p.z - 36.2) < 0.1)).toBe(true);
    expect(minionAve2Route.some((p) => Math.abs(p.x - -20.0) < 0.1 && Math.abs(p.z - 8.6) < 0.1)).toBe(true);
  });

  it('connects full story: bicycle leaves dock, parks outside office, and resumes interrupted lunch inside cafe', () => {
    const { agentSlots } = computeVillageLayout([
      { id: 'master', name: 'Butler Master', role: 'master', status: 'online' },
      { id: 'browser-agent', name: 'Browser Agent', role: 'specialist', category: 'browser', status: 'online' },
    ]);
    const slot = agentSlots.get('browser-agent')!;
    const vehicles = new VehicleManager();

    // Initially all 4 vehicles sit in the Mobility Dock
    expect(vehicles.getAll().every((v) => v.zone === 'dock')).toBe(true);

    const actor = new AgentActor(slot, 'Browser Agent', 'dark', vehicles);

    // 1. Agent goes to Bistro for lunch -> picks up bike from dock, rides, parks at Bistro, sits inside on chair
    actor.dispatchToVenue('bistro', 18, 0, false);
    let sawRiding = false;
    for (let i = 0; i < 600; i++) {
      actor.update(0.1, i * 0.1);
      if (actor.currentRidingVehicleId) sawRiding = true;
      if (actor.currentMode === 'at_venue') break;
    }
    expect(sawRiding).toBe(true);
    expect(actor.currentMode).toBe('at_venue');
    expect(actor.isSeated).toBe(true);
    expect(isInsideBistro(actor.currentPosition)).toBe(true);
    // Bike physically left the dock and is parked outside the Bistro!
    const ownedAtCafe = vehicles.getOwnedVehicle('browser-agent');
    expect(ownedAtCafe).not.toBeNull();
    expect(ownedAtCafe!.zone).toBe('bistro');

    // 2. Work arrives mid-lunch -> saves interrupted lunch, grabs parked bike, rides to Office, parks outside Office
    actor.syncState({
      status: 'working',
      isPacketActive: false,
      hasHitl: false,
      label: 'Browser Agent',
      theme: 'dark',
      phase: 'day',
    });
    expect(actor.currentInterruptedActivity?.venue).toBe('bistro');

    for (let i = 0; i < 600; i++) {
      actor.update(0.1, i * 0.1);
      if (actor.currentMode === 'working_office') break;
    }
    expect(actor.currentMode).toBe('working_office');
    expect(actor.isSeated).toBe(true);
    expect(isInsideOffice(actor.currentPosition)).toBe(true);
    // The same bicycle is now physically parked outside Office Campus HQ!
    const ownedAtOffice = vehicles.getOwnedVehicle('browser-agent');
    expect(ownedAtOffice?.id).toBe(ownedAtCafe!.id);
    expect(ownedAtOffice?.zone).toBe('office');

    // 3. Work finishes -> automatically returns to Bistro lunch using the bike parked outside Office!
    actor.syncState({
      status: 'online',
      isPacketActive: false,
      hasHitl: false,
      label: 'Browser Agent',
      theme: 'dark',
      phase: 'day',
    });
    expect(actor.currentMode).toBe('heading_to_venue');

    for (let i = 0; i < 600; i++) {
      actor.update(0.1, i * 0.1);
      if (actor.currentMode === 'at_venue') break;
    }
    expect(actor.currentMode).toBe('at_venue');
    expect(actor.isSeated).toBe(true);
    expect(isInsideBistro(actor.currentPosition)).toBe(true);
    expect(vehicles.getOwnedVehicle('browser-agent')?.zone).toBe('bistro');

    // 4. Persistence round-trip keeps vehicle & actor at their exact last locations
    const savedVehicles = vehicles.serialize();
    const savedActor = actor.serialize();

    const restoredVehicles = new VehicleManager();
    restoredVehicles.hydrate(savedVehicles);
    expect(restoredVehicles.getVehicle(ownedAtCafe!.id)?.zone).toBe('bistro');

    const restoredActor = new AgentActor(slot, 'Browser Agent', 'dark', restoredVehicles);
    restoredActor.hydrate(savedActor);
    expect(restoredActor.currentMode).toBe('at_venue');
    expect(isInsideBistro(restoredActor.currentPosition)).toBe(true);

    actor.dispose();
    restoredActor.dispose();
    vehicles.dispose();
    restoredVehicles.dispose();
  });

  it('physics & clearance: pool sits outside city East, playground sits West, routes never cross water', () => {
    const pool = WATER_OBSTACLES.find((o) => o.id === 'duck-pool')!;
    expect(pool.minZ).toBeGreaterThanOrEqual(3.5); // Generous setback from South Boulevard curb (z=1.62)
    expect(pool.minX).toBeGreaterThan(17); // Pool sits outside city core in East outskirts
    expect(PLAYGROUND_POS.x).toBeLessThan(-17); // Playground sits on opposite West side of city

    const testTrips: Array<[{ x: number; y: number; z: number }, { x: number; y: number; z: number }]> = [
      [{ x: 10.2, y: 0, z: -9.8 }, PLAYGROUND_SPOTS[0]], // Master -> West Playground
      [{ x: -8.6, y: 0, z: -1.65 }, PLAYGROUND_SPOTS[1]], // West Bot -> West Playground
      [{ x: 8.6, y: 0, z: -1.65 }, PLAYGROUND_SPOTS[2]], // East Bot -> West Playground
      [{ x: -4.0, y: 0, z: 2.95 }, BISTRO_SEATS[0]], // Minion -> Bistro indoor chair
      [BISTRO_SEATS[0], { x: OFFICE_CENTER.x - 1.55, y: 0.28, z: OFFICE_CENTER.z - 0.6 }], // Bistro -> Office Desk
    ];

    for (const [start, end] of testTrips) {
      const route = buildRoadRoute(start, end);
      let prev = start;
      for (const wp of route) {
        expect(segmentHitsWater(prev, wp)).toBe(false);
        expect(isInWaterObstacle(wp)).toBe(false);
        prev = wp;
      }
    }

    // Hard physics guard pushes points inside East Duck Pool or Plaza Fountain cleanly outside
    const clampedPool = clampOutOfWater({ x: 21.2, y: 0, z: 5.2 });
    expect(isInWaterObstacle(clampedPool)).toBe(false);
    const clampedFountain = clampOutOfWater({ x: -5.6, y: 0, z: -3.4 });
    expect(isInWaterObstacle(clampedFountain)).toBe(false);
  });

  it('continuity: agent visits East Pool, walks home before sleeping (no teleport), and sits on playground swing', () => {
    const { agentSlots } = computeVillageLayout([
      { id: 'master', name: 'Butler Master', role: 'master', status: 'online' },
      { id: 'memory-agent', name: 'Memory Agent', role: 'specialist', category: 'memory', status: 'online' },
    ]);
    const slot = agentSlots.get('memory-agent')!;
    const vehicles = new VehicleManager();
    const actor = new AgentActor(slot, 'Memory Agent', 'dark', vehicles);

    // Initial sync as online
    actor.syncState({
      status: 'online',
      isPacketActive: false,
      hasHitl: false,
      label: 'Memory Agent',
      theme: 'dark',
      phase: 'day',
    });

    // 1. Visit own home while awake -> enters house (at_home_inside, NOT sleeping), then steps back out onto porch!
    actor.dispatchToVenue('home', 4, undefined, false);
    for (let i = 0; i < 300; i++) {
      actor.update(0.1, i * 0.1);
      if (actor.currentMode === 'at_home_inside') break;
    }
    expect(actor.currentMode).toBe('at_home_inside');
    expect(actor.isActuallySleepingInside).toBe(false);
    expect(actor.mesh.group.visible).toBe(false);
    // After home break timer finishes, agent steps back out onto porch to roam
    for (let i = 0; i < 50; i++) {
      actor.update(0.1, i * 0.1);
    }
    expect(actor.currentMode).toBe('roaming');
    expect(actor.mesh.group.visible).toBe(true);

    // 2. Visit East Outskirts Pool viewing apron (outside wire fence!)
    actor.dispatchToVenue('pool', 14, 0, false);
    for (let i = 0; i < 600; i++) {
      actor.update(0.1, i * 0.1);
      if (actor.currentMode === 'at_venue') break;
    }
    expect(actor.currentMode).toBe('at_venue');
    expect(isInWaterObstacle(actor.currentPosition)).toBe(false);
    expect(actor.currentPosition.x).toBeGreaterThan(18.5);

    // 2. Offline triggers -> agent does NOT teleport; walks/rides home first (going_to_sleep), then enters home!
    actor.syncState({
      status: 'offline',
      isPacketActive: false,
      hasHitl: false,
      label: 'Memory Agent',
      theme: 'dark',
      phase: 'night',
    });
    expect(actor.currentMode).toBe('going_to_sleep');
    expect(actor.isActuallySleepingInside).toBe(false);
    expect(actor.mesh.group.visible).toBe(true);

    for (let i = 0; i < 600; i++) {
      actor.update(0.1, i * 0.1);
      if (actor.isActuallySleepingInside) break;
    }
    expect(actor.isActuallySleepingInside).toBe(true);
    expect(actor.mesh.group.visible).toBe(false);

    // 3. Long-idle unowned bikes left at home auto-rebalance back to open Mobility Dock bays
    const bike = vehicles.getVehicle('bike-1')!;
    vehicles.park(bike.id, 'home', slot.porchPos, false);
    expect(bike.zone).toBe('home');
    vehicles.rebalanceIdleVehicles(50, 45);
    expect(bike.zone).toBe('dock');

    actor.dispose();
    vehicles.dispose();
  });

  it('persists mid-ride commute + interrupted lunch across reload, keeps at_home_inside hidden on WS sync, and parks bike on wake', () => {
    const { agentSlots } = computeVillageLayout([
      { id: 'master', name: 'Butler Master', role: 'master', status: 'online' },
      { id: 'browser-agent', name: 'Browser Agent', role: 'specialist', category: 'browser', status: 'online' },
    ]);
    const slot = agentSlots.get('browser-agent')!;
    const vehicles = new VehicleManager();
    const actor = new AgentActor(slot, 'Browser Agent', 'dark', vehicles);

    // 1. Start lunch at Bistro, wait until riding, then interrupt with work mid-ride
    actor.dispatchToVenue('bistro', 16, 0, false);
    for (let i = 0; i < 400; i++) {
      actor.update(0.1, i * 0.1);
      if (actor.currentRidingVehicleId) break;
    }
    const midRideBikeId = actor.currentRidingVehicleId;
    expect(midRideBikeId).not.toBeNull();
    expect(vehicles.getVehicle(midRideBikeId!)?.zone).toBe('in_use');

    actor.syncState({
      status: 'working',
      isPacketActive: false,
      hasHitl: false,
      label: 'Browser Agent',
      theme: 'dark',
      phase: 'day',
    });
    expect(actor.currentMode).toBe('commuting_to_office');
    expect(actor.currentInterruptedActivity?.venue).toBe('bistro');
    actor.update(0.1, 1);

    // 2. Serialize mid-ride & reload into fresh VehicleManager + AgentActor
    const savedVehicles = vehicles.serialize();
    const savedActor = actor.serialize();
    expect(savedActor.ridingVehicleId).toBe(midRideBikeId);

    const restoredVehicles = new VehicleManager();
    restoredVehicles.hydrate(savedVehicles);
    const restoredActor = new AgentActor(slot, 'Browser Agent', 'dark', restoredVehicles);
    restoredActor.hydrate(savedActor);

    expect(restoredActor.currentMode).toBe('commuting_to_office');
    expect(restoredActor.currentRidingVehicleId).toBe(midRideBikeId);
    expect(restoredActor.currentInterruptedActivity?.venue).toBe('bistro');

    // Sync working state after reload -> finishes ride, parks outside Office, sits at desk
    restoredActor.syncState({
      status: 'working',
      isPacketActive: false,
      hasHitl: false,
      label: 'Browser Agent',
      theme: 'dark',
      phase: 'day',
    });
    for (let i = 0; i < 600; i++) {
      restoredActor.update(0.1, i * 0.1);
      if (restoredActor.currentMode === 'working_office') break;
    }
    expect(restoredActor.currentMode).toBe('working_office');
    expect(restoredVehicles.getVehicle(midRideBikeId!)?.zone).toBe('office');

    // Work finishes -> returns to Bistro lunch and sits inside
    restoredActor.syncState({
      status: 'online',
      isPacketActive: false,
      hasHitl: false,
      label: 'Browser Agent',
      theme: 'dark',
      phase: 'day',
    });
    for (let i = 0; i < 600; i++) {
      restoredActor.update(0.1, i * 0.1);
      if (restoredActor.currentMode === 'at_venue') break;
    }
    expect(restoredActor.currentMode).toBe('at_venue');
    expect(restoredActor.isSeated).toBe(true);
    expect(isInsideBistro(restoredActor.currentPosition)).toBe(true);

    // 3. Awake at_home_inside must stay inside & hidden across repeated WS online syncs
    restoredActor.dispatchToVenue('home', 10, undefined, false);
    for (let i = 0; i < 400; i++) {
      restoredActor.update(0.1, i * 0.1);
      if (restoredActor.currentMode === 'at_home_inside') break;
    }
    expect(restoredActor.currentMode).toBe('at_home_inside');
    expect(restoredActor.mesh.group.visible).toBe(false);
    restoredActor.syncState({
      status: 'online',
      isPacketActive: false,
      hasHitl: false,
      label: 'Browser Agent',
      theme: 'dark',
      phase: 'day',
    });
    expect(restoredActor.currentMode).toBe('at_home_inside');
    expect(restoredActor.mesh.group.visible).toBe(false);

    // 4. Waking up mid-ride during going_to_sleep releases the bike instead of roaming glued to it
    restoredActor.dispatchToVenue('bistro', 12, 0, false);
    for (let i = 0; i < 400; i++) {
      restoredActor.update(0.1, i * 0.1);
      if (restoredActor.currentRidingVehicleId) break;
    }
    // Ride a few ticks away from home parking spot so agent is genuinely mid-ride
    for (let i = 0; i < 6; i++) {
      restoredActor.update(0.1, i * 0.1);
    }
    restoredActor.syncState({
      status: 'offline',
      isPacketActive: false,
      hasHitl: false,
      label: 'Browser Agent',
      theme: 'dark',
      phase: 'night',
    });
    expect(restoredActor.currentMode).toBe('going_to_sleep');
    expect(restoredActor.currentRidingVehicleId).not.toBeNull();

    restoredActor.syncState({
      status: 'online',
      isPacketActive: false,
      hasHitl: false,
      label: 'Browser Agent',
      theme: 'dark',
      phase: 'day',
    });
    expect(restoredActor.currentMode).toBe('roaming');
    expect(restoredActor.currentRidingVehicleId).toBeNull();

    // 5. Prune ownership for deleted bots while preserving active bots' parked vehicles
    const bike1 = restoredVehicles.getVehicle('bike-1')!;
    const bike2 = restoredVehicles.getVehicle('bike-2')!;
    restoredVehicles.park(bike1.id, 'office', slot.porchPos, false);
    restoredVehicles.reserve(bike1.id, 'deleted-bot');
    restoredVehicles.park(bike2.id, 'bistro', slot.porchPos, false);
    restoredVehicles.reserve(bike2.id, 'browser-agent');
    restoredVehicles.pruneUnknownOwners(new Set(['master', 'browser-agent']));
    expect(bike1.ownerAgentId).toBeNull();
    expect(bike1.zone).toBe('office'); // Stays at last parked location
    expect(bike2.ownerAgentId).toBe('browser-agent');
    expect(bike2.zone).toBe('bistro');

    // 6. Agent can sit and relax on roadside benches
    restoredActor.dispatchToVenue('bench', 10, 1, false);
    for (let i = 0; i < 600; i++) {
      restoredActor.update(0.1, i * 0.1);
      if (restoredActor.currentMode === 'at_venue') break;
    }
    expect(restoredActor.currentMode).toBe('at_venue');
    expect(restoredActor.isSeated).toBe(true);
    expect(Math.hypot(
      restoredActor.currentPosition.x - ROADSIDE_BENCHES[1].x,
      restoredActor.currentPosition.z - ROADSIDE_BENCHES[1].z,
    )).toBeLessThan(0.2);

    actor.dispose();
    restoredActor.dispose();
    vehicles.dispose();
    restoredVehicles.dispose();
  });

  it('prevents vehicle hijacking/hoarding, preserves going_to_sleep across hydrate, and disposes asphalt cache', () => {
    const { agentSlots } = computeVillageLayout([
      { id: 'master', name: 'Butler Master', role: 'master', status: 'online' },
      { id: 'bot-a', name: 'Bot A', role: 'specialist', status: 'online' },
      { id: 'bot-b', name: 'Bot B', role: 'specialist', status: 'online' },
    ]);
    const vehicles = new VehicleManager();

    // 1. mount() rejects hijacking a vehicle reserved by another agent
    expect(vehicles.reserve('bike-1', 'bot-a')).toBe(true);
    expect(vehicles.mount('bike-1', 'bot-b')).toBe(false);
    expect(vehicles.mount('bike-1', 'bot-a')).toBe(true);

    // 2. Reserving a second vehicle releases prior un-ridden ownership (no hoarding)
    vehicles.park('bike-1', 'bistro', { x: 9.4, y: 0, z: 2.0 }, true);
    expect(vehicles.reserve('bike-2', 'bot-a')).toBe(true);
    expect(vehicles.getVehicle('bike-1')?.ownerAgentId).toBeNull();
    expect(vehicles.getVehicle('bike-2')?.ownerAgentId).toBe('bot-a');

    // 3. All 4 vehicles park at bakery/cinema/pool without stacking on slot 0
    const allIds = ['bike-1', 'bike-2', 'scooter-1', 'scooter-2'];
    allIds.forEach((id) => vehicles.park(id, 'bakery', { x: 16.4, y: 0, z: 2.0 }, false));
    const bakerySlots = new Set(allIds.map((id) => vehicles.getVehicle(id)?.slotIndex));
    expect(bakerySlots.size).toBe(4);

    // 4. Prune returns a removed active rider's vehicle cleanly to dock
    expect(vehicles.mount('bike-1', 'removed-bot')).toBe(true);
    vehicles.pruneUnknownOwners(new Set(['master', 'bot-a', 'bot-b']));
    expect(vehicles.getVehicle('bike-1')?.zone).toBe('dock');
    expect(vehicles.getVehicle('bike-1')?.riderId).toBeNull();

    // 5. going_to_sleep survives serialize -> dispose -> hydrate without stranding bike or teleporting
    const actorA = new AgentActor(agentSlots.get('bot-a')!, 'Bot A', 'dark', vehicles);
    actorA.syncState({
      status: 'online',
      isPacketActive: false,
      hasHitl: false,
      label: 'Bot A',
      theme: 'dark',
      phase: 'day',
    });
    actorA.dispatchToVenue('bistro', 12, 0, false);
    for (let i = 0; i < 400; i++) {
      actorA.update(0.1, i * 0.1);
      if (actorA.currentRidingVehicleId) break;
    }
    const riddenId = actorA.currentRidingVehicleId!;
    expect(riddenId).not.toBeNull();
    actorA.syncState({
      status: 'offline',
      isPacketActive: false,
      hasHitl: false,
      label: 'Bot A',
      theme: 'dark',
      phase: 'night',
    });
    expect(actorA.currentMode).toBe('going_to_sleep');

    const saved = actorA.serialize();
    actorA.dispose();
    expect(vehicles.getVehicle(riddenId)?.riderId).toBeNull();

    const restoredA = new AgentActor(agentSlots.get('bot-a')!, 'Bot A', 'dark', vehicles);
    restoredA.hydrate(saved);
    expect(restoredA.currentMode).toBe('going_to_sleep');
    restoredA.syncState({
      status: 'offline',
      isPacketActive: false,
      hasHitl: false,
      label: 'Bot A',
      theme: 'dark',
      phase: 'night',
    });
    expect(restoredA.currentMode).toBe('going_to_sleep');

    // 6. disposeSharedTextures clears asphaltTexCache & dawn sun clears East Bot Colony
    const tex1 = getAsphaltRoadTexture('day');
    disposeSharedTextures();
    const tex2 = getAsphaltRoadTexture('day');
    expect(tex2).not.toBe(tex1);
    expect(sunPositionForHour(5.5).x).toBeGreaterThan(50);

    // 7. 3-story Office HQ puts Minions on Ground, Bots on First Floor, Master on Top Floor, riding glass lift
    const fifteenAgents = [
      ...Array.from({ length: 14 }, (_, i) => ({
        id: i === 0 ? 'master' : `worker-${i}`,
        name: `Worker ${i}`,
        role: i === 0 ? 'master' : 'specialist',
        status: 'working',
      })),
      { id: 'graph-minion', name: 'Graph Minion', role: 'specialist', category: 'minion', status: 'working' },
    ];
    const officeLayout = computeVillageLayout(fifteenAgents);
    const masterDesk = officeLayout.agentSlots.get('master')!.officeDeskPos;
    const minionDesk = officeLayout.agentSlots.get('graph-minion')!.officeDeskPos;
    const firstBotDesk = officeLayout.agentSlots.get('worker-1')!.officeDeskPos;
    const sixthBotDesk = officeLayout.agentSlots.get('worker-6')!.officeDeskPos;
    expect(OFFICE_FLOORS).toBe(4);
    expect(minionDesk.y).toBeCloseTo(0.28, 2);
    expect(firstBotDesk.y).toBeCloseTo(0.28 + OFFICE_FLOOR_HEIGHT, 2);
    expect(masterDesk.y).toBeCloseTo(0.28 + 3 * OFFICE_FLOOR_HEIGHT, 2);
    expect(sixthBotDesk.y).toBeCloseTo(0.28 + 3 * OFFICE_FLOOR_HEIGHT, 2);
    // Master rides lift up to top floor and down on exit
    const upRoute = buildRoadRoute({ x: 10.2, y: 0, z: -9.8 }, masterDesk);
    expect(
      upRoute.some(
        (p) =>
          Math.abs(p.x - OFFICE_ELEVATOR_POS.x) < 0.1 &&
          Math.abs(p.z - OFFICE_ELEVATOR_POS.z) < 0.1 &&
          Math.abs(p.y - masterDesk.y) < 0.1,
      ),
    ).toBe(true);
    const downRoute = buildRoadRoute(masterDesk, { x: 10.2, y: 0, z: -9.8 });
    expect(
      downRoute.some(
        (p) =>
          Math.abs(p.x - OFFICE_ELEVATOR_POS.x) < 0.1 &&
          Math.abs(p.z - OFFICE_ELEVATOR_POS.z) < 0.1 &&
          Math.abs(p.y - 0.28) < 0.1,
      ),
    ).toBe(true);

    // 8. Water detour: route starting south of duck-pool (Central Park) to Office never crosses water, and Master reaches top-floor desk
    const poolEscapeRoute = buildRoadRoute({ x: 26.5, y: 0, z: 18.2 }, masterDesk);
    let prevPt = { x: 26.5, y: 0, z: 18.2 };
    for (const wp of poolEscapeRoute) {
      if (wp.y <= 0.5 && prevPt.y <= 0.5) {
        expect(segmentHitsWater(prevPt, wp)).toBe(false);
      }
      prevPt = wp;
    }

    const masterActor = new AgentActor(officeLayout.agentSlots.get('master')!, 'Butler Master', 'dark', vehicles);
    masterActor.syncState({
      status: 'online',
      isPacketActive: false,
      hasHitl: false,
      label: 'Butler Master',
      theme: 'dark',
      phase: 'day',
    });
    masterActor.dispatchToVenue('pool', 15, 0, false);
    for (let i = 0; i < 600; i++) {
      masterActor.update(0.1, i * 0.1);
      if (masterActor.currentMode === 'at_venue') break;
    }
    expect(masterActor.currentMode).toBe('at_venue');
    masterActor.syncState({
      status: 'working',
      isPacketActive: false,
      hasHitl: false,
      label: 'Butler Master',
      theme: 'dark',
      phase: 'day',
    });
    for (let i = 0; i < 800; i++) {
      masterActor.update(0.1, i * 0.1);
      if (masterActor.currentMode === 'working_office') break;
    }
    expect(masterActor.currentMode).toBe('working_office');
    expect(masterActor.currentPosition.y).toBeCloseTo(masterDesk.y, 1);

    // 9. Office standby + Floor 2 Office Café / Play Area via corner glass lift
    const standbyBot = new AgentActor(officeLayout.agentSlots.get('worker-1')!, 'Worker 1', 'dark', vehicles);
    standbyBot.syncState({
      status: 'working',
      isPacketActive: false,
      hasHitl: false,
      label: 'Worker 1',
      theme: 'dark',
      phase: 'day',
    });
    for (let i = 0; i < 800; i++) {
      standbyBot.update(0.1, i * 0.1);
      if (standbyBot.currentMode === 'working_office') break;
    }
    expect(standbyBot.currentMode).toBe('working_office');
    // Work ends with no interrupted activity -> stays at office in standby for next query
    standbyBot.syncState({
      status: 'online',
      isPacketActive: false,
      hasHitl: false,
      label: 'Worker 1',
      theme: 'dark',
      phase: 'day',
    });
    expect(standbyBot.currentMode).toBe('office_standby');

    // Reload while in office_standby keeps agent seated at upper-floor desk (never mid-air roaming)
    const savedStandby = standbyBot.serialize();
    const restoredStandby = new AgentActor(officeLayout.agentSlots.get('worker-1')!, 'Worker 1', 'dark', vehicles);
    restoredStandby.hydrate(savedStandby);
    expect(restoredStandby.currentMode).toBe('office_standby');
    expect(restoredStandby.isSeated).toBe(true);
    expect(restoredStandby.currentPosition.y).toBeCloseTo(firstBotDesk.y, 1);
    restoredStandby.dispose();

    // Dispatch to Floor 2 Office Lounge (Café/Play Area) -> rides corner lift to y = 5.18
    standbyBot.dispatchToVenue('office_lounge', 20, 0, false);
    for (let i = 0; i < 400; i++) {
      standbyBot.update(0.1, i * 0.1);
      if (standbyBot.currentMode === 'at_venue') break;
    }
    expect(standbyBot.currentMode).toBe('at_venue');
    expect(standbyBot.currentPosition.y).toBeCloseTo(5.18, 1);

    standbyBot.dispose();
    masterActor.dispose();
    restoredA.dispose();
    vehicles.dispose();
  });

  it('supports Midtown Cyber Arcade visits and distinct social_with seating at Night Market & Arcade', () => {
    const layout = computeVillageLayout([
      { id: 'alpha-bot', name: 'Alpha Bot', role: 'specialist', category: 'browser', status: 'online' },
      { id: 'beta-bot', name: 'Beta Bot', role: 'specialist', category: 'memory', status: 'online' },
    ]);
    const vehicles = new VehicleManager();
    const a = new AgentActor(layout.agentSlots.get('alpha-bot')!, 'Alpha Bot', 'dark', vehicles);
    const b = new AgentActor(layout.agentSlots.get('beta-bot')!, 'Beta Bot', 'dark', vehicles);

    a.syncState({
      status: 'online',
      isPacketActive: false,
      hasHitl: false,
      label: 'Alpha Bot',
      theme: 'dark',
      phase: 'night',
      soulIntent: {
        agent_id: 'alpha-bot',
        mood: 'playful',
        target_venue: 'arcade',
        bubble: 'High score run!',
        social_with: 'beta-bot',
        stay_sec: 30,
        ts: 1000,
      },
    });
    b.syncState({
      status: 'online',
      isPacketActive: false,
      hasHitl: false,
      label: 'Beta Bot',
      theme: 'dark',
      phase: 'night',
      soulIntent: {
        agent_id: 'beta-bot',
        mood: 'playful',
        target_venue: 'arcade',
        bubble: 'Player 2 ready!',
        social_with: 'alpha-bot',
        stay_sec: 30,
        ts: 1000,
      },
    });

    for (let i = 0; i < 600; i++) {
      a.update(0.1, i * 0.1);
      b.update(0.1, i * 0.1);
      if (a.currentMode === 'at_venue' && b.currentMode === 'at_venue') break;
    }

    expect(a.currentMode).toBe('at_venue');
    expect(b.currentMode).toBe('at_venue');
    expect(Math.hypot(a.currentPosition.x - b.currentPosition.x, a.currentPosition.z - b.currentPosition.z)).toBeGreaterThan(1.0);

    // Pair at Night Market -> distinct adjacent ramen stools
    a.applySoulIntent({
      agent_id: 'alpha-bot',
      mood: 'calm',
      target_venue: 'night_market',
      bubble: 'Midnight ramen!',
      social_with: 'beta-bot',
      stay_sec: 30,
      ts: 2000,
    });
    b.applySoulIntent({
      agent_id: 'beta-bot',
      mood: 'calm',
      target_venue: 'night_market',
      bubble: 'Extra broth!',
      social_with: 'alpha-bot',
      stay_sec: 30,
      ts: 2000,
    });

    for (let i = 0; i < 600; i++) {
      a.update(0.1, i * 0.1);
      b.update(0.1, i * 0.1);
      if (a.currentMode === 'at_venue' && b.currentMode === 'at_venue') break;
    }

    expect(a.currentMode).toBe('at_venue');
    expect(b.currentMode).toBe('at_venue');
    expect(Math.hypot(a.currentPosition.x - b.currentPosition.x, a.currentPosition.z - b.currentPosition.z)).toBeGreaterThan(0.5);

    a.dispose();
    b.dispose();
    vehicles.dispose();
  });
});

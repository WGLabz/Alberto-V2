import { describe, it, expect, beforeEach, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import {
  OFFICE_CENTER,
  OFFICE_DOOR_POS,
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
import { resolveTimeOfDay } from '../../../ui/src/village3d/engine/LightingTheme';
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

    // Bots sit on the North Boulevard row (same z) alternating West/East
    const mem = agentSlots.get('memory-agent');
    const brw = agentSlots.get('browser-agent');
    expect(classifyAgentKind({ id: 'memory-agent', role: 'specialist', category: 'memory' })).toBe('memory');
    expect(classifyAgentKind({ id: 'browser-agent', role: 'specialist', category: 'browser' })).toBe('browser');
    expect(mem?.homePos.z).toBe(brw?.homePos.z);
    expect(Math.sign(mem!.homePos.x)).toBe(-Math.sign(brw!.homePos.x));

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
    expect(resolveTimeOfDay('auto', new Date(2026, 0, 1, 6, 30)).phase).toBe('dawn');
    expect(resolveTimeOfDay('auto', new Date(2026, 0, 1, 13, 0)).phase).toBe('day');
    expect(resolveTimeOfDay('auto', new Date(2026, 0, 1, 18, 15)).phase).toBe('dusk');
    expect(resolveTimeOfDay('auto', new Date(2026, 0, 1, 22, 30)).phase).toBe('night');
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

    expect(wrapper.text()).toContain('ALBERTO HQ · 3D VILLAGE');
    expect(wrapper.text()).toContain('1 online');
    expect(wrapper.text()).toContain('1 office');
    expect(wrapper.text()).toContain('1 sleeping');
    expect(wrapper.text()).toContain('3D Village Paused (Eco Mode)');
    expect(wrapper.text()).toContain('Tool Shed (1)');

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

    // Minion leaving Avenue 2 (z = 22.0) routes via Avenue 2 (z = 21.0) -> Central Spine (x = -2.0) -> Gate
    const minionAve2Route = buildRoadRoute({ x: -8.8, y: 0, z: 22.0 }, { x: 9.4, y: 0, z: 4.15 });
    expect(minionAve2Route.some((p) => Math.abs(p.x - -2.0) < 0.1 && Math.abs(p.z - 21.0) < 0.1)).toBe(true);
    expect(minionAve2Route.some((p) => Math.abs(p.x - -2.0) < 0.1 && Math.abs(p.z - 8.6) < 0.1)).toBe(true);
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

    // 2. Sleep triggers -> agent does NOT teleport; walks/rides home first (going_to_sleep), then enters home!
    actor.syncState({
      status: 'sleeping',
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
    restoredActor.syncState({
      status: 'sleeping',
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
});

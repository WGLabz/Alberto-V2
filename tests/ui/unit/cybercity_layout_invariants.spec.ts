import { describe, expect, it } from 'vitest';
import {
  NORTH_FOOTPATH_Z,
  OFFICE_CENTER,
  SOLID_BUILDING_OBSTACLES,
  SOUTH_FOOTPATH_Z,
  WATER_OBSTACLES,
  buildRoadRoute,
  clampOutOfSolids,
  computeVillageLayout,
  isInSolidObstacle,
  isInWaterObstacle,
  segmentHitsWater,
} from '../../../ui/src/village3d/world/LayoutPlanner';
import {
  BAKERY_SPOTS,
  BISTRO_SEATS,
  BOOKSHOP_SPOTS,
  CINEMA_SPOTS,
  NIGHT_MARKET_SPOTS,
  PLAYGROUND_SPOTS,
  POOL_VIEW_SPOTS,
  ROADSIDE_BENCHES,
} from '../../../ui/src/village3d/props/CommunityProp';
import {
  ARTISAN_QUARTER_SPOTS,
  ART_GALLERY_SPOTS,
  CENTRAL_PARK_SPOTS,
  CYBER_GYM_SPOTS,
  MEMORY_LIBRARY_SPOTS,
  MUSIC_PLAZA_SPOTS,
  RIVER_PIER_SPOTS,
  ROOFTOP_OBSERVATORY_SPOTS,
  TECH_COFFEE_LAB_SPOTS,
  ZEN_GARDEN_SPOTS,
} from '../../../ui/src/village3d/props/SoulVenuesProp';
import { ARCADE_SPOTS } from '../../../ui/src/village3d/props/CyberCityLandmarksProp';
import { ZOO_SPOTS } from '../../../ui/src/village3d/props/ZooAndRiverProp';
import {
  BRIDGE_UNDERSIDE_Y,
  TRIBUTARY_SPECS,
  WATER_SURFACE_Y,
  computeSafeRiverVesselRanges,
  createRiverCurve,
  getHydroDamSpec,
  getRiverBridgeCrossings,
  getTributarySamples,
  riverCrossSectionElevation,
  sampleRiverProfile,
  sampleTerrainHeight,
} from '../../../ui/src/village3d/world/RiverAndTerrain';
import { PARKING_ZONES } from '../../../ui/src/village3d/entities/VehicleManager';
import { ALL_VALID_VENUES, AgentActor } from '../../../ui/src/village3d/entities/AgentActor';
import {
  ENVIRONMENT_PALETTES,
  sunPositionForHour,
} from '../../../ui/src/village3d/engine/LightingTheme';
import { resolveCityClock } from '../../../ui/src/village3d/engine/CityClock';
import type { VillageAgent } from '../../../ui/src/composables/useVillageWs';

describe('Cybercity Spatial, Navigation & Lighting Invariants', () => {
  it('has zero pairwise AABB overlaps across all static SOLID_BUILDING_OBSTACLES', () => {
    for (let i = 0; i < SOLID_BUILDING_OBSTACLES.length; i++) {
      const a = SOLID_BUILDING_OBSTACLES[i];
      for (let j = i + 1; j < SOLID_BUILDING_OBSTACLES.length; j++) {
        const b = SOLID_BUILDING_OBSTACLES[j];
        const ox = Math.min(a.maxX, b.maxX) - Math.max(a.minX, b.minX);
        const oz = Math.min(a.maxZ, b.maxZ) - Math.max(a.minZ, b.minZ);
        expect(ox > 0.01 && oz > 0.01, `Overlap between ${a.id} and ${b.id}`).toBe(false);
      }
    }
  });

  it('keeps all 25 venues outdoor spots strictly outside solid buildings and water obstacles', () => {
    expect(ALL_VALID_VENUES.length).toBe(25);
    const spotGroups = [
      { name: 'bakery', spots: BAKERY_SPOTS },
      { name: 'bookshop', spots: BOOKSHOP_SPOTS },
      { name: 'cinema', spots: CINEMA_SPOTS },
      { name: 'night_market', spots: NIGHT_MARKET_SPOTS },
      { name: 'playground', spots: PLAYGROUND_SPOTS },
      { name: 'pool', spots: POOL_VIEW_SPOTS },
      { name: 'arcade', spots: ARCADE_SPOTS },
      { name: 'zoo', spots: ZOO_SPOTS },
      { name: 'bench', spots: ROADSIDE_BENCHES },
      { name: 'central_park', spots: CENTRAL_PARK_SPOTS },
      { name: 'memory_library', spots: MEMORY_LIBRARY_SPOTS },
      { name: 'art_gallery', spots: ART_GALLERY_SPOTS },
      { name: 'artisan_quarter', spots: ARTISAN_QUARTER_SPOTS },
      { name: 'rooftop_observatory', spots: ROOFTOP_OBSERVATORY_SPOTS },
      { name: 'cyber_gym', spots: CYBER_GYM_SPOTS },
      { name: 'zen_garden', spots: ZEN_GARDEN_SPOTS },
      { name: 'music_plaza', spots: MUSIC_PLAZA_SPOTS },
      { name: 'river_pier', spots: RIVER_PIER_SPOTS },
      { name: 'tech_coffee_lab', spots: TECH_COFFEE_LAB_SPOTS },
    ];

    for (const grp of spotGroups) {
      for (const s of grp.spots) {
        if (s.indoor) continue;
        expect(
          isInWaterObstacle(s),
          `${grp.name} spot (${s.x}, ${s.z}) is inside water`,
        ).toBe(false);
        expect(
          isInSolidObstacle(s),
          `${grp.name} spot (${s.x}, ${s.z}) is inside a solid building`,
        ).toBe(false);
      }
    }
  });

  it('keeps roadside benches and Bistro patio chairs cleanly separated from bike parking slots', () => {
    const allParking = Object.entries(PARKING_ZONES).flatMap(([zone, slots]) =>
      slots.map((s, idx) => ({ id: `${zone}-${idx}`, x: s.x, z: s.z })),
    );

    for (let i = 0; i < ROADSIDE_BENCHES.length; i++) {
      const b = ROADSIDE_BENCHES[i];
      for (const p of allParking) {
        const d = Math.hypot(b.x - p.x, b.z - p.z);
        expect(d, `Bench RB-${i} too close to parking ${p.id}`).toBeGreaterThanOrEqual(0.55);
      }
    }

    // Bistro outdoor patio chairs (indices 4 & 5) vs Bistro bike parking
    const patioChairs = BISTRO_SEATS.filter((s) => !s.indoor);
    for (const c of patioChairs) {
      for (const p of PARKING_ZONES.bistro) {
        const d = Math.hypot(c.x - p.x, c.z - p.z);
        expect(d, `Bistro patio chair (${c.x},${c.z}) collides with bike parking`).toBeGreaterThanOrEqual(0.5);
      }
    }
  });

  it('spaces Minion Pods and Bot Cottages across all 4 rows with zero physical overlap', () => {
    const mockAgents: VillageAgent[] = [
      { id: 'master', name: 'Alberto', role: 'master', status: 'online' },
      ...Array.from({ length: 12 }, (_, i) => ({
        id: `bot-${i}`,
        name: `Bot ${i}`,
        role: 'specialist',
        category: 'bot',
        status: 'online',
      })),
      ...Array.from({ length: 12 }, (_, i) => ({
        id: `minion-${i}`,
        name: `Minion ${i}`,
        role: 'minion',
        category: 'minion',
        status: 'online',
      })),
    ];

    const { agentSlots } = computeVillageLayout(mockAgents);
    const botSlots = Array.from(agentSlots.values()).filter((s) => s.kind === 'bot');
    const minionSlots = Array.from(agentSlots.values()).filter((s) => s.kind === 'minion');

    for (let i = 0; i < minionSlots.length; i++) {
      for (let j = i + 1; j < minionSlots.length; j++) {
        const d = Math.hypot(
          minionSlots[i].homePos.x - minionSlots[j].homePos.x,
          minionSlots[i].homePos.z - minionSlots[j].homePos.z,
        );
        expect(d, `Minion pods ${minionSlots[i].id} and ${minionSlots[j].id} overlap`).toBeGreaterThanOrEqual(2.5);
      }
    }

    for (let i = 0; i < botSlots.length; i++) {
      for (let j = i + 1; j < botSlots.length; j++) {
        const d = Math.hypot(
          botSlots[i].homePos.x - botSlots[j].homePos.x,
          botSlots[i].homePos.z - botSlots[j].homePos.z,
        );
        expect(d, `Bot cottages ${botSlots[i].id} and ${botSlots[j].id} overlap`).toBeGreaterThanOrEqual(3.0);
      }
    }
  });

  it('routes Admin cleanly to outer-district venues without crossing water and clamps upper-floor Office interior', () => {
    const adminPorch = { x: 52.2, y: 0, z: 25.0 };
    const destinations = [
      ZEN_GARDEN_SPOTS[0],
      ROOFTOP_OBSERVATORY_SPOTS[0],
      CYBER_GYM_SPOTS[0],
      MUSIC_PLAZA_SPOTS[0],
      RIVER_PIER_SPOTS[0],
      TECH_COFFEE_LAB_SPOTS[0],
      CENTRAL_PARK_SPOTS[0],
      ARTISAN_QUARTER_SPOTS[0],
    ];
    for (const dest of destinations) {
      const path = buildRoadRoute(adminPorch, dest);
      expect(path.length).toBeGreaterThan(0);
      let prev = adminPorch;
      for (const wp of path) {
        expect(
          segmentHitsWater(prev, wp),
          `Route to (${dest.x}, ${dest.z}) crossed water between (${prev.x},${prev.z}) and (${wp.x},${wp.z})`,
        ).toBe(false);
        prev = wp;
      }
    }

    // Upper-floor Office HQ clamping prevents Admin at Floor 2 lounge from escaping through glass walls
    const pushedOutside = clampOutOfSolids({
      x: OFFICE_CENTER.x + 3.4,
      y: 5.18,
      z: OFFICE_CENTER.z + 2.8,
    });
    expect(pushedOutside.x).toBeLessThanOrEqual(OFFICE_CENTER.x + 2.15);
    expect(pushedOutside.z).toBeLessThanOrEqual(OFFICE_CENTER.z + 1.45);
  });

  it('recalibrates Day, Dusk, Dawn and Night lighting so Night is darker than Day and Sun sweeps East to West', () => {
    const { dawn, day, dusk, night } = ENVIRONMENT_PALETTES;
    expect(night.sunIntensity).toBeLessThan(dusk.sunIntensity);
    expect(dusk.sunIntensity).toBeLessThan(day.sunIntensity);
    expect(dawn.sunIntensity).toBeLessThan(day.sunIntensity);
    expect(night.hemiIntensity).toBeLessThan(day.hemiIntensity);

    const dawnClock = resolveCityClock('dawn');
    const duskClock = resolveCityClock('dusk');
    expect(Math.abs(dawnClock.hour - (dawnClock.sunriseHour + 0.15))).toBeLessThan(0.01);
    expect(Math.abs(duskClock.hour - (duskClock.sunsetHour - 0.15))).toBeLessThan(0.01);

    const morningSun = sunPositionForHour(6.5, 6.0, 18.0);
    const noonSun = sunPositionForHour(12.0, 6.0, 18.0);
    const eveningSun = sunPositionForHour(17.5, 6.0, 18.0);
    expect(morningSun.x).toBeGreaterThan(50);
    expect(Math.abs(noonSun.x)).toBeLessThan(10);
    expect(eveningSun.x).toBeLessThan(-50);
    expect(noonSun.y).toBeGreaterThan(morningSun.y);
    expect(noonSun.y).toBeGreaterThan(eveningSun.y);

    // Ensure Zen Garden Koi Pond is registered in WATER_OBSTACLES
    expect(WATER_OBSTACLES.some((w) => w.id === 'zen-koi-pond')).toBe(true);
  });

  it('naturally puts non-night_owl agents to sleep at night unless working, while night_owl stays awake', () => {
    const layout = computeVillageLayout([
      { id: 'admin-agent', name: 'Admin', role: 'specialist', category: 'admin', status: 'online' },
      { id: 'memory-agent', name: 'Memory', role: 'specialist', category: 'memory', status: 'online' },
    ]);
    const admin = new AgentActor(layout.agentSlots.get('admin-agent')!, 'Admin', 'dark');
    const memory = new AgentActor(layout.agentSlots.get('memory-agent')!, 'Memory', 'dark');

    // Start in daytime
    admin.syncState({
      status: 'online',
      isPacketActive: false,
      hasHitl: false,
      label: 'Admin',
      theme: 'light',
      phase: 'day',
      soul: {
        archetype: 'systems_engineer',
        accent_color: '#10B981',
        chronotype: 'early_bird',
        sociability: 0.5,
        commute_mode: 'bike',
        home_style: 'minimal_pod',
        accessory: 'headphones',
        favorite_venues: ['office_lounge'],
        routine: {},
        idle_quips: [],
      },
    });
    memory.syncState({
      status: 'online',
      isPacketActive: false,
      hasHitl: false,
      label: 'Memory',
      theme: 'light',
      phase: 'day',
      soul: {
        archetype: 'archivist',
        accent_color: '#A855F7',
        chronotype: 'night_owl',
        sociability: 0.45,
        commute_mode: 'walk',
        home_style: 'archivist_cottage',
        accessory: 'glasses',
        favorite_venues: ['memory_library'],
        routine: {},
        idle_quips: [],
      },
    });

    // Night falls: early_bird heads home to sleep, night_owl stays awake
    admin.syncState({
      status: 'online',
      isPacketActive: false,
      hasHitl: false,
      label: 'Admin',
      theme: 'dark',
      phase: 'night',
    });
    memory.syncState({
      status: 'online',
      isPacketActive: false,
      hasHitl: false,
      label: 'Memory',
      theme: 'dark',
      phase: 'night',
    });
    expect(['going_to_sleep', 'sleeping_inside']).toContain(admin.currentMode);
    expect(memory.currentMode).toBe('roaming');

    // Advance until admin is tucked inside sleeping
    for (let i = 0; i < 60; i++) {
      admin.update(0.1, i * 0.1);
      if (admin.isActuallySleepingInside) break;
    }
    expect(admin.isActuallySleepingInside).toBe(true);

    // A stale or ambient SoulDirector intent at night must NOT wake an early_bird agent
    admin.syncState({
      status: 'online',
      isPacketActive: false,
      hasHitl: false,
      label: 'Admin',
      theme: 'dark',
      phase: 'night',
      soulIntent: {
        agent_id: 'admin-agent',
        mood: 'curious',
        target_venue: 'bistro',
        bubble: 'Dinner?',
        stay_sec: 30,
        ts: 999999,
      },
    });
    expect(admin.isActuallySleepingInside).toBe(true);

    // Working at night immediately wakes admin up and dispatches to office
    admin.syncState({
      status: 'working',
      isPacketActive: true,
      hasHitl: false,
      label: 'Admin',
      theme: 'dark',
      phase: 'night',
    });
    expect(admin.isActuallySleepingInside).toBe(false);
    expect(admin.currentMode).toBe('commuting_to_office');

    // Dawn wakes naturally sleeping agents
    admin.syncState({
      status: 'online',
      isPacketActive: false,
      hasHitl: false,
      label: 'Admin',
      theme: 'light',
      phase: 'dawn',
    });
    expect(admin.isActuallySleepingInside).toBe(false);
  });

  it('keeps Main Boulevard footpaths clear of benches/parking and merges walkers cleanly across East River Bridge', () => {
    const inFootpathBand = (z: number) => Math.abs(z) >= 1.72 && Math.abs(z) <= 2.52;

    for (const bench of ROADSIDE_BENCHES) {
      expect(
        inFootpathBand(bench.z),
        `Bench (${bench.x}, ${bench.z}) overlaps Main Boulevard footpath`,
      ).toBe(false);
    }
    for (const [zone, slots] of Object.entries(PARKING_ZONES)) {
      for (const slot of slots) {
        expect(
          inFootpathBand(slot.z),
          `Parking ${zone} (${slot.x}, ${slot.z}) overlaps Main Boulevard footpath`,
        ).toBe(false);
      }
    }

    // Pedestrian walking along North & South footpaths across East River Bridge (x = 40 -> 110)
    for (const laneZ of [NORTH_FOOTPATH_Z, SOUTH_FOOTPATH_Z]) {
      const route = buildRoadRoute(
        { x: 40, y: 0, z: laneZ },
        { x: 110, y: 0, z: laneZ },
        laneZ,
      );
      let prev = { x: 40, y: 0, z: laneZ };
      let crossedBridge = false;
      for (const wp of route) {
        expect(segmentHitsWater(prev, wp)).toBe(false);
        if (wp.x >= 71.5 && wp.x <= 84.5 && Math.abs(wp.z) <= 1.35) {
          crossedBridge = true;
        }
        prev = wp;
      }
      expect(crossedBridge).toBe(true);
    }

    // Default buildRoadRoute (no laneZ) must never walk longitudinally along the main asphalt (|z| < 1.7)
    const defaultWalk = buildRoadRoute({ x: -27.5, y: 0, z: 2.7 }, { x: 24.5, y: 0, z: -1.65 });
    let wPrev = { x: -27.5, y: 0, z: 2.7 };
    for (const wp of defaultWalk) {
      const dx = Math.abs(wp.x - wPrev.x);
      if (dx > 1.0 && !(wPrev.x >= 71.0 && wp.x <= 85.0)) {
        expect(Math.abs(wp.z)).toBeGreaterThanOrEqual(1.7);
      }
      wPrev = wp;
    }
  });

  it('covers the full river stretch with boats while guaranteeing 3D clearance from all 4 bridges', () => {
    const curve = createRiverCurve();
    const bridges = getRiverBridgeCrossings();
    const ranges = computeSafeRiverVesselRanges();
    expect(bridges).toHaveLength(4);

    // Full visible river coverage: low-profile boats span from downstream of Hydro Dam past all 4 bridges to SW valley
    const dam = getHydroDamSpec();
    expect(ranges.ferry.tMin).toBeGreaterThan(dam.t + 0.02);
    expect(ranges.cruiser.tMin).toBeGreaterThan(dam.t + 0.02);
    expect(ranges.ferry.tMin).toBeLessThan(0.2);
    expect(ranges.ferry.tMax).toBeGreaterThan(0.85);
    expect(ranges.cruiser.tMin).toBeLessThan(0.2);
    expect(ranges.cruiser.tMax).toBeGreaterThan(0.85);

    for (const vessel of Object.values(ranges)) {
      expect(vessel.tMax).toBeGreaterThan(vessel.tMin);
      const maxTopY = WATER_SURFACE_Y + vessel.heightAboveWater + 0.05; // includes wave bobbing

      if (vessel.passesUnderBridges) {
        // Must clear bridge underside vertically AND stay well inside the open central span between piers
        expect(
          maxTopY,
          `Under-bridge vessel ${vessel.id} top (${maxTopY.toFixed(2)}) clips bridge underside (${BRIDGE_UNDERSIDE_Y})`,
        ).toBeLessThan(BRIDGE_UNDERSIDE_Y - 0.15);
        expect(Math.abs(vessel.lateral)).toBeLessThan(1.8);
      } else {
        // Tall vessels (sailboat) must never overlap any bridge footprint horizontally
        for (let i = 0; i <= 200; i++) {
          const t = vessel.tMin + (i / 200) * (vessel.tMax - vessel.tMin);
          const pt = curve.getPoint(t);
          const tan = curve.getTangent(t).normalize();
          const vx = pt.x - tan.z * vessel.lateral;
          const vz = pt.z + tan.x * vessel.lateral;

          for (const b of bridges) {
            const halfX = (b.axis === 'x' ? b.spanLength : b.deckWidth) * 0.5 + vessel.halfLength + 1.0;
            const halfZ = (b.axis === 'x' ? b.deckWidth : b.spanLength) * 0.5 + vessel.halfLength + 1.0;
            const hitsBridge = Math.abs(vx - b.x) < halfX && Math.abs(vz - b.z) < halfZ;
            expect(
              hitsBridge,
              `Tall vessel ${vessel.id} at t=${t.toFixed(3)} (${vx.toFixed(1)}, ${vz.toFixed(1)}) collides with bridge ${b.id}`,
            ).toBe(false);
          }
        }
      }
    }
  });

  it('sculpts uneven river width, stepped uneven riverbed depth, and undulating terrain with flat city pads', () => {
    let minWidth = Infinity;
    let maxWidth = 0;
    let minBedY = Infinity;
    let maxBedY = -Infinity;
    let sawAsymmetry = false;

    for (let i = 20; i <= 180; i++) {
      const s = sampleRiverProfile(i / 200);
      const totalWidth = s.leftWaterHalf + s.rightWaterHalf;
      minWidth = Math.min(minWidth, totalWidth);
      maxWidth = Math.max(maxWidth, totalWidth);
      if (Math.abs(s.leftWaterHalf - s.rightWaterHalf) > 0.25) sawAsymmetry = true;

      const centerY = riverCrossSectionElevation(s, 0)!;
      minBedY = Math.min(minBedY, centerY);
      maxBedY = Math.max(maxBedY, centerY);
      expect(centerY).toBeLessThan(WATER_SURFACE_Y - 0.35);

      // Stepped outer bank shelf sits between waterline and ground rim
      const midBankLat = s.rightWaterHalf + (s.rightBankHalf - s.rightWaterHalf) * 0.5;
      const shelfY = riverCrossSectionElevation(s, midBankLat)!;
      expect(shelfY).toBeGreaterThan(WATER_SURFACE_Y);
      expect(shelfY).toBeLessThan(0.05);
    }

    expect(maxWidth - minWidth).toBeGreaterThan(2.0);
    expect(sawAsymmetry).toBe(true);
    expect(maxBedY - minBedY).toBeGreaterThan(0.45);

    // Flat city pads stay strictly at y = 0 for roads, plazas, buildings & venues
    const flatPoints: Array<[number, number]> = [
      [0, 0],
      [OFFICE_CENTER.x, OFFICE_CENTER.z],
      [18.0, 16.0], // Central Park
      [18.0, 33.5], // City Zoo
      [44.0, 58.0], // Farm lane directly in front of Windmill
      [44.0, 60.5], // Yard directly in front of Windmill house
      [171.0, 14.0], // Scout Town
      [-78.0, 6.0], // Grand Memory Library
    ];
    for (const [fx, fz] of flatPoints) {
      expect(Math.abs(sampleTerrainHeight(fx, fz)), `Expected flat terrain at (${fx}, ${fz})`).toBeLessThan(0.02);
    }

    // Carved river center dips below water surface
    expect(sampleTerrainHeight(78.0, 0.0)).toBeLessThan(WATER_SURFACE_Y - 0.4);

    // Surrounding valley foothills & greenbelts have genuine undulating relief
    expect(sampleTerrainHeight(-95, -52)).toBeGreaterThan(1.5);
    expect(sampleTerrainHeight(130, 48)).toBeGreaterThan(0.5);

    // Feeding tributary streams exist, widen naturally, and merge directly into the main river centerline
    const tribs = getTributarySamples();
    expect(TRIBUTARY_SPECS.length).toBeGreaterThanOrEqual(3);
    for (const spec of TRIBUTARY_SPECS) {
      const list = tribs.get(spec.id)!;
      expect(list.length).toBeGreaterThan(10);
      expect(list[list.length - 1].waterHalf).toBeGreaterThan(list[0].waterHalf);
      expect(Math.abs(list[list.length - 1].waterY - WATER_SURFACE_Y)).toBeLessThan(0.01);
    }

    // Crossing South Park Lane Bridge (z = 8.6) must stay on South Park Lane and never get hijacked to Main Blvd (z = 1.25)
    const southBridgeRoute = buildRoadRoute({ x: 56, y: 0, z: 8.6 }, { x: 98, y: 0, z: 8.6 }, 8.6);
    let spPrev = { x: 56, y: 0, z: 8.6 };
    for (const wp of southBridgeRoute) {
      expect(segmentHitsWater(spPrev, wp)).toBe(false);
      expect(Math.abs(wp.z - 8.6)).toBeLessThan(0.5);
      spPrev = wp;
    }
  });
});

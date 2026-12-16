import * as THREE from 'three';
import {
  BOULEVARD_Z,
  EAST_CROSS_ST_X,
  OFFICE_CENTER,
  SCOUT_AVE_Z,
  SCOUT_BLOCK_CAPACITY,
  SCOUT_BLOCK_PITCH,
  SCOUT_GATE_X,
  SOUTH_PARK_LANE_Z,
  TOWN_PLANNING_OFFICE_POS,
  UPTOWN_AVE_Z,
  WEST_CROSS_ST_X,
  scoutAveZFor,
} from './LayoutPlanner';
import {
  ENVIRONMENT_PALETTES,
  getAsphaltRoadTexture,
  getCobblestoneRoadTexture,
  getGrassTexture,
  getPlazaSealTexture,
} from '../engine/LightingTheme';
import { buildSculptedTerrainGeometry } from './RiverAndTerrain';
import { batchStaticMeshes } from '../engine/StaticBatcher';
import type { BuildingSlot, TimeOfDayPhase } from '../types';

export interface TerrainRig {
  group: THREE.Group;
  updateLayout(slots: BuildingSlot[], halfWidthX: number): void;
  setEnvironment(phase: TimeOfDayPhase): void;
  dispose(): void;
}

export function createTerrain(initialPhase: TimeOfDayPhase): TerrainRig {
  const palette = ENVIRONMENT_PALETTES[initialPhase];
  const group = new THREE.Group();
  group.name = 'village-terrain';

  const disposables: Array<{ dispose(): void }> = [];

  // Sculpted undulating valley terrain enclosing the Mega Cyber-Metropolis (flat city pads + carved river channel + rolling hills)
  const groundGeo = buildSculptedTerrainGeometry();
  const groundMat = new THREE.MeshStandardMaterial({
    map: getGrassTexture(initialPhase),
    vertexColors: true,
    roughness: 0.94,
    metalness: 0.0,
  });
  const ground = new THREE.Mesh(groundGeo, groundMat);
  ground.position.set(0, 0, 0);
  group.add(ground);
  disposables.push(groundGeo, groundMat);

  // Main East-West Bitumen Black Asphalt Highway (z = 0) — Layer 4 (top y = 0.060)
  // Split cleanly at the East River Bridge (x = 72.0 .. 84.0) so road never overlaps/z-fights the arched bridge deck.
  const roadGeo = new THREE.BoxGeometry(1, 0.072, 3.1);
  const roadMat = new THREE.MeshLambertMaterial({
    map: getAsphaltRoadTexture(initialPhase),
    polygonOffset: true,
    polygonOffsetFactor: -1,
    polygonOffsetUnits: -1,
  });
  const walkMat = new THREE.MeshLambertMaterial({
    map: getCobblestoneRoadTexture(initialPhase),
  });
  const roadWest = new THREE.Mesh(roadGeo, roadMat);
  roadWest.position.set(0, 0.024, BOULEVARD_Z);
  roadWest.frustumCulled = false;
  const roadEast = new THREE.Mesh(roadGeo, roadMat);
  roadEast.position.set(0, 0.024, BOULEVARD_Z);
  roadEast.frustumCulled = false;
  group.add(roadWest, roadEast);
  disposables.push(roadGeo, roadMat, walkMat);

  // Natural stone curbs flanking North & South edges of Main Boulevard, cleanly broken at intersections & bridges
  const curbGeo = new THREE.BoxGeometry(1, 0.13, 0.22);
  const curbMat = new THREE.MeshLambertMaterial({ color: palette.plaza });
  const addSegmentedCurb = (zPos: number, gaps: Array<[number, number]>) => {
    const startX = -166;
    const endX = 284;
    let cursor = startX;
    for (const [gStart, gEnd] of gaps) {
      if (gStart > cursor + 0.1) {
        const len = gStart - cursor;
        const seg = new THREE.Mesh(curbGeo, curbMat);
        seg.scale.x = len;
        seg.position.set(cursor + len * 0.5, 0.05, zPos);
        group.add(seg);
      }
      cursor = Math.max(cursor, gEnd);
    }
    if (endX > cursor + 0.1) {
      const len = endX - cursor;
      const seg = new THREE.Mesh(curbGeo, curbMat);
      seg.scale.x = len;
      seg.position.set(cursor + len * 0.5, 0.05, zPos);
      group.add(seg);
    }
  };
  addSegmentedCurb(BOULEVARD_Z - 1.62, [
    [-80.2, -75.8], // Far-West Roastery & Hackerspace walkway
    [-56.3, -51.7], // Artisan Quarter connector
    [-15.5, -12.9], // West Cross St
    [-4.5, -3.1],   // West Promenade
    [3.1, 4.5],     // East Promenade
    [11.9, 14.5],   // East Cross St
    [23.1, 25.9],   // Office Campus Drive
    [54.7, 57.3],   // Far East Cross St
    [72.0, 84.0],   // East River Bridge
    [96.7, 99.3],   // East-Bank Ave
    [110.7, 113.3], // NE Parkland West Spur
    [156.7, 159.3], // NE Parkland East Spur
  ]);
  addSegmentedCurb(BOULEVARD_Z + 1.62, [
    [-80.2, -75.8], // Grand Memory Library walkway
    [-29.2, -25.8], // Telegram Post Office walkway
    [-15.5, -12.9], // West Cross St
    [-4.5, -3.1],   // West Promenade
    [3.1, 4.5],     // East Promenade
    [11.9, 14.5],   // East Cross St
    [54.7, 57.3],   // Far East Cross St
    [72.0, 84.0],   // East River Bridge
    [96.7, 99.3],   // East-Bank Ave
    [135.5, 138.5], // Neon Fitness & Dojo walkway
    [144.7, 147.3], // East Leisure Cross St
    [169.6, 172.4], // Scout Town Gate Road
  ]);
  disposables.push(curbGeo, curbMat);

  // Dedicated Twin Stone Footpaths along North (z = -2.12) & South (z = +2.12) sides of Main Boulevard
  // Cleanly separated from asphalt road lanes; broken only at cross streets, driveways, and the East River Bridge.
  const footpathGeo = new THREE.BoxGeometry(1, 0.064, 0.84);
  const addSegmentedFootpath = (zPos: number, gaps: Array<[number, number]>) => {
    const startX = -94;
    const endX = 192;
    let cursor = startX;
    for (const [gStart, gEnd] of gaps) {
      if (gStart > cursor + 0.1) {
        const len = gStart - cursor;
        const seg = new THREE.Mesh(footpathGeo, walkMat);
        seg.scale.x = len;
        seg.position.set(cursor + len * 0.5, 0.012, zPos);
        group.add(seg);
      }
      cursor = Math.max(cursor, gEnd);
    }
    if (endX > cursor + 0.1) {
      const len = endX - cursor;
      const seg = new THREE.Mesh(footpathGeo, walkMat);
      seg.scale.x = len;
      seg.position.set(cursor + len * 0.5, 0.012, zPos);
      group.add(seg);
    }
  };
  addSegmentedFootpath(BOULEVARD_Z - 2.12, [
    [-56.3, -51.7], // Artisan Quarter connector
    [-15.5, -12.9], // West Cross St
    [11.9, 14.5],   // East Cross St
    [23.1, 25.9],   // Office Campus Drive
    [54.7, 57.3],   // Far East Cross St
    [71.5, 84.5],   // East River Bridge
    [96.7, 99.3],   // East-Bank Ave
    [110.7, 113.3], // NE Parkland West Spur
    [156.7, 159.3], // NE Parkland East Spur
  ]);
  addSegmentedFootpath(BOULEVARD_Z + 2.12, [
    [-15.5, -12.9], // West Cross St
    [11.9, 14.5],   // East Cross St
    [54.7, 57.3],   // Far East Cross St
    [71.5, 84.5],   // East River Bridge
    [96.7, 99.3],   // East-Bank Ave
    [144.7, 147.3], // East Leisure Cross St
    [169.6, 172.4], // Scout Town Gate Road
  ]);
  disposables.push(footpathGeo);

  // Multi-Road City Grid: strict Y-elevation layering eliminates all road/walkway Z-fighting
  // Layer 4 (top 0.060): East-West Avenues (Main Blvd, Uptown Ave, South Park Lane)
  const uptownGeo = new THREE.BoxGeometry(102, 0.072, 2.3);
  const uptownAve = new THREE.Mesh(uptownGeo, roadMat);
  uptownAve.position.set(13.0, 0.024, UPTOWN_AVE_Z);

  // Layer 3 (top 0.053): North-South Cross Streets & Estate/Office Driveways
  const crossStGeo = new THREE.BoxGeometry(2.3, 0.07, 19.2);
  const westCrossSt = new THREE.Mesh(crossStGeo, roadMat);
  westCrossSt.position.set(WEST_CROSS_ST_X, 0.018, 0.2);
  const eastCrossSt = new THREE.Mesh(crossStGeo, roadMat);
  eastCrossSt.position.set(EAST_CROSS_ST_X, 0.018, 0.2);
  const farEastCrossSt = new THREE.Mesh(crossStGeo, roadMat);
  farEastCrossSt.position.set(56.0, 0.018, 0.2);

  // Split South Park Lane cleanly at the East River banks (bridge carries traffic at x = 76.5)
  const southLaneGeo = new THREE.BoxGeometry(132.0, 0.072, 2.1);
  const southLane = new THREE.Mesh(southLaneGeo, roadMat);
  southLane.position.set(5.5, 0.024, SOUTH_PARK_LANE_Z);
  // Extended South Park Lane East (x = 81.5 .. 148.0) serving Riverside Pier, Homevale, Neon Fitness & Neon Amphitheater
  const southLaneEastGeo = new THREE.BoxGeometry(66.5, 0.072, 2.1);
  const southLaneEast = new THREE.Mesh(southLaneEastGeo, roadMat);
  southLaneEast.position.set(114.75, 0.024, SOUTH_PARK_LANE_Z);
  // East-Bank Satellite Avenue (x = 98: raised slightly to 0.036 to stay cleanly above Riverside Bot Town pad)
  const eastBankAveGeo = new THREE.BoxGeometry(2.2, 0.07, 45.0);
  const eastBankAve = new THREE.Mesh(eastBankAveGeo, roadMat);
  eastBankAve.position.set(98.0, 0.036, 17.5);
  // East Leisure Cross Street connecting Main Blvd <-> extended South Park Lane East at x = 146.0
  const eastLeisureCrossGeo = new THREE.BoxGeometry(2.2, 0.07, 9.8);
  const eastLeisureCross = new THREE.Mesh(eastLeisureCrossGeo, roadMat);
  eastLeisureCross.position.set(146.0, 0.018, 4.3);
  // North-East Parkland Drive (z = -4.2, x = 112..158) + twin spurs to Main Blvd (x = 112 & x = 158)
  const neParkAveGeo = new THREE.BoxGeometry(48.0, 0.072, 2.0);
  const neParkAve = new THREE.Mesh(neParkAveGeo, roadMat);
  neParkAve.position.set(135.0, 0.024, -4.2);
  const neSpurGeo = new THREE.BoxGeometry(2.1, 0.07, 4.6);
  const neWestSpur = new THREE.Mesh(neSpurGeo, roadMat);
  neWestSpur.position.set(112.0, 0.018, -2.1);
  const neEastSpur = new THREE.Mesh(neSpurGeo, roadMat);
  neEastSpur.position.set(158.0, 0.018, -2.1);
  // Walkways to the 6 Option A outer-district Souls Director venues
  const roasteryWalkGeo = new THREE.BoxGeometry(2.4, 0.06, 1.8);
  const roasteryWalk = new THREE.Mesh(roasteryWalkGeo, walkMat);
  roasteryWalk.position.set(-78.0, 0.014, -2.3);
  const zenWalkGeo = new THREE.BoxGeometry(2.2, 0.06, 2.0);
  const zenWalk = new THREE.Mesh(zenWalkGeo, walkMat);
  zenWalk.position.set(124.0, 0.014, -6.0);
  const obsWalkGeo = new THREE.BoxGeometry(2.2, 0.06, 2.8);
  const obsWalk = new THREE.Mesh(obsWalkGeo, walkMat);
  obsWalk.position.set(145.0, 0.014, -6.4);
  const gymWalkGeo = new THREE.BoxGeometry(2.2, 0.06, 1.8);
  const gymWalk = new THREE.Mesh(gymWalkGeo, walkMat);
  gymWalk.position.set(137.0, 0.014, 2.25);
  const musicWalkGeo = new THREE.BoxGeometry(3.2, 0.06, 7.2);
  const musicWalk = new THREE.Mesh(musicWalkGeo, walkMat);
  musicWalk.position.set(132.0, 0.014, 13.1);
  const pierWalkGeo = new THREE.BoxGeometry(2.0, 0.06, 2.4);
  const pierWalk = new THREE.Mesh(pierWalkGeo, walkMat);
  pierWalk.position.set(84.8, 0.014, 10.6);
  group.add(
    eastLeisureCross,
    neParkAve,
    neWestSpur,
    neEastSpur,
    roasteryWalk,
    zenWalk,
    obsWalk,
    gymWalk,
    musicWalk,
    pierWalk,
  );
  disposables.push(
    eastLeisureCrossGeo,
    neParkAveGeo,
    neSpurGeo,
    roasteryWalkGeo,
    zenWalkGeo,
    obsWalkGeo,
    gymWalkGeo,
    musicWalkGeo,
    pierWalkGeo,
  );
  // Bridge approach roads connecting East River Bridge (x = 78, z = 26.5) to BOTH Bot Colony (west) & Riverside Bot Town (east)
  const riverBotBridgeApproachGeo = new THREE.BoxGeometry(8.0, 0.072, 2.1);
  const riverBotBridgeApproach = new THREE.Mesh(riverBotBridgeApproachGeo, roadMat);
  riverBotBridgeApproach.position.set(86.0, 0.024, 26.5);
  const riverBotWestApproachGeo = new THREE.BoxGeometry(5.0, 0.072, 2.1);
  const riverBotWestApproach = new THREE.Mesh(riverBotWestApproachGeo, roadMat);
  riverBotWestApproach.position.set(70.2, 0.024, 26.5);
  // Zoo South Bridge north approach connecting Zoo South Gate (z = 41.9) to Zoo South Bridge (z = 46.3)
  const zooSouthApproachGeo = new THREE.BoxGeometry(2.6, 0.068, 4.8);
  const zooSouthApproach = new THREE.Mesh(zooSouthApproachGeo, walkMat);
  zooSouthApproach.position.set(18.0, 0.018, 44.2);
  // Boulevard walkways to Grand Memory Library (-78) & Telegram Post Office (-27.5)
  const libWalkGeo = new THREE.BoxGeometry(3.6, 0.06, 1.2);
  const libWalk = new THREE.Mesh(libWalkGeo, walkMat);
  libWalk.position.set(-78.0, 0.015, 2.0);
  const postWalkGeo = new THREE.BoxGeometry(2.8, 0.06, 1.3);
  const postWalk = new THREE.Mesh(postWalkGeo, walkMat);
  postWalk.position.set(-27.5, 0.015, 2.05);
  disposables.push(
    southLaneEastGeo,
    eastBankAveGeo,
    riverBotBridgeApproachGeo,
    riverBotWestApproachGeo,
    zooSouthApproachGeo,
    libWalkGeo,
    postWalkGeo,
  );
  group.add(
    southLaneEast,
    eastBankAve,
    riverBotBridgeApproach,
    riverBotWestApproach,
    zooSouthApproach,
    libWalk,
    postWalk,
  );

  // Master Manor Estate Driveway connecting porch (10.2, -9.8) directly onto Uptown Avenue (-8.2)
  const manorDriveGeo = new THREE.BoxGeometry(2.1, 0.07, 2.4);
  const manorDrive = new THREE.Mesh(manorDriveGeo, roadMat);
  manorDrive.position.set(10.2, 0.018, -9.4);

  // Uptown Cyber Landmark Walkways: Memory Vault (-10.5, -11.8) & Hub Spire (4.6, -12.0) -> Uptown Ave (-8.2)
  const memoryVaultWalk = new THREE.Mesh(manorDriveGeo, walkMat);
  memoryVaultWalk.position.set(-10.5, 0.014, -9.7);
  const hubSpireWalk = new THREE.Mesh(manorDriveGeo, walkMat);
  hubSpireWalk.position.set(4.6, 0.014, -9.7);
  group.add(memoryVaultWalk, hubSpireWalk);

  // Office Campus Entrance Road connecting East Outskirts Office Gate (24.5, -1.65) to Main Boulevard
  const officeDriveGeo = new THREE.BoxGeometry(2.4, 0.07, 2.2);
  const officeDrive = new THREE.Mesh(officeDriveGeo, roadMat);
  officeDrive.position.set(OFFICE_CENTER.x, 0.018, -1.6);

  // Layer 2 (top 0.046): Town Square White/Cobblestone Walkways (cleanly below black asphalt!)
  const sidePromGeo = new THREE.BoxGeometry(1.25, 0.06, 8.2);
  const westProm = new THREE.Mesh(sidePromGeo, walkMat);
  westProm.position.set(-3.8, 0.016, -4.1);
  const eastProm = new THREE.Mesh(sidePromGeo, walkMat);
  eastProm.position.set(3.8, 0.016, -4.1);
  group.add(uptownAve, westCrossSt, eastCrossSt, farEastCrossSt, southLane, manorDrive, officeDrive, westProm, eastProm);

  // Layer 1 (top 0.042): Paved South Community Venue Footpaths connecting Boulevard curb to venues
  const shortWalkGeo = new THREE.BoxGeometry(1.3, 0.06, 1.8);
  const bistroWalk = new THREE.Mesh(shortWalkGeo, walkMat);
  bistroWalk.position.set(9.4, 0.012, 2.45);
  const bakeryWalk = new THREE.Mesh(shortWalkGeo, walkMat);
  bakeryWalk.position.set(16.4, 0.012, 2.45);
  const bookshopWalk = new THREE.Mesh(shortWalkGeo, walkMat);
  bookshopWalk.position.set(-11.0, 0.012, 2.45);
  // Paved Minion Valley, Minion Tech Park & Bot Heights Expressways (trimmed flush to colony north gates!)
  const minionExpressGeo = new THREE.BoxGeometry(2.4, 0.07, 14.6);
  const minionGateWalk = new THREE.Mesh(minionExpressGeo, roadMat);
  minionGateWalk.position.set(-20.0, 0.018, 15.9);
  const minionWestExpressGeo = new THREE.BoxGeometry(2.4, 0.07, 16.0);
  const minionWestExpress = new THREE.Mesh(minionWestExpressGeo, roadMat);
  minionWestExpress.position.set(-54.0, 0.018, 16.75);
  const botExpressGeo = new THREE.BoxGeometry(2.4, 0.07, 12.9);
  const botGateWalk = new THREE.Mesh(botExpressGeo, roadMat);
  botGateWalk.position.set(56.0, 0.014, 15.05);
  disposables.push(minionExpressGeo, minionWestExpressGeo, botExpressGeo);
  group.add(minionWestExpress);
  // Paved Pool Access Road (Layer 1 top 0.042) + Viewing Apron (Layer 1b top 0.046)
  const poolWalkGeo = new THREE.BoxGeometry(1.3, 0.06, 2.25);
  const poolWalk = new THREE.Mesh(poolWalkGeo, walkMat);
  poolWalk.position.set(21.2, 0.012, 2.68);
  const poolApronGeo = new THREE.BoxGeometry(3.4, 0.06, 0.65);
  const poolApron = new THREE.Mesh(poolApronGeo, walkMat);
  poolApron.position.set(21.2, 0.016, 3.45);
  // Paved Playground Park Footpath in West Outskirts (x = -20.2)
  const pgWalkGeo = new THREE.BoxGeometry(1.25, 0.06, 2.65);
  const pgWalk = new THREE.Mesh(pgWalkGeo, walkMat);
  pgWalk.position.set(-20.2, 0.012, 2.88);
  group.add(bistroWalk, bakeryWalk, bookshopWalk, minionGateWalk, botGateWalk, poolWalk, poolApron, pgWalk);

  // Layer 5 & 6: Yellow center lane stripes & White zebra crosswalk stripes (with polygonOffset)
  const laneGeo = new THREE.BoxGeometry(1, 0.012, 0.09);
  const laneMat = new THREE.MeshLambertMaterial({
    color: 0xfacc15,
    polygonOffset: true,
    polygonOffsetFactor: -1,
    polygonOffsetUnits: -1,
  });
  const crosswalkMat = new THREE.MeshLambertMaterial({
    color: 0xf8fafc,
    polygonOffset: true,
    polygonOffsetFactor: -2,
    polygonOffsetUnits: -2,
  });
  const laneLineWest = new THREE.Mesh(laneGeo, laneMat);
  laneLineWest.position.set(0, 0.066, BOULEVARD_Z);
  laneLineWest.frustumCulled = false;
  const laneLineEast = new THREE.Mesh(laneGeo, laneMat);
  laneLineEast.position.set(0, 0.066, BOULEVARD_Z);
  laneLineEast.frustumCulled = false;
  const uptownLaneGeo = new THREE.BoxGeometry(98, 0.012, 0.07);
  const uptownLane = new THREE.Mesh(uptownLaneGeo, laneMat);
  uptownLane.position.set(13.0, 0.066, UPTOWN_AVE_Z);
  group.add(laneLineWest, laneLineEast, uptownLane);

  // Paved North-West Cinema, Night Market, Midtown Arcade & North-East Clocktower walkways (Layer 1 top 0.042)
  const northWalkGeo = new THREE.BoxGeometry(1.4, 0.06, 1.6);
  const cinemaWalk = new THREE.Mesh(northWalkGeo, walkMat);
  cinemaWalk.position.set(-18.2, 0.012, -2.2);
  const nightMarketWalk = new THREE.Mesh(northWalkGeo, walkMat);
  nightMarketWalk.position.set(-33.2, 0.012, -2.2);
  const clockWalk = new THREE.Mesh(northWalkGeo, walkMat);
  clockWalk.position.set(17.2, 0.012, -2.2);
  const arcadeWalkGeo = new THREE.BoxGeometry(1.8, 0.06, 3.6);
  const arcadeWalk = new THREE.Mesh(arcadeWalkGeo, walkMat);
  arcadeWalk.position.set(-2.0, 0.012, 11.1);
  disposables.push(arcadeWalkGeo);
  group.add(cinemaWalk, nightMarketWalk, clockWalk, arcadeWalk);

  // Crisp white zebra crosswalk stripes at major intersections, Office Gate & Far-West Campus (Layer 6 top 0.076)
  const stripeGeo = new THREE.BoxGeometry(0.9, 0.012, 0.22);
  const crosswalkXs = [-78.0, -20.2, -18.2, -14.2, 0, 9.4, 13.2, 17.2, 21.2, OFFICE_CENTER.x, 112.0, 146.0];
  const crosswalkMesh = new THREE.InstancedMesh(stripeGeo, crosswalkMat, crosswalkXs.length * 5);
  const cwDummy = new THREE.Object3D();
  let cwIdx = 0;
  for (const cx of crosswalkXs) {
    for (let s = -2; s <= 2; s++) {
      cwDummy.position.set(cx, 0.070, BOULEVARD_Z + s * 0.5);
      cwDummy.updateMatrix();
      crosswalkMesh.setMatrixAt(cwIdx++, cwDummy.matrix);
    }
  }
  crosswalkMesh.instanceMatrix.needsUpdate = true;
  group.add(crosswalkMesh);

  disposables.push(
    uptownGeo,
    crossStGeo,
    southLaneGeo,
    manorDriveGeo,
    officeDriveGeo,
    sidePromGeo,
    shortWalkGeo,
    northWalkGeo,
    poolWalkGeo,
    poolApronGeo,
    pgWalkGeo,
    laneGeo,
    uptownLaneGeo,
    laneMat,
    crosswalkMat,
    stripeGeo,
    crosswalkMesh,
  );

  // Central HQ Square Plaza Pad (cleanly between Main Blvd north curb -1.73 & Uptown Ave -7.05)
  const plazaGeo = new THREE.BoxGeometry(7.2, 0.12, 5.1);
  const plazaMat = new THREE.MeshLambertMaterial({ color: palette.plaza });
  const plaza = new THREE.Mesh(plazaGeo, plazaMat);
  plaza.position.set(OFFICE_CENTER.x, 0.04, OFFICE_CENTER.z);
  group.add(plaza);
  disposables.push(plazaGeo, plazaMat);

  // Etched Plaza Hub Seal Decal
  const sealGeo = new THREE.PlaneGeometry(6.9, 4.8);
  const sealMat = new THREE.MeshBasicMaterial({
    map: getPlazaSealTexture(),
    transparent: true,
    opacity: 0.65,
    depthWrite: false,
  });
  const seal = new THREE.Mesh(sealGeo, sealMat);
  seal.rotation.x = -Math.PI / 2;
  seal.position.set(OFFICE_CENTER.x, 0.11, OFFICE_CENTER.z);
  group.add(seal);
  disposables.push(sealGeo, sealMat);

  // Instanced paved driveways / walkways connecting every agent house & workshop cleanly to the Boulevard curb (Layer 1 top 0.042)
  const driveGeo = new THREE.BoxGeometry(1.05, 0.06, 1.0);
  const MAX_DRIVES = 256;
  const drivesMesh = new THREE.InstancedMesh(driveGeo, walkMat, MAX_DRIVES);
  drivesMesh.count = 0;
  group.add(drivesMesh);
  disposables.push(driveGeo, drivesMesh);

  // Scout Town — East Gate District beyond the old east pass (x ≥ 155), south of Main Boulevard.
  // One block (avenue + two house rows, 12 houses) per 12 Scouts, stacked southward every SCOUT_BLOCK_PITCH.
  const scoutTownGroup = new THREE.Group();
  scoutTownGroup.name = 'scout-town-district';
  const SCOUT_BLOCKS_MAX = 4;

  const scoutPadGeo = new THREE.BoxGeometry(33.0, 0.04, 11.0);
  const scoutPadMat = new THREE.MeshLambertMaterial({ color: palette.plaza });
  const scoutAveGeo = new THREE.BoxGeometry(32.0, 0.072, 2.1);
  const scoutPads: THREE.Mesh[] = [];
  const scoutAves: THREE.Mesh[] = [];
  for (let b = 0; b < SCOUT_BLOCKS_MAX; b++) {
    const z = SCOUT_AVE_Z + b * SCOUT_BLOCK_PITCH;
    const pad = new THREE.Mesh(scoutPadGeo, scoutPadMat);
    pad.position.set(SCOUT_GATE_X, 0.008, z);
    const ave = new THREE.Mesh(scoutAveGeo, roadMat);
    ave.position.set(SCOUT_GATE_X, 0.024, z);
    pad.visible = b === 0;
    ave.visible = b === 0;
    scoutPads.push(pad);
    scoutAves.push(ave);
    scoutTownGroup.add(pad, ave);
  }

  // Scout Gate Road: Main Boulevard south curb -> last Scout Avenue (length rescaled per block count)
  const scoutGateRoadGeo = new THREE.BoxGeometry(2.2, 0.07, 1);
  const scoutGateRoad = new THREE.Mesh(scoutGateRoadGeo, roadMat);
  scoutTownGroup.add(scoutGateRoad);
  group.add(scoutTownGroup);
  disposables.push(scoutPadGeo, scoutPadMat, scoutGateRoadGeo, scoutAveGeo);

  // Town Planning Office — Dedicated studio for soul-agent on North side of Main Boulevard (x = 166, z = -6.2)
  const planningGroup = new THREE.Group();
  planningGroup.name = 'town-planning-office';
  const planPadGeo = new THREE.BoxGeometry(6.4, 0.08, 5.2);
  const planPadMat = new THREE.MeshLambertMaterial({ color: palette.plaza });
  const planPad = new THREE.Mesh(planPadGeo, planPadMat);
  planPad.position.set(TOWN_PLANNING_OFFICE_POS.x, 0.02, TOWN_PLANNING_OFFICE_POS.z);

  const planBodyGeo = new THREE.BoxGeometry(5.0, 3.2, 3.6);
  const planBodyMat = new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.5, metalness: 0.25 });
  const planBody = new THREE.Mesh(planBodyGeo, planBodyMat);
  planBody.position.set(TOWN_PLANNING_OFFICE_POS.x, 1.64, TOWN_PLANNING_OFFICE_POS.z);

  const planRoofGeo = new THREE.BoxGeometry(5.5, 0.28, 4.1);
  const planRoofMat = new THREE.MeshStandardMaterial({
    color: 0xf59e0b,
    emissive: 0xd97706,
    emissiveIntensity: 0.35,
    roughness: 0.3,
  });
  const planRoof = new THREE.Mesh(planRoofGeo, planRoofMat);
  planRoof.position.set(TOWN_PLANNING_OFFICE_POS.x, 3.38, TOWN_PLANNING_OFFICE_POS.z);

  const planWalkGeo = new THREE.BoxGeometry(1.6, 0.06, 2.2);
  const planWalk = new THREE.Mesh(planWalkGeo, walkMat);
  planWalk.position.set(TOWN_PLANNING_OFFICE_POS.x, 0.014, -2.6);

  // Front glass panoramic window + Soul Director seated at glowing city-control console inside
  const planWinGeo = new THREE.BoxGeometry(3.8, 1.85, 0.08);
  const planWinMat = new THREE.MeshStandardMaterial({
    color: 0x38bdf8,
    emissive: 0x0ea5e9,
    emissiveIntensity: 0.25,
    transparent: true,
    opacity: 0.35,
    roughness: 0.1,
  });
  const planWin = new THREE.Mesh(planWinGeo, planWinMat);
  planWin.position.set(TOWN_PLANNING_OFFICE_POS.x, 1.45, TOWN_PLANNING_OFFICE_POS.z + 1.82);

  const dirDeskGeo = new THREE.BoxGeometry(2.1, 0.72, 0.85);
  const dirDeskMat = new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.45 });
  const dirDesk = new THREE.Mesh(dirDeskGeo, dirDeskMat);
  dirDesk.position.set(TOWN_PLANNING_OFFICE_POS.x, 0.42, TOWN_PLANNING_OFFICE_POS.z + 1.05);

  const dirScreenGeo = new THREE.BoxGeometry(1.4, 0.48, 0.08);
  const dirScreenMat = new THREE.MeshStandardMaterial({
    color: 0x38bdf8,
    emissive: 0x38bdf8,
    emissiveIntensity: 0.9,
  });
  const dirScreen = new THREE.Mesh(dirScreenGeo, dirScreenMat);
  dirScreen.position.set(TOWN_PLANNING_OFFICE_POS.x, 1.02, TOWN_PLANNING_OFFICE_POS.z + 1.18);

  // Stylized Soul Director seated behind the console
  const dirTorsoGeo = new THREE.CylinderGeometry(0.26, 0.32, 0.72, 8);
  const dirTorsoMat = new THREE.MeshStandardMaterial({ color: 0x6366f1, roughness: 0.4 });
  const dirTorso = new THREE.Mesh(dirTorsoGeo, dirTorsoMat);
  dirTorso.position.set(TOWN_PLANNING_OFFICE_POS.x, 0.96, TOWN_PLANNING_OFFICE_POS.z + 0.55);

  const dirHeadGeo = new THREE.SphereGeometry(0.24, 10, 8);
  const dirHeadMat = new THREE.MeshStandardMaterial({ color: 0xfde68a, roughness: 0.45 });
  const dirHead = new THREE.Mesh(dirHeadGeo, dirHeadMat);
  dirHead.position.set(TOWN_PLANNING_OFFICE_POS.x, 1.52, TOWN_PLANNING_OFFICE_POS.z + 0.55);

  planningGroup.add(
    planPad,
    planBody,
    planRoof,
    planWalk,
    planWin,
    dirDesk,
    dirScreen,
    dirTorso,
    dirHead,
  );
  group.add(planningGroup);
  disposables.push(
    planPadGeo,
    planPadMat,
    planBodyGeo,
    planBodyMat,
    planRoofGeo,
    planRoofMat,
    planWalkGeo,
    planWinGeo,
    planWinMat,
    dirDeskGeo,
    dirDeskMat,
    dirScreenGeo,
    dirScreenMat,
    dirTorsoGeo,
    dirTorsoMat,
    dirHeadGeo,
    dirHeadMat,
  );

  // Batch repeated static curbs, footpaths, cross-streets & walkways into InstancedMeshes
  const batchedTerrain = batchStaticMeshes(group, [
    roadWest,
    roadEast,
    laneLineWest,
    laneLineEast,
    scoutTownGroup,
    crosswalkMesh,
    drivesMesh,
  ]);
  disposables.push(...batchedTerrain.instancedMeshes);

  const dummy = new THREE.Object3D();

  function updateLayout(slots: BuildingSlot[], halfWidthX: number) {
    void halfWidthX;
    const scoutCount = slots.filter((s) => s.kind === 'scout').length;
    const scoutBlocks = Math.min(SCOUT_BLOCKS_MAX, Math.max(1, Math.ceil(scoutCount / SCOUT_BLOCK_CAPACITY)));
    for (let b = 0; b < SCOUT_BLOCKS_MAX; b++) {
      scoutPads[b].visible = b < scoutBlocks;
      scoutAves[b].visible = b < scoutBlocks;
    }
    const gateStartZ = BOULEVARD_Z + 1.62;
    const gateEndZ = SCOUT_AVE_Z + (scoutBlocks - 1) * SCOUT_BLOCK_PITCH;
    scoutGateRoad.scale.z = gateEndZ - gateStartZ;
    scoutGateRoad.position.set(SCOUT_GATE_X, 0.018, (gateStartZ + gateEndZ) * 0.5);
    // Bitumen Main Boulevard runs through BOTH outer tunnels, cleanly split across East River Bridge (x = 72.0 .. 84.0)
    const westStart = -166;
    const westEnd = 72.0;
    const westLen = westEnd - westStart;
    roadWest.scale.x = westLen;
    roadWest.position.x = (westStart + westEnd) * 0.5;
    laneLineWest.scale.x = westLen - 1.4;
    laneLineWest.position.x = (westStart + westEnd) * 0.5;

    const eastStart = 84.0;
    const eastEnd = 284;
    const eastLen = eastEnd - eastStart;
    roadEast.scale.x = eastLen;
    roadEast.position.x = (eastStart + eastEnd) * 0.5;
    laneLineEast.scale.x = eastLen - 1.4;
    laneLineEast.position.x = (eastStart + eastEnd) * 0.5;

    let idx = 0;
    for (const slot of slots) {
      if (
        slot.kind === 'master' ||
        slot.kind === 'minion' ||
        (slot.homePos.z >= 9.6 && slot.kind !== 'scout') ||
        idx >= MAX_DRIVES
      ) {
        continue;
      }
      const startZ = slot.porchPos.z;
      const endZ =
        slot.kind === 'scout'
          ? scoutAveZFor(slot.homePos.z)
          : startZ < -6.8
            ? UPTOWN_AVE_Z
            : startZ < BOULEVARD_Z
              ? BOULEVARD_Z - 1.55
              : BOULEVARD_Z + 1.55;
      const midZ = (startZ + endZ) * 0.5;
      const len = Math.max(0.8, Math.abs(endZ - startZ) + 0.45);
      const width = slot.id === 'workshop' ? 1.45 : 1.15;
      dummy.position.set(slot.porchPos.x, 0.012, midZ);
      dummy.rotation.set(0, 0, 0);
      dummy.scale.set(width, 1, len);
      dummy.updateMatrix();
      drivesMesh.setMatrixAt(idx++, dummy.matrix);
    }
    drivesMesh.count = idx;
    drivesMesh.instanceMatrix.needsUpdate = true;
  }

  function setEnvironment(phase: TimeOfDayPhase) {
    const p = ENVIRONMENT_PALETTES[phase];
    groundMat.map = getGrassTexture(phase);
    groundMat.needsUpdate = true;
    roadMat.map = getAsphaltRoadTexture(phase);
    roadMat.needsUpdate = true;
    walkMat.map = getCobblestoneRoadTexture(phase);
    walkMat.needsUpdate = true;
    plazaMat.color.setHex(p.plaza);
    curbMat.color.setHex(p.plaza);
    scoutPadMat.color.setHex(p.plaza);
    planPadMat.color.setHex(p.plaza);
  }

  function dispose() {
    for (const d of disposables) d.dispose();
  }

  return { group, updateLayout, setEnvironment, dispose };
}

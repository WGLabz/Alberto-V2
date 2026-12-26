import * as THREE from 'three';
import {
  BOT_AVE2_Z,
  BOT_AVE_Z,
  BOT_GATE_X,
  BOULEVARD_Z,
  MINION_AVE2_Z,
  MINION_AVE_Z,
  MINION_GATE_X,
  NORTH_FOOTPATH_Z,
  NORTH_PROMENADE_Z,
  OFFICE_EAST_WALK_X,
  OFFICE_ELEVATOR_POS,
  OFFICE_LOUNGE_SPOTS,
  OFFICE_WEST_WALK_X,
  SCOUT_AVE_Z,
  SCOUT_GATE_X,
  SOUTH_FOOTPATH_Z,
  SOUTH_PARK_LANE_Z,
  buildRoadRoute,
  clampOutOfSolids,
  isInSolidObstacle,
  isInWaterObstacle,
} from '../world/LayoutPlanner';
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
} from '../props/SoulVenuesProp';
import {
  BAKERY_SPOTS,
  BISTRO_SEATS,
  BOOKSHOP_SPOTS,
  CINEMA_SPOTS,
  NIGHT_MARKET_SPOTS,
  PLAYGROUND_SPOTS,
  POOL_VIEW_SPOTS,
  ROADSIDE_BENCHES,
  type VenueSpot,
} from '../props/CommunityProp';
import { ZOO_SPOTS } from '../props/ZooAndRiverProp';
import { ARCADE_SPOTS } from '../props/CyberCityLandmarksProp';
import { OWNER_HOUSE_VISIT_SPOTS } from '../engine/ResidentsProp';
import { createCharacterMesh, type CharacterMeshRig } from './CharacterFactory';
import type { ParkingZone, VehicleManager } from './VehicleManager';
import type { BuildingSlot, SoulIntent, SoulTraits, TimeOfDayPhase, Vec3Tuple } from '../types';

export type VenueKind =
  | 'bistro'
  | 'playground'
  | 'bakery'
  | 'bookshop'
  | 'pool'
  | 'cinema'
  | 'night_market'
  | 'arcade'
  | 'zoo'
  | 'bench'
  | 'home'
  | 'office_lounge'
  | 'owner_house'
  | 'scout_town'
  | 'town_planning_office'
  | 'central_park'
  | 'memory_library'
  | 'art_gallery'
  | 'artisan_quarter'
  | 'rooftop_observatory'
  | 'cyber_gym'
  | 'zen_garden'
  | 'music_plaza'
  | 'river_pier'
  | 'tech_coffee_lab';

export const ALL_VALID_VENUES: ReadonlyArray<VenueKind> = [
  'bistro',
  'playground',
  'bakery',
  'bookshop',
  'pool',
  'cinema',
  'night_market',
  'arcade',
  'zoo',
  'bench',
  'home',
  'office_lounge',
  'owner_house',
  'scout_town',
  'town_planning_office',
  'central_park',
  'memory_library',
  'art_gallery',
  'artisan_quarter',
  'rooftop_observatory',
  'cyber_gym',
  'zen_garden',
  'music_plaza',
  'river_pier',
  'tech_coffee_lab',
];

const SCOUT_TOWN_VISIT_SPOTS: ReadonlyArray<{
  x: number;
  y: number;
  z: number;
  facingAngle: number;
  sit: boolean;
  indoor: boolean;
}> = [
  { x: 168.5, y: 0, z: 14.0, facingAngle: 0, sit: false, indoor: false },
  { x: 173.5, y: 0, z: 14.0, facingAngle: Math.PI, sit: false, indoor: false },
  { x: 164.0, y: 0, z: 14.0, facingAngle: Math.PI / 2, sit: false, indoor: false },
  { x: 178.0, y: 0, z: 14.0, facingAngle: -Math.PI / 2, sit: false, indoor: false },
];

export type ActorMode =
  | 'sleeping_inside'
  | 'going_to_sleep'
  | 'at_home_inside'
  | 'roaming'
  | 'heading_to_venue'
  | 'at_venue'
  | 'commuting_to_office'
  | 'working_office'
  | 'office_standby'
  | 'commuting_home';

export interface InterruptedActivity {
  venue: VenueKind;
  seatIndex: number;
  remainingStaySec: number;
}

export interface AgentStorySnapshot {
  id: string;
  pos: Vec3Tuple;
  rotationY: number;
  mode: ActorMode;
  activeVenue: VenueKind;
  seatIndex: number;
  venueStaySec: number;
  interruptedActivity: InterruptedActivity | null;
  returningToVenue: boolean;
  ridingVehicleId?: string | null;
  pickupVehicleId?: string | null;
}

export interface BistroSeatRegistry {
  claimSeat(agentId: string, preferredIndex?: number): number;
  releaseSeat(agentId: string): void;
  claimVenueSpot?(agentId: string, venue: string, count: number, preferredIndex?: number): number;
  releaseVenueSpot?(agentId: string): void;
}

interface PendingTripStage {
  finalTarget: Vec3Tuple;
  parkZone: Exclude<ParkingZone, 'in_use'>;
  keepVehicleOwner: boolean;
  onArriveMode: ActorMode;
  onArriveFacing: number;
  onArriveStaySec?: number;
}

function seedFromId(id: string): number {
  let h = 0;
  for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) | 0;
  return Math.abs(h);
}

function randRange(min: number, max: number): number {
  return min + Math.random() * (max - min);
}

function lerpAngle(current: number, target: number, alpha: number): number {
  let diff = target - current;
  while (diff > Math.PI) diff -= Math.PI * 2;
  while (diff < -Math.PI) diff += Math.PI * 2;
  return current + diff * alpha;
}

function mealLabelForPhase(phase: TimeOfDayPhase, returning: boolean): string {
  const prefix = returning ? 'BACK TO ' : '';
  if (phase === 'dawn') return `${prefix}BREAKFAST · BISTRO`;
  if (phase === 'day') return `${prefix}${returning ? 'LUNCH' : 'AT LUNCH'} · BISTRO`;
  return `${prefix}${returning ? 'DINNER' : 'AT DINNER'} · BISTRO`;
}

const MAX_BUBBLE_TEX_CACHE = 64;
const activityBubbleTexCache = new Map<string, THREE.CanvasTexture>();

function getActivityBubbleTexture(text: string): THREE.CanvasTexture {
  const cached = activityBubbleTexCache.get(text);
  if (cached) {
    // Refresh LRU order
    activityBubbleTexCache.delete(text);
    activityBubbleTexCache.set(text, cached);
    return cached;
  }
  if (activityBubbleTexCache.size >= MAX_BUBBLE_TEX_CACHE) {
    const oldestKey = activityBubbleTexCache.keys().next().value;
    if (oldestKey !== undefined) {
      activityBubbleTexCache.get(oldestKey)?.dispose();
      activityBubbleTexCache.delete(oldestKey);
    }
  }
  const canvas = document.createElement('canvas');
  canvas.width = 280;
  canvas.height = 72;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.clearRect(0, 0, 280, 72);
    const x = 10;
    const y = 6;
    const w = 260;
    const h = 48;
    const r = 20;

    ctx.fillStyle = 'rgba(15, 23, 42, 0.92)';
    ctx.strokeStyle = '#38BDF8';
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(150, y + h);
    ctx.lineTo(140, y + h + 11);
    ctx.lineTo(130, y + h);
    ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = '#F8FAFC';
    ctx.font = '700 24px "Plus Jakarta Sans", ui-sans-serif, system-ui, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, 140, y + h / 2, 236);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.minFilter = THREE.LinearFilter;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  activityBubbleTexCache.set(text, tex);
  return tex;
}

export function disposeActivityBubbleTextures() {
  for (const tex of activityBubbleTexCache.values()) tex.dispose();
  activityBubbleTexCache.clear();
}

export class AgentActor {
  readonly id: string;
  readonly slot: BuildingSlot;
  readonly mesh: CharacterMeshRig;

  private vehicles: VehicleManager | null;
  private seatRegistry: BistroSeatRegistry | null;

  private mode: ActorMode = 'roaming';
  private waypoints: THREE.Vector3[] = [];
  private pos: THREE.Vector3;
  private targetYaw: number;
  private stuckSec = 0;
  private slideSign = 1;
  private rerouteAttempts = 0;
  private progressAnchorX = 0;
  private progressAnchorZ = 0;
  private progressStallSec = 0;
  private isWorking = false;

  // Shared physical vehicle state
  private ridingVehicleId: string | null = null;
  private pickupVehicleId: string | null = null;
  private bubbleSprite: THREE.Sprite;
  private bubbleMat: THREE.SpriteMaterial;
  private bubbleTimer = 0;
  private pendingArrivalBubble: string | null = null;
  private pendingPostPickup: PendingTripStage | null = null;
  private pendingPostPark: PendingTripStage | null = null;

  // Venue & interrupted-activity resume state
  private roamPauseSec = 1.5;
  private idleSec = 0;
  private venueStaySec = 0;
  private idleThresholdSec: number;
  private roamStep = 0;
  private venueStep = 0;
  private activeVenue: VenueKind = 'bistro';
  private activeSeatIndex = -1;
  private lastOwnerVisitDayKey: string | null = null;
  private activeSpot: VenueSpot | null = null;
  private interruptedActivity: InterruptedActivity | null = null;
  private returningToVenue = false;
  private seed: number;
  private soulTraits: SoulTraits | null = null;
  private lastSoulIntentTs = 0;
  private currentMood: string | null = null;
  private activeNightOuting = false;

  private lastStatus = 'online';
  private lastHasHitl = false;
  private lastLabel: string;
  private lastTheme: 'dark' | 'light';
  private lastPhase: TimeOfDayPhase = 'day';
  private hasInitialSync = false;

  constructor(
    slot: BuildingSlot,
    label: string,
    initialTheme: 'dark' | 'light',
    vehicles: VehicleManager | null = null,
    seatRegistry: BistroSeatRegistry | null = null,
  ) {
    this.id = slot.id;
    this.slot = slot;
    this.vehicles = vehicles;
    this.seatRegistry = seatRegistry;
    this.lastLabel = label;
    this.lastTheme = initialTheme;
    this.seed = seedFromId(slot.id);
    this.roamPauseSec = randRange(1.0, 4.5);
    this.idleThresholdSec = randRange(9, 20);
    this.mesh = createCharacterMesh(slot.id, slot.kind, label, initialTheme);
    this.pos = new THREE.Vector3(slot.porchPos.x, 0, slot.porchPos.z);
    this.progressAnchorX = this.pos.x;
    this.progressAnchorZ = this.pos.z;
    this.targetYaw = slot.facingAngle;
    this.mesh.group.position.copy(this.pos);
    this.mesh.group.rotation.y = slot.facingAngle;

    this.bubbleMat = new THREE.SpriteMaterial({
      map: getActivityBubbleTexture('On it!'),
      transparent: true,
      depthTest: true,
    });
    this.bubbleSprite = new THREE.Sprite(this.bubbleMat);
    const bubbleY =
      slot.kind === 'master' ? 2.38 : slot.kind === 'minion' ? 1.72 : slot.kind === 'helper' ? 1.24 : 2.08;
    this.bubbleSprite.position.set(0, bubbleY, 0);
    this.bubbleSprite.scale.set(1.06, 0.28, 1);
    this.bubbleSprite.visible = false;
    this.mesh.group.add(this.bubbleSprite);
  }

  private showBubble(text: string, durationSec = 2.8) {
    this.bubbleMat.map = getActivityBubbleTexture(text);
    this.bubbleMat.depthTest = !(this.isWorking || this.lastHasHitl);
    this.bubbleMat.needsUpdate = true;
    this.bubbleSprite.visible = true;
    this.bubbleTimer = durationSec;
  }

  get currentPosition(): THREE.Vector3 {
    return this.pos;
  }

  get currentMode(): ActorMode {
    return this.mode;
  }

  get currentRidingVehicleId(): string | null {
    return this.ridingVehicleId;
  }

  get currentInterruptedActivity(): InterruptedActivity | null {
    return this.interruptedActivity;
  }

  get isActuallySleepingInside(): boolean {
    return this.mode === 'sleeping_inside';
  }

  get isPlayingAtPlayground(): boolean {
    return this.mode === 'at_venue' && this.activeVenue === 'playground';
  }

  get isVisitingOwnerHouse(): boolean {
    return (
      (this.mode === 'heading_to_venue' || this.mode === 'at_venue') &&
      this.activeVenue === 'owner_house'
    );
  }

  get isSeated(): boolean {
    if (this.waypoints.length > 0 || this.ridingVehicleId !== null) return false;
    if (this.mode === 'working_office' || this.mode === 'office_standby') return true;
    if (this.mode === 'at_venue') {
      if (this.activeSpot?.sit !== undefined) return Boolean(this.activeSpot.sit);
      if (
        this.activeVenue === 'bistro' ||
        this.activeVenue === 'playground' ||
        this.activeVenue === 'bench' ||
        this.activeVenue === 'night_market'
      ) {
        return true;
      }
    }
    return false;
  }

  get isCommuting(): boolean {
    if (this.waypoints.length === 0) return false;
    if (Math.abs(this.waypoints[0].y - this.pos.y) > 0.15) return true;
    return (
      this.mode === 'commuting_to_office' ||
      this.mode === 'commuting_home' ||
      this.mode === 'going_to_sleep'
    );
  }

  get isMoving(): boolean {
    return this.waypoints.length > 0;
  }

  private get laneZ(): number {
    // Mounted bikes/scooters ride on asphalt Boulevard lanes; walkers use dedicated stone footpaths.
    return this.slot.kind === 'minion' ? BOULEVARD_Z + 0.5 : BOULEVARD_Z - 0.35;
  }

  private boulevardLaneFor(target: Vec3Tuple): number {
    if (this.ridingVehicleId !== null) {
      return this.laneZ;
    }
    return this.pos.z + target.z < 0 ? NORTH_FOOTPATH_Z : SOUTH_FOOTPATH_Z;
  }

  private get preferredVehicleKind(): 'bicycle' | 'scooter' {
    return this.slot.kind === 'minion' ? 'scooter' : 'bicycle';
  }

  private refreshPlate(activityBadge?: string) {
    this.mesh.setVisualState({
      status: this.lastStatus,
      hasHitl: this.lastHasHitl,
      label: this.lastLabel,
      theme: this.lastTheme,
      activityBadge,
    });
  }

  private setRoadWaypoints(target: Vec3Tuple) {
    const pts = buildRoadRoute(
      { x: this.pos.x, y: this.pos.y, z: this.pos.z },
      target,
      this.boulevardLaneFor(target),
    );
    this.waypoints = pts.map((p) => new THREE.Vector3(p.x, p.y, p.z));
  }

  private routeDistance(target: Vec3Tuple): number {
    const pts = buildRoadRoute(
      { x: this.pos.x, y: this.pos.y, z: this.pos.z },
      target,
      this.boulevardLaneFor(target),
    );
    let total = 0;
    let prev: Vec3Tuple = { x: this.pos.x, y: this.pos.y, z: this.pos.z };
    for (const p of pts) {
      total += Math.hypot(p.x - prev.x, p.y - prev.y, p.z - prev.z);
      prev = p;
    }
    return total;
  }

  /**
   * Plans a physically connected trip:
   * - If already riding a vehicle: rides to parkZone rack, parks it there, then walks inside to finalTarget.
   * - If a shared vehicle is owned (e.g. parked outside office/cafe) or free nearby on a long trip (> 4.2u):
   *   walks to that vehicle's real location, mounts it, rides to parkZone rack, parks it, then walks to finalTarget.
   * - Otherwise walks along roads/sidewalks straight to finalTarget.
   */
  private planConnectedTrip(stage: PendingTripStage, allowVehicle: boolean) {
    const prevPickupId = this.pickupVehicleId;
    this.pickupVehicleId = null;
    this.pendingPostPickup = null;
    this.pendingPostPark = null;

    const releaseAbandonedPickup = (chosenId: string | null) => {
      if (prevPickupId && prevPickupId !== chosenId && this.vehicles) {
        this.vehicles.releaseReservation(prevPickupId, this.id);
      }
    };

    // Already mounted on a vehicle -> ride to the destination's parking rack first
    if (this.ridingVehicleId && this.vehicles) {
      releaseAbandonedPickup(this.ridingVehicleId);
      const parkPos = this.vehicles.getParkingTarget(
        stage.parkZone,
        stage.finalTarget,
        this.ridingVehicleId,
      );
      this.pendingPostPark = stage;
      this.setRoadWaypoints(parkPos);
      if (this.waypoints.length === 0) {
        this.finishAtParkTarget(stage);
      }
      return;
    }

    if (allowVehicle && this.vehicles && this.slot.kind !== 'helper') {
      const tripDist = this.routeDistance(stage.finalTarget);
      const candidate =
        tripDist > 4.2
          ? this.vehicles.findVehicleForAgent(
              this.id,
              this.preferredVehicleKind,
              { x: this.pos.x, y: this.pos.y, z: this.pos.z },
              tripDist,
            )
          : null;

      if (candidate && this.vehicles.reserve(candidate.id, this.id)) {
        releaseAbandonedPickup(candidate.id);
        const distToBike = Math.hypot(candidate.pos.x - this.pos.x, candidate.pos.z - this.pos.z);
        if (distToBike <= 0.65) {
          // Right next to our parked vehicle -> mount immediately and ride to destination parking rack
          if (this.vehicles.mount(candidate.id, this.id)) {
            this.ridingVehicleId = candidate.id;
            this.mesh.setRiding(true);
            const parkPos = this.vehicles.getParkingTarget(
              stage.parkZone,
              stage.finalTarget,
              candidate.id,
            );
            this.pendingPostPark = stage;
            this.setRoadWaypoints(parkPos);
            if (this.waypoints.length === 0) {
              this.finishAtParkTarget(stage);
            }
            return;
          }
        } else {
          // Walk cleanly along roads to the vehicle's actual current spot, then mount & ride!
          this.pickupVehicleId = candidate.id;
          this.pendingPostPickup = stage;
          this.setRoadWaypoints(candidate.pos);
          return;
        }
      }
    }

    releaseAbandonedPickup(null);
    // Pure walking trip along roads & footpaths
    this.pendingPostPark = stage;
    this.setRoadWaypoints(stage.finalTarget);
    if (this.waypoints.length === 0) {
      this.pendingPostPark = null;
      this.completeStageArrival(stage);
    }
  }

  private finishAtParkTarget(stage: PendingTripStage) {
    this.parkActiveVehicle(stage.parkZone, stage.finalTarget, stage.keepVehicleOwner);
    const walkDist = Math.hypot(
      stage.finalTarget.x - this.pos.x,
      stage.finalTarget.y - this.pos.y,
      stage.finalTarget.z - this.pos.z,
    );
    if (walkDist > 0.25) {
      this.setRoadWaypoints(stage.finalTarget);
      if (this.waypoints.length === 0) {
        this.pendingPostPark = null;
        this.completeStageArrival(stage);
      }
    } else {
      this.pendingPostPark = null;
      this.completeStageArrival(stage);
    }
  }

  private parkActiveVehicle(zone: Exclude<ParkingZone, 'in_use'>, fallbackPos: Vec3Tuple, keepOwner: boolean) {
    if (this.ridingVehicleId && this.vehicles) {
      this.vehicles.park(this.ridingVehicleId, zone, fallbackPos, keepOwner);
      this.ridingVehicleId = null;
      this.mesh.setRiding(false);
    }
  }

  private releaseBistroSeat() {
    if (this.activeSeatIndex >= 0) {
      this.seatRegistry?.releaseSeat(this.id);
      this.activeSeatIndex = -1;
    }
    this.seatRegistry?.releaseVenueSpot?.(this.id);
  }

  private pickSpotIndex(length: number, preferredSeat?: number, venue?: VenueKind): number {
    if (venue && this.seatRegistry?.claimVenueSpot) {
      return this.seatRegistry.claimVenueSpot(this.id, venue, length, preferredSeat);
    }
    return preferredSeat !== undefined && preferredSeat >= 0
      ? preferredSeat % length
      : (this.seed + this.venueStep) % length;
  }

  private resolveVenueSpot(venue: VenueKind, preferredSeat?: number): { spot: VenueSpot; seatIndex: number } {
    if (venue === 'bistro') {
      const seatIdx = this.seatRegistry
        ? this.seatRegistry.claimSeat(this.id, preferredSeat)
        : this.pickSpotIndex(BISTRO_SEATS.length, preferredSeat);
      return { spot: BISTRO_SEATS[seatIdx], seatIndex: seatIdx };
    }
    if (venue === 'playground') {
      const idx = this.pickSpotIndex(PLAYGROUND_SPOTS.length, preferredSeat, venue);
      return { spot: PLAYGROUND_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'bakery') {
      const idx = this.pickSpotIndex(BAKERY_SPOTS.length, preferredSeat, venue);
      return { spot: BAKERY_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'pool') {
      const idx = this.pickSpotIndex(POOL_VIEW_SPOTS.length, preferredSeat, venue);
      return { spot: POOL_VIEW_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'cinema') {
      const idx = this.pickSpotIndex(CINEMA_SPOTS.length, preferredSeat, venue);
      return { spot: CINEMA_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'night_market') {
      const idx = this.pickSpotIndex(NIGHT_MARKET_SPOTS.length, preferredSeat, venue);
      return { spot: NIGHT_MARKET_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'arcade') {
      const idx = this.pickSpotIndex(ARCADE_SPOTS.length, preferredSeat, venue);
      return { spot: ARCADE_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'zoo') {
      const idx = this.pickSpotIndex(ZOO_SPOTS.length, preferredSeat, venue);
      return { spot: ZOO_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'bench') {
      const idx = this.pickSpotIndex(ROADSIDE_BENCHES.length, preferredSeat, venue);
      return { spot: ROADSIDE_BENCHES[idx], seatIndex: idx };
    }
    if (venue === 'owner_house') {
      const idx = this.pickSpotIndex(OWNER_HOUSE_VISIT_SPOTS.length, preferredSeat, venue);
      return { spot: OWNER_HOUSE_VISIT_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'scout_town') {
      const idx = this.pickSpotIndex(SCOUT_TOWN_VISIT_SPOTS.length, preferredSeat, venue);
      return { spot: SCOUT_TOWN_VISIT_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'town_planning_office') {
      return {
        spot: { x: 166.0, y: 0, z: -3.2, facingAngle: 0, sit: false, indoor: false },
        seatIndex: 0,
      };
    }
    if (venue === 'central_park') {
      const idx = this.pickSpotIndex(CENTRAL_PARK_SPOTS.length, preferredSeat, venue);
      return { spot: CENTRAL_PARK_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'memory_library') {
      const idx = this.pickSpotIndex(MEMORY_LIBRARY_SPOTS.length, preferredSeat, venue);
      return { spot: MEMORY_LIBRARY_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'art_gallery') {
      const idx = this.pickSpotIndex(ART_GALLERY_SPOTS.length, preferredSeat, venue);
      return { spot: ART_GALLERY_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'artisan_quarter') {
      const idx = this.pickSpotIndex(ARTISAN_QUARTER_SPOTS.length, preferredSeat, venue);
      return { spot: ARTISAN_QUARTER_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'rooftop_observatory') {
      const idx = this.pickSpotIndex(ROOFTOP_OBSERVATORY_SPOTS.length, preferredSeat, venue);
      return { spot: ROOFTOP_OBSERVATORY_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'cyber_gym') {
      const idx = this.pickSpotIndex(CYBER_GYM_SPOTS.length, preferredSeat, venue);
      return { spot: CYBER_GYM_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'zen_garden') {
      const idx = this.pickSpotIndex(ZEN_GARDEN_SPOTS.length, preferredSeat, venue);
      return { spot: ZEN_GARDEN_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'music_plaza') {
      const idx = this.pickSpotIndex(MUSIC_PLAZA_SPOTS.length, preferredSeat, venue);
      return { spot: MUSIC_PLAZA_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'river_pier') {
      const idx = this.pickSpotIndex(RIVER_PIER_SPOTS.length, preferredSeat, venue);
      return { spot: RIVER_PIER_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'tech_coffee_lab') {
      const idx = this.pickSpotIndex(TECH_COFFEE_LAB_SPOTS.length, preferredSeat, venue);
      return { spot: TECH_COFFEE_LAB_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'office_lounge') {
      const idx = this.pickSpotIndex(OFFICE_LOUNGE_SPOTS.length, preferredSeat, venue);
      return { spot: OFFICE_LOUNGE_SPOTS[idx], seatIndex: idx };
    }
    if (venue === 'home') {
      return {
        spot: {
          x: this.slot.porchPos.x,
          y: 0,
          z: this.slot.porchPos.z,
          facingAngle: this.slot.facingAngle,
          sit: false,
          indoor: true,
        },
        seatIndex: -1,
      };
    }
    const idx = this.pickSpotIndex(BOOKSHOP_SPOTS.length, preferredSeat, venue);
    return { spot: BOOKSHOP_SPOTS[idx], seatIndex: idx };
  }

  private shouldSleepNaturally(status: string, phase: TimeOfDayPhase, working: boolean): boolean {
    if (status === 'offline') return true;
    if (working) return false;
    if (phase !== 'night') return false;
    if (this.soulTraits?.chronotype === 'night_owl') return false;
    // Daytime chronotypes (early_bird, day_walker) always sleep at night unless actively working
    if (this.soulTraits?.chronotype === 'early_bird' || this.soulTraits?.chronotype === 'day_walker') {
      return true;
    }
    if (this.activeNightOuting) return false;
    return true;
  }

  syncState(opts: {
    status: string;
    isPacketActive: boolean;
    hasHitl: boolean;
    label: string;
    theme: 'dark' | 'light';
    phase: TimeOfDayPhase;
    soul?: SoulTraits;
    soulIntent?: SoulIntent;
  }) {
    if (opts.soul) {
      this.soulTraits = opts.soul;
      this.mesh.setSoulAppearance(opts.soul.accessory, opts.soul.accent_color);
    }
    const working = opts.status === 'working' || opts.isPacketActive;
    const isDaytimeChronotype =
      this.soulTraits?.chronotype === 'early_bird' || this.soulTraits?.chronotype === 'day_walker';
    if (opts.phase !== 'night' || isDaytimeChronotype) {
      this.activeNightOuting = false;
    } else if (
      !working &&
      opts.status !== 'offline' &&
      this.soulTraits === null &&
      opts.soulIntent &&
      (opts.soulIntent.ts ?? 0) > this.lastSoulIntentTs &&
      opts.soulIntent.target_venue !== 'home'
    ) {
      this.activeNightOuting = true;
    }
    // Offline agents always sleep; at night, non-working early_bird/day_walker agents sleep at home
    // (and never get woken by stale or ambient SoulDirector intents). Only working or night_owl stays awake.
    const sleeping = this.shouldSleepNaturally(opts.status, opts.phase, working);
    this.isWorking = working;
    this.lastStatus = opts.status;
    this.lastHasHitl = opts.hasHitl;
    this.bubbleMat.depthTest = !(working || opts.hasHitl);
    this.lastLabel = opts.label;
    this.lastTheme = opts.theme;
    this.lastPhase = opts.phase;

    const isInitial = !this.hasInitialSync;
    this.hasInitialSync = true;

    const currentBadge =
      this.mode === 'going_to_sleep'
        ? 'HEADING HOME · SLEEP'
        : this.mode === 'office_standby'
          ? 'AT OFFICE · STANDBY'
          : this.mode === 'at_venue' || this.mode === 'heading_to_venue'
            ? this.venueBadge(opts.phase)
            : undefined;
    this.refreshPlate(currentBadge);

    if (sleeping) {
      this.currentMood = null;
      if (this.mode === 'sleeping_inside') return;
      // On initial page load when already sleeping, or already relaxing inside own home, sleep immediately
      if (isInitial || this.mode === 'at_home_inside') {
        this.mode = 'sleeping_inside';
        this.waypoints = [];
        this.releaseBistroSeat();
        this.parkActiveVehicle('home', this.slot.porchPos, false);
        this.vehicles?.releaseAgent(this.id, 'home', this.slot.porchPos);
        this.pos.set(this.slot.homePos.x, 0, this.slot.homePos.z);
        this.mesh.group.position.copy(this.pos);
        this.mesh.group.visible = false;
        this.refreshPlate(undefined);
        return;
      }
      // Connected story: walk/ride home, park bike, enter front door, THEN sleep!
      if (this.mode !== 'going_to_sleep') {
        this.mode = 'going_to_sleep';
        this.pendingArrivalBubble = null;
        this.interruptedActivity = null;
        this.returningToVenue = false;
        this.releaseBistroSeat();
        this.refreshPlate('HEADING HOME · SLEEP');
        this.showBubble('Heading home');
        this.planConnectedTrip(
          {
            finalTarget: { x: this.slot.porchPos.x, y: 0, z: this.slot.porchPos.z },
            parkZone: 'home',
            keepVehicleOwner: false,
            onArriveMode: 'sleeping_inside',
            onArriveFacing: this.slot.facingAngle,
          },
          true,
        );
      }
      return;
    }

    if (!this.mesh.group.visible && this.mode !== 'at_home_inside') {
      this.mesh.group.visible = true;
      this.pos.set(this.slot.porchPos.x, 0, this.slot.porchPos.z);
      this.mesh.group.position.copy(this.pos);
    }

    // Cancel pending walk-home-to-sleep if agent wakes up mid-way
    if (this.mode === 'going_to_sleep') {
      if (this.pickupVehicleId && this.vehicles) {
        this.vehicles.releaseReservation(this.pickupVehicleId, this.id);
      }
      this.mode = 'roaming';
      this.waypoints = [];
      this.pendingPostPark = null;
      this.pendingPostPickup = null;
      this.pickupVehicleId = null;
      // If waking to roam (not immediately heading to work), park any mounted bike cleanly at curb
      if (!working && this.ridingVehicleId) {
        this.parkActiveVehicle('home', { x: this.pos.x, y: 0, z: this.pos.z }, false);
      }
      this.roamPauseSec = 1.2;
      this.refreshPlate(undefined);
    }

    if (working) {
      this.currentMood = null;
      this.idleSec = 0;
      if (this.mode === 'office_standby') {
        // Already at office desk waiting for follow-up query -> start working immediately!
        this.mode = 'working_office';
        this.refreshPlate(undefined);
      } else if (this.mode !== 'commuting_to_office' && this.mode !== 'working_office') {
        // Step out front door if currently relaxing inside home
        if (this.mode === 'at_home_inside') {
          this.pos.set(this.slot.porchPos.x, 0, this.slot.porchPos.z);
          this.mesh.group.position.copy(this.pos);
          this.mesh.group.visible = true;
        }
        // Save interrupted venue activity (e.g. having lunch at Bistro) so we return right after work!
        if (this.mode === 'at_venue' || this.mode === 'heading_to_venue') {
          this.interruptedActivity = {
            venue: this.activeVenue,
            seatIndex: this.activeSeatIndex,
            remainingStaySec:
              this.mode === 'at_venue' ? Math.max(8, this.venueStaySec) : 16 + (this.seed % 8),
          };
          this.releaseBistroSeat();
        }
        this.returningToVenue = false;
        this.pendingArrivalBubble = null;
        this.mode = 'commuting_to_office';
        this.refreshPlate(undefined);
        this.showBubble('On it!');
        this.planConnectedTrip(
          {
            finalTarget: {
              x: this.slot.officeDeskPos.x,
              y: this.slot.officeDeskPos.y,
              z: this.slot.officeDeskPos.z,
            },
            parkZone: this.officeParkZone(),
            keepVehicleOwner: true, // Keep bike reserved outside Office until work ends!
            onArriveMode: 'working_office',
            onArriveFacing: Math.PI, // Face North toward desk monitor
          },
          true,
        );
      }
    } else if (this.mode === 'working_office' || this.mode === 'commuting_to_office') {
      this.idleSec = 0;
      // Resume interrupted activity (e.g. head right back to lunch at Bistro!)
      if (this.interruptedActivity) {
        const resume = this.interruptedActivity;
        this.interruptedActivity = null;
        this.dispatchToVenue(resume.venue, resume.remainingStaySec, resume.seatIndex, true);
      } else if (this.mode === 'working_office') {
        // Stay at office desk for a standby window in case user sends a follow-up query
        this.mode = 'office_standby';
        this.venueStaySec = randRange(24, 36);
        this.refreshPlate('AT OFFICE · STANDBY');
        this.showBubble('Standby');
      } else if (this.mode === 'commuting_to_office') {
        // Fast turn finished mid-commute -> still finish trip to desk and wait in standby
        if (this.pendingPostPark) this.pendingPostPark.onArriveMode = 'office_standby';
        if (this.pendingPostPickup) this.pendingPostPickup.onArriveMode = 'office_standby';
      } else {
        this.mode = 'commuting_home';
        this.planConnectedTrip(
          {
            finalTarget: {
              x: this.slot.porchPos.x,
              y: 0,
              z: this.slot.porchPos.z,
            },
            parkZone: 'home',
            keepVehicleOwner: false, // Release vehicle at home curb so others can borrow if needed
            onArriveMode: 'roaming',
            onArriveFacing: this.slot.facingAngle,
          },
          true,
        );
      }
    } else if (this.mode === 'sleeping_inside') {
      this.mode = 'roaming';
      this.idleSec = 0;
      this.roamPauseSec = 1.5;
    }

    if (
      opts.phase !== 'dusk' &&
      this.activeVenue === 'music_plaza' &&
      (this.mode === 'at_venue' || this.mode === 'heading_to_venue')
    ) {
      // Amphitheater closes after evening — wrap up visit cleanly
      this.venueStaySec = Math.min(this.venueStaySec, 1.5);
    }

    if (!working && opts.soulIntent && (opts.soulIntent.ts ?? 0) > this.lastSoulIntentTs) {
      this.applySoulIntent(opts.soulIntent);
    }
  }

  private isRainingNow = false;

  private officeParkZone(): Exclude<ParkingZone, 'in_use'> {
    return this.id === 'soul-agent' || this.slot.kind === 'scout' ? 'home' : 'office';
  }

  private isOfficeAllowed(): boolean {
    return (
      this.mode === 'commuting_to_office' ||
      this.mode === 'working_office' ||
      this.mode === 'office_standby' ||
      this.activeVenue === 'office_lounge'
    );
  }

  private refreshUmbrella() {
    const indoors =
      this.mode === 'sleeping_inside' ||
      this.mode === 'at_home_inside' ||
      this.mode === 'working_office' ||
      this.mode === 'office_standby' ||
      (this.mode === 'at_venue' && Boolean(this.activeSpot?.indoor));
    this.mesh.setUmbrella(this.isRainingNow && !indoors && this.ridingVehicleId === null);
  }

  setRaining(raining: boolean) {
    this.isRainingNow = raining;
    this.refreshUmbrella();
  }

  /** Apply a live LLM SoulDirector intent without ever interrupting active Office work. */
  applySoulIntent(intent: SoulIntent) {
    if (
      this.lastStatus === 'offline' ||
      this.isWorking ||
      this.mode === 'working_office' ||
      this.mode === 'commuting_to_office'
    ) {
      return;
    }
    if (this.lastPhase === 'night') {
      const isDaytimeChronotype =
        this.soulTraits?.chronotype === 'early_bird' || this.soulTraits?.chronotype === 'day_walker';
      if (isDaytimeChronotype || intent.target_venue === 'home') {
        this.lastSoulIntentTs = intent.ts ?? Date.now();
        this.activeNightOuting = false;
        return;
      }
    }
    if (this.mode === 'sleeping_inside' || this.mode === 'going_to_sleep') {
      // Allow an explicit late-night non-home outing only when the agent is online/awake-capable
      if (this.lastPhase !== 'night') return;
      this.activeNightOuting = true;
      if (!this.mesh.group.visible) {
        this.pos.set(this.slot.porchPos.x, 0, this.slot.porchPos.z);
        this.mesh.group.position.copy(this.pos);
        this.mesh.group.visible = true;
      }
    } else if (this.lastPhase === 'night' && intent.target_venue !== 'home') {
      this.activeNightOuting = true;
    }
    this.lastSoulIntentTs = intent.ts ?? Date.now();
    this.currentMood = intent.mood ? intent.mood.trim().toLowerCase() : null;
    let target: VenueKind = ALL_VALID_VENUES.includes(intent.target_venue as VenueKind)
      ? (intent.target_venue as VenueKind)
      : 'bistro';
    if (target === 'music_plaza' && this.lastPhase !== 'dusk') {
      target = this.lastPhase === 'night' ? 'night_market' : 'bistro';
    }
    // Social Pairing Movement: when paired via social_with, claim adjacent facing seats (0 & 1)
    let preferredSeat: number | undefined;
    if (intent.social_with) {
      preferredSeat = this.id < intent.social_with ? 0 : 1;
    }
    this.dispatchToVenue(target, Math.max(14, Math.min(90, intent.stay_sec || 40)), preferredSeat, false);
    if (intent.bubble && intent.bubble.trim()) {
      const line = intent.bubble.trim().slice(0, 44);
      this.pendingArrivalBubble = line;
      this.showBubble(line);
    } else if (this.currentMood) {
      this.pendingArrivalBubble = null;
      this.showBubble(`Feeling ${this.currentMood}`);
    }
  }

  private venueBadge(phase: TimeOfDayPhase): string {
    const moodTag = this.currentMood ? ` · ${this.currentMood.toUpperCase()}` : '';
    if (this.activeVenue === 'playground') {
      return `${this.returningToVenue ? 'BACK TO PLAYGROUND' : 'PLAYING · PLAYGROUND'}${moodTag}`;
    }
    if (this.activeVenue === 'bakery') {
      return `${this.returningToVenue ? 'BACK TO BAKERY' : 'AT BAKERY · TREATS'}${moodTag}`;
    }
    if (this.activeVenue === 'bookshop') {
      return `${this.returningToVenue ? 'BACK TO BOOKSHOP' : 'BROWSING · BOOKSHOP'}${moodTag}`;
    }
    if (this.activeVenue === 'pool') {
      return `${this.returningToVenue ? 'BACK TO POOL' : 'RELAXING · POOL'}${moodTag}`;
    }
    if (this.activeVenue === 'cinema') {
      return `${this.returningToVenue ? 'BACK TO CINEMA' : 'AT CINEMA · MOVIE'}${moodTag}`;
    }
    if (this.activeVenue === 'night_market') {
      return `${this.returningToVenue ? 'BACK TO NIGHT MARKET' : 'NIGHT MARKET · RAMEN'}${moodTag}`;
    }
    if (this.activeVenue === 'arcade') {
      return `${this.returningToVenue ? 'BACK TO ARCADE' : 'GAMING · CYBER ARCADE'}${moodTag}`;
    }
    if (this.activeVenue === 'owner_house') {
      return `${this.returningToVenue ? 'BACK TO OWNER' : 'VISITING · OWNER HOUSE'}${moodTag}`;
    }
    if (this.activeVenue === 'scout_town') {
      return `${this.returningToVenue ? 'BACK TO SCOUT TOWN' : 'VISITING · SCOUT TOWN'}${moodTag}`;
    }
    if (this.activeVenue === 'town_planning_office') {
      return `${this.returningToVenue ? 'BACK TO PLANNING' : 'TOWN PLANNING OFFICE'}${moodTag}`;
    }
    if (this.activeVenue === 'central_park') {
      return `${this.returningToVenue ? 'BACK TO PARK' : 'STROLLING · CENTRAL PARK'}${moodTag}`;
    }
    if (this.activeVenue === 'memory_library') {
      return `${this.returningToVenue ? 'BACK TO LIBRARY' : 'STUDYING · MEMORY LIBRARY'}${moodTag}`;
    }
    if (this.activeVenue === 'art_gallery') {
      return `${this.returningToVenue ? 'BACK TO GALLERY' : 'AT ART GALLERY'}${moodTag}`;
    }
    if (this.activeVenue === 'artisan_quarter') {
      return `${this.returningToVenue ? 'BACK TO TOOLWORKS' : 'VISITING · ARTISAN QUARTER'}${moodTag}`;
    }
    if (this.activeVenue === 'rooftop_observatory') {
      return `${this.returningToVenue ? 'BACK TO OBSERVATORY' : 'STARGAZING · OBSERVATORY'}${moodTag}`;
    }
    if (this.activeVenue === 'cyber_gym') {
      return `${this.returningToVenue ? 'BACK TO DOJO' : 'TRAINING · NEON DOJO'}${moodTag}`;
    }
    if (this.activeVenue === 'zen_garden') {
      return `${this.returningToVenue ? 'BACK TO ZEN GARDEN' : 'TEA · ZEN GARDEN'}${moodTag}`;
    }
    if (this.activeVenue === 'music_plaza') {
      return `${this.returningToVenue ? 'BACK TO STAGE' : 'CONCERT · NEON STAGE'}${moodTag}`;
    }
    if (this.activeVenue === 'river_pier') {
      return `${this.returningToVenue ? 'BACK TO PIER' : 'RELAXING · RIVER PIER'}${moodTag}`;
    }
    if (this.activeVenue === 'tech_coffee_lab') {
      return `${this.returningToVenue ? 'BACK TO COFFEE LAB' : 'AT COFFEE LAB'}${moodTag}`;
    }
    if (this.activeVenue === 'zoo') {
      return `${this.returningToVenue ? 'BACK TO ZOO' : 'VISITING · CITY ZOO'}${moodTag}`;
    }
    if (this.activeVenue === 'bench') {
      return `${this.returningToVenue ? 'BACK TO BENCH' : 'RELAXING · BENCH'}${moodTag}`;
    }
    if (this.activeVenue === 'home') {
      return `RELAXING · AT HOME${moodTag}`;
    }
    if (this.activeVenue === 'office_lounge') {
      const loungeSpot = OFFICE_LOUNGE_SPOTS[Math.max(0, this.activeSeatIndex) % OFFICE_LOUNGE_SPOTS.length];
      return `${loungeSpot.kind === 'play' ? 'OFFICE PLAY AREA' : 'OFFICE CAFÉ · BREAK'}${moodTag}`;
    }
    return `${mealLabelForPhase(phase, this.returningToVenue)}${moodTag}`;
  }

  /** Public helper (also useful for tests/story triggers) to dispatch agent to a venue. */
  dispatchToVenue(
    venue: VenueKind,
    staySec = 16 + (this.seed % 8),
    preferredSeat?: number,
    isResume = false,
  ) {
    if (this.mode === 'at_home_inside' && venue !== 'home') {
      this.pos.set(this.slot.porchPos.x, 0, this.slot.porchPos.z);
      this.mesh.group.position.copy(this.pos);
      this.mesh.group.visible = true;
    }
    this.releaseBistroSeat();
    this.activeVenue = venue;
    this.returningToVenue = isResume;
    this.mode = 'heading_to_venue';
    const { spot, seatIndex } = this.resolveVenueSpot(venue, preferredSeat);
    this.activeSpot = spot;
    this.activeSeatIndex = seatIndex;

    this.planConnectedTrip(
      {
        finalTarget: { x: spot.x, y: spot.y, z: spot.z },
        parkZone:
          venue === 'bench' || venue === 'owner_house' || venue === 'scout_town' || venue === 'town_planning_office'
            ? 'home'
            : venue === 'office_lounge'
              ? 'office'
              : venue,
        keepVehicleOwner: venue !== 'home',
        onArriveMode: venue === 'home' ? 'at_home_inside' : 'at_venue',
        onArriveFacing: spot.facingAngle,
        onArriveStaySec: staySec,
      },
      venue !== 'office_lounge',
    );
    this.refreshPlate(this.venueBadge(this.lastPhase));
    if (venue === 'office_lounge') {
      const loungeSpot = OFFICE_LOUNGE_SPOTS[Math.max(0, this.activeSeatIndex) % OFFICE_LOUNGE_SPOTS.length];
      this.showBubble(loungeSpot.kind === 'play' ? 'Ping-pong!' : 'Coffee break');
    } else if (venue === 'bistro') {
      this.showBubble('Bistro time');
    } else if (this.activeVenue === 'owner_house') {
      this.showBubble('Daily visit to Owner house!');
    }
  }

  private todayVisitKey(): string {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  }

  private hasVisitedOwnerToday(): boolean {
    const key = this.todayVisitKey();
    if (this.lastOwnerVisitDayKey === key) return true;
    try {
      const saved = window.localStorage?.getItem('alberto_butler_owner_visit_day_v1');
      if (saved === key) {
        this.lastOwnerVisitDayKey = key;
        return true;
      }
    } catch {
      // Ignore storage errors in headless/test environments
    }
    return false;
  }

  private markVisitedOwnerToday(): void {
    const key = this.todayVisitKey();
    this.lastOwnerVisitDayKey = key;
    try {
      window.localStorage?.setItem('alberto_butler_owner_visit_day_v1', key);
    } catch {
      // Ignore storage errors
    }
  }

  private headToCommunityVenue() {
    this.currentMood = null;
    this.venueStep++;
    // Realistic daily ritual: Master Butler visits the Owner's Family Residence in Homevale at least once a day
    if (this.slot.kind === 'master' && !this.hasVisitedOwnerToday()) {
      this.markVisitedOwnerToday();
      this.dispatchToVenue('owner_house', 24, undefined, false);
      return;
    }
    // Time-of-day weighted random venue pool (never repeats exact same venue twice in a row)
    const isDusk = this.lastPhase === 'dusk';
    const isEvening = isDusk || this.lastPhase === 'night';
    const basePool: VenueKind[] =
      this.slot.kind === 'minion'
        ? isEvening
          ? ['night_market', 'arcade', 'home', 'bench', 'cinema', 'bistro', 'bakery']
          : ['zoo', 'arcade', 'playground', 'bench', 'bakery', 'pool', 'bistro', 'home', 'cinema']
        : this.slot.kind === 'master'
          ? isEvening
            ? ['owner_house', 'bistro', 'night_market', 'bench', 'cinema', 'home', 'bookshop']
            : ['owner_house', 'zoo', 'bistro', 'bench', 'bookshop', 'pool', 'bakery', 'home', 'cinema']
          : isEvening
            ? ['night_market', 'arcade', 'bistro', 'bench', 'cinema', 'home', 'bookshop', 'bakery']
            : ['zoo', 'arcade', 'bistro', 'bench', 'pool', 'bookshop', 'bakery', 'playground', 'home', 'cinema'];

    // Weight strongly toward soul.md favorite_venues & chronotype
    const weightedPool: VenueKind[] = [...basePool];
    if (isDusk) {
      weightedPool.push('music_plaza', 'music_plaza');
    }
    if (this.soulTraits) {
      const validSet = new Set<VenueKind>(ALL_VALID_VENUES);
      for (const fav of this.soulTraits.favorite_venues) {
        if (fav === 'music_plaza' && !isDusk) continue;
        if (validSet.has(fav as VenueKind)) {
          weightedPool.push(fav as VenueKind, fav as VenueKind, fav as VenueKind);
        }
      }
      if (this.soulTraits.chronotype === 'night_owl' && isEvening) {
        weightedPool.push('night_market', 'night_market', 'bistro');
      } else if (this.soulTraits.chronotype === 'early_bird' && this.lastPhase === 'dawn') {
        weightedPool.push('bakery', 'bakery', 'bookshop');
      }
    }

    const filtered = weightedPool.filter((v) => v !== this.activeVenue);
    const choices = filtered.length > 0 ? filtered : weightedPool;
    const nextVenue = choices[Math.floor(Math.random() * choices.length)];
    this.dispatchToVenue(nextVenue, randRange(14, 28), undefined, false);
    if (this.soulTraits && this.soulTraits.idle_quips.length > 0 && Math.random() < 0.65) {
      const quip =
        this.soulTraits.idle_quips[Math.floor(Math.random() * this.soulTraits.idle_quips.length)];
      if (quip) this.showBubble(quip.slice(0, 44));
    }
  }

  private pickNextRoamWaypoint() {
    this.roamStep++;

    // Strictly paved roads, walkways, and porches — randomized so agents don't loop mechanically
    const pickSpot = (spots: Array<[number, number]>): [number, number] => {
      const candidates = spots.filter(([x, z]) => Math.hypot(x - this.pos.x, z - this.pos.z) > 1.2);
      const pool = candidates.length > 0 ? candidates : spots;
      return pool[Math.floor(Math.random() * pool.length)];
    };

    if (this.slot.kind === 'master') {
      const spots: Array<[number, number]> = [
        [this.slot.porchPos.x, this.slot.porchPos.z],
        [4.0, NORTH_PROMENADE_Z - 2.0],
        [-4.0, NORTH_PROMENADE_Z - 2.0],
        [OFFICE_WEST_WALK_X, NORTH_FOOTPATH_Z],
        [OFFICE_EAST_WALK_X, NORTH_FOOTPATH_Z],
        [0, NORTH_FOOTPATH_Z],
      ];
      const [x, z] = pickSpot(spots);
      this.pendingPostPark = null;
      this.setRoadWaypoints({ x, y: 0, z });
      return;
    }

    if (this.slot.kind === 'minion') {
      const spots: Array<[number, number]> = [
        [this.slot.porchPos.x, this.slot.porchPos.z],
        [MINION_GATE_X, MINION_AVE_Z],
        [-26.5, MINION_AVE_Z],
        [-13.5, MINION_AVE_Z],
        [MINION_GATE_X, MINION_AVE2_Z],
        [-26.5, MINION_AVE2_Z],
        [MINION_GATE_X, SOUTH_PARK_LANE_Z],
        [-2.5, SOUTH_FOOTPATH_Z],
      ];
      const [x, z] = pickSpot(spots);
      this.pendingPostPark = null;
      this.setRoadWaypoints({ x, y: 0, z });
      return;
    }

    if (this.slot.kind === 'scout') {
      const spots: Array<[number, number]> = [
        [this.slot.porchPos.x, this.slot.porchPos.z],
        [SCOUT_GATE_X, SCOUT_AVE_Z],
        [163.0, SCOUT_AVE_Z],
        [179.0, SCOUT_AVE_Z],
        [SCOUT_GATE_X, SOUTH_FOOTPATH_Z],
      ];
      const [x, z] = pickSpot(spots);
      this.pendingPostPark = null;
      this.setRoadWaypoints({ x, y: 0, z });
      return;
    }

    const spots: Array<[number, number]> = [
      [this.slot.porchPos.x, this.slot.porchPos.z],
      [BOT_GATE_X, BOT_AVE_Z],
      [49.0, BOT_AVE_Z],
      [63.0, BOT_AVE_Z],
      [BOT_GATE_X, BOT_AVE2_Z],
      [BOT_GATE_X, SOUTH_PARK_LANE_Z],
      [9.4, SOUTH_FOOTPATH_Z],
      [3.8, NORTH_FOOTPATH_Z],
    ];
    const [x, z] = pickSpot(spots);
    this.pendingPostPark = null;
    this.setRoadWaypoints({ x, y: 0, z });
  }

  private completeStageArrival(stage: PendingTripStage) {
    this.mode = stage.onArriveMode;
    this.targetYaw = stage.onArriveFacing;
    this.refreshUmbrella();
    if (stage.onArriveMode === 'sleeping_inside') {
      // Arrived at front porch -> step inside home, release bike, turn off lights!
      this.parkActiveVehicle('home', this.slot.porchPos, false);
      this.vehicles?.releaseAgent(this.id, 'home', this.slot.porchPos);
      this.idleSec = 0;
      this.pos.set(this.slot.homePos.x, 0, this.slot.homePos.z);
      this.mesh.group.position.copy(this.pos);
      this.mesh.group.rotation.y = stage.onArriveFacing;
      this.mesh.group.visible = false;
      this.refreshPlate(undefined);
    } else if (stage.onArriveMode === 'at_home_inside') {
      // Stepped through front door to relax inside awake home (house stays lit & chimney smokes!)
      this.parkActiveVehicle('home', this.slot.porchPos, false);
      this.returningToVenue = false;
      this.venueStaySec = stage.onArriveStaySec ?? randRange(12, 24);
      this.pos.set(this.slot.homePos.x, 0, this.slot.homePos.z);
      this.mesh.group.position.copy(this.pos);
      this.mesh.group.rotation.y = stage.onArriveFacing;
      this.mesh.group.visible = false;
      this.refreshPlate('RELAXING · AT HOME');
    } else if (stage.onArriveMode === 'office_standby') {
      this.venueStaySec = randRange(24, 36);
      this.refreshPlate('AT OFFICE · STANDBY');
      this.showBubble('Standby');
    } else if (stage.onArriveMode === 'at_venue') {
      this.returningToVenue = false;
      this.venueStaySec = stage.onArriveStaySec ?? randRange(12, 25);
      this.refreshPlate(this.venueBadge(this.lastPhase));
      if (this.pendingArrivalBubble) {
        this.showBubble(this.pendingArrivalBubble, 5.5);
        this.pendingArrivalBubble = null;
      }
    } else if (stage.onArriveMode === 'roaming') {
      this.roamPauseSec = randRange(1.5, 5.0);
      this.idleThresholdSec = randRange(9, 22);
      this.refreshPlate(undefined);
    }
  }

  /** Smooth personal-space separation so agents & humans step around each other instead of clipping. */
  applySeparation(
    peers: Iterable<AgentActor>,
    dt: number,
    extraCrowd?: ReadonlyArray<{ id: string; x: number; y: number; z: number }>,
  ) {
    if (
      !this.mesh.group.visible ||
      this.isSeated ||
      this.mode === 'sleeping_inside' ||
      this.mode === 'at_home_inside'
    ) {
      return;
    }
    // Never push agents laterally while inside the narrow Office glass elevator shaft
    if (
      Math.abs(this.pos.x - OFFICE_ELEVATOR_POS.x) < 1.0 &&
      Math.abs(this.pos.z - OFFICE_ELEVATOR_POS.z) < 1.0
    ) {
      return;
    }

    const minDist = this.ridingVehicleId ? 1.08 : 0.95;
    let pushX = 0;
    let pushZ = 0;

    const accumulate = (ox: number, oy: number, oz: number, seed: number) => {
      if (Math.abs(this.pos.y - oy) > 1.0) return;
      const dx = this.pos.x - ox;
      const dz = this.pos.z - oz;
      const d = Math.hypot(dx, dz);
      if (d < minDist) {
        if (d < 0.02) {
          pushX += Math.cos(seed) * 0.8;
          pushZ += Math.sin(seed) * 0.8;
        } else {
          const strength = (minDist - d) / minDist;
          const nx = dx / d;
          const nz = dz / d;
          // Radial separation + gentle right-hand pedestrian sidestep so head-on paths pass smoothly
          pushX += (nx - nz * 0.35) * strength;
          pushZ += (nz + nx * 0.35) * strength;
        }
      }
    };

    let idx = 0;
    for (const peer of peers) {
      idx++;
      if (peer.id === this.id || !peer.mesh.group.visible) continue;
      accumulate(peer.pos.x, peer.pos.y, peer.pos.z, idx * 1.7);
    }
    if (extraCrowd) {
      for (let i = 0; i < extraCrowd.length; i++) {
        const c = extraCrowd[i];
        if (c.id === this.id) continue;
        accumulate(c.x, c.y, c.z, (i + 1) * 2.3);
      }
    }

    if (pushX !== 0 || pushZ !== 0) {
      const mag = Math.hypot(pushX, pushZ);
      const scale = mag > 1.6 ? 1.6 / mag : 1;
      const safe = clampOutOfSolids(
        {
          x: this.pos.x + pushX * scale * dt * 2.2,
          y: this.pos.y,
          z: this.pos.z + pushZ * scale * dt * 2.2,
        },
        { allowOffice: this.isOfficeAllowed() },
      );
      this.pos.set(safe.x, safe.y, safe.z);
      this.mesh.group.position.copy(this.pos);
      if (this.ridingVehicleId && this.vehicles) {
        this.vehicles.syncMounted(
          this.ridingVehicleId,
          { x: this.pos.x, y: this.pos.y, z: this.pos.z },
          this.mesh.group.rotation.y,
          0,
          0,
        );
      }
    }
  }

  update(dt: number, elapsed: number) {
    this.vehicles?.update(dt, elapsed);

    // Awake agent relaxing inside their own home: count down home stay, then step back out onto porch!
    if (this.mode === 'at_home_inside') {
      this.venueStaySec -= dt;
      if (this.venueStaySec <= 0) {
        this.mode = 'roaming';
        this.idleSec = 0;
        this.idleThresholdSec = randRange(9, 22);
        this.pos.set(this.slot.porchPos.x, 0, this.slot.porchPos.z);
        this.mesh.group.position.copy(this.pos);
        this.targetYaw = this.slot.facingAngle;
        this.mesh.group.rotation.y = this.slot.facingAngle;
        this.mesh.group.visible = true;
        this.refreshPlate(undefined);
        this.pickNextRoamWaypoint();
      }
      return;
    }

    if (!this.mesh.group.visible) return;

    // Watchdog: offline agents and naturally-sleeping nighttime agents must never roam outside or stall
    const isSleepingStatus = this.shouldSleepNaturally(this.lastStatus, this.lastPhase, this.isWorking);
    if (isSleepingStatus) {
      if (this.mode !== 'going_to_sleep' && this.mode !== 'sleeping_inside') {
        this.mode = 'going_to_sleep';
        this.interruptedActivity = null;
        this.returningToVenue = false;
        this.releaseBistroSeat();
        this.refreshPlate('HEADING HOME · SLEEP');
        this.showBubble('Heading home');
        this.planConnectedTrip(
          {
            finalTarget: { x: this.slot.porchPos.x, y: 0, z: this.slot.porchPos.z },
            parkZone: 'home',
            keepVehicleOwner: false,
            onArriveMode: 'sleeping_inside',
            onArriveFacing: this.slot.facingAngle,
          },
          true,
        );
      } else if (this.mode === 'going_to_sleep' && this.waypoints.length === 0) {
        this.parkActiveVehicle('home', this.slot.porchPos, false);
        this.vehicles?.releaseAgent(this.id, 'home', this.slot.porchPos);
        this.mode = 'sleeping_inside';
        this.pos.set(this.slot.homePos.x, 0, this.slot.homePos.z);
        this.mesh.group.position.copy(this.pos);
        this.mesh.group.visible = false;
        this.refreshPlate(undefined);
        return;
      }
    } else if (this.mode === 'commuting_to_office' && this.waypoints.length === 0) {
      // Watchdog: working agents must never stall outside the Office
      const dDesk = Math.hypot(
        this.slot.officeDeskPos.x - this.pos.x,
        this.slot.officeDeskPos.y - this.pos.y,
        this.slot.officeDeskPos.z - this.pos.z,
      );
      if (dDesk <= 0.5) {
        this.mode = this.isWorking ? 'working_office' : 'office_standby';
        this.pos.set(this.slot.officeDeskPos.x, this.slot.officeDeskPos.y, this.slot.officeDeskPos.z);
        this.mesh.group.position.copy(this.pos);
        this.targetYaw = Math.PI;
        if (!this.isWorking) {
          this.venueStaySec = randRange(24, 36);
          this.refreshPlate('AT OFFICE · STANDBY');
          this.showBubble('Standby');
        }
      } else {
        this.planConnectedTrip(
          {
            finalTarget: { ...this.slot.officeDeskPos },
            parkZone: this.officeParkZone(),
            keepVehicleOwner: true,
            onArriveMode: this.isWorking ? 'working_office' : 'office_standby',
            onArriveFacing: Math.PI,
          },
          true,
        );
      }
    } else if (this.mode === 'heading_to_venue' && this.waypoints.length === 0) {
      // Watchdog: never stay frozen forever in heading_to_venue with an empty path
      if (this.pendingPostPickup && this.vehicles) {
        const stage = this.pendingPostPickup;
        this.pendingPostPickup = null;
        if (this.pickupVehicleId) {
          this.vehicles.releaseReservation(this.pickupVehicleId, this.id);
          this.pickupVehicleId = null;
        }
        this.pendingPostPark = stage;
        this.setRoadWaypoints(stage.finalTarget);
        if (this.waypoints.length === 0) {
          this.pendingPostPark = null;
          this.completeStageArrival(stage);
        }
      } else if (this.pendingPostPark) {
        const stage = this.pendingPostPark;
        this.finishAtParkTarget(stage);
      } else if (this.activeSpot) {
        const dSpot = Math.hypot(
          this.activeSpot.x - this.pos.x,
          this.activeSpot.y - this.pos.y,
          this.activeSpot.z - this.pos.z,
        );
        if (dSpot <= 0.6) {
          this.mode = this.activeVenue === 'home' ? 'at_home_inside' : 'at_venue';
          this.returningToVenue = false;
          this.venueStaySec = randRange(12, 24);
          this.targetYaw = this.activeSpot.facingAngle;
          this.refreshPlate(this.venueBadge(this.lastPhase));
        } else {
          this.setRoadWaypoints({ x: this.activeSpot.x, y: this.activeSpot.y, z: this.activeSpot.z });
          if (this.waypoints.length === 0) {
            this.mode = 'roaming';
            this.idleSec = 0;
            this.roamPauseSec = 0.5;
            this.refreshPlate(undefined);
          }
        }
      } else {
        this.mode = 'roaming';
        this.idleSec = 0;
        this.roamPauseSec = 0.5;
        this.refreshPlate(undefined);
      }
    } else if (this.mode === 'commuting_home' && this.waypoints.length === 0) {
      // Watchdog: never stay frozen forever in commuting_home with an empty path
      if (this.pendingPostPark) {
        this.finishAtParkTarget(this.pendingPostPark);
      } else {
        this.parkActiveVehicle('home', this.slot.porchPos, false);
        this.mode = 'roaming';
        this.idleSec = 0;
        this.roamPauseSec = 0.5;
        this.refreshPlate(undefined);
      }
    }

    if (this.mode === 'office_standby') {
      this.venueStaySec -= dt;
      if (this.venueStaySec <= 0) {
        // After standby cooldown with no follow-up query, head to Floor 2 Office Café / Play Area (or home)
        if (Math.random() < 0.7) {
          this.dispatchToVenue('office_lounge', randRange(18, 28), undefined, false);
        } else {
          this.mode = 'commuting_home';
          this.refreshPlate(undefined);
          this.planConnectedTrip(
            {
              finalTarget: { x: this.slot.porchPos.x, y: 0, z: this.slot.porchPos.z },
              parkZone: 'home',
              keepVehicleOwner: false,
              onArriveMode: 'roaming',
              onArriveFacing: this.slot.facingAngle,
            },
            true,
          );
        }
      }
    } else if (this.mode === 'roaming') {
      this.idleSec += dt;
      if (this.idleSec >= this.idleThresholdSec) {
        this.headToCommunityVenue();
      } else if (this.waypoints.length === 0) {
        this.roamPauseSec -= dt;
        if (this.roamPauseSec <= 0) {
          this.pickNextRoamWaypoint();
        }
      }
    } else if (this.mode === 'at_venue') {
      this.venueStaySec -= dt;
      if (this.venueStaySec <= 0) {
        const leavingOfficeLounge = this.activeVenue === 'office_lounge';
        this.activeNightOuting = false;
        this.releaseBistroSeat();
        this.activeSpot = null;
        if (this.shouldSleepNaturally(this.lastStatus, this.lastPhase, this.isWorking)) {
          this.mode = 'going_to_sleep';
          this.interruptedActivity = null;
          this.returningToVenue = false;
          this.refreshPlate('HEADING HOME · SLEEP');
          this.showBubble('Heading home');
          this.planConnectedTrip(
            {
              finalTarget: { x: this.slot.porchPos.x, y: 0, z: this.slot.porchPos.z },
              parkZone: 'home',
              keepVehicleOwner: false,
              onArriveMode: 'sleeping_inside',
              onArriveFacing: this.slot.facingAngle,
            },
            true,
          );
        } else if (leavingOfficeLounge) {
          this.mode = 'commuting_home';
          this.idleSec = 0;
          this.refreshPlate(undefined);
          this.planConnectedTrip(
            {
              finalTarget: { x: this.slot.porchPos.x, y: 0, z: this.slot.porchPos.z },
              parkZone: 'home',
              keepVehicleOwner: false,
              onArriveMode: 'roaming',
              onArriveFacing: this.slot.facingAngle,
            },
            true,
          );
        } else {
          this.mode = 'roaming';
          this.idleSec = 0;
          this.idleThresholdSec = randRange(9, 22);
          this.refreshPlate(undefined);
          // If we parked a vehicle outside the venue, release soft ownership when strolling away
          this.vehicles?.releaseAgent(this.id, 'dock', this.slot.porchPos);
          this.pickNextRoamWaypoint();
        }
      }
    }

    const walking = this.waypoints.length > 0;
    let currentSpeed = 0;
    let ridingLift = false;

    if (walking) {
      const target = this.waypoints[0];
      const dx = target.x - this.pos.x;
      const dy = target.y - this.pos.y;
      const dz = target.z - this.pos.z;
      const dist = Math.hypot(dx, dy, dz);
      ridingLift = Math.abs(dy) > 0.15 && Math.hypot(dx, dz) < 0.25;

      const isUrgent = this.mode === 'commuting_to_office' || this.mode === 'commuting_home';
      const baseSpeed = ridingLift
        ? 2.8
        : isUrgent
          ? this.slot.kind === 'minion'
            ? 8.4
            : 7.4
          : this.slot.kind === 'minion'
            ? 2.8
            : this.slot.kind === 'master'
              ? 1.75
              : 2.3;
      currentSpeed = this.ridingVehicleId ? baseSpeed * 1.45 : baseSpeed;

      if (dist <= currentSpeed * dt + 0.005) {
        const leftover = Math.max(0, currentSpeed * dt - dist);
        this.pos.copy(target);
        this.waypoints.shift();

        if (this.waypoints.length > 0 && leftover > 1e-4 && !ridingLift) {
          const nextWp = this.waypoints[0];
          const ndx = nextWp.x - this.pos.x;
          const ndy = nextWp.y - this.pos.y;
          const ndz = nextWp.z - this.pos.z;
          const ndist = Math.hypot(ndx, ndy, ndz);
          if (ndist > leftover && Math.abs(ndy) <= 0.15) {
            const nr = leftover / ndist;
            const safeNext = clampOutOfSolids(
              { x: this.pos.x + ndx * nr, y: this.pos.y + ndy * nr, z: this.pos.z + ndz * nr },
              { allowOffice: this.isOfficeAllowed() },
            );
            this.pos.set(safeNext.x, safeNext.y, safeNext.z);
            this.targetYaw = Math.atan2(ndx, ndz);
          }
        }

        if (this.waypoints.length === 0) {
          // Stage 1: Arrived at a parked vehicle -> mount it and ride to destination parking rack!
          if (this.pickupVehicleId && this.pendingPostPickup && this.vehicles) {
            const vid = this.pickupVehicleId;
            const stage = this.pendingPostPickup;
            this.pickupVehicleId = null;
            this.pendingPostPickup = null;

            if (this.vehicles.mount(vid, this.id)) {
              this.ridingVehicleId = vid;
              this.mesh.setRiding(true);
              this.refreshUmbrella();
              const parkPos = this.vehicles.getParkingTarget(stage.parkZone, stage.finalTarget, vid);
              this.pendingPostPark = stage;
              this.setRoadWaypoints(parkPos);
              if (this.waypoints.length === 0) {
                this.finishAtParkTarget(stage);
              }
            } else {
              // Vehicle taken just before arrival -> walk the rest of the way
              this.pendingPostPark = stage;
              this.setRoadWaypoints(stage.finalTarget);
              if (this.waypoints.length === 0) {
                this.pendingPostPark = null;
                this.completeStageArrival(stage);
              }
            }
          } else if (this.ridingVehicleId && this.pendingPostPark && this.vehicles) {
            // Stage 2: Arrived at parking rack -> park physical vehicle outside, then walk inside!
            this.finishAtParkTarget(this.pendingPostPark);
          } else if (this.pendingPostPark) {
            // Stage 3: Arrived on foot at final target (desk chair, cafe chair, porch, etc.)
            const stage = this.pendingPostPark;
            this.pendingPostPark = null;
            this.completeStageArrival(stage);
          } else if (this.mode === 'roaming') {
            this.roamPauseSec = randRange(1.6, 5.4);
          }
        }
      } else if (ridingLift) {
        // Riding smoothly inside the vertical corner glass lift cabin
        const ratio = (currentSpeed * dt) / dist;
        this.pos.set(this.pos.x + dx * ratio, this.pos.y + dy * ratio, this.pos.z + dz * ratio);
        this.targetYaw = 0;
        const yawBlend = 1 - Math.exp(-10 * Math.min(Math.max(dt, 0.001), 0.1));
        this.mesh.group.rotation.y = lerpAngle(this.mesh.group.rotation.y, 0, yawBlend);
      } else {
        const ratio = (currentSpeed * dt) / dist;
        const prevX = this.pos.x;
        const prevZ = this.pos.z;
        const allowOffice = this.isOfficeAllowed();
        const safe = clampOutOfSolids(
          {
            x: this.pos.x + dx * ratio,
            y: this.pos.y + dy * ratio,
            z: this.pos.z + dz * ratio,
          },
          { allowOffice },
        );
        const moved = Math.hypot(safe.x - prevX, safe.z - prevZ);
        // Track net displacement across frames (catches crowd/separation deadlocks too)
        if (Math.hypot(this.pos.x - this.progressAnchorX, this.pos.z - this.progressAnchorZ) >= 0.35) {
          this.progressAnchorX = this.pos.x;
          this.progressAnchorZ = this.pos.z;
          this.progressStallSec = 0;
        } else if (dist > 0.3) {
          this.progressStallSec += dt;
        }
        // If obstacle clamp blocked forward motion OR net displacement stalled > 2.2s, slide / reroute
        const netStalled = this.progressStallSec > 2.2 && dist > 0.3;
        if (netStalled || (moved < currentSpeed * dt * 0.15 && dist > 0.25)) {
          if (netStalled) {
            this.progressStallSec = 0;
            this.stuckSec = 1.1; // Force immediate reroute/escape below
          }
          const slide = clampOutOfSolids(
            {
              x: prevX + this.slideSign * (-dz / dist) * currentSpeed * dt,
              y: safe.y,
              z: prevZ + this.slideSign * (dx / dist) * currentSpeed * dt,
            },
            { allowOffice },
          );
          const slid = Math.hypot(slide.x - prevX, slide.z - prevZ);
          if (slid < currentSpeed * dt * 0.15) {
            // Flip tangent direction if corner-blocked
            this.slideSign *= -1;
            this.stuckSec += dt;
          } else {
            this.pos.set(slide.x, slide.y, slide.z);
            this.stuckSec += dt * 0.65;
          }
          // Watchdog: if still blocked against a building wall/bridge edge for >1.0s, re-route cleanly around the obstacle!
          if (this.stuckSec > 1.0) {
            this.stuckSec = 0;
            this.progressStallSec = 0;
            this.progressAnchorX = this.pos.x;
            this.progressAnchorZ = this.pos.z;
            this.rerouteAttempts += 1;
            const finalGoal = this.waypoints[this.waypoints.length - 1];
            if (finalGoal && this.rerouteAttempts <= 2) {
              // Step away & laterally from the obstacle and re-compute a full water/solid-aware route to finalGoal
              const nudge = clampOutOfSolids(
                {
                  x: prevX - (dx / dist) * 0.6 + this.slideSign * (-dz / dist) * 0.45,
                  y: safe.y,
                  z: prevZ - (dz / dist) * 0.6 + this.slideSign * (dx / dist) * 0.45,
                },
                { allowOffice },
              );
              this.slideSign *= -1;
              this.pos.set(nudge.x, nudge.y, nudge.z);
              const rerouted = buildRoadRoute(
                { x: this.pos.x, y: this.pos.y, z: this.pos.z },
                { x: finalGoal.x, y: finalGoal.y, z: finalGoal.z },
                this.boulevardLaneFor({ x: finalGoal.x, y: finalGoal.y, z: finalGoal.z }),
              );
              if (rerouted.length > 0) {
                this.waypoints = rerouted.map((p) => new THREE.Vector3(p.x, p.y, p.z));
              }
            } else {
              // Escalation: after 2 failed reroutes, abort deadlocked path cleanly (dismounting any bike first)
              this.rerouteAttempts = 0;
              this.waypoints = [];
              if (this.pendingPostPark) {
                const stage = this.pendingPostPark;
                this.pendingPostPark = null;
                if (this.ridingVehicleId && this.vehicles) {
                  this.vehicles.park(
                    this.ridingVehicleId,
                    stage.parkZone,
                    stage.finalTarget,
                    stage.keepVehicleOwner,
                  );
                  this.ridingVehicleId = null;
                  this.mesh.setRiding(false);
                }
                const safeDest = clampOutOfSolids(stage.finalTarget, { allowOffice });
                this.pos.set(safeDest.x, safeDest.y, safeDest.z);
                this.completeStageArrival(stage);
              } else if (this.pendingPostPickup) {
                const stage = this.pendingPostPickup;
                this.pendingPostPickup = null;
                if (this.pickupVehicleId && this.vehicles) {
                  this.vehicles.releaseReservation(this.pickupVehicleId, this.id);
                }
                this.pickupVehicleId = null;
                const safeDest = clampOutOfSolids(stage.finalTarget, { allowOffice });
                this.pos.set(safeDest.x, safeDest.y, safeDest.z);
                this.completeStageArrival(stage);
              } else if (this.mode === 'roaming') {
                this.roamPauseSec = 0.25;
              } else if (finalGoal) {
                const escaped = clampOutOfSolids(
                  {
                    x: finalGoal.x,
                    y: finalGoal.y,
                    z: finalGoal.z,
                  },
                  { allowOffice },
                );
                this.pos.set(escaped.x, escaped.y, escaped.z);
                if (this.mode === 'going_to_sleep') {
                  this.completeStageArrival({
                    finalTarget: { x: this.slot.porchPos.x, y: 0, z: this.slot.porchPos.z },
                    parkZone: 'home',
                    keepVehicleOwner: false,
                    onArriveMode: 'sleeping_inside',
                    onArriveFacing: this.slot.facingAngle,
                  });
                } else if (this.mode === 'commuting_to_office') {
                  this.completeStageArrival({
                    finalTarget: { ...this.slot.officeDeskPos },
                    parkZone: this.officeParkZone(),
                    keepVehicleOwner: true,
                    onArriveMode: this.isWorking ? 'working_office' : 'office_standby',
                    onArriveFacing: Math.PI,
                  });
                } else if (this.mode === 'commuting_home') {
                  this.completeStageArrival({
                    finalTarget: { x: this.slot.porchPos.x, y: 0, z: this.slot.porchPos.z },
                    parkZone: 'home',
                    keepVehicleOwner: false,
                    onArriveMode: 'roaming',
                    onArriveFacing: this.slot.facingAngle,
                  });
                } else if (this.mode === 'heading_to_venue') {
                  this.mode = this.activeVenue === 'home' ? 'at_home_inside' : 'at_venue';
                  this.returningToVenue = false;
                  this.venueStaySec = randRange(12, 24);
                  this.refreshPlate(this.venueBadge(this.lastPhase));
                }
              }
            }
          }
        } else {
          this.pos.set(safe.x, safe.y, safe.z);
          this.stuckSec = Math.max(0, this.stuckSec - dt * 2.0);
          if (this.stuckSec === 0) this.rerouteAttempts = 0;
        }
        this.targetYaw = Math.atan2(dx, dz);
        const yawBlend = 1 - Math.exp(-11 * Math.min(Math.max(dt, 0.001), 0.1));
        this.mesh.group.rotation.y = lerpAngle(this.mesh.group.rotation.y, this.targetYaw, yawBlend);
      }
      this.mesh.group.position.copy(this.pos);
    } else {
      const yawBlend = 1 - Math.exp(-10 * Math.min(Math.max(dt, 0.001), 0.1));
      this.mesh.group.rotation.y = lerpAngle(this.mesh.group.rotation.y, this.targetYaw, yawBlend);
    }

    // Keep physical mounted vehicle synced right beneath the rider
    if (this.ridingVehicleId && this.vehicles) {
      this.vehicles.syncMounted(
        this.ridingVehicleId,
        { x: this.pos.x, y: this.pos.y, z: this.pos.z },
        this.mesh.group.rotation.y,
        dt,
        currentSpeed,
      );
    }

    if (this.bubbleTimer > 0) {
      this.bubbleTimer -= dt;
      if (this.bubbleTimer <= 0) {
        this.bubbleSprite.visible = false;
      }
    }

    const playingAtPark = this.mode === 'at_venue' && this.activeVenue === 'playground';
    const officeLoungeSpot =
      this.mode === 'at_venue' && this.activeVenue === 'office_lounge'
        ? OFFICE_LOUNGE_SPOTS[Math.max(0, this.activeSeatIndex) % OFFICE_LOUNGE_SPOTS.length]
        : null;
    const playingInLounge = officeLoungeSpot?.kind === 'play' && !this.isSeated;
    const seated = this.isSeated;
    const sitActivity =
      this.mode === 'working_office'
        ? 'working'
        : this.mode === 'at_venue' &&
            (this.activeVenue === 'bistro' || officeLoungeSpot?.kind === 'cafe')
          ? 'eating'
          : 'relaxing';

    this.mesh.animate(
      dt,
      elapsed,
      (walking && !ridingLift) || (playingAtPark && !seated) || playingInLounge,
      this.isWorking && !walking,
      currentSpeed,
      seated,
      sitActivity,
    );
  }

  serialize(): AgentStorySnapshot {
    return {
      id: this.id,
      pos: { x: this.pos.x, y: this.pos.y, z: this.pos.z },
      rotationY: this.mesh.group.rotation.y,
      mode: this.mode,
      activeVenue: this.activeVenue,
      seatIndex: this.activeSeatIndex,
      venueStaySec: this.venueStaySec,
      interruptedActivity: this.interruptedActivity ? { ...this.interruptedActivity } : null,
      returningToVenue: this.returningToVenue,
      ridingVehicleId: this.ridingVehicleId,
      pickupVehicleId: this.pickupVehicleId,
    };
  }

  hydrate(saved: AgentStorySnapshot | undefined) {
    if (!saved || !saved.pos) return;
    if (
      !Number.isFinite(saved.pos.x) ||
      !Number.isFinite(saved.pos.y) ||
      !Number.isFinite(saved.pos.z)
    ) {
      return;
    }

    const isIndoorMode =
      saved.mode === 'sleeping_inside' ||
      saved.mode === 'at_home_inside' ||
      saved.mode === 'working_office' ||
      saved.mode === 'office_standby';
    const rawClamped = clampOutOfSolids(saved.pos, { allowOffice: isIndoorMode });
    // Self-healing hydration: if a previously persisted outdoor position was trapped inside a wall or water/bridge edge, snap cleanly to porch
    const safePos =
      !isIndoorMode && (isInSolidObstacle(saved.pos) || isInWaterObstacle(saved.pos))
        ? { x: this.slot.porchPos.x, y: 0, z: this.slot.porchPos.z }
        : rawClamped;
    this.pos.set(safePos.x, safePos.y, safePos.z);
    this.mesh.group.position.copy(this.pos);
    if (Number.isFinite(saved.rotationY)) {
      this.targetYaw = saved.rotationY;
      this.mesh.group.rotation.y = saved.rotationY;
    }

    this.activeVenue = saved.activeVenue ?? 'bistro';
    this.venueStaySec = Number.isFinite(saved.venueStaySec) ? saved.venueStaySec : 0;
    this.interruptedActivity = saved.interruptedActivity
      ? { ...saved.interruptedActivity }
      : null;
    this.returningToVenue = Boolean(saved.returningToVenue);

    const restoreMidRide = () => {
      if (saved.ridingVehicleId && this.vehicles && this.vehicles.mount(saved.ridingVehicleId, this.id)) {
        this.ridingVehicleId = saved.ridingVehicleId;
        this.mesh.setRiding(true);
        this.vehicles.syncMounted(
          saved.ridingVehicleId,
          { x: this.pos.x, y: this.pos.y, z: this.pos.z },
          this.mesh.group.rotation.y,
          0,
          0,
        );
      }
    };

    if (saved.mode === 'sleeping_inside') {
      this.mode = 'sleeping_inside';
      this.mesh.group.visible = false;
    } else if (saved.mode === 'going_to_sleep') {
      this.hasInitialSync = true;
      restoreMidRide();
      this.mode = 'going_to_sleep';
      this.refreshPlate('HEADING HOME · SLEEP');
      this.planConnectedTrip(
        {
          finalTarget: { x: this.slot.porchPos.x, y: 0, z: this.slot.porchPos.z },
          parkZone: 'home',
          keepVehicleOwner: false,
          onArriveMode: 'sleeping_inside',
          onArriveFacing: this.slot.facingAngle,
        },
        true,
      );
    } else if (saved.mode === 'at_home_inside') {
      this.mode = 'at_home_inside';
      this.pos.set(this.slot.homePos.x, 0, this.slot.homePos.z);
      this.mesh.group.position.copy(this.pos);
      this.mesh.group.visible = false;
      this.venueStaySec = Math.max(4, saved.venueStaySec || 12);
    } else if (saved.mode === 'at_venue') {
      this.mode = 'at_venue';
      this.venueStaySec = Math.max(4, this.venueStaySec || 12);
      const { spot, seatIndex } = this.resolveVenueSpot(
        this.activeVenue,
        saved.seatIndex >= 0 ? saved.seatIndex : undefined,
      );
      this.activeSpot = spot;
      this.activeSeatIndex = seatIndex;
      this.pos.set(spot.x, spot.y, spot.z);
      this.mesh.group.position.copy(this.pos);
      this.targetYaw = spot.facingAngle;
      this.mesh.group.rotation.y = spot.facingAngle;
      this.refreshPlate(this.venueBadge(this.lastPhase));
    } else if (saved.mode === 'heading_to_venue') {
      restoreMidRide();
      this.dispatchToVenue(
        this.activeVenue,
        Math.max(8, this.venueStaySec || 14),
        saved.seatIndex >= 0 ? saved.seatIndex : undefined,
        this.returningToVenue,
      );
    } else if (saved.mode === 'commuting_to_office') {
      restoreMidRide();
      this.mode = 'commuting_to_office';
      this.planConnectedTrip(
        {
          finalTarget: {
            x: this.slot.officeDeskPos.x,
            y: this.slot.officeDeskPos.y,
            z: this.slot.officeDeskPos.z,
          },
          parkZone: this.officeParkZone(),
          keepVehicleOwner: true,
          onArriveMode: 'working_office',
          onArriveFacing: Math.PI,
        },
        true,
      );
    } else if (saved.mode === 'commuting_home') {
      restoreMidRide();
      this.mode = 'commuting_home';
      this.planConnectedTrip(
        {
          finalTarget: { x: this.slot.porchPos.x, y: 0, z: this.slot.porchPos.z },
          parkZone: 'home',
          keepVehicleOwner: false,
          onArriveMode: 'roaming',
          onArriveFacing: this.slot.facingAngle,
        },
        true,
      );
    } else if (saved.mode === 'working_office') {
      this.mode = 'working_office';
      this.pos.set(
        this.slot.officeDeskPos.x,
        this.slot.officeDeskPos.y,
        this.slot.officeDeskPos.z,
      );
      this.mesh.group.position.copy(this.pos);
      this.targetYaw = Math.PI;
      this.mesh.group.rotation.y = Math.PI;
    } else if (saved.mode === 'office_standby') {
      this.mode = 'office_standby';
      this.venueStaySec = Math.max(6, saved.venueStaySec || 24);
      this.pos.set(
        this.slot.officeDeskPos.x,
        this.slot.officeDeskPos.y,
        this.slot.officeDeskPos.z,
      );
      this.mesh.group.position.copy(this.pos);
      this.targetYaw = Math.PI;
      this.mesh.group.rotation.y = Math.PI;
      this.refreshPlate('AT OFFICE · STANDBY');
    } else {
      // Restore roaming at exact last position; release any orphaned mid-ride lock
      if (saved.ridingVehicleId && this.vehicles) {
        this.vehicles.releaseRider(saved.ridingVehicleId, this.id);
        this.vehicles.releaseReservation(saved.ridingVehicleId, this.id);
      }
      if (saved.pickupVehicleId && this.vehicles) {
        this.vehicles.releaseReservation(saved.pickupVehicleId, this.id);
      }
      this.mode = 'roaming';
      this.roamPauseSec = 1.5;
    }
  }

  dispose() {
    if (this.pickupVehicleId && this.vehicles) {
      this.vehicles.releaseReservation(this.pickupVehicleId, this.id);
      this.pickupVehicleId = null;
    }
    if (this.vehicles) {
      this.vehicles.releaseAgent(this.id, 'home', this.slot.porchPos);
      this.ridingVehicleId = null;
    }
    this.releaseBistroSeat();
    this.bubbleMat.dispose();
    this.mesh.dispose();
  }
}

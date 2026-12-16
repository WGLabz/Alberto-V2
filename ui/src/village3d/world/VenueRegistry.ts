import {
  BAKERY_POS,
  BISTRO_POS,
  BOOKSHOP_POS,
  NIGHT_MARKET_POS,
  PLAYGROUND_POS,
  POOL_POS,
} from '../props/CommunityProp';
import { SCOUT_AVE_Z, SCOUT_GATE_X } from './LayoutPlanner';
import type { Vec3Tuple } from '../types';

export interface VenueDestinationSpec {
  pos: Vec3Tuple;
  facingAngle: number;
  defaultLabel: string;
  activity: 'dining_bistro' | 'shopping_bakery' | 'playground' | 'strolling_together';
  offsetAxis?: 'x' | 'z';
}

/**
 * Canonical outdoor destination coordinates for CyberCity venues.
 * Single source of truth consumed by ResidentsProp (and reusable by other simulation systems)
 * so venue coordinates never drift across duplicated if/else ladders.
 */
export const VENUE_DESTINATIONS: Readonly<Record<string, VenueDestinationSpec>> = {
  bistro: {
    pos: { x: BISTRO_POS.x, y: 0, z: BISTRO_POS.z - 1.85 },
    facingAngle: 0,
    defaultLabel: 'At Bistro',
    activity: 'dining_bistro',
  },
  bakery: {
    pos: { x: BAKERY_POS.x, y: 0, z: BAKERY_POS.z - 1.85 },
    facingAngle: 0,
    defaultLabel: 'At Bakery',
    activity: 'shopping_bakery',
  },
  bookshop: {
    pos: { x: BOOKSHOP_POS.x, y: 0, z: BOOKSHOP_POS.z - 1.8 },
    facingAngle: 0,
    defaultLabel: 'At Bookshop',
    activity: 'strolling_together',
  },
  playground: {
    pos: { x: PLAYGROUND_POS.x, y: 0, z: PLAYGROUND_POS.z - 1.8 },
    facingAngle: 0,
    defaultLabel: 'At Playground',
    activity: 'playground',
  },
  pool: {
    pos: { x: POOL_POS.x, y: 0, z: POOL_POS.z - 1.9 },
    facingAngle: 0,
    defaultLabel: 'At Pool',
    activity: 'strolling_together',
  },
  night_market: {
    pos: { x: NIGHT_MARKET_POS.x, y: 0, z: NIGHT_MARKET_POS.z + 2.1 },
    facingAngle: 0,
    defaultLabel: 'At Night Market',
    activity: 'strolling_together',
  },
  zoo: {
    pos: { x: 18.0, y: 0, z: 24.5 },
    facingAngle: 0,
    defaultLabel: 'At City Zoo',
    activity: 'strolling_together',
  },
  cinema: {
    pos: { x: -18.2, y: 0, z: -2.2 },
    facingAngle: Math.PI,
    defaultLabel: 'At Cinema',
    activity: 'strolling_together',
  },
  arcade: {
    pos: { x: -2.0, y: 0, z: 12.2 },
    facingAngle: 0,
    defaultLabel: 'At Arcade',
    activity: 'strolling_together',
  },
  scout_town: {
    pos: { x: SCOUT_GATE_X, y: 0, z: SCOUT_AVE_Z },
    facingAngle: 0,
    defaultLabel: 'Visiting Scout Town',
    activity: 'strolling_together',
  },
  central_park: {
    pos: { x: 18.0, y: 0, z: 12.6 },
    facingAngle: 0,
    defaultLabel: 'At Central Park',
    activity: 'strolling_together',
  },
  zen_garden: {
    pos: { x: 123.0, y: 0, z: -6.3 },
    facingAngle: Math.PI,
    defaultLabel: 'At Zen Tea Garden',
    activity: 'strolling_together',
  },
  rooftop_observatory: {
    pos: { x: 145.0, y: 0, z: -7.2 },
    facingAngle: Math.PI,
    defaultLabel: 'At Sky Observatory',
    activity: 'strolling_together',
  },
  cyber_gym: {
    pos: { x: 137.0, y: 0, z: 2.35 },
    facingAngle: 0,
    defaultLabel: 'At Neon Dojo',
    activity: 'strolling_together',
  },
  music_plaza: {
    pos: { x: 132.0, y: 0, z: 17.8 },
    facingAngle: 0,
    defaultLabel: 'At Neon Stage',
    activity: 'strolling_together',
  },
  river_pier: {
    pos: { x: 82.8, y: 0.12, z: 14.5 },
    facingAngle: -Math.PI / 2,
    defaultLabel: 'At River Pier',
    activity: 'strolling_together',
    offsetAxis: 'z',
  },
  tech_coffee_lab: {
    pos: { x: -78.0, y: 0, z: -2.6 },
    facingAngle: Math.PI,
    defaultLabel: 'At Coffee Lab',
    activity: 'strolling_together',
  },
  memory_library: {
    pos: { x: -78.0, y: 0, z: 1.9 },
    facingAngle: 0,
    defaultLabel: 'At Memory Library',
    activity: 'strolling_together',
  },
  art_gallery: {
    pos: { x: -1.2, y: 0, z: -9.8 },
    facingAngle: Math.PI,
    defaultLabel: 'At Art Gallery',
    activity: 'strolling_together',
  },
};

import * as THREE from '../../../ui/node_modules/three';
import { describe, expect, it } from 'vitest';
import {
  FAMILY_APARTMENT_POS,
  HOMEVALE_CENTER,
  ResidentsProp,
} from '../../../ui/src/village3d/engine/ResidentsProp';
import { RIVER_EAST_X } from '../../../ui/src/village3d/props/ZooAndRiverProp';
import type { VillageWorldSnapshot } from '../../../ui/src/village3d/types';

function makeSnapshot(overrides: Partial<VillageWorldSnapshot> = {}): VillageWorldSnapshot {
  return {
    agents: [],
    helpers: [],
    residents: [
      {
        id: 'usr_primary',
        display_name: 'Dad',
        role: 'owner',
        relationship_label: 'Father',
        avatar_color: '#f59e0b',
        avatar_style: 'male',
      },
      {
        id: 'usr_mom',
        display_name: 'Mom',
        role: 'adult',
        relationship_label: 'Mother',
        avatar_color: '#ec4899',
        avatar_style: 'female',
      },
      {
        id: 'usr_mia',
        display_name: 'Mia',
        role: 'child',
        relationship_label: 'Daughter',
        avatar_color: '#34d399',
        avatar_style: 'female',
      },
    ],
    chattingUserId: null,
    pendingAgentIds: new Set(),
    activePackets: {},
    lastHelperSpark: null,
    theme: 'dark',
    skyMode: 'day',
    ...overrides,
  };
}

describe('ResidentsProp (Family Residence Apartment, Veggie Market & Living Residents)', () => {
  it('mounts Family Residence Apartment, Fresh Veggie Market, and distinct male/female resident avatars', () => {
    const scene = new THREE.Scene();
    const root = new THREE.Group();
    scene.add(root);

    const prop = new ResidentsProp();
    prop.mount({ scene, root, phase: 'day', hour: 15 });
    const snap = makeSnapshot();
    prop.onSnapshot(snap);

    expect(FAMILY_APARTMENT_POS.x).toBeGreaterThan(RIVER_EAST_X + 5);
    expect(HOMEVALE_CENTER.x).toBeGreaterThan(RIVER_EAST_X + 5);
    expect(root.getObjectByName('homevale-family-city')).toBeTruthy();
    expect(root.getObjectByName('family-residence-apartment')).toBeTruthy();
    expect(root.getObjectByName('fresh-veggie-market')).toBeTruthy();

    // When Dad starts chatting, he immediately heads to the Home Office PC desk
    const chattingSnap = makeSnapshot({ chattingUserId: 'usr_primary' });
    prop.onSnapshot(chattingSnap);
    prop.update(0.05, 1.0, chattingSnap);
    expect(prop.getResidentActivity('usr_primary')).toBe('chatting_pc');
    expect(prop.getResidentActivity('usr_mom')).not.toBe('chatting_pc');

    // After chatting ends and time advances, residents autonomously pick daily routines
    const idleSnap = makeSnapshot({ chattingUserId: null });
    for (let t = 2; t <= 12; t++) {
      prop.update(0.1, t * 2, idleSnap);
    }
    expect(prop.getResidentActivity('usr_primary')).not.toBe('chatting_pc');
    prop.dispose();
  });
});

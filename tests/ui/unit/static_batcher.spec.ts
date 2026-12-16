import * as THREE from '../../../ui/node_modules/three';
import { describe, expect, it } from 'vitest';
import { batchStaticMeshes } from '../../../ui/src/village3d/engine/StaticBatcher';
import { CommunityProp } from '../../../ui/src/village3d/props/CommunityProp';
import { ZooAndRiverProp } from '../../../ui/src/village3d/props/ZooAndRiverProp';

describe('StaticBatcher & Prop Instancing', () => {
  it('batches repeated static meshes while preserving excluded animated rigs and hit targets', () => {
    const root = new THREE.Group();
    const postGeo = new THREE.BoxGeometry(0.2, 1.0, 0.2);
    const postMat = new THREE.MeshLambertMaterial({ color: 0x38bdf8 });

    // 6 static fence posts
    for (let i = 0; i < 6; i++) {
      const m = new THREE.Mesh(postGeo, postMat);
      m.position.set(i * 2, 0.5, 0);
      root.add(m);
    }

    // 1 animated mesh (excluded)
    const animated = new THREE.Mesh(postGeo, postMat);
    animated.position.set(0, 2, 0);
    root.add(animated);

    // 1 interactive raycast target (must not be batched)
    const clickable = new THREE.Mesh(postGeo, postMat);
    clickable.userData.hit = { type: 'billboard', id: 'sign', label: 'Sign' };
    clickable.position.set(4, 2, 0);
    root.add(clickable);

    const res = batchStaticMeshes(root, [animated]);
    expect(res.batchedMeshes).toBe(6);
    expect(res.instancedGroups).toBe(1);
    expect(res.instancedMeshes[0].count).toBe(6);
    expect(animated.parent).toBe(root);
    expect(clickable.parent).toBe(root);

    for (const inst of res.instancedMeshes) inst.dispose();
    postGeo.dispose();
    postMat.dispose();
  });

  it('significantly reduces draw calls in CommunityProp and ZooAndRiverProp without breaking updates', () => {
    const root = new THREE.Group();
    const scene = new THREE.Scene();
    const ctx = { scene, root, phase: 'day' as const, hour: 13.0 };

    const community = new CommunityProp();
    community.mount(ctx);
    let commInstanced = 0;
    let commBatchedTotal = 0;
    root.traverse((obj) => {
      if (obj instanceof THREE.InstancedMesh && obj.name === 'static-batch') {
        commInstanced++;
        commBatchedTotal += obj.count;
      }
    });
    expect(commInstanced).toBeGreaterThan(10);
    expect(commBatchedTotal).toBeGreaterThan(80);
    community.update(0.016, 1.0);
    community.dispose();

    const zooRoot = new THREE.Group();
    const zoo = new ZooAndRiverProp();
    zoo.mount({ scene, root: zooRoot, phase: 'day', hour: 13.0 });
    let zooInstanced = 0;
    let zooBatchedTotal = 0;
    zooRoot.traverse((obj) => {
      if (obj instanceof THREE.InstancedMesh && obj.name === 'static-batch') {
        zooInstanced++;
        zooBatchedTotal += obj.count;
      }
    });
    expect(zooInstanced).toBeGreaterThan(15);
    expect(zooBatchedTotal).toBeGreaterThan(80);
    zoo.update(0.016, 1.0, {
      agents: [],
      helpers: [],
      pendingAgentIds: new Set(),
      activePackets: [],
      theme: 'dark',
    });
    zoo.dispose();
  });
});

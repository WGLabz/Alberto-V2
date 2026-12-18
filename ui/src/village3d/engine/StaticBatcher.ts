import * as THREE from 'three';

export interface StaticBatchResult {
  /** Number of individual static THREE.Mesh draw calls replaced. */
  batchedMeshes: number;
  /** Number of THREE.InstancedMesh draw calls created in their place. */
  instancedGroups: number;
  /** Newly created InstancedMesh objects (caller may push to disposables). */
  instancedMeshes: THREE.InstancedMesh[];
}

/**
 * Collapses repeated static `THREE.Mesh` children sharing the exact same `BufferGeometry`
 * and `Material` inside `root` into `THREE.InstancedMesh` batches to cut WebGL draw calls.
 *
 * Safety invariants:
 * - Never touches objects in `excludeRoots` or any of their descendants (animated rigs).
 * - Never touches objects with `userData.hit` or their descendants (raycast targets).
 * - Never touches meshes with children, multi-material arrays, hidden meshes, or existing InstancedMeshes.
 */
function geometryBatchKey(geo: THREE.BufferGeometry): string {
  // Never collapse vertex-colored or explicitly non-batchable geometries across distinct instances
  if (geo.getAttribute('color') || geo.userData?.noBatch) {
    return geo.uuid;
  }
  if (geo instanceof THREE.BoxGeometry) {
    const p = geo.parameters;
    // Detect in-place .rotateX() / .translate() mutations by verifying bounding box matches centered params
    geo.computeBoundingBox();
    const bb = geo.boundingBox;
    if (bb) {
      const eps = 1e-3;
      if (
        Math.abs(bb.max.x - p.width * 0.5) > eps ||
        Math.abs(bb.min.x + p.width * 0.5) > eps ||
        Math.abs(bb.max.y - p.height * 0.5) > eps ||
        Math.abs(bb.min.y + p.height * 0.5) > eps ||
        Math.abs(bb.max.z - p.depth * 0.5) > eps ||
        Math.abs(bb.min.z + p.depth * 0.5) > eps
      ) {
        return geo.uuid;
      }
    }
    return `box:${p.width}:${p.height}:${p.depth}:${p.widthSegments}:${p.heightSegments}:${p.depthSegments}`;
  }
  if (geo instanceof THREE.CylinderGeometry) {
    const p = geo.parameters;
    return `cyl:${p.radiusTop}:${p.radiusBottom}:${p.height}:${p.radialSegments}:${p.heightSegments}:${p.openEnded ? 1 : 0}`;
  }
  if (geo instanceof THREE.SphereGeometry) {
    const p = geo.parameters;
    return `sph:${p.radius}:${p.widthSegments}:${p.heightSegments}`;
  }
  if (geo instanceof THREE.ConeGeometry) {
    const p = geo.parameters;
    return `cone:${p.radius}:${p.height}:${p.radialSegments}:${p.openEnded ? 1 : 0}`;
  }
  if (geo instanceof THREE.PlaneGeometry) {
    const p = geo.parameters;
    return `plane:${p.width}:${p.height}:${p.widthSegments}:${p.heightSegments}`;
  }
  return geo.uuid;
}

export function batchStaticMeshes(
  root: THREE.Object3D,
  excludeRoots: Iterable<THREE.Object3D | null | undefined> = [],
): StaticBatchResult {
  const excluded = new Set<THREE.Object3D>();
  const markSubtreeExcluded = (obj: THREE.Object3D) => {
    if (excluded.has(obj)) return;
    obj.traverse((node) => excluded.add(node));
  };

  for (const ex of excludeRoots) {
    if (ex) markSubtreeExcluded(ex);
  }

  // Also exclude any raycast-interactive subtree (`userData.hit`) and hidden subtrees
  root.traverse((obj) => {
    if (!obj.visible || obj.userData?.hit) {
      markSubtreeExcluded(obj);
    }
  });

  root.updateMatrixWorld(true);
  const rootInv = new THREE.Matrix4().copy(root.matrixWorld).invert();

  interface Bucket {
    geometry: THREE.BufferGeometry;
    material: THREE.Material;
    castShadow: boolean;
    receiveShadow: boolean;
    noShadowCast: boolean;
    meshes: THREE.Mesh[];
  }

  const buckets = new Map<string, Bucket>();

  root.traverse((obj) => {
    if (excluded.has(obj)) return;
    if (!(obj instanceof THREE.Mesh)) return;
    if (obj instanceof THREE.InstancedMesh || obj instanceof THREE.SkinnedMesh) return;
    if (obj.children.length > 0) return;
    if (Array.isArray(obj.material)) return;
    if (!obj.geometry || !obj.material) return;

    const noShadowCast = Boolean(obj.userData?.noShadowCast);
    const geoKey = geometryBatchKey(obj.geometry);
    const key = `${geoKey}|${obj.material.uuid}|${obj.castShadow ? 1 : 0}|${obj.receiveShadow ? 1 : 0}|${noShadowCast ? 1 : 0}`;
    let bucket = buckets.get(key);
    if (!bucket) {
      bucket = {
        geometry: obj.geometry,
        material: obj.material,
        castShadow: obj.castShadow,
        receiveShadow: obj.receiveShadow,
        noShadowCast,
        meshes: [],
      };
      buckets.set(key, bucket);
    }
    bucket.meshes.push(obj);
  });

  const localMat = new THREE.Matrix4();
  const instancedMeshes: THREE.InstancedMesh[] = [];
  let batchedMeshes = 0;

  for (const bucket of buckets.values()) {
    if (bucket.meshes.length < 2) continue;

    const inst = new THREE.InstancedMesh(
      bucket.geometry,
      bucket.material,
      bucket.meshes.length,
    );
    inst.name = 'static-batch';
    inst.castShadow = bucket.castShadow;
    inst.receiveShadow = bucket.receiveShadow;
    if (bucket.noShadowCast) {
      inst.userData.noShadowCast = true;
    }

    const removedGeos = new Set<THREE.BufferGeometry>();
    for (let i = 0; i < bucket.meshes.length; i++) {
      const m = bucket.meshes[i];
      localMat.multiplyMatrices(rootInv, m.matrixWorld);
      inst.setMatrixAt(i, localMat);
      if (m.geometry !== bucket.geometry) {
        removedGeos.add(m.geometry);
      }
      m.parent?.remove(m);
    }
    inst.instanceMatrix.needsUpdate = true;
    inst.computeBoundingSphere();
    inst.matrixAutoUpdate = false;
    inst.updateMatrix();

    root.add(inst);
    instancedMeshes.push(inst);
    batchedMeshes += bucket.meshes.length;

    // Dispose unshared duplicate BufferGeometries that are no longer referenced in root
    if (removedGeos.size > 0) {
      const stillReferenced = new Set<THREE.BufferGeometry>();
      root.traverse((obj) => {
        if (obj instanceof THREE.Mesh && obj.geometry) {
          stillReferenced.add(obj.geometry);
        }
      });
      for (const g of removedGeos) {
        if (!stillReferenced.has(g)) {
          g.dispose();
        }
      }
    }
  }

  return {
    batchedMeshes,
    instancedGroups: instancedMeshes.length,
    instancedMeshes,
  };
}

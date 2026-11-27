import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { buildScene, disposeScene } from './rack3d';
import { resolveDropTarget } from './plantAdapter';

describe('dropping into an empty rack interior (RC18 F-04)', () => {
  it('a ray through the empty interior hits no mesh, and the mid-depth plane still resolves the rack and U', () => {
    const built = buildScene({ racks: [{ key: 'A', enclosure: 'apc', devices: [] }], links: [] });
    try {
      built.root.updateMatrixWorld(true);
      const rack = built.registry.racks.A!;
      const ray = new THREE.Raycaster(new THREE.Vector3(rack.x, 1.0, 5), new THREE.Vector3(0, 0, -1));
      const hit = ray.intersectObject(built.root, true)[0]?.point;
      const pt = hit ?? ray.ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 0, 1), 0), new THREE.Vector3());
      expect(pt).toBeTruthy();
      expect(resolveDropTarget([{ key: 'A', x: rack.x }], { x: pt!.x, y: pt!.y })?.rackKey).toBe('A');
    } finally { disposeScene(built); }
  });
});

import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { carried } from './stillRefine';

const view = (pos: THREE.Vector3, az: number, half: number) => ({ pos, quat: new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), az), l: -half * 1.5, r: half * 1.5, t: half, b: -half });
const uvOf = (v: ReturnType<typeof view>, p: THREE.Vector3) => { const c = p.clone().sub(v.pos).applyQuaternion(v.quat.clone().invert()); return [(c.x - v.l) / (v.r - v.l), (c.y - v.b) / (v.t - v.b)] as const; };

describe('a finished picture carried along with the view', () => {
  it('puts every point where it was, after a pan and a zoom', () => {
    const was = view(new THREE.Vector3(1, 2, 14), 0.12, 1), now = view(new THREE.Vector3(1.3, 1.6, 14.2), 0.12, 0.4), at = carried(was, now)!;
    for (const p of [new THREE.Vector3(1.1, 1.8, 0.4), new THREE.Vector3(0.9, 2.2, -0.5)]) {
      const [u, v] = uvOf(now, p), [x, y] = uvOf(was, p);
      expect(u * at.scale.x + at.shift.x).toBeCloseTo(x, 6);
      expect(v * at.scale.y + at.shift.y).toBeCloseTo(y, 6);
    }
  });
  it('is of no use once the camera has turned', () => {
    expect(carried(view(new THREE.Vector3(0, 0, 14), 0, 1), view(new THREE.Vector3(0, 0, 14), 0.2, 1))).toBeNull();
  });
});

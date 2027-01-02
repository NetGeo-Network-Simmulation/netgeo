import * as THREE from 'three';
import { expect, it } from 'vitest';

const plain = THREE.CatmullRomCurve3.prototype.getPoint;

it('gives the very same points as three.js, also when a control point moves', async () => {
  await import('./fastCurve');
  const quick = THREE.CatmullRomCurve3.prototype.getPoint;
  expect(quick).not.toBe(plain);
  const at = (c: THREE.CatmullRomCurve3, how: typeof plain) => Array.from({ length: 301 }, (_, k) => how.call(c, k / 300).toArray());
  const V = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z);
  const pts = Array.from({ length: 12 }, (_, k) => V(Math.sin(k * 1.3), k * 0.11, Math.cos(k * 0.7)));
  const list = [[V(0, 0, 0), V(1, 2, 3)], pts, [V(0, 0, 0), V(0, 0, 0), V(1, 0, 0), V(1, 0, 0), V(2, 1, 0)], [...pts.slice(0, 5), pts[4]!.clone()]];
  for (const p of list) for (const [closed, type] of [[false, 'centripetal'], [true, 'centripetal'], [false, 'catmullrom']] as const) {
    const c = new THREE.CatmullRomCurve3(p, closed, type);
    expect(at(c, quick)).toEqual(at(c, plain));
  }
  const c = new THREE.CatmullRomCurve3(pts, false, 'centripetal');
  quick.call(c, 0.5); pts[6]!.x += 0.3;
  expect(at(c, quick)).toEqual(at(c, plain));
});

import * as THREE from 'three';
import { describe, expect, it } from 'vitest';

const plain = THREE.Mesh.prototype.raycast;
const knot = () => new THREE.TorusKnotGeometry(1, 0.3, 400, 16);
const shoot = (o: THREE.Object3D, cast: typeof plain) => {
  const quick = THREE.Mesh.prototype.raycast, out: string[] = [];
  THREE.Mesh.prototype.raycast = cast;
  for (let k = 0; k < 60; k++) {
    const from = new THREE.Vector3(Math.sin(k) * 5, Math.cos(k * 1.7) * 5, Math.cos(k) * 5), caster = new THREE.Raycaster(from, new THREE.Vector3(Math.sin(k * 3) * 0.8, 0.2, 0).sub(from).normalize());
    out.push(caster.intersectObject(o, true).map((h) => `${h.faceIndex}:${h.instanceId ?? ''}:${h.distance.toFixed(6)}`).join(' '));
  }
  THREE.Mesh.prototype.raycast = quick;
  return out;
};

describe('fastPick', () => {
  it('finds exactly what three.js finds, in indexed, plain, turned and instanced meshes', async () => {
    await import('./fastPick');
    const quick = THREE.Mesh.prototype.raycast, mat = new THREE.MeshBasicMaterial();
    expect(quick).not.toBe(plain);
    const turned = new THREE.Mesh(knot(), mat); turned.position.set(0.3, -0.2, 0.1); turned.rotation.set(0.4, 1, 0); turned.scale.set(1, 1.5, 0.7); turned.updateMatrixWorld();
    const many = new THREE.InstancedMesh(knot(), mat, 3); [0, 1, 2].forEach((i) => many.setMatrixAt(i, new THREE.Matrix4().makeTranslation(i - 1, 0, i * 0.5))); many.updateMatrixWorld();
    for (const o of [new THREE.Mesh(knot(), mat), new THREE.Mesh(knot().toNonIndexed(), mat), turned, many]) {
      const hits = shoot(o, quick);
      expect(hits).toEqual(shoot(o, plain));
      expect(hits.some(Boolean)).toBe(true);
    }
  });

  it('keeps to the part of the geometry that is drawn, and sees a moved vertex', () => {
    const g = knot(), mesh = new THREE.Mesh(g, new THREE.MeshBasicMaterial()), quick = THREE.Mesh.prototype.raycast;
    g.setDrawRange(600, 9000);
    expect(shoot(mesh, quick)).toEqual(shoot(mesh, plain));
    expect(g.drawRange).toEqual({ start: 600, count: 9000 });
    g.attributes.position!.setXYZ(700, 9, 9, 9); g.attributes.position!.needsUpdate = true; g.boundingSphere = null;
    expect(shoot(mesh, quick)).toEqual(shoot(mesh, plain));
  });
});

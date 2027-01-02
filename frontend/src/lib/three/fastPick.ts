import * as THREE from 'three';

/**
 * Picking in a full hall: three.js tests every triangle of a mesh the ray comes near, and the cables of one rack are millions of them, so
 * each move of the mouse took seconds. Here a big mesh is first looked at in blocks of triangles that follow each other (and so lie
 * together); only the blocks the ray passes through are tested. Same hits, same order of work for small meshes.
 */
const BLOCK = 128 * 3, SMALL = 2048 * 3;
interface Blocks { box: Float32Array; stamp: string }
const known = new WeakMap<THREE.BufferGeometry, Blocks>();
const p = new THREE.Vector3(), box = new THREE.Box3(), ray = new THREE.Ray(), toLocal = new THREE.Matrix4(), at = new THREE.Vector3();

function blocksOf(g: THREE.BufferGeometry, pos: THREE.BufferAttribute | THREE.InterleavedBufferAttribute, n: number): Float32Array {
  const stamp = `${n}/${g.index?.version ?? 0}/${(pos as THREE.BufferAttribute).version ?? 0}`, had = known.get(g);
  if (had?.stamp === stamp) return had.box;
  const out = new Float32Array(Math.ceil(n / BLOCK) * 6);
  for (let b = 0, k = 0; k < n; b += 6, k += BLOCK) {
    box.makeEmpty();
    for (let i = k; i < Math.min(n, k + BLOCK); i++) box.expandByPoint(p.fromBufferAttribute(pos, g.index ? g.index.getX(i) : i));
    box.expandByScalar(1e-5); // the boxes are kept as 32-bit numbers
    box.min.toArray(out, b); box.max.toArray(out, b + 3);
  }
  known.set(g, { box: out, stamp });
  return out;
}

const every = THREE.Mesh.prototype.raycast;
THREE.Mesh.prototype.raycast = function raycast(this: THREE.Mesh, caster, hits) {
  const g = this.geometry, pos = g.attributes.position as THREE.BufferAttribute | undefined, n = g.index?.count ?? pos?.count ?? 0;
  if (!pos || n < SMALL || Array.isArray(this.material) || g.morphAttributes.position || (this as unknown as THREE.SkinnedMesh).isSkinnedMesh) return every.call(this, caster, hits);
  if (!g.boundingSphere) g.computeBoundingSphere();
  ray.copy(caster.ray).applyMatrix4(toLocal.copy(this.matrixWorld).invert());
  if (!ray.intersectsSphere(g.boundingSphere!)) return undefined;
  const blocks = blocksOf(g, pos, n), had = g.drawRange, first = Math.max(0, had.start), last = Math.min(n, had.start + had.count);
  try {
    for (let b = 0, k = 0; k < n; b += 6, k += BLOCK) {
      box.min.fromArray(blocks, b); box.max.fromArray(blocks, b + 3);
      if (!ray.intersectBox(box, at) && !box.containsPoint(ray.origin)) continue;
      const start = Math.max(first, k), end = Math.min(last, k + BLOCK);
      if (end <= start) continue;
      g.drawRange = { start, count: end - start };
      every.call(this, caster, hits);
    }
  } finally { g.drawRange = had; }
  return undefined;
};

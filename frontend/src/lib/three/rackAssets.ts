/**
 * Blender-authored enclosure GLBs (tools/blender/rack_models.py → public/3d/racks/). One scene per RACK_SPECS key; a
 * key without an entry (no primary-source model yet) keeps the procedural enclosure in rack3d.ts.
 * Named nodes: door_front / door_rear_l / door_rear_r (hinge pivots), rail_fl|fr|rl|rr, pdu_mount_l|r, roof_entry_*.
 */
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';
import { fetchGlb } from './glbFetch';
import { upliftScene } from './surfaceDetail';

export const RACK_ASSET_URLS: Readonly<Record<string, string>> = {
  apc: '/3d/racks/apc-netshelter-sx-ar3100.glb',
  rittal: '/3d/racks/rittal-ts-it-5508-110.glb',
  'apc-wide': '/3d/racks/apc-netshelter-sx-ar3150.glb',
  'apc-open4': '/3d/racks/apc-open-frame-ar203a.glb',
  vertiv: '/3d/racks/vertiv-vr3100.glb',
  'vertiv-wide': '/3d/racks/vertiv-vr3350.glb',
  cpi: '/3d/racks/cpi-zetaframe-za12-a1000-71.glb',
  eaton: '/3d/racks/eaton-re-42u-600-1000.glb',
  hpe: '/3d/racks/hpe-g2-enterprise-p9k37a.glb',
  dell: '/3d/racks/dell-4210.glb',
};

const cache: Record<string, THREE.Group> = {};
const inflight: Record<string, Promise<void> | undefined> = {};

/**
 * Rail holes and door perforation export as alphaMode MASK: rail holes are a hard 0.5 cut-out, the door uses alpha-to-coverage
 * (see below); the metal between holes renders opaque, never blended. Both are seen from either side, so they are double-sided.
 */
function tuneMaterials(scene: THREE.Group) {
  scene.traverse((o) => {
    if (!(o instanceof THREE.Mesh)) return;
    const m = o.material as THREE.MeshStandardMaterial;
    if (!/-(rail|door)$/.test(m.name)) return;
    m.transparent = false; m.depthWrite = true; m.side = THREE.DoubleSide;
    if (m.name.endsWith('-door')) {
      // RC4 F13: the 70%-open perforation mip-averages to alpha ~0.3, which a 0.1 cut-off turned into a solid grey slab
      // at rack distance and a see-through mesh up close. Alpha-to-coverage (MSAA) keeps the same openness at every zoom.
      m.alphaTest = 0; m.alphaToCoverage = true;
    } else m.alphaTest ||= 0.5;
  });
}

export function loadRackAssets(
  keys: Iterable<string>,
  fetchArrayBuffer: (url: string) => Promise<ArrayBuffer> = fetchGlb,
): Promise<void> {
  const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
  return Promise.all([...new Set(keys)].map((key) => {
    const url = RACK_ASSET_URLS[key];
    if (!url || cache[key]) return Promise.resolve();
    inflight[key] ??= (async () => {
      const gltf = await loader.parseAsync(await fetchArrayBuffer(url), '');
      tuneMaterials(gltf.scene);
      upliftScene(gltf.scene);
      cache[key] = gltf.scene;
    })().catch((error) => { console.warn(`Optional rack model unavailable: ${key}`, error); });
    return inflight[key];
  })).then(() => undefined);
}

/** The model of a rack, `ru` units high; without it as it was built. */
export function getRackAsset(key: string, ru?: number): THREE.Group | undefined {
  const own = cache[key], built = own?.getObjectByName('rail_fl')?.userData.ru_count as number | undefined;
  if (!own || !ru || !built || ru === built) return own;
  if (ru > RAIL_ROWS) return undefined;
  return (cache[`${key}:${ru}`] ??= cutToHeight(own, (ru - built) * RU_M));
}
const RU_M = 0.04445;
/** Units the rail texture numbers (rack_models.py RAIL_ROWS). */
const RAIL_ROWS = 52;

/** The same rack, `grow` metres taller or shorter: parts that run from bottom to top are cut to length, small ones (hinges, latches, locks) keep
 *  their size and move in proportion, so the numbering of the rails and the holes of the doors stay as they are. */
function cutToHeight(own: THREE.Group, grow: number): THREE.Group {
  const copy = own.clone(true), at = new THREE.Vector3();
  own.updateMatrixWorld(true);
  const box = new THREE.Box3();
  own.traverse((o) => { if ((o as THREE.Mesh).isMesh && !/^(casters|feet)__/.test(o.name)) box.expandByObject(o); });
  const tall = box.max.y, pairs: [THREE.Object3D, THREE.Object3D][] = [];
  const walk = (a: THREE.Object3D, b: THREE.Object3D) => { pairs.push([a, b]); a.children.forEach((c, i) => walk(c, b.children[i]!)); };
  walk(own, copy);
  const moved = (y: number) => y + grow * THREE.MathUtils.clamp(y / tall, 0, 1);
  const base = (o: THREE.Object3D) => o.getWorldPosition(at).y;
  for (const [a, b] of pairs) {
    if (a === own || (a as THREE.Mesh).isMesh || a.name.startsWith('rail_')) continue;
    b.position.y += moved(base(a)) - base(a); // pivots of the doors, openings of the roof
    if (Array.isArray(a.userData.ru_centers_mm)) b.userData = { ...a.userData };
  }
  const u = Math.round(grow / RU_M);
  for (const [a, b] of pairs) if (a.name.startsWith('rail_') && a.userData.ru_count) {
    const n = (a.userData.ru_count as number) + u;
    b.userData = { ...a.userData, ru_count: n, ru_centers_mm: Array.from({ length: n }, (_, k) => +((base(a) + (k + 0.5) * RU_M) * 1000).toFixed(3)) };
  }
  for (const [a, b] of pairs) {
    if (!(a as THREE.Mesh).isMesh || /^(casters|feet)__/.test(a.name)) continue;
    const mesh = a as THREE.Mesh, old = mesh.geometry, geo = old.clone(), from = old.getAttribute('position'), n = from.count;
    const shift = b.parent && b.parent !== copy ? moved(base(a.parent!)) - base(a.parent!) : 0; // what its pivot has moved already
    const p = new Float32Array(n * 3), ys = new Float32Array(n), inv = new THREE.Matrix4().copy(mesh.matrixWorld).invert(), v = new THREE.Vector3();
    // vertices at one place belong to one part, and so do the corners of a triangle
    const root = Int32Array.from({ length: n }, (_, i) => i), side = root.slice(); // parts; and the single sides of them, each with its own piece of the picture
    const top = (of: Int32Array, i: number): number => { while (of[i] !== i) { of[i] = of[of[i]!]!; i = of[i]!; } return i; }, find = (i: number) => top(root, i);
    const seen = new Map<string, number>(), w: THREE.Vector3[] = [];
    for (let i = 0; i < n; i++) {
      w.push(v.fromBufferAttribute(from, i).applyMatrix4(mesh.matrixWorld).clone());
      ys[i] = v.y;
      const key = `${v.x.toFixed(5)},${v.y.toFixed(5)},${v.z.toFixed(5)}`, same = seen.get(key);
      if (same === undefined) seen.set(key, i); else root[find(i)] = find(same);
    }
    const ix = old.index, tris = ix ? ix.count : n;
    for (let t = 0; t < tris; t += 3) { const c = [0, 1, 2].map((q) => (ix ? ix.getX(t + q) : t + q)); for (const of of [root, side]) for (const q of [c[1]!, c[2]!]) of[top(of, q)] = top(of, c[0]!); }
    const lo = new Map<number, number>(), hi = new Map<number, number>();
    for (let i = 0; i < n; i++) { const r = find(i); lo.set(r, Math.min(lo.get(r) ?? Infinity, ys[i]!)); hi.set(r, Math.max(hi.get(r) ?? -Infinity, ys[i]!)); }
    const uv = old.getAttribute('uv'), uvs = uv && new Float32Array(n * 2), rate = new Map<number, number>();
    if (uv) { // how fast the picture runs up a tall part
      const low = new Map<number, number>();
      for (let i = 0; i < n; i++) { const r = find(i); if (ys[i]! - lo.get(r)! < 1e-4) low.set(top(side, i), uv.getY(i)); }
      for (let i = 0; i < n; i++) { const r = find(i), h = hi.get(r)! - lo.get(r)!; if (h > 0.3 && hi.get(r)! - ys[i]! < 1e-4) rate.set(top(side, i), (uv.getY(i) - (low.get(top(side, i)) ?? uv.getY(i))) / h); }
    }
    for (let i = 0; i < n; i++) {
      const r = find(i), y0 = lo.get(r)!, y1 = hi.get(r)!, mid = (y0 + y1) / 2, long = y1 - y0 > 0.3;
      // an end of a long part near the top or the bottom keeps its distance to it, one in the middle goes along in proportion
      const end = (y: number) => (y > tall * 0.9 ? grow : y < tall * 0.1 ? 0 : moved(y) - y), by = long ? (ys[i]! > mid ? end(y1) : end(y0)) : end(mid);
      v.copy(w[i]!); v.y += by - shift; v.applyMatrix4(inv);
      p[i * 3] = v.x; p[i * 3 + 1] = v.y; p[i * 3 + 2] = v.z;
      if (uvs) { uvs[i * 2] = uv.getX(i); uvs[i * 2 + 1] = uv.getY(i) + (long && ys[i]! > mid ? (end(y1) - end(y0)) * (rate.get(top(side, i)) ?? 0) : 0); }
    }
    geo.setAttribute('position', new THREE.BufferAttribute(p, 3));
    if (uvs) geo.setAttribute('uv', new THREE.BufferAttribute(uvs, 2));
    geo.computeBoundingBox(); geo.computeBoundingSphere();
    (b as THREE.Mesh).geometry = geo;
  }
  return copy;
}

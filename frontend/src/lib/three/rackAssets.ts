/**
 * Blender-authored enclosure GLBs (tools/blender/rack_models.py → public/3d/racks/). One scene per RACK_SPECS key; a
 * key without an entry (no primary-source model yet) keeps the procedural enclosure in rack3d.ts.
 * Named nodes: door_front / door_rear_l / door_rear_r (hinge pivots), rail_fl|fr|rl|rr, pdu_mount_l|r, roof_entry_*.
 */
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';
import { fetchGlb } from './glbFetch';

export const RACK_ASSET_URLS: Readonly<Record<string, string>> = {
  apc: '/3d/racks/apc-netshelter-sx-ar3100.glb',
  rittal: '/3d/racks/rittal-ts-it-5508-110.glb',
};

const cache: Record<string, THREE.Group> = {};
const inflight: Record<string, Promise<void> | undefined> = {};

/**
 * Rail holes and door perforation export as alphaMode MASK (hard cut-out, cutoff 0.5 rail / 0.1 door): the metal between
 * holes renders opaque, never blended. Both are seen from either side, so they are double-sided.
 */
function tuneMaterials(scene: THREE.Group) {
  scene.traverse((o) => {
    if (!(o instanceof THREE.Mesh)) return;
    const m = o.material as THREE.MeshStandardMaterial;
    if (!/-(rail|door)$/.test(m.name)) return;
    m.transparent = false; m.depthWrite = true; m.side = THREE.DoubleSide;
    m.alphaTest ||= m.name.endsWith('-door') ? 0.1 : 0.5;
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
      cache[key] = gltf.scene;
    })().catch((error) => { console.warn(`Optional rack model unavailable: ${key}`, error); });
    return inflight[key];
  })).then(() => undefined);
}

export function getRackAsset(key: string): THREE.Group | undefined {
  return cache[key];
}

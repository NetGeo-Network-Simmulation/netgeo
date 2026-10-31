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

/** The exporter writes the rail alpha as BLEND; the EIA holes want a hard cut-out, the perforated doors want blending. */
function tuneMaterials(scene: THREE.Group) {
  scene.traverse((o) => {
    if (!(o instanceof THREE.Mesh)) return;
    const m = o.material as THREE.MeshStandardMaterial;
    if (m.name.endsWith('-rail')) { m.transparent = false; m.alphaTest = 0.5; m.depthWrite = true; m.side = THREE.DoubleSide; }
    else if (m.name.endsWith('-door')) { m.transparent = true; m.alphaTest = 0.02; m.depthWrite = false; }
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

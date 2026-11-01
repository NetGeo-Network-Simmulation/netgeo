/** Test-only synthetic plants for the 3D-PERF budget tests: N devices over 42U racks, ~60% Blender GLB SKUs and ~40% procedural. */
import * as THREE from 'three';
import { vi } from 'vitest';
import { readFile, readdir } from 'node:fs/promises';
import path from 'node:path';
import { devicePacksApi } from '@/api/client';
import { invalidatePackAssetRegistry, loadBootAssets, loadBrandAssets } from './bootAssets';
import { glbFile } from './testGlbPath';
import type { BuildOptions, BuiltScene, DeviceDef } from './rack3d';
import type { ChassisFamily } from './bootAssets';

/** Static-map families (no pack lookup) with a committed GLB under public/3d. */
export const PERF_FAMILIES: ChassisFamily[] = [
  'chassis-cisco-c9300-48p-nm8x', 'chassis-huawei-s5735-l48t4s-a-v2', 'chassis-mikrotik-ccr2116-12g-4splus',
  'chassis-mikrotik-hex-rb750gr3', 'chassis-dell-r760', 'chassis-dlink-dgs-3630-52pc', 'chassis-gigabyte-r264-s30-aav1',
  'chassis-tplink-omada-sg3428x', 'chassis-alliedtelesis-x230-28gp', 'chassis-fs-s5860-48sc', 'chassis-lenovo-sr650-v4',
  'chassis-zyxel-xgs4600-52f', 'chassis-netgear-m4300-52g-poe-plus', 'chassis-ubiquiti-usw-pro-48', 'chassis-aruba-2930f',
  'chassis-juniper-ex4400-48p', 'chassis-paloalto-pa560', 'chassis-fortinet-fg900g',
];

const PROC_KINDS: { kind: DeviceDef['kind']; type: 'rj45' | 'lc'; n: number }[] = [
  { kind: 'switch', type: 'rj45', n: 24 }, { kind: 'patch', type: 'rj45', n: 24 }, { kind: 'odf', type: 'lc', n: 24 },
  { kind: 'switch', type: 'rj45', n: 48 }, { kind: 'duct', type: 'rj45', n: 0 },
];

export function syntheticPlant(n: number, families: readonly ChassisFamily[] = PERF_FAMILIES): BuildOptions {
  const perRack = 40;
  const racks: BuildOptions['racks'] = [];
  for (let r = 0; r * perRack < n; r++) {
    const devices: DeviceDef[] = [];
    for (let i = 0; i < perRack && r * perRack + i < n; i++) {
      const k = r * perRack + i;
      const glb = k % 5 < 3 && families.length > 0;
      const base = { id: `d${k}`, u: i + 1, h: 1, brand: 'Test', accent: 0x847e75, chassis: 0x1c1c1a };
      if (glb) {
        const fam = families[k % families.length]!;
        devices.push({ ...base, kind: 'switch', model: fam, ports: 24, chassisAsset: fam, portGroups: [{ type: 'rj45', count: 24 }] });
      } else {
        const p = PROC_KINDS[k % PROC_KINDS.length]!;
        devices.push({ ...base, kind: p.kind, model: `${p.kind}-${p.n}`, ports: p.n, portGroups: p.n ? [{ type: p.type, count: p.n }] : undefined });
      }
    }
    racks.push({ key: `rack-${r}`, enclosure: 'apc', devices, ruHeight: 42 });
  }
  return { racks, links: [] };
}

function isDrawn(o: THREE.Object3D): boolean {
  for (let p: THREE.Object3D | null = o; p; p = p.parent) if (!p.visible) return false;
  const m = (o as THREE.Mesh).material as THREE.Material | THREE.Material[] | undefined;
  if (m && !Array.isArray(m) && m.visible === false) return false;
  return !(o as THREE.InstancedMesh).isInstancedMesh || (o as THREE.InstancedMesh).count > 0;
}

/** Draw calls a renderer would submit: visible drawable objects (instanced ones count once). No WebGL needed. */
export function countDrawCalls(root: THREE.Object3D): number {
  let n = 0;
  root.traverse((o) => {
    const d = o as THREE.Mesh & THREE.Sprite & THREE.Line;
    if ((d.isMesh || d.isSprite || d.isLine) && isDrawn(o)) n++;
  });
  return n;
}

/** Bytes of unique textures on drawn objects (RGBA, +1/3 for mips); data textures counted by their array. */
export function textureBytes(root: THREE.Object3D): number {
  const seen = new Set<THREE.Texture>();
  let bytes = 0;
  root.traverse((o) => {
    if (!isDrawn(o)) return; // only textures a renderer would actually upload
    const m = (o as THREE.Mesh).material as THREE.Material | THREE.Material[] | undefined;
    for (const mat of m ? (Array.isArray(m) ? m : [m]) : []) {
      for (const v of Object.values(mat as unknown as Record<string, unknown>)) {
        const t = v as THREE.Texture;
        if (!t || !t.isTexture || seen.has(t)) continue;
        seen.add(t);
        const img = t.image as { width?: number; height?: number; data?: ArrayLike<number> } | undefined;
        if (!img?.width || !img.height) continue;
        bytes += img.width * img.height * 4 * (t.generateMipmaps && !(t as THREE.DataTexture).isDataTexture ? 4 / 3 : 1);
      }
    }
  });
  return bytes;
}

async function nodeFetch(url: string): Promise<ArrayBuffer> {
  const buf = await readFile(glbFile(url));
  return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
}

/** Mock the pack list with every committed manifest, then load connector/cage assets and the PERF_FAMILIES GLBs from disk. */
export async function loadPerfAssets(): Promise<void> {
  const dir = path.resolve(__dirname, '../../../../network/devices/packs');
  const packs = [];
  for (const d of await readdir(dir, { withFileTypes: true })) {
    if (d.isDirectory()) packs.push({ ...JSON.parse(await readFile(path.join(dir, d.name, 'manifest.json'), 'utf8')), enabled: true });
  }
  vi.spyOn(devicePacksApi, 'list').mockResolvedValue(packs);
  invalidatePackAssetRegistry();
  await loadBootAssets(nodeFetch);
  await loadBrandAssets(PERF_FAMILIES, nodeFetch);
}

/** The `chassis` of one device as a plain Object3D tree (Blender SKUs are instanced, so this materializes a throwaway copy). */
export function chassisOf(built: BuiltScene, id?: string): THREE.Object3D {
  const node = (id ? built.registry.devices[id]!.group : built.root).getObjectByName('chassis')!;
  return built.registry.instancer.materialize(node.userData.dev as string) ?? node;
}

/** GPU-resident texture bytes: drawn material textures + the LED data texture + the screen atlas. */
export function gpuTextureBytes(b: BuiltScene): number {
  const i = b.registry.instancer;
  return textureBytes(b.root) + (i.led?.data.byteLength ?? 0) + (i.atlas ? 2048 * 2048 * 4 : 0);
}

import { describe, expect, it } from 'vitest';
import { readFile } from 'node:fs/promises';
import { execFileSync } from 'node:child_process';
import path from 'node:path';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';

const ROOT = path.resolve(__dirname, '../../../public/3d/brands');

async function load(file: string): Promise<THREE.Group> {
  const raw = await readFile(file);
  const buffer = raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.byteLength);
  return new Promise((resolve, reject) => new GLTFLoader().setMeshoptDecoder(MeshoptDecoder).parse(buffer, '', (g) => resolve(g.scene), reject));
}

/** A front-plane port hook whose front-view ray first hits the painted `-face` plate is covered by the plate (no cage
 *  hole). Virtual `top`-plane hooks (internal Wi-Fi/LTE radios at the panel centre) are not connectors and are skipped. */
export async function coveredPorts(file: string): Promise<string[]> {
  const scene = await load(file);
  scene.updateMatrixWorld(true);
  const rc = new THREE.Raycaster();
  const bad: string[] = [];
  scene.traverse((o) => {
    if (!/^port_\d+$/.test(o.name) || o.userData.plane !== 'front') return;
    const p = o.getWorldPosition(new THREE.Vector3());
    rc.set(new THREE.Vector3(p.x, p.y, 5), new THREE.Vector3(0, 0, -1));
    const hit = rc.intersectObject(scene, true)[0];
    if (hit && /-face$/.test(hit.object.name)) bad.push(o.name);
  });
  return bad;
}

describe('front-panel port hooks are not covered by the face plate', () => {
  it('UDM-Pro: all 11 port hooks open (HDD bay used to swallow LAN7/8)', async () => {
    expect(await coveredPorts(path.join(ROOT, 'ubiquiti/udm-pro.glb'))).toEqual([]);
  });
});

/** `file:port_NNN` -> reason, only for ports that are genuinely blind on the real device. Empty on purpose. */
const ALLOW: Record<string, string> = {};

describe('every tracked GLB: no port hook covered by a face plate', () => {
  const files = execFileSync('git', ['ls-files', '*.glb'], { cwd: ROOT, encoding: 'utf8' }).split('\n').filter(Boolean);
  it('scans all tracked GLBs', async () => {
    const out: Record<string, string[]> = {};
    for (const f of files) {
      const bad = (await coveredPorts(path.join(ROOT, f))).filter((n) => !ALLOW[`${f}:${n}`]);
      if (bad.length) out[f] = bad;
    }
    expect(files.length).toBeGreaterThan(100);
    expect(out).toEqual({});
  }, 300_000);
});

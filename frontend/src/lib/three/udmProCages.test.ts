import { describe, expect, it } from 'vitest';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';

async function loadUdmPro(): Promise<THREE.Group> {
  const file = path.resolve(__dirname, '../../../public/3d/brands/ubiquiti/udm-pro.glb');
  const raw = await readFile(file);
  const buffer = raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.byteLength);
  return new Promise((resolve, reject) => {
    new GLTFLoader().setMeshoptDecoder(MeshoptDecoder)
      .parse(buffer, '', (gltf) => resolve(gltf.scene), reject);
  });
}

describe('RC16 UDM-Pro drawn front panel', () => {
  it('draws eight LAN RJ45 cage instances at the measured positions', async () => {
    const scene = await loadUdmPro();
    let geometry: THREE.BufferGeometry | undefined;
    scene.traverse((object) => {
      const mesh = object as THREE.Mesh;
      if (mesh.isMesh && mesh.geometry.getAttribute('_cageidx')) geometry = mesh.geometry;
    });
    expect(geometry).toBeTruthy();

    const ids = geometry!.getAttribute('_cageidx') as THREE.BufferAttribute;
    const positions = geometry!.getAttribute('position') as THREE.BufferAttribute;
    const groups = new Map<number, THREE.Box3>();
    for (let i = 0; i < ids.count; i++) {
      const cage = ids.getX(i);
      if (!Number.isFinite(cage) || cage <= 0) continue;
      const point = new THREE.Vector3().fromBufferAttribute(positions, i);
      const box = groups.get(cage) ?? new THREE.Box3();
      box.expandByPoint(point);
      groups.set(cage, box);
    }
    expect(groups.size).toBe(9); // eight LAN cages plus the separate WAN jack

    const expected = [
      [-95.6, 6.8], [-95.6, -6.8], [-79.7, 6.8], [-79.7, -6.8],
      [-64.1, 6.8], [-64.1, -6.8], [-48.2, 6.8], [-48.2, -6.8],
    ];
    for (let id = 1; id <= 8; id++) {
      const centre = groups.get(id)!.getCenter(new THREE.Vector3());
      expect(centre.x).toBeCloseTo(expected[id - 1]![0]! / 1000, 3);
      expect(centre.y).toBeCloseTo(expected[id - 1]![1]! / 1000, 3);
    }
  });
});

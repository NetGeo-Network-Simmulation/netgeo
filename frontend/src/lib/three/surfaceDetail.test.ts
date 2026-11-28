import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { buildScene, disposeScene } from './rack3d';
import { finishFor } from './surfaceDetail';

describe('finishFor', () => {
  it('keeps the printed face atlas free of procedural noise', () => {
    expect(finishFor('huawei-ma5800-x7-face')).toBeNull();
    expect(finishFor('huawei-ma5800-x7-shell')).toBe('powder');
    expect(finishFor('x-nickel')).toBe('brushed');
  });

  it('keeps the procedural faceplate and its printed plate free of the grain/brushed shader (RC19 R19-02)', () => {
    const built = buildScene({ racks: [{ key: 'A', enclosure: 'apc', devices: [
      { id: 'olt', u: 10, h: 6, kind: 'olt', brand: 'Huawei', model: 'MA5800-X7', accent: 0x847e75, chassis: 0x1c1c1a, ports: 32, ptype: 'sfp28' },
    ] }], links: [] });
    try {
      const mats = new Map<string, THREE.Material>();
      built.root.traverse((o) => {
        const m = o as THREE.Mesh;
        if (m.isMesh && m.name === 'front-plate') mats.set(m.name, m.material as THREE.Material);
        expect(m.name).not.toBe('designation-label');
      });
      expect(mats.size).toBe(1);
      for (const m of mats.values()) expect(m.userData.ngFinish).toBeUndefined();
      const tex = (mats.get('front-plate') as THREE.MeshStandardMaterial).map;
      expect(tex?.anisotropy).toBeGreaterThanOrEqual(16);
    } finally { disposeScene(built); }
  });
});

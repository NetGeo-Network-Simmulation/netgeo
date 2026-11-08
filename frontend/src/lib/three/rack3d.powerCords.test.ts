import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { MEDIA, buildScene, disposeScene, type BuildOptions, type DeviceDef } from './rack3d';

function dev(id: string, u: number, h: number, kind: DeviceDef['kind']): DeviceDef {
  return { id, u, h, kind, brand: 'Test', model: 'TST-1', accent: 0x847e75, chassis: 0x1c1c1a, ports: 0 };
}
const fixture = (): BuildOptions => ({
  racks: [{ key: 'A', enclosure: 'apc', devices: [
    dev('srv1', 1, 2, 'server'), dev('srv2', 4, 1, 'server'), dev('sw1', 6, 1, 'switch'), dev('sw2', 8, 1, 'switch'),
  ] }],
  links: [],
});
// srv1/srv2 = 2 PSU each, sw1/sw2 = 1 PSU each
const EXPECTED = { srv1: 2, srv2: 2, sw1: 1, sw2: 1 } as Record<string, number>;

function radiusAt(c: THREE.Curve<THREE.Vector3>, t: number, dt = 0.004): number {
  const A = c.getPointAt(Math.max(0, t - dt)), B = c.getPointAt(t), C = c.getPointAt(Math.min(1, t + dt));
  const area = new THREE.Vector3().subVectors(B, A).cross(new THREE.Vector3().subVectors(C, A)).length() / 2;
  return area < 1e-9 ? Infinity : (A.distanceTo(B) * B.distanceTo(C) * C.distanceTo(A)) / (4 * area);
}

describe('rack power cords', () => {
  it('builds one cord per PSU inlet, coloured by feed', () => {
    const built = buildScene(fixture());
    try {
      const cords = built.registry.cables.filter((c) => c.mediaKey.startsWith('pwr'));
      for (const [id, n] of Object.entries(EXPECTED)) expect(cords.filter((c) => c.meta.devs[0] === id), id).toHaveLength(n);
      for (const id of ['srv1', 'srv2']) {
        expect(cords.filter((c) => c.meta.devs[0] === id).map((c) => c.mediaKey).sort()).toEqual(['pwrA', 'pwrB']);
      }
      expect(MEDIA.pwrA!.jacket).not.toBe(MEDIA.pwrB!.jacket);
      for (const c of cords) expect((c.mesh.material as THREE.MeshStandardMaterial).color.getHex()).toBe(MEDIA[c.mediaKey]!.jacket);
    } finally { disposeScene(built); }
  });

  it('never bends tighter than minBendM = 0.038 m', () => {
    const built = buildScene(fixture());
    try {
      for (const c of built.registry.cables.filter((x) => x.mediaKey.startsWith('pwr'))) {
        expect(c.minBendM).toBe(0.038);
        for (let i = 1; i < 120; i++) {
          const t = i / 120;
          if (t < 0.03 || t > 0.97) continue;
          expect(radiusAt(c.curve, t), `${c.meta.name} @${t.toFixed(2)}`).toBeGreaterThanOrEqual(0.038);
        }
      }
    } finally { disposeScene(built); }
  });

  it('keeps cords out of every chassis and leaves the inlet straight', () => {
    const built = buildScene(fixture());
    built.root.updateMatrixWorld(true);
    try {
      const boxes = Object.values(built.registry.devices).map((d) => {
        const chassis = d.group.getObjectByName('chassis')!;
        return new THREE.Box3().setFromObject(chassis).expandByScalar(-0.001);
      });
      for (const c of built.registry.cables.filter((x) => x.mediaKey.startsWith('pwr'))) {
        for (let i = 1; i <= 200; i++) {
          const p = c.curve.getPointAt(i / 200);
          if (i / 200 > 0.02) expect(boxes.some((b) => b.containsPoint(p)), `${c.meta.name} @${i}`).toBe(false);
        }
        const a = c.curve.getPointAt(0), b = c.curve.getPointAt(0.02);
        expect(b.clone().sub(a).normalize().z).toBeLessThan(-0.99); // pig-tail leaves along -z
      }
    } finally { disposeScene(built); }
  });

  it('merges cords per rack and feed and instances the plugs', () => {
    const built = buildScene(fixture());
    try {
      const meshes = new Set(built.registry.cables.filter((c) => c.mediaKey.startsWith('pwr')).map((c) => c.mesh));
      expect(meshes.size).toBe(2);
      const plugs = built.root.getObjectByName('power-plugs-c13') as THREE.InstancedMesh;
      expect(plugs.count).toBe(6 * 2);
    } finally { disposeScene(built); }
  });
});

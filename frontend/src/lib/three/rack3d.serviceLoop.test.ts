import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import {
  applySelection,
  buildScene,
  CABLE_PROFILES,
  disposeScene,
  resolveServiceLoop,
  type BuildOptions,
  type DeviceDef,
} from './rack3d';

function dev(id: string, u: number): DeviceDef {
  return {
    id, u, h: 1, kind: 'switch', brand: 'Test', model: 'TST-1',
    accent: 0x847e75, chassis: 0x1c1c1a, ports: 2, ptype: 'qsfp28',
  };
}

describe('overhead-tray cable service loops', () => {
  it('keeps Cisco published bend/coil limits and the 50 cm no-coil rule', () => {
    expect(CABLE_PROFILES['cisco-stack-t1-50cm']).toMatchObject({
      minBendM: .041, serviceLoopAllowed: false,
    });
    expect(CABLE_PROFILES['cisco-stack-t1-1m']).toMatchObject({
      minBendM: .041, minCoilDiameterM: .132,
    });
    expect(CABLE_PROFILES['cisco-stack-t1-3m']).toMatchObject({
      minBendM: .082, minCoilDiameterM: .182,
    });
    expect(resolveServiceLoop(CABLE_PROFILES['cisco-stack-t1-50cm']!, 2)).toBeNull();
    expect(resolveServiceLoop(CABLE_PROFILES['cisco-stack-t1-1m']!, 1)!.radiusM).toBeGreaterThanOrEqual(.066);
    expect(resolveServiceLoop(CABLE_PROFILES['cisco-stack-t1-3m']!, 2)!.radiusM).toBeGreaterThanOrEqual(.091);
  });

  it('dresses verified excess stock into bend-safe visible loops and dims them with the parent cable', () => {
    const opts: BuildOptions = {
      racks: [
        { key: 'A', enclosure: 'apc', devices: [dev('a', 8)] },
        { key: 'B', enclosure: 'apc', devices: [dev('b', 8)] },
      ],
      links: [{
        a: ['a', 0], b: ['b', 0], m: 'dac', live: true,
        endpoints: [
          { vendor: 'FS', sku: 'Q28-PC05', headFamily: 'qsfp-dac' },
          { vendor: 'FS', sku: 'Q28-PC05', headFamily: 'qsfp-dac' },
        ],
        cable: { profileKey: 'fs-q28-pc05', stockLengthM: 15 },
      }],
    };
    const built = buildScene(opts);
    try {
      const cable = built.registry.cables[0]!;
      expect(cable.stockLengthM).toBe(15);
      expect(cable.excessLengthM).toBeGreaterThan(0);
      expect(cable.serviceLoops.length).toBeGreaterThan(0);
      expect(cable.serviceLoops.length).toBeLessThanOrEqual(3);
      for (const loop of cable.serviceLoops) {
        expect(loop.name).toContain('service-loop-dac');
        const box = new THREE.Box3().setFromObject(loop);
        // A dressed loop stays inside the 280 mm tray width and is visibly
        // round rather than degenerating into a knot or a straight segment.
        expect(box.max.z - box.min.z).toBeLessThanOrEqual(.14);
        expect(box.max.x - box.min.x).toBeGreaterThanOrEqual(.08);
      }
      applySelection(built.registry, 'unrelated');
      for (const loop of cable.serviceLoops) {
        expect(loop.material).toBe(loop.userData.dimMaterial);
      }
    } finally {
      disposeScene(built);
    }
  });

  it('does not invent a coil when installed stock has no meaningful slack', () => {
    const built = buildScene({
      racks: [{ key: 'A', enclosure: 'apc', devices: [dev('a', 8), dev('b', 10)] }],
      links: [{
        a: ['a', 0], b: ['b', 0], m: 'dac', live: false,
        cable: { profileKey: 'fs-q28-pc01', stockLengthM: .25 },
      }],
    });
    try {
      expect(built.registry.cables[0]!.serviceLoops).toEqual([]);
    } finally {
      disposeScene(built);
    }
  });
});

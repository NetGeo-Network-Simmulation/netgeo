import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { buildScene, disposeScene, MEDIA, type DeviceDef } from './rack3d';
import { CABLE_SPEC, bendFloorM } from './cableSpec';

const dev = (id: string, u: number, ports = 24, ptype: DeviceDef['ptype'] = 'rj45'): DeviceDef =>
  ({ id, u, h: 1, kind: 'switch', brand: 'T', model: 'T', accent: 0x847e75, chassis: 0x1c1c1a, ports, ptype });

describe('bend radius per cable type', () => {
  it('every media keeps at least its class floor (copper 4xOD, fibre 10xOD, twinax/power 5xOD)', () => {
    for (const k of Object.keys(CABLE_SPEC)) {
      const m = MEDIA[k]!;
      expect(m, k).toBeTruthy();
      expect(m.minBendM!, k).toBeGreaterThanOrEqual(bendFloorM(k)! - 1e-9);
    }
  });
  it('fibre is held to 10xOD, copper to 4xOD', () => {
    expect(bendFloorM('os2')).toBeCloseTo(0.02, 6);
    expect(bendFloorM('cat6a')).toBeCloseTo(0.0272, 6);
    expect(CABLE_SPEC.dac!.cls).toBe('twinax');
  });
});

describe('routing through the vertical manager', () => {
  it('an intra-rack run climbs inside the nearest rack-side manager channel (left or right of the rails)', () => {
    const b = buildScene({
      racks: [{ key: 'A', enclosure: 'apc', devices: [dev('lo', 3), dev('hi', 30)] }],
      links: [{ a: ['lo', 0], b: ['hi', 0], m: 'cat6a', live: true }],
    });
    try {
      b.root.updateMatrixWorld(true);
      const rack = b.registry.racks.A!;
      const chan = rack.x + rack.w / 2 - 0.037;
      const cable = b.registry.cables.find((c) => !c.mediaKey.startsWith('pwr'))!;
      const inChan: THREE.Vector3[] = [];
      for (let i = 0; i <= 200; i++) { const p = cable.curve.getPointAt(i / 200); if (Math.abs(p.x - chan) < 0.03 || Math.abs(p.x - (2 * rack.x - chan)) < 0.03) inChan.push(p); }
      const ys = inChan.map((p) => p.y);
      expect(Math.max(...ys) - Math.min(...ys)).toBeGreaterThan(0.5); // most of the 27 U climb is inside the channel
    } finally { disposeScene(b); }
  });
});

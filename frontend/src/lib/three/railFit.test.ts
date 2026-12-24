import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { beforeAll, describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { chassisFamilyForDeviceSlug, loadBrandAssets } from './bootAssets';
import { RAIL_FACE, railFit } from './railFit';
import { buildScene, disposeScene, type DeviceDef } from './rack3d';

const nodeFetch = async (url: string) => {
  const b = await readFile(path.resolve(__dirname, '../../../public', url.replace(/^\//, '')));
  return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength) as ArrayBuffer;
};
const FAMILIES = ['panduit-dp246x88tgy', 'corning-cch-01u', 'mikrotik-ccr2004-1g-12s-2xs', 'panduit-dp48688tgy'].map((s) => chassisFamilyForDeviceSlug(s)!);

describe('units on the rails', () => {
  beforeAll(() => loadBrandAssets(FAMILIES, nodeFetch));
  it.each(FAMILIES)('%s hangs with its ears flat on the rail face, whatever depth the catalog knows', (family) => {
    const def = { id: 'd', u: 20, h: 1, kind: 'switch', brand: 'T', model: 'M', accent: 1, chassis: 1, ports: 0, chassisAsset: family } as DeviceDef;
    const fit = railFit(family)!;
    expect(fit.ears).toBe(true);
    const built = buildScene({ racks: [{ key: 'A', enclosure: 'apc', devices: [def] }], links: [] });
    try {
      const rack = built.registry.racks.A!, body = built.registry.devices.d!.group.getObjectByName('chassis')!;
      const earBack = body.getWorldPosition(new THREE.Vector3()).z + fit.front - 0.003;
      expect(earBack - (rack.d / 2 - RAIL_FACE)).toBeCloseTo(0, 3);
    } finally { disposeScene(built); }
  });
});

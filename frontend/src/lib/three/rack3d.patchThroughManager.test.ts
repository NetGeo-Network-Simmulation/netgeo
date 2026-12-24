import { readFile } from 'node:fs/promises';
import { beforeAll, describe, expect, it } from 'vitest';
import { glbFile } from './testGlbPath';
import { buildScene, disposeScene, type DeviceDef, type LinkDef } from './rack3d';
import { loadRackAssets } from './rackAssets';

async function nodeFetch(url: string): Promise<ArrayBuffer> {
  const buf = await readFile(glbFile(url));
  return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
}

const dev = (id: string, u: number, kind: DeviceDef['kind'], ports: number): DeviceDef =>
  ({ id, u, h: 1, kind, brand: 'Test', model: 'TST-1', accent: 0x847e75, chassis: 0x1c1c1a, ports, ptype: 'rj45' });

describe('patch lead between a switch and the patch panel above it', () => {
  beforeAll(() => loadRackAssets(['apc'], nodeFetch));

  it('drops through the horizontal manager between them instead of looping out to the side rails', () => {
    const links: LinkDef[] = [0, 5, 11].map((p) => ({ a: ['pp', p], b: ['sw', p], m: 'cat6a', live: true }));
    const built = buildScene({
      racks: [{ key: 'A', enclosure: 'apc', devices: [{ ...dev('pp', 40, 'patch', 48), h: 2 }, dev('cm', 39, 'duct', 0), dev('sw', 38, 'switch', 24)] }],
      links,
    });
    built.root.updateMatrixWorld(true);
    try {
      const cables = built.registry.cables.filter((c) => !c.mediaKey.startsWith('pwr'));
      expect(cables).toHaveLength(3);
      for (const c of cables) {
        const pts = c.routePoints!;
        const xs = pts.map((p) => p.x), ends = [pts[0]!.x, pts[pts.length - 1]!.x];
        // the run stays between its two ports (plus a bend), never out to the vertical manager
        expect(Math.min(...xs)).toBeGreaterThan(Math.min(...ends) - 0.15);
        expect(Math.max(...xs)).toBeLessThan(Math.max(...ends) + 0.15); // the spare of a 0.5 m cord is folded inside the manager
      }
    } finally {
      disposeScene(built);
    }
  });
});

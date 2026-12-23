import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { beforeAll, describe, expect, it, vi } from 'vitest';
import { glbFile } from './testGlbPath';
import { invalidatePackAssetRegistry, loadBrandAssets } from './bootAssets';
import { devicePacksApi } from '@/api/client';
import { buildScene, disposeScene, type DeviceDef, type LinkDef } from './rack3d';
import { loadRackAssets } from './rackAssets';

async function nodeFetch(url: string): Promise<ArrayBuffer> {
  const buf = await readFile(glbFile(url));
  return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
}

const sw: DeviceDef = { id: 'sw', u: 38, h: 1, kind: 'switch', brand: 'Test', model: 'TST-1', accent: 0x847e75, chassis: 0x1c1c1a, ports: 48, ptype: 'rj45' };
const srv: DeviceDef = {
  id: 'srv', u: 4, h: 2, kind: 'server', brand: 'Dell', model: 'PowerEdge R760', accent: 0x847e75, chassis: 0x1c1c1a,
  ports: 6, portGroups: [{ type: 'rj45', count: 2 }, { type: 'sfp28', count: 2 }, { type: 'qsfp28', count: 2 }],
  chassisAsset: 'chassis-dell-r760', bodyWidthM: 0.482, bodyDepthM: 0.7725,
};

describe('server NICs on the rear I/O panel', () => {
  beforeAll(async () => {
    await loadRackAssets(['apc'], nodeFetch);
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/servers/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets(['chassis-dell-r760'], nodeFetch);
    list.mockRestore();
  });

  it('puts the R760 NICs where its model draws them and routes the lead out the back, along the side channel, to the front switch', () => {
    const links: LinkDef[] = [{ a: ['sw', 46], b: ['srv', 0], m: 'cat6a', live: true }];
    const built = buildScene({ racks: [{ key: 'A', enclosure: 'apc', devices: [sw, srv] }], links });
    built.root.updateMatrixWorld(true);
    try {
      const rack = built.registry.racks.A!;
      const dev = built.registry.devices.srv!;
      // eno1 is port_001 of the GLB: left-of-centre, low, on the rear face (z far behind the front faceplates)
      expect(dev.portRefs[0]!.x).toBeCloseTo(-0.05, 3);
      expect(dev.portRefs[0]!.z).toBeLessThan(-0.2);
      const cable = built.registry.cables.find((c) => !c.mediaKey.startsWith('pwr'))!;
      const pts = cable.routePoints!;
      const end = pts.reduce((m, p) => (p.z < m.z ? p : m));
      // the plug leaves the port rearward (not through the chassis) and stays in front of the zero-U PDUs
      expect(end.z).toBeGreaterThan(-rack.d / 2 + 0.13);
      // between the two ends the run never cuts through the server body: at server height it is outside the chassis width
      const yLo = dev.group.position.y - 0.045, yHi = dev.group.position.y + 0.045;
      const zFront = rack.d / 2 - 0.1, zBack = dev.portRefs[0]!.z + 0.01;
      for (const p of pts) {
        if (p.y > yLo && p.y < yHi && p.z < zFront && p.z > zBack) expect(Math.abs(p.x - rack.x)).toBeGreaterThan(0.24);
      }
    } finally {
      disposeScene(built);
    }
  });
});

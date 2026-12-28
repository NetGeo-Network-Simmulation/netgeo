import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import type { DeviceType as CatalogEntry } from '@/api/client';
import { resolveDeviceType } from './deviceTypes';

type PackDevice = Omit<CatalogEntry, 'name'> & { display_name: string; kind: string };
const packs = path.resolve(__dirname, '../../../../network/devices/packs');
const devices = (readdirSync(packs, { recursive: true }) as string[]).filter((file) => /devices.[^\\/]+json$/.test(file))
  .flatMap((file) => (JSON.parse(readFileSync(path.join(packs, file), 'utf-8')) as { devices: PackDevice[] }).devices);
const resolve = (d: PackDevice) => resolveDeviceType(d.kind as never, { ...d, name: d.display_name } as CatalogEntry);

describe('resolveDeviceType', () => {
  it('draws every shipped device as itself, with the ports of its pack in the order of its pack', () => {
    expect(devices.length).toBeGreaterThan(170);
    for (const d of devices) {
      const dt = resolve(d);
      expect(dt).toMatchObject({ slug: d.id, model: d.display_name, manufacturer: d.vendor });
      expect(dt.ports.map((p) => p.count), d.id).toEqual((d.ports ?? []).map((p) => p.count));
      expect(d.ports?.filter((p, i) => !dt.ports[i]!.type && !['wifi', 'mini-dp'].includes(p.type)), d.id).toEqual(d.ports && []);
    }
  });

  it('stands desktop, ceiling and pole units on a shelf, and racks the rest', () => {
    const shelved = devices.filter((d) => !resolve(d).rackMounted);
    expect(shelved.filter((d) => (d.physical?.ru ?? 0) > 1).map((d) => d.id)).toEqual([]);
    expect(shelved.map((d) => d.id)).toEqual(expect.arrayContaining(['mikrotik-hex-rb750gr3', 'forcepoint-n60l', 'moxa-edr-g9010-vpn-2mgsfp', 'baicells-neutrino430', 'ruckus-r770']));
  });

  it('knows a panel display from the pack', () => {
    expect(devices.filter((d) => resolve(d).hasLcd).map((d) => d.id)).toEqual(expect.arrayContaining(['ubiquiti-usw-pro-48', 'ubiquiti-udm-pro', 'sophos-xgs-3300']));
  });

  it('gives a node without a catalog device a plain chassis of its kind, never a product', () => {
    for (const kind of ['switch', 'router', 'olt', 'server', 'ap'] as const) {
      expect(resolveDeviceType(kind)).toMatchObject({ slug: `generic-${kind}`, manufacturer: 'NetGeo', ports: [] });
    }
    expect(resolveDeviceType('olt').model).toBe('Generic OLT');
  });
});

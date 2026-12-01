/**
 * "Approximate shape" marker (docs/design/24-DEVICE-PHYSICAL-SPEC.md slice):
 * a device that resolves to deviceTypes.ts's `generic-*` fallback (no
 * curated real SKU matched) must show a visible cue, not just an a11y-only
 * <title>/aria-label. Rendered to static markup — no DOM interaction needed,
 * so no new test-rendering dependency (react-dom/server ships with react-dom,
 * already a direct dependency).
 */
import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import type { NodeModel } from '@/api/types';
import { DeviceFaceplate, frontPortFractions, LED_FILL } from './DeviceFaceplate';
import { DEVICE_TYPES, type Led } from './deviceTypes';
import { SWITCH_CONVERSIONS } from '@/lib/three/switchConversions.fixture';

function node(id: string, nos: NodeModel['nos'], ifaceCount: number): NodeModel {
  return {
    id,
    project_id: 'p1',
    name: id,
    kind: 'switch',
    nos,
    mode: 'sim',
    x: 0,
    y: 0,
    interfaces: Array.from({ length: ifaceCount }, (_, i) => ({
      id: `${id}-if${i}`,
      node_id: id,
      name: `eth${i}`,
      type: 'sfp28',
      ip: [],
      mac: '',
      speed: 10000,
      mtu: 1500,
      peer_link_id: null,
      admin_enabled: true,
      poe_enabled: false,
    })),
    config_ref: null,
    status: 'running',
  };
}

describe('DeviceFaceplate approximate-shape marker', () => {
  it('shows the dashed marker for a generic-fallback device, not for a curated real SKU', () => {
    // 'vyos' matches no curated switch DeviceType.nos (deviceTypes.ts) and
    // 'switch' has no kind-based heuristic fallback — resolveDeviceType()
    // has to fall through to genericFor(), slug 'generic-switch'.
    const genericHtml = renderToStaticMarkup(
      <DeviceFaceplate node={node('sw-generic', 'vyos', 2)} span={1} face="front" />,
    );
    // 'routeros' matches MikroTik CRS317/CRS328 — a curated real SKU.
    const curatedHtml = renderToStaticMarkup(
      <DeviceFaceplate node={node('sw-real', 'routeros', 16)} span={1} face="front" />,
    );

    expect(genericHtml).toContain('data-testid="approximate-shape-marker"');
    expect(curatedHtml).not.toContain('data-testid="approximate-shape-marker"');
  });

  it('renders a real pack faceplate (no marker) for a node with device_type_id + pack ports (N4)', () => {
    const packNode: NodeModel = { ...node('sw-pack', 'forgeos', 4), device_type_id: 'switches:cisco-c9300-48p-access' };
    const deviceTypesById = new Map([
      [
        'switches:cisco-c9300-48p-access',
        {
          id: 'switches:cisco-c9300-48p-access',
          name: 'Cisco Catalyst 9300 48p',
          category: 'wired',
          description: '',
          builtin: true,
          vendor: 'Cisco',
          ports: [
            { pattern: 'GigabitEthernet1/0/{n}', count: 48, type: 'eth', speed_mbps: 1000, poe: true },
            { pattern: 'TenGigabitEthernet1/1/{n}', count: 4, type: 'sfp28', speed_mbps: 10000 },
          ],
          physical: { ru: 1, form_factor: '1U-fixed' },
        },
      ],
    ]);

    const packHtml = renderToStaticMarkup(
      <DeviceFaceplate node={packNode} span={1} face="front" deviceTypesById={deviceTypesById} />,
    );
    // Real pack data resolved -> no "approximate shape" marker, real model name shown.
    expect(packHtml).not.toContain('data-testid="approximate-shape-marker"');
    expect(packHtml).toContain('Cisco Catalyst 9300 48p');

    // Same node, but the caller has no /device-types lookup available (e.g.
    // still loading) -> falls back to the nos/kind heuristic, a different shape.
    const fallbackHtml = renderToStaticMarkup(
      <DeviceFaceplate node={packNode} span={1} face="front" />,
    );
    expect(fallbackHtml).not.toBe(packHtml);
  });

  it('renders pack POTS and USB connectors as distinct physical ports', () => {
    const ontNode: NodeModel = {
      ...node('ont-pack', 'forgeos', 2),
      kind: 'host',
      device_type_id: 'onu:huawei-eg8145x6-ont',
    };
    const deviceTypesById = new Map([
      ['onu:huawei-eg8145x6-ont', {
        id: 'onu:huawei-eg8145x6-ont',
        name: 'Huawei OptiXstar EG8145X6-10',
        category: 'host',
        description: '',
        builtin: true,
        vendor: 'Huawei',
        ports: [
          { pattern: 'fxs0', count: 1, type: 'voice' },
          { pattern: 'usb0', count: 1, type: 'usb' },
        ],
        physical: { ru: 0, form_factor: 'desktop', width_mm: 195, depth_mm: 125 },
      }],
    ]);

    const html = renderToStaticMarkup(
      <DeviceFaceplate node={ontNode} span={1} face="front" deviceTypesById={deviceTypesById} />,
    );

    expect(html).toContain('#8a6a2a'); // RJ-11/POTS amber outline
    expect(html).toContain('#5050a0'); // USB outline
  });
});

describe('DeviceFaceplate two-row port numbering', () => {
  it('maps Huawei interfaces top-to-bottom, then left-to-right, matching its 3D anchors', () => {
    const n = { ...node('sw-huawei', 'forgeos', 52), device_type_id: 'switches:huawei-s5735-l48t4s-a-v2' };
    const deviceTypesById = new Map([
      ['switches:huawei-s5735-l48t4s-a-v2', {
        id: 'switches:huawei-s5735-l48t4s-a-v2', name: 'Huawei S5735-L48T4S-A-V2',
        category: 'wired', description: '', builtin: true, vendor: 'Huawei',
        ports: [
          { pattern: 'GigabitEthernet1/0/{n}', count: 48, type: 'eth', speed_mbps: 1000 },
          { pattern: 'GigabitEthernet1/0/{n}', count: 4, type: 'sfp', speed_mbps: 1000 },
        ],
        physical: { ru: 1, form_factor: '1U-fixed' },
      }],
    ]);

    const points = frontPortFractions(n, 1, deviceTypesById);
    const point = (i: number) => points.get(`sw-huawei-if${i}`)!;
    const [p1, p2, p3, p49, p50, p51] = [point(0), point(1), point(2), point(48), point(49), point(50)];
    expect(p1.x).toBeCloseTo(p2.x);
    expect(p1.y).toBeLessThan(p2.y);
    expect(p3.x).toBeGreaterThan(p1.x);
    expect(p3.y).toBeCloseTo(p1.y);
    expect(p49.x).toBeCloseTo(p50.x);
    expect(p49.y).toBeLessThan(p50.y);
    expect(p51.x).toBeGreaterThan(p49.x);
  });

  it.each(SWITCH_CONVERSIONS)('maps $slug interfaces top-to-bottom, then left-to-right, matching its 3D anchors', (c) => {
    const total = c.zoneCounts.reduce((a, b) => a + b, 0);
    const id = `switches:${c.slug}`;
    const n = { ...node('sw', 'forgeos', total), device_type_id: id };
    const deviceTypesById = new Map([[id, {
      id, name: c.name, category: 'wired', description: '', builtin: true, vendor: c.vendor,
      ports: c.packPorts.map((p) => ({ pattern: 'p{n}', count: p.count, type: p.type, speed_mbps: 1000 })),
      physical: { ru: 1, form_factor: '1U-fixed' },
    }]]);
    const points = frontPortFractions(n, 1, deviceTypesById);
    const point = (i: number) => points.get(`sw-if${i}`)!;
    expect(point(0).x).toBeCloseTo(point(1).x);
    expect(point(0).y).toBeLessThan(point(1).y);
    expect(point(2).x).toBeGreaterThan(point(0).x);
    expect(point(2).y).toBeCloseTo(point(0).y);
    let last = -1;
    for (const count of c.zoneCounts) {
      if (last >= 0) expect(point(last + 1).x).toBeGreaterThan(point(last).x);
      last += count;
    }
  });

  it('keeps the C9300 faceplate row-major to match its existing 3D anchors', () => {
    const n = { ...node('sw-c9300', 'forgeos', 56), device_type_id: 'switches:cisco-c9300-48p-access' };
    const deviceTypesById = new Map([
      ['switches:cisco-c9300-48p-access', {
        id: 'switches:cisco-c9300-48p-access', name: 'Cisco Catalyst 9300 48p',
        category: 'wired', description: '', builtin: true, vendor: 'Cisco',
        ports: [{ pattern: 'GigabitEthernet1/0/{n}', count: 48, type: 'eth', speed_mbps: 1000 }],
        physical: { ru: 1, form_factor: '1U-fixed' },
      }],
    ]);

    const points = frontPortFractions(n, 1, deviceTypesById);
    const point = (i: number) => points.get(`sw-c9300-if${i}`)!;
    const [p1, p2, p25] = [point(2), point(3), point(26)];
    expect(p2.x).toBeGreaterThan(p1.x);
    expect(p2.y).toBeCloseTo(p1.y);
    expect(p25.x).toBeCloseTo(p1.x);
    expect(p25.y).toBeGreaterThan(p1.y);
  });
});

describe('Led color union — purple/yellow (batch router 2026-09-06)', () => {
  it('LED_FILL maps every Led color, including purple and yellow, to a distinct real hex value', () => {
    const colors: Led['color'][] = ['green', 'amber', 'blue', 'red', 'white', 'purple', 'yellow'];
    const fills = colors.map((c) => LED_FILL[c]);
    for (const fill of fills) {
      expect(fill).toMatch(/^#[0-9A-Fa-f]{6}$/);
    }
    expect(new Set(fills).size).toBe(colors.length); // no two colors share a hex
  });

  it('the corrected wireless-AP entries use their real vendor colors, not a bent fallback', () => {
    const grandstream = DEVICE_TYPES.find((d) => d.slug === 'grandstream-gwn7660');
    const hikvision = DEVICE_TYPES.find((d) => d.slug === 'hikvision-ds-3wap622e-si');
    expect(grandstream?.front.leds.map((l) => l.color)).toEqual(['purple', 'blue', 'yellow']);
    expect(hikvision?.front.leds.map((l) => l.color)).toEqual(['yellow']);
  });
});

describe('Juniper QFX5120-48Y chassis LEDs (docs/design/24-DEVICE-PHYSICAL-SPEC.md §10)', () => {
  it('renders the 4 chassis LEDs (ALM/SYS/MST/ID) on the rear face, not the front', () => {
    const n = node('sw-qfx5120', 'junos', 0); // no interfaces: an 8-port node is not a QFX5120-48Y (RC22 F-09 seed match)
    const frontHtml = renderToStaticMarkup(<DeviceFaceplate node={n} span={1} face="front" />);
    const rearHtml = renderToStaticMarkup(<DeviceFaceplate node={n} span={1} face="back" />);

    for (const label of ['ALM', 'SYS', 'MST', 'ID']) {
      expect(frontHtml).not.toContain(`>${label}<`);
      expect(rearHtml).toContain(`>${label}<`);
    }
  });
});

describe('Askey RTF6105VW official face inventory', () => {
  it('keeps status icons on the front and all physical service ports on the rear', () => {
    const askey = DEVICE_TYPES.find((d) => d.slug === 'askey-rtf6105vw');
    expect(askey?.front.portZones).toEqual([]);
    expect(askey?.front.leds.map((led) => led.label)).toEqual(['TEL', '2.4G', '5G', 'WiFi']);
    const rearPorts = askey?.rear.blocks
      .filter((block) => block.type === 'port-zone')
      .flatMap((block) => block.portZone?.ports ?? []);
    expect(rearPorts).toEqual([
      { type: 'pon', count: 1, label: '10G EPON / XGS-PON' },
      { type: 'rj45', count: 4, label: '1GbE LAN' },
      { type: 'rj45', count: 1, label: '2.5GbE LAN' },
      { type: 'fxs', count: 1, label: 'TEL' },
    ]);
  });
});

import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { iconStrokes, NETWORK_ICON_KINDS, NetworkDeviceIcon, networkIconKind, vendorBadge } from './NetworkDeviceIcon';

describe('network icon map', () => {
  it.each([
    ['switch', 'Campus L3 core', 'switch-l3'],
    ['switch', 'Access 48P', 'switch-l2'],
    ['cpe', 'Fiber ONU', 'onu'],
    ['cpe', 'Outdoor subscriber radio', 'ptp-radio'],
    ['ap', 'Office access point', 'ap'],
    ['host', 'Field laptop', 'laptop'],
    ['host', 'ONU1', 'onu'],
    ['host', 'Front desk PC', 'desktop'],
    ['host', 'Operator desktop', 'desktop'],
    ['switch', 'UPS5000-E-120k-FM', 'power'],
  ] as const)('maps %s / %s to %s', (kind, name, expected) => {
    expect(networkIconKind({ kind, name, device_type_id: null })).toBe(expected);
  });

  it('uses short vendor text, never a logo asset', () => {
    expect(vendorBadge({ name: 'Example router', device_type_id: 'juniper:mx204' })).toBe('Juniper');
    for (const [id, want] of [['ROUTERS:ccr2116', 'Router'], ['switches:crs326', 'Switch'], ['Firewalls:pa-3410', 'Firewall'], ['POWER:ups1', 'Power'], ['ruckus:r750', 'Ruckus']]) expect(vendorBadge({ name: 'x', device_type_id: id })).toBe(want);
    for (const [id, want] of [['wireless-ap:ubiquiti-u7-pro', 'Access point'], ['cell-site:baicells', 'Cell site'], ['olt:huawei-ma5800', 'OLT'], ['onu:zte-f6600p', 'ONU'], ['optical-transport:ciena', 'Optical transport']]) expect(vendorBadge({ name: 'x', device_type_id: id })).toBe(want);
    expect(vendorBadge({ name: 'Switch 1', device_type_id: null })).toBe('');
  });
});

describe('solid icons', () => {
  it.each(NETWORK_ICON_KINDS)('renders %s as a 2.5D neutral-face drawing with fg outline, token colours only', (kind) => {
    const html = renderToStaticMarkup(<NetworkDeviceIcon kind={kind} />);
    expect(html).toContain('stroke="currentColor"');
    expect(html).toMatch(/fill=\"var\(--ng-icon-(top|front)/);
    expect(html).not.toMatch(/fill="#|stroke="#/);
    expect(html).not.toContain('data-selected');
    expect((html.match(/<(path|rect|ellipse|circle)/g) ?? []).length).toBeGreaterThanOrEqual(1);
    expect(html).toMatchSnapshot();
  });
  it('weights the pencil line per rendered size, hatching only where it reads, highlight from a token', () => {
    const px = (size: number) => iconStrokes(size).outline / iconStrokes(size).u;
    expect(px(24)).toBeCloseTo(1.62, 2);
    expect(px(60)).toBeCloseTo(2.25, 2);
    expect(px(60) / 60).toBeLessThan(px(24) / 24); // lighter relative to the drawing when big
    const big = renderToStaticMarkup(<NetworkDeviceIcon kind="switch-l2" size={60} />);
    const small = renderToStaticMarkup(<NetworkDeviceIcon kind="switch-l2" size={24} />);
    expect(big).toContain('data-hatch');
    expect(small).not.toContain('data-hatch');
    expect(big).toContain('stroke="var(--ng-icon-hi');
    expect(renderToStaticMarkup(<NetworkDeviceIcon kind="router" size={60} />)).toContain('data-hi');
  });
  it('switches to the accent outline when selected', () => {
    expect(renderToStaticMarkup(<NetworkDeviceIcon kind="router" selected />)).toContain('stroke="var(--ng-primary');
  });
});

describe('RC8 N01: unknown icon keys never crash', () => {
  const keys = new Set<string>(['hu', 'ont', 'cell-site', 'olt-chassis', 'storage-array', 'docker', '']);
  const walk = (dir: string) => {
    for (const e of readdirSync(dir, { withFileTypes: true })) {
      const p = join(dir, e.name);
      if (e.isDirectory()) walk(p);
      else if (e.name.endsWith('.json')) for (const m of readFileSync(p, 'utf8').matchAll(/"icon"\s*:\s*(?:\{\s*"name"\s*:\s*)?"([^"]*)"/g)) keys.add(m[1]!);
    }
  };
  walk(join(__dirname, '../../../../network/devices'));
  it.each([...keys])('renders pack icon key %j', (key) => {
    const kind = networkIconKind({ kind: key as never, name: 'x', device_type_id: null });
    expect(NETWORK_ICON_KINDS).toContain(kind);
    expect(() => renderToStaticMarkup(<NetworkDeviceIcon kind={kind} />)).not.toThrow();
  });
});

describe('RC8 N14: Map tower', () => {
  it('uses the tower icon and caption when intent.map_role is tower', () => {
    const n = { kind: 'ap' as const, name: 'TWR-1', device_type_id: null, intent: { map_role: 'tower' } };
    expect(networkIconKind(n)).toBe('tower');
    expect(vendorBadge(n)).toBe('Tower');
  });
});

describe('power icon (RC9 R12)', () => {
  it('maps power-pack ids to the power glyph whatever the wire kind', () => {
    for (const id of ['power:huawei-ups5000-e-120k-fm', 'power:apc-apdu9941', 'passive:rittal-pdu-7955-255']) expect(networkIconKind({ kind: 'switch', name: 'x', device_type_id: id })).toBe('power');
    expect(networkIconKind({ kind: 'switch', name: 'Access 48P', device_type_id: 'switches:crs326' })).toBe('switch-l2');
  });
});

import { describe, expect, it } from 'vitest';
import { R1_PORT_ANCHORS } from './r1Anchors';

describe('R1 and R3 fidelity port anchors', () => {
  it('matches each device-pack logical port count', () => {
    expect(Object.fromEntries(Object.entries(R1_PORT_ANCHORS).map(([family, anchors]) => [family, anchors.length])))
      .toEqual({
        'chassis-cisco-c8235-e-g2': 4,
        'chassis-cisco-c9500-32c': 32,
        'chassis-juniper-mx204': 12,
        'chassis-juniper-qfx5120-48y': 56,
        'chassis-mikrotik-ccr2004': 15,
        'chassis-mikrotik-crs326-24s-2q': 26,
        'chassis-fortinet-fg120g': 28,
        'chassis-paloalto-pa3410': 26,
        'chassis-paloalto-pa5550': 36,
        'chassis-ubiquiti-udm-pro': 11,
        'chassis-ubiquiti-usw-pro-48': 52,
        'chassis-aruba-2930f': 52,
        'chassis-moxa-edr-g9010': 10,
        'chassis-moxa-mds-g4028-l3-4xgs': 28,
        'chassis-fs-s5860-48sc': 57,
        'chassis-alliedtelesis-x230-28gp': 28,
        'chassis-h3c-s6530x-48y8c': 56,
        'chassis-ruckus-icx7850-32q': 32,
        'chassis-ruckus-icx8200-48p': 53,
        'chassis-zyxel-xgs4600-52f': 53,
        'chassis-dlink-dgs-3630-52pc': 52,
        'chassis-netgear-m4300-52g-poe-plus': 53,
        'chassis-tplink-omada-sg3428x': 28,
        'chassis-tplink-omada-er8411': 11,
        'chassis-checkpoint-quantum-spark-1800': 21,
        'chassis-sophos-xgs-3300': 12,
        'chassis-sonicwall-nsa2800': 19,
        'chassis-watchguard-m395': 16,
        'chassis-watchguard-m695': 22,
        'chassis-barracuda-cloudgen-f400c': 14,
        'chassis-hillstone-sg-6000-a2600-in': 8,
        'chassis-stormshield-sn2200': 2,
        'chassis-netgate-8200-max': 8,
      });
  });

  it('keeps every clickable area unique and non-zero', () => {
    for (const anchors of Object.values(R1_PORT_ANCHORS)) {
      expect(new Set(anchors.map(([x, y]) => `${x}:${y}`)).size).toBe(anchors.length);
      for (const [, , width, height] of anchors) {
        expect(width).toBeGreaterThan(0);
        expect(height).toBeGreaterThan(0);
      }
    }
  });
});

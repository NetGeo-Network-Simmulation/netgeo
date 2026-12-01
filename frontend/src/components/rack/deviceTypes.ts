/**
 * deviceTypes — parametric 2D SVG faceplate data for common rack devices.
 *
 * Data source: NetBox devicetype-library (CC0). Specs are faithful to real
 * hardware port counts/types per model; chassis hex values from vendor marketing
 * materials + measured screenshots.
 *
 * N4 (NG-DL-02 step 1+2 done): a node created from the device library carries
 * `device_type_id`, and `/api/device-types` now passes that entry's `ports`/
 * `physical`/`vendor` through from the pack JSON. `resolveDeviceType()` uses
 * that real data when present — DEVICE_TYPES below stays as the fallback
 * heuristic + style layer (brand colors) for nodes that don't have it. Step 3
 * (per-model 3D art) is still future work.
 */

import type { Nos, NodeKind, Interface } from '@/api/types';
import type { DeviceType as CatalogEntry } from '@/api/client';

// ─── Port / Zone types ────────────────────────────────────────────────────────

export type PortType =
  | 'rj45'
  | 'sfp'
  | 'sfp+'
  | 'sfp28'
  | 'qsfp28'
  | 'pon'
  | 'console-rj45'
  | 'console-usb'
  | 'mgmt-rj45'
  | 'usb'
  | 'drive-sff'
  | 'drive-lff'
  | 'lc'
  | 'c13'
  | 'c20'
  // RJ-11/RJ-14 (6P) analog voice/FXS jack — physically a 6-position modular
  // connector, NOT an 8-position RJ45 (research/3d-device-specs-onu.md
  // §gap-1, keputusan Surya 2026-09-06): must render + map distinctly, never
  // collapse into 'rj45'.
  | 'fxs';

export interface PortSpec {
  type: PortType;
  count: number;
  label?: string; // e.g. 'WAN', 'DMZ' — rendered as tiny text above the port
  poe?: boolean;
}

export interface PortZone {
  ports: PortSpec[];
  rows: 1 | 2;
  align: 'left' | 'right' | 'fill';
  widthFraction?: number; // 0–1; overrides auto-sizing when set
  order?: 'row-major' | 'column-major'; // interface ordinal walk; defaults to row-major
}

export interface RearBlock {
  type: 'psu-slot' | 'fan-tray' | 'ground-lug' | 'vent-grille' | 'iec-inlet' | 'port-zone' | 'led-group';
  count?: number; // iec-inlet: number of inlets rendered (default 1)
  portZone?: PortZone; // only when type === 'port-zone'
  leds?: Led[]; // only when type === 'led-group'
}

export interface Led {
  label: string;
  color: 'green' | 'amber' | 'blue' | 'red' | 'white' | 'purple' | 'yellow';
  position: 'left' | 'right' | 'above';
}

export interface DeviceType {
  slug: string;
  manufacturer: string;
  model: string;
  nos?: Nos;
  uHeight: number;
  /** False for verified desktop/wall units displayed on a shelf. */
  rackMounted?: boolean;
  isFullDepth?: boolean;
  /** Real chassis body width/depth in mm, ONLY for models with V or V(2nd)
   *  status in docs/design/24-DEVICE-PHYSICAL-SPEC.md §8.1. Omit when the
   *  doc's status is UNVERIFIED/low-confidence (e.g. arista-7050cx3-32s'
   *  width) — the 3D builder then falls back to the generic default body
   *  size rather than drawing a guessed number as real. */
  chassisMm?: { widthMm: number; depthMm: number };
  front: {
    portZones: PortZone[];
    leds: Led[];
    hasLcd?: boolean;
    lcdPos?: 'left' | 'center';
    isServerBezel?: boolean;
  };
  rear: {
    blocks: RearBlock[];
  };
  brand: {
    accent: string;   // accent stripe / SFP cage tint
    chassis: string;  // body fill colour
    label: string;    // brand name
    badge: 'stripe' | 'corner';
  };
}

// ─── Seed device library ──────────────────────────────────────────────────────

export const DEVICE_TYPES: DeviceType[] = [
  {
    slug: 'mikrotik-rb5009ug-s-in',
    manufacturer: 'MikroTik',
    model: 'RB5009UG+S+IN',
    // Select by exact pack id. Anonymous RouterOS nodes retain the existing
    // rack switch fallback instead of pretending to be this small router.
    nos: undefined,
    uHeight: 1, rackMounted: true,
    // Verified device body only; K-79 is a separate 482.6 mm visual accessory.
    chassisMm: { widthMm: 220, depthMm: 125 },
    front: {
      // USB-A and DC are visual service/power sockets, not cableable network
      // interfaces. Network order follows the official front image; exact
      // pitch is proportional because MikroTik publishes no face drawing.
      portZones: [
        { ports: [{ type: 'sfp+', count: 1 }], rows: 1, align: 'left' },
        { ports: [{ type: 'rj45', count: 1, label: '2.5G' }], rows: 1, align: 'left' },
        { ports: [{ type: 'rj45', count: 7 }], rows: 1, align: 'left' },
      ],
      leds: [{ label: 'PWR', color: 'green', position: 'left' }],
    },
    rear: { blocks: [] },
    brand: { accent: '#E4002B', chassis: '#101113', label: 'MikroTik', badge: 'stripe' },
  },
  // MikroTik CCR2004-1G-12S+2XS
  {
    slug: 'mikrotik-ccr2004-1g-12s-2xs',
    manufacturer: 'MikroTik',
    model: 'CCR2004-1G-12S+2XS',
    // Exact pack id selects this entry; keep it out of the no-device_type_id
    // RouterOS heuristic so existing anonymous nodes retain CRS317 fallback.
    nos: undefined,
    uHeight: 1,
    // V: official product page + brochure both state 443 x 224 x 44 mm.
    chassisMm: { widthMm: 443, depthMm: 224 },
    front: {
      // Port count/order follows the official product image and brochure.
      // Exact offsets are visual proportions, not vendor dimension claims.
      portZones: [
        {
          ports: [
            { type: 'console-rj45', count: 1 },
            { type: 'mgmt-rj45', count: 1 },
          ],
          rows: 1,
          align: 'left',
          widthFraction: 0.12,
        },
        {
          ports: [{ type: 'sfp+', count: 12 }],
          rows: 1,
          align: 'fill',
        },
        {
          ports: [{ type: 'sfp28', count: 2 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.14,
        },
      ],
      leds: [{ label: 'PWR', color: 'green', position: 'left' }],
    },
    rear: {
      // V: two AC inputs and two cooling fans; the official brochure's rear
      // image shows the dual-inlet/fan field without publishing offsets.
      blocks: [
        { type: 'iec-inlet', count: 2 },
        { type: 'fan-tray', count: 2 },
      ],
    },
    brand: { accent: '#E4002B', chassis: '#EFEDE6', label: 'MikroTik', badge: 'stripe' },
  },

  // MikroTik CCR2116-12G-4S+
  {
    slug: 'mikrotik-ccr2116-12g-4splus',
    manufacturer: 'MikroTik',
    model: 'CCR2116-12G-4S+',
    nos: undefined,
    uHeight: 1,
    // Numeric triple is V; W/D/H mapping is an official-image observation,
    // explicitly not V because MikroTik does not label the axes.
    chassisMm: { widthMm: 443, depthMm: 199 },
    front: {
      // Official imagery shows the SFP+ field left of the Ethernet field.
      // Exact pitch/offsets and service-socket placement are proportional.
      portZones: [
        { ports: [{ type: 'sfp+', count: 4 }], rows: 1, align: 'left', widthFraction: 0.15 },
        { ports: [{ type: 'rj45', count: 12 }], rows: 2, align: 'fill' },
        {
          ports: [
            { type: 'mgmt-rj45', count: 1 },
            { type: 'console-rj45', count: 1 },
          ],
          rows: 1,
          align: 'right',
          widthFraction: 0.10,
        },
      ],
      // Names are V; order, position and colors remain UNVERIFIED.
      leds: [
        { label: 'PWR1', color: 'green', position: 'right' },
        { label: 'PWR2', color: 'green', position: 'right' },
        { label: 'FAULT', color: 'amber', position: 'right' },
        { label: 'USER', color: 'green', position: 'right' },
      ],
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 2 },
        { type: 'fan-tray', count: 4 },
      ],
    },
    brand: { accent: '#E4002B', chassis: '#EFEDE6', label: 'MikroTik', badge: 'stripe' },
  },

  // ── MikroTik CRS317-1G-16S+RM ──────────────────────────────────────────────
  // MikroTik hEX RB750Gr3
  {
    slug: 'mikrotik-hex-rb750gr3',
    manufacturer: 'MikroTik',
    model: 'hEX RB750Gr3',
    nos: undefined,
    // One shelf slot in NetGeo, not a vendor RU claim. Never add rack ears.
    uHeight: 1,
    rackMounted: false,
    // Numeric triple is V; W/D/H mapping is an official-image observation,
    // explicitly not V because MikroTik does not label the axes.
    chassisMm: { widthMm: 113, depthMm: 89 },
    front: {
      // Official imagery shows five cable-facing RJ45 ports. Exact pitch and
      // offsets are proportional; USB and DC are non-network visual sockets.
      portZones: [
        { ports: [{ type: 'rj45', count: 5 }], rows: 1, align: 'fill' },
      ],
      // Labels, placement and colors are visual observations, not V facts.
      leds: [
        { label: 'PWR', color: 'green', position: 'above' },
        { label: 'USR', color: 'green', position: 'above' },
        ...Array.from({ length: 5 }, (_, index) => ({
          label: String(index + 1), color: 'green' as const, position: 'above' as const,
        })),
      ],
    },
    rear: { blocks: [] },
    brand: { accent: '#73766F', chassis: '#E4E5E0', label: 'MikroTik', badge: 'stripe' },
  },

  // Forcepoint N60L desktop NGFW + LTE
  {
    slug: 'forcepoint-n60l',
    manufacturer: 'Forcepoint',
    model: 'N60L',
    uHeight: 1, // shelf placement in NetGeo; the vendor makes no RU claim.
    rackMounted: false,
    chassisMm: { widthMm: 225, depthMm: 150 },
    front: {
      // Rev D verifies one front USB; SIM and indicators remain GLB-only cues.
      // Network and console sockets are on the rear, so their logical anchors
      // are mapped to the authored rear-facing panel in rack3d.
      portZones: [
        { ports: [{ type: 'rj45', count: 4 }], rows: 2, align: 'left' },
        { ports: [{ type: 'console-rj45', count: 1 }], rows: 1, align: 'right' },
      ],
      leds: [
        { label: 'STATUS', color: 'green', position: 'right' },
        { label: 'MGMT', color: 'green', position: 'right' },
        { label: 'HA', color: 'green', position: 'right' },
        { label: 'LTE', color: 'amber', position: 'right' },
        { label: 'PWR', color: 'green', position: 'right' },
        { label: 'SSD', color: 'green', position: 'right' },
      ],
    },
    rear: { blocks: [] },
    brand: { accent: '#69747A', chassis: '#3B3D40', label: 'Forcepoint', badge: 'stripe' },
  },

  // Supermicro SuperServer SYS-112C-TN
  {
    slug: 'supermicro-sys-112c-tn',
    manufacturer: 'Supermicro',
    model: 'SYS-112C-TN',
    uHeight: 1,
    chassisMm: { widthMm: 437, depthMm: 747 },
    isFullDepth: true,
    front: {
      portZones: [
        { ports: [{ type: 'drive-sff', count: 12 }], rows: 1, align: 'fill' },
        { ports: [{ type: 'usb', count: 3 }], rows: 1, align: 'right', widthFraction: 0.08 },
      ],
      leds: [
        { label: 'INFO', color: 'blue', position: 'right' },
        { label: 'NIC', color: 'green', position: 'right' },
        { label: 'HDD', color: 'blue', position: 'right' },
        { label: 'PWR', color: 'green', position: 'right' },
      ],
      isServerBezel: true,
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 2 },
        { type: 'port-zone', portZone: { ports: [{ type: 'mgmt-rj45', count: 1 }], rows: 1, align: 'left' } },
      ],
    },
    brand: { accent: '#2F5E9E', chassis: '#777A7C', label: 'Supermicro', badge: 'corner' },
  },

  // Gigabyte R264-S30-AAV1
  {
    slug: 'gigabyte-r264-s30-aav1',
    manufacturer: 'Gigabyte',
    model: 'R264-S30-AAV1',
    uHeight: 2,
    chassisMm: { widthMm: 438, depthMm: 710 },
    isFullDepth: true,
    front: {
      portZones: [
        { ports: [{ type: 'drive-lff', count: 12 }], rows: 2, align: 'fill', order: 'column-major' },
        { ports: [{ type: 'usb', count: 2 }], rows: 2, align: 'right', widthFraction: 0.06 },
      ],
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'ID', color: 'blue', position: 'left' },
        { label: 'HDD', color: 'green', position: 'left' },
        { label: 'SYS', color: 'amber', position: 'left' },
        { label: 'LAN1', color: 'green', position: 'left' },
        { label: 'LAN2', color: 'green', position: 'left' },
      ],
      isServerBezel: true,
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 2 },
        { type: 'port-zone', portZone: { ports: [{ type: 'mgmt-rj45', count: 1 }, { type: 'rj45', count: 1 }], rows: 1, align: 'left' } },
      ],
    },
    brand: { accent: '#2C8C9E', chassis: '#707476', label: 'Gigabyte', badge: 'corner' },
  },

  // Batch 5 transport, fixed-wireless and security chassis.
  {
    slug: 'ceragon-ip-50gp', manufacturer: 'Ceragon', model: 'IP-50GP', uHeight: 1,
    front: {
      portZones: [
        { ports: [{ type: 'sfp+', count: 6 }], rows: 1, align: 'fill' },
        { ports: [{ type: 'sfp28', count: 2 }, { type: 'sfp+', count: 4, label: 'RADIO' }], rows: 1, align: 'right', widthFraction: 0.36 },
      ],
      leds: [{ label: 'PWR', color: 'green', position: 'left' }],
    },
    rear: { blocks: [{ type: 'psu-slot', count: 2 }] },
    brand: { accent: '#E67E22', chassis: '#4B4F52', label: 'Ceragon', badge: 'stripe' },
  },
  {
    slug: 'radwin-jet-duo-5ghz', manufacturer: 'RADWIN', model: 'JET DUO 5 GHz', uHeight: 1, rackMounted: false,
    front: { portZones: [{ ports: [{ type: 'rj45', count: 1 }, { type: 'sfp', count: 1 }], rows: 1, align: 'right' }], leds: [{ label: 'PWR', color: 'green', position: 'left' }] },
    rear: { blocks: [{ type: 'ground-lug' }] },
    brand: { accent: '#F28C28', chassis: '#B9BBB8', label: 'RADWIN', badge: 'corner' },
  },
  {
    slug: 'tarana-g2-base-node', manufacturer: 'Tarana', model: 'G2 Base Node', uHeight: 1, rackMounted: false,
    chassisMm: { widthMm: 621.9, depthMm: 153.3 },
    front: { portZones: [{ ports: [{ type: 'sfp+', count: 2 }, { type: 'rj45', count: 2 }], rows: 1, align: 'right' }], leds: [{ label: 'STATUS', color: 'green', position: 'left' }] },
    rear: { blocks: [{ type: 'ground-lug' }, { type: 'fan-tray', count: 1 }] },
    brand: { accent: '#F15A29', chassis: '#B8BAB7', label: 'Tarana', badge: 'stripe' },
  },
  {
    slug: 'mimosa-b6x-backhaul', manufacturer: 'Mimosa', model: 'B6x', uHeight: 1, rackMounted: false,
    chassisMm: { widthMm: 167, depthMm: 89 },
    front: { portZones: [{ ports: [{ type: 'sfp+', count: 2 }, { type: 'rj45', count: 1 }], rows: 1, align: 'right' }], leds: [{ label: 'PWR', color: 'green', position: 'left' }] },
    rear: { blocks: [{ type: 'ground-lug' }] },
    brand: { accent: '#43A047', chassis: '#C8C8C5', label: 'Mimosa', badge: 'corner' },
  },
  {
    slug: 'sangfor-athena-nsf-7500a-i', manufacturer: 'Sangfor', model: 'Athena NSF-7500A-I', uHeight: 2,
    chassisMm: { widthMm: 440, depthMm: 600 }, isFullDepth: true,
    front: {
      portZones: [
        { ports: [{ type: 'rj45', count: 8 }, { type: 'sfp', count: 8 }], rows: 2, align: 'fill', order: 'column-major' },
        { ports: [{ type: 'sfp+', count: 8 }], rows: 1, align: 'right', widthFraction: 0.30 },
      ],
      leds: [{ label: 'STATUS', color: 'green', position: 'left' }],
    },
    rear: { blocks: [{ type: 'psu-slot', count: 2 }] },
    brand: { accent: '#D9272E', chassis: '#25282A', label: 'Sangfor', badge: 'stripe' },
  },

  // Batch 6: ZTE C620 replaces the end-of-sale C320 (ZTE notice names it the substitute).
  {
    slug: 'zte-zxa10-c620', manufacturer: 'ZTE', model: 'ZXA10 C620', uHeight: 2,
    // V: zte.com.cn lists 88.1 x 482.6 x 283.5 mm H x W x D.
    chassisMm: { widthMm: 482.6, depthMm: 283.5 },
    front: {
      // V: 2 service slots x 16 PON ports, 4 x 10GE/GE uplink per switch/control
      // card (2 cards, V(2nd)); slot order and positions are UNVERIFIED.
      portZones: [
        { ports: [{ type: 'pon', count: 32 }], rows: 2, align: 'left', widthFraction: 0.47 },
        { ports: [{ type: 'sfp+', count: 8, label: 'UPLINK' }], rows: 2, align: 'right', widthFraction: 0.22 },
      ],
      leds: [{ label: 'PWR', color: 'green', position: 'left' }],
    },
    rear: { blocks: [{ type: 'psu-slot', count: 2 }] },
    brand: { accent: '#0072CE', chassis: '#2A2D30', label: 'ZTE', badge: 'stripe' },
  },

  // Moxa MDS-G4028-L3-4XGS-T — optional rack kit; 115 mm chassis requires 3U clearance.
  {
    slug: 'moxa-mds-g4028-l3-4xgs',
    manufacturer: 'Moxa',
    model: 'MDS-G4028-L3-4XGS-T',
    uHeight: 3,
    chassisMm: { widthMm: 296, depthMm: 163.25 },
    front: {
      portZones: [
        { ports: [{ type: 'rj45', count: 24 }], rows: 2, align: 'fill' },
        { ports: [{ type: 'sfp+', count: 4 }], rows: 2, align: 'right', widthFraction: 0.10 },
      ],
      leds: [{ label: 'STATE', color: 'green', position: 'right' }],
    },
    rear: { blocks: [{ type: 'psu-slot', count: 2 }] },
    brand: { accent: '#D05A28', chassis: '#31363A', label: 'Moxa', badge: 'stripe' },
  },

  // H3C S6530X-48Y8C campus aggregation.
  {
    slug: 'h3c-s6530x-48y8c',
    manufacturer: 'H3C',
    model: 'S6530X-48Y8C',
    uHeight: 1,
    chassisMm: { widthMm: 440, depthMm: 400 },
    isFullDepth: true,
    front: {
      portZones: [
        { ports: [{ type: 'sfp28', count: 48 }], rows: 2, align: 'fill', order: 'column-major' },
        { ports: [{ type: 'qsfp28', count: 8 }], rows: 2, align: 'right', widthFraction: 0.18, order: 'column-major' },
      ],
      leds: [{ label: 'SYS', color: 'green', position: 'right' }],
    },
    rear: {
      blocks: [
        { type: 'port-zone', portZone: { ports: [{ type: 'mgmt-rj45', count: 1 }], rows: 1, align: 'left' } },
        { type: 'fan-tray', count: 5 },
        { type: 'psu-slot', count: 2 },
      ],
    },
    brand: { accent: '#E1262F', chassis: '#5E6265', label: 'H3C', badge: 'corner' },
  },

  // Pack batch 7: current R1 devices with primary-source envelopes/inventory.
  {
    slug: 'netberg-aurora-830', manufacturer: 'Netberg', model: 'Aurora 830', uHeight: 1,
    chassisMm: { widthMm: 440, depthMm: 650 }, isFullDepth: true,
    front: {
      portZones: [
        { ports: [{ type: 'qsfp28', count: 32, label: '400G QSFP-DD' }], rows: 2, align: 'fill', order: 'column-major' },
        { ports: [{ type: 'sfp+', count: 4, label: 'TD4 / CPU' }], rows: 2, align: 'right', widthFraction: 0.12 },
        { ports: [{ type: 'mgmt-rj45', count: 2 }], rows: 1, align: 'right', widthFraction: 0.08 },
      ],
      leds: [{ label: 'SYSTEM', color: 'green', position: 'left' }],
    },
    rear: { blocks: [{ type: 'psu-slot', count: 2 }, { type: 'fan-tray', count: 6 }] },
    brand: { accent: '#3AA0FF', chassis: '#202225', label: 'Netberg', badge: 'stripe' },
  },
  {
    slug: 'ruckus-icx7850-32q', manufacturer: 'RUCKUS', model: 'ICX 7850-32Q', uHeight: 1,
    chassisMm: { widthMm: 440, depthMm: 444.5 }, isFullDepth: true,
    front: {
      portZones: [{ ports: [{ type: 'qsfp28', count: 32 }], rows: 2, align: 'fill', order: 'column-major' }],
      leds: [{ label: 'SYSTEM', color: 'green', position: 'left' }],
    },
    rear: { blocks: [{ type: 'psu-slot', count: 2 }, { type: 'fan-tray', count: 6 }] },
    brand: { accent: '#8DC63F', chassis: '#1D1D1D', label: 'RUCKUS', badge: 'stripe' },
  },
  {
    slug: 'draytek-vigorswitch-q2200x', manufacturer: 'DrayTek', model: 'VigorSwitch Q2200x', uHeight: 1,
    chassisMm: { widthMm: 440, depthMm: 205 },
    front: {
      portZones: [
        { ports: [{ type: 'rj45', count: 16, label: '2.5GbE' }], rows: 2, align: 'fill' },
        { ports: [{ type: 'sfp+', count: 4, label: '10G' }], rows: 2, align: 'right', widthFraction: 0.13 },
        { ports: [{ type: 'console-rj45', count: 1 }], rows: 1, align: 'left', widthFraction: 0.06 },
      ],
      leds: [{ label: 'SYS', color: 'green', position: 'left' }],
    },
    rear: { blocks: [{ type: 'iec-inlet' }] },
    brand: { accent: '#D0021B', chassis: '#E8E8E8', label: 'DrayTek', badge: 'stripe' },
  },
  {
    slug: 'watchguard-firebox-m695', manufacturer: 'WatchGuard', model: 'Firebox M695', uHeight: 1,
    chassisMm: { widthMm: 310, depthMm: 440 },
    front: {
      portZones: [
        { ports: [{ type: 'rj45', count: 12, label: '2.5GbE' }, { type: 'rj45', count: 2, label: '10GbE' }], rows: 2, align: 'fill' },
        { ports: [{ type: 'sfp', count: 4, label: '1G' }, { type: 'sfp+', count: 4, label: '10G' }], rows: 2, align: 'right', widthFraction: 0.28 },
        { ports: [{ type: 'console-rj45', count: 1 }, { type: 'usb', count: 2 }], rows: 1, align: 'left', widthFraction: 0.10 },
      ],
      leds: [{ label: 'PWR', color: 'green', position: 'left' }, { label: 'ARM', color: 'green', position: 'left' }],
    },
    rear: { blocks: [{ type: 'iec-inlet', count: 2 }, { type: 'fan-tray', count: 1 }] },
    brand: { accent: '#CC0000', chassis: '#8B0000', label: 'WatchGuard', badge: 'stripe' },
  },
  {
    slug: 'ruckus-r770', manufacturer: 'RUCKUS', model: 'R770', uHeight: 1, rackMounted: false,
    chassisMm: { widthMm: 233, depthMm: 233 },
    front: {
      portZones: [{ ports: [{ type: 'rj45', count: 1, label: '10GbE PoE', poe: true }, { type: 'rj45', count: 1, label: '1GbE' }], rows: 1, align: 'fill' }],
      leds: [{ label: 'STATUS', color: 'green', position: 'left' }],
    },
    rear: { blocks: [{ type: 'psu-slot', count: 1 }] },
    brand: { accent: '#8DC63F', chassis: '#D1D3CF', label: 'RUCKUS', badge: 'corner' },
  },
  {
    slug: 'moxa-edr-g9010-vpn-2mgsfp', manufacturer: 'Moxa', model: 'EDR-G9010-VPN-2MGSFP', uHeight: 1, rackMounted: false,
    chassisMm: { widthMm: 58, depthMm: 105 },
    front: {
      portZones: [
        { ports: [{ type: 'rj45', count: 8 }], rows: 2, align: 'fill' },
        { ports: [{ type: 'sfp', count: 2, label: '1/2.5G' }], rows: 2, align: 'right', widthFraction: 0.35 },
      ],
      leds: [{ label: 'PWR', color: 'green', position: 'left' }],
    },
    rear: { blocks: [{ type: 'ground-lug' }] },
    brand: { accent: '#D05A28', chassis: '#31363A', label: 'Moxa', badge: 'stripe' },
  },
  {
    slug: 'ericsson-router-6671', manufacturer: 'Ericsson', model: 'Router 6671', uHeight: 1,
    chassisMm: { widthMm: 444, depthMm: 250 },
    front: {
      portZones: [
        { ports: [{ type: 'sfp28', count: 12, label: '1/10/25GE' }], rows: 2, align: 'fill' },
        { ports: [{ type: 'sfp+', count: 4, label: '1/10GE' }, { type: 'sfp', count: 4, label: '1GE COMBO' }], rows: 2, align: 'right', widthFraction: 0.28 },
      ],
      leds: [{ label: 'STATUS', color: 'green', position: 'left' }],
    },
    rear: { blocks: [{ type: 'fan-tray', count: 1 }] },
    brand: { accent: '#0082F0', chassis: '#D8DADC', label: 'Ericsson', badge: 'stripe' },
  },

  // NetApp AFF A90 HA controller shelf.
  {
    slug: 'netapp-aff-a90',
    manufacturer: 'NetApp',
    model: 'AFF A90',
    uHeight: 4,
    chassisMm: { widthMm: 447, depthMm: 876.3 },
    isFullDepth: true,
    front: {
      portZones: [{ ports: [{ type: 'drive-sff', count: 48 }], rows: 2, align: 'fill' }],
      leds: [{ label: 'STATUS', color: 'green', position: 'right' }],
      isServerBezel: true,
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 2 },
        { type: 'port-zone', portZone: { ports: [{ type: 'mgmt-rj45', count: 2 }, { type: 'qsfp28', count: 4 }], rows: 2, align: 'fill' } },
      ],
    },
    brand: { accent: '#2A6EBB', chassis: '#676C70', label: 'NetApp', badge: 'stripe' },
  },

  // IBM Storage FlashSystem 5600.
  {
    slug: 'ibm-flashsystem-5600',
    manufacturer: 'IBM',
    model: 'FlashSystem 5600',
    uHeight: 1,
    chassisMm: { widthMm: 482, depthMm: 876 },
    isFullDepth: true,
    front: {
      portZones: [{ ports: [{ type: 'drive-sff', count: 12 }], rows: 1, align: 'fill' }],
      leds: [{ label: 'STATUS', color: 'green', position: 'right' }],
      isServerBezel: true,
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 2 },
        { type: 'port-zone', portZone: { ports: [{ type: 'sfp28', count: 4 }], rows: 1, align: 'fill' } },
      ],
    },
    brand: { accent: '#0F62FE', chassis: '#5F6468', label: 'IBM', badge: 'corner' },
  },

  // Ruijie Reyee RG-NBR6215-E
  {
    slug: 'ruijie-rg-nbr6215-e',
    manufacturer: 'Ruijie',
    model: 'RG-NBR6215-E',
    uHeight: 1,
    chassisMm: { widthMm: 440, depthMm: 200 },
    front: {
      portZones: [
        { ports: [{ type: 'console-rj45', count: 1 }, { type: 'usb', count: 2 }], rows: 2, align: 'left', widthFraction: 0.13 },
        { ports: [{ type: 'rj45', count: 8 }], rows: 1, align: 'fill' },
        { ports: [{ type: 'sfp+', count: 1 }, { type: 'sfp', count: 1 }], rows: 1, align: 'right', widthFraction: 0.10 },
      ],
      leds: [
        { label: 'SATA', color: 'green', position: 'left' },
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'SYS', color: 'green', position: 'left' },
      ],
    },
    rear: { blocks: [{ type: 'iec-inlet' }, { type: 'ground-lug' }] },
    brand: { accent: '#E24B2D', chassis: '#5C6062', label: 'Ruijie', badge: 'stripe' },
  },

  // Baicells Neutrino430 indoor eNodeB
  {
    slug: 'baicells-neutrino430',
    manufacturer: 'Baicells',
    model: 'Neutrino430',
    uHeight: 2, // shelf clearance in NetGeo; not a vendor RU claim.
    rackMounted: false,
    chassisMm: { widthMm: 220, depthMm: 220 },
    front: {
      portZones: [
        { ports: [{ type: 'rj45', count: 1, poe: true, label: 'WAN/PoE+' }, { type: 'sfp', count: 1, label: 'OPT' }], rows: 1, align: 'right' },
      ],
      leds: [
        { label: 'PWR', color: 'green', position: 'above' },
        { label: 'CELL2', color: 'green', position: 'above' },
        { label: 'CELL1', color: 'green', position: 'above' },
        { label: 'ALM', color: 'red', position: 'above' },
      ],
    },
    rear: { blocks: [] },
    brand: { accent: '#5D8F63', chassis: '#C2C4C0', label: 'Baicells', badge: 'corner' },
  },

  {
    slug: 'mikrotik-crs317-1g-16splus-rm',
    manufacturer: 'MikroTik',
    model: 'CRS317-1G-16S+RM',
    nos: 'routeros',
    uHeight: 1,
    // §8.1 V (mikrotik.com product page, dibuka langsung): half-depth chassis.
    chassisMm: { widthMm: 443, depthMm: 224 },
    front: {
      portZones: [
        {
          ports: [{ type: 'console-rj45', count: 1 }],
          rows: 1,
          align: 'left',
          widthFraction: 0.06,
        },
        {
          ports: [{ type: 'sfp+', count: 16 }],
          rows: 1,
          align: 'fill',
        },
        {
          ports: [{ type: 'mgmt-rj45', count: 1 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.07,
        },
      ],
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'ACT', color: 'green', position: 'left' },
      ],
    },
    rear: {
      // docs/design/24-DEVICE-PHYSICAL-SPEC.md §9 (V, mikrotik.com opened directly):
      // passive cooling (no fan tray), no modular PSU — 2x IEC C14 redundant inlets
      // are the power slots themselves.
      blocks: [
        { type: 'iec-inlet', count: 2 },
      ],
    },
    brand: { accent: '#E4002B', chassis: '#EFEDE6', label: 'MikroTik', badge: 'stripe' },
  },

  // ── MikroTik CRS328-24P-4S+RM ──────────────────────────────────────────────
  {
    slug: 'mikrotik-crs328-24p-4splus-rm',
    manufacturer: 'MikroTik',
    model: 'CRS328-24P-4S+RM',
    nos: 'routeros',
    uHeight: 1,
    // §8.1 V (mikrotik.com product page, dibuka langsung): deeper than CRS317
    // because of the internal 500W PSU.
    chassisMm: { widthMm: 443, depthMm: 300 },
    front: {
      portZones: [
        {
          ports: [{ type: 'console-rj45', count: 1 }],
          rows: 1,
          align: 'left',
          widthFraction: 0.06,
        },
        {
          ports: [{ type: 'rj45', count: 24, poe: true }],
          rows: 1,
          align: 'fill',
        },
        {
          ports: [{ type: 'sfp+', count: 4 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.14,
        },
      ],
      // docs/design/24-DEVICE-PHYSICAL-SPEC.md §10 (V, mikrotik.com manual opened
      // directly): manual lists PWR + FAN FAULT as the system LEDs, not a
      // generic ACT LED — per-port link/PoE LEDs are separate (port-level).
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'FAN FLT', color: 'amber', position: 'left' },
      ],
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 1 },
        { type: 'fan-tray', count: 1 },
        { type: 'iec-inlet' },
      ],
    },
    brand: { accent: '#E4002B', chassis: '#EFEDE6', label: 'MikroTik', badge: 'stripe' },
  },

  // ── Cisco Catalyst 9300-48P ────────────────────────────────────────────────
  {
    slug: 'cisco-c9300-48p',
    manufacturer: 'Cisco',
    model: 'Catalyst 9300-48P',
    nos: 'ios',
    uHeight: 1,
    // V, Cisco Catalyst 9300 data sheet: 44 x 445 x 449mm installed.
    chassisMm: { widthMm: 445, depthMm: 449 },
    front: {
      portZones: [
        {
          ports: [
            { type: 'console-usb', count: 1 },
            { type: 'usb', count: 1 },
          ],
          rows: 1,
          align: 'left',
          widthFraction: 0.08,
        },
        {
          ports: [{ type: 'rj45', count: 48, poe: true }],
          rows: 2,
          align: 'fill',
        },
        {
          // Cisco C9300-NM-8X guide: eight 1/10G SFP+ slots.
          ports: [{ type: 'sfp+', count: 8, label: 'NM-8X' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.18,
        },
      ],
      leds: [
        { label: 'SYST', color: 'green', position: 'left' },
        { label: 'STAT', color: 'green', position: 'left' },
      ],
    },
    rear: {
      blocks: [
        { type: 'vent-grille' },
        { type: 'psu-slot', count: 2 },
        { type: 'fan-tray', count: 3 },
        { type: 'ground-lug' },
      ],
    },
    brand: { accent: '#1BA0D7', chassis: '#1A1A18', label: 'Cisco', badge: 'stripe' },
  },

  // ── Cisco Catalyst 9500-48Y ────────────────────────────────────────────────
  {
    slug: 'cisco-c9500-48y',
    manufacturer: 'Cisco',
    model: 'Catalyst 9500-48Y',
    nos: 'ios',
    uHeight: 1,
    // §8.1 V(2nd) (router-switch.com/serversupply.com, cross-checked):
    // shallower than the 9300 — all ports fixed at front, no uplink bay.
    chassisMm: { widthMm: 445, depthMm: 457 },
    front: {
      portZones: [
        {
          ports: [
            { type: 'mgmt-rj45', count: 1 },
            { type: 'console-rj45', count: 1 },
          ],
          rows: 1,
          align: 'left',
          widthFraction: 0.09,
        },
        {
          ports: [{ type: 'sfp28', count: 48 }],
          rows: 1,
          align: 'fill',
        },
        {
          ports: [{ type: 'qsfp28', count: 4, label: '100G' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.13,
        },
      ],
      leds: [
        { label: 'SYST', color: 'green', position: 'left' },
        { label: 'STAT', color: 'green', position: 'left' },
      ],
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 2 },
        { type: 'fan-tray', count: 4 },
        { type: 'ground-lug' },
      ],
    },
    brand: { accent: '#1BA0D7', chassis: '#1A1A18', label: 'Cisco', badge: 'stripe' },
  },

  // ── Juniper QFX5120-48Y ───────────────────────────────────────────────────
  {
    slug: 'juniper-qfx5120-48y',
    manufacturer: 'Juniper',
    model: 'QFX5120-48Y',
    nos: 'junos',
    uHeight: 1,
    // §8.1 V (apps.juniper.net/hct official spec tool, dibuka langsung) —
    // highest-quality source in the table; body-without-FRU figure used.
    chassisMm: { widthMm: 440.9, depthMm: 520.2 },
    front: {
      portZones: [
        {
          ports: [{ type: 'sfp28', count: 48 }],
          rows: 1,
          align: 'fill',
        },
        {
          ports: [{ type: 'qsfp28', count: 8, label: '100G' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.18,
        },
      ],
      // docs/design/24-DEVICE-PHYSICAL-SPEC.md §10 (V, juniper.net documentation
      // opened directly): the 4 chassis LEDs (ALM/SYS/MST/ID) live on the REAR
      // panel next to the mgmt ports, not the front — see rear.blocks below.
      leds: [],
    },
    rear: {
      // §9 rear order (V, juniper.net): mgmt port + LED cluster → fan module → PSU.
      blocks: [
        {
          type: 'port-zone',
          portZone: {
            ports: [{ type: 'mgmt-rj45', count: 2 }],
            rows: 1,
            align: 'left',
          },
        },
        {
          type: 'led-group',
          leds: [
            { label: 'ALM', color: 'red', position: 'left' },
            { label: 'SYS', color: 'green', position: 'left' },
            { label: 'MST', color: 'green', position: 'left' },
            { label: 'ID', color: 'blue', position: 'left' },
          ],
        },
        { type: 'fan-tray', count: 3 },
        { type: 'psu-slot', count: 2 },
      ],
    },
    brand: { accent: '#84B135', chassis: '#1A1A18', label: 'Juniper', badge: 'stripe' },
  },

  // ── Arista 7050CX3-32S ────────────────────────────────────────────────────
  {
    slug: 'arista-7050cx3-32s',
    manufacturer: 'Arista',
    model: '7050CX3-32S',
    nos: 'eos',
    uHeight: 1,
    // §8.1: width is UNVERIFIED (reseller "19 inch" doesn't say body vs
    // faceplate; depth is only V(2nd)) — no chassisMm here on purpose, this
    // model keeps the generic default chassis size instead of a guess.
    front: {
      portZones: [
        {
          ports: [
            { type: 'mgmt-rj45', count: 1 },
            { type: 'console-rj45', count: 1 },
          ],
          rows: 1,
          align: 'left',
          widthFraction: 0.10,
        },
        {
          ports: [{ type: 'qsfp28', count: 32 }],
          rows: 2,
          align: 'fill',
        },
        {
          ports: [{ type: 'sfp+', count: 2, label: 'OOB' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.09,
        },
      ],
      leds: [
        { label: 'SYS', color: 'green', position: 'left' },
        { label: 'PSU', color: 'green', position: 'left' },
      ],
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 2 },
        { type: 'fan-tray', count: 4 },
      ],
    },
    brand: { accent: '#2A6EBB', chassis: '#141414', label: 'Arista', badge: 'stripe' },
  },

  // ── Ubiquiti USW-Pro-48 ───────────────────────────────────────────────────
  {
    slug: 'ubiquiti-usw-pro-48',
    manufacturer: 'Ubiquiti',
    model: 'USW-Pro-48',
    uHeight: 1,
    // §8.1 V(2nd) (techspecs.ui.com): half-depth, matches [[reference_verified_switch_specs]].
    chassisMm: { widthMm: 442.4, depthMm: 285.4 },
    front: {
      portZones: [
        {
          ports: [{ type: 'rj45', count: 48 }],
          rows: 2,
          align: 'fill',
        },
        {
          ports: [{ type: 'sfp+', count: 4, label: 'SFP+' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.12,
        },
      ],
      leds: [
        { label: 'PWR', color: 'blue', position: 'left' },
      ],
      hasLcd: true,
      lcdPos: 'left',
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 1 },
        { type: 'iec-inlet' },
      ],
    },
    brand: { accent: '#0559C7', chassis: '#101317', label: 'Ubiquiti', badge: 'stripe' },
  },

  // ── Fortinet FortiGate 120G ────────────────────────────────────────────────
  {
    slug: 'fortinet-fortigate-120g-utm',
    manufacturer: 'Fortinet',
    model: 'FortiGate 120G',
    nos: undefined,
    uHeight: 1,
    // V (Fortinet 120G series datasheet): 44 x 432 x 254 mm H x W x D.
    chassisMm: { widthMm: 432, depthMm: 254 },
    front: {
      portZones: [
        {
          ports: [{ type: 'console-rj45', count: 1 }],
          rows: 1,
          align: 'left',
          widthFraction: 0.05,
        },
        {
          ports: [{ type: 'rj45', count: 16 }],
          rows: 1,
          align: 'fill',
        },
        {
          ports: [{ type: 'sfp', count: 8 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.13,
        },
        {
          ports: [{ type: 'sfp+', count: 4, label: 'X1-X4' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.08,
        },
      ],
      leds: [
        { label: 'STATUS', color: 'green', position: 'left' },
        { label: 'ALARM', color: 'red', position: 'left' },
      ],
    },
    rear: {
      // Vendor datasheet: dual fixed AC supplies, 1+1 and not hot-swappable.
      blocks: [
        { type: 'iec-inlet', count: 2 },
      ],
    },
    brand: { accent: '#EE3124', chassis: '#2A2D33', label: 'Fortinet', badge: 'stripe' },
  },

  // ── Check Point Quantum Spark 1800 ────────────────────────────────────────
  {
    slug: 'checkpoint-quantum-spark-1800',
    manufacturer: 'Check Point',
    model: 'Quantum Spark 1800',
    nos: undefined,
    uHeight: 1,
    // §8.1 V (checkpoint.com/resources/datasheet-4532, dibuka langsung):
    // 430x300x44.2mm; sumber tak bedakan body/faceplate tapi jauh dari 19"
    // standar jadi diperlakukan sebagai body chassis (interpretasi derived).
    chassisMm: { widthMm: 430, depthMm: 300 },
    front: {
      portZones: [
        {
          ports: [
            { type: 'console-usb', count: 1 },
            { type: 'console-rj45', count: 1 },
          ],
          rows: 1,
          align: 'left',
          widthFraction: 0.09,
        },
        {
          // V: 18x rj45 LAN (16 GbE + LAN1-2 also 2.5GbE-capable — schema
          // doesn't distinguish per-port speed, noted in label instead).
          ports: [{ type: 'rj45', count: 18, label: 'LAN (2x port 1-2 = 2.5GbE)' }],
          rows: 2,
          align: 'fill',
        },
        {
          // V jumlah/tipe, derived representasi: 2x combo SFP/RJ45 WAN + 1x
          // dedicated EXT RJ45 diperlakukan sebagai 3x rj45 (schema tak
          // punya field combo) — lihat catatan combo di label.
          ports: [{ type: 'rj45', count: 3, label: 'WAN (2 combo SFP/RJ45)' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.12,
        },
        {
          // V jumlah/tipe, derived representasi: 1x combo 10GbE SFP/RJ45
          // DMZ jadi sfp+ murni (fiber-capable terdekat) + 1x usb 3.0.
          ports: [
            { type: 'sfp+', count: 1, label: 'DMZ (combo w/ RJ45)' },
            { type: 'usb', count: 1 },
          ],
          rows: 1,
          align: 'right',
          widthFraction: 0.1,
        },
      ],
      // V (sc1.checkpoint.com Front-Panel.htm): Management/Internet/Power
      // status LEDs all report blue when healthy; simplified to 3 system
      // LEDs here (per-port link LEDs are rendered by the port cages, not
      // this system-level list).
      leds: [
        { label: 'PWR', color: 'blue', position: 'left' },
        { label: 'INTERNET', color: 'blue', position: 'left' },
        { label: 'MGMT', color: 'blue', position: 'left' },
      ],
    },
    rear: {
      // V ([[b03-firewall]] §1 via research note): dual 150W redundant PSU,
      // no fan-tray/psu-slot bays called out in the source diagram.
      blocks: [
        { type: 'iec-inlet', count: 2 },
      ],
    },
    brand: { accent: '#EE0A24', chassis: '#1A1A1A', label: 'Check Point', badge: 'stripe' },
  },

  // ── Sophos XGS 3300 ─────────────────────────────────────────────────────
  {
    slug: 'sophos-xgs-3300',
    manufacturer: 'Sophos',
    model: 'XGS 3300',
    nos: undefined,
    uHeight: 1,
    // §8.1 V (docs.sophos.com Operating Instructions PDF, dibuka & di-
    // pdftotext langsung): "438 x 405 x 44 mm Width x Depth x Height".
    chassisMm: { widthMm: 438, depthMm: 405 },
    front: {
      hasLcd: true,
      lcdPos: 'left',
      portZones: [
        {
          // V: console-usb (Micro-USB) + console-rj45 + 2x usb 3.0 + 1x
          // mgmt-rj45, all grouped in one "COM" zone per source diagram.
          ports: [
            { type: 'console-usb', count: 1 },
            { type: 'console-rj45', count: 1 },
            { type: 'usb', count: 2 },
            { type: 'mgmt-rj45', count: 1 },
          ],
          rows: 1,
          align: 'left',
          widthFraction: 0.2,
        },
        {
          ports: [{ type: 'rj45', count: 8, label: 'LAN 1-8 (1/2 bypass)' }],
          rows: 1,
          align: 'fill',
        },
        {
          ports: [{ type: 'sfp+', count: 2, label: 'F1-F2' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.1,
        },
        {
          ports: [{ type: 'sfp', count: 2, label: 'F3-F4' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.08,
        },
      ],
      // V (docs.sophos.com "LED Status" table): Power 1/2 + SSD are the
      // system-level LEDs; per-port ACT/LNK/Speed rendered by port cages.
      leds: [
        { label: 'PWR1', color: 'green', position: 'left' },
        { label: 'PWR2', color: 'green', position: 'left' },
        { label: 'SSD', color: 'blue', position: 'left' },
      ],
    },
    rear: {
      // V (docs.sophos.com): dual internal AC-DC, "Power 1 & Power 2" LEDs
      // imply 2 rear power inlets on this model (redundant internal).
      blocks: [
        { type: 'iec-inlet', count: 2 },
      ],
    },
    brand: { accent: '#DC271E', chassis: '#0D0D0D', label: 'Sophos', badge: 'stripe' },
  },

  // ── SonicWall NSa 2800 ──────────────────────────────────────────────────
  {
    slug: 'sonicwall-nsa-2800',
    manufacturer: 'SonicWall',
    model: 'NSa 2800',
    nos: undefined,
    uHeight: 1,
    // V (SonicWall Gen 8 primary datasheet): 430 x 325 x 45 mm, 1U.
    chassisMm: { widthMm: 430, depthMm: 325 },
    front: {
      portZones: [
        {
          ports: [{ type: 'console-rj45', count: 1 }],
          rows: 1,
          align: 'left',
          widthFraction: 0.05,
        },
        {
          ports: [{ type: 'rj45', count: 16, label: '16x 1-GbE' }],
          rows: 2,
          align: 'fill',
        },
        {
          ports: [
            { type: 'mgmt-rj45', count: 1 },
            { type: 'usb', count: 2 },
          ],
          rows: 1,
          align: 'right',
          widthFraction: 0.1,
        },
        {
          ports: [{ type: 'sfp+', count: 3, label: '10-GbE SFP+' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.1,
        },
      ],
      // UNVERIFIED: datasheet has no LED color/label table — using the same
      // minimal PWR/ACT pattern as other entries lacking LED detail (e.g.
      // mikrotik-crs317-1g-16splus-rm) rather than inventing specifics.
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'ACT', color: 'green', position: 'left' },
      ],
    },
    rear: {
      // V: 90W adapter plus optional redundant adapter.
      blocks: [
        { type: 'iec-inlet', count: 2 },
      ],
    },
    brand: { accent: '#FF6600', chassis: '#111111', label: 'SonicWall', badge: 'stripe' },
  },

  // ── WatchGuard Firebox M395 ─────────────────────────────────────────────
  {
    slug: 'watchguard-firebox-m395',
    manufacturer: 'WatchGuard',
    model: 'Firebox M395',
    nos: undefined,
    uHeight: 1,
    // V (current WatchGuard hardware guide): 310 x 440 x 44 mm, 1U.
    chassisMm: { widthMm: 310, depthMm: 440 },
    front: {
      portZones: [
        {
          ports: [{ type: 'rj45', count: 12, label: '2.5 GbE' }],
          rows: 2,
          align: 'fill',
        },
        {
          ports: [
            { type: 'sfp', count: 2, label: '1G' },
            { type: 'sfp+', count: 2, label: '10G' },
          ],
          rows: 1,
          align: 'right',
          widthFraction: 0.18,
        },
        {
          ports: [{ type: 'console-rj45', count: 1, label: 'SRL' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.06,
        },
        {
          ports: [{ type: 'usb', count: 2 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.06,
        },
      ],
      // V(2nd) keberadaan "LEDs" di panel depan, UNVERIFIED warna/label
      // per-LED individual — pola minimal seperti entri lain.
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'STATUS', color: 'amber', position: 'left' },
      ],
    },
    rear: {
      // V: internal supply plus optional redundant CRPS; rear placement is
      // represented using the schema's power-block convention.
      blocks: [
        { type: 'iec-inlet', count: 2 },
      ],
    },
    brand: { accent: '#CC0000', chassis: '#8B0000', label: 'WatchGuard', badge: 'stripe' },
  },

  // ── Barracuda CloudGen Firewall F400C (standard model) ─────────────────
  {
    slug: 'barracuda-cloudgen-f400c',
    manufacturer: 'Barracuda Networks',
    model: 'CloudGen Firewall F400C',
    nos: undefined,
    uHeight: 1,
    // V: Product Overview v6.3 (hardware facts, p.33) "440 x 440 x 44 mm"
    // (W x D x H); the generic 3D body is sized from it, no Blender asset.
    chassisMm: { widthMm: 440, depthMm: 440 },
    front: {
      // V: 8x 1GbE copper, 4x 1GbE SFP, 2x 10GbE SFP+ (panel 1-8, 9-12, A1-A2).
      // USB 3.0 x2 and the RJ45 console are service sockets, not network ports.
      portZones: [
        { ports: [{ type: 'rj45', count: 8, label: 'LAN/WAN' }], rows: 1, align: 'fill' },
        { ports: [{ type: 'sfp', count: 4 }], rows: 1, align: 'right', widthFraction: 0.20 },
        { ports: [{ type: 'sfp+', count: 2 }], rows: 1, align: 'right', widthFraction: 0.10 },
      ],
      // UNVERIFIED: the overview publishes no LED table.
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'STATUS', color: 'green', position: 'left' },
      ],
    },
    rear: {
      // V: standard model has one internal 100-240 V AC supply (the F20 variant
      // has dual hot-swap supplies and is not stored).
      blocks: [
        { type: 'iec-inlet', count: 1 },
      ],
    },
    brand: { accent: '#EE2E24', chassis: '#141414', label: 'Barracuda', badge: 'stripe' },
  },

  // ── Hillstone SG-6000-A2600-IN ──────────────────────────────────────────
  {
    slug: 'hillstone-sg-6000-a2600-in',
    manufacturer: 'Hillstone Networks',
    model: 'SG-6000-A2600-IN',
    nos: undefined,
    uHeight: 1,
    // §8.1 V (hillstonenet.com datasheet, dibuka & di-pdftotext langsung):
    // "436x320x44 mm".
    chassisMm: { widthMm: 436, depthMm: 320 },
    front: {
      portZones: [
        {
          // V(2nd) (SG-6000 A-Series Hardware Reference Manual via
          // manualslib.com snippet, mengutip manual resmi Hillstone).
          ports: [
            { type: 'usb', count: 2 },
            { type: 'console-rj45', count: 1 },
          ],
          rows: 1,
          align: 'left',
          widthFraction: 0.14,
        },
        {
          ports: [{ type: 'mgmt-rj45', count: 1, label: 'MGT' }],
          rows: 1,
          align: 'left',
          widthFraction: 0.06,
        },
        {
          ports: [{ type: 'rj45', count: 8, label: 'GE 0-7' }],
          rows: 1,
          align: 'fill',
        },
      ],
      // V(2nd) keberadaan (Power, Status, Alarm, SSD, 2x Power supply) —
      // warna spesifik per-LED UNVERIFIED (snippet tak merinci), memakai
      // konvensi warna umum status/alarm dari entri lain.
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'STATUS', color: 'green', position: 'left' },
        { label: 'ALM', color: 'red', position: 'left' },
      ],
    },
    rear: {
      // V: dual AC redundant PSU tersedia untuk kelas A2000/A2600+.
      blocks: [
        { type: 'iec-inlet', count: 2 },
      ],
    },
    brand: { accent: '#0072BC', chassis: '#1C1C1C', label: 'Hillstone', badge: 'stripe' },
  },

  // ── Stormshield SN-L-Series-2200 ────────────────────────────────────────
  {
    slug: 'stormshield-sn2200',
    manufacturer: 'Stormshield',
    model: 'SN-L-Series-2200',
    nos: undefined,
    uHeight: 1,
    // V (Stormshield current product page): 44.45 x 443 x 610 mm H x W x D.
    chassisMm: { widthMm: 443, depthMm: 610 },
    front: {
      portZones: [
        {
          ports: [{ type: 'rj45', count: 2, label: 'Fixed 2.5GbE' }],
          rows: 1,
          align: 'fill',
        },
        {
          // V(2nd) keberadaan/jumlah 3 slot ekspansi modular (RJ45 1G/2.5G/
          // 10G ATAU fiber 1G-40G, tergantung modul terpasang) — schema
          // PortSpec tak punya representasi "modul kosong beragam tipe";
          // dipetakan ke `sfp` x3 sebagai placeholder terdekat (fiber-
          // capable), label menandai ini slot generik kosong, bukan tipe
          // fisik pasti.
          ports: [{ type: 'sfp', count: 3, label: 'Expansion slot (modular, empty)' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.18,
        },
        {
          ports: [{ type: 'usb', count: 2 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.08,
        },
      ],
      // UNVERIFIED: tak ditemukan tabel LED resmi di sumber manapun —
      // pola minimal seperti entri UNVERIFIED lain.
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'STATUS', color: 'green', position: 'left' },
      ],
    },
    rear: {
      // V: redundant hot-swappable supplies.
      blocks: [
        { type: 'iec-inlet', count: 2 },
      ],
    },
    brand: { accent: '#FF6A13', chassis: '#1A1A1A', label: 'Stormshield', badge: 'stripe' },
  },

  // ── Netgate 8200 MAX ────────────────────────────────────────────────────
  {
    slug: 'netgate-8200-max',
    manufacturer: 'Netgate',
    model: '8200 MAX',
    nos: undefined,
    uHeight: 1,
    // §8.1 V(2nd)/derived widthMm, V depthMm (shop.netgate.com "19 x 10 x
    // 1.75 in" — 482.6mm is faceplate/rack-ears per §1.2.1 convention, not
    // chassis body; body estimated ~437mm per research note's own explicit
    // recommendation when a body-only number is needed). depthMm 254mm
    // taken as-is (depth rarely differs body vs faceplate).
    chassisMm: { widthMm: 437, depthMm: 254 },
    front: {
      portZones: [
        {
          // V jenis/jumlah, UNVERIFIED urutan X-Y presisi (deskripsi teks,
          // bukan diagram bergambar) — combo RJ45/Micro-B auto-detect
          // direpresentasikan console-rj45 saja (schema tak punya combo).
          ports: [{ type: 'console-rj45', count: 1 }],
          rows: 1,
          align: 'left',
          widthFraction: 0.07,
        },
        {
          ports: [{ type: 'sfp+', count: 2, label: '10G WAN' }],
          rows: 1,
          align: 'left',
          widthFraction: 0.1,
        },
        {
          // V jenis/jumlah, derived representasi: combo 1G WAN diwakili
          // sfp murni (schema tak punya combo).
          ports: [{ type: 'sfp', count: 2, label: '1G WAN (combo)' }],
          rows: 1,
          align: 'left',
          widthFraction: 0.1,
        },
        {
          ports: [{ type: 'rj45', count: 4, label: '2.5G LAN' }],
          rows: 1,
          align: 'fill',
        },
        {
          ports: [{ type: 'usb', count: 2 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.06,
        },
      ],
      // V keberadaan (3x LED 4-warna RGB+amber, software-controlled),
      // UNVERIFIED posisi/makna per-LED individual — disederhanakan jadi
      // satu LED sistem representatif alih-alih menebak 3 label/posisi.
      leds: [
        { label: 'STATUS', color: 'blue', position: 'left' },
      ],
    },
    rear: {
      // V: PSU eksternal 12V 5A (60W), konektor barrel berulir (locking) —
      // bukan IEC C14 AC seperti device lain; `iec-inlet` dipakai sebagai
      // representasi rear-power-connector terdekat yang ada di schema
      // (tidak ada tipe "dc-barrel"), TIDAK menyiratkan klaim AC C14 nyata.
      blocks: [
        { type: 'iec-inlet', count: 1 },
      ],
    },
    brand: { accent: '#F58220', chassis: '#101010', label: 'Netgate', badge: 'stripe' },
  },

  // ── Dell PowerEdge R740 (2U server) ───────────────────────────────────────
  {
    slug: 'dell-poweredge-r740',
    manufacturer: 'Dell',
    model: 'PowerEdge R740',
    uHeight: 2,
    isFullDepth: true,
    // §8.1 V (i.dell.com spec sheet + dell.com manual, dibuka langsung):
    // 2U full-depth server — the deepest chassis of the 9 by a wide margin.
    chassisMm: { widthMm: 434.0, depthMm: 737.5 },
    front: {
      portZones: [
        {
          ports: [{ type: 'drive-lff', count: 8 }],
          rows: 1,
          align: 'fill',
        },
      ],
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
      ],
      isServerBezel: true,
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 2 },
        {
          type: 'port-zone',
          portZone: {
            ports: [
              { type: 'mgmt-rj45', count: 1, label: 'iDRAC' },
              { type: 'rj45', count: 4 },
            ],
            rows: 1,
            align: 'left',
          },
        },
        { type: 'vent-grille' },
      ],
    },
    brand: { accent: '#007DB8', chassis: '#17171A', label: 'Dell', badge: 'stripe' },
  },

  // ── Lenovo ThinkSystem SR650 V4 (2U server) ──────────────────────────────
  {
    slug: 'lenovo-thinksystem-sr650-v4',
    manufacturer: 'Lenovo',
    model: 'ThinkSystem SR650 V4',
    uHeight: 2,
    isFullDepth: true,
    // §8.1 V (research/3d-device-specs-server.md §1, pubs.lenovo.com
    // /sr650-v4/server_specifications_mechanical, dibuka langsung): body
    // width 445mm eksplisit dibedakan vendor dari lebar-dengan-rail-latch
    // 482mm (19.0") — dipakai 445mm (body), bukan 482mm.
    chassisMm: { widthMm: 445, depthMm: 796 },
    front: {
      portZones: [
        {
          // V jenis/jumlah (pubs.lenovo.com/sr650-v4/server_front_view).
          // Konfigurasi representatif: 24x SFF hot-swap. Varian backplane
          // lain yang ADA tapi TIDAK dimodelkan: 12x LFF 3.5", 32x E3.S NVMe.
          ports: [{ type: 'drive-sff', count: 24 }],
          rows: 1,
          align: 'fill',
        },
      ],
      // V, satu-satunya SKU batch ini dengan daftar LED lengkap + warna
      // (pubs.lenovo.com/sr650-v4/server_front_operator_panel).
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'NET', color: 'green', position: 'left' },
        { label: 'ERR', color: 'amber', position: 'left' },
        { label: 'ID', color: 'blue', position: 'left' },
      ],
      isServerBezel: true,
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 2 },
        {
          type: 'port-zone',
          portZone: {
            // mgmt-rj45: XCC dedicated 1GbE, V. 2x OCP 3.0 NIC slot bersifat
            // MODULAR (1/10/25/40G tergantung kartu terpasang) — TIDAK
            // digambar sebagai PortSpec tetap (research §gap-2).
            ports: [{ type: 'mgmt-rj45', count: 1, label: 'XCC' }],
            rows: 1,
            align: 'left',
          },
        },
        { type: 'vent-grille' },
      ],
    },
    // brand: derived, low-confidence — belum dikonfirmasi ke foto produk
    // aktual (research §1); merah aksen dari identitas korporat Lenovo.
    brand: { accent: '#E2231A', chassis: '#1A1A1A', label: 'Lenovo', badge: 'stripe' },
  },

  // ── Inspur NF5280G7 (2U server) ───────────────────────────────────────────
  {
    slug: 'inspur-nf5280g7',
    manufacturer: 'Inspur',
    model: 'NF5280G7',
    uHeight: 2,
    isFullDepth: true,
    // V (IEIT SYSTEMS product page): body 435 x 87 x 800 mm W x H x D.
    chassisMm: { widthMm: 435, depthMm: 800 },
    front: {
      portZones: [
        {
          // Vendor lists several front storage configurations. 24x SFF is
          // selected as the representative configuration.
          ports: [{ type: 'drive-sff', count: 24 }],
          rows: 1,
          align: 'fill',
        },
        {
          ports: [{ type: 'usb', count: 2 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.08,
        },
      ],
      // Exact LED colour and offset are UNVERIFIED.
      leds: [{ label: 'UID', color: 'white', position: 'left' }],
      isServerBezel: true,
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 2 },
        {
          type: 'port-zone',
          portZone: {
            // Dedicated 1GbE BMC is V; optional OCP cards are not drawn.
            ports: [{ type: 'mgmt-rj45', count: 1 }],
            rows: 1,
            align: 'left',
          },
        },
        { type: 'vent-grille' },
      ],
    },
    // brand: derived, low-confidence — tidak ada inspeksi foto produk;
    // aksen korporat TIDAK ditentukan (research §2), dipakai netral = chassis.
    brand: { accent: '#1C1C1E', chassis: '#1C1C1E', label: 'Inspur', badge: 'stripe' },
  },

  // ── QCT QuantaGrid D55Q-2U (2U server) ────────────────────────────────────
  {
    slug: 'qct-quantagrid-d55q-2u',
    manufacturer: 'QCT',
    model: 'QuantaGrid D55Q-2U',
    uHeight: 2,
    isFullDepth: true,
    // V (qct.io product page): 447 x 87.5 x 780 mm W x H x D.
    chassisMm: { widthMm: 447, depthMm: 780 },
    front: {
      portZones: [
        {
          // V count from the current portfolio's 24-drive NVMe option;
          // exact pitch/offset remain UNVERIFIED.
          ports: [{ type: 'drive-sff', count: 24 }],
          rows: 1,
          align: 'fill',
        },
        {
          ports: [{ type: 'usb', count: 2 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.08,
        },
      ],
      // Colour and exact position are UNVERIFIED.
      leds: [{ label: 'STATUS', color: 'white', position: 'left' }],
      isServerBezel: true,
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 2 },
        {
          type: 'port-zone',
          portZone: {
            // Dedicated 1GbE management is V; optional OCP cards are omitted.
            ports: [{ type: 'mgmt-rj45', count: 1 }],
            rows: 1,
            align: 'left',
          },
        },
        // rear juga punya 2x drive-sff NVMe/SATA opsional per datasheet —
        // TIDAK digambar (opsional, tidak selalu terpasang).
        { type: 'vent-grille' },
      ],
    },
    // brand: derived, low-confidence — tidak ada inspeksi foto produk;
    // aksen korporat TIDAK ditentukan (research §3), dipakai netral = chassis.
    brand: { accent: '#1D1D1F', chassis: '#1D1D1F', label: 'QCT', badge: 'stripe' },
  },

  // ── Wiwynn SV328R (2U server, 19-inch conventional) ───────────────────────
  {
    slug: 'wiwynn-sv328r',
    manufacturer: 'Wiwynn',
    model: 'SV328R',
    uHeight: 2,
    isFullDepth: true,
    // V (Wiwynn product page): 87 x 438 x 770.2 mm H x W x D.
    chassisMm: { widthMm: 438, depthMm: 770.2 },
    front: {
      portZones: [
        {
          // V: 24 front-access 2.5-inch U.2 hot-plug bays.
          ports: [{ type: 'drive-sff', count: 24 }],
          rows: 1,
          align: 'fill',
        },
        {
          ports: [{ type: 'usb', count: 1 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.06,
        },
      ],
      // Buttons are V; colour and exact offset are UNVERIFIED.
      leds: [{ label: 'PWR', color: 'white', position: 'left' }],
      isServerBezel: true,
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 2 },
        {
          type: 'port-zone',
          portZone: {
            // Dedicated GbE BMC is V; the optional OCP NIC is omitted.
            ports: [{ type: 'mgmt-rj45', count: 1 }],
            rows: 1,
            align: 'left',
          },
        },
        { type: 'vent-grille' },
      ],
    },
    // brand: derived, low-confidence — tidak ada inspeksi foto produk;
    // aksen korporat TIDAK ditentukan (research §4, dijual white-box ke
    // hyperscaler), dipakai netral = chassis.
    brand: { accent: '#151517', chassis: '#151517', label: 'Wiwynn', badge: 'stripe' },
  },

  // ── Pure Storage FlashArray//X70 R5 (3U all-flash SAN) ────────────────────
  {
    slug: 'pure-flasharray-x70-r5',
    manufacturer: 'Pure Storage',
    model: 'FlashArray//X70 R5',
    uHeight: 3,
    isFullDepth: true,
    // §8.1 V (research/3d-device-specs-server.md §5, PDF resmi
    // everpuredata.com/content/dam/pdf/en/datasheets/ds-flasharray-x.pdf):
    // "5.12” x 18.94” x 29.72” chassis" (H×W×D). Lebar 18.94" (481,1mm)
    // dipertahankan sebagai body chassis nyata (BUKAN dihilangkan meski
    // dekat 19"/482,6mm) karena datasheet yang sama mencantumkan //X50 R5
    // dengan lebar BERBEDA (400mm) untuk chassis yang sama-sama masuk rak
    // 19" — variasi antar-model adalah bukti kuat ini angka body asli.
    chassisMm: { widthMm: 481, depthMm: 755 },
    front: {
      portZones: [
        {
          // UNVERIFIED urutan pasti — V(2nd) (manualslib.com mirror
          // instalasi resmi, dikorroborasi WebSearch): 10 atau 20
          // DirectFlash Module (DFM) bay. Direpresentasikan sebagai
          // drive-sff (proksi terdekat) — DFM adalah modul NVMe proprietary
          // Pure, BUKAN drive 2.5" standar SFF/LFF industri; catat perbedaan
          // fisik ini untuk builder 3D.
          ports: [{ type: 'drive-sff', count: 20, label: 'DFM' }],
          rows: 1,
          align: 'fill',
        },
      ],
      // LED UNVERIFIED total — nol daftar LED front panel ditemukan di
      // datasheet marketing maupun mirror instalasi. Pola minimal generik
      // dipakai sebagai gantinya (preseden askey-rtf6105vw).
      leds: [{ label: 'PWR', color: 'green', position: 'left' }],
      isServerBezel: true,
    },
    rear: {
      blocks: [
        { type: 'iec-inlet', count: 2 },
        {
          type: 'port-zone',
          portZone: {
            // mgmt-rj45 x2 (mgmt0/mgmt1, 1000base-t) + rj45 x4 (ct0/ct1
            // eth0/eth1, 10gbase-t — konektor fisik tetap RJ45 meski 10G) —
            // V(2nd), NetBox Data Exchange + korroborasi PDF resmi. Host
            // port FC/Ethernet 10-100G untuk data path utama bersifat
            // MODULAR (kartu HBA tambahan) — TIDAK dienumerasi.
            ports: [
              { type: 'mgmt-rj45', count: 2 },
              { type: 'rj45', count: 4 },
            ],
            rows: 1,
            align: 'left',
          },
        },
        { type: 'vent-grille' },
      ],
    },
    // brand: derived, low-confidence — bezel oranye khas "Pure Storage"
    // (research §5), TAPI rebrand korporat ke "Everpure" efektif 23 Feb
    // 2026 berpotensi mengubah skema warna — hex oranye lama dicatat
    // dengan peringatan eksplisit mungkin sudah usang, belum ada foto
    // produk era Everpure diperiksa.
    brand: { accent: '#FA4B2A', chassis: '#17171A', label: 'Pure Storage', badge: 'stripe' },
  },

  // ── Hitachi Vantara VSP One Block 24/26/28 (2U all-flash SAN) ─────────────
  {
    slug: 'hitachi-vsp-one-block',
    manufacturer: 'Hitachi Vantara',
    model: 'VSP One Block 24/26/28',
    uHeight: 2,
    // §8.1 chassisMm DIHILANGKAN (UNVERIFIED, keputusan leader) — PDF resmi
    // matrix-specifications menyebut "Width: 19.0” (482mm W)": angka genap
    // bulat TANPA variasi antar-kelas node (beda dari kasus Pure/Everpure di
    // atas, yang justru punya lebar berbeda per varian sebagai bukti body
    // asli) — pola klasik restated lebar-rak-nominal, BUKAN pengukuran body
    // chassis aktual. Depth 852mm (33.6") tidak ditebak jadi body sendirian
    // karena skema chassisMm mewajibkan width+depth sepasang.
    front: {
      // portZones DIHILANGKAN (UNVERIFIED, keputusan leader) — PDF resmi
      // hanya menyebut kapasitas maksimum agregat "72 SFF NVMe SSD"
      // (mencakup node dasar + hingga 2x expansion tray 24-SFF); jumlah bay
      // FISIK pada node controller dasar sendiri tidak dinyatakan eksplisit
      // di kedua PDF resmi yang dibuka riset — tidak ditebak dari angka
      // tray ekspansi sebagai proksi node dasar (dua komponen berbeda).
      portZones: [],
      // LED UNVERIFIED total — kedua PDF resmi (datasheet + matrix-specs)
      // adalah dokumen marketing/spec-comparison, tidak membahas front
      // panel/LED sama sekali. Pola minimal generik dipakai sebagai
      // gantinya (preseden askey-rtf6105vw).
      leds: [{ label: 'PWR', color: 'green', position: 'left' }],
      isServerBezel: true,
    },
    rear: {
      // Host port Fibre Channel (hingga 32x FC, Gen 7) SENGAJA DIHILANGKAN
      // (keputusan leader): TIDAK ADA tipe port "fc" di kosakata PortType —
      // aturan Surya melarang memetakan FC ke tipe lain (mis. sfp+) karena
      // protokol dan optik FC berbeda dari Ethernet meski konektor fisik
      // SFP+ mirip. Menunggu tipe port dedicated di skema (research §gap-1).
      blocks: [
        { type: 'psu-slot', count: 2 },
        { type: 'vent-grille' },
      ],
    },
    // brand: derived, low-confidence — belum dikonfirmasi ke foto produk
    // aktual (research §6); merah aksen dari identitas korporat Hitachi.
    brand: { accent: '#E60012', chassis: '#17171A', label: 'Hitachi Vantara', badge: 'stripe' },
  },

  // ── Huawei SmartAX MA5800-X2 (compact OLT chassis) ─────────────
  {
    slug: 'huawei-ma5800-x2',
    manufacturer: 'Huawei',
    model: 'SmartAX MA5800-X2',
    uHeight: 2,
    // V: Huawei labels the body dimensions W x D x H as
    // 442 x 268.7 x 88.1mm, explicitly excluding mounting ears.
    chassisMm: { widthMm: 442, depthMm: 268.7 },
    front: {
      // Slot identities/counts are V, but card selection, port population,
      // X-Y layout and LEDs are UNVERIFIED. The full Blender visual therefore
      // uses generic blank blades and exposes no invented cable anchors.
      portZones: [],
      leds: [],
    },
    rear: { blocks: [] },
    // Brand colours/art are UNVERIFIED; keep a neutral authored chassis.
    brand: { accent: '#6F7478', chassis: '#5F6468', label: 'Huawei', badge: 'stripe' },
  },

  // ── Huawei CloudEngine S5735-L48T4S-A-V2 (1U fixed access switch) ──
  {
    slug: 'huawei-s5735-l48t4s-a-v2',
    manufacturer: 'Huawei',
    model: 'CloudEngine S5735-L48T4S-A-V2',
    uHeight: 1,
    // V: Huawei datasheet labels H x W x D as 43.6 x 442 x 220mm (body width,
    // ears excluded).
    chassisMm: { widthMm: 442, depthMm: 220 },
    front: {
      // V (hardware description, Figure 4-136): 48 RJ45 in two rows, a 2x2
      // block of 4 SFP to their right, then the console. Zone order matches
      // the pack's interface order; the console is not an interface.
      portZones: [
        { ports: [{ type: 'rj45', count: 48 }], rows: 2, align: 'fill', order: 'column-major' },
        { ports: [{ type: 'sfp', count: 4 }], rows: 2, align: 'right', widthFraction: 0.07, order: 'column-major' },
        { ports: [{ type: 'console-rj45', count: 1 }], rows: 1, align: 'right', widthFraction: 0.04 },
      ],
      // LED names are V; their left-to-right order is UNVERIFIED.
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'SYS', color: 'green', position: 'left' },
        { label: 'MST', color: 'green', position: 'left' },
        { label: 'ID', color: 'blue', position: 'left' },
      ],
    },
    // V: ground screw and AC inlet; the PSU is built in, so no PSU bay.
    rear: { blocks: [{ type: 'ground-lug' }, { type: 'iec-inlet' }] },
    // Brand colours/art are UNVERIFIED; keep a neutral authored chassis.
    brand: { accent: '#6F7478', chassis: '#5F6468', label: 'Huawei', badge: 'stripe' },
  },

  // ── TP-Link Omada SG3428X (1U fanless L2+ switch) ──
  {
    slug: 'tplink-omada-sg3428x',
    manufacturer: 'TP-Link',
    model: 'Omada SG3428X',
    uHeight: 1,
    // V: datasheet labels W x D x H as 440 x 180 x 44 mm (body width).
    chassisMm: { widthMm: 440, depthMm: 180 },
    front: {
      // V: 24 RJ45 and 4 SFP+. Which panel carries them, their positions and
      // the numbering walk are UNVERIFIED; this is a generic two-row layout.
      // The RJ45 and Micro-USB consoles are not interfaces.
      portZones: [
        { ports: [{ type: 'rj45', count: 24 }], rows: 2, align: 'fill', order: 'column-major' },
        { ports: [{ type: 'sfp+', count: 4 }], rows: 2, align: 'right', widthFraction: 0.07, order: 'column-major' },
        { ports: [{ type: 'console-rj45', count: 1 }], rows: 1, align: 'right', widthFraction: 0.04 },
      ],
      // LED names are UNVERIFIED; one generic power indicator.
      leds: [{ label: 'PWR', color: 'green', position: 'left' }],
    },
    // Fanless (V) with a built-in AC supply; inlet position is UNVERIFIED.
    rear: { blocks: [{ type: 'iec-inlet' }] },
    brand: { accent: '#6F7478', chassis: '#5F6468', label: 'TP-Link', badge: 'stripe' },
  },

  // ── Allied Telesis x230-28GP (1U L3 edge PoE+ switch) ──
  {
    slug: 'alliedtelesis-x230-28gp',
    manufacturer: 'Allied Telesis',
    model: 'x230-28GP',
    uHeight: 1,
    // V: datasheet physical table (Width, Depth, Height) gives 440 x 290 x 44 mm.
    chassisMm: { widthMm: 440, depthMm: 290 },
    front: {
      // V: 24 PoE+ RJ45, 4 SFP, a console port and an SD slot. Panel side,
      // positions, numbering walk and the console connector type are
      // UNVERIFIED (generic two-row layout); the SD slot has no PortType and
      // is drawn only in the 3D model. The console is not an interface.
      portZones: [
        { ports: [{ type: 'rj45', count: 24, poe: true }], rows: 2, align: 'fill', order: 'column-major' },
        { ports: [{ type: 'sfp', count: 4 }], rows: 2, align: 'right', widthFraction: 0.07, order: 'column-major' },
        { ports: [{ type: 'console-rj45', count: 1 }], rows: 1, align: 'right', widthFraction: 0.04 },
      ],
      // LED names are UNVERIFIED; one generic power indicator.
      leds: [{ label: 'PWR', color: 'green', position: 'left' }],
    },
    // Internal AC supply (V); inlet position and fan layout are UNVERIFIED.
    rear: { blocks: [{ type: 'iec-inlet' }] },
    brand: { accent: '#6F7478', chassis: '#5F6468', label: 'Allied Telesis', badge: 'stripe' },
  },

  // ── FS.com S5860-48SC (1U L3 aggregation switch) ──
  {
    slug: 'fs-s5860-48sc',
    manufacturer: 'FS.com',
    model: 'S5860-48SC',
    uHeight: 1,
    // V: datasheet gives H x W x D 44 x 442 x 387 mm (body width).
    chassisMm: { widthMm: 442, depthMm: 387 },
    front: {
      // V: 48 SFP+, 8 QSFP28, a management port and an RJ45 console (plus a
      // USB port, drawn only in the 3D model). Panel side, positions and the
      // numbering walk are UNVERIFIED (generic two-row layout). The console is
      // not an interface.
      portZones: [
        { ports: [{ type: 'sfp+', count: 48 }], rows: 2, align: 'fill', order: 'column-major' },
        { ports: [{ type: 'qsfp28', count: 8 }], rows: 2, align: 'right', widthFraction: 0.09, order: 'column-major' },
        { ports: [{ type: 'mgmt-rj45', count: 1 }], rows: 1, align: 'right', widthFraction: 0.03 },
        { ports: [{ type: 'console-rj45', count: 1 }], rows: 1, align: 'right', widthFraction: 0.03 },
      ],
      // LED names are UNVERIFIED; one generic power indicator.
      leds: [{ label: 'PWR', color: 'green', position: 'left' }],
    },
    // V: two hot-swap AC supplies and four hot-swap fans; positions UNVERIFIED.
    rear: { blocks: [{ type: 'psu-slot', count: 2 }, { type: 'fan-tray', count: 4 }] },
    brand: { accent: '#6F7478', chassis: '#5F6468', label: 'FS.com', badge: 'stripe' },
  },

  // ── VSOL V5600X7 (OLT chassis) ──────────────────────────────────────────
  {
    slug: 'vsol-v5600x7',
    manufacturer: 'VSOL',
    model: 'V5600X7',
    uHeight: 6,
    // §8.1 V (vsolcn.com V5600X-Series-Datasheet-V1.0-EN, dikutip via
    // research/3d-device-specs-olt.md §1): "442x299x266.7mm" tanpa telinga
    // mounting. uHeight 6 derived (266.7 / 44.45 ≈ 6, vendor tak sebut "6U"
    // literal).
    chassisMm: { widthMm: 442, depthMm: 299 },
    front: {
      portZones: [
        {
          // V jenis/jumlah kartu; konfigurasi representatif (1x kartu
          // CBG1601 16-port GPON di slot 1 dari 7 slot servis) — chassis
          // punya 6 slot lain yang dibiarkan kosong di representasi ini,
          // bukan konfigurasi maksimum 112 port.
          ports: [{ type: 'pon', count: 16, label: 'GPON slot 1 (CBG1601 card)' }],
          rows: 1,
          align: 'fill',
        },
        {
          // V: kartu CSMUX701 (kontrol/uplink) di slot 5 — AUX out-band.
          ports: [
            { type: 'console-rj45', count: 1 },
            { type: 'mgmt-rj45', count: 1 },
          ],
          rows: 1,
          align: 'right',
          widthFraction: 0.09,
        },
        {
          ports: [{ type: 'usb', count: 2 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.06,
        },
        {
          // V jumlah/jenis, derived representasi: SFP(GE)/SFP+(10GE)
          // dual-rate diwakili `sfp` murni (schema tak punya combo).
          ports: [
            { type: 'sfp', count: 8, label: 'Uplink CSMU (SFP/SFP+ dual-rate)' },
            { type: 'qsfp28', count: 1, label: 'Uplink 40/50/100GE' },
          ],
          rows: 1,
          align: 'right',
          widthFraction: 0.18,
        },
      ],
      // UNVERIFIED: tak ada tabel LED di sumber resmi.
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'ACT', color: 'green', position: 'left' },
      ],
    },
    rear: {
      // V feed (DC only, -48V, no AC option per ordering info); jumlah slot
      // PSU UNVERIFIED — pakai 1 sebagai default minimal alih-alih menebak
      // redundansi.
      blocks: [
        { type: 'psu-slot', count: 1 },
      ],
    },
    brand: { accent: '#0072BC', chassis: '#1C1C1C', label: 'VSOL', badge: 'stripe' },
  },

  // ── C-DATA FD1700S (compact modular OLT) ────────────────────────────────
  {
    slug: 'cdata-fd1700s',
    manufacturer: 'C-DATA',
    model: 'FD1700S',
    uHeight: 1,
    // §8.1 V (cdatatec.com halaman resmi FD1700S): "1U 19-inch standard
    // box", "440x375x44mm".
    chassisMm: { widthMm: 440, depthMm: 375 },
    front: {
      portZones: [
        {
          // V jenis/jumlah; konfigurasi representatif = 1x kartu 16-port
          // GPON (opsi 8/24/32-port juga tersedia, tidak dimodelkan di sini).
          ports: [{ type: 'pon', count: 16, label: 'GPON slot (16-port card; 8/24/32-port options also exist)' }],
          rows: 1,
          align: 'fill',
        },
        {
          // V jumlah, derived representasi: opsi "4x1G(SFP)/10G(SFP+)"
          // diwakili sfp+ murni; opsi kedua "4x10G(SFP+)/25G(SFP28)" tidak
          // dipakai di konfigurasi representatif ini.
          ports: [{ type: 'sfp+', count: 4, label: 'Uplink (4x10G SFP+ option; 25G variant not modelled)' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.14,
        },
      ],
      // UNVERIFIED: tak ada tabel LED di sumber resmi.
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'ACT', color: 'green', position: 'left' },
      ],
    },
    rear: {
      // V: dual redundant PSU module (AC 100-240V atau DC -40~-72V).
      blocks: [
        { type: 'psu-slot', count: 2 },
      ],
    },
    brand: { accent: '#0A3D62', chassis: '#141414', label: 'C-DATA', badge: 'stripe' },
  },

  // ── BDCOM GP3600-8CGP (1U fixed-port OLT) ───────────────────────────────
  {
    slug: 'bdcom-gp3600-8cgp',
    manufacturer: 'BDCOM',
    model: 'GP3600-8CGP',
    uHeight: 1,
    // §8.1 V (bdcom.cn PDF resmi): "440x270x44mm". uHeight 1 derived
    // (44 / 44.45 ≈ 1, vendor tak sebut "1U" literal).
    chassisMm: { widthMm: 440, depthMm: 270 },
    front: {
      portZones: [
        {
          // V jenis/jumlah — port fixed (bukan slot kartu), combo
          // GPON/XG-PON/XGS-PON pada port fisik yang sama, modul PON dijual
          // terpisah.
          ports: [{ type: 'pon', count: 8, label: 'Combo GPON/XG-PON/XGS-PON (modul PON dijual terpisah)' }],
          rows: 1,
          align: 'fill',
        },
        {
          ports: [{ type: 'sfp+', count: 8, label: 'Uplink 10GE' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.16,
        },
        {
          ports: [{ type: 'qsfp28', count: 2, label: 'Uplink 100GE' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.08,
        },
      ],
      // UNVERIFIED: tak ada tabel LED di sumber resmi.
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'ACT', color: 'green', position: 'left' },
      ],
    },
    rear: {
      // V: 2x "power slot" hot-swap (SKU AC 100-240V atau SKU DC 36-72V
      // terpisah, bukan dual-input otomatis); max consumption 100W eksplisit
      // (bukan typical).
      blocks: [
        { type: 'psu-slot', count: 2 },
      ],
    },
    // brand accent tidak cukup dikenal untuk ditebak dengan keyakinan
    // (research/3d-device-specs-olt.md §3) — pakai abu-abu netral alih-alih
    // menebak warna logo.
    brand: { accent: '#4A4A4A', chassis: '#101010', label: 'BDCOM', badge: 'stripe' },
  },

  // ── DZS Velocity V14 (large chassis OLT) ────────────────────────────────
  {
    slug: 'dzs-velocity-v14',
    manufacturer: 'DZS',
    model: 'Velocity V14',
    uHeight: 14,
    // V: current DZS/Zhone physical table explicitly labels H×W×D as
    // 622×441×280 mm; the ordering table identifies V-CHASSIS-V14 as 14U/19in.
    chassisMm: { widthMm: 441, depthMm: 280 },
    front: {
      portZones: [
        {
          // V jenis+jumlah kartu; konfigurasi representatif = mode
          // single-central-blade (1 slot switch pusat + 13 slot subscriber),
          // 1x kartu 16-port GPON OLT service card di salah satu dari 13
          // slot — bukan satu-satunya konfigurasi yang mungkin.
          ports: [{ type: 'pon', count: 16, label: '16-port GPON OLT card, 1 of 13 subscriber slots (single-central-blade mode)' }],
          rows: 1,
          align: 'fill',
        },
        {
          // derived: agregat central switch "2x100GE + 4x10G/25GE + 2xGE"
          // dipetakan per-jenis; medium "GE" polos diasumsikan optik SFP,
          // UNVERIFIED apakah RJ45 elektrik atau SFP di sumber.
          ports: [
            { type: 'qsfp28', count: 2, label: 'Central switch uplink 100GE' },
            { type: 'sfp28', count: 4, label: 'Central switch uplink 10/25GE' },
            { type: 'sfp', count: 2, label: 'Central switch uplink GE' },
          ],
          rows: 1,
          align: 'right',
          widthFraction: 0.22,
        },
      ],
      // UNVERIFIED: tak ada tabel LED di sumber resmi.
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'ACT', color: 'green', position: 'left' },
      ],
    },
    rear: {
      // V: dual A/B redundant feeds, DC only -43.75 to -59.9VDC.
      blocks: [
        { type: 'psu-slot', count: 2 },
      ],
    },
    brand: { accent: '#6E3FA3', chassis: '#1A1A1A', label: 'DZS', badge: 'stripe' },
  },

  // ── Adtran SDX 6320 (disaggregated OLT) ─────────────────────────────────
  {
    slug: 'adtran-sdx-6320',
    manufacturer: 'Adtran',
    model: 'SDX 6320',
    // uHeight 2, BUKAN 1.5 walau vendor menyatakan "1.5RU" (adtran.com PDF
    // resmi, tabel dimensi "225x387x66mm" konsisten 66/44.45≈1.5) — uHeight
    // dipakai sebagai span slot RU bilangan bulat di canPlaceDevice()/
    // dropDecision() (frontend/src/lib/three/plantAdapter.ts), pecahan akan
    // merusak aritmetika slot rak. Dibulatkan ke atas (keputusan leader).
    uHeight: 2,
    // §8.1 V (adtran.com PDF resmi, tabel dimensi D×W×H mm).
    chassisMm: { widthMm: 387, depthMm: 225 },
    front: {
      portZones: [
        {
          ports: [{ type: 'pon', count: 16, label: 'Combo PON (GPON+XGS-PON simultan per port)' }],
          rows: 1,
          align: 'fill',
        },
        {
          ports: [{ type: 'qsfp28', count: 4, label: 'Uplink 100GbE' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.16,
        },
        {
          ports: [{ type: 'sfp+', count: 4, label: 'Uplink 10GbE' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.12,
        },
      ],
      // UNVERIFIED: tak ada tabel LED di sumber resmi.
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'ACT', color: 'green', position: 'left' },
      ],
    },
    rear: {
      // V: -48VDC redundant.
      blocks: [
        { type: 'psu-slot', count: 2 },
      ],
    },
    brand: { accent: '#0072CE', chassis: '#1B1B1B', label: 'Adtran', badge: 'stripe' },
  },

  // ── Calix AXOS E7-2 100-06029 + representative XG801 assembly ───────────
  {
    slug: 'calix-axos-e7-2',
    manufacturer: 'Calix',
    model: 'AXOS E7-2 100-06029 + 2× XG801',
    // V: current Calix BEAD entry explicitly identifies 100-06029 as a
    // 1RU, two-slot shelf with one blank card. The product-page statement
    // "scalable from 1RU to 10RU" describes the wider managed appliance
    // family/deployment range, not a variable-height E7-2 shelf.
    uHeight: 1,
    // §8.1 chassisMm HILANGKAN — halaman produk resmi calix.com tak
    // mencantumkan dimensi fisik chassis, datasheet lengkap terkunci login
    // (research/3d-device-specs-olt.md §6, preseden Barracuda). 3D builder
    // pakai fallback generic body size, bukan angka tebakan.
    front: {
      portZones: [
        {
          // V count per current BEAD XG801 100-06033; two cards remain an
          // UNVERIFIED representative planning assembly. Factory SKU
          // 100-06029 ships with one blank card, not two XG801 cards.
          ports: [{ type: 'pon', count: 16, label: 'XG801 card, slots 1+2 (16 ports selectable XGS-PON/GPON/P2P Ethernet)' }],
          rows: 1,
          align: 'fill',
        },
        {
          ports: [{ type: 'sfp+', count: 8, label: 'Uplink slot 1+2 (10GE/2.5GE/GE multi-rate)' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.18,
        },
        {
          // derived/approximate: datasheet asli QSFP-DD (100GE/40GE atau DAC
          // P2P/P2MP), schema tak punya tipe QSFP-DD terpisah — qsfp28
          // dipakai sebagai representasi terdekat, bukan kecocokan
          // form-factor persis.
          ports: [{ type: 'qsfp28', count: 4, label: 'Uplink QSFP-DD (direpresentasikan qsfp28, approximate)' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.14,
        },
      ],
      // UNVERIFIED: tak ada tabel LED di sumber resmi.
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'ACT', color: 'green', position: 'left' },
      ],
    },
    // Current SKU rear power/fan topology is not published; do not invent a
    // PSU bay from the separate legacy 100-01449 shelf documentation.
    rear: { blocks: [] },
    // brand accent tidak cukup dikenal untuk ditebak dengan keyakinan —
    // pakai abu-abu netral sama seperti BDCOM alih-alih menebak warna logo.
    brand: { accent: '#4A4A4A', chassis: '#161616', label: 'Calix', badge: 'stripe' },
  },

  // ── Raisecom ISCOM6860 (large chassis OLT) ──────────────────────────────
  {
    slug: 'raisecom-iscom6860',
    manufacturer: 'Raisecom',
    model: 'ISCOM6860',
    uHeight: 6,
    // §8.1 V (PDF resmi Raisecom via mirror unicorsa.com.ar): "443x237x266mm",
    // RU dinyatakan eksplisit oleh vendor sendiri.
    chassisMm: { widthMm: 443, depthMm: 237 },
    front: {
      portZones: [
        {
          // V jenis kartu, derived density (16 port/kartu = 112 interface
          // maksimum / 7 slot servis); konfigurasi representatif = 1x kartu
          // GPON 16-port di salah satu dari 7 slot servis, bukan
          // satu-satunya konfigurasi. Slot SMC (Switch/Main Control) x2 tak
          // dirinci portnya di sumber — UNVERIFIED, tidak dimasukkan sebagai
          // PortSpec.
          ports: [{ type: 'pon', count: 16, label: '16-port GPON card, 1 of 7 service slots' }],
          rows: 1,
          align: 'fill',
        },
        {
          ports: [{ type: 'sfp+', count: 8, label: 'Uplink dedicated 10GE' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.16,
        },
      ],
      // UNVERIFIED: tak ada tabel LED di sumber resmi.
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'ACT', color: 'green', position: 'left' },
      ],
    },
    rear: {
      // V: 2 slot PSU, 1+1 redundant, DC -48V (-38.4 to -57.6VDC).
      blocks: [
        { type: 'psu-slot', count: 2 },
      ],
    },
    // brand accent tidak cukup dikenal untuk ditebak dengan keyakinan —
    // pakai abu-abu netral sama seperti BDCOM alih-alih menebak warna logo.
    brand: { accent: '#4A4A4A', chassis: '#181818', label: 'Raisecom', badge: 'stripe' },
  },

  // ── Raisecom ISCOM6800E-7 (current-generation 6U OLT) ──────────────────
  {
    slug: 'raisecom-iscom6800e-7',
    manufacturer: 'Raisecom',
    model: 'ISCOM6800E-7',
    // Live 2026 Raisecom table publishes 263.9 mm height (six rack units)
    // and explicitly labels the full envelope W×H×D.
    uHeight: 6,
    chassisMm: { widthMm: 442, depthMm: 242.7 },
    front: {
      portZones: [
        {
          // Representative one-card population; the chassis maximum is
          // seven service cards / 112 PON ports.
          ports: [{ type: 'pon', count: 16, label: 'Representative 16-port GPON/XG(S)-PON Combo service card' }],
          rows: 1,
          align: 'fill',
        },
        {
          // Current control/uplink table: 2×100GE + 4×25GE/10GE.
          ports: [
            { type: 'qsfp28', count: 2, label: 'Control/uplink 100GE' },
            { type: 'sfp28', count: 4, label: 'Control/uplink 25GE/10GE' },
          ],
          rows: 1,
          align: 'right',
          widthFraction: 0.20,
        },
      ],
      leds: [
        { label: 'PWR', color: 'green', position: 'right' },
        { label: 'ALM', color: 'red', position: 'right' },
      ],
    },
    rear: {
      // Count is V; exact PSU electrical type and order codes are unpublished.
      blocks: [{ type: 'psu-slot', count: 2 }],
    },
    brand: { accent: '#E0571E', chassis: '#B2B5B4', label: 'Raisecom', badge: 'stripe' },
  },

  // ── Iskratel Lumia T14 (large chassis OLT, EU) ──────────────────────────
  {
    slug: 'iskratel-lumia-t14',
    manufacturer: 'Iskratel',
    model: 'Lumia T14',
    // V: Kontron February 2026 overview gives 578×482.6×290 mm H×W×D,
    // 13U, ETSI 300 / 19-inch, and 14 total slots.
    uHeight: 13,
    // 482.6 mm is the verified full 19-inch envelope. The dedicated GLB keeps
    // this total width and therefore does not add generic rack ears.
    chassisMm: { widthMm: 482.6, depthMm: 290 },
    front: {
      portZones: [
        {
          // V jenis kartu & split ratio; konfigurasi representatif = mode
          // single-central-blade (1 slot switch pusat + 13 slot subscriber),
          // 1x kartu Lumia C16T combo di salah satu slot subscriber, bukan
          // satu-satunya konfigurasi.
          ports: [{ type: 'pon', count: 16, label: 'Lumia C16T combo GPON/XGS-PON card, 1 of 13 subscriber slots (single-central-blade mode)' }],
          rows: 1,
          align: 'fill',
        },
        {
          // derived: agregat central switch "2x100GE + 4x10G/25GE + 2xGE"
          // dipetakan per-jenis; medium "GE" polos diasumsikan optik,
          // UNVERIFIED medium fisik persis.
          ports: [
            { type: 'qsfp28', count: 2, label: 'Central switch uplink 100GE' },
            { type: 'sfp28', count: 4, label: 'Central switch uplink 10/25GE' },
            { type: 'sfp', count: 2, label: 'Central switch uplink GE' },
          ],
          rows: 1,
          align: 'right',
          widthFraction: 0.22,
        },
      ],
      // UNVERIFIED: tak ada tabel LED di sumber resmi.
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'ACT', color: 'green', position: 'left' },
      ],
    },
    rear: {
      // V: leaflet T14 supply -42 to -60 VDC and/or 100 to 240 VAC; dual-rail
      // redundancy is not stated there (UNVERIFIED), two slots kept as drawn.
      blocks: [
        { type: 'psu-slot', count: 2 },
      ],
    },
    // brand accent tidak cukup dikenal untuk ditebak dengan keyakinan
    // (identitas visual sedang transisi ke Kontron) — pakai abu-abu netral
    // sama seperti BDCOM alih-alih menebak warna logo.
    brand: { accent: '#4A4A4A', chassis: '#1A1A1A', label: 'Iskratel', badge: 'stripe' },
  },

  // ── Generic OLT (forgeos/olt) ─────────────────────────────────────────────
  {
    slug: 'generic-olt',
    manufacturer: 'NetGeo',
    model: 'Generic OLT',
    nos: 'forgeos',
    uHeight: 1,
    front: {
      portZones: [
        {
          ports: [{ type: 'console-rj45', count: 1 }],
          rows: 1,
          align: 'left',
          widthFraction: 0.07,
        },
        {
          ports: [{ type: 'pon', count: 8 }],
          rows: 1,
          align: 'fill',
        },
        {
          ports: [{ type: 'sfp+', count: 2, label: 'UPL' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.12,
        },
      ],
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'ALM', color: 'amber', position: 'left' },
      ],
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 2 },
        { type: 'fan-tray', count: 1 },
      ],
    },
    brand: { accent: '#F5A623', chassis: '#1F1E1D', label: 'NetGeo', badge: 'stripe' },
  },

  // ── Skyworth Digital GN630V (desktop ONU) ───────────────────────────────
  {
    slug: 'skyworth-gn630v',
    manufacturer: 'Skyworth Digital',
    model: 'GN630V',
    uHeight: 1, // shelf/desktop placement di rak NetGeo, BUKAN RU vendor — ONU ini tabletop, tidak pernah diklaim rackmount.
    // §8.1 V(2nd), sumber tunggal non-domain-vendor (agregator, mengutip QIG
    // Skyworth), belum re-verifiable (halaman resmi en.skyworthdigital.com
    // dikonfirmasi TIDAK mencantumkan dimensi; re-fetch sumber sekunder 403).
    // Confidence lebih rendah dari V(2nd) biasa — lihat research/3d-device-specs-onu.md §1.
    chassisMm: { widthMm: 210, depthMm: 150 },
    front: {
      portZones: [
        {
          ports: [{ type: 'pon', count: 1, label: 'GPON' }],
          rows: 1,
          align: 'left',
          widthFraction: 0.16,
        },
        {
          ports: [{ type: 'rj45', count: 4, label: 'LAN' }],
          rows: 1,
          align: 'fill',
        },
        // 2x FXS RJ-11 (voice) — research/3d-device-specs-onu.md §1/§gap-1,
        // en.skyworthdigital.com (V).
        {
          ports: [{ type: 'fxs', count: 2, label: 'FXS' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.1,
        },
        {
          ports: [{ type: 'usb', count: 1 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.08,
        },
      ],
      // V (en.skyworthdigital.com, label eksplisit); warna derived (halaman
      // resmi tak punya kolom warna, klaim warna agregator TIDAK dipakai).
      leds: [
        { label: 'Power', color: 'green', position: 'left' },
        { label: 'PON', color: 'green', position: 'left' },
        { label: 'LOS', color: 'red', position: 'left' },
        { label: 'Internet', color: 'green', position: 'left' },
        { label: 'LAN1-4', color: 'green', position: 'left' },
        { label: '2.4G', color: 'blue', position: 'left' },
        { label: '5G', color: 'blue', position: 'left' },
        { label: 'WPS', color: 'amber', position: 'left' },
      ],
    },
    rear: {
      // Adaptor eksternal (bukan AC inlet internal) — dimodelkan sbg
      // psu-slot generik, schema tak punya tipe rear-block "DC jack".
      blocks: [{ type: 'psu-slot', count: 1 }],
    },
    // brand.chassis: derived dari saran research (chassis putih/abu umum
    // consumer CPE, tak ada foto resmi diperiksa). accent: tidak
    // ditentukan di research — netral abu, bukan tebakan logo brand.
    brand: { accent: '#9A9A96', chassis: '#F2F2F0', label: 'Skyworth', badge: 'stripe' },
  },

  // ── GL-COM GL-X822U-MTK (desktop ONU) ───────────────────────────────────
  {
    slug: 'glcom-gl-x822u-mtk',
    manufacturer: 'GL-COM',
    model: 'GL-X822U-MTK',
    uHeight: 1, // shelf/desktop di rak NetGeo, bukan RU vendor.
    // §8.1 V (gl-com.com/Products_Details/GL-X822U-MTK.html, dibuka
    // langsung): "205mm x155mm x30mm (W x D x H)".
    chassisMm: { widthMm: 205, depthMm: 155 },
    front: {
      portZones: [
        {
          ports: [{ type: 'pon', count: 1, label: 'GPON/EPON' }],
          rows: 1,
          align: 'left',
          widthFraction: 0.16,
        },
        {
          ports: [{ type: 'rj45', count: 4, label: 'LAN' }],
          rows: 1,
          align: 'fill',
        },
        // 1x FXS RJ-11 — research/3d-device-specs-onu.md §2/§gap-1,
        // gl-com.com (V).
        {
          ports: [{ type: 'fxs', count: 1, label: 'FXS' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.06,
        },
        {
          ports: [{ type: 'usb', count: 2 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.1,
        },
      ],
      // V (halaman resmi gl-com.com, label eksplisit); warna derived —
      // halaman produk dikonfirmasi eksplisit tak punya kolom warna sama sekali.
      leds: [
        { label: 'POWER', color: 'green', position: 'left' },
        { label: 'PON', color: 'green', position: 'left' },
        { label: 'LOS', color: 'red', position: 'left' },
        { label: 'LAN1', color: 'green', position: 'left' },
        { label: 'LAN2', color: 'green', position: 'left' },
        { label: 'LAN3', color: 'green', position: 'left' },
        { label: 'LAN4', color: 'green', position: 'left' },
        { label: 'FXS1', color: 'amber', position: 'left' },
        { label: '2.4G', color: 'blue', position: 'left' },
        { label: '5G', color: 'blue', position: 'left' },
      ],
    },
    rear: {
      blocks: [{ type: 'psu-slot', count: 1 }], // adaptor eksternal <18W
    },
    // brand.chassis derived (research: putih/abu terang umum, tak ada foto
    // resmi); accent tidak ditentukan — netral abu.
    brand: { accent: '#8F8F8B', chassis: '#EDEDED', label: 'GL-COM', badge: 'stripe' },
  },

  // ── Comtrend GRG-4361 (desktop ONU) ─────────────────────────────────────
  {
    slug: 'comtrend-grg-4361',
    manufacturer: 'Comtrend',
    model: 'GRG-4361',
    uHeight: 1, // shelf/desktop di rak NetGeo, bukan RU vendor.
    // §8.1 V (us.comtrend.com PDF resmi Datasheet-GRG-4361_V1.1, diunduh +
    // pdftotext langsung): "148mm(L) x 98mm(W) x46mm(H)".
    chassisMm: { widthMm: 148, depthMm: 98 },
    front: {
      portZones: [
        {
          ports: [{ type: 'pon', count: 1, label: 'XGS-PON' }],
          rows: 1,
          align: 'left',
          widthFraction: 0.3,
        },
        {
          ports: [{ type: 'rj45', count: 1, label: '10GE LAN' }],
          rows: 1,
          align: 'fill',
        },
        // 1x FXS RJ-11 — research/3d-device-specs-onu.md §3/§gap-1,
        // us.comtrend.com PDF resmi (V).
        {
          ports: [{ type: 'fxs', count: 1, label: 'FXS' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.15,
        },
      ],
      // V (dua versi datasheet, V1.1 & V3.0, cocok identik); warna
      // UNVERIFIED di kedua versi — derived. Label "GPON" dipertahankan apa
      // adanya walau device ini XGS-PON — anomali penamaan vendor sendiri,
      // tidak dikoreksi (lihat research/3d-device-specs-onu.md §3).
      leds: [
        { label: 'Power', color: 'green', position: 'left' },
        { label: 'GPON', color: 'green', position: 'left' },
        { label: '10GLAN', color: 'green', position: 'left' },
        { label: 'Phone', color: 'amber', position: 'left' },
      ],
    },
    rear: {
      blocks: [{ type: 'psu-slot', count: 1 }], // adaptor eksternal 12VDC/1.0A
    },
    brand: { accent: '#8C8C88', chassis: '#F0F0EE', label: 'Comtrend', badge: 'stripe' },
  },

  // ── Hitron Technologies NOVA2208 (MDU ONU, rack-or-wall shelf) ──────────
  {
    slug: 'hitron-nova2208',
    manufacturer: 'Hitron Technologies',
    model: 'NOVA2208',
    // uHeight 1 = penempatan shelf/rak-parsial di NetGeo, BUKAN klaim RU
    // literal vendor (vendor tak pernah sebut "1U", tinggi 44.5mm≈1U
    // kebetulan matematis). PERINGATAN: lebar chassis 250mm — device ini
    // TIDAK mengisi lebar rak 19" penuh (482.6mm), hanya ~52%. Vendor
    // menyatakan "Rack- and wall-mounting options" (V) tapi lewat
    // bracket/shelf parsial, bukan chassis 19" full-width seperti device
    // OLT rackmount lain di pack ini.
    uHeight: 1,
    // §8.1 V (us.hitrontech.com/wp-content/uploads/2023/10/DS-NOVA2208.pdf,
    // diunduh + pdftotext langsung): "Dimensions: 250mm(W)x44.5mm(H)x300mm(D)".
    chassisMm: { widthMm: 250, depthMm: 300 },
    front: {
      portZones: [
        {
          ports: [{ type: 'pon', count: 1, label: '10G-EPON/XG-PON/XGS-PON selectable' }],
          rows: 1,
          align: 'left',
          widthFraction: 0.14,
        },
        {
          ports: [{ type: 'rj45', count: 1, label: 'Uplink 1/2.5/5/10GBASE-T' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.1,
        },
        {
          ports: [{ type: 'rj45', count: 8, label: 'LAN 100M/1G/2.5GBASE-T' }],
          rows: 2,
          align: 'fill',
        },
        // 8x FXS RJ-11 — jumlah terbanyak di batch ini — research/
        // 3d-device-specs-onu.md §4/§gap-1, us.hitrontech.com PDF resmi (V).
        {
          ports: [{ type: 'fxs', count: 8, label: 'FXS' }],
          rows: 2,
          align: 'right',
          widthFraction: 0.22,
        },
      ],
      // V (PDF resmi, bagian "Mechanical") — 4 LED generik tanpa breakdown
      // per-port. Warna derived (tak ada kolom warna di datasheet).
      leds: [
        { label: 'Power', color: 'green', position: 'left' },
        { label: 'Alarm', color: 'red', position: 'left' },
        { label: 'Link', color: 'green', position: 'left' },
        { label: 'Activity', color: 'amber', position: 'left' },
      ],
    },
    rear: {
      blocks: [{ type: 'iec-inlet', count: 1 }], // V: PSU internal IEC320-C14, 36W
    },
    brand: { accent: '#8A8A86', chassis: '#E8E8E6', label: 'Hitron', badge: 'stripe' },
  },

  // ── Actiontec XG-99M (desktop/wall ONU) ─────────────────────────────────
  {
    slug: 'actiontec-xg-99m',
    manufacturer: 'Actiontec Electronics',
    model: 'XG-99M',
    uHeight: 1, // shelf/desktop-or-wall di rak NetGeo, bukan RU vendor ("Desktop mounting & wall mounting" eksplisit, V).
    rackMounted: false,
    // §8.1 V (PDF resmi via Wayback Machine snapshot 2024-12-03 — URL live
    // newserv.actiontec.com connection-refused saat diakses langsung, bukan
    // bukti dokumen hilang): "208mm x 150mm x 35mm(W x D x H)".
    chassisMm: { widthMm: 208, depthMm: 150 },
    front: {
      portZones: [
        {
          ports: [{ type: 'pon', count: 1, label: 'XGS-PON' }],
          rows: 1,
          align: 'left',
          widthFraction: 0.2,
        },
        {
          ports: [
            { type: 'rj45', count: 1, label: '10G Base-T' },
            { type: 'rj45', count: 1, label: '1G Base-T' },
          ],
          rows: 1,
          align: 'fill',
        },
        // Hingga 2x FXS RJ-11 — research/3d-device-specs-onu.md §6/§gap-1,
        // PDF resmi via Wayback Machine (V). 1x interface MoCA masih tidak
        // direpresentasikan — tidak ada PortType yang cocok (§gap-3).
        {
          ports: [{ type: 'fxs', count: 2, label: 'FXS' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.12,
        },
      ],
      // V, baru ditemukan sesi riset ini (tidak ada di pass sebelumnya) —
      // 7 label terbanyak di batch ini. Warna derived (datasheet hanya label).
      leds: [
        { label: 'POWER', color: 'green', position: 'left' },
        { label: 'OPTICAL', color: 'green', position: 'left' },
        { label: 'LAN', color: 'green', position: 'left' },
        { label: 'UPDATE', color: 'amber', position: 'left' },
        { label: 'ALARM', color: 'red', position: 'left' },
        { label: 'POTS', color: 'green', position: 'left' },
        { label: 'MOCA', color: 'blue', position: 'left' },
      ],
    },
    rear: {
      blocks: [{ type: 'psu-slot', count: 1 }], // adaptor eksternal +16V, <18W
    },
    brand: { accent: '#87877F', chassis: '#EAEAE8', label: 'Actiontec', badge: 'stripe' },
  },

  // ── Vantiva FXA530Z / platform N670 (desktop/wall ONU) ──────────────────
  {
    slug: 'vantiva-fxa530z',
    manufacturer: 'Vantiva',
    model: 'FXA530Z (N670)',
    uHeight: 1, // shelf/desktop-or-wall di rak NetGeo, bukan RU vendor.
    // §8.1 V(2nd) — konten jelas terbitan Vantiva (footer platform "N670")
    // tapi hosting mirror distributor amt.com, bukan domain vantiva.com
    // langsung (pola sama [[3d-device-specs-firewall]] §3/§4): "148mm W x
    // 105mm D x 40.75mm H".
    chassisMm: { widthMm: 148, depthMm: 105 },
    front: {
      portZones: [
        {
          // Data-only, sengaja tanpa WiFi (arsitektur access+WiFi terpisah).
          ports: [{ type: 'pon', count: 1, label: 'XGS-PON' }],
          rows: 1,
          align: 'left',
          widthFraction: 0.3,
        },
        {
          ports: [{ type: 'rj45', count: 1, label: '10G RJ45 auto-sensing' }],
          rows: 1,
          align: 'fill',
        },
      ],
      // V(2nd) — datasheet: "Front: Power, PON, LAN. Rear: Ethernet
      // Link/Speed" — device ini punya LED di dua panel berbeda; LED rear
      // dimodelkan di rear.blocks led-group (lihat pola juniper-qfx5120-48y
      // di atas). Warna derived (tak ada kolom warna).
      leds: [
        { label: 'Power', color: 'green', position: 'left' },
        { label: 'PON', color: 'green', position: 'left' },
        { label: 'LAN', color: 'green', position: 'left' },
      ],
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 1 }, // adaptor eksternal 12VDC/1A
        {
          type: 'led-group',
          leds: [{ label: 'Ethernet Link/Speed', color: 'green', position: 'left' }],
        },
      ],
    },
    brand: { accent: '#84847C', chassis: '#F5F5F3', label: 'Vantiva', badge: 'stripe' },
  },

  // ── Humax BGW320-500 (AT&T-branded, desktop tower ONU) ──────────────────
  {
    slug: 'humax-bgw320-500',
    // Manufacturer = Humax (dibuat/di-file Humax per FCC grantee O6Z) —
    // device ini dijual/dipasarkan berbranding AT&T, TIDAK disembunyikan:
    // lihat datasheet_note pack JSON untuk detail branding AT&T.
    manufacturer: 'Humax',
    model: 'BGW320-500',
    uHeight: 1, // shelf/desktop tower vertikal di rak NetGeo, bukan RU vendor.
    // §8.1 V(2nd) via FCC filing (dokumen asli Humax dari FCC ID O6ZBGW320,
    // bukan paraphrase pihak ketiga — didownload via redirect fccid.io ke
    // mirror PDF manual 30 halaman): lebar 200mm x kedalaman 100mm (tinggi
    // 188/191mm terpisah).
    chassisMm: { widthMm: 200, depthMm: 100 },
    front: {
      portZones: [
        {
          // V: 1x PON (cage SFP/SFP+) + 1x RJ45 WAN — device ini punya dua
          // opsi uplink fisik berbeda (optik dan tembaga).
          ports: [
            { type: 'pon', count: 1, label: 'WAN optical (SFP/SFP+ cage)' },
            { type: 'rj45', count: 1, label: 'WAN copper' },
          ],
          rows: 1,
          align: 'left',
          widthFraction: 0.3,
        },
        {
          ports: [
            { type: 'rj45', count: 3, label: 'LAN 1G' },
            { type: 'rj45', count: 1, label: 'LAN 2.5/5G' },
          ],
          rows: 1,
          align: 'fill',
        },
        // 1x FXS RJ-11 — research/3d-device-specs-onu.md §7/§gap-1, FCC
        // filing O6ZBGW320 (V(2nd)).
        {
          ports: [{ type: 'fxs', count: 1, label: 'FXS' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.06,
        },
        {
          ports: [{ type: 'usb', count: 1 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.08,
        },
      ],
      // CATATAN JUJUR: dokumen riset (research/3d-device-specs-onu.md) hanya
      // menyisakan baris ringkasan untuk SKU ini ("Service/WPS/PowerJack/
      // Ethernet, warna+state penuh V") — bagian riset detail per-SKU untuk
      // Humax hilang dari catatan sumber (gap di dokumen sumber itu sendiri,
      // BUKAN dikarang di sini). 4 label kategori dipakai apa adanya
      // ("PowerJack" ditafsirkan sbg LED Power di dekat jack) tapi
      // warna/state SEBENARNYA tidak tersimpan di catatan — ditandai derived
      // di sini meski catatan sumber mengklaim "penuh V" untuk warna,
      // karena nilai aktualnya tidak bisa dikutip ulang dari ringkasan saja.
      leds: [
        { label: 'Service', color: 'green', position: 'left' },
        { label: 'WPS', color: 'amber', position: 'left' },
        { label: 'Power', color: 'green', position: 'left' },
        { label: 'Ethernet', color: 'green', position: 'left' },
      ],
    },
    rear: {
      blocks: [{ type: 'psu-slot', count: 1 }],
    },
    // brand.chassis derived — tidak ada foto produk diverifikasi sesi ini
    // (bagian riset Humax hilang, lihat catatan di atas); netral abu umum.
    brand: { accent: '#7D7D77', chassis: '#EFEFEC', label: 'Humax', badge: 'stripe' },
  },

  // ── Askey RTF6105VW (desktop ONU, data paling parsial di batch) ─────────
  {
    slug: 'askey-rtf6105vw',
    manufacturer: 'Askey Computer Corp.',
    model: 'RTF6105VW',
    uHeight: 1, // UI shelf allocation only; the vendor calls this a desktop HGU and publishes no RU.
    // §8.1 chassisMm DIHILANGKAN (UNVERIFIED) — 4 jalur pencarian buntu
    // sesi riset: (1) PDF datasheet resmi askey.com.tw tak punya tabel
    // dimensi, (2) probe FCC ID grantee H8N pola H8NRTF6105VW 404, (3)
    // database ANATEL Brazil tak punya entri RTF6105VW spesifik (model
    // Askey lain ada), (4) forum Movistar hanya deskripsi kualitatif tanpa
    // angka. Tidak ditebak — preseden barracuda-cloudgen-f400 &
    // calix-axos-e7-2 di atas. 3D builder pakai fallback generic body size.
    front: {
      portZones: [],
      // V visual inventory from the current official front photograph. The
      // photographed idle/off colours are not operating-state colours, so
      // neutral white is retained rather than inventing green/amber states.
      leds: [
        { label: 'TEL', color: 'white', position: 'left' },
        { label: '2.4G', color: 'white', position: 'left' },
        { label: '5G', color: 'white', position: 'left' },
        { label: 'WiFi', color: 'white', position: 'left' },
      ],
    },
    rear: {
      // Current official rear photograph resolves the PDF's duplicated rows:
      // one covered optical interface, four yellow GbE LAN, one grey 2.5GbE
      // LAN and one grey TEL/FXS. All data/service ports are on the rear.
      blocks: [
        {
          type: 'port-zone',
          portZone: {
            ports: [
              { type: 'pon', count: 1, label: '10G EPON / XGS-PON' },
              { type: 'rj45', count: 4, label: '1GbE LAN' },
              { type: 'rj45', count: 1, label: '2.5GbE LAN' },
              { type: 'fxs', count: 1, label: 'TEL' },
            ],
            rows: 1,
            align: 'fill',
          },
        },
        { type: 'psu-slot', count: 1 }, // external adapter, 12 VDC / 3.5 A
      ],
    },
    // V visual palette from Askey's official current gallery: off-white body,
    // medium-grey perimeter/rear shell and yellow 1GbE jack inserts.
    brand: { accent: '#8A8D8D', chassis: '#F2F2F0', label: 'Askey', badge: 'stripe' },
  },

  // ── Padtec Combiner 10Gb/s ODU-XC 8x2 G.709 (1U standalone OTN muxponder) ──
  {
    slug: 'padtec-combiner-10g-odu-xc',
    manufacturer: 'Padtec',
    model: 'Combiner 10Gb/s ODU-XC 8x2 G.709',
    uHeight: 1,
    // §8.1 V (manual teknis resmi Padtec REV 8, via filing regulator ANATEL
    // Brasil): "Largura [mm] 1U: 440", "Profundidade [mm] 1U: 242,4" — bukan
    // 482.6mm (19in penuh), jadi kemungkinan besar lebar body chassis asli.
    chassisMm: { widthMm: 440, depthMm: 242.4 },
    front: {
      portZones: [
        {
          // V jenis/jumlah (§4.2.7/4.2.8 manual); urutan kiri-kanan
          // UNVERIFIED (diagram panel depan tak ter-parse teks).
          ports: [{ type: 'sfp', count: 8, label: 'Client 1-8' }],
          rows: 1,
          align: 'fill',
        },
        {
          // V: 2x network OTU2 tunable C/L-band. Aproksimasi eksplisit ke
          // sfp+ — manual sebut modul bisa SFP atau XFP, kosakata target tak
          // punya XFP terpisah.
          ports: [{ type: 'sfp+', count: 2, label: 'OTU2 network' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.16,
        },
        {
          // interpretasi kami: port "GL" (Gerencia Local) -> console, BUKAN
          // label vendor eksplisit "console".
          ports: [{ type: 'console-rj45', count: 1, label: 'GL' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.07,
        },
        {
          // interpretasi kami: port "DCN" (remote mgmt network) -> mgmt,
          // BUKAN label vendor eksplisit "mgmt".
          ports: [{ type: 'mgmt-rj45', count: 1, label: 'DCN' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.07,
        },
      ],
      // V label+warna eksplisit (§4.2.11 manual) — satu-satunya SKU batch
      // ini dgn LED nama asli lengkap. Jumlah presisi LOS/LASEROFF OTU2
      // UNVERIFIED (1 gabungan atau 2 terpisah per port network) — grup jadi
      // satu label range spt konvensi LAN1-4 di entri lain.
      leds: [
        { label: 'POWER', color: 'green', position: 'left' },
        { label: 'LOS OTU2 1-2', color: 'red', position: 'left' },
        { label: 'LASER OFF OTU2 1-2', color: 'red', position: 'left' },
        { label: 'LOS Client 1-8', color: 'red', position: 'left' },
        { label: 'LASEROFF Client 1-8', color: 'red', position: 'left' },
      ],
    },
    rear: {
      // V (§4.2.9): -48VDC nominal (min -60V, maks -36V), single DC
      // terminal feed di belakang — tak ada redundansi disebutkan.
      blocks: [{ type: 'psu-slot', count: 1 }],
    },
    // brand: UNVERIFIED total — manual teknis berisi diagram/teks, tanpa foto
    // produk berwarna yang berhasil diperiksa. Abu netral placeholder.
    brand: { accent: '#707070', chassis: '#707070', label: 'Padtec', badge: 'stripe' },
  },

  // ── Ekinops EKINOPS360 C200HC (modular DWDM/OTN chassis, 2RU) ───────────
  {
    slug: 'ekinops-ekinops360-c200hc',
    manufacturer: 'Ekinops',
    model: 'EKINOPS360 C200HC',
    uHeight: 2,
    // §8.1 V (datasheet resmi V.12, 10/2025, via Wayback Machine — ekinops.com
    // 403 semua path langsung): "Width 442mm", "Depth 269mm (DC version)".
    // Bukan 482.6mm, jadi kemungkinan besar lebar body asli. Varian AC punya
    // depth beda (442mm) — tidak dimodelkan, SKU ini pakai versi DC.
    chassisMm: { widthMm: 442, depthMm: 269 },
    front: {
      // UNVERIFIED total, sengaja dibiarkan minimal — chassis modular murni
      // (6 slot service/photonic + 1 slot manajemen "any card-any slot"),
      // datasheet kartu manajemen PM_MNGT4-2 tak ditemukan (nol snapshot
      // Wayback). Foto produk resmi kualitatif menunjukkan kemungkinan
      // RJ45+USB di kartu manajemen TAPI riset eksplisit menandai itu TIDAK
      // dipakai sbg dasar PortSpec presisi — jangan mengarang jumlah/jenis.
      portZones: [
        {
          ports: [{ type: 'mgmt-rj45', count: 1, label: 'MGMT (PM_MNGT4-2 card, UNVERIFIED)' }],
          rows: 1,
          align: 'left',
          widthFraction: 0.12,
        },
      ],
      // UNVERIFIED — foto hanya beri indikator hijau tanpa label terbaca;
      // pola minimal generik dipakai (keputusan leader).
      leds: [{ label: 'PWR', color: 'green', position: 'left' }],
    },
    rear: {
      // V (tabel FEATURES datasheet): -48VDC atau opsi AC, 60W/72W kosong,
      // maks 500W. Redundansi PSU UNVERIFIED — pakai 1 sbg default minimal
      // alih-alih menebak.
      blocks: [{ type: 'psu-slot', count: 1 }],
    },
    // brand: derived dari foto produk resmi (Wayback) — body silver/abu
    // metalik anodized, aksen biru logo "EKINOPS" pada handle ejector kartu.
    brand: { accent: '#1B5FA8', chassis: '#B7BBC0', label: 'Ekinops', badge: 'stripe' },
  },

  // ── Fujitsu / 1Finity Americas 1FINITY T310 (transport blade, 1U) ───────
  {
    slug: 'fujitsu-1finity-t310',
    manufacturer: 'Fujitsu',
    model: '1FINITY T310',
    uHeight: 1,
    // §8.1 chassisMm DIHILANGKAN — satu-satunya angka lebar (483mm) adalah
    // "Dimensions H×W×D: 1.75 × 19 × 17.72in (44.4×483×450mm)", TAPI datasheet
    // resmi (via Wayback, snapshot 2021-02-28) SENDIRI eksplisit menyatakan
    // "W = 19in or 23in with mounting rails" — itu faceplate/rail, bukan body
    // (preseden Barracuda/Calix/DZS/Iskratel/Askey: field kosong lebih baik
    // drpd angka yang dibantah sumbernya sendiri). Depth 450mm juga
    // bersyarat ("<23.6in/600mm with fiber management"). 3D builder pakai
    // fallback generic body size.
    front: {
      portZones: [
        {
          // V jumlah/jenis (tabel "Line Optics"); form factor asli 2x
          // CFP2-ACO coherent — dipetakan qsfp28 sbg aproksimasi eksplisit,
          // CFP2 tak ada di union PortType. Urutan kiri-kanan UNVERIFIED.
          ports: [{ type: 'qsfp28', count: 2, label: 'Network (CFP2-ACO, aproksimasi)' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.14,
        },
        {
          // V: 20x client 10GbE/OC-192/OTU2/OTU2e, SFP+ SR/LR/ER.
          ports: [{ type: 'sfp+', count: 20, label: 'Client' }],
          rows: 2,
          align: 'fill',
        },
        {
          // V: "Local Management Port (LMP): 1x 10/100Mbps Ethernet RJ-45".
          ports: [{ type: 'mgmt-rj45', count: 1, label: 'LMP' }],
          rows: 1,
          align: 'left',
          widthFraction: 0.07,
        },
        {
          // V: "Management Port (LCN): 2x GbE SFP" — dipetakan sfp generik
          // meski fungsinya manajemen (bentuk fisik SFP).
          ports: [{ type: 'sfp', count: 2, label: 'LCN' }],
          rows: 1,
          align: 'left',
          widthFraction: 0.09,
        },
      ],
      // V untuk kategori nama (tabel "Base System": "Front LEDs: System
      // Status, Alarm Severity, and Port"), UNVERIFIED untuk rincian
      // jumlah/warna per kategori.
      leds: [
        { label: 'System Status', color: 'green', position: 'left' },
        { label: 'Alarm Severity', color: 'red', position: 'left' },
        { label: 'Port', color: 'green', position: 'left' },
      ],
    },
    rear: {
      // V (tabel Power): -48VDC nominal (-40V..-57V), dual-feed fixed DC PSU,
      // konsumsi 224W typical (satu-satunya SKU batch ini dgn angka typical
      // eksplisit terpisah dari maks).
      blocks: [{ type: 'psu-slot', count: 2 }],
    },
    // brand: UNVERIFIED total — datasheet PDF hanya diagram garis/ilustrasi
    // hitam-putih, tanpa foto produk berwarna.
    brand: { accent: '#707070', chassis: '#707070', label: 'Fujitsu', badge: 'stripe' },
  },

  // ── Adtran (eks-ADVA) FSP 3000 CloudConnect SH1R (modular OTN shelf, 1U) ─
  {
    slug: 'adtran-fsp3000-cloudconnect-sh1r',
    manufacturer: 'Adtran',
    model: 'FSP 3000 CloudConnect SH1R',
    uHeight: 1,
    // §8.1 V, DENGAN catatan resmi vendor: tabel "Dimensions (W x D x H):
    // 430mm x 540mm* x 1RU" — tanda bintang (*) di datasheet berarti "With
    // front cover" (footnote eksplisit halaman sama), jadi 540mm TERMASUK
    // front cover, bukan body polos-tanpa-cover. Lebar 430mm bukan 482.6mm,
    // jadi kemungkinan besar lebar body asli. Sumber: techgardens.com mirror
    // datasheet resmi ADVA 2017 (V(2nd), kop surat ADVA verbatim).
    chassisMm: { widthMm: 430, depthMm: 540 },
    front: {
      portZones: [
        {
          // V: kartu "Software-defined 400G transponder" (representatif, 1
          // dari 2 slot traffic) — 4x client 100GbE/OTU4 QSFP28.
          ports: [{ type: 'qsfp28', count: 4, label: 'Client (400G transponder card)' }],
          rows: 1,
          align: 'left',
          widthFraction: 0.24,
        },
        {
          // V jumlah; form factor pluggable UNVERIFIED utk sisi network kartu
          // ini (beda dari kartu lain yg eksplisit sebut QSFP28) — dipetakan
          // qsfp28 sbg estimasi konsisten kelas kecepatan.
          ports: [{ type: 'qsfp28', count: 2, label: 'Network DWDM (form factor UNVERIFIED)' }],
          rows: 1,
          align: 'left',
          widthFraction: 0.13,
        },
        {
          // V level platform; jumlah presisi per shelf UNVERIFIED (2 slot
          // manajemen redundan bisa berarti port ini 1x atau 2x).
          ports: [{ type: 'mgmt-rj45', count: 1, label: 'Mgmt (GUI/CLI/SNMP)' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.08,
        },
        {
          ports: [{ type: 'console-rj45', count: 1, label: 'Serial CLI' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.07,
        },
      ],
      // UNVERIFIED total — datasheet 5 halaman (teknis+platform) sama sekali
      // tak sebut kata "LED"/"indicator". Pola minimal generik (keputusan
      // leader).
      leds: [{ label: 'PWR', color: 'green', position: 'left' }],
    },
    rear: {
      // V (shelf SH1R spesifik): "Typical/maximum power: 380W/460W", AC/DC
      // redundant PSU.
      blocks: [{ type: 'psu-slot', count: 2 }],
    },
    // brand: UNVERIFIED total — tak ada foto produk berwarna diperiksa sesi
    // ini (produk legacy ADVA, warna korporat aktual belum dipastikan sama
    // dgn brand Adtran router lain di pack OLT).
    brand: { accent: '#707070', chassis: '#707070', label: 'Adtran', badge: 'stripe' },
  },

  // ── Batch wireless-AP (Sesi riset 2026-09-06, research/3d-device-specs-wireless-ap.md) ──
  // Semua 7 SKU: ceiling/wall-mount, BUKAN rackmount. uHeight: 1 adalah
  // penempatan shelf di rak NetGeo (keputusan leader), bukan RU vendor.
  // Tak satu pun dari 7 SKU ini punya konektor antena eksternal (semua
  // internal built-in) — gap kosakata RP-SMA/N-type dari research tidak
  // terpakai batch ini.

  // ── Grandstream Networks GWN7660 ─────────────────────────────────────────
  {
    slug: 'grandstream-gwn7660',
    manufacturer: 'Grandstream Networks',
    model: 'GWN7660',
    uHeight: 1,
    // §8.1 V (grandstream.com datasheet resmi GWN7660 rev 3.2023.05,
    // pdftotext): "Unit Dimension: 180.4mmx180.4mmx40.8mm" — device bundar,
    // vendor memberi W=D identik (bukan diameter tunggal eksplisit, tapi
    // bentuk bundar dikonfirmasi dari foto produk resmi).
    chassisMm: { widthMm: 180.4, depthMm: 180.4 },
    front: {
      portZones: [
        {
          // V, user manual resmi Table 14: "NET/PoE" 10/100/1000Mbps,
          // menerima PoE/PoE+ 802.3af/at.
          ports: [{ type: 'rj45', count: 1, label: 'NET/PoE', poe: true }],
          rows: 1,
          align: 'left',
          widthFraction: 0.4,
        },
        {
          // V: "NET" 10/100/1000Mbps ke router/AP lain, bukan PoE-in.
          ports: [{ type: 'rj45', count: 1, label: 'NET' }],
          rows: 1,
          align: 'fill',
        },
      ],
      // V (user manual Table 15 "LED Patterns", family-wide GWN76XX): 3
      // tri-color LED (device tracking/status), pattern lengkap: OFF ·
      // blinking green (FW update) · solid green (update sukses) ·
      // blinking red (factory reset) · solid red (update gagal) · solid
      // purple (belum diprovisioning) · blinking blue (provisioning) ·
      // solid blue (provisioned) · blinking white (locate AP) · yellow
      // (mesh disconnect). `Led.color` sekarang punya 'purple'/'yellow'
      // (ditambahkan batch router 2026-09-06) — 3 entri di bawah dikoreksi
      // ke warna asli vendor: not-provisioned (purple), provisioned (blue),
      // mesh-disconnect (yellow).
      leds: [
        { label: 'Status (not-provisioned)', color: 'purple', position: 'left' },
        { label: 'Status (provisioned)', color: 'blue', position: 'left' },
        { label: 'Status (mesh disconnect)', color: 'yellow', position: 'left' },
      ],
    },
    rear: {
      blocks: [{ type: 'psu-slot', count: 1 }], // PoE-in via NET/PoE, tanpa PSU/AC input terpisah
    },
    // brand: derived, low-confidence — tak ada inspeksi foto produk detail
    // sesi riset ini; AP ceiling putih polos khas kelas ini.
    brand: { accent: '#C7C7C5', chassis: '#F2F2F0', label: 'Grandstream', badge: 'stripe' },
  },

  // ── EnGenius Technologies ECW230 ─────────────────────────────────────────
  {
    slug: 'engenius-ecw230',
    manufacturer: 'EnGenius',
    model: 'ECW230',
    uHeight: 1,
    // §8.1 V, dari PDF resmi engeniustech.com/.../ECW230-Datasheet.pdf (doc
    // v1.1 09212023): "Dimensions: 205 x 205 x 33.2 mm". Catatan diskrepansi
    // jujur: halaman toko resmi store.engeniustech.com menyebut 210x210mm
    // (height identik 33.2mm) — PDF datasheet dipakai sbg acuan (dokumen
    // teknis versi-terkontrol vs halaman marketing), diskrepansi 5mm dicatat
    // apa adanya, bukan dirujuk ganda.
    chassisMm: { widthMm: 205, depthMm: 205 },
    front: {
      portZones: [
        {
          // V, PDF resmi "Physical Interfaces": satu-satunya port jaringan,
          // 2.5GbE, menerima PoE+ 802.3at.
          ports: [{ type: 'rj45', count: 1, label: '2.5GE (PoE+)', poe: true }],
          rows: 1,
          align: 'fill',
        },
      ],
      // V nama LED (PDF resmi daftar "LED indicators": Power/LAN/2.4GHz/
      // 5GHz, 4 LED terpisah) — warna/pola nyala per-LED TIDAK dirinci di
      // datasheet ini (gap, bukan ditebak). Warna 'white' di bawah adalah
      // placeholder UNVERIFIED, konsisten pola batch server (Inspur/QCT UID).
      leds: [
        { label: 'Power', color: 'white', position: 'left' },
        { label: 'LAN', color: 'white', position: 'left' },
        { label: '2.4GHz', color: 'white', position: 'left' },
        { label: '5GHz', color: 'white', position: 'left' },
      ],
    },
    rear: {
      blocks: [{ type: 'psu-slot', count: 1 }], // PoE-in atau adapter 12VDC/2A opsional
    },
    // brand: derived, low-confidence — tak ada inspeksi foto produk detail
    // sesi riset ini.
    brand: { accent: '#C7C7C5', chassis: '#F5F5F3', label: 'EnGenius', badge: 'stripe' },
  },

  // ── Araknis Networks (Snap One) AN-520-AP-I ──────────────────────────────
  {
    slug: 'araknis-an-520-ap-i',
    manufacturer: 'Araknis Networks',
    model: 'AN-520-AP-I',
    uHeight: 1,
    // §8.1 V, datasheet resmi snapav.com AN-520-AP-I_Datasheet_Final.pdf:
    // "Physical Size: 7.33in x 7.33in x 1.56in — 18.61cm x 18.61cm x 3.95cm"
    // (device bundar, diameter). Mapping W=D=186.1mm apa adanya.
    chassisMm: { widthMm: 186.1, depthMm: 186.1 },
    front: {
      portZones: [
        {
          // V, datasheet: "2.5G BASE-T Ethernet". PoE 802.3af/at diterima
          // pada "salah satu" RJ45 — datasheet tak merinci port persis mana,
          // dipetakan ke port 2.5G ini sbg asumsi paling umum (uplink lebih
          // cepat = PoE-in), bukan klaim vendor eksplisit per-port.
          ports: [{ type: 'rj45', count: 1, label: '2.5G BASE-T', poe: true }],
          rows: 1,
          align: 'left',
          widthFraction: 0.5,
        },
        {
          ports: [{ type: 'rj45', count: 1, label: '1G BASE-T' }],
          rows: 1,
          align: 'fill',
        },
      ],
      // LED — V UNTUK MODEL SIBLING OUTDOOR AN-520-AP-O (installation guide
      // resmi help.snapone.com), TIDAK dikonfirmasi identik untuk AN-520-AP-I
      // (indoor) karena installation guide -I sendiri gagal diakses sesi
      // riset. Dicatat apa adanya, bukan diklaim identik. State "heater
      // aktif" pada sumber -O sengaja dihilangkan (spesifik outdoor, -I tak
      // punya heater).
      leds: [
        { label: 'Power (from the -O sibling, see comment)', color: 'blue', position: 'left' },
        { label: 'Radio 2.4/5GHz (from the -O sibling, see comment)', color: 'blue', position: 'left' },
        { label: 'LAN1/LAN2 (from the -O sibling, see comment)', color: 'blue', position: 'left' },
      ],
    },
    rear: {
      blocks: [{ type: 'psu-slot', count: 1 }], // PoE 802.3af/at atau DC 12V/3A adapter
    },
    // brand: derived, low-confidence — tak ada inspeksi foto produk detail
    // sesi riset ini.
    brand: { accent: '#C7C7C5', chassis: '#F0F0EE', label: 'Araknis Networks', badge: 'stripe' },
  },

  // ── Cambium Networks XV3-8 ────────────────────────────────────────────────
  {
    slug: 'cambium-xv3-8',
    manufacturer: 'Cambium Networks',
    model: 'XV3-8',
    uHeight: 1,
    // §8.1 V, PDF resmi brandcentral.cambiumnetworks.com XV3-8 Data Sheet:
    // "Dimensions: 235 mm x 235 mm x 42 mm". Dua angka identik (235x235) —
    // kemungkinan body persegi (bukan bundar spt Grandstream/EnGenius/
    // Araknis di atas), bentuk fisik pasti belum dikonfirmasi lewat foto.
    chassisMm: { widthMm: 235, depthMm: 235 },
    front: {
      portZones: [
        {
          // V, PDF resmi: "IEEE 802.3bz 100/1000/2500/5000 Mbps" — dicatat
          // apa adanya dari sumber (802.3bz standar resminya mentok 2.5/5G,
          // tapi PDF menyebut rentang hingga 5000Mbps).
          ports: [{ type: 'rj45', count: 1, label: '802.3bz multi-gig', poe: true }],
          rows: 1,
          align: 'left',
          widthFraction: 0.4,
        },
        {
          ports: [{ type: 'rj45', count: 1, label: '802.3 GbE' }],
          rows: 1,
          align: 'left',
          widthFraction: 0.35,
        },
        {
          ports: [{ type: 'usb', count: 1, label: 'USB 3.0' }],
          rows: 1,
          align: 'fill',
        },
      ],
      // V nama saja ("Multi-color status LEDs") — jumlah/pola warna per-
      // status TIDAK dirinci, gap sama dgn QCT/Inspur di batch server. Warna
      // 'white' = placeholder UNVERIFIED.
      leds: [{ label: 'Status (multi-color, nama saja)', color: 'white', position: 'left' }],
    },
    rear: {
      blocks: [{ type: 'psu-slot', count: 1 }], // PoE 802.3bt (35W maks) / 802.3at / 12VDC adapter
    },
    // brand: derived, low-confidence — aksen teal khas logo Cambium
    // (#00A99D), body putih polos, belum dikonfirmasi ke foto produk aktual.
    brand: { accent: '#00A99D', chassis: '#F4F4F2', label: 'Cambium Networks', badge: 'stripe' },
  },

  // ── Hikvision DS-3WAP622E-SI ──────────────────────────────────────────────
  {
    slug: 'hikvision-ds-3wap622e-si',
    manufacturer: 'Hikvision',
    model: 'DS-3WAP622E-SI',
    // Ceiling/wall/desktop unit, not rack mounted: 0 RU, matches pack ru 0
    // (corrected 2026-10-10 from 1).
    uHeight: 0,
    // §8.1 V, datasheet resmi via arsip Wayback Machine (assets.hikvision.com,
    // akses langsung 403/S3 AccessDenied — konten tetap terbitan Hikvision):
    // "Product Dimensions (W x H x D): 220 mm x 220 mm x 39 mm".
    chassisMm: { widthMm: 220, depthMm: 220 },
    front: {
      portZones: [
        {
          // V, datasheet resmi: satu-satunya port jaringan, 2.5GbE, PoE
          // 802.3af/at input (atau DC 12V/1.5A alternatif).
          ports: [{ type: 'rj45', count: 1, label: '2.5GE uplink', poe: true }],
          rows: 1,
          align: 'fill',
        },
      ],
      // V palet warna saja: "LED Indicator: Yellow/green/blue for different
      // working states, flashing mode" — jumlah LED fisik & pemetaan warna-
      // ke-state TIDAK dirinci (lebih generik dari tabel Grandstream/Araknis
      // di atas). `Led.color` sekarang punya 'yellow' (ditambahkan batch
      // router 2026-09-06) — dikoreksi ke warna asli vendor; representasi
      // dipilih 'yellow' sebagai LED status utama, palet lengkap (kuning/
      // hijau/biru) tetap dicatat di komentar ini.
      leds: [{ label: 'Status (yellow/green/blue palette, patterns not detailed)', color: 'yellow', position: 'left' }],
    },
    rear: {
      blocks: [{ type: 'psu-slot', count: 1 }], // PoE 802.3af/at atau DC 12V/1.5A adapter
    },
    // brand: derived, low-confidence — tak ada inspeksi foto produk detail
    // sesi riset ini.
    brand: { accent: '#C7C7C5', chassis: '#F3F3F1', label: 'Hikvision', badge: 'stripe' },
  },

  // ── Peplink (Pepwave) AP One AX ───────────────────────────────────────────
  {
    slug: 'peplink-ap-one-ax',
    manufacturer: 'Peplink',
    model: 'AP One AX',
    uHeight: 1,
    // §8.1 V, datasheet resmi download.peplink.com/resources/
    // pepwave_ap_one_ax_datasheet.pdf: "Dimensions: 8.1 x 8.1 x 1.3 inches —
    // 205 x 205 x 32 mm".
    chassisMm: { widthMm: 205, depthMm: 205 },
    front: {
      portZones: [
        {
          // V, datasheet resmi: satu-satunya port jaringan, 2.5GbE,
          // menerima PoE 802.3at (injector dijual terpisah) atau DC jack
          // 12V alternatif.
          ports: [{ type: 'rj45', count: 1, label: '2.5GE (PoE 802.3at via injector)', poe: true }],
          rows: 1,
          align: 'fill',
        },
      ],
      // V label+warna lengkap per-LED, user manual resmi v3.9.0 bagian
      // "4.3 AP One AX" (tabel spesifik model ini, bukan digeneralisasi dari
      // model AP One lain di dokumen yang sama) — satu-satunya LED table
      // "full V" di batch ini selain Grandstream.
      leds: [
        { label: 'Power', color: 'blue', position: 'left' },
        { label: 'Status', color: 'blue', position: 'left' },
        { label: 'Ethernet Port', color: 'blue', position: 'left' },
        { label: 'Wi-Fi', color: 'blue', position: 'left' },
      ],
    },
    rear: {
      blocks: [{ type: 'psu-slot', count: 1 }], // PoE 802.3at (injector terpisah) atau AC adapter 12V/2.5A
    },
    // brand: derived, low-confidence — tak ada inspeksi foto produk detail
    // sesi riset ini.
    brand: { accent: '#C7C7C5', chassis: '#F2F2F0', label: 'Peplink', badge: 'stripe' },
  },

  // ── Tenda i27 ─────────────────────────────────────────────────────────────
  {
    slug: 'tenda-i27',
    manufacturer: 'Tenda',
    model: 'i27',
    uHeight: 1,
    // §8.1 V, datasheet resmi static.tenda.com.cn/.../i27V1.0_Datasheet.pdf:
    // "Dimension: φ176*43.5mm" — vendor memberi DIAMETER eksplisit (φ),
    // bukan width x depth terpisah. widthMm=depthMm=176 di bawah adalah
    // pemetaan `derived` kita ke skema chassisMm persegi, BUKAN pengukuran
    // vendor dua-sumbu terpisah (beda dari Grandstream/EnGenius/Araknis/
    // Cambium/Hikvision di atas yang semuanya sudah W×D dua-angka vendor).
    chassisMm: { widthMm: 176, depthMm: 176 },
    front: {
      portZones: [
        {
          // V, datasheet resmi "Hardware Specifications": satu-satunya port
          // jaringan, GbE, menerima PoE.
          ports: [{ type: 'rj45', count: 1, label: 'Ethernet (PoE)', poe: true }],
          rows: 1,
          align: 'fill',
        },
      ],
      // V nama saja: "LED indicator: 1*SYS" — satu LED sistem tunggal,
      // warna/pola nyala TIDAK dirinci. 'white' = placeholder UNVERIFIED.
      leds: [{ label: 'SYS', color: 'white', position: 'left' }],
    },
    rear: {
      blocks: [{ type: 'psu-slot', count: 1 }], // PoE 802.3af atau 48V/0.8A Passive PoE
    },
    // brand: derived, low-confidence — tak ada inspeksi foto produk detail
    // sesi riset ini.
    brand: { accent: '#C7C7C5', chassis: '#F4F4F2', label: 'Tenda', badge: 'stripe' },
  },

  // ── Batch router (Sesi riset 2026-09-06, research/3d-device-specs-router.md) ──
  // 5 SKU chassisMm V dari sumber primer vendor; H3C dan Ruijie sengaja
  // dikecualikan (masih V(2nd)/belum layak, keputusan leader). Edgecore
  // AS7726-32X JUGA dikecualikan dari batch ini (koreksi leader
  // 2026-09-06): SKU sama dipilih batch switch (data-center ToR 32x100G),
  // dikonversi ke pack `switches`, bukan `routers`, untuk hindari duplikat
  // lintas-kategori.

  // ── DrayTek Vigor 3912 ────────────────────────────────────────────────────
  {
    slug: 'draytek-vigor-3912',
    manufacturer: 'DrayTek',
    model: 'Vigor 3912',
    uHeight: 1,
    // V (DrayTek product page): 443 x 285 x 45 mm; literal 1U is UNVERIFIED.
    chassisMm: { widthMm: 443, depthMm: 285 },
    front: {
      portZones: [
        {
          ports: [
            { type: 'usb', count: 2 },
            { type: 'console-rj45', count: 1 },
          ],
          rows: 1,
          align: 'left',
          widthFraction: 0.16,
        },
        {
          // P1-P2, switchable WAN/LAN 10G/1G.
          ports: [{ type: 'sfp+', count: 2, label: 'P1-P2' }],
          rows: 1,
          align: 'fill',
        },
        {
          // P3-P12: 2x 2.5GBase-T + 8x GbE, semua RJ45, switchable WAN/LAN.
          ports: [{ type: 'rj45', count: 10, label: 'P3-P12' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.5,
        },
      ],
      // V, Quick Start Guide resmi.
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'ACT', color: 'green', position: 'left' },
      ],
    },
    rear: {
      // The vendor publishes the AC input but not PSU construction or redundancy.
      blocks: [{ type: 'iec-inlet' }],
    },
    // brand: derived — DrayTek belum ada foto produk detail diperiksa pass ini.
    brand: { accent: '#D0021B', chassis: '#E8E8E8', label: 'DrayTek', badge: 'stripe' },
  },

  // ── TP-Link (Omada) ER8411 ────────────────────────────────────────────────
  {
    slug: 'tplink-omada-er8411',
    manufacturer: 'TP-Link',
    model: 'Omada ER8411',
    uHeight: 1,
    // §8.1 V (datasheet resmi TP-Link): 440x220x44mm, chassis body.
    chassisMm: { widthMm: 440, depthMm: 220 },
    front: {
      portZones: [
        {
          ports: [
            { type: 'usb', count: 2 }, // USB1 (LTE) + USB2 (storage)
            // UNVERIFIED tipe fisik (RJ45 vs USB-C) — Installation Guide
            // resmi hanya menyebut label "Console" tanpa spesifikasi bentuk
            // (research §2.A). console-rj45 dipilih sebagai asumsi paling
            // masuk akal (mayoritas gateway rackmount kelas ini pakai RJ45
            // console), BUKAN V.
            { type: 'console-rj45', count: 1 },
          ],
          rows: 1,
          align: 'left',
          widthFraction: 0.18,
        },
        {
          // Port1-2 SFP+ WAN/WAN-LAN 10G, Port3 SFP WAN/LAN 1G.
          ports: [
            { type: 'sfp+', count: 2, label: 'Port1-2' },
            { type: 'sfp', count: 1, label: 'Port3' },
          ],
          rows: 1,
          align: 'fill',
        },
        {
          ports: [{ type: 'rj45', count: 8, label: 'Port4-11' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.4,
        },
      ],
      // V, Installation Guide resmi.
      leds: [
        { label: 'PWR1', color: 'green', position: 'left' },
        { label: 'PWR2', color: 'green', position: 'left' },
        { label: 'SYS', color: 'green', position: 'left' },
        { label: 'FAN', color: 'green', position: 'left' },
      ],
    },
    rear: {
      blocks: [{ type: 'iec-inlet', count: 2 }], // 2x fixed AC redundant, non hot-swap
    },
    // brand: derived — chassis hitam/abu gelap khas lini Omada.
    brand: { accent: '#2681FF', chassis: '#1A1A1A', label: 'TP-Link', badge: 'stripe' },
  },

  // ── UfiSpace S9600-72XC ───────────────────────────────────────────────────
  {
    slug: 'ufispace-s9600-72xc',
    manufacturer: 'UfiSpace',
    model: 'S9600-72XC',
    uHeight: 2,
    isFullDepth: true,
    // §8.1 V (datasheet resmi + Hardware Installation Guide resmi, dua
    // sumber angka identik): 436x609.6x87.7mm. CATATAN: tabel dimensi di
    // Installation Guide melabeli baris ini "S9701-82DC" (nama part
    // internal/ODM), bukan salah tempel — angka numerik identik dengan
    // datasheet marketing S9600-72XC (research §3.A).
    chassisMm: { widthMm: 436, depthMm: 609.6 },
    front: {
      portZones: [
        {
          // Isi & jumlah V; urutan visual kiri-kanan TIDAK terkonfirmasi
          // (diagram front panel adalah gambar, tidak ter-ekstrak sebagai
          // teks — research §3.A). Susunan di bawah = `derived`: blok
          // SFP28 besar di kiri, QSFP28 di kanan, klaster mgmt/console
          // terpisah.
          ports: [{ type: 'sfp28', count: 64, label: 'derived: order' }],
          rows: 2,
          align: 'fill',
        },
        {
          ports: [{ type: 'qsfp28', count: 8, label: 'derived: order' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.14,
        },
        {
          ports: [
            { type: 'sfp+', count: 2, label: 'MGMT' },
            { type: 'console-rj45', count: 1 },
            { type: 'console-usb', count: 1 },
            { type: 'mgmt-rj45', count: 1 },
            { type: 'usb', count: 1 },
          ],
          rows: 2,
          align: 'left',
          widthFraction: 0.14,
        },
      ],
      // V, Hardware Installation Guide resmi §Front Panel LED. Timing
      // SMB "1PPS"/"10MHz" (bukan LED) tak ada padanan union type — utang
      // kosakata, tidak direpresentasikan visual (research §3.A/gap).
      leds: [
        { label: 'SYNC', color: 'green', position: 'left' },
        { label: 'SYS', color: 'green', position: 'left' },
        { label: 'FAN', color: 'green', position: 'left' },
        { label: 'PS0', color: 'green', position: 'left' },
        { label: 'PS1', color: 'green', position: 'left' },
      ],
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 2 }, // 1+1 hot-swap, 1300W AC atau DC
        { type: 'fan-tray', count: 1 },
      ],
    },
    // brand: derived — UfiSpace produk B2B ODM tanpa identitas warna
    // konsumen; chassis abu-abu gelap standar rak telco 2U.
    brand: { accent: '#5A5A5A', chassis: '#2B2B2B', label: 'UfiSpace', badge: 'stripe' },
  },

  // ── Extreme Networks SLX 9740-40C ─────────────────────────────────────────
  {
    slug: 'extreme-slx-9740-40c',
    manufacturer: 'Extreme',
    model: 'SLX 9740-40C',
    // NOS: SLX-OS (proprietary Extreme) — tidak ada di union `Nos` (routers.ts
    // API types), diomit sebagaimana vendor proprietary lain di batch ini.
    uHeight: 1,
    isFullDepth: true,
    // §8.1 V (Hardware Installation Guide resmi §Weights and Physical
    // Dimensions): 450x640x43.1mm. 40C (1U) dipilih atas 80C (2U) sebagai
    // konfigurasi acuan (research §5).
    chassisMm: { widthMm: 450, depthMm: 640 },
    front: {
      portZones: [
        {
          // Item #2 Figure 1 resmi: 40x QSFP28 100GE/40GE. Pola
          // warna/behavior LED per-port QSFP28 detail UNVERIFIED (research §5).
          ports: [{ type: 'qsfp28', count: 40 }],
          rows: 2,
          align: 'fill',
        },
        {
          ports: [
            { type: 'mgmt-rj45', count: 1 },
            { type: 'usb', count: 1 },
            { type: 'console-rj45', count: 1 },
          ],
          rows: 1,
          align: 'right',
          widthFraction: 0.12,
        },
      ],
      // V, Hardware Installation Guide resmi §LED activity interpretation.
      leds: [
        { label: 'Power', color: 'green', position: 'left' },
        { label: 'Status', color: 'green', position: 'left' },
      ],
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 2 },
        { type: 'fan-tray', count: 6 },
      ],
    },
    // brand: derived — Extreme corporate identity ungu, chassis hitam standar.
    brand: { accent: '#66218A', chassis: '#1C1C1C', label: 'Extreme', badge: 'stripe' },
  },

  // ── Ubiquiti UniFi Dream Machine Pro (UDM-Pro) ────────────────────────────
  {
    slug: 'ubiquiti-udm-pro',
    manufacturer: 'Ubiquiti',
    model: 'UDM-Pro',
    uHeight: 1,
    // §8.1 V (Datasheet resmi Ubiquiti dl.ubnt.com/ds/udm-pro.pdf):
    // 442.4x285.6x43.7mm, chassis body (BUKAN 482,6mm lebar rail).
    chassisMm: { widthMm: 442.4, depthMm: 285.6 },
    front: {
      portZones: [
        {
          // Bay HDD 3,5" internal untuk UniFi Protect NVR — router dengan
          // drive bay, drive-lff dipakai sesuai keputusan leader.
          ports: [{ type: 'drive-lff', count: 1 }],
          rows: 1,
          align: 'left',
          widthFraction: 0.16,
        },
        {
          // LAN 8x GbE RJ45 + WAN 1x GbE RJ45; urutan pasti klaster kanan
          // tak terkonfirmasi ke sumber (research §6.A), isi/jumlah V.
          ports: [
            { type: 'rj45', count: 8, label: 'LAN' },
            { type: 'rj45', count: 1, label: 'WAN' },
          ],
          rows: 1,
          align: 'fill',
        },
        {
          ports: [
            { type: 'sfp+', count: 1, label: 'LAN' },
            { type: 'sfp+', count: 1, label: 'WAN' },
          ],
          rows: 1,
          align: 'right',
          widthFraction: 0.14,
        },
      ],
      // V, Datasheet resmi §LEDs.
      leds: [
        { label: 'Ethernet', color: 'green', position: 'left' },
        { label: 'SFP+', color: 'white', position: 'left' },
        { label: 'HDD', color: 'white', position: 'left' },
      ],
      hasLcd: true,
      lcdPos: 'left', // layar LCM touchscreen 1.3" — V, datasheet resmi
    },
    rear: {
      blocks: [{ type: 'iec-inlet' }], // internal AC/DC 50W, non-redundant fixed
    },
    // brand: derived — enclosure Aluminium CNC putih/abu terang khas UniFi
    // (bahan V dari datasheet), hex pasti derived.
    brand: { accent: '#0559C9', chassis: '#F5F5F5', label: 'Ubiquiti', badge: 'stripe' },
  },

  // ── D-Link DGS-3630-52PC ───────────────────────────────────────────────────
  {
    slug: 'dlink-dgs-3630-52pc',
    manufacturer: 'D-Link',
    model: 'DGS-3630-52PC',
    uHeight: 1,
    // §8.1 V (Hardware Installation Guide resmi media.dlink.eu): "441 mm (W)
    // x 380 mm (D) x 44 mm (H), 19-inch, 1 U" — chassis body, bukan lebar rail.
    chassisMm: { widthMm: 441, depthMm: 380 },
    front: {
      portZones: [
        {
          ports: [{ type: 'rj45', count: 44, poe: true }],
          // rows: 2 diasumsikan (pola umum 48-port dua baris) — jumlah/PoE V,
          // urutan piksel presisi UNVERIFIED (figure PDF tak terekstrak teks).
          rows: 2,
          align: 'fill',
        },
        {
          // 4 port combo RJ45/SFP (salah satu aktif per port) — TIDAK ada
          // tipe "combo" di kosakata PortType, direpresentasikan sebagai satu
          // port fisik sisi RJ45 dengan label COMBO (pola sama dgn Blok B
          // pack research), bukan digambar dua kali.
          ports: [{ type: 'rj45', count: 4, poe: true, label: 'COMBO' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.1,
        },
        {
          ports: [{ type: 'sfp+', count: 4 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.14,
        },
      ],
      // V lengkap warna, manual resmi §LED Indicators (depan).
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'CONSOLE', color: 'green', position: 'left' },
        { label: 'RPS', color: 'green', position: 'left' },
        { label: 'FAN ERR', color: 'red', position: 'left' },
      ],
      // Stack ID = 7-segment digit display (bukan LED tunggal), tidak ada
      // padanan di skema Led — diomit sesuai keputusan pola batch sebelumnya.
    },
    rear: {
      blocks: [
        {
          // Keputusan leader: mgmt/console DGS-3630 ada di REAR panel, V
          // eksplisit manual ("Rear Panel Components"): MGMT RJ45, 2x
          // console (RJ45 + mini-USB), alarm RJ45, USB 2.0. Alarm RJ45 tidak
          // punya padanan PortType, diomit (bukan port data).
          type: 'port-zone',
          portZone: {
            ports: [
              { type: 'mgmt-rj45', count: 1 },
              { type: 'console-rj45', count: 1 },
              { type: 'console-usb', count: 1 },
              { type: 'usb', count: 1 },
            ],
            rows: 1,
            align: 'left',
          },
        },
        { type: 'psu-slot', count: 1 }, // internal; RPS eksternal (DPS-700) opsional, tidak digambar
        { type: 'vent-grille' },
      ],
    },
    // brand: derived, low-confidence — belum ada inspeksi foto produk sesi
    // riset; D-Link umumnya hitam dgn aksen merah korporat.
    brand: { accent: '#CE181E', chassis: '#1B1B1B', label: 'D-Link', badge: 'stripe' },
  },

  // ── Netgear M4300-52G-PoE+ ─────────────────────────────────────────────────
  {
    slug: 'netgear-m4300-52g-poe-plus',
    manufacturer: 'Netgear',
    model: 'M4300-52G-PoE+',
    uHeight: 1,
    // §8.1 V (Data Sheet resmi downloads.netgear.com, tabel Dimensions):
    // 440x388x44mm — varian non-PoE seri sama punya depth beda (31cm vs
    // 38,8cm) membuktikan ini pengukuran body per-model, bukan lebar rak
    // generik dibulatkan.
    chassisMm: { widthMm: 440, depthMm: 388 },
    front: {
      portZones: [
        {
          ports: [{ type: 'console-usb', count: 1 }],
          rows: 1,
          align: 'left',
          widthFraction: 0.06,
        },
        {
          ports: [{ type: 'rj45', count: 48, poe: true }],
          // rows: 2 diasumsikan (pola umum), jumlah/PoE V — Manual Instalasi
          // resmi tidak menggambar baris fisik secara tekstual.
          rows: 2,
          align: 'fill',
        },
        {
          ports: [{ type: 'rj45', count: 2, label: '10G' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.08,
        },
        {
          ports: [{ type: 'sfp+', count: 2 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.08,
        },
        {
          // OOB 1G mgmt + USB 2.0 — V, ada di FRONT (bukan rear), beda dari
          // RS232 console yang ada di rear (lihat blok rear).
          ports: [
            { type: 'mgmt-rj45', count: 1 },
            { type: 'usb', count: 1 },
          ],
          rows: 1,
          align: 'right',
          widthFraction: 0.1,
        },
      ],
      // V lengkap warna, Hardware Installation Guide resmi Tabel 2.
      leds: [
        { label: 'PWR1', color: 'green', position: 'left' },
        { label: 'PWR2', color: 'green', position: 'left' },
        { label: 'FAN', color: 'green', position: 'left' },
        { label: 'MASTER', color: 'green', position: 'left' },
      ],
    },
    rear: {
      blocks: [
        {
          // RS232 console — V eksplisit "Back panel model": beda dari
          // console-usb depan.
          type: 'port-zone',
          portZone: {
            ports: [{ type: 'console-rj45', count: 1 }],
            rows: 1,
            align: 'left',
          },
        },
        { type: 'psu-slot', count: 2 }, // modular bay 1+2 (APS550W/1000W) + RPS interface
      ],
    },
    // brand: derived, low-confidence — tidak ada inspeksi foto produk sesi ini.
    brand: { accent: '#8DC63F', chassis: '#1A1A1A', label: 'Netgear', badge: 'stripe' },
  },

  // ── Zyxel XGS4600-52F ──────────────────────────────────────────────────────
  {
    slug: 'zyxel-xgs4600-52f',
    manufacturer: 'Zyxel',
    model: 'XGS4600-52F',
    uHeight: 1,
    // §8.1 V (halaman spesifikasi resmi zyxel.com via arsip Wayback):
    // "441 x 360 x 44" mm. Varian sekeluarga (32/32F: depth 270mm) beda
    // depth meski width sama — bukti width 441mm body asli.
    chassisMm: { widthMm: 441, depthMm: 360 },
    front: {
      portZones: [
        {
          // 48x SFP GIGABIT MURNI FIBER — BUKAN RJ45 (beda dari varian
          // -32/-32F combo di seri sama), V user guide resmi §3.1.
          ports: [{ type: 'sfp', count: 48 }],
          rows: 2,
          align: 'fill',
        },
        {
          ports: [{ type: 'sfp+', count: 4 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.14,
        },
        {
          // mgmt out-of-band RJ45 — V eksplisit ADA DI FRONT untuk model
          // -52F (beda dari console yang ada di rear untuk varian ini).
          ports: [{ type: 'mgmt-rj45', count: 1 }],
          rows: 1,
          align: 'left',
          widthFraction: 0.06,
        },
      ],
      // V lengkap warna, user guide resmi §3.3 Tabel 3.
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'PWR2', color: 'green', position: 'left' },
        { label: 'SYS', color: 'green', position: 'left' },
        { label: 'FAN', color: 'green', position: 'left' },
        { label: 'LOCATOR', color: 'blue', position: 'left' },
        { label: 'MASTER', color: 'green', position: 'left' },
      ],
    },
    rear: {
      blocks: [
        {
          // Console — V eksplisit ADA DI REAR untuk -52F (beda dari
          // -32/-32F yang consolenya di front — dicatat di research, jangan
          // disamakan antar-varian).
          type: 'port-zone',
          portZone: {
            ports: [{ type: 'console-rj45', count: 1 }],
            rows: 1,
            align: 'left',
          },
        },
        { type: 'psu-slot', count: 2 }, // dual PWR/PWR2 bay; posisi rear derived (konvensi umum, tak dinyatakan eksplisit)
      ],
    },
    // brand: derived, low-confidence — tidak ada inspeksi foto produk sesi ini.
    brand: { accent: '#EE7623', chassis: '#1C1C1E', label: 'Zyxel', badge: 'stripe' },
  },

  // ── Alcatel-Lucent Enterprise OmniSwitch OS6560-P48X4 ─────────────────────
  {
    slug: 'ale-os6560-p48x4',
    manufacturer: 'Alcatel-Lucent Enterprise',
    model: 'OmniSwitch OS6560-P48X4',
    uHeight: 1,
    // §8.1 V (Datasheet resmi al-enterprise.com, tabel "Gigabit product
    // matrix"): "Height 4.4cm, Width 44cm, Depth 35cm" — sama utk 5 varian
    // Gigabit seri ini.
    chassisMm: { widthMm: 440, depthMm: 350 },
    front: {
      portZones: [
        {
          ports: [{ type: 'rj45', count: 48, poe: true }],
          rows: 2,
          align: 'fill',
        },
        {
          ports: [{ type: 'sfp', count: 2 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.08,
        },
        {
          ports: [{ type: 'sfp+', count: 4 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.14,
        },
        {
          ports: [
            { type: 'usb', count: 1 },
            { type: 'console-rj45', count: 1 },
          ],
          rows: 1,
          align: 'left',
          widthFraction: 0.08,
        },
      ],
      // Jenis LED V (datasheet resmi), WARNA tidak dicantumkan (datasheet
      // marketing-tier, bukan Hardware User Guide) — hijau di sini derived,
      // bukan V, ditandai eksplisit sesuai keputusan leader.
      leds: [
        { label: 'System', color: 'green', position: 'left' }, // derived
        { label: 'PWR', color: 'green', position: 'left' }, // derived
        { label: 'VC', color: 'green', position: 'left' }, // derived
      ],
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 2 }, // 1 primer + 1 backup slide-in; posisi rear derived (konvensi umum PSU modular)
        { type: 'vent-grille' },
      ],
    },
    // brand: derived, low-confidence — tidak ada inspeksi foto produk sesi ini.
    brand: { accent: '#5C2D91', chassis: '#1B1B1D', label: 'Alcatel-Lucent Enterprise', badge: 'stripe' },
  },

  // ── RUCKUS ICX 8200-48P ────────────────────────────────────────────────────
  {
    slug: 'ruckus-icx8200-48p',
    manufacturer: 'RUCKUS',
    model: 'ICX 8200-48P',
    uHeight: 1,
    // V (current RUCKUS datasheet): 440 x 370 x 44 mm, 1U.
    chassisMm: { widthMm: 440, depthMm: 370 },
    front: {
      portZones: [
        {
          ports: [{ type: 'rj45', count: 48, poe: true }],
          rows: 2,
          align: 'fill',
        },
        {
          ports: [{ type: 'sfp28', count: 4 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.14,
        },
        {
          ports: [
            { type: 'mgmt-rj45', count: 1 },
            { type: 'console-usb', count: 1 }, // USB Type-C console
            { type: 'console-rj45', count: 1 },
            { type: 'usb', count: 1 },
          ],
          rows: 1,
          align: 'left',
          widthFraction: 0.14,
        },
      ],
      // V lengkap warna (System/Power), Hardware Installation Guide resmi
      // docs.ruckuswireless.com. Warna detail per-mode port-side (5-mode
      // status button) UNVERIFIED presisi, tidak digambar sebagai LED
      // terpisah di sini.
      leds: [
        { label: 'SYSTEM', color: 'green', position: 'left' },
        { label: 'POWER', color: 'green', position: 'left' },
      ],
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 1 }, // single integrated PSU 525W AC (C14 inlet)
        { type: 'vent-grille' },
      ],
    },
    // brand: derived, low-confidence — tidak ada inspeksi foto produk sesi ini.
    brand: { accent: '#8DC63F', chassis: '#1D1D1D', label: 'RUCKUS', badge: 'stripe' },
  },

  // ── Netberg Aurora 615 ─────────────────────────────────────────────────────
  {
    slug: 'netberg-aurora-615',
    manufacturer: 'Netberg',
    model: 'Aurora 615',
    // NOS: Open Network Linux / SONiC (ONIE) — tidak ada di union `Nos`
    // (routers.ts API types), diomit sebagaimana NOS proprietary/white-box
    // lain di batch ini (lihat extreme-slx-9740-40c).
    uHeight: 1,
    isFullDepth: true,
    // V (Netberg current product page): 470 x 440 x 44 mm D x W x H.
    chassisMm: { widthMm: 440, depthMm: 470 },
    front: {
      // Data port di FRONT (konvensi DC ToR standar) — V eksplisit figure
      // manual §3.2/3.3. Mgmt/console/USB ada di REAR (lihat blok rear),
      // BEDA dari kelima SKU access/aggregation lain di batch ini.
      portZones: [
        {
          ports: [{ type: 'sfp28', count: 48 }],
          rows: 2,
          align: 'fill',
        },
        {
          ports: [{ type: 'qsfp28', count: 8 }],
          rows: 1,
          align: 'right',
          widthFraction: 0.18,
        },
      ],
      // V lengkap warna, manual resmi Tabel 3.5. Health LED bi-color
      // hijau/merah — hijau (ready) dipakai sbg warna dominan di sini.
      leds: [{ label: 'HEALTH', color: 'green', position: 'left' }],
    },
    rear: {
      blocks: [
        { type: 'psu-slot', count: 2 }, // 1+1 redundant, 600W 80+ Platinum
        { type: 'fan-tray', count: 4 }, // N+1
        {
          // Keputusan leader: mgmt/console REAR (konvensi DC ToR) — V
          // eksplisit manual §3.4 Figure "Rear Panel".
          type: 'port-zone',
          portZone: {
            ports: [
              { type: 'mgmt-rj45', count: 1 },
              { type: 'console-rj45', count: 1 },
              { type: 'usb', count: 1 },
            ],
            rows: 1,
            align: 'left',
          },
        },
      ],
    },
    // brand: derived, low-confidence — white-box ODM Taiwan, tidak ada
    // inspeksi foto produk sesi ini.
    brand: { accent: '#3AA0FF', chassis: '#1C1C1E', label: 'Netberg', badge: 'stripe' },
  },

  // ── Edgecore AS7726-32X (DCS204) ───────────────────────────────────────────
  {
    slug: 'edgecore-as7726-32x',
    manufacturer: 'Edgecore',
    model: 'AS7726-32X',
    // NOS: ONIE-preloaded, kompatibel SONiC/open-source & komersial — tidak
    // ada di union `Nos`, diomit (pola sama dgn Netberg §di atas).
    uHeight: 1,
    isFullDepth: true,
    // §8.1 V (Datasheet resmi edge-core.com DCS204_AS7726-32X_DS_R07):
    // "Dimensions (WxHxD): 43.84 x 4.35 x 51.5 cm" → 438.4 x 515mm.
    // Batch ROUTER sempat memilih SKU sama, DIKELUARKAN dari situ atas
    // instruksi leader (ini switch DC ToR 32x100G, bukan router) — masuk
    // di sini, tidak duplikat lintas-kategori.
    chassisMm: { widthMm: 438.4, depthMm: 515 },
    front: {
      // V eksplisit, datasheet resmi edge-core.com: "All ports on front;
      // PSUs and fans accessible from rear" — mgmt-rj45/sfp+-mgmt/console/
      // usb SEMUA ada di FRONT bersama data port, hanya PSU+fan yang rear.
      portZones: [
        {
          ports: [{ type: 'qsfp28', count: 32 }],
          rows: 2,
          align: 'fill',
        },
        {
          ports: [
            { type: 'mgmt-rj45', count: 1 },
            { type: 'sfp+', count: 2, label: 'MGMT' }, // "10G management port", BUKAN data uplink
            { type: 'usb', count: 1 },
            { type: 'console-rj45', count: 1 },
          ],
          rows: 1,
          align: 'right',
          widthFraction: 0.16,
        },
      ],
      // Jenis LED V (Diagnostic/Locator/PSU/Fan), warna TIDAK dicantumkan
      // datasheet (marketing-tier) — hijau di sini derived, bukan V.
      leds: [
        { label: 'DIAG', color: 'green', position: 'left' }, // derived
        { label: 'LOCATOR', color: 'green', position: 'left' }, // derived
      ],
    },
    rear: {
      // V eksplisit, datasheet resmi: PSU + fan accessible from rear.
      blocks: [
        { type: 'psu-slot', count: 2 }, // redundant, load-sharing, hot-swap
        { type: 'fan-tray', count: 6 }, // 5+1 redundant hot-swap
      ],
    },
    // brand: derived, low-confidence — white-box ODM Taiwan (Accton), tidak
    // ada inspeksi foto produk sesi ini.
    brand: { accent: '#00A19A', chassis: '#1A1A1C', label: 'Edgecore', badge: 'stripe' },
  },

  // ── Cell-site / RAN batch (research/3d-device-specs-cell-site.md) ─────────
  // Outdoor RRU/AAU/O-RU tetap non-rack. SOLiD nBIU dan Ericsson Baseband
  // 6648 adalah indoor 19-inch rack equipment dengan envelope vendor-authored.
  // `uHeight: 1` pada 6 SKU outdoor adalah penempatan shelf/dudukan NetGeo
  // (keputusan leader), bukan klaim RU vendor. Konektor RF (N-type/4.3-10/
  // F-type/DB-15/QMA) TIDAK punya padanan `PortType` — dihilangkan, dicatat
  // per-SKU, menunggu tipe port dedicated (aturan Surya: port wajib sesuai
  // standar). Gating rak (`canRackMount` di plantAdapter.ts) dikendalikan
  // oleh `physical.form_factor` di pack JSON (cell-site.json), BUKAN oleh
  // field di sini — `DeviceType` (file ini) tidak punya field form_factor.

  // ── Ericsson Baseband 6648 (KDU 137 0015/11) ─────────────────────────────
  {
    slug: 'ericsson-baseband-6648-gnb',
    manufacturer: 'Ericsson',
    model: 'Baseband 6648 KDU 137 0015/11',
    uHeight: 1,
    isFullDepth: true,
    // V(2nd), Ericsson-authored 2024 equipment data: 483 W × 44 H × 352 D
    // mm body, 383 mm including protrusions. chassisMm deliberately stores
    // the body depth; the GLB separately reaches the exact overall depth.
    chassisMm: { widthMm: 483, depthMm: 352 },
    front: {
      portZones: [
        {
          ports: [{ type: 'sfp28', count: 12, label: 'Radio Interface CPRI/eCPRI (2.5–25G)' }],
          rows: 1,
          align: 'fill',
        },
        {
          ports: [
            { type: 'sfp28', count: 3, label: 'TN/IDL 1/10/25G' },
            { type: 'qsfp28', count: 1, label: 'TN/IDL 4×10G/4×25G' },
          ],
          rows: 1,
          align: 'left',
          widthFraction: 0.20,
        },
        {
          ports: [
            { type: 'mgmt-rj45', count: 1, label: 'TN-E 100M/1G' },
            { type: 'mgmt-rj45', count: 1, label: 'LMT' },
            { type: 'console-rj45', count: 3, label: 'SYNC + ALARM 1/2' },
            { type: 'console-usb', count: 1, label: 'SS USB-C' },
          ],
          rows: 2,
          align: 'right',
          widthFraction: 0.24,
        },
      ],
      leds: [
        { label: 'Fault', color: 'red', position: 'right' },
        { label: 'Operation', color: 'green', position: 'right' },
        { label: 'Maintenance', color: 'blue', position: 'right' },
        { label: 'Status', color: 'yellow', position: 'right' },
        { label: 'Fan unit fault', color: 'yellow', position: 'right' },
      ],
    },
    rear: {
      // The unit uses two front -48 V inputs and one removable rear fan tray.
      // Redundancy and powered hot-swap are not public, so only inventory is drawn.
      blocks: [{ type: 'fan-tray', count: 1 }],
    },
    brand: { accent: '#005AAF', chassis: '#E2E4E5', label: 'Ericsson', badge: 'stripe' },
  },

  // ── Benetel RAN650 (n78 O-RU) ─────────────────────────────────────────────
  {
    slug: 'benetel-ran650',
    manufacturer: 'Benetel',
    model: 'RAN650 (n78 O-RU)',
    uHeight: 1,
    // §8.1 V (cdn.prod.website-files.com PDF resmi Benetel, Rev 1.3): "Unit
    // Dimensions (LxWxH): 310 x 310 x 108 mm".
    chassisMm: { widthMm: 310, depthMm: 310 },
    front: {
      portZones: [
        {
          // V (PDF resmi Tabel 4): 2x SFP+ 10GbE fronthaul O-RAN split 7.2x
          // (eCPRI berbasis Ethernet optik langsung, bukan CPRI legacy) —
          // "hanya 1 dari 2 aktif di revisi HW saat ini", dicatat di label.
          ports: [{ type: 'sfp+', count: 2, label: 'Fronthaul (1 active in this HW revision)' }],
          rows: 1,
          align: 'fill',
        },
        // 4x N-type (RF antena 4x4 MIMO) + 1x GPS SMA + 1x DC power 3-pin
        // TIDAK direpresentasikan — nol padanan kosakata PortType.
      ],
      // LED UNVERIFIED total — datasheet 4 halaman penuh (General
      // Description, Product Details, 4 tabel spesifikasi, Ordering Info)
      // tidak punya satu pun bagian/tabel LED. Pola minimal generik dipakai
      // sebagai gantinya (keputusan leader).
      leds: [{ label: 'PWR', color: 'green', position: 'left' }],
    },
    rear: {
      blocks: [{ type: 'psu-slot', count: 1 }], // V: DC -48V, 100W typical (tidak dipisah max)
    },
    // brand: UNVERIFIED total — datasheet nol foto produk berwarna/deskripsi
    // chassis tekstual (pola sama Askey [[3d-device-specs-onu]] §8).
    brand: { accent: '#707070', chassis: '#707070', label: 'Benetel', badge: 'stripe' },
  },

  // ── SOLiD ALLIANCE nBIU (DAS headend, rackmount) ──────────────────────────
  {
    slug: 'solid-alliance-nbiu',
    manufacturer: 'SOLiD',
    model: 'ALLIANCE nBIU (DAS Headend)',
    uHeight: 3, // V eksplisit "3U" — satu-satunya klaim RU vendor di batch ini
    // §8.1 V (solid.com PDF resmi Rev 1.0 Okt 2025): "482.6 x 132.5 x 455.0mm
    // (19" X 3U X 455.0mm)".
    chassisMm: { widthMm: 482.6, depthMm: 455.0 },
    front: {
      portZones: [
        {
          // V (tabel modul optik): hingga 16x LC/APC fiber (2x optical
          // module 8-port maks) — konektor optik FIX pada modul, bukan cage
          // SFP tukar-pasang, dipetakan `sfp` sebagai padanan terdekat
          // (judgment call, dicatat di research).
          ports: [{ type: 'sfp', count: 16, label: 'DAS Fiber (LC/APC fix)' }],
          rows: 2,
          align: 'fill',
        },
        {
          ports: [
            { type: 'mgmt-rj45', count: 1, label: 'MGMT' },
            { type: 'usb', count: 1, label: 'MGMT (USB-A)' },
          ],
          rows: 1,
          align: 'right',
          widthFraction: 0.16,
        },
        // Hingga 32x QMA (RF UL/DL, dari maks 8x nMDBU) TIDAK direpresentasikan
        // — nol padanan kosakata PortType.
      ],
      // V, tabel penuh dengan warna (Front Panel, Electrical Specifications).
      leds: [
        { label: 'nMDBU Power', color: 'green', position: 'left' },
        { label: 'nMDBU Alarm', color: 'red', position: 'left' },
        { label: 'nMCPU Power', color: 'green', position: 'left' },
        { label: 'nMCPU Alarm', color: 'red', position: 'left' },
        { label: 'nMCPU Link (blinking = communicating)', color: 'green', position: 'left' },
        { label: 'nMPSU Power', color: 'green', position: 'left' },
        { label: 'nMPSU Alarm', color: 'amber', position: 'left' },
      ],
    },
    rear: {
      // V: nMPSU redundant-capable, AC 800W atau DC -48V 700W kapasitas;
      // konsumsi maksimum sistem aktual 400W full load (angka terpisah).
      blocks: [{ type: 'psu-slot', count: 2 }],
    },
    // brand: UNVERIFIED total — PDF tidak menampilkan foto produk berwarna.
    brand: { accent: '#707070', chassis: '#707070', label: 'SOLiD', badge: 'stripe' },
  },

  // ── Airspan AirStrand 2200 (AT22-N48-S, strand-mount) ─────────────────────
  {
    slug: 'airspan-airstrand-2200',
    manufacturer: 'Airspan',
    model: 'AirStrand 2200 (AT22-N48-S)',
    uHeight: 1,
    // §8.1 V (fccid.io mirror Installation Guide resmi Airspan, Table 6):
    // "500 x 180 x 203mm (L x W x H)".
    chassisMm: { widthMm: 180, depthMm: 500 },
    front: {
      // Satu-satunya SKU di batch ini dengan NOL port digital konvensional —
      // interface tunggalnya adalah 1x konektor F-type (coax RF) yang
      // membawa power DAN data (DOCSIS 3.1) sekaligus dari kabel CATV/HFC.
      // F-type TIDAK punya padanan PortType (gap baru, beda dari N-type/QMA
      // RF murni di SKU lain) — portZones sengaja kosong, bukan lupa.
      portZones: [],
      // V, tabel penuh dengan warna+state (Table 8 "System LED Function").
      // "oranye" (major alarm) dipetakan `amber` — `Led.color` NetGeo tidak
      // punya "orange" (judgment call, sama pola dengan Comba/Parallel
      // Wireless di bawah). Backhaul LED (state/warna tidak dirinci) diomit.
      leds: [
        { label: 'System (powering up)', color: 'white', position: 'left' },
        { label: 'System (software loading, 3 Hz blink)', color: 'green', position: 'left' },
        { label: 'System (operasi normal)', color: 'blue', position: 'left' },
        { label: 'System (critical alarm)', color: 'red', position: 'left' },
        { label: 'System (major alarm)', color: 'amber', position: 'left' },
      ],
    },
    rear: {
      // V: <95W, sumber AC quasi-sine 44-89VAC via kabel HFC (power-over-
      // coax) — bukan IEC/DC konvensional, psu-slot dipakai sbg placeholder.
      blocks: [{ type: 'psu-slot', count: 1 }],
    },
    // brand: UNVERIFIED total — Installation Guide dokumen teknis murni.
    brand: { accent: '#707070', chassis: '#707070', label: 'Airspan', badge: 'stripe' },
  },

  // ── Samsung MMU MT6402-48A (CBRS Massive MIMO AAU) ────────────────────────
  {
    slug: 'samsung-mmu-mt6402-48a',
    manufacturer: 'Samsung',
    model: 'MMU MT6402-48A (CBRS Massive MIMO)',
    uHeight: 1,
    // §8.1 V (fccid.io mirror Installation Manual resmi Samsung, Table 1):
    // "16,1in (410mm) x 4,1in (102,9mm) x 34,1in (866mm)" — device SANGAT
    // tinggi/sempit (rasio ~2,1:1), proporsional seperti panel antena
    // vertikal, BUKAN kotak biasa (peringatan builder 3D dari research).
    chassisMm: { widthMm: 410, depthMm: 102.9 },
    front: {
      portZones: [
        {
          // V (Table 1): "Fronthaul: CPRI (10 Gbps x 6 port, Duplex), eCPRI
          // (HW ready)" — CPRI optik 10Gbps dipetakan `sfp+` (aproksimasi
          // eksplisit, bukan klaim vendor identik dengan cage SFP+ fisik).
          ports: [{ type: 'sfp+', count: 6, label: 'Fronthaul CPRI 10G (eCPRI HW-ready)' }],
          rows: 2,
          align: 'fill',
        },
        // 1x DC -48V power connector + 1x grounding point TIDAK
        // direpresentasikan (bukan data port).
      ],
      // LED UNVERIFIED — field DIHILANGKAN. Manual 64 halaman: bagian "MMU
      // External Interface" adalah figur yang tidak ter-OCR; nol tabel LED
      // tekstual ditemukan. Pola minimal generik dipakai (keputusan leader).
      leds: [{ label: 'PWR', color: 'green', position: 'left' }],
    },
    rear: {
      blocks: [{ type: 'psu-slot', count: 1 }], // V: DC -48V (-38..-57V), LTE 700W / NR 750W @100%
    },
    // brand: UNVERIFIED total — manual instalasi teknis murni.
    brand: { accent: '#707070', chassis: '#707070', label: 'Samsung', badge: 'stripe' },
  },

  // ── Mavenir B12 4T4R 160W RRH (MR44EA) ────────────────────────────────────
  {
    slug: 'mavenir-b12-4t4r-mr44ea',
    manufacturer: 'Mavenir',
    model: 'B12 4T4R 160W RRH (MR44EA)',
    uHeight: 1,
    // §8.1 V (fccid.io mirror Hardware Installation Manual resmi Mavenir):
    // "Size: 400mm x 295mm x 144mm".
    chassisMm: { widthMm: 400, depthMm: 295 },
    front: {
      portZones: [
        {
          // V (manual resmi): "Two fronthaul optical SFP ports capable of
          // supporting 10G and 25G Ethernet, O-RAN-compliant fronthaul" —
          // dual-rate 10G/25G dipetakan `sfp28` sbg kapabilitas tertinggi
          // (aproksimasi eksplisit, port bisa berjalan di 10G tergantung
          // konfigurasi jaringan).
          ports: [{ type: 'sfp28', count: 2, label: 'Fronthaul O-RAN (dual-rate 10G/25G)' }],
          rows: 1,
          align: 'fill',
        },
        // RF 4x4 MIMO (tipe konektor UNVERIFIED) + 1x AISG v3.0 + 4x
        // dry-contact alarm + DC IN/GND TIDAK direpresentasikan.
      ],
      // LED UNVERIFIED total — manual instalasi 24 halaman fokus prosedur
      // mounting fisik/kabel, nol bagian/tabel LED. Pola minimal generik
      // dipakai (keputusan leader).
      leds: [{ label: 'PWR', color: 'green', position: 'left' }],
    },
    rear: {
      // V: DC -48V input. Konsumsi listrik (watt) UNVERIFIED — manual hanya
      // sebut "40W per port" TX RF output, BUKAN konsumsi daya elektrik.
      blocks: [{ type: 'psu-slot', count: 1 }],
    },
    // brand: UNVERIFIED total — manual instalasi teknis murni.
    brand: { accent: '#707070', chassis: '#707070', label: 'Mavenir', badge: 'stripe' },
  },

  // ── Comba CWS-4240-71 (High Power RRH, Band 71) ───────────────────────────
  {
    slug: 'comba-cws-4240-71',
    manufacturer: 'Comba',
    model: 'CWS-4240-71 (B71 RRH)',
    uHeight: 1,
    // §8.1 V (fccid.io mirror User Guide resmi Comba, Table 2.6.1.1):
    // "400mm x 300mm x 126mm" — urutan sumbu L×W×H V(2nd)/interpretasi
    // (kolom tabel sumber sendiri ambigu, dicatat di research), ketiga
    // angka mentahnya V.
    chassisMm: { widthMm: 300, depthMm: 126 },
    front: {
      portZones: [
        {
          // V (Table 1.3.1): OP1/OP2, masing-masing 10GE eCPRI fronthaul
          // (cage SFP+ fisik, bukan estimasi).
          ports: [{ type: 'sfp+', count: 2, label: 'OP1/OP2 Fronthaul eCPRI (10GE)' }],
          rows: 1,
          align: 'left',
          widthFraction: 0.5,
        },
        {
          // V (Table 1.3.1): "DEBUG/OMT" Mini-USB, "Ethernet interface for
          // LMT" — dipetakan `console-usb` sbg padanan terdekat meski
          // teknisnya Ethernet-over-USB, bukan serial console murni
          // (judgment call, dicatat di research).
          ports: [{ type: 'console-usb', count: 1, label: 'DEBUG/OMT (LMT)' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.15,
        },
        // Sisi bawah (Table 1.3.2), SEMUA RF/antena, TIDAK direpresentasikan
        // — tipe konektor eksak tercatat di research utk builder 3D masa
        // depan: ANT1/ANT2 = 4.3-10 (female) x2, GPS = N-type (female) x1,
        // AISG/MON = DB-15 x1. **SKU paling terdampak gap konektor RF di
        // batch ini** — 4 konektor eksak tak satupun terwakili di faceplate.
      ],
      // V, tabel PALING LENGKAP di batch ini (Table 1.3.3: warna + pola
      // kedip presisi Hz). "oranye" dipetakan `amber` (judgment call, sama
      // seperti Airspan/Parallel Wireless).
      leds: [
        { label: 'PWR', color: 'green', position: 'left' },
        { label: 'RUN/ALM (operasi normal)', color: 'green', position: 'left' },
        { label: 'RUN/ALM (alarm)', color: 'amber', position: 'left' },
        { label: 'ACT (PA normal)', color: 'green', position: 'left' },
        { label: 'VSWR (alarm terdeteksi)', color: 'green', position: 'left' },
        { label: 'OP1 (link normal)', color: 'green', position: 'left' },
        { label: 'OP2 (link normal)', color: 'green', position: 'left' },
      ],
    },
    rear: {
      blocks: [{ type: 'psu-slot', count: 1 }], // V: DC -48V (-36..-57V), typical 200W / max 297W
    },
    // brand: UNVERIFIED total — User Guide diagram garis, bukan foto produk.
    brand: { accent: '#707070', chassis: '#707070', label: 'Comba', badge: 'stripe' },
  },

  // ── Parallel Wireless CrossFire X2RU (DRRU-R428) ──────────────────────────
  {
    slug: 'parallel-wireless-crossfire-x2ru',
    manufacturer: 'Parallel Wireless',
    model: 'CrossFire X2RU (DRRU-R428)',
    uHeight: 1,
    // chassisMm DIHILANGKAN (UNVERIFIED, keputusan leader) — User Manual FCC
    // yang ditemukan murni prosedur radio setup/GUI, nol bagian dimensi
    // fisik/berat sama sekali (beda dari SKU RAN lain di batch ini yang
    // datang dari installation guide fisik).
    front: {
      portZones: [
        {
          // V (Table 1-1): OPS/OPM, manual eksplisit "use 10G port & SFP+
          // module" — dipetakan `sfp28` sbg kapabilitas kelas 10G/25G modern
          // (aproksimasi eksplisit, sama pola dengan Mavenir di atas).
          ports: [{ type: 'sfp28', count: 2, label: 'OPS/OPM Fronthaul eCPRI' }],
          rows: 1,
          align: 'left',
          widthFraction: 0.5,
        },
        {
          // Akses maintenance via GUI IP (https://10.7.3.200) — konektor
          // fisik RJ45 TIDAK disebut eksplisit di manual, dipetakan
          // `mgmt-rj45` berdasarkan inferensi (judgment call, dicatat di
          // research), bukan kepastian tekstual.
          ports: [{ type: 'mgmt-rj45', count: 1, label: 'DEBUG (inferensi)' }],
          rows: 1,
          align: 'right',
          widthFraction: 0.2,
        },
        // CH1-CH4 (RF 4x4 MIMO, konektor UNVERIFIED) + ALARM + RET
        // (reserved) + POWER + GND TIDAK direpresentasikan.
      ],
      // V, dua tabel terpisah (Table 1-2 Optical Indicator + Table 1-3
      // System Run Indicator). "oranye" dipetakan `amber` (judgment call).
      leds: [
        { label: 'OPS Optical (normal)', color: 'green', position: 'left' },
        { label: 'OPM Optical (normal)', color: 'green', position: 'left' },
        { label: 'System Run (running, no alarm)', color: 'green', position: 'left' },
        { label: 'System Run (running, with alarm)', color: 'red', position: 'left' },
        { label: 'System Run (upgrading software)', color: 'amber', position: 'left' },
      ],
    },
    rear: {
      // Power UNVERIFIED total — manual fokus konfigurasi software, nol
      // voltase input/konsumsi watt disebut. psu-slot generik sbg placeholder.
      blocks: [{ type: 'psu-slot', count: 1 }],
    },
    // brand: UNVERIFIED total — manual GUI/konfigurasi murni.
    brand: { accent: '#707070', chassis: '#707070', label: 'Parallel Wireless', badge: 'stripe' },
  },
];

// ─── Resolve helpers ──────────────────────────────────────────────────────────

/** Score a DeviceType candidate against the node's real interface list. */
function scoreMatch(dt: DeviceType, nos: Nos, kind: NodeKind, ifaces?: Interface[]): number {
  let score = 0;
  if (dt.nos && dt.nos === nos) score += 10;
  // kind heuristic
  const k = kind;
  if (k === 'olt' && dt.slug.includes('olt')) score += 5;
  if (!ifaces?.length) return score;

  // port-count match (rough):
  const eth = ifaces.filter((i) => i.type === 'eth').length;
  const sfp = ifaces.filter((i) => i.type === 'sfp' || i.type === 'sfp28').length;
  const qsfp = ifaces.filter((i) => i.type === 'qsfp').length;
  const pon = ifaces.filter((i) => i.type === 'gpon').length;

  // count total ports of each broad type from all zones
  let dtEth = 0, dtSfp = 0, dtQsfp = 0, dtPon = 0;
  for (const z of dt.front.portZones) {
    for (const p of z.ports) {
      if (p.type === 'rj45' || p.type === 'mgmt-rj45') dtEth += p.count;
      else if (p.type === 'sfp' || p.type === 'sfp+' || p.type === 'sfp28') dtSfp += p.count;
      else if (p.type === 'qsfp28') dtQsfp += p.count;
      else if (p.type === 'pon') dtPon += p.count;
    }
  }

  const delta = Math.abs(dtEth - eth) + Math.abs(dtSfp - sfp) + Math.abs(dtQsfp - qsfp) + Math.abs(dtPon - pon);
  score += Math.max(0, 8 - delta);
  return score;
}

/** Build a generic DeviceType for unknown kinds — NetGeo coral theme. */
function genericFor(nos: Nos, kind: NodeKind): DeviceType {
  const base = {
    brand: { accent: '#D97757', chassis: '#1F1E1D', label: 'NetGeo', badge: 'stripe' as const },
    rear: {
      blocks: [
        { type: 'psu-slot' as const, count: 1 },
        { type: 'fan-tray' as const, count: 1 },
      ],
    },
    isFullDepth: false,
  };

  // ── per-kind front panel ──
  if (kind === 'switch') {
    return {
      ...base,
      slug: `generic-switch`,
      manufacturer: 'NetGeo',
      model: 'Generic Switch',
      nos,
      uHeight: 1,
      front: {
        portZones: [
          { ports: [{ type: 'rj45', count: 24 }], rows: 1, align: 'fill' },
          { ports: [{ type: 'sfp+', count: 4 }], rows: 1, align: 'right', widthFraction: 0.16 },
        ],
        leds: [{ label: 'PWR', color: 'green', position: 'left' }],
      },
    };
  }
  if (kind === 'router') {
    return {
      ...base,
      slug: `generic-router`,
      manufacturer: 'NetGeo',
      model: 'Generic Router',
      nos,
      uHeight: 1,
      front: {
        portZones: [
          { ports: [{ type: 'rj45', count: 5 }], rows: 1, align: 'fill' },
          { ports: [{ type: 'sfp+', count: 2 }], rows: 1, align: 'right', widthFraction: 0.18 },
        ],
        leds: [{ label: 'PWR', color: 'green', position: 'left' }],
      },
    };
  }
  if (kind === 'olt') {
    return {
      ...base,
      slug: `generic-olt-fallback`,
      manufacturer: 'NetGeo',
      model: 'Generic OLT',
      nos,
      uHeight: 1,
      rear: {
        blocks: [
          { type: 'psu-slot' as const, count: 2 },
          { type: 'fan-tray' as const, count: 1 },
        ],
      },
      front: {
        portZones: [
          { ports: [{ type: 'pon', count: 8 }], rows: 1, align: 'fill' },
          { ports: [{ type: 'sfp+', count: 2 }], rows: 1, align: 'right', widthFraction: 0.14 },
        ],
        leds: [{ label: 'PWR', color: 'green', position: 'left' }],
      },
    };
  }
  if (kind === 'firewall') {
    return {
      ...base,
      slug: `generic-firewall`,
      manufacturer: 'NetGeo',
      model: 'Generic Firewall',
      nos,
      uHeight: 1,
      front: {
        portZones: [
          { ports: [{ type: 'rj45', count: 4, label: 'LAN' }, { type: 'rj45', count: 2, label: 'WAN' }, { type: 'rj45', count: 2, label: 'DMZ' }], rows: 1, align: 'fill' },
        ],
        leds: [
          { label: 'SYS', color: 'green', position: 'left' },
          { label: 'ALM', color: 'red', position: 'left' },
        ],
      },
    };
  }
  if (kind === 'server') {
    return {
      ...base,
      slug: `generic-server`,
      manufacturer: 'NetGeo',
      model: 'Generic Server',
      nos,
      uHeight: 2,
      isFullDepth: true,
      front: {
        portZones: [{ ports: [{ type: 'drive-sff', count: 8 }], rows: 1, align: 'fill' }],
        leds: [{ label: 'PWR', color: 'green', position: 'left' }],
        isServerBezel: true,
      },
    };
  }
  if (kind === 'ap' || kind === 'cpe') {
    return {
      ...base,
      slug: `generic-${kind}`,
      manufacturer: 'NetGeo',
      model: kind === 'ap' ? 'Generic AP' : 'Generic CPE',
      nos,
      uHeight: 1,
      rear: { blocks: [{ type: 'iec-inlet' as const }] },
      front: {
        portZones: [{ ports: [{ type: 'rj45', count: 1 }], rows: 1, align: 'fill' }],
        leds: [{ label: 'PWR', color: 'green', position: 'left' }],
      },
    };
  }
  // host / cloud / fallback
  return {
    ...base,
    slug: `generic-${kind}`,
    manufacturer: 'NetGeo',
    model: `Generic ${kind.charAt(0).toUpperCase() + kind.slice(1)}`,
    nos,
    uHeight: 1,
    front: {
      portZones: [
        { ports: [{ type: 'rj45', count: 2 }], rows: 1, align: 'fill' },
      ],
      leds: [{ label: 'PWR', color: 'green', position: 'left' }],
    },
  };
}

/** Pack `ports[].type` (backend `IfaceType`) -> rack faceplate `PortType`.
 *  `wifi` (radio sectors on cell-site/wireless-ap packs) has no physical
 *  rack connector to draw, so it's simply omitted from the faceplate. */
const PACK_PORT_TYPE_MAP: Partial<Record<string, PortType>> = {
  eth: 'rj45',
  lc: 'lc',
  'fiber-port': 'lc',
  c13: 'c13',
  c20: 'c20',
  sfp: 'sfp',
  sfp28: 'sfp28',
  qsfp: 'qsfp28',
  gpon: 'pon',
  voice: 'fxs', // RJ-11 FXS/POTS line, added for the ONU voice-port batch
  usb: 'usb',
};

/** Build a real DeviceType from a pack-sourced /api/device-types entry
 *  (vendor/ports/physical, passed through by the backend as-is). One
 *  PortZone per `ports[]` entry, in the pack's own order. Returns null when
 *  every port entry is unmappable (e.g. a radio-only device) — the caller
 *  falls back to the existing heuristic rather than drawing an empty shell. */
function buildFromPack(pack: CatalogEntry, kind: NodeKind): DeviceType | null {
  // An exact curated SKU carries its verified dimensions and deliberate
  // front/rear layout. Keep those instead of rebuilding a generic 19-inch
  // panel from counts alone. This also prevents a desktop XG-99M from being
  // stretched to full rack width when it arrives through /device-types.
  const packSlug = pack.id.split(':').pop()!;
  const curatedSlug = packSlug === 'cisco-c9300-48p-access' ? 'cisco-c9300-48p' : packSlug;
  const curated = DEVICE_TYPES.find((dt) => dt.slug === curatedSlug);
  if (curated) return { ...curated, model: pack.name, uHeight: pack.physical?.ru ?? curated.uHeight };

  const portZones: PortZone[] = [];
  for (const p of pack.ports ?? []) {
    const type = PACK_PORT_TYPE_MAP[p.type];
    if (!type) continue;
    portZones.push({
      ports: [{ type, count: p.count, label: p.role, poe: Boolean(p.poe) }],
      rows: 1,
      align: 'fill',
    });
  }
  // portless devices (UPS, PDU) still carry physical data: build them, don't fall back to a generic OLT
  if (portZones.length === 0 && !pack.device_class && !pack.physical) return null;

  const vendorStyle = pack.vendor
    ? DEVICE_TYPES.find((dt) => dt.manufacturer.toLowerCase() === pack.vendor!.toLowerCase())?.brand
    : undefined;

  return {
    slug: pack.id,
    manufacturer: pack.vendor ?? 'Unknown',
    model: pack.name,
    uHeight: pack.physical?.ru ?? 1,
    chassisMm: pack.physical?.width_mm && pack.physical?.depth_mm
      ? { widthMm: pack.physical.width_mm, depthMm: pack.physical.depth_mm }
      : undefined,
    front: {
      portZones,
      leds: [{ label: 'PWR', color: 'green', position: 'left' }],
    },
    rear: { blocks: [{ type: 'psu-slot', count: 1 }] },
    brand: vendorStyle ?? { ...genericFor('forgeos', kind).brand, label: pack.vendor ?? genericFor('forgeos', kind).brand.label },
  };
}

/**
 * Resolve the best-matching DeviceType for a node.
 *
 * Priority:
 *  1. Real pack data (`packDeviceType.ports`) — the node's own `device_type_id`
 *     resolved to a /api/device-types entry that carries port/physical data
 *  2. Seed with exact NOS match + best port-count score
 *  3. Seed with NOS match (no interfaces)
 *  4. Accurate generic per kind (NetGeo coral theme)
 *
 * ponytail: DEVICE_TYPES below is the fallback for nodes with no
 * `device_type_id`, or whose pack entry never got ports data.
 */
export function resolveDeviceType(
  nos: Nos,
  kind: NodeKind,
  ifaces?: Interface[],
  packDeviceType?: CatalogEntry | null,
): DeviceType {
  if (packDeviceType) {
    const built = buildFromPack(packDeviceType, kind);
    if (built) return built;
  }

  // Every NOS-seeded curated model is a switch, so a NOS match only stands
  // for a switch node; any other kind without a pack gets the neutral generic
  // chassis for its kind, never another kind's or vendor's SKU (RC4 F14: a
  // generic Firewall drew as a Juniper QFX5120 through nos 'junos').
  const candidates = DEVICE_TYPES.filter(
    (dt) => (kind === 'switch' && dt.nos === nos) || (kind === 'olt' && dt.slug === 'generic-olt'),
  );

  if (candidates.length === 0) return genericFor(nos, kind);

  // Score and pick best
  let best: DeviceType = candidates[0]!;
  let bestScore = scoreMatch(best, nos, kind, ifaces);
  for (const c of candidates.slice(1)) {
    const s = scoreMatch(c, nos, kind, ifaces);
    if (s > bestScore) { best = c; bestScore = s; }
  }
  // RC22 F-09: a node whose own ports are far from every seed's (palette EOS switch seeded 8x1G + 4xSFP+ + 2xQSFP28)
  // is not that SKU; drawing it as a 32-port spine labelled with that model is false, so it gets the generic chassis.
  if (ifaces?.length && bestScore - scoreMatch(best, nos, kind) < 4) return genericFor(nos, kind);
  return best;
}

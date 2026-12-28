/**
 * deviceTypes: what the rack view draws for a node. A node that names a catalog device is that device, straight from its
 * pack entry (`/api/device-types`); any other node is a plain generic chassis of its kind, never a named product. The pack is
 * the only place that holds a device's ports and size.
 */
import type { NodeKind } from '@/api/types';
import type { DeviceType as CatalogEntry } from '@/api/client';

export type PortType =
  | 'rj45'
  | 'sfp'
  | 'sfp28'
  | 'qsfp28'
  | 'pon'
  | 'console-rj45'
  | 'usb'
  | 'lc'
  | 'c13'
  | 'c20'
  // RJ-11 (6P) voice jack: a different, smaller connector than an RJ45, never drawn as one.
  | 'fxs';

export interface PortSpec {
  /** null: no socket on the panel (a radio). */
  type: PortType | null;
  count: number;
  label?: string;
  poe?: boolean;
  /** The node has no interface for it (console, USB, voice, display): `_NOT_DATA_PORTS` in backend services/modules.py. */
  service?: boolean;
}

export interface DeviceType {
  slug: string;
  manufacturer: string;
  model: string;
  /** False for desktop, wall, ceiling and pole units: they stand on a shelf. */
  rackMounted: boolean;
  hasLcd: boolean;
  /** In pack order, which is the order of the node's interfaces and of the model's `port_NNN` sockets. */
  ports: PortSpec[];
  brand: { accent: string; chassis: string; label: string };
}

/** Accent stripe and body colour per vendor, for the devices that have no model of their own. A look, not a fact. */
const VENDOR_COLOURS: Record<string, { accent: string; chassis: string; label?: string }> = {
  adtran: { accent: '#0072CE', chassis: '#1B1B1B' },
  'alcatel-lucent enterprise': { accent: '#5C2D91', chassis: '#1B1B1D' },
  arista: { accent: '#2A6EBB', chassis: '#141414' },
  baicells: { accent: '#5D8F63', chassis: '#C2C4C0' },
  'barracuda networks': { accent: '#EE2E24', chassis: '#141414', label: 'Barracuda' },
  'c-data': { accent: '#0A3D62', chassis: '#141414' },
  'cambium networks': { accent: '#00A99D', chassis: '#F4F4F2' },
  ceragon: { accent: '#E67E22', chassis: '#4B4F52' },
  'check point': { accent: '#EE0A24', chassis: '#1A1A1A' },
  cisco: { accent: '#1BA0D7', chassis: '#1A1A18' },
  'd-link': { accent: '#CE181E', chassis: '#1B1B1B' },
  dzs: { accent: '#6E3FA3', chassis: '#1A1A1A' },
  dell: { accent: '#007DB8', chassis: '#17171A' },
  draytek: { accent: '#D0021B', chassis: '#E8E8E8' },
  edgecore: { accent: '#00A19A', chassis: '#1A1A1C' },
  ekinops: { accent: '#1B5FA8', chassis: '#B7BBC0' },
  ericsson: { accent: '#0082F0', chassis: '#D8DADC' },
  extreme: { accent: '#66218A', chassis: '#1C1C1C' },
  fortinet: { accent: '#EE3124', chassis: '#2A2D33' },
  gigabyte: { accent: '#2C8C9E', chassis: '#707476' },
  h3c: { accent: '#E1262F', chassis: '#5E6265' },
  'hillstone networks': { accent: '#0072BC', chassis: '#1C1C1C', label: 'Hillstone' },
  'hitachi vantara': { accent: '#E60012', chassis: '#17171A' },
  ibm: { accent: '#0F62FE', chassis: '#5F6468' },
  juniper: { accent: '#84B135', chassis: '#1A1A18' },
  lenovo: { accent: '#E2231A', chassis: '#1A1A1A' },
  mikrotik: { accent: '#E4002B', chassis: '#101113' },
  mimosa: { accent: '#43A047', chassis: '#C8C8C5' },
  moxa: { accent: '#D05A28', chassis: '#31363A' },
  netapp: { accent: '#2A6EBB', chassis: '#676C70' },
  netberg: { accent: '#3AA0FF', chassis: '#202225' },
  netgate: { accent: '#F58220', chassis: '#101010' },
  netgear: { accent: '#8DC63F', chassis: '#1A1A1A' },
  'pure storage': { accent: '#FA4B2A', chassis: '#17171A' },
  radwin: { accent: '#F28C28', chassis: '#B9BBB8' },
  ruckus: { accent: '#8DC63F', chassis: '#1D1D1D' },
  ruijie: { accent: '#E24B2D', chassis: '#5C6062' },
  sangfor: { accent: '#D9272E', chassis: '#25282A' },
  sonicwall: { accent: '#FF6600', chassis: '#111111' },
  sophos: { accent: '#DC271E', chassis: '#0D0D0D' },
  stormshield: { accent: '#FF6A13', chassis: '#1A1A1A' },
  supermicro: { accent: '#2F5E9E', chassis: '#777A7C' },
  tarana: { accent: '#F15A29', chassis: '#B8BAB7' },
  ubiquiti: { accent: '#0559C7', chassis: '#101317' },
  vsol: { accent: '#0072BC', chassis: '#1C1C1C' },
  watchguard: { accent: '#CC0000', chassis: '#8B0000' },
  zte: { accent: '#0072CE', chassis: '#2A2D30' },
  zyxel: { accent: '#EE7623', chassis: '#1C1C1E' },
};
const PLAIN = { accent: '#707070', chassis: '#1F1E1D' };

/** Pack `ports[].type` -> the socket it is. */
const PACK_PORT_TYPE: Record<string, PortType> = {
  eth: 'rj45',
  sfp: 'sfp',
  'sfp+': 'sfp',
  xfp: 'sfp',
  sfp28: 'sfp28',
  qsfp: 'qsfp28',
  gpon: 'pon',
  voice: 'fxs',
  console: 'console-rj45',
  serial: 'console-rj45',
  usb: 'usb',
  lc: 'lc',
  'fiber-port': 'lc',
  c13: 'c13',
  c20: 'c20',
};
const SERVICE_PORTS = new Set(['console', 'usb', 'serial', 'mini-dp', 'voice', 'hdmi', 'vga']);
const NOT_IN_A_RACK = /desktop|wall|ceiling|pole|strand|outdoor|din-rail/i;
export const isRackUnit = (pack: CatalogEntry) => !NOT_IN_A_RACK.test(pack.physical?.form_factor ?? '');

export function resolveDeviceType(kind: NodeKind, pack?: CatalogEntry | null): DeviceType {
  if (!pack) {
    return {
      slug: `generic-${kind}`,
      manufacturer: 'NetGeo',
      model: `Generic ${{ ap: 'AP', cpe: 'CPE', olt: 'OLT' }[kind as string] ?? kind.charAt(0).toUpperCase() + kind.slice(1)}`,
      rackMounted: true,
      hasLcd: false,
      ports: [],
      brand: { accent: '#D97757', chassis: '#1F1E1D', label: 'NetGeo' },
    };
  }
  const vendor = pack.vendor ?? 'Unknown';
  return {
    slug: pack.id,
    manufacturer: vendor,
    model: pack.name,
    rackMounted: isRackUnit(pack),
    hasLcd: Boolean(pack.physical?.screen),
    ports: (pack.ports ?? []).map((p) => ({
      type: PACK_PORT_TYPE[p.type] ?? null, count: p.count, label: p.role, poe: Boolean(p.poe), service: SERVICE_PORTS.has(p.type),
    })),
    brand: { label: vendor, ...(VENDOR_COLOURS[vendor.toLowerCase()] ?? PLAIN) },
  };
}

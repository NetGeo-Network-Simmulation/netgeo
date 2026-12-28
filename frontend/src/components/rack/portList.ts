import type { Interface, NodeModel } from '@/api/types';
import type { DeviceType as CatalogEntry } from '@/api/client';
import { resolveDeviceType, type PortType } from './deviceTypes';

/** The socket an interface sits in, for a node whose own interfaces are all that is known of its panel. */
export const IFACE_PORT: Partial<Record<Interface['type'], PortType>> = { eth: 'rj45', sfp: 'sfp', sfp28: 'sfp28', qsfp: 'qsfp28', gpon: 'pon' };

/** One physical port slot in on-screen ordinal order, for the device console's
 *  compact port strip. `iface` is the node's own interface at that ordinal, or null for an
 *  unprovisioned slot (Rack#1: no data for a port → neutral, never guessed). */
export interface ConsolePort {
  ordinal: number;
  type: PortType;
  poeCapable: boolean;
  label?: string;
  iface: Interface | null;
}

/** The ports of a device in pack order, the order of the node's interfaces and of the 3D model's sockets. A generic node shows
 *  the interfaces it has. */
export function frontPortList(
  node: NodeModel,
  deviceTypesById?: Map<string, CatalogEntry>,
): ConsolePort[] {
  const pack = deviceTypesById?.get(node.device_type_id ?? '');
  const out: ConsolePort[] = [];
  if (!pack) {
    for (const iface of node.interfaces) {
      const type = IFACE_PORT[iface.type];
      if (type) out.push({ ordinal: out.length, type, poeCapable: false, iface });
    }
    return out;
  }
  let next = 0;
  for (const spec of resolveDeviceType(node.kind, pack).ports) {
    for (let n = 0; n < spec.count; n++) {
      const iface = spec.service ? null : node.interfaces[next++] ?? null;
      if (spec.type) out.push({ ordinal: out.length, type: spec.type, poeCapable: Boolean(spec.poe), label: spec.label, iface });
    }
  }
  return out;
}

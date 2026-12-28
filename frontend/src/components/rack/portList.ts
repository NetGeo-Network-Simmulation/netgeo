import type { Interface, NodeModel } from '@/api/types';
import type { DeviceType as CatalogEntry } from '@/api/client';
import { resolveDeviceType } from './deviceTypes';
import type { PortType } from './deviceTypes';

/** `node.device_type_id` resolved against the caller's already-fetched
 *  /api/device-types list, if both are present — the real port/physical data
 *  that lets resolveDeviceType() skip its nos/kind heuristic (N4). */
function packFor(
  node: NodeModel,
  deviceTypesById?: Map<string, CatalogEntry>,
): CatalogEntry | undefined {
  return node.device_type_id ? deviceTypesById?.get(node.device_type_id) : undefined;
}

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

/** The ports of a device in the order its 3D panel numbers them: zones at the left first, those at the right last. */
export function frontPortList(
  node: NodeModel,
  deviceTypesById?: Map<string, CatalogEntry>,
): ConsolePort[] {
  const dt = resolveDeviceType(node.nos, node.kind, node.interfaces, packFor(node, deviceTypesById));
  if (dt.front.isServerBezel) return [];

  const at = { left: 0, fill: 1, right: 2 };
  const out: ConsolePort[] = [];
  let ordinal = 0;
  for (const zone of [...dt.front.portZones].sort((a, b) => at[a.align] - at[b.align])) {
    for (const spec of zone.ports) {
      for (let n = 0; n < spec.count; n++) {
        out.push({
          ordinal,
          type: spec.type,
          poeCapable: Boolean(spec.poe),
          label: spec.label,
          iface: node.interfaces[ordinal] ?? null,
        });
        ordinal++;
      }
    }
  }
  return out;
}

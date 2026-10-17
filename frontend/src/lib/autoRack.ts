import type { DeviceType, RackPowerReport } from '@/api/client';
import type { NodeKind, NodeModel, Rack } from '@/api/types';
import { canRackMount } from '@/lib/three/plantAdapter';

export interface AutoRackPlacement {
  nodeId: string;
  nodeName: string;
  rackId: string;
  rackName: string;
  ruStart: number;
  ruSpan: number;
  role: NodeKind;
  maxWatts: number | null;
  projectedRackWatts: number;
  projectedRackBtuH: number;
}

export interface AutoRackPreview {
  placements: AutoRackPlacement[];
  skipped: { nodeId: string; nodeName: string; reason: string }[];
  racks: { rackId: string; rackName: string; currentWatts: number; projectedWatts: number; projectedBtuH: number }[];
}

const ROLE_ORDER: Record<NodeKind, number> = {
  cloud: 0,
  router: 1,
  firewall: 2,
  olt: 3,
  switch: 4,
  server: 5,
  host: 6,
  ap: 7,
  cpe: 8,
};

const lowInRack = (kind: NodeKind) => kind === 'server' || kind === 'host';

interface RackState {
  rack: Rack;
  occupied: Set<number>;
  currentWatts: number;
  projectedWatts: number;
}

export function buildAutoRackPreview(
  nodes: NodeModel[],
  racks: Rack[],
  deviceTypes: DeviceType[],
  powerReports: RackPowerReport[],
): AutoRackPreview {
  const typeById = new Map(deviceTypes.map((type) => [type.id, type]));
  const reportByRack = new Map(powerReports.map((report) => [report.rack_id, report]));
  const orderedRacks = [...racks].sort((a, b) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id));
  const states = new Map<string, RackState>(orderedRacks.map((rack) => {
    const occupied = new Set<number>();
    for (const node of nodes) {
      if (node.rack_id !== rack.id || node.ru_start == null) continue;
      for (let ru = node.ru_start; ru < node.ru_start + (node.ru_span ?? 1); ru++) occupied.add(ru);
    }
    const currentWatts = reportByRack.get(rack.id)?.totals.max_w ?? 0;
    return [rack.id, { rack, occupied, currentWatts, projectedWatts: currentWatts }];
  }));

  const candidates = nodes
    .filter((node) => node.rack_id == null)
    .map((node) => ({ node, type: node.device_type_id ? typeById.get(node.device_type_id) : undefined }))
    .sort((a, b) =>
      ROLE_ORDER[a.node.kind] - ROLE_ORDER[b.node.kind]
      || (b.type?.physical?.ru ?? b.node.ru_span ?? 1) - (a.type?.physical?.ru ?? a.node.ru_span ?? 1)
      || a.node.name.localeCompare(b.node.name)
      || a.node.id.localeCompare(b.node.id));

  const placements: AutoRackPlacement[] = [];
  const skipped: AutoRackPreview['skipped'] = [];
  for (const { node, type } of candidates) {
    if (!type) {
      skipped.push({ nodeId: node.id, nodeName: node.name, reason: 'No device catalog record for RU/power data.' });
      continue;
    }
    if (!canRackMount(type.physical?.form_factor)) {
      skipped.push({ nodeId: node.id, nodeName: node.name, reason: `Not rack-mountable (${type.physical?.form_factor ?? 'unknown form factor'}).` });
      continue;
    }
    const span = type.physical?.ru ?? node.ru_span ?? 1;
    const maxWatts = type.power_watts_max ?? type.power_watts_idle ?? null;
    const options: { state: RackState; ru: number; projectedWatts: number }[] = [];
    for (const state of states.values()) {
      if (node.site_id != null && state.rack.site_id !== node.site_id) continue;
      const lastStart = state.rack.ru_height - span + 1;
      const starts = Array.from({ length: Math.max(0, lastStart) }, (_, index) => index + 1);
      if (!lowInRack(node.kind)) starts.reverse();
      const ru = starts.find((start) =>
        Array.from({ length: span }, (_, index) => start + index).every((slot) => !state.occupied.has(slot)));
      if (ru != null) options.push({ state, ru, projectedWatts: state.projectedWatts + (maxWatts ?? 0) });
    }
    options.sort((a, b) =>
      a.projectedWatts - b.projectedWatts
      || a.state.rack.name.localeCompare(b.state.rack.name)
      || a.state.rack.id.localeCompare(b.state.rack.id));
    const chosen = options[0];
    if (!chosen) {
      skipped.push({ nodeId: node.id, nodeName: node.name, reason: 'No compatible contiguous RU space in this site.' });
      continue;
    }
    for (let ru = chosen.ru; ru < chosen.ru + span; ru++) chosen.state.occupied.add(ru);
    chosen.state.projectedWatts = chosen.projectedWatts;
    placements.push({
      nodeId: node.id,
      nodeName: node.name,
      rackId: chosen.state.rack.id,
      rackName: chosen.state.rack.name,
      ruStart: chosen.ru,
      ruSpan: span,
      role: node.kind,
      maxWatts,
      projectedRackWatts: chosen.projectedWatts,
      projectedRackBtuH: Math.round(chosen.projectedWatts * 3.412),
    });
  }

  return {
    placements,
    skipped,
    racks: Array.from(states.values(), ({ rack, currentWatts, projectedWatts }) => ({
      rackId: rack.id,
      rackName: rack.name,
      currentWatts,
      projectedWatts,
      projectedBtuH: Math.round(projectedWatts * 3.412),
    })),
  };
}

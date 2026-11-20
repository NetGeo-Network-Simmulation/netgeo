/**
 * placeDevice — the single source of truth for adding a device to the topology.
 * Shared by the drag-drop path (TopologyCanvas.onDrop), the floating device
 * picker, the `A` shortcut, and the command palette so every entry point creates
 * a node identically: optimistic local upsert → API create → adopt the server's
 * authoritative copy (replacing the temp id so names never duplicate).
 */
import { useTopologyStore } from '@/store/topologyStore';
import { useTopoUiStore } from '@/store/topoUiStore';
import { NOTIFY_ERROR_EVENT } from '@/components/ui/Toast';
import { nodesApi } from '@/api/client';
import { deviceByKey } from '@/data/deviceCatalog';
import type { NodeModel, NodeKind, Nos } from '@/api/types';
import type { DeviceType } from '@/api/client';

/**
 * Suggest the next per-type auto-name ("EdgeRouter1", "EdgeRouter2", …) by
 * scanning current node names. A sensible default only — the backend enforces
 * final uniqueness and returns the real name, which we adopt.
 */
function nextNodeName(nodes: Iterable<NodeModel>, base: string): string {
  const escaped = base.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const re = new RegExp(`^${escaped}(\\d+)$`);
  let highest = 0;
  for (const n of nodes) {
    const m = re.exec(n.name);
    if (m) highest = Math.max(highest, Number(m[1]));
  }
  return `${base}${highest + 1}`;
}

/** DeviceNode box (icon + caption) and the clear spacing kept around it when auto-placing. */
const NODE_W = 144, NODE_H = 120, STEP_X = 200, STEP_Y = 170;

/**
 * Top-left position for a new node with no click position: the free grid cell
 * nearest `center` (the visible canvas centre), spiralling outward, so new
 * devices never stack and stay in view at the current zoom. With `bounds` (the visible canvas minus every
 * overlay, flow coords) only cells whose whole node box lies inside it qualify (RC5 R05: a crowded centre
 * pushed the new node up under the header).
 */
export function freeSpot(
  center: { x: number; y: number; bounds?: { x0: number; y0: number; x1: number; y1: number } },
  nodes: Iterable<{ x: number; y: number }>,
): { x: number; y: number } {
  const taken = Array.from(nodes);
  const cells: [number, number][] = [];
  for (let dx = -6; dx <= 6; dx++) for (let dy = -6; dy <= 6; dy++) cells.push([dx, dy]);
  cells.sort((a, b) => Math.hypot(a[0] * STEP_X, a[1] * STEP_Y) - Math.hypot(b[0] * STEP_X, b[1] * STEP_Y));
  const at = ([dx, dy]: [number, number]) => ({ x: Math.round(center.x - NODE_W / 2 + dx * STEP_X), y: Math.round(center.y - NODE_H / 2 + dy * STEP_Y) });
  const b = center.bounds;
  const inside = (p: { x: number; y: number }) => !b || (p.x >= b.x0 && p.y >= b.y0 && p.x + NODE_W <= b.x1 && p.y + NODE_H <= b.y1);
  for (const c of cells) {
    const p = at(c);
    if (inside(p) && taken.every((n) => Math.abs(n.x - p.x) >= STEP_X - 20 || Math.abs(n.y - p.y) >= STEP_Y - 20)) return p;
  }
  // Nothing free inside the visible area: the nearest free cell anywhere, rather than stacking.
  if (b) return freeSpot({ x: center.x, y: center.y }, taken);
  return at(cells[cells.length - 1]!); // shortcut: 169 cells all full (very dense view) -> outermost cell, user drags it
}

/** Vendor/model/SKU/id match for the Add palette's pack catalog (F3). */
export function packMatches(dt: DeviceType, query: string): boolean {
  const q = query.trim().toLowerCase();
  return !!q && [dt.vendor, dt.name, dt.sku, dt.id].some((f) => f?.toLowerCase().includes(q));
}

const PACK_KINDS = new Set<string>(['router', 'switch', 'host', 'ap', 'cpe', 'olt', 'firewall', 'server', 'cloud']);

/** Short hostname base: model without the vendor word or "(OS)" suffix. */
export function packLabel(dt: DeviceType): string {
  const model = dt.name.replace(/\([^)]*\)/g, '').trim();
  const v = dt.vendor?.toLowerCase();
  return v && model.toLowerCase().startsWith(v) ? model.slice(v.length).trim() || model : model;
}

/** Place a pack device; the backend fills its ports from `device_type_id`. */
export function placePackDevice(projectId: string, dt: DeviceType, pos?: { x: number; y: number }): void {
  const kind = (PACK_KINDS.has(dt.icon ?? '') ? dt.icon : 'switch') as NodeKind;
  // No nos: dt.nos may list vendor OSes outside the API's Nos enum ("panos" -> 422, node never created); the backend picks the first valid one.
  place(projectId, { label: packLabel(dt), kind, defaultNos: 'forgeos' }, pos, dt.id, true);
}

export function placeDevice(projectId: string, key: string, pos?: { x: number; y: number }): void {
  const tpl = deviceByKey[key];
  if (!tpl) return;
  place(projectId, tpl, pos);
}

function place(
  projectId: string,
  tpl: { label: string; kind: NodeKind; defaultNos: Nos },
  pos?: { x: number; y: number },
  deviceTypeId?: string,
  backendPicksNos = false,
): void {
  const { nodes, upsertNode, removeNode, select } = useTopologyStore.getState();
  const { x, y } = pos ?? freeSpot(useTopoUiStore.getState().viewCenter?.() ?? { x: 400, y: 300 }, nodes.values());

  const tempId = `tmp-node-${Date.now()}`;
  const base = tpl.label.replace(/[^A-Za-z0-9._-]/g, '');
  const draft: NodeModel = {
    id: tempId,
    project_id: projectId,
    name: nextNodeName(nodes.values(), base),
    kind: tpl.kind,
    nos: tpl.defaultNos,
    mode: 'sim',
    x,
    y,
    interfaces: [],
    config_ref: null,
    status: 'stopped',
  };
  upsertNode(draft);
  select({ nodeId: tempId });
  void nodesApi
    .create({ project_id: projectId, name: draft.name, kind: draft.kind, ...(backendPicksNos ? {} : { nos: draft.nos }), mode: 'sim', x, y, device_type_id: deviceTypeId })
    .then((real) => {
      removeNode(tempId);
      upsertNode(real);
      select({ nodeId: real.id });
    })
    .catch((err) => {
      // The node was never stored: drop the optimistic copy and say so, never a phantom node.
      removeNode(tempId);
      const why = err instanceof Error ? err.message : 'unknown error';
      window.dispatchEvent(new CustomEvent(NOTIFY_ERROR_EVENT, { detail: `Could not add ${draft.name}: ${why}` }));
    });
}

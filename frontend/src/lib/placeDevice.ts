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
import { nodeEntry } from '@/lib/canvasEdits';
import { recordEdit } from '@/store/historyStore';
import { deviceByKey } from '@/data/deviceCatalog';
import type { NodeModel, NodeKind, Nos } from '@/api/types';
import type { DeviceType } from '@/api/client';

/**
 * Suggest the next per-type auto-name ("EdgeRouter-1", "EdgeRouter-2", …) by
 * scanning current node names. A sensible default only — the backend enforces
 * final uniqueness and returns the real name, which we adopt.
 */
export function nextDefaultDeviceName(nodes: Iterable<Pick<NodeModel, 'name'>>, base: string): string {
  const escaped = base.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const re = new RegExp(`^${escaped}-?(\\d+)$`);
  let highest = 0;
  for (const n of nodes) {
    const m = re.exec(n.name);
    if (m) highest = Math.max(highest, Number(m[1]));
  }
  return `${base}-${highest + 1}`;
}

/** DeviceNode box (icon + caption) and the clear spacing kept around it when auto-placing. */
const NODE_W = 144, NODE_H = 120, STEP_X = 200, STEP_Y = 170;

/**
 * Top-left position for a new node with no click position: the free grid cell
 * nearest `center` (the visible canvas centre), spiralling outward, so new
 * devices never stack and stay in view at the current zoom. With `bounds` (the visible canvas minus the
 * edge overlays) and `avoid` (every overlay rect, flow coords: header, toolbars, Auto-layout, floating windows)
 * only spots whose whole node box lies inside bounds and clear of every overlay qualify (RC5 R05, RC7 M09).
 */
type Box = { x0: number; y0: number; x1: number; y1: number };
type Seg = [{ x: number; y: number }, { x: number; y: number }];
type PlacementView = { x: number; y: number; bounds?: Box; avoid?: Box[] };

/**
 * Palette placement anchors near the existing cluster when it is visible, otherwise at the visible viewport centre.
 * The result stays inside the bounds already registered by TopologyCanvas (canvas minus rail, toolbar and panels).
 */
export function placementCenter(nodes: Iterable<{ x: number; y: number }>, view: PlacementView): PlacementView {
  const all = Array.from(nodes);
  if (!view.bounds || all.length === 0) return view;
  const xs = all.map((n) => n.x + NODE_W / 2), ys = all.map((n) => n.y + NODE_H / 2);
  const clusterX = (Math.min(...xs) + Math.max(...xs)) / 2;
  const clusterY = (Math.min(...ys) + Math.max(...ys)) / 2;
  const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), Math.max(lo, hi));
  return {
    ...view,
    x: clamp(clusterX, view.bounds.x0 + NODE_W / 2, view.bounds.x1 - NODE_W / 2),
    y: clamp(clusterY, view.bounds.y0 + NODE_H / 2, view.bounds.y1 - NODE_H / 2),
  };
}

/** Cable centre-lines (icon centre to icon centre, flow coords) so a new node never lands on a cable (RC8 N15). */
export function edgeSegments(nodes: ReadonlyMap<string, NodeModel>, links: Iterable<{ a_iface: string; b_iface: string }>): Seg[] {
  const owner = new Map<string, NodeModel>();
  for (const n of nodes.values()) { owner.set(n.id, n); for (const i of n.interfaces) owner.set(i.id, n); } // a temp link keys a node id directly
  const c = (id: string) => { const n = owner.get(id); return n && { x: n.x + NODE_W / 2, y: n.y + 37 }; };
  const out: Seg[] = [];
  for (const l of links) { const a = c(l.a_iface), b = c(l.b_iface); if (a && b) out.push([a, b]); }
  return out;
}

/** True if the segment crosses the box (sampled every ~8px: boxes are far larger than that). */
const segHits = ([a, b]: Seg, x0: number, y0: number, x1: number, y1: number) => {
  const n = Math.max(1, Math.ceil(Math.hypot(b.x - a.x, b.y - a.y) / 8));
  for (let i = 0; i <= n; i++) { const x = a.x + ((b.x - a.x) * i) / n, y = a.y + ((b.y - a.y) * i) / n; if (x >= x0 && x <= x1 && y >= y0 && y <= y1) return true; }
  return false;
};

export function freeSpot(
  center: { x: number; y: number; bounds?: Box; avoid?: Box[]; segments?: Seg[] },
  nodes: Iterable<{ x: number; y: number }>,
): { x: number; y: number } {
  const taken = Array.from(nodes);
  const b = center.bounds;
  const at = (dx: number, dy: number) => ({ x: Math.round(center.x - NODE_W / 2 + dx), y: Math.round(center.y - NODE_H / 2 + dy) });
  const clear = (p: { x: number; y: number }, tight: boolean, inside = true) =>
    (!inside || !b || (p.x >= b.x0 && p.y >= b.y0 && p.x + NODE_W <= b.x1 && p.y + NODE_H <= b.y1)) &&
    !(center.avoid ?? []).some((r) => p.x < r.x1 + 8 && p.x + NODE_W > r.x0 - 8 && p.y < r.y1 + 8 && p.y + NODE_H > r.y0 - 8) &&
    !(center.segments ?? []).some((sg) => segHits(sg, p.x - 4, p.y - 4, p.x + NODE_W + 4, p.y + NODE_H + 4)) &&
    taken.every((n) => (tight ? Math.abs(n.x - p.x) >= NODE_W + 16 || Math.abs(n.y - p.y) >= NODE_H + 16 : Math.abs(n.x - p.x) >= STEP_X - 20 || Math.abs(n.y - p.y) >= STEP_Y - 20));
  // Pass 1: the roomy grid around the centre. Pass 2 (crowded view): a fine grid over the whole free area, nodes only need their boxes apart.
  const coarse: [number, number][] = [];
  for (let i = -6; i <= 6; i++) for (let j = -6; j <= 6; j++) coarse.push([i * STEP_X, j * STEP_Y]);
  const fine: [number, number][] = [];
  if (b) for (let dx = -(b.x1 - b.x0); dx <= b.x1 - b.x0; dx += 32) for (let dy = -(b.y1 - b.y0); dy <= b.y1 - b.y0; dy += 32) fine.push([dx, dy]);
  for (const [cells, tight] of [[coarse, false], [fine, true]] as const) {
    const sorted = [...cells].sort((p, q) => Math.hypot(p[0], p[1]) - Math.hypot(q[0], q[1]));
    for (const [dx, dy] of sorted) if (clear(at(dx, dy), tight)) return at(dx, dy);
  }
  // A crowded view may have no complete node box left: continue outward rather than stacking on an occupied node.
  for (const [dx, dy] of coarse) if (clear(at(dx, dy), false, false)) return at(dx, dy);
  // Extremely dense project: the centre of the usable bounds, never the bare canvas origin under the rail.
  const fallbackX = b ? Math.min(Math.max(center.x - NODE_W / 2, b.x0), Math.max(b.x0, b.x1 - NODE_W)) : center.x - NODE_W / 2;
  const fallbackY = b ? Math.min(Math.max(center.y - NODE_H / 2, b.y0), Math.max(b.y0, b.y1 - NODE_H)) : center.y - NODE_H / 2;
  return { x: Math.round(fallbackX), y: Math.round(fallbackY) };
}

/** Ignore case and the punctuation vendors vary in model names ("UDM Pro" / "UDM-Pro"). */
export const normalizeDeviceSearch = (value: string): string => value.toLowerCase().replace(/[^a-z0-9]+/g, '');

/** Vendor/model/SKU/id match for the Add palette's pack catalog (F3). */
export function packMatches(dt: DeviceType, query: string): boolean {
  const q = normalizeDeviceSearch(query);
  return !!q && [dt.vendor, dt.name, dt.sku, dt.id].some((f) => f && normalizeDeviceSearch(f).includes(q));
}

const PACK_KINDS = new Set<string>(['router', 'switch', 'host', 'ap', 'cpe', 'olt', 'firewall', 'server', 'cloud']);

/** Short hostname base: model without the vendor word or "(OS)" suffix. */
export function packLabel(dt: DeviceType): string {
  const words = dt.name.replace(/\([^)]*\)/g, '').trim().split(/\s+/);
  // "9PX 9PX3000RT": a series word the next word already starts with is dropped (R19-06)
  const model = words.filter((w, i) => !words[i + 1]?.toLowerCase().startsWith(w.toLowerCase())).join(' ');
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
  const view = placementCenter(nodes.values(), useTopoUiStore.getState().viewCenter?.() ?? { x: 400, y: 300 });
  const { x, y } = pos ?? freeSpot({ ...view, segments: edgeSegments(nodes, useTopologyStore.getState().links.values()) }, nodes.values());

  const tempId = `tmp-node-${Date.now()}`;
  // Spaces become '-' so "SmartAX MA5800-X2" reads SmartAX-MA5800-X2-1, not SmartAXMA5800-X2-1 (F-25).
  const base = tpl.label.trim().replace(/[^A-Za-z0-9._\s-]/g, '').replace(/\s+/g, '-');
  const draft: NodeModel = {
    id: tempId,
    project_id: projectId,
    name: nextDefaultDeviceName(nodes.values(), base),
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
    .create({ project_id: projectId, name: draft.name, kind: draft.kind, ...(backendPicksNos ? {} : { nos: draft.nos }), mode: 'sim', x, y, device_type_id: deviceTypeId, ...(deviceTypeId ? {} : { seed_ports: true }) })
    .then((real) => {
      removeNode(tempId);
      upsertNode(real);
      select({ nodeId: real.id });
      recordEdit(projectId, nodeEntry(`Add ${real.name}`, { node: real, links: [], cables: [] }, true));
    })
    .catch((err) => {
      // The node was never stored: drop the optimistic copy and say so, never a phantom node.
      removeNode(tempId);
      const why = (err as { message?: string } | null)?.message ?? 'unknown error'; // ApiError is a plain object
      window.dispatchEvent(new CustomEvent(NOTIFY_ERROR_EVENT, { detail: `Could not add ${draft.name}: ${why}` }));
    });
}

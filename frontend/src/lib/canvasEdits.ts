/**
 * Server-backed canvas edits that undo/redo replays (F-07). Each step writes the backend first and touches the
 * store only after it succeeded, so a failed step never leaves a phantom node or link on the canvas.
 * Deleted nodes and links come back under their old ids (the API accepts `id` on create).
 */
import { linksApi, nodesApi, physicalApi, powerFeedsApi } from '@/api/client';
import { queryClient } from '@/lib/queryClient';
import { NOTIFY_ERROR_EVENT } from '@/components/ui/Toast';
import { useTopologyStore } from '@/store/topologyStore';
import type { HistoryEntry } from '@/store/historyStore';
import type { Cable, LinkModel, NodeModel, PowerFeed, Topology } from '@/api/types';

/** A deleted device with what went with it: its links and their cables. */
export interface NodeSnapshot {
  node: NodeModel;
  links: LinkModel[];
  cables: Cable[];
  /** Power cords of the device, read from the server right before it is deleted. */
  feeds?: PowerFeed[];
}

/** Links as the server keeps them. On screen a link to a switched-off device reads "down"; restored like that it would stay down for good. */
const stored = (links: readonly LinkModel[]) => Promise.all(links.map((l) => linksApi.get(l.id).catch(() => l)));

/** Deleting a device drops its power cords on the server too: keep them for the undo. */
export async function withFeeds(snap: NodeSnapshot): Promise<NodeSnapshot> {
  const id = snap.node.id;
  const feeds = await powerFeedsApi.list(snap.node.project_id).catch(() => [] as PowerFeed[]);
  return { ...snap, links: await stored(snap.links), feeds: feeds.filter((f) => f.from_node_id === id || f.to_node_id === id) };
}

function cablesOf(projectId: string): Cable[] {
  return queryClient.getQueryData<Topology>(['topology', projectId])?.cables ?? [];
}

/** Cables, ports in use and the rack view follow a restore from the server, not from guesses. */
function refresh(projectId: string) {
  void queryClient.invalidateQueries({ queryKey: ['topology', projectId] });
  void queryClient.invalidateQueries({ queryKey: ['plant', projectId] });
}

/** The device as it is now, with its links and their cables. */
export function nodeSnapshot(id: string): NodeSnapshot | null {
  const { nodes, links } = useTopologyStore.getState();
  const node = nodes.get(id);
  if (!node) return null;
  const ifaces = new Set(node.interfaces.map((i) => i.id));
  const touching = Array.from(links.values()).filter((l) => ifaces.has(l.a_iface) || ifaces.has(l.b_iface));
  const ids = new Set(touching.map((l) => l.id));
  return { node, links: touching, cables: cablesOf(node.project_id).filter((c) => ids.has(c.link_id)) };
}

/** Undo step for a device the user added (`added`) or deleted; it is re-snapshotted each time it goes away. */
export function nodeEntry(label: string, first: NodeSnapshot, added: boolean): HistoryEntry {
  let snap = first;
  const remove = async () => {
    snap = await withFeeds(nodeSnapshot(first.node.id) ?? snap);
    await deleteNodeNow(first.node.id);
  };
  const add = async () => {
    await restoreNode(snap);
    refresh(first.node.project_id);
  };
  return added ? { label, undo: remove, redo: add } : { label, undo: add, redo: remove };
}

/** Undo step for a link the user added or deleted. */
export function linkEntry(label: string, first: LinkModel, added: boolean): HistoryEntry {
  let link = first;
  let cable: Cable | undefined = cablesOf(first.project_id).find((c) => c.link_id === first.id);
  const remove = async () => {
    [link] = await stored([useTopologyStore.getState().links.get(first.id) ?? link]) as [LinkModel];
    cable = cablesOf(first.project_id).find((c) => c.link_id === first.id) ?? cable;
    await deleteLinkNow(first.id);
  };
  const add = async () => {
    await restoreLink(link, cable);
    refresh(first.project_id);
  };
  return added ? { label, undo: remove, redo: add } : { label, undo: add, redo: remove };
}

export async function deleteNodeNow(id: string): Promise<void> {
  await nodesApi.remove(id);
  useTopologyStore.getState().removeNode(id);
}

// shortcut: generated config artifacts are not restored (the console config, IPs and intent are, they live on the node).
export async function restoreNode({ node: n, links, cables, feeds = [] }: NodeSnapshot): Promise<NodeModel> {
  let node = await nodesApi.create({
    id: n.id, project_id: n.project_id, name: n.name, kind: n.kind, nos: n.nos, os: n.os,
    nos_type: (n as { nos_type?: string | null }).nos_type, mode: n.mode, x: n.x, y: n.y, lat: n.lat, lon: n.lon,
    radio: n.radio, site_id: n.site_id, intent: n.intent, device_type_id: n.device_type_id, mount: n.mount, vm: n.vm,
    installed_modules: n.installed_modules, power_state: n.power_state,
    interfaces: n.interfaces.map((i) => ({ ...i, peer_link_id: null })),
  } as Partial<NodeModel>);
  if (n.rack_id) node = await nodesApi.update(n.id, { rack_id: n.rack_id, ru_start: n.ru_start, ru_span: n.ru_span });
  useTopologyStore.getState().upsertNode(node);
  await recable(n.name, links, cables);
  // A cord whose other end is gone as well comes back with that device.
  for (const { id: _id, ...feed } of feeds) await powerFeedsApi.create(feed).catch(() => undefined);
  return node;
}

/** Links of restored devices. A device is back even if one old cable no longer validates (made before a port rule existed): the rest still follow. */
async function recable(who: string, links: Iterable<LinkModel>, cables: readonly Cable[]): Promise<void> {
  const failed: string[] = [];
  for (const l of links) {
    await restoreLink(l, cables.find((c) => c.link_id === l.id)).catch((err: { message?: string }) => failed.push(err?.message ?? 'refused'));
  }
  if (failed.length === 0) return;
  const detail = `${who} is back, but ${failed.length} of its links could not be re-cabled: ${failed[0]}`;
  window.dispatchEvent(new CustomEvent(NOTIFY_ERROR_EVENT, { detail }));
}

export async function deleteLinkNow(id: string): Promise<void> {
  await linksApi.remove(id);
  useTopologyStore.getState().removeLink(id);
}

export async function restoreLink(l: LinkModel, cable?: Cable | null): Promise<LinkModel> {
  const link = await linksApi.create({
    id: l.id, project_id: l.project_id, a_iface: l.a_iface, b_iface: l.b_iface, type: l.type,
    bandwidth: l.bandwidth, delay: l.delay, loss: l.loss, mtu: l.mtu, status: l.status,
  });
  useTopologyStore.getState().upsertLink(link);
  if (cable) {
    await physicalApi.createCable({
      project_id: cable.project_id, link_id: link.id, media: cable.media, length_m: cable.length_m, label: cable.label,
      transceivers: cable.transceivers, cable_profile: cable.cable_profile, stock_length_m: cable.stock_length_m, dressing: cable.dressing, wiring: cable.wiring,
    });
  }
  return link;
}

export type Position = { id: string; x: number; y: number };

export async function moveNodesNow(positions: readonly Position[]): Promise<void> {
  const { moveNode } = useTopologyStore.getState();
  for (const p of positions) moveNode(p.id, p.x, p.y);
  await Promise.all(positions.map((p) => nodesApi.move(p.id, p.x, p.y)));
}

export async function patchNodeNow(id: string, patch: Partial<NodeModel>): Promise<void> {
  const updated = await nodesApi.update(id, patch);
  useTopologyStore.getState().upsertNode(updated);
}

/* --- Several devices at once (RC24 T-01 copy/paste/duplicate, T-11 multi-delete) --- */

/** Undo step for devices added (paste/duplicate) or deleted together: devices come back first, then every link
 * among or to them once, so a link between two of them is never tried before both ends exist. */
export function nodesEntry(label: string, first: NodeSnapshot[], added: boolean): HistoryEntry {
  let snaps = first;
  const projectId = first[0]?.node.project_id ?? '';
  const remove = async () => {
    snaps = await Promise.all(snaps.map((s) => withFeeds(nodeSnapshot(s.node.id) ?? s)));
    await deleteNodesNow(snaps.map((s) => s.node.id));
  };
  const add = async () => {
    await restoreNodes(snaps);
    refresh(projectId);
  };
  return added ? { label, undo: remove, redo: add } : { label, undo: add, redo: remove };
}

export async function deleteNodesNow(ids: readonly string[]): Promise<void> {
  for (const id of ids) await deleteNodeNow(id);
}

export async function restoreNodes(snaps: readonly NodeSnapshot[]): Promise<void> {
  for (const s of snaps) await restoreNode({ ...s, links: [], cables: [] });
  const links = new Map(snaps.flatMap((s) => s.links.map((l) => [l.id, l] as const)));
  const cables = snaps.flatMap((s) => s.cables);
  await recable(snaps.length === 1 ? snaps[0]!.node.name : `The group of ${snaps.length} devices`, links.values(), cables);
}

/** What Ctrl+C holds: the devices (config, IPs and intent live on the node) and the links among them. */
export interface CanvasClip {
  nodes: NodeModel[];
  links: LinkModel[];
  cables: Cable[];
}

export function copyNodes(ids: readonly string[]): CanvasClip | null {
  const snaps = ids.flatMap((id) => nodeSnapshot(id) ?? []);
  if (snaps.length === 0) return null;
  const ifaces = new Set(snaps.flatMap((s) => s.node.interfaces.map((i) => i.id)));
  const inside = new Map(snaps.flatMap((s) => s.links).filter((l) => ifaces.has(l.a_iface) && ifaces.has(l.b_iface)).map((l) => [l.id, l] as const));
  const cables = snaps.flatMap((s) => s.cables).filter((c) => inside.has(c.link_id));
  return { nodes: snaps.map((s) => s.node), links: [...inside.values()], cables };
}

const uuid = () => crypto.randomUUID();

/** Create copies of the clip's devices `offset` px down-right, with fresh ids and their inner links recabled.
 * Names are made unique by the backend ("r1" -> "r1-1"). Returns the copies as snapshots for one undo step. */
export async function pasteClip(clip: CanvasClip, projectId: string, offset: number): Promise<NodeSnapshot[]> {
  const ifaceMap = new Map<string, string>();
  const created: NodeModel[] = [];
  const links: LinkModel[] = [];
  const originals = await stored(clip.links);
  try {
    for (const n of clip.nodes) {
      const id = uuid();
      const copy = await nodesApi.create({
        id, project_id: projectId, name: n.name, kind: n.kind, nos: n.nos, os: n.os,
        nos_type: (n as { nos_type?: string | null }).nos_type, mode: n.mode, x: n.x + offset, y: n.y + offset,
        radio: n.radio, intent: n.intent, device_type_id: n.device_type_id, mount: n.mount, installed_modules: n.installed_modules,
        interfaces: n.interfaces.map((i) => {
          const ifaceId = uuid();
          ifaceMap.set(i.id, ifaceId);
          return { ...i, id: ifaceId, node_id: id, peer_link_id: null };
        }),
      } as Partial<NodeModel>);
      useTopologyStore.getState().upsertNode(copy);
      created.push(copy);
    }
    for (const l of originals) {
      const a = ifaceMap.get(l.a_iface), b = ifaceMap.get(l.b_iface);
      if (!a || !b) continue;
      const cable = clip.cables.find((c) => c.link_id === l.id);
      links.push(await restoreLink({ ...l, id: uuid(), project_id: projectId, a_iface: a, b_iface: b }, cable && { ...cable, project_id: projectId }));
    }
  } catch (err) {
    // All or nothing: a half-pasted group would be on the canvas without an undo step.
    await deleteNodesNow(created.map((n) => n.id)).catch(() => undefined);
    throw err;
  } finally {
    refresh(projectId);
  }
  return created.map((node) => {
    const ifaces = new Set(node.interfaces.map((i) => i.id));
    return { node, links: links.filter((l) => ifaces.has(l.a_iface) || ifaces.has(l.b_iface)), cables: [] };
  });
}

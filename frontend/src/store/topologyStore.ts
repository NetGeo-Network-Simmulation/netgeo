/**
 * Topology store — the authoritative client-side graph model.
 * Server is the source of truth; this store holds the optimistic local copy
 * that the canvas renders, and reconciles against /ws/topology events.
 *
 * We keep nodes/links in normalized Maps for O(1) updates (thousands of nodes
 * is a design target, so array scans on every tick are avoided).
 */
import { create } from 'zustand';
import type { Annotation, LinkModel, NodeModel, Topology, TopologyEvent } from '@/api/types';
import { recordEdit } from '@/store/historyStore';
import { useUiStore } from '@/store/uiStore';

interface TopologyState {
  nodes: Map<string, NodeModel>;
  links: Map<string, LinkModel>;
  annotations: Map<string, Annotation>;
  selectedNodeId: string | null;
  /** Every selected device (box/Shift/Ctrl+A); selectedNodeId is set only when exactly one is (T-11). */
  selectedNodeIds: string[];
  selectedLinkId: string | null;
  selectedAnnotationId: string | null;
  annotationRevision: number;
  dirty: boolean; // unsaved local edits

  // selectors
  nodeList: () => NodeModel[];
  linkList: () => LinkModel[];
  selectedNode: () => NodeModel | null;

  // mutations (local/optimistic)
  loadSnapshot: (topology: Topology) => void;
  upsertNode: (node: NodeModel) => void;
  upsertLink: (link: LinkModel) => void;
  removeNode: (id: string) => void;
  removeLink: (id: string) => void;
  upsertAnnotation: (annotation: Annotation) => void;
  updateAnnotation: (id: string, patch: Partial<Annotation>) => void;
  removeAnnotation: (id: string) => void;
  /** Replace every annotation (undo/redo); saved like any edit, never recorded. */
  setAnnotations: (annotations: Map<string, Annotation>) => void;
  moveNode: (id: string, x: number, y: number) => void;
  select: (sel: {
    nodeId?: string | null;
    linkId?: string | null;
    annotationId?: string | null;
  }) => void;
  /** Select several devices at once (no link/annotation). */
  selectNodes: (ids: string[]) => void;

  /** Apply a realtime event from the server channel. */
  applyEvent: (ev: TopologyEvent) => void;
}

/** The ports a removed cable leaves are free again. The server frees its own copy, but only says that the link is gone. */
function withFreePorts(nodes: Map<string, NodeModel>, gone: ReadonlySet<string>): Map<string, NodeModel> {
  const out = new Map(nodes);
  for (const [id, n] of nodes) {
    if (!n.interfaces.some((i) => i.peer_link_id && gone.has(i.peer_link_id))) continue;
    out.set(id, { ...n, interfaces: n.interfaces.map((i) => (i.peer_link_id && gone.has(i.peer_link_id) ? { ...i, peer_link_id: null } : i)) });
  }
  return out;
}

export const useTopologyStore = create<TopologyState>((set, get) => ({
  nodes: new Map(),
  links: new Map(),
  annotations: new Map(),
  selectedNodeId: null,
  selectedNodeIds: [],
  selectedLinkId: null,
  selectedAnnotationId: null,
  annotationRevision: 0,
  dirty: false,

  nodeList: () => Array.from(get().nodes.values()),
  linkList: () => Array.from(get().links.values()),
  selectedNode: () => {
    const id = get().selectedNodeId;
    return id ? (get().nodes.get(id) ?? null) : null;
  },

  loadSnapshot: (topology) =>
    set(() => ({
      nodes: new Map(topology.nodes.map((n) => [n.id, n])),
      links: new Map(topology.links.map((l) => [l.id, l])),
      annotations: new Map((topology.annotations ?? []).map((a) => [a.id, a])),
      annotationRevision: 0,
      dirty: false,
    })),

  upsertNode: (node) =>
    set((s) => {
      const nodes = new Map(s.nodes);
      nodes.set(node.id, node);
      return { nodes, dirty: true };
    }),

  upsertLink: (link) =>
    set((s) => {
      const links = new Map(s.links);
      links.set(link.id, link);
      return { links, dirty: true };
    }),

  removeNode: (id) =>
    set((s) => {
      const nodes = new Map(s.nodes);
      nodes.delete(id);
      // cascade-remove attached links
      const links = new Map(s.links);
      const node = s.nodes.get(id);
      const ifaceIds = new Set(node?.interfaces.map((i) => i.id) ?? []);
      const gone = new Set<string>();
      for (const [lid, l] of links) {
        if (ifaceIds.has(l.a_iface) || ifaceIds.has(l.b_iface)) { links.delete(lid); gone.add(lid); }
      }
      return {
        nodes: withFreePorts(nodes, gone),
        links,
        dirty: true,
        selectedNodeId: s.selectedNodeId === id ? null : s.selectedNodeId,
        selectedNodeIds: s.selectedNodeIds.includes(id) ? s.selectedNodeIds.filter((x) => x !== id) : s.selectedNodeIds,
      };
    }),

  removeLink: (id) =>
    set((s) => {
      const links = new Map(s.links);
      links.delete(id);
      return { nodes: withFreePorts(s.nodes, new Set([id])), links, dirty: true, selectedLinkId: s.selectedLinkId === id ? null : s.selectedLinkId };
    }),

  upsertAnnotation: (annotation) =>
    set((s) => {
      const annotations = new Map(s.annotations);
      annotations.set(annotation.id, annotation);
      recordAnnotations(s.annotations.has(annotation.id) ? 'Edit annotation' : 'Add annotation', s.annotations, annotations, annotation.id);
      return { annotations, annotationRevision: s.annotationRevision + 1, dirty: true };
    }),

  updateAnnotation: (id, patch) =>
    set((s) => {
      const current = s.annotations.get(id);
      if (!current) return {};
      const annotations = new Map(s.annotations);
      annotations.set(id, { ...current, ...patch });
      recordAnnotations('Edit annotation', s.annotations, annotations, id);
      return { annotations, annotationRevision: s.annotationRevision + 1, dirty: true };
    }),

  removeAnnotation: (id) =>
    set((s) => {
      if (!s.annotations.has(id)) return {};
      const annotations = new Map(s.annotations);
      annotations.delete(id);
      recordAnnotations('Delete annotation', s.annotations, annotations);
      return {
        annotations,
        annotationRevision: s.annotationRevision + 1,
        dirty: true,
        selectedAnnotationId: s.selectedAnnotationId === id ? null : s.selectedAnnotationId,
      };
    }),

  setAnnotations: (annotations) =>
    set((s) => ({
      annotations,
      annotationRevision: s.annotationRevision + 1,
      dirty: true,
      selectedAnnotationId: s.selectedAnnotationId && annotations.has(s.selectedAnnotationId) ? s.selectedAnnotationId : null,
    })),

  moveNode: (id, x, y) =>
    set((s) => {
      const node = s.nodes.get(id);
      if (!node) return {};
      const nodes = new Map(s.nodes);
      nodes.set(id, { ...node, x, y });
      return { nodes, dirty: true };
    }),

  select: ({ nodeId, linkId, annotationId }) =>
    set(() => ({
      selectedNodeId: nodeId ?? null,
      selectedNodeIds: nodeId ? [nodeId] : [],
      selectedLinkId: linkId ?? null,
      selectedAnnotationId: annotationId ?? null,
    })),

  selectNodes: (ids) =>
    set((s) => {
      const same = ids.length === s.selectedNodeIds.length && ids.every((id) => s.selectedNodeIds.includes(id));
      if (same && !s.selectedLinkId && !s.selectedAnnotationId) return {};
      return { selectedNodeIds: ids, selectedNodeId: ids.length === 1 ? ids[0] : null, selectedLinkId: null, selectedAnnotationId: null };
    }),

  applyEvent: (ev) =>
    set((s) => {
      switch (ev.type) {
        case 'snapshot':
          return {
            nodes: new Map(ev.topology.nodes.map((n) => [n.id, n])),
            links: new Map(ev.topology.links.map((l) => [l.id, l])),
            annotations: new Map((ev.topology.annotations ?? []).map((a) => [a.id, a])),
            annotationRevision: 0,
          };
        case 'topology.updated': // a cable moved, power changed: devices, ports and links as the server has them; drawings stay as they are
          return { nodes: new Map(ev.topology.nodes.map((n) => [n.id, n])), links: new Map(ev.topology.links.map((l) => [l.id, l])) };
        case 'node.updated': {
          const nodes = new Map(s.nodes);
          nodes.set(ev.node.id, ev.node);
          return { nodes };
        }
        case 'node.deleted': {
          if (!s.nodes.has(ev.node_id)) return {};
          const nodes = new Map(s.nodes);
          const node = nodes.get(ev.node_id);
          nodes.delete(ev.node_id);
          // cascade-remove links attached to this node's interfaces
          const links = new Map(s.links);
          const ifaceIds = new Set(node?.interfaces.map((i) => i.id) ?? []);
          const gone = new Set<string>();
          for (const [lid, l] of links) {
            if (ifaceIds.has(l.a_iface) || ifaceIds.has(l.b_iface)) { links.delete(lid); gone.add(lid); }
          }
          return {
            nodes: withFreePorts(nodes, gone),
            links,
            selectedNodeId: s.selectedNodeId === ev.node_id ? null : s.selectedNodeId,
            selectedNodeIds: s.selectedNodeIds.includes(ev.node_id) ? s.selectedNodeIds.filter((x) => x !== ev.node_id) : s.selectedNodeIds,
          };
        }
        case 'node.status': {
          const node = s.nodes.get(ev.node_id);
          if (!node) return {};
          const nodes = new Map(s.nodes);
          nodes.set(ev.node_id, { ...node, status: ev.status });
          return { nodes };
        }
        case 'link.updated': {
          const links = new Map(s.links);
          links.set(ev.link.id, ev.link);
          return { links };
        }
        case 'link.deleted': {
          if (!s.links.has(ev.link_id)) return {};
          const links = new Map(s.links);
          links.delete(ev.link_id);
          return {
            nodes: withFreePorts(s.nodes, new Set([ev.link_id])),
            links,
            selectedLinkId: s.selectedLinkId === ev.link_id ? null : s.selectedLinkId,
          };
        }
        case 'link.status': {
          const link = s.links.get(ev.link_id);
          if (!link) return {};
          const links = new Map(s.links);
          links.set(ev.link_id, { ...link, status: ev.status });
          return { links };
        }
        default:
          return {};
      }
    }),
}));

/** Annotations persist as one list, so a step back is the whole list before the edit (F-07). */
function recordAnnotations(label: string, before: Map<string, Annotation>, after: Map<string, Annotation>, key?: string) {
  const apply = (m: Map<string, Annotation>) => () => useTopologyStore.getState().setAnnotations(m);
  recordEdit(useUiStore.getState().projectId, { label, undo: apply(before), redo: apply(after), key: key && `ann:${key}` });
}

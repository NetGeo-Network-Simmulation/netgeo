/**
 * TopologyCanvas — the heart of NetGeo's topology workspace. React Flow canvas with:
 *  - drag-drop device creation from the palette (HTML5 DnD)
 *  - link creation by dragging between node handles
 *  - zoom/pan, minimap, snap grid
 *  - selection wired to the shared topology store
 *  - debounced position persistence to the backend (move flood control)
 *
 * Performance: store nodes live in Maps; we derive RF nodes/edges with a
 * memoized projection. Above VISIBLE_ONLY_ABOVE nodes `onlyRenderVisibleElements` keeps thousands of nodes
 * cheap. Node moves are committed locally immediately, pushed to the server
 * on drag-stop only (not on every frame).
 */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ReactFlow,
  Background,
  BackgroundVariant,
  ConnectionMode,
  ControlButton,
  Controls,
  getNodesBounds,
  MiniMap,
  Panel,
  SelectionMode,
  useNodesState,
  type Connection,
  type Edge,
  type FitViewOptions,
  type Node,
  type OnNodeDrag,
  type OnSelectionChangeFunc,
  type NodeMouseHandler,
  type ReactFlowInstance,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { useToast } from '@/components/ui/Toast';
import { Select } from '@/components/ui/Select';
import { Search, Plus, X, Waypoints, Cable as CableIcon, Undo2, Maximize, Map as MapIcon } from 'lucide-react';
import { DeviceNode, STATUS_LABEL, type DeviceNodeData } from './DeviceNode';
import { AnnotationNode, type AnnotationNodeData } from './AnnotationNode';
import { annotationRows, createAnnotation } from './annotationLogic';
import { PulseEdge } from './PulseEdge';
import { ConnectionLine } from './ConnectionLine';
import { LinkLabels } from './LinkLabels';
import { avoidNodes, parallelBends } from './edgeRouting';
import { keyboardSelectedNode } from './selectionSync';
import { clearInspector, FIT_MIN_ZOOM, fitViewport, overlayRects, viewInsets } from './viewInsets';
import { NARROW_PANEL_PX } from '@/lib/dockLayout';
import { OverlayChips } from './OverlayChips';
import { hierarchyLayout } from './hierarchyLayout';
import { PortPopover } from '@/components/topology/PortPopover';
import { useFreeSpot } from './useFreeSpot';
import { networkIconKind, vendorBadge } from '@/components/icons/NetworkDeviceIcon';
import { ConfirmDialog } from '@/components/shell/ConfirmDialog';
import { useTopologyStore } from '@/store/topologyStore';
import { useUiStore } from '@/store/uiStore';
import { useLabStore } from '@/store/labStore';
import { routingOf, useTopoUiStore, type OverlayKey } from '@/store/topoUiStore';
import { nodesApi, linksApi, physicalApi, projectsApi } from '@/api/client';
import { copyNodes, deleteLinkNow, deleteNodeNow, deleteNodesNow, linkEntry, moveNodesNow, nodeEntry, nodesEntry, nodeSnapshot, pasteClip, type CanvasClip, type Position, withFeeds } from '@/lib/canvasEdits';
import { CanvasContextMenu, type CanvasMenu } from './CanvasContextMenu';
import { recordEdit, useHistoryStore } from '@/store/historyStore';
import { placeDevice } from '@/lib/placeDevice';
import { mediaForIfaceTypes } from '@/lib/cableMedia';
import { candidatePorts, portCompatibility, type CableChoice } from '@/lib/cablePorts';
import { topologyEdgeVisual } from '@/lib/topologyEdgeStyle';
import { applyRePort, planRePort, rePortErrorMessage, useRePortUndo, type AppliedRePort } from '@/lib/cableSync';
import { beginInteraction, endInteraction } from '@/hooks/useInteractionQuality';
import { commitDraggedNodePositions } from './nodeDragCommit';
import type { AnnotationKind, CableMedia, IfaceType, Interface, LinkModel, NodeModel, Topology } from '@/api/types';
import { cn } from '@/lib/cn';

// Match React Flow's own floor so a narrow canvas can still fit every node clear of the reserved panels (N-10).
const MINIMAP_BOX = { w: 148, h: 100 };
// DeviceNode footprint: w-[144px], 60px icon + name/caption lines.
const NODE_W = 144;
const NODE_H = 96;
// Up to here every node and cable stays mounted: a zoom is then one CSS transform, while visible-only rendering
// unmounts and remounts hundreds of SVG nodes on every wheel step (RC23 T-03: a 200-node open went 2.5 -> 1.8 s).
// shortcut: threshold measured on 50/100/200-node labs only; profile 500-2000 nodes before raising it.
const VISIBLE_ONLY_ABOVE = 400;
const MINIMAP_NODE = 'rgb(var(--ng-fg-rgb) / 0.6)';
const nodeTypes = { device: DeviceNode, annotation: AnnotationNode };
const edgeTypes = { pulse: PulseEdge };

type CableStart = { nodeId: string; port: Interface };
type PortTarget = { nodeId: string; phase: 'source' | 'target'; replace?: LinkModel };
type FlowNodeData = DeviceNodeData | AnnotationNodeData;

// Ctrl+C holds devices across projects for this window; each paste lands one step further down-right (T-01).
let clipboard: CanvasClip | null = null;
let pasteCount = 0;
const PASTE_STEP = 48;
const isTyping = (el: EventTarget | null) => {
  const t = el as HTMLElement | null;
  return !!t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable);
};

function annotationToolKind(tool: string): AnnotationKind | null {
  return tool === 'rectangle' || tool === 'ellipse' || tool === 'text' ? tool : null;
}

export function TopologyCanvas({ topLeftExtra, reported }: { topLeftExtra?: ReactNode; reported?: Map<string, ReportedLink> } = {}) {
  const theme = useUiStore((s) => s.theme);
  const rfRef = useRef<ReactFlowInstance<Node<FlowNodeData>, Edge> | null>(null);
  const queryClient = useQueryClient();
  const nodesMap = useTopologyStore((s) => s.nodes);
  const linksMap = useTopologyStore((s) => s.links);
  const annotationsMap = useTopologyStore((s) => s.annotations);
  const annotationRevision = useTopologyStore((s) => s.annotationRevision);
  const selectedNodeId = useTopologyStore((s) => s.selectedNodeId);
  const selectedNodeIds = useTopologyStore((s) => s.selectedNodeIds);
  const selectedLinkId = useTopologyStore((s) => s.selectedLinkId);
  const selectedAnnotationId = useTopologyStore((s) => s.selectedAnnotationId);
  const moveNode = useTopologyStore((s) => s.moveNode);
  const upsertAnnotation = useTopologyStore((s) => s.upsertAnnotation);
  const updateAnnotation = useTopologyStore((s) => s.updateAnnotation);
  const removeAnnotation = useTopologyStore((s) => s.removeAnnotation);
  const upsertLink = useTopologyStore((s) => s.upsertLink);
  const removeLink = useTopologyStore((s) => s.removeLink);
  const select = useTopologyStore((s) => s.select);
  const projectId = useUiStore((s) => s.projectId);
  const openPicker = useTopoUiStore((s) => s.openPicker);
  const tool = useTopoUiStore((s) => s.tool);
  const setFit = useTopoUiStore((s) => s.setFit);
  const setCenterOn = useTopoUiStore((s) => s.setCenterOn);
  const setViewCenter = useTopoUiStore((s) => s.setViewCenter);
  const wrapRef = useRef<HTMLDivElement>(null);
  /**
   * Fit options that keep nodes clear of the rail, toolbars and docked panels (F06). Fit centres and never
   * zooms past 1.0, so a small lab shows its 60px icons at full size instead of being blown up or shrunk
   * to fill the view; it only shrinks when the lab does not fit.
   */
  const fitOptions = useCallback((): FitViewOptions => {
    const el = wrapRef.current;
    if (!el) return { padding: 0.1, maxZoom: 1, minZoom: FIT_MIN_ZOOM };
    const i = viewInsets(el);
    const px = (n: number) => `${Math.round(n)}px` as const;
    return { padding: { top: px(i.top), right: px(i.right), bottom: px(i.bottom), left: px(i.left) }, maxZoom: 1, minZoom: FIT_MIN_ZOOM };
  }, []);
  /** Fit the whole graph into the visible rect (canvas minus rail/toolbars/dock), holding the readable zoom floor (RC8 N17). */
  const autoFit = useRef(true); // the view is still the one fit chose: a resize (console drawer open/close) refits it (R19-03)
  const fitAll = useCallback((duration = 400) => {
    const inst = rfRef.current, el = wrapRef.current;
    const nodes = inst?.getNodes() ?? [];
    if (!inst || !el || !nodes.length) return;
    autoFit.current = true;
    const bounds = getNodesBounds(nodes), insets = viewInsets(el);
    const v = fitViewport(bounds, el.getBoundingClientRect(), insets, FIT_MIN_ZOOM);
    void inst.setViewport(window.innerWidth < NARROW_PANEL_PX ? v : clearInspector(v, bounds, el.clientWidth, insets), { duration });
  }, []);
  const [initialFit, setInitialFit] = useState<FitViewOptions>({ padding: 0.1, maxZoom: 1 });
  useLayoutEffect(() => setInitialFit(fitOptions()), [fitOptions]);
  const setDeleteSelected = useTopoUiStore((s) => s.setDeleteSelected);
  const overlays = useTopoUiStore((s) => s.overlays);
  const routing = useTopoUiStore((s) => routingOf(s.edgeRouting, projectId));
  const setEdgeRouting = useTopoUiStore((s) => s.setEdgeRouting);
  const topologyQ = useQuery({
    queryKey: ['topology', projectId],
    queryFn: () => projectsApi.topology(projectId!),
    enabled: Boolean(projectId),
  });
  const cableByLink = useMemo(
    () => new Map((topologyQ.data?.cables ?? []).map((cable) => [cable.link_id, cable])),
    [topologyQ.data?.cables],
  );
  const [cableChoice, setCableChoice] = useState<CableChoice>('auto');
  const [cableStart, setCableStart] = useState<CableStart | null>(null);
  const [portTarget, setPortTarget] = useState<PortTarget | null>(null);
  const lastRePort = useRePortUndo((s) => s.last);
  const rememberRePort = useRePortUndo((s) => s.remember);
  const clearRePort = useRePortUndo((s) => s.clear);
  const protoActive = overlays.ospf || overlays.bgp || overlays.vlan;
  // The minimap sits where no panel/rail/control covers (a free corner, else beside a docked panel); re-measured as panels move or dock.
  const spot = useFreeSpot(wrapRef, MINIMAP_BOX);
  // Collapsible: after a pan the minimap can sit over nodes (RC12 UI-05); the choice survives reloads.
  const [miniOpen, setMiniOpen] = useState(() => { try { return localStorage.getItem('ng.minimap') !== 'off'; } catch { return true; } });
  const toggleMini = () => setMiniOpen((o) => { try { localStorage.setItem('ng.minimap', o ? 'off' : 'on'); } catch { /* storage blocked: session-only */ } return !o; });

  /** Centre a flow point in the part of the canvas no panel, rail, control or dock covers, not in the raw canvas (RC9 N13). */
  const centerIn = useCallback((x: number, y: number, zoom: number, duration = 400) => {
    const inst = rfRef.current, el = wrapRef.current;
    if (!inst) return;
    autoFit.current = false;
    if (!el) return void inst.setCenter(x, y, { zoom, duration });
    const r = el.getBoundingClientRect(), i = viewInsets(el);
    void inst.setViewport({ zoom, x: i.left + (r.width - i.left - i.right) / 2 - x * zoom, y: i.top + (r.height - i.top - i.bottom) / 2 - y * zoom }, { duration });
  }, []);

  /** Refresh the placement target after pans, zooms, dock resizes and window resizes (N-05/N-10). */
  const syncViewCenter = useCallback(() => {
    const inst = rfRef.current, el = wrapRef.current;
    if (!inst || !el) return;
    const r = el.getBoundingClientRect(), i = viewInsets(el);
    const tl = inst.screenToFlowPosition({ x: r.left + i.left, y: r.top + i.top });
    const br = inst.screenToFlowPosition({ x: r.right - i.right, y: r.bottom - i.bottom });
    const avoid = overlayRects(el).map((o) => {
      const a = inst.screenToFlowPosition({ x: o.left, y: o.top }), z = inst.screenToFlowPosition({ x: o.right, y: o.bottom });
      return { x0: a.x, y0: a.y, x1: z.x, y1: z.y };
    });
    setViewCenter(() => ({ x: (tl.x + br.x) / 2, y: (tl.y + br.y) / 2, bounds: { x0: tl.x, y0: tl.y, x1: br.x, y1: br.y }, avoid }));
  }, [setViewCenter]);

  /** Select a node and pan/zoom the viewport to center it (search "locate"). */
  const locateNode = useCallback(
    (n: NodeModel) => {
      select({ nodeId: n.id });
      centerIn(n.x, n.y, 1.2);
    },
    [select, centerIn],
  );

  // BUG-08: "Open in Topology" (Problem Center) parks the node id in the ui
  // store; consume it here — SELECT the node (drives the React Flow `selected`
  // prop + the StatusBar), center the viewport, then clear the request. Store
  // instead of a window event so the request survives the workspace switch
  // (this canvas mounts after the dispatch); rfReady gates until the React
  // Flow instance exists so the centering isn't silently skipped.
  const focusNodeId = useUiStore((s) => s.focusNodeId);
  const setFocusNode = useUiStore((s) => s.setFocusNode);
  const [rfReady, setRfReady] = useState(false);
  // Frozen at mount: React Flow's initial fit runs deferred (after nodes are
  // measured) and consults the fitView prop AT THAT TIME — so the suppression
  // must hold for the whole mount, not just until the request is consumed
  // (clearing focusNodeId first flipped the prop back and the late fit
  // overrode setCenter; QA round 2).
  const [suppressInitialFit] = useState(() => Boolean(useUiStore.getState().focusNodeId));
  // Failed mutations (auto-cable, delete, re-port) surface as transient toasts (#29).
  const toast = useToast();
  // Annotation drag/resize produces a burst of local updates. Persist the full
  // validated list once that settles; revision 0 is the loaded server snapshot.
  const pendingAnnotationSave = useRef<(() => void) | null>(null);
  useEffect(() => {
    if (!projectId || annotationRevision === 0) return;
    const save = () => {
      pendingAnnotationSave.current = null;
      void projectsApi
        .updateAnnotations(projectId, annotationRows(useTopologyStore.getState().annotations))
        .catch(() => toast.error('Failed to save annotations — changes may revert on reload.'));
    };
    pendingAnnotationSave.current = save;
    const timer = window.setTimeout(save, 250);
    return () => window.clearTimeout(timer);
  }, [annotationRevision, projectId, toast]);
  // Leaving the canvas (tab or project switch) inside the debounce still saves.
  useEffect(() => () => pendingAnnotationSave.current?.(), [projectId]);
  // QA-visual #2: themed replacement for window.confirm — set by auto-layout
  // and delete to describe the pending action, consumed by one <ConfirmDialog>
  // rendered below the canvas.
  const [confirmRequest, setConfirmRequest] = useState<{
    title: string;
    message: string;
    confirmLabel: string;
    danger?: boolean;
    onConfirm: () => void;
  } | null>(null);
  useEffect(() => {
    if (!focusNodeId || !rfReady) return;
    const n = nodesMap.get(focusNodeId);
    if (!n) {
      // Stale id (node deleted) — drop the request and do the fit we suppressed.
      setFocusNode(null);
      fitAll();
      return;
    }
    select({ nodeId: focusNodeId });
    centerIn(n.x, n.y, 1.2);
    setFocusNode(null);
  }, [focusNodeId, rfReady, nodesMap, select, setFocusNode, fitAll, centerIn]);

  const simState = useUiStore((s) => s.simState);
  // While the sim runs, a powered node the API still reports 'stopped' is up (RC6 N06); down/errored states pass through.
  const effStatus = (n: NodeModel): NodeModel['status'] => (simState === 'running' && n.status === 'stopped' && n.power_state !== 'off' ? 'running' : n.status);
  // Project store Maps -> React Flow nodes/edges (memoized by identity).
  const selectedSet = useMemo(() => new Set(selectedNodeIds), [selectedNodeIds]);
  const networkRfNodes: Node<DeviceNodeData>[] = useMemo(
    () =>
      Array.from(nodesMap.values()).map((n) => {
        const member = protoActive && nodeInOverlay(n, overlays);
        return {
          id: n.id,
          type: 'device',
          position: { x: n.x, y: n.y },
          // The MiniMap reads OUR node objects (never the measured copies, as these are controlled), so without a
          // size it draws nothing: an empty box (QA F10). Real size still comes from measuring.
          initialWidth: NODE_W,
          initialHeight: NODE_H,
          zIndex: 20,
          selected: selectedSet.has(n.id),
          ariaLabel: `${n.name}, ${n.kind}, ${STATUS_LABEL[effStatus(n)]}`,
          data: {
            name: n.name,
            kind: n.kind,
            nos: n.nos,
            os: n.os,
            mode: n.mode,
            status: effStatus(n),
            ip: mgmtIp(n),
            gateway: nodeGateway(n),
            highlight: member,
            dim: protoActive && !member,
            icon: typeof n.intent?.icon === 'string' ? (n.intent.icon as string) : undefined,
            iconKind: networkIconKind(n),
            vendorBadge: vendorBadge(n),
          },
        };
      }),
    [nodesMap, selectedSet, overlays, protoActive, simState],
  );

  const rfNodes: Node<FlowNodeData>[] = useMemo(() => {
    const annotations = Array.from(annotationsMap.values(), (annotation) => ({
      id: annotation.id,
      type: 'annotation' as const,
      position: { x: annotation.x, y: annotation.y },
      width: annotation.width,
      height: annotation.height,
      initialWidth: annotation.width,
      initialHeight: annotation.height,
      zIndex: 0,
      selected: annotation.id === selectedAnnotationId,
      ariaLabel: `${annotation.kind} annotation${annotation.label ? `: ${annotation.label}` : ''}`,
      data: { annotation },
    }));
    return [...annotations, ...networkRfNodes];
  }, [annotationsMap, networkRfNodes, selectedAnnotationId]);
  const [flowNodes, setFlowNodes, onFlowNodesChange] = useNodesState<Node<FlowNodeData>>(rfNodes);
  const nodeDraggingRef = useRef(false);
  useEffect(() => {
    if (nodeDraggingRef.current) return;
    // Carry React Flow's measurement over to the rebuilt node objects. Without `measured` RF drops the handle bounds and
    // re-measures every node on any store change (a status tick, a rename): a hidden/repaint cycle each time (F-11),
    // and a re-measure that lands while the canvas is hidden or zero-sized never recovers, so every edge stays unrendered
    // until the canvas remounts (F-14).
    setFlowNodes((current) => {
      const measured = new Map(current.map((n) => [n.id, n.measured]));
      return rfNodes.map((n) => {
        const m = measured.get(n.id);
        return m?.width && m.height ? { ...n, measured: m } : n;
      });
    });
  }, [rfNodes, setFlowNodes]);
  const [viewportMoving, setViewportMoving] = useState(false);

  // Follow-the-packet animation (NG-CAP-04 MVP): latest fresh pulse per link.
  const pulses = useLabStore((s) => s.pulses);
  const pulseByLink = useMemo(() => {
    const map = new Map<string, (typeof pulses)[number]>();
    for (const p of pulses) map.set(p.linkId, p); // later pulses win
    return map;
  }, [pulses]);

  const rfEdges: Edge[] = useMemo(() => {
    const ends = Array.from(linksMap.values(), (l) => ({ id: l.id, source: ifaceNodeId(nodesMap, l.a_iface), target: ifaceNodeId(nodesMap, l.b_iface) }));
    // Icon centre of a DeviceNode: half its 144px width, 4px pad + 36px disc radius (floatingEdge ICON_TOP/DISC_R).
    const centers = new Map(Array.from(nodesMap.values(), (n) => [n.id, { x: n.x + NODE_W / 2, y: n.y + 40 }] as const));
    // Caption boxes hang under the icon: a cable under one is bowed away just like one under an icon (RC8 M21).
    // A caption is up to ~136 px wide, wider than one obstacle radius: two points cover its left and right halves (RC12 M21).
    for (const n of nodesMap.values()) for (const [k, dx] of [['capL', -40], ['capR', 40]] as const) centers.set(`${n.id}#${k}`, { x: n.x + NODE_W / 2 + dx, y: n.y + 98 });
    const bends = avoidNodes(ends, centers, parallelBends(ends, routing));
    return Array.from(linksMap.values()).map((l) => {
        const cable = cableByLink.get(l.id);
        const visual = topologyEdgeVisual({
          media: cable?.media,
          linkType: l.type,
          wiring: (l as LinkModel & { wiring?: string | null }).wiring,
          status: l.status ?? 'unknown',
        });
        const source = ifaceNodeId(nodesMap, l.a_iface);
        const target = ifaceNodeId(nodesMap, l.b_iface);
        const pulse = pulseByLink.get(l.id);
        // On a protocol overlay, keep only edges whose both ends are members.
        const onOverlay =
          !protoActive || (memberById(nodesMap, source, overlays) && memberById(nodesMap, target, overlays));
        const end = endData(nodesMap, l, visual.statusFill);
        // Telemetry overlay (twin): the cable shows the reported state, the end lights keep the simulated one.
        const seen = reported?.get(l.id);
        const hc = theme !== 'high-contrast' ? undefined
          : end.aFill === 'var(--ng-danger)' || end.bFill === 'var(--ng-danger)' ? (l.status === 'up' ? HC_LINK.port : HC_LINK[l.status ?? 'unknown'])
          : HC_LINK[l.status ?? 'unknown'];
        const paint = seen ? REPORTED_PAINT[seen.reported] : undefined;
        const badge = seen ? `${paint!.badge}${seen.mismatch ? ' \u2260 sim' : ''}` : hc?.badge;
        return {
          id: l.id,
          source,
          target,
          type: 'pulse',
          zIndex: 10,
          // Controlled edges: selection must come from the store or the selected styling never shows (F09).
          selected: l.id === selectedLinkId,
          // Accessible name instead of the link UUID (F20).
          ariaLabel: `${nodesMap.get(source)?.name ?? 'Unknown'} ${end.aPort ?? ''} to ${nodesMap.get(target)?.name ?? 'Unknown'} ${end.bPort ?? ''}`.replace(/ +/g, ' ').trim(),
          animated: false,
          style: {
            stroke: paint?.stroke ?? visual.stroke,
            strokeWidth: paint ? Math.max(visual.strokeWidth, 3) : visual.strokeWidth,
            strokeDasharray: paint ? paint.dash : (hc?.dash ?? visual.strokeDasharray),
            opacity: onOverlay ? visual.opacity : 0.12,
          },
          data: {
            type: l.type,
            bandwidth: l.bandwidth,
            pulse,
            pulseReverse: pulse ? pulse.fromNode === target : false,
            // Bandwidth pill shows whenever the link carries a rate (n8n-look),
            // no overlay required; no data → no label (never fabricated).
            label: `${visual.label}${l.bandwidth ? `, ${l.bandwidth >= 1000 ? `${l.bandwidth / 1000}G` : `${l.bandwidth}M`}` : ''}${cable?.label === 'estimate' ? `, ${cable.length_m} m estimate` : ''}`,
            mediaLabel: visual.label,
            statusFill: visual.statusFill,
            zigzag: visual.zigzag,
            rails: visual.rails,
            ...end,
            bend: bends.get(l.id) ?? 0,
            badge,
            // Stashed for onReconnect rollback (not rendered).
            a_iface: l.a_iface,
            b_iface: l.b_iface,
          },
        } as Edge;
      });
  }, [linksMap, nodesMap, cableByLink, pulseByLink, overlays, protoActive, routing, selectedLinkId, theme, reported]);
  const [hoverEdgeId, setHoverEdgeId] = useState<string | null>(null);
  /** Box select (Shift+drag), Ctrl/Shift+click: React Flow owns the gesture, the store follows (T-11). */
  const onSelectionChange: OnSelectionChangeFunc = useCallback(({ nodes }) => {
    if (useTopoUiStore.getState().tool === 'link') return;
    const ids = nodes.filter((n) => n.type === 'device').map((n) => n.id);
    const s = useTopologyStore.getState();
    if (ids.length > 1 || s.selectedNodeIds.length > 1) s.selectNodes(ids);
    // Enter/Space on a focused device (keyboard-only) selects it inside React Flow without a click: follow it (T-22).
    else { const k = keyboardSelectedNode(ids, s.selectedNodeId); if (k) s.select({ nodeId: k }); }
  }, []);

  /* --- Node drag: React Flow owns the live positions; persist on stop ------ */
  const dragStart = useRef<Position[]>([]);
  const onNodeDragStart: OnNodeDrag<Node<FlowNodeData>> = useCallback((_e, node, dragged) => {
    nodeDraggingRef.current = true;
    beginInteraction('topology-node');
    const nodes = useTopologyStore.getState().nodes;
    dragStart.current = (dragged.length > 0 ? dragged : [node]).flatMap((d) => {
      const n = nodes.get(d.id);
      return n ? [{ id: n.id, x: n.x, y: n.y }] : [];
    });
  }, []);

  const onNodeDragStop: OnNodeDrag<Node<FlowNodeData>> = useCallback((_e, node, draggedNodes) => {
    nodeDraggingRef.current = false;
    endInteraction('topology-node');
    const before = dragStart.current;
    const after = before.flatMap((b) => {
      const d = (draggedNodes.length > 0 ? draggedNodes : [node]).find((x) => x.id === b.id);
      return d && (d.position.x !== b.x || d.position.y !== b.y) ? [{ id: b.id, x: d.position.x, y: d.position.y }] : [];
    });
    if (after.length > 0) {
      const from = before.filter((b) => after.some((a) => a.id === b.id));
      recordEdit(projectId, { label: after.length === 1 ? 'Move device' : `Move ${after.length} devices`, undo: () => moveNodesNow(from), redo: () => moveNodesNow(after) });
    }
    commitDraggedNodePositions({
      nodes: draggedNodes.length > 0 ? draggedNodes : [node],
      annotations: annotationsMap,
      moveNode,
      updateAnnotation,
      persist: (id, x, y) => nodesApi.move(id, x, y),
      onError: () => toast.error('Failed to save the new position — it may revert on reload.'),
    });
  }, [annotationsMap, moveNode, toast, updateAnnotation, projectId]);

  const onViewportMoveStart = useCallback((e: unknown) => {
    if (e) autoFit.current = false; // a user pan/zoom (programmatic moves pass no event)
    setViewportMoving(true);
    beginInteraction('topology');
  }, []);
  const onViewportMoveEnd = useCallback(() => {
    setViewportMoving(false);
    endInteraction('topology');
    syncViewCenter();
  }, [syncViewCenter]);
  useEffect(() => () => {
    endInteraction('topology');
    endInteraction('topology-node');
  }, []);
  // Leaving a project (switch or unmount): collect the dropped graph now. The native window exposes gc() for this;
  // otherwise a 200-node canvas stayed resident (~600 MB) after going back to the project list (RC23 T-15).
  useEffect(() => () => {
    const gc = (window as { gc?: () => void }).gc;
    if (gc) window.setTimeout(gc, 1500);
  }, [projectId]);

  /* --- Auto-layout (E3): explicit, destructive, never runs on its own ------ */
  // Rewrites x,y for every node via the same move path drag-stop already uses
  // (local update + persisted PATCH), so it's a one-click "tidy up" rather than
  // a new persistence surface. No undo — a confirm is the ponytail-sized guard.
  const onAutoLayout = useCallback(() => {
    if (nodesMap.size === 0) return;
    setConfirmRequest({
      title: 'Auto-layout canvas',
      message: 'Repositions every node on this canvas by hierarchy. Ctrl+Z puts them back.',
      confirmLabel: 'Auto-layout',
      onConfirm: () => {
        const positions = hierarchyLayout(Array.from(nodesMap.values()), Array.from(linksMap.values()));
        const before = Array.from(positions.keys(), (id) => nodesMap.get(id)).flatMap((n) => (n ? [{ id: n.id, x: n.x, y: n.y }] : []));
        const after = Array.from(positions, ([id, pos]) => ({ id, x: pos.x, y: pos.y }));
        recordEdit(projectId, { label: 'Auto-layout', undo: () => moveNodesNow(before), redo: () => moveNodesNow(after) });
        for (const [id, pos] of positions) moveNode(id, pos.x, pos.y);
        // Apply the result to React Flow immediately, then fit once its measurements settle. This also recovers
        // controlled nodes whose live positions had been left behind by an interrupted drag.
        setFlowNodes((current) => current.map((node) => {
          const pos = positions.get(node.id);
          return pos ? { ...node, position: { x: pos.x, y: pos.y } } : node;
        }));
        window.setTimeout(() => fitAll(300), 50);
        void Promise.allSettled(
          Array.from(positions, ([id, pos]) => nodesApi.move(id, pos.x, pos.y)),
        ).then((results) => {
          const failed = results.filter((r) => r.status === 'rejected').length;
          if (failed > 0) {
            toast.error(
              `Auto-layout applied, but ${failed} node position${failed === 1 ? '' : 's'} failed to save — they may revert on reload.`,
            );
          }
        });
      },
    });
  }, [nodesMap, linksMap, moveNode, setFlowNodes, fitAll, projectId]);

  const onSelectionNode: NodeMouseHandler<Node<FlowNodeData>> = useCallback(
    (e, node) => {
      if (node.type === 'annotation') {
        if (tool !== 'link') select({ annotationId: node.id });
        return;
      }
      if (tool !== 'link') {
        if (!(e.shiftKey || e.ctrlKey || e.metaKey)) select({ nodeId: node.id });
        return;
      }
      // Link mode never selects: drop the DOM focus so :focus-visible cannot paint a ring the store does not know (RC8 N09).
      (e.currentTarget as HTMLElement).blur();
      if (!cableStart) setPortTarget({ nodeId: node.id, phase: 'source' });
      else if (cableStart.nodeId === node.id) toast.error('Choose a different device for the other cable end.');
      else setPortTarget({ nodeId: node.id, phase: 'target' });
    },
    [tool, cableStart, select],
  );

  /* --- Delete: confirm (nodes cascade their links), call the API, only then
   * touch the store — a failed DELETE must leave the object in place. -------- */
  // The last device deleted keeps a one-click Undo chip while it is still the newest step (RC9 R13), for 15 s (R19-07).
  const [lastDelete, setLastDelete] = useState<string | null>(null);
  const historyTop = useHistoryStore((s) => s.past[s.past.length - 1]?.label);
  const undo = useHistoryStore((s) => s.undo);
  useEffect(() => {
    if (!lastDelete) return;
    const timer = window.setTimeout(() => setLastDelete(null), 15000);
    return () => window.clearTimeout(timer);
  }, [lastDelete]);
  const deleteNode = useCallback(
    (id: string) => {
      const node = nodesMap.get(id);
      const snapshot = nodeSnapshot(id);
      if (!node || !snapshot) return;
      const linkCount = snapshot.links.length;
      const message =
        linkCount > 0
          ? `Its ${linkCount} connected link${linkCount === 1 ? '' : 's'} will be deleted too. Undo with Ctrl+Z.`
          : 'Undo with Ctrl+Z.';
      setConfirmRequest({
        title: `Delete "${node.name}"?`,
        message,
        confirmLabel: 'Delete',
        danger: true,
        onConfirm: () => {
          const label = `Delete ${node.name}`;
          void withFeeds(snapshot)
            .then(async (snap) => { await deleteNodeNow(id); recordEdit(projectId, nodeEntry(label, snap, false)); setLastDelete(label); })
            .catch(() => toast.error(`Failed to delete "${node.name}". It was not removed — try again.`));
        },
      });
    },
    [nodesMap, projectId],
  );

  // T-11: box/Shift/Ctrl+A selections delete together, one confirm and one undo step.
  const deleteNodes = useCallback(
    (ids: string[]) => {
      const snaps = ids.flatMap((id) => nodeSnapshot(id) ?? []);
      if (snaps.length === 0) return;
      const linkCount = new Set(snaps.flatMap((s) => s.links.map((l) => l.id))).size;
      setConfirmRequest({
        title: `Delete ${snaps.length} devices?`,
        message: `${linkCount > 0 ? `Their ${linkCount} connected link${linkCount === 1 ? '' : 's'} will be deleted too. ` : ''}Undo with Ctrl+Z.`,
        confirmLabel: `Delete ${snaps.length}`,
        danger: true,
        onConfirm: () => {
          void (async () => {
            const gone: typeof snaps = [];
            try {
              for (const snap of await Promise.all(snaps.map(withFeeds))) {
                await deleteNodesNow([snap.node.id]);
                gone.push(snap);
              }
            } catch {
              toast.error(`Deleted ${gone.length} of ${snaps.length} devices; "${snaps[gone.length]?.node.name}" could not be removed — try again.`);
            }
            if (gone.length === 0) return;
            const label = `Delete ${gone.length} devices`;
            recordEdit(projectId, nodesEntry(label, gone, false));
            setLastDelete(label);
          })();
        },
      });
    },
    [projectId],
  );

  /* --- Copy / paste / duplicate / select all (T-01): same history as every other canvas edit --- */
  const pasteFrom = useCallback(async (clip: CanvasClip, offset: number, verb: 'Paste' | 'Duplicate') => {
    if (!projectId) return;
    try {
      const snaps = await pasteClip(clip, projectId, offset);
      recordEdit(projectId, nodesEntry(snaps.length === 1 ? `${verb} ${snaps[0]?.node.name}` : `${verb} ${snaps.length} devices`, snaps, true));
      useTopologyStore.getState().selectNodes(snaps.map((s) => s.node.id));
    } catch (err) {
      toast.error(`${verb} failed: ${(err as { message?: string } | null)?.message ?? 'unknown error'}. Nothing was added.`);
    }
  }, [projectId]);
  const copySelection = useCallback((ids: string[]) => {
    const clip = copyNodes(ids);
    if (!clip) return false;
    clipboard = clip;
    pasteCount = 0;
    toast.info(`Copied ${clip.nodes.length === 1 ? clip.nodes[0]?.name : `${clip.nodes.length} devices`}${clip.links.length ? ` and ${clip.links.length} link${clip.links.length === 1 ? '' : 's'} between them` : ''}. Ctrl+V pastes.`);
    return true;
  }, []);
  // One step is at least ~40 screen px, so a copy zoomed far out does not land on top of its original.
  const pasteStep = () => Math.max(PASTE_STEP, Math.round(40 / (rfRef.current?.getZoom() ?? 1)));
  const pasteClipboard = useCallback(() => {
    if (clipboard) void pasteFrom(clipboard, pasteStep() * ++pasteCount, 'Paste');
  }, [pasteFrom]);
  const duplicate = useCallback((ids: string[]) => {
    const clip = copyNodes(ids);
    if (clip) void pasteFrom(clip, pasteStep(), 'Duplicate');
  }, [pasteFrom]);
  const selectAll = useCallback(() => {
    useTopoUiStore.getState().setTool('select');
    useTopologyStore.getState().selectNodes(Array.from(useTopologyStore.getState().nodes.keys()));
  }, []);

  const deleteLink = useCallback(
    (id: string) => {
      const link = linksMap.get(id);
      if (!link) return;
      const entry = linkEntry('Delete link', link, false);
      void deleteLinkNow(id)
        .then(() => recordEdit(projectId, entry))
        .catch(() => toast.error('Failed to delete link. It was not removed — try again.'));
    },
    [linksMap, projectId],
  );

  const deleteAnnotation = useCallback(
    (id: string) => {
      // No confirm: Ctrl+Z brings a shape back exactly (F-07).
      if (annotationsMap.has(id)) removeAnnotation(id);
    },
    [annotationsMap, removeAnnotation],
  );

  // Shared by the toolbar button, the Inspector's delete button, and the
  // Delete/Backspace key below — one entry point, one confirm/error path.
  useEffect(() => {
    const run = () => {
      if (selectedAnnotationId) deleteAnnotation(selectedAnnotationId);
      else if (selectedNodeIds.length > 1) deleteNodes(selectedNodeIds);
      else if (selectedNodeId) deleteNode(selectedNodeId);
      else if (selectedLinkId) deleteLink(selectedLinkId);
    };
    setDeleteSelected(run);

    const onKeyDown = (e: KeyboardEvent) => {
      // Never hijack keys while typing (Inspector's hostname field, the console etc) or over a modal.
      if (isTyping(e.target) || useUiStore.getState().activeModal) return;
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey) {
        const k = e.key.toLowerCase();
        if (k === 'a') { e.preventDefault(); selectAll(); }
        // A text selection elsewhere in the window keeps the browser's own copy.
        else if (k === 'c' && selectedNodeIds.length > 0 && !window.getSelection()?.toString()) { if (copySelection(selectedNodeIds)) e.preventDefault(); }
        else if (k === 'v' && clipboard) { e.preventDefault(); pasteClipboard(); }
        else if (k === 'd' && selectedNodeIds.length > 0) { e.preventDefault(); duplicate(selectedNodeIds); }
        return;
      }
      if (e.key !== 'Delete' && e.key !== 'Backspace') return;
      if (!selectedNodeIds.length && !selectedLinkId && !selectedAnnotationId) return;
      e.preventDefault();
      run();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      setDeleteSelected(null);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [selectedNodeId, selectedNodeIds, selectedLinkId, selectedAnnotationId, deleteNode, deleteNodes, deleteLink, deleteAnnotation, setDeleteSelected, selectAll, copySelection, pasteClipboard, duplicate]);

  /* --- Right-click menus (T-01): device, link, empty canvas --------------- */
  const [menu, setMenu] = useState<CanvasMenu | null>(null);
  const closeMenu = useCallback(() => setMenu(null), []);
  const menuAt = (e: { clientX: number; clientY: number }) => {
    const r = wrapRef.current?.getBoundingClientRect();
    return { x: e.clientX - (r?.left ?? 0), y: e.clientY - (r?.top ?? 0) };
  };
  const onNodeContextMenu: NodeMouseHandler<Node<FlowNodeData>> = useCallback((e, node) => {
    e.preventDefault();
    if (node.type === 'annotation') {
      select({ annotationId: node.id });
      setMenu({ ...menuAt(e), title: 'Shape', items: [{ label: 'Delete', hint: 'Del', danger: true, onSelect: () => deleteAnnotation(node.id) }] });
      return;
    }
    const s = useTopologyStore.getState();
    const many = s.selectedNodeIds.length > 1 && s.selectedNodeIds.includes(node.id);
    const ids = many ? s.selectedNodeIds : [node.id];
    if (!many) select({ nodeId: node.id });
    const single = [
      { label: 'Open console', onSelect: () => { select({ nodeId: node.id }); useUiStore.getState().setDrawerTab('console'); } },
      { label: 'Rename…', onSelect: () => { select({ nodeId: node.id }); window.setTimeout(() => document.querySelector<HTMLInputElement>('input[aria-label="Hostname"]')?.select(), 150); } },
    ];
    setMenu({
      ...menuAt(e),
      title: many ? `${ids.length} devices selected` : s.nodes.get(node.id)?.name,
      items: [
        ...(many ? [] : single),
        { label: 'Copy', hint: 'Ctrl+C', onSelect: () => void copySelection(ids) },
        { label: 'Duplicate', hint: 'Ctrl+D', onSelect: () => duplicate(ids) },
        { label: many ? `Delete ${ids.length} devices` : 'Delete', hint: 'Del', danger: true, onSelect: () => (many ? deleteNodes(ids) : deleteNode(node.id)) },
      ],
    });
  }, [select, deleteAnnotation, copySelection, duplicate, deleteNodes, deleteNode]);
  const onEdgeContextMenu = useCallback((e: React.MouseEvent, edge: Edge) => {
    e.preventDefault();
    select({ linkId: edge.id });
    setMenu({
      ...menuAt(e),
      title: 'Link',
      items: [
        { label: 'Edit in Inspector', onSelect: () => select({ linkId: edge.id }) },
        { label: 'Delete link', hint: 'Del', danger: true, onSelect: () => deleteLink(edge.id) },
      ],
    });
  }, [select, deleteLink]);
  const onPaneContextMenu = useCallback((e: React.MouseEvent | MouseEvent) => {
    e.preventDefault();
    const at = rfRef.current?.screenToFlowPosition({ x: e.clientX, y: e.clientY });
    setMenu({
      ...menuAt(e),
      items: [
        { label: 'Add device here…', hint: 'A', onSelect: () => openPicker(at) },
        { label: clipboard ? `Paste ${clipboard.nodes.length === 1 ? clipboard.nodes[0]?.name : `${clipboard.nodes.length} devices`}` : 'Paste', hint: 'Ctrl+V', disabled: !clipboard, onSelect: pasteClipboard },
        { label: 'Select all', hint: 'Ctrl+A', disabled: nodesMap.size === 0, onSelect: selectAll },
        { label: 'Fit view', hint: 'F', disabled: nodesMap.size === 0, onSelect: () => fitAll() },
      ],
    });
  }, [openPicker, pasteClipboard, selectAll, fitAll, nodesMap.size]);
  const onSelectionContextMenu = useCallback((e: React.MouseEvent, nodes: Node<FlowNodeData>[]) => {
    const first = nodes.find((n) => n.type === 'device');
    if (first) onNodeContextMenu(e, first);
    else e.preventDefault();
  }, [onNodeContextMenu]);

  const attachPhysicalCable = useCallback(
    (link: LinkModel, plannedMedia?: CableMedia | null) => {
      const media = plannedMedia ?? mediaForIfaceTypes(
        ifaceType(nodesMap, link.a_iface),
        ifaceType(nodesMap, link.b_iface),
      );
      if (!media) return;
      void physicalApi
        .createCable({ project_id: link.project_id, link_id: link.id, media, length_m: 1, label: 'estimate' })
        .then((cable) => {
          queryClient.setQueryData<Topology>(['topology', link.project_id], (current) => current
            ? { ...current, cables: [...(current.cables ?? []).filter((item) => item.link_id !== link.id), cable] }
            : current);
        })
        .catch(() => {
          toast.error('The logical link was created, but its cable plan was not. The edge remains marked “not yet planned”.');
        });
    },
    [nodesMap, queryClient],
  );

  const cacheRePort = useCallback((project: string, applied: AppliedRePort) => {
    upsertLink(applied.link);
    queryClient.setQueryData<Topology>(['topology', project], (current) => current
      ? {
          ...current,
          links: current.links.map((item) => (item.id === applied.link.id ? applied.link : item)),
          cables: (current.cables ?? []).map((item) => (item.id === applied.cable?.id ? applied.cable : item)),
        }
      : current);
    void queryClient.invalidateQueries({ queryKey: ['plant', project] });
  }, [queryClient, upsertLink]);

  const commitRePort = useCallback(async (plan: ReturnType<typeof planRePort>) => {
    const applied = await applyRePort(plan, 'after');
    cacheRePort(plan.projectId, applied);
    rememberRePort(applied.undoPlan);
  }, [cacheRePort, rememberRePort]);

  const undoRePort = useCallback(() => {
    if (!lastRePort || lastRePort.projectId !== projectId) return;
    void applyRePort(lastRePort, 'before')
      .then((applied) => {
        cacheRePort(lastRePort.projectId, applied);
        clearRePort();
      })
      .catch((error) => {
        void queryClient.invalidateQueries({ queryKey: ['topology', projectId] });
        toast.error(`Undo failed. ${rePortErrorMessage(error)}`);
      });
  }, [lastRePort, projectId, cacheRePort, clearRePort, queryClient]);

  const createCableLink = useCallback(
    async (aNodeId: string, bNodeId: string, aPort: Interface, bPort: Interface, replace?: LinkModel) => {
      if (!projectId || aNodeId === bNodeId) return;
      const compatibility = portCompatibility(aPort, bPort, replace ? 'auto' : cableChoice); // a re-port keeps its cable
      if (!compatibility.ok) {
        toast.error(compatibility.reason);
        return;
      }
      const duplicate = Array.from(linksMap.values()).some((link) => {
        if (link.id === replace?.id) return false;
        const source = ifaceNodeId(nodesMap, link.a_iface);
        const target = ifaceNodeId(nodesMap, link.b_iface);
        return (source === aNodeId && target === bNodeId) || (source === bNodeId && target === aNodeId);
      });
      if (duplicate) {
        toast.error('These devices already have a link. Re-port the existing cable instead.');
        return;
      }

      if (replace) {
        const movedEnd = replace.a_iface === aPort.id ? 'b' : replace.b_iface === aPort.id ? 'a' : null;
        if (!movedEnd) {
          toast.error('The fixed cable end no longer matches this link. Refresh and try again.');
          return;
        }
        const cable = cableByLink.get(replace.id) ?? null;
        const plan = planRePort(
          replace,
          movedEnd,
          aPort,
          bPort,
          cable,
          cable?.length_m ?? 1,
        );
        try {
          await commitRePort(plan);
        } catch (error) {
          void queryClient.invalidateQueries({ queryKey: ['topology', projectId] });
          toast.error(rePortErrorMessage(error));
        }
        return;
      }

      const tempId = `tmp-${aNodeId}-${bNodeId}-${Date.now()}`;
      upsertLink({
        id: tempId,
        project_id: projectId,
        a_iface: aPort.id,
        b_iface: bPort.id,
        type: compatibility.linkType,
        bandwidth: Math.min(aPort.speed, bPort.speed),
        delay: 1,
        loss: 0,
        mtu: Math.min(aPort.mtu, bPort.mtu),
        status: 'up',
      });
      try {
        const real = await linksApi.create({ project_id: projectId, a_iface: aPort.id, b_iface: bPort.id, type: compatibility.linkType });
        removeLink(tempId);
        upsertLink(real);
        recordEdit(projectId, linkEntry('Add link', real, true));
        // F01: a topology GET already in flight was read before this link existed (the server marks both
        // ports used first, then adds the link). Landing late, its snapshot replaced the store and the new
        // link vanished until restart, while the port's peer_link_id pointed at it ("Unknown" remote).
        // Drop that stale response, then refetch: also brings the server-side port updates
        // (peer_link_id, auto-provisioned ethN) the store never receives otherwise.
        await queryClient.cancelQueries({ queryKey: ['topology', projectId] });
        void queryClient.invalidateQueries({ queryKey: ['topology', projectId] });
        attachPhysicalCable(real, compatibility.media);
      } catch {
        removeLink(tempId);
        toast.error('Cable creation failed. No link was added.');
      }
    },
    [projectId, cableChoice, linksMap, nodesMap, cableByLink, removeLink, upsertLink, attachPhysicalCable, commitRePort, queryClient],
  );

  /* --- Link creation ------------------------------------------------------- */
  const onConnect = useCallback(
    (conn: Connection) => {
      if (!conn.source || !conn.target || !projectId) return;
      const aPort = candidatePorts(nodesMap.get(conn.source)?.interfaces ?? [], conn.source).find((port) => port.peer_link_id == null);
      const bPort = candidatePorts(nodesMap.get(conn.target)?.interfaces ?? [], conn.target).find((port) => port.peer_link_id == null);
      if (!aPort || !bPort) {
        toast.error('No free ports are available for this cable.');
        return;
      }
      void createCableLink(conn.source, conn.target, aPort, bPort);
    },
    [nodesMap, projectId, createCableLink],
  );

  /* --- Edge reconnect: drag endpoint of an existing edge to a new node ------ */
  const onReconnect = useCallback(
    (oldEdge: Edge, newConnection: Connection) => {
      if (!newConnection.source || !newConnection.target || !projectId) return;
      const oldLink = linksMap.get(oldEdge.id);
      if (!oldLink) return;
      const movedSource = newConnection.source !== oldEdge.source;
      const fixedNodeId = movedSource ? oldEdge.target : oldEdge.source;
      const fixedIfaceId = movedSource ? oldLink.b_iface : oldLink.a_iface;
      const fixedPort = nodesMap.get(fixedNodeId)?.interfaces.find((port) => port.id === fixedIfaceId);
      const nextNodeId = movedSource ? newConnection.source : newConnection.target;
      if (!fixedPort || fixedNodeId === nextNodeId) return;
      setCableStart({ nodeId: fixedNodeId, port: fixedPort });
      setPortTarget({ nodeId: nextNodeId, phase: 'target', replace: oldLink });
    },
    [nodesMap, linksMap, projectId],
  );

  /* --- Drag-drop device creation from the palette -------------------------- */
  const onDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.dataTransfer.dropEffect = 'copy';
  }, []);

  const onDrop = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault();
      if (!projectId || !rfRef.current) return;
      const key = e.dataTransfer.getData('application/netgeo-device');
      if (!key) return;
      const pos = rfRef.current.screenToFlowPosition({ x: e.clientX, y: e.clientY });
      placeDevice(projectId, key, pos);
    },
    [projectId],
  );

  /* --- Double-click empty canvas → quick-add at that point (design §5.2) ---- */
  const onDoubleClick = useCallback(
    (e: React.MouseEvent) => {
      // Only the empty pane, not a node/edge/control, opens the picker.
      const el = e.target as HTMLElement;
      if (!el.classList.contains('react-flow__pane') || !rfRef.current) return;
      if (annotationToolKind(tool)) return;
      const pos = rfRef.current.screenToFlowPosition({ x: e.clientX, y: e.clientY });
      openPicker(pos);
    },
    [openPicker, tool],
  );

  const onPaneClick = useCallback(() => {
    // Shape tools place on pointer-up (drawShape), the click that follows must not clear that selection.
    if (!annotationToolKind(tool)) select({ nodeId: null, linkId: null });
  }, [select, tool]);

  /* --- Shape tools: drag on the pane draws the box, a plain click drops the default size (F-12) --- */
  const [draw, setDraw] = useState<{ x0: number; y0: number; x1: number; y1: number } | null>(null);
  const setTool = useTopoUiStore((s) => s.setTool);
  const onDrawStart = useCallback((e: React.PointerEvent) => {
    const kind = annotationToolKind(tool), inst = rfRef.current;
    if (!kind || !inst || e.button !== 0 || !(e.target as HTMLElement).classList.contains('react-flow__pane')) return;
    const el = e.currentTarget as HTMLElement;
    const r = el.getBoundingClientRect();
    el.setPointerCapture(e.pointerId);
    const box = { x0: e.clientX - r.left, y0: e.clientY - r.top, x1: e.clientX - r.left, y1: e.clientY - r.top };
    setDraw(box);
    const move = (ev: PointerEvent) => { box.x1 = ev.clientX - r.left; box.y1 = ev.clientY - r.top; setDraw({ ...box }); };
    const up = (ev: PointerEvent) => {
      el.removeEventListener('pointermove', move);
      el.removeEventListener('pointerup', up);
      setDraw(null);
      const a = inst.screenToFlowPosition({ x: r.left + box.x0, y: r.top + box.y0 });
      const b = inst.screenToFlowPosition({ x: ev.clientX, y: ev.clientY });
      const dragged = Math.abs(ev.clientX - r.left - box.x0) > 6 || Math.abs(ev.clientY - r.top - box.y0) > 6;
      const shape = createAnnotation(kind, a.x, a.y);
      const annotation = dragged
        ? { ...shape, x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), width: Math.max(40, Math.abs(b.x - a.x)), height: Math.max(24, Math.abs(b.y - a.y)) }
        : shape;
      upsertAnnotation(annotation);
      select({ annotationId: annotation.id });
      setTool('select');
    };
    el.addEventListener('pointermove', move);
    el.addEventListener('pointerup', up);
  }, [tool, upsertAnnotation, select, setTool]);

  useEffect(() => {
    if (tool === 'link') return;
    setCableStart(null);
    setPortTarget(null);
  }, [tool]);

  const portTargetNode = portTarget ? nodesMap.get(portTarget.nodeId) : undefined;
  const pickPort = (port: Interface) => {
    if (!portTarget) return;
    if (portTarget.phase === 'source') {
      setCableStart({ nodeId: portTarget.nodeId, port });
      setPortTarget(null);
      return;
    }
    if (cableStart) void createCableLink(cableStart.nodeId, portTarget.nodeId, cableStart.port, port, portTarget.replace);
    setCableStart(null);
    setPortTarget(null);
  };

  const cancelCable = () => {
    setCableStart(null);
    setPortTarget(null);
  };
  // When the canvas is resized (the Console docks or grows), a selected node pushed out of view is panned back (RC7 M05).
  const selectedRef = useRef<NodeModel | undefined>(undefined);
  selectedRef.current = selectedNodeId ? nodesMap.get(selectedNodeId) : undefined;
  useEffect(() => {
    const el = wrapRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    // Any device under the toolbar, chips or a panel. Cut by the canvas edge (the docked panel took the room below it)
    // counts; a node the user panned fully out of view does not.
    const anyCovered = (inst: ReactFlowInstance<Node<FlowNodeData>, Edge>) => {
      const { x, y, zoom } = inst.getViewport();
      const c = el.getBoundingClientRect(), over = overlayRects(el);
      return inst.getNodes().some((nd) => {
        const l = c.left + nd.position.x * zoom + x, t = c.top + nd.position.y * zoom + y;
        const cw = NODE_W * zoom, ch = NODE_H * zoom, inside = l >= c.left && t >= c.top && l + cw <= c.right && t + ch <= c.bottom;
        if (!inside && l < c.right && t < c.bottom && l + cw > c.left && t + ch > c.top) return true;
        return over.some((o) => l < o.right && l + cw > o.left && t < o.bottom && t + ch > o.top);
      });
    };
    // Wait for the zoom controls / minimap to settle beside the new panel before measuring what is covered (RC9 N13).
    let timer = 0;
    const ro = new ResizeObserver(() => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        const inst = rfRef.current, n = selectedRef.current;
        if (!inst) return;
        syncViewCenter();
        if (autoFit.current) { fitAll(300); return; }
        const { x, y, zoom } = inst.getViewport(), w = el.clientWidth, h = el.clientHeight, i = viewInsets(el);
        // A resize (dock opened/grown, window narrowed) that leaves any node under the toolbar, chips or a panel refits the whole graph (RC12 UI-04/UI-10).
        if (anyCovered(inst)) { fitAll(300); return; }
        if (!n) return;
        const l = n.x * zoom + x, t = n.y * zoom + y;
        if (l < i.left || t < i.top || l + NODE_W * zoom > w - i.right || t + NODE_H * zoom > h - i.bottom) centerIn(n.x + NODE_W / 2, n.y + NODE_H / 2, zoom, 300);
      }, 150);
    });
    ro.observe(el);
    // A docked Inspector or drawer lies OVER the canvas without resizing it, so the observer above never saw it: the
    // fitted graph stayed half under the panel, and stayed shrunk once it closed (RC23 F-28). Watch the covers too.
    const key = () => { const i = viewInsets(el); return [i.top, i.right, i.bottom, i.left].map(Math.round).join(); };
    let covers = key(), coverTimer = 0, squeezed = false;
    const onCovers = () => {
      window.clearTimeout(coverTimer);
      coverTimer = window.setTimeout(() => {
        const next = key(), inst = rfRef.current, n = selectedRef.current;
        if (next === covers || !inst) return;
        covers = next;
        syncViewCenter();
        if (autoFit.current) {
          // Refit only when the panel hides a device, and once more when it lets go. Doing it on every open/close moved
          // the whole graph from under the pointer: the click after the first one missed its device (QA 20 Dec 2026).
          const hidden = anyCovered(inst);
          if (hidden || squeezed) fitAll(300);
          squeezed = hidden;
          return;
        }
        // A view the user zoomed keeps its zoom: only the selected device is brought out from under the panel.
        const { x, y, zoom } = inst.getViewport(), w = el.clientWidth, h = el.clientHeight, i = viewInsets(el);
        if (!n) return;
        const l = n.x * zoom + x, t = n.y * zoom + y;
        if (l < i.left || t < i.top || l + NODE_W * zoom > w - i.right || t + NODE_H * zoom > h - i.bottom) centerIn(n.x + NODE_W / 2, n.y + NODE_H / 2, zoom, 300);
      }, 150);
    };
    const mo = new MutationObserver((recs) => { if (recs.some((r) => !(r.target as Element).closest?.('.react-flow__renderer'))) onCovers(); });
    mo.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['style', 'class', 'data-docked', 'data-collapsed'] });
    return () => { window.clearTimeout(timer); window.clearTimeout(coverTimer); ro.disconnect(); mo.disconnect(); };
  }, [centerIn, fitAll, syncViewCenter]);
  // Esc drops a chosen cable start first (capture, like the port picker); the next Esc leaves Link mode (RC7 M07).
  useEffect(() => {
    if (!cableStart) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      e.stopPropagation();
      setCableStart(null);
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [cableStart]);

  return (
    <div
      ref={wrapRef}
      onPointerDown={onDrawStart}
      className={cn('relative h-full w-full', tool === 'link' && 'ng-link-mode', annotationToolKind(tool) && 'cursor-crosshair')}
      onDragOver={onDragOver}
      onDrop={onDrop}
      onDoubleClick={onDoubleClick}
    >
      <ReactFlow
        onInit={(inst) => {
          rfRef.current = inst;
          setRfReady(true);
          // Register the fit action so the global `F` shortcut and the command
          // palette can fit the view without holding the React Flow instance.
          setFit(() => fitAll());
          // RF's own first fit runs before the minimap and toolbars have measured their spots: redo it once they have (RC8 M11).
          if (!suppressInitialFit) setTimeout(() => fitAll(0), 300);
          // New devices land at a free spot around the centre of the visible canvas (F08).
          syncViewCenter();
          // Register a "center on point" action so the event ledger can bring a
          // clicked event's device into view (design §6.4).
          setCenterOn((x, y) => centerIn(x, y, 1.2));
        }}
        nodes={flowNodes}
        edges={rfEdges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        onNodesChange={onFlowNodesChange}
        onNodeDragStart={onNodeDragStart}
        onNodeDragStop={onNodeDragStop}
        onMoveStart={onViewportMoveStart}
        onMoveEnd={onViewportMoveEnd}
        onNodeClick={onSelectionNode}
        onConnect={onConnect}
        onReconnect={onReconnect}
        onPaneClick={onPaneClick}
        onSelectionChange={onSelectionChange}
        // Shift+drag boxes the devices it touches, not only those fully inside it (T-01); Ctrl/Shift+click adds one.
        selectionMode={SelectionMode.Partial}
        multiSelectionKeyCode={['Control', 'Meta', 'Shift']}
        onNodeContextMenu={onNodeContextMenu}
        onEdgeContextMenu={onEdgeContextMenu}
        onPaneContextMenu={onPaneContextMenu}
        onSelectionContextMenu={onSelectionContextMenu}
        onEdgeClick={(_e, edge) => select({ linkId: edge.id })}
        onEdgeMouseEnter={(_e, edge) => setHoverEdgeId(edge.id)}
        onEdgeMouseLeave={() => setHoverEdgeId(null)}
        connectionMode={ConnectionMode.Loose}
        // BUG-02: links are made by DRAGGING a port to another port. Disabling
        // click-to-connect kills React Flow's pending click-connect state — the
        // one that turned every stray click after a link into a phantom edge.
        connectOnClick={false}
        // Figma-style live connection preview (dashed bezier with glow dot).
        connectionLineComponent={ConnectionLine}
        // ±30px snap radius so dragged connections snap to the nearest port (n8n feel).
        connectionRadius={30}
        // A focus request pending at mount suppresses the initial whole-graph
        // fit for this mount (see suppressInitialFit above) so it can't
        // override the focus-node setCenter (BUG-08).
        fitView={!suppressInitialFit}
        fitViewOptions={initialFit}
        zoomOnDoubleClick={false}
        // A shape tool owns the left-drag (draw); panning stays on the middle/right button meanwhile.
        panOnDrag={annotationToolKind(tool) ? [1, 2] : true}
        elevateNodesOnSelect={false}
        snapToGrid
        snapGrid={[16, 16]}
        minZoom={0.1}
        maxZoom={2.5}
        onlyRenderVisibleElements={nodesMap.size > VISIBLE_ONLY_ABOVE}
        proOptions={{ hideAttribution: true }}
        defaultEdgeOptions={{ type: 'pulse', reconnectable: true }}
      >
        <Background variant={BackgroundVariant.Dots} gap={20} size={1} color="var(--ng-border)" />
        <LinkLabels edges={rfEdges} activeId={hoverEdgeId ?? selectedLinkId} moving={viewportMoving} />
        <Controls
          position="bottom-right"
          style={{ marginRight: 15 + spot.dockRight, marginBottom: 15 + spot.dockBottom + (miniOpen ? spot.lift : 0) }}
          data-occupant
          className="!border-fg/10 !bg-fg/5 backdrop-blur"
          // The built-in fit button runs RF's own fit (default padding, no insets, no zoom floor) and lands after ours: replaced below (RC5 R01, RC8 N17).
          showFitView={false}
        >
          <ControlButton onClick={() => fitAll()} aria-label="Fit view" title="Fit view">
            <Maximize className="h-3 w-3" />
          </ControlButton>
          <ControlButton
            onClick={() => projectId && setEdgeRouting(projectId, routing === 'straight' ? 'curve' : 'straight')}
            aria-label={routing === 'straight' ? 'Cables: straight. Switch to gentle curves' : 'Cables: curved. Switch to straight'}
          >
            <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.5">
              <path d={routing === 'straight' ? 'M2 13L14 3' : 'M2 13Q4 4 14 3'} />
            </svg>
          </ControlButton>
        </Controls>

        {portTarget && portTargetNode && (
          <Panel position="top-center" className="!mt-14">
            <PortPopover
              node={portTargetNode}
              source={portTarget.phase === 'target' ? cableStart?.port : undefined}
              choice={cableChoice}
              currentLinkId={portTarget.replace?.id}
              onPick={pickPort}
              onClose={cancelCable}
            />
          </Panel>
        )}

        <Panel position="top-left" className="!m-3" data-occupant>
          {/* One flex-col owns every top-left element (design 12-UI §2.4): a
              workspace (twin/edu) can inject its own bar via `topLeftExtra` and
              it stacks above the canvas's own chips/toolbar row with a
              coordinated gap — never a second absolutely-positioned layer that
              happens to land in the same corner. */}
          <div className={cn('flex flex-col items-start gap-2', topLeftExtra && 'max-xl:pl-24')}>
            {topLeftExtra}
            <OverlayChips />
            {tool === 'link' && (
              <CableModeBar
                choice={cableChoice}
                onChoice={setCableChoice}
                hint={cableStart ? `A: ${nodesMap.get(cableStart.nodeId)?.name}, ${cableStart.port.name}. Click device B.` : 'Click device A, choose a free port, then click device B.'}
              />
            )}
            {lastDelete && historyTop === lastDelete && (
              <button
                type="button"
                onClick={() => { setLastDelete(null); void undo(); }}
                className="flex min-h-9 items-center gap-1.5 rounded-lg border border-fg/15 bg-panel px-3 text-xs text-fg/80 shadow-glass transition-colors hover:bg-fg/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fg/60"
              >
                <Undo2 className="size-3.5" aria-hidden /> {lastDelete.replace(/^Delete /, 'Deleted ')} · Undo
              </button>
            )}
            {lastRePort?.projectId === projectId && (
              <button
                type="button"
                onClick={undoRePort}
                className="flex min-h-9 items-center gap-1.5 rounded-lg border border-fg/15 bg-panel px-3 text-xs text-fg/80 shadow-glass transition-colors hover:bg-fg/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fg/60"
              >
                <Undo2 className="size-3.5" aria-hidden /> Undo re-port
              </button>
            )}
            <div className="flex items-start gap-2">
              <CanvasToolbar
                nodes={nodesMap.size}
                allNodes={nodesMap}
                onLocate={locateNode}
                onAddDevice={() => openPicker()}
              />
              <button
                onClick={onAutoLayout}
                disabled={nodesMap.size === 0}
                title="Auto-layout (hierarki) — repositions every node (Ctrl+Z to undo)"
                aria-label="Auto-layout hierarchy"
                className="glass flex shrink-0 items-center gap-1.5 rounded-lg border border-fg/10 px-2.5 py-1.5 text-xs font-medium text-fg/70 shadow-glass hover:bg-fg/10 hover:text-fg/90 disabled:pointer-events-none disabled:opacity-40"
              >
                <Waypoints className="h-3.5 w-3.5" />
                Auto-layout
              </button>
            </div>
          </div>
        </Panel>

        {/* MiniMap only once there's something to map — no empty gray box. */}
        {rfNodes.length > 0 && !portTarget && !spot.narrow && (
          <button
            type="button"
            onClick={toggleMini}
            aria-label={miniOpen ? 'Hide overview map' : 'Show overview map'}
            aria-pressed={miniOpen}
            title={miniOpen ? 'Hide overview map' : 'Show overview map'}
            style={{ left: miniOpen ? spot.x + MINIMAP_BOX.w - 24 : spot.x, top: spot.y + (miniOpen ? 4 : 0) }}
            className="absolute z-[6] grid size-6 place-items-center rounded-md border border-fg/55 bg-panel text-fg/60 shadow-glass hover:text-fg"
          >
            <MapIcon className="size-3.5" aria-hidden />
          </button>
        )}
        {rfNodes.length > 0 && !portTarget && !spot.narrow && miniOpen && (
          <MiniMap
            pannable
            zoomable
            position="top-left"
            maskColor="transparent"
            maskStrokeColor="transparent"
            nodeStrokeWidth={0}
            nodeBorderRadius={3}
            offsetScale={4}
            nodeColor={() => MINIMAP_NODE}
            style={{ width: MINIMAP_BOX.w, height: MINIMAP_BOX.h, margin: 0, left: spot.x, top: spot.y }}
            aria-label="Topology overview"
            className="!rounded-lg !bg-surface"
          />
        )}
      </ReactFlow>
      {nodesMap.size === 0 && annotationsMap.size === 0 && !topologyQ.isLoading && (
        // Empty canvas: one clear first step instead of a blank grid (F-26).
        <div className="pointer-events-none absolute inset-0 z-[4] grid place-items-center">
          <div className="pointer-events-auto flex flex-col items-center gap-2 text-center">
            <p className="text-sm font-medium text-fg/80">This canvas is empty</p>
            <p className="max-w-xs text-xs text-fg/50">Add a device, then cable devices with the Link tool (L).</p>
            <button
              type="button"
              onClick={() => openPicker()}
              className="mt-1 flex min-h-9 items-center gap-1.5 rounded-full bg-accent px-4 text-xs font-medium text-accent-fg hover:bg-accent-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fg/60"
            >
              <Plus className="size-4" aria-hidden /> Add first device
            </button>
          </div>
        </div>
      )}
      {draw && (
        <div
          aria-hidden
          className={cn('pointer-events-none absolute z-[5] border-[1.5px] border-dashed border-[var(--ng-primary)] bg-[var(--ng-primary)]/10', tool === 'ellipse' ? 'rounded-[50%]' : 'rounded-lg')}
          style={{ left: Math.min(draw.x0, draw.x1), top: Math.min(draw.y0, draw.y1), width: Math.abs(draw.x1 - draw.x0), height: Math.abs(draw.y1 - draw.y0) }}
        />
      )}
      {menu && <CanvasContextMenu menu={menu} onClose={closeMenu} />}
      {confirmRequest && (
        <ConfirmDialog
          title={confirmRequest.title}
          message={confirmRequest.message}
          confirmLabel={confirmRequest.confirmLabel}
          danger={confirmRequest.danger}
          onConfirm={() => {
            confirmRequest.onConfirm();
            setConfirmRequest(null);
          }}
          onCancel={() => setConfirmRequest(null)}
        />
      )}
    </div>
  );
}

const CABLE_OPTIONS: { value: CableChoice; label: string }[] = [
  { value: 'auto', label: 'Auto' },
  { value: 'cat5e', label: 'Cat5e' },
  { value: 'cat6', label: 'Cat6' },
  { value: 'cat6a', label: 'Cat6A' },
  { value: 'mmf_om3', label: 'Fiber OM3' },
  { value: 'mmf_om4', label: 'Fiber OM4' },
  { value: 'smf_os2', label: 'Fiber OS2' },
  { value: 'dac', label: 'DAC' },
  { value: 'coax', label: 'Coax' },
  { value: 'gpon_drop', label: 'PON drop' },
  { value: 'wireless', label: 'Wireless' },
];

function CableModeBar({ choice, onChoice, hint }: { choice: CableChoice; onChoice: (choice: CableChoice) => void; hint: string }) {
  return (
    <div className="glass flex max-w-[560px] items-center gap-2 rounded-lg border border-fg/12 px-2.5 py-2 shadow-glass">
      <CableIcon className="h-4 w-4 shrink-0 text-fg" />
      <Select
        id="topology-cable-choice"
        aria-label="Cable type"
        value={choice}
        onChange={(value) => onChoice(value as CableChoice)}
        options={CABLE_OPTIONS}
      />
      <p className="text-[11px] leading-4 text-fg/55">{hint}</p>
    </div>
  );
}

/* --------------------------- Canvas toolbar ------------------------------- */
/**
 * Slim floating toolbar (UISP-style): a device "locate" search that centers the
 * viewport on a matched node, plus an add-device shortcut that opens the palette.
 * ponytail: pan/zoom/fit live in React Flow's <Controls>; we don't duplicate
 * them here, and modal select/link/measure "modes" are direct-manipulation
 * already (drag a handle to link, drag from palette to add) — no dead buttons.
 */
function CanvasToolbar({
  nodes,
  allNodes,
  onLocate,
  onAddDevice,
}: {
  nodes: number;
  allNodes: Map<string, NodeModel>;
  onLocate: (n: NodeModel) => void;
  onAddDevice: () => void;
}) {
  const [q, setQ] = useState('');
  const query = q.trim().toLowerCase();

  const matches = useMemo(() => {
    if (!query) return [];
    const out: NodeModel[] = [];
    for (const n of allNodes.values()) {
      if (n.name.toLowerCase().includes(query) || mgmtIp(n)?.toLowerCase().includes(query)) {
        out.push(n);
        if (out.length >= 6) break;
      }
    }
    return out;
  }, [allNodes, query]);

  const pick = (n: NodeModel) => {
    onLocate(n);
    setQ('');
  };

  return (
    <div className="w-64">
      <div className="glass flex items-center gap-2 rounded-lg border border-fg/10 px-2.5 py-1.5 shadow-glass">
        <Search className="h-3.5 w-3.5 shrink-0 text-fg/40" />
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && matches[0]) pick(matches[0]);
            if (e.key === 'Escape') setQ('');
          }}
          placeholder={nodes ? 'Find device or IP…' : 'No devices yet'}
          aria-label="Find device on canvas"
          className="h-6 w-full bg-transparent text-xs text-fg/90 placeholder:text-fg/35 outline-none"
        />
        {q ? (
          <button
            onClick={() => setQ('')}
            aria-label="Clear search"
            className="grid h-5 w-5 shrink-0 place-items-center rounded text-fg/40 hover:bg-fg/10 hover:text-fg/70"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        ) : (
          <button
            onClick={onAddDevice}
            aria-label="Add device"
            title="Add device"
            className="grid h-5 w-5 shrink-0 place-items-center rounded text-fg/50 hover:bg-fg/10 hover:text-fg/90"
          >
            <Plus className="h-4 w-4" />
          </button>
        )}
      </div>

      {query && (
        <ul className="glass mt-1.5 max-h-56 overflow-auto rounded-lg border border-fg/10 py-1 shadow-glass ng-scroll">
          {matches.length === 0 ? (
            <li className="px-3 py-2 text-xs text-fg/40">No match for “{q}”</li>
          ) : (
            matches.map((n) => (
              <li key={n.id}>
                <button
                  onClick={() => pick(n)}
                  className={cn(
                    'flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left',
                    'hover:bg-fg/8',
                  )}
                >
                  <span title={n.name} className="truncate text-xs font-medium text-fg/90">{n.name}</span>
                  <span className="shrink-0 font-mono text-[10px] text-fg/45">
                    {mgmtIp(n) ?? n.kind}
                  </span>
                </button>
              </li>
            ))
          )}
        </ul>
      )}
    </div>
  );
}

/* ----------------------------- helpers ----------------------------------- */
/** First configured interface address — the device's management IP for the card. */
/** Default gateway from the node's free-form `intent.gateway` (same source Problems reads). */
export function nodeGateway(node: NodeModel): string | undefined {
  const gw = (node.intent as Record<string, unknown> | null | undefined)?.gateway;
  return typeof gw === 'string' && gw ? gw : undefined;
}

function mgmtIp(node: NodeModel): string | undefined {
  return node.interfaces.find((i) => i.ip.length > 0)?.ip[0];
}

/**
 * Does a node belong to any active protocol overlay? Membership is read from the
 * node's free-form `intent` bag already in the store — a substring scan is the
 * lazy, robust check (works whatever nested shape the engine writes).
 * ponytail: highlight-only heuristic; no per-node engine/diagnostics call.
 */
/** High-contrast theme: a link that is not up says so in words and dash pattern, not only in colour. */
const HC_LINK: Record<string, { badge: string; dash?: string } | undefined> = {
  down: { badge: '\u2715 DOWN', dash: '2 6' },
  admin_down: { badge: '\u2016 OFF', dash: '8 4 2 4' },
  errored: { badge: '! ERROR', dash: '4 4' },
  unknown: { badge: '? UNKNOWN' },
  port: { badge: '\u2715 PORT OFF' },
};

export interface ReportedLink {
  reported: 'up' | 'down' | 'stale';
  mismatch: boolean;
}

const REPORTED_PAINT: Record<ReportedLink['reported'], { stroke: string; dash?: string; badge: string }> = {
  up: { stroke: 'var(--ng-success)', badge: '\u25B2 up' },
  down: { stroke: 'var(--ng-danger)', dash: '2 6', badge: '\u2715 down' },
  stale: { stroke: 'var(--ng-fg-muted)', dash: '8 6', badge: '? stale' },
};

/** Port names + per-end status dot; an admin-disabled port reads as down. */
function endData(nodes: Map<string, NodeModel>, l: LinkModel, linkFill: string) {
  const find = (id: string) => {
    for (const n of nodes.values()) {
      const i = n.interfaces.find((x) => x.id === id);
      if (i) return i;
    }
    return undefined;
  };
  const a = find(l.a_iface);
  const b = find(l.b_iface);
  return {
    aPort: a?.name,
    bPort: b?.name,
    aFill: a && !a.admin_enabled ? 'var(--ng-danger)' : linkFill,
    bFill: b && !b.admin_enabled ? 'var(--ng-danger)' : linkFill,
  };
}

function nodeInOverlay(n: NodeModel, o: Record<OverlayKey, boolean>): boolean {
  if (!n.intent) return false;
  const bag = JSON.stringify(n.intent).toLowerCase();
  return (
    (o.ospf && bag.includes('ospf')) ||
    (o.bgp && bag.includes('bgp')) ||
    (o.vlan && bag.includes('vlan'))
  );
}

function memberById(nodes: Map<string, NodeModel>, id: string, o: Record<OverlayKey, boolean>): boolean {
  const n = nodes.get(id);
  return !!n && nodeInOverlay(n, o);
}

function ifaceNodeId(nodes: Map<string, NodeModel>, ifaceId: string): string {
  for (const n of nodes.values()) {
    if (n.interfaces.some((i) => i.id === ifaceId)) return n.id;
  }
  // Fallback for optimistic temp links keyed by node id directly.
  return ifaceId;
}

/** Port type of a link endpoint, for deriving its physical cable media. */
function ifaceType(nodes: Map<string, NodeModel>, ifaceId: string): IfaceType {
  for (const n of nodes.values()) {
    const iface = n.interfaces.find((i) => i.id === ifaceId);
    if (iface) return iface.type;
  }
  // `ifaceId` may be a node-id stand-in for an interface the
  // backend hasn't created yet — it always auto-provisions a plain `ethN`
  // (links.py `_resolve_endpoint`), so 'eth' is the correct value, not a guess.
  return 'eth';
}

/**
 * TopologyCanvas — the heart of NetGeo's topology workspace. React Flow canvas with:
 *  - drag-drop device creation from the palette (HTML5 DnD)
 *  - link creation by dragging between node handles
 *  - zoom/pan, minimap, snap grid
 *  - selection wired to the shared topology store
 *  - debounced position persistence to the backend (move flood control)
 *
 * Performance: store nodes live in Maps; we derive RF nodes/edges with a
 * memoized projection. `onlyRenderVisibleElements` keeps thousands of nodes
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
  useNodesState,
  type Connection,
  type Edge,
  type FitViewOptions,
  type Node,
  type OnNodeDrag,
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
import { FIT_MIN_ZOOM, fitViewport, overlayRects, viewInsets } from './viewInsets';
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
import { placeDevice } from '@/lib/placeDevice';
import { mediaForIfaceTypes } from '@/lib/cableMedia';
import { candidatePorts, portCompatibility, type CableChoice } from '@/lib/cablePorts';
import { topologyEdgeVisual } from '@/lib/topologyEdgeStyle';
import { applyRePort, planRePort, rePortErrorMessage, useRePortUndo, type AppliedRePort } from '@/lib/cableSync';
import { beginInteraction, endInteraction } from '@/hooks/useInteractionQuality';
import { commitDraggedNodePositions } from './nodeDragCommit';
import type { AnnotationKind, Cable, CableMedia, IfaceType, Interface, LinkModel, NodeModel, Topology } from '@/api/types';
import { cn } from '@/lib/cn';

// Match React Flow's own floor so a narrow canvas can still fit every node clear of the reserved panels (N-10).
const MINIMAP_BOX = { w: 148, h: 100 };
// DeviceNode footprint: w-[144px], 60px icon + name/caption lines.
const NODE_W = 144;
const NODE_H = 96;
const MINIMAP_NODE = 'rgb(var(--ng-fg-rgb) / 0.6)';
const nodeTypes = { device: DeviceNode, annotation: AnnotationNode };
const edgeTypes = { pulse: PulseEdge };

type CableStart = { nodeId: string; port: Interface };
type PortTarget = { nodeId: string; phase: 'source' | 'target'; replace?: LinkModel };
type FlowNodeData = DeviceNodeData | AnnotationNodeData;

function annotationToolKind(tool: string): AnnotationKind | null {
  return tool === 'rectangle' || tool === 'ellipse' || tool === 'text' ? tool : null;
}

export function TopologyCanvas({ topLeftExtra }: { topLeftExtra?: ReactNode } = {}) {
  const rfRef = useRef<ReactFlowInstance<Node<FlowNodeData>, Edge> | null>(null);
  const queryClient = useQueryClient();
  const nodesMap = useTopologyStore((s) => s.nodes);
  const linksMap = useTopologyStore((s) => s.links);
  const annotationsMap = useTopologyStore((s) => s.annotations);
  const annotationRevision = useTopologyStore((s) => s.annotationRevision);
  const selectedNodeId = useTopologyStore((s) => s.selectedNodeId);
  const selectedLinkId = useTopologyStore((s) => s.selectedLinkId);
  const selectedAnnotationId = useTopologyStore((s) => s.selectedAnnotationId);
  const moveNode = useTopologyStore((s) => s.moveNode);
  const upsertAnnotation = useTopologyStore((s) => s.upsertAnnotation);
  const updateAnnotation = useTopologyStore((s) => s.updateAnnotation);
  const removeAnnotation = useTopologyStore((s) => s.removeAnnotation);
  const upsertLink = useTopologyStore((s) => s.upsertLink);
  const upsertNode = useTopologyStore((s) => s.upsertNode);
  const removeNode = useTopologyStore((s) => s.removeNode);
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
    const v = fitViewport(getNodesBounds(nodes), el.getBoundingClientRect(), viewInsets(el), FIT_MIN_ZOOM);
    void inst.setViewport(v, { duration });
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
          selected: n.id === selectedNodeId,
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
    [nodesMap, selectedNodeId, overlays, protoActive, simState],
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
            stroke: visual.stroke,
            strokeWidth: visual.strokeWidth,
            strokeDasharray: visual.strokeDasharray,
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
            // Stashed for onReconnect rollback (not rendered).
            a_iface: l.a_iface,
            b_iface: l.b_iface,
          },
        } as Edge;
      });
  }, [linksMap, nodesMap, cableByLink, pulseByLink, overlays, protoActive, routing, selectedLinkId]);
  const [hoverEdgeId, setHoverEdgeId] = useState<string | null>(null);

  /* --- Node drag: React Flow owns the live positions; persist on stop ------ */
  const onNodeDragStart: OnNodeDrag<Node<FlowNodeData>> = useCallback(() => {
    nodeDraggingRef.current = true;
    beginInteraction('topology-node');
  }, []);

  const onNodeDragStop: OnNodeDrag<Node<FlowNodeData>> = useCallback((_e, node, draggedNodes) => {
    nodeDraggingRef.current = false;
    endInteraction('topology-node');
    commitDraggedNodePositions({
      nodes: draggedNodes.length > 0 ? draggedNodes : [node],
      annotations: annotationsMap,
      moveNode,
      updateAnnotation,
      persist: (id, x, y) => nodesApi.move(id, x, y),
      onError: () => toast.error('Failed to save the new position — it may revert on reload.'),
    });
  }, [annotationsMap, moveNode, toast, updateAnnotation]);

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

  /* --- Auto-layout (E3): explicit, destructive, never runs on its own ------ */
  // Rewrites x,y for every node via the same move path drag-stop already uses
  // (local update + persisted PATCH), so it's a one-click "tidy up" rather than
  // a new persistence surface. No undo — a confirm is the ponytail-sized guard.
  const onAutoLayout = useCallback(() => {
    if (nodesMap.size === 0) return;
    setConfirmRequest({
      title: 'Auto-layout canvas',
      message: 'Repositions every node on this canvas by hierarchy. Manual placement will be lost.',
      confirmLabel: 'Auto-layout',
      onConfirm: () => {
        const positions = hierarchyLayout(Array.from(nodesMap.values()), Array.from(linksMap.values()));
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
  }, [nodesMap, linksMap, moveNode, setFlowNodes, fitAll]);

  const onSelectionNode: NodeMouseHandler<Node<FlowNodeData>> = useCallback(
    (e, node) => {
      if (node.type === 'annotation') {
        if (tool !== 'link') select({ annotationId: node.id });
        return;
      }
      if (tool !== 'link') {
        select({ nodeId: node.id });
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
  // Last deleted device with its links and cables, so one click puts it back (RC9 R13). Single level.
  const [lastDelete, setLastDelete] = useState<{ node: NodeModel; links: LinkModel[]; cables: Cable[] } | null>(null);
  // The Undo chip leaves on its own after 15 s (R19-07).
  useEffect(() => {
    if (!lastDelete) return;
    const timer = window.setTimeout(() => setLastDelete(null), 15000);
    return () => window.clearTimeout(timer);
  }, [lastDelete]);
  const deleteNode = useCallback(
    (id: string) => {
      const node = nodesMap.get(id);
      if (!node) return;
      const ifaceIds = new Set(node.interfaces.map((i) => i.id));
      const touching = Array.from(linksMap.values()).filter((l) => ifaceIds.has(l.a_iface) || ifaceIds.has(l.b_iface));
      const linkCount = touching.length;
      const snapshot = { node, links: touching, cables: touching.flatMap((l) => cableByLink.get(l.id) ?? []) };
      const message =
        linkCount > 0
          ? `Its ${linkCount} connected link${linkCount === 1 ? '' : 's'} will be deleted too. This can't be undone.`
          : "This can't be undone.";
      setConfirmRequest({
        title: `Delete "${node.name}"?`,
        message,
        confirmLabel: 'Delete',
        danger: true,
        onConfirm: () => {
          void nodesApi
            .remove(id)
            .then(() => { removeNode(id); setLastDelete(snapshot); })
            .catch(() => toast.error(`Failed to delete "${node.name}". It was not removed — try again.`));
        },
      });
    },
    [nodesMap, linksMap, cableByLink, removeNode],
  );

  // shortcut: rack slot, installed modules and the stored CLI config are not restored, only the device, its ports (same ids), links and cables.
  const undoDelete = useCallback(async () => {
    const d = lastDelete;
    if (!d || !projectId) return;
    setLastDelete(null);
    try {
      const n = d.node;
      const body: Partial<NodeModel> & { nos_type?: string | null } = {
        project_id: n.project_id, name: n.name, kind: n.kind, nos: n.nos, os: n.os, nos_type: (n as { nos_type?: string | null }).nos_type, mode: n.mode, x: n.x, y: n.y,
        lat: n.lat, lon: n.lon, radio: n.radio, site_id: n.site_id, intent: n.intent, device_type_id: n.device_type_id, mount: n.mount,
        interfaces: n.interfaces.map((i) => ({ ...i, peer_link_id: null })),
      };
      const restored = await nodesApi.create(body);
      upsertNode(restored);
      for (const l of d.links) {
        const link = await linksApi.create({ project_id: l.project_id, a_iface: l.a_iface, b_iface: l.b_iface, type: l.type, bandwidth: l.bandwidth, delay: l.delay, loss: l.loss, mtu: l.mtu, status: l.status });
        upsertLink(link);
        const c = d.cables.find((x) => x.link_id === l.id);
        if (c) await physicalApi.createCable({ project_id: l.project_id, link_id: link.id, media: c.media, length_m: c.length_m, label: c.label, transceivers: c.transceivers, cable_profile: c.cable_profile, stock_length_m: c.stock_length_m });
      }
      select({ nodeId: restored.id });
    } catch {
      toast.error(`Could not restore "${d.node.name}". Check the topology and re-add it if needed.`);
    }
    void queryClient.invalidateQueries({ queryKey: ['topology', projectId] });
    void queryClient.invalidateQueries({ queryKey: ['plant', projectId] });
  }, [lastDelete, projectId, upsertNode, upsertLink, select, queryClient]);

  const deleteLink = useCallback(
    (id: string) => {
      if (!linksMap.has(id)) return;
      void linksApi
        .remove(id)
        .then(() => removeLink(id))
        .catch(() => toast.error('Failed to delete link. It was not removed — try again.'));
    },
    [linksMap, removeLink],
  );

  const deleteAnnotation = useCallback(
    (id: string) => {
      const annotation = annotationsMap.get(id);
      if (!annotation) return;
      const name = annotation.label.trim() || `${annotation.kind[0]?.toUpperCase()}${annotation.kind.slice(1)}`;
      setConfirmRequest({
        title: `Delete "${name}"?`,
        message: "This can't be undone.",
        confirmLabel: 'Delete',
        danger: true,
        onConfirm: () => removeAnnotation(id),
      });
    },
    [annotationsMap, removeAnnotation],
  );

  // Shared by the toolbar button, the Inspector's delete button, and the
  // Delete/Backspace key below — one entry point, one confirm/error path.
  useEffect(() => {
    const run = () => {
      if (selectedAnnotationId) deleteAnnotation(selectedAnnotationId);
      else if (selectedNodeId) deleteNode(selectedNodeId);
      else if (selectedLinkId) deleteLink(selectedLinkId);
    };
    setDeleteSelected(run);

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== 'Delete' && e.key !== 'Backspace') return;
      const el = e.target as HTMLElement | null;
      // Never hijack Delete/Backspace while typing (Inspector's hostname field etc).
      if (el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT' || el.isContentEditable)) return;
      if (!selectedNodeId && !selectedLinkId && !selectedAnnotationId) return;
      e.preventDefault();
      run();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      setDeleteSelected(null);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [selectedNodeId, selectedLinkId, selectedAnnotationId, deleteNode, deleteLink, deleteAnnotation, setDeleteSelected]);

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

  const onPaneClick = useCallback(
    (e: React.MouseEvent) => {
      const kind = annotationToolKind(tool);
      if (!kind || !rfRef.current) {
        select({ nodeId: null, linkId: null });
        return;
      }
      const pos = rfRef.current.screenToFlowPosition({ x: e.clientX, y: e.clientY });
      const annotation = createAnnotation(kind, pos.x, pos.y);
      upsertAnnotation(annotation);
      select({ annotationId: annotation.id });
    },
    [select, tool, upsertAnnotation],
  );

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
        const c = el.getBoundingClientRect(), over = overlayRects(el);
        const covered = inst.getNodes().some((nd) => {
          const l = c.left + nd.position.x * zoom + x, t = c.top + nd.position.y * zoom + y;
          // Cut by the canvas edge (the docked panel took the room below it) counts; a node the user panned fully out of view does not.
          const cw = NODE_W * zoom, ch = NODE_H * zoom, inside = l >= c.left && t >= c.top && l + cw <= c.right && t + ch <= c.bottom;
          if (!inside && l < c.right && t < c.bottom && l + cw > c.left && t + ch > c.top) return true;
          return over.some((o) => l < o.right && l + NODE_W * zoom > o.left && t < o.bottom && t + NODE_H * zoom > o.top);
        });
        if (covered) { fitAll(300); return; }
        if (!n) return;
        const l = n.x * zoom + x, t = n.y * zoom + y;
        if (l < i.left || t < i.top || l + NODE_W * zoom > w - i.right || t + NODE_H * zoom > h - i.bottom) centerIn(n.x + NODE_W / 2, n.y + NODE_H / 2, zoom, 300);
      }, 150);
    });
    ro.observe(el);
    return () => { window.clearTimeout(timer); ro.disconnect(); };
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
      className={cn('h-full w-full', tool === 'link' && 'ng-link-mode', annotationToolKind(tool) && 'cursor-crosshair')}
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
        elevateNodesOnSelect={false}
        snapToGrid
        snapGrid={[16, 16]}
        minZoom={0.1}
        maxZoom={2.5}
        onlyRenderVisibleElements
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
          <div className="flex flex-col items-start gap-2">
            {topLeftExtra}
            <OverlayChips />
            {tool === 'link' && (
              <CableModeBar
                choice={cableChoice}
                onChoice={setCableChoice}
                hint={cableStart ? `A: ${nodesMap.get(cableStart.nodeId)?.name}, ${cableStart.port.name}. Click device B.` : 'Click device A, choose a free port, then click device B.'}
              />
            )}
            {lastDelete?.node.project_id === projectId && (
              <button
                type="button"
                onClick={() => void undoDelete()}
                className="flex min-h-9 items-center gap-1.5 rounded-lg border border-fg/15 bg-panel px-3 text-xs text-fg/80 shadow-glass transition-colors hover:bg-fg/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fg/60"
              >
                <Undo2 className="size-3.5" aria-hidden /> Deleted {lastDelete.node.name} · Undo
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
                title="Auto-layout (hierarki) — repositions every node, cannot be undone"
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

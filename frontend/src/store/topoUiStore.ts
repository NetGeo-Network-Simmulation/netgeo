/**
 * Topology-workspace UI state (Phase 1 UX foundation).
 * Holds the transient chrome state that the full-canvas topology needs but
 * that isn't graph data: the active tool, the floating device picker, the
 * context-inspector pin, and a handle to the canvas "fit view" action so the
 * global `F` shortcut can drive React Flow without prop-drilling the instance.
 */
import { create } from 'zustand';
import { DEFAULT_EDGE_ROUTING, type EdgeRouting } from '@/components/canvas/edgeRouting';
import { useUiStore } from './uiStore';

export type TopoTool = 'select' | 'link' | 'group' | 'rectangle' | 'ellipse' | 'text';

/** Canvas protocol/layer overlays (design §6.1) — client-side highlight only. */
export type OverlayKey = 'ospf' | 'bgp' | 'vlan' | 'l3';

export interface FlowPos {
  x: number;
  y: number;
}

const ROUTING_KEY = 'ng.edgeRouting';
function loadRouting(): Record<string, EdgeRouting> {
  try {
    return JSON.parse(localStorage.getItem(ROUTING_KEY) ?? '{}') as Record<string, EdgeRouting>;
  } catch {
    return {};
  }
}

interface TopoUiState {
  /** Edge routing per project id (persisted); missing = straight default. */
  edgeRouting: Record<string, EdgeRouting>;
  setEdgeRouting: (projectId: string, mode: EdgeRouting) => void;
  tool: TopoTool;
  /** Flow-coords where a picked device should land (double-click), else null.
   *  The picker's open/close state lives in uiStore.activeModal ('devicePicker'). */
  pickerPos: FlowPos | null;
  inspectorPinned: boolean;
  /** Active canvas overlays; protocol chips dim non-members, `l3` labels links. */
  overlays: Record<OverlayKey, boolean>;
  /** Registered by TopologyCanvas.onInit; drives the `F` fit shortcut. */
  fit: (() => void) | null;
  /** Registered by TopologyCanvas.onInit; centers the viewport on a point. */
  centerOn: ((x: number, y: number) => void) | null;
  /** Registered by TopologyCanvas.onInit; flow coords of the visible canvas centre (clear of rail/panels). */
  viewCenter: (() => FlowPos & { bounds?: { x0: number; y0: number; x1: number; y1: number }; avoid?: { x0: number; y0: number; x1: number; y1: number }[] }) | null;
  /** Registered by TopologyCanvas; deletes the current selection (confirms,
   *  calls the API, then updates the store). Null while the canvas isn't mounted. */
  deleteSelected: (() => void) | null;

  setTool: (t: TopoTool) => void;
  openPicker: (pos?: FlowPos) => void;
  closePicker: () => void;
  togglePin: () => void;
  toggleOverlay: (k: OverlayKey) => void;
  setFit: (fn: (() => void) | null) => void;
  setCenterOn: (fn: ((x: number, y: number) => void) | null) => void;
  setViewCenter: (fn: (() => FlowPos) | null) => void;
  setDeleteSelected: (fn: (() => void) | null) => void;
}

export const useTopoUiStore = create<TopoUiState>((set) => ({
  edgeRouting: loadRouting(),
  setEdgeRouting: (projectId, mode) =>
    set((s) => {
      const edgeRouting = { ...s.edgeRouting, [projectId]: mode };
      try {
        localStorage.setItem(ROUTING_KEY, JSON.stringify(edgeRouting));
      } catch {
        /* storage unavailable: keep in-memory */
      }
      return { edgeRouting };
    }),
  tool: 'select',
  pickerPos: null,
  inspectorPinned: false,
  overlays: { ospf: false, bgp: false, vlan: false, l3: false },
  fit: null,
  centerOn: null,
  viewCenter: null,
  deleteSelected: null,

  setTool: (tool) => set({ tool }),
  // Device picker is one of the exclusive modals; its open state is the shared
  // uiStore slot, only the landing position lives here.
  openPicker: (pos) => {
    set({ pickerPos: pos ?? null });
    useUiStore.getState().openModal('devicePicker');
  },
  closePicker: () => {
    set({ pickerPos: null });
    const ui = useUiStore.getState();
    if (ui.activeModal === 'devicePicker') ui.closeModal();
  },
  togglePin: () => set((s) => ({ inspectorPinned: !s.inspectorPinned })),
  toggleOverlay: (k) =>
    set((s) => ({ overlays: { ...s.overlays, [k]: !s.overlays[k] } })),
  setFit: (fit) => set({ fit }),
  setCenterOn: (centerOn) => set({ centerOn }),
  setViewCenter: (viewCenter) => set({ viewCenter }),
  setDeleteSelected: (deleteSelected) => set({ deleteSelected }),
}));

/** Routing for a project: straight unless the user chose curve (a stored legacy 'orthogonal' reads as straight). */
export const routingOf = (m: Record<string, EdgeRouting>, id: string | null): EdgeRouting =>
  id && m[id] === 'curve' ? 'curve' : DEFAULT_EDGE_ROUTING;

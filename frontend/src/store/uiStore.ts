/**
 * UI store — global, app-wide UI state that isn't graph or window geometry:
 * theme mode, simulation state, and the currently-open project id.
 * Persists theme and the Plant animation preference to localStorage;
 * everything else is session state.
 */
import { create } from 'zustand';
import { drawerMaxHeight } from '@/lib/dockLayout';
import { applyTheme, type ThemeMode } from '@/theme/tokens';
import type { SimState } from '@/api/types';

const THEME_KEY = 'netgeo.theme';
const PLANT_ANIMATE_KEY = 'netgeo.plantAnimate';

export type ViewMode = 'projects' | 'topology' | 'map' | 'twin' | 'rf' | 'fiber' | 'edu' | 'plant' | 'config' | 'problems' | 'reports';

/** Bottom-drawer tabs (design 12-UI §2.1) — each body is an existing panel. */
export type DrawerTab = 'console' | 'diagnostics' | 'ledger' | 'config';

/** The single modal slot (design 12-UI §2.3). Exactly one open at a time.
 *  'updates' and 'userMenu' are TopBar corner popovers, not ModalScrim dialogs —
 *  they render inline in their own component, but share this slot so they,
 *  the command palette, and every other modal stay mutually exclusive for free
 *  (single-slot eviction + the existing global Escape handler in useShortcuts). */
export type ModalId =
  | 'command'
  | 'settings'
  | 'scenarios'
  | 'devicePicker'
  | 'importConfig'
  | 'deviceLibrary'
  | 'fiberDetail'
  | 'onboarding'
  | 'mapOnboarding'
  | 'mapSourceSetup'
  | 'addressingWizard'
  | 'iconLibrary'
  | 'updates'
  | 'userMenu';

export type SettingsSection = 'general' | 'runtime' | 'nos' | 'devices' | 'packs' | 'account';

/** The workspace views that own a URL path (all of them). ViewMode === path slug,
 *  so the map is the identity — but listing them keeps the parse total + typed. */
const VIEW_PATHS: readonly ViewMode[] = [
  'projects', 'topology', 'map', 'twin', 'rf', 'fiber', 'edu', 'plant', 'config', 'problems', 'reports',
];

/** Read the current view from location.pathname; unknown/`/` → 'topology'. */
function viewFromPath(): ViewMode {
  const slug = window.location.pathname.replace(/^\/+|\/+$/g, '');
  return (VIEW_PATHS as readonly string[]).includes(slug) ? (slug as ViewMode) : 'topology';
}

/** Reflect the active view into the URL without a navigation (F5 restores it). */
function syncPath(view: ViewMode) {
  const next = `/${view}`;
  if (window.location.pathname !== next) window.history.replaceState(null, '', next);
}

const PROJECT_KEY = 'netgeo.lastProject';

/** Last opened project id, so a reload reopens it instead of the first project. */
export function lastProjectId(): string | null {
  try {
    return localStorage.getItem(PROJECT_KEY);
  } catch {
    return null;
  }
}

/** The remembered project if it still exists, else the first one. */
export function pickProject<T extends { id: string }>(projects: T[], last: string | null): T {
  return projects.find((p) => p.id === last) ?? projects[0]!;
}

function rememberProject(id: string | null) {
  try {
    if (id) localStorage.setItem(PROJECT_KEY, id);
    else localStorage.removeItem(PROJECT_KEY);
  } catch {
    /* storage unavailable: falls back to the first project */
  }
}

export function initialTheme(): ThemeMode {
  try {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved === 'light' || saved === 'high-contrast') return saved;
  } catch { /* storage unavailable: default dark */ }
  return 'dark';
}

/** Plant animation is opt-in: the render scheduler must stay idle by default. */
export function initialPlantAnimate(): boolean {
  try {
    return localStorage.getItem(PLANT_ANIMATE_KEY) === 'true';
  } catch {
    return false;
  }
}

interface UiState {
  theme: ThemeMode;
  plantAnimate: boolean;
  simState: SimState;
  simSpeed: number;
  /** Latest engine virtual-clock time (seconds), from sim.tick telemetry. */
  simTime: number;
  /** Latest engine metrics (delivered/dropped/...), from sim.tick telemetry. */
  simMetrics: Record<string, number> | null;
  projectId: string | null;
  viewMode: ViewMode;

  /** Bottom drawer (design 12-UI §2.1) — renders only in topology/map. Height
   *  is session-persistent (in-memory) and resizable. */
  drawerOpen: boolean;
  drawerTab: DrawerTab;
  drawerHeight: number;

  /** The one open modal, or null. Exclusive by construction (design 12-UI §2.3). */
  activeModal: ModalId | null;
  settingsSection: SettingsSection;

  /** Pending "select + center this node in topology" request (BUG-08). Held in
   *  the store (not a window event) so it survives the workspace switch when
   *  TopologyCanvas isn't mounted yet; the canvas consumes and clears it. */
  focusNodeId: string | null;

  setTheme: (mode: ThemeMode) => void;
  setPlantAnimate: (animate: boolean) => void;
  /** Toggle Dark ↔ Light (from high contrast: to Light). */
  toggleTheme: () => void;
  setSimState: (s: SimState) => void;
  setSimSpeed: (n: number) => void;
  /** Apply authoritative telemetry from a /ws/topology sim.tick event. */
  applySimTick: (
    t: number,
    metrics?: Record<string, number>,
    state?: SimState | 'completed' | 'stopped' | 'error',
  ) => void;
  setProject: (id: string | null) => void;
  setViewMode: (mode: ViewMode) => void;

  /** Open the drawer to a tab (or toggle it closed if that tab is already up). */
  openDrawer: (tab: DrawerTab) => void;
  setDrawerOpen: (open: boolean) => void;
  setDrawerTab: (tab: DrawerTab) => void;
  setDrawerHeight: (h: number) => void;

  openModal: (id: ModalId) => void;
  openSettings: (section?: SettingsSection) => void;
  closeModal: () => void;

  setFocusNode: (id: string | null) => void;
}

/** Tallest the docked drawer may get: header (56) + status bar (28) + a 340 px canvas stay visible, so zoom controls and toolbar never end up clipped (RC12 UI-04). */
export const drawerMax = (
  viewportHeight = typeof window === 'undefined' ? 900 : window.innerHeight,
  viewportWidth = typeof window === 'undefined' ? 1440 : window.innerWidth,
) => drawerMaxHeight(viewportHeight, viewportWidth);

export const useUiStore = create<UiState>((set, get) => ({
  theme: initialTheme(),
  plantAnimate: initialPlantAnimate(),
  simState: 'idle',
  simSpeed: 1,
  simTime: 0,
  simMetrics: null,
  projectId: null,
  // Restore the workspace from the URL on load so F5 on /problems (etc.) stays
  // put instead of snapping back to topology (BUG-07). LoginPage is gated on auth
  // upstream, so this never interferes with the login redirect.
  viewMode: viewFromPath(),
  drawerOpen: false,
  drawerTab: 'console',
  drawerHeight: 320,
  activeModal: null,
  settingsSection: 'general',
  focusNodeId: null,

  setTheme: (mode) => {
    applyTheme(mode);
    try { localStorage.setItem(THEME_KEY, mode); } catch { /* not persisted */ }
    set({ theme: mode });
  },
  toggleTheme: () => {
    get().setTheme(get().theme === 'light' ? 'dark' : 'light');
  },
  setPlantAnimate: (plantAnimate) => {
    try { localStorage.setItem(PLANT_ANIMATE_KEY, String(plantAnimate)); } catch { /* not persisted */ }
    set({ plantAnimate });
  },
  setSimState: (simState) => set({ simState }),
  setSimSpeed: (simSpeed) => set({ simSpeed }),
  applySimTick: (t, metrics, state) =>
    set((s) => {
      // Terminal engine states snap the transport bar back to idle; running and
      // paused are authoritative and override the optimistic local state.
      let next = s.simState;
      if (state === 'completed' || state === 'stopped' || state === 'error') next = 'idle';
      else if (state === 'running' || state === 'paused') next = state;
      return { simTime: t, simMetrics: metrics ?? s.simMetrics, simState: next };
    }),
  setProject: (projectId) => {
    rememberProject(projectId);
    // The transport bar and clock belong to the open project: never show another project's run (RC24 T-02).
    set((s) => (s.projectId === projectId ? { projectId } : { projectId, simState: 'idle', simTime: 0, simMetrics: null }));
  },
  setViewMode: (viewMode) => {
    syncPath(viewMode);
    set((s) => {
      // 'updates' and 'userMenu' are corner popovers, not blocking dialog
      // modals (design 12-UI §2.3) — there's no full-screen scrim, so a rail
      // click can still reach the rail while one is open, leaving it stranded
      // over the new workspace (D6). Dialog modals (settings, command, …)
      // never hit this: their scrim blocks the rail, so viewMode can't change
      // under them in the first place.
      const closesOnNav: ModalId[] = ['updates', 'userMenu'];
      const activeModal = s.activeModal && closesOnNav.includes(s.activeModal) ? null : s.activeModal;
      return { viewMode, activeModal };
    });
  },

  openDrawer: (tab) =>
    set((s) => (s.drawerOpen && s.drawerTab === tab ? { drawerOpen: false } : { drawerOpen: true, drawerTab: tab })),
  setDrawerOpen: (drawerOpen) => set({ drawerOpen }),
  setDrawerTab: (drawerTab) => set({ drawerTab, drawerOpen: true }),
  setDrawerHeight: (drawerHeight) => set({ drawerHeight: Math.max(160, Math.min(drawerMax(), drawerHeight)) }),

  // Single slot → opening any modal evicts the previous one; two can never stack.
  openModal: (activeModal) => set((state) => ({
    activeModal,
    settingsSection: activeModal === 'settings' ? 'general' : state.settingsSection,
  })),
  openSettings: (settingsSection = 'general') => set({ activeModal: 'settings', settingsSection }),
  closeModal: () => set({ activeModal: null }),

  setFocusNode: (focusNodeId) => set({ focusNodeId }),
}));

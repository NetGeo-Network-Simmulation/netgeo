/** Dock/float state for in-app panels: pure helpers (clamp, persist). */
export type DockMode = 'docked' | 'floating';
export interface Rect { x: number; y: number; w: number; h: number }
export interface DockState { mode: DockMode; rect: Rect; collapsed?: boolean }

export const MIN_W = 280;
export const MIN_H = 160;
/** Below this width side panels become narrow / the bottom drawer stays docked. */
export const NARROW_PANEL_PX = 1024;
/** Shell rows outside the workspace and the minimum share it must keep below a dock. */
export const TOP_BAR_H = 56;
export const STATUS_BAR_H = 28;
export const MIN_WORKSPACE_FRACTION = 0.5;
/** Window edges within this many px of a viewport edge stick to it. */
export const SNAP = 16;

/** Narrow viewports reserve canvas space by keeping the shared bottom drawer docked. */
export const effectiveDockMode = (mode: DockMode, viewportWidth: number): DockMode =>
  viewportWidth < NARROW_PANEL_PX ? 'docked' : mode;

/** Maximum dock height that leaves the workspace at least half of its shell height at 980x700 and below. */
export function drawerMaxHeight(viewportHeight: number, viewportWidth: number): number {
  const workspaceHeight = Math.max(0, viewportHeight - TOP_BAR_H - STATUS_BAR_H);
  const narrowCap = viewportWidth < NARROW_PANEL_PX
    ? Math.floor(workspaceHeight * (1 - MIN_WORKSPACE_FRACTION))
    : 720;
  return Math.max(MIN_H, Math.min(narrowCap, viewportHeight - TOP_BAR_H - STATUS_BAR_H - 340));
}

/** Plant controls keep their own column clear of the rack on the same narrow-screen rule. */
export function plantToolbarLayout(viewportWidth: number): { left: number; width: number } {
  return effectiveDockMode('floating', viewportWidth) === 'docked'
    ? { left: 96, width: 236 }
    : { left: 136, width: 300 };
}

/** Keep the window inside the viewport: size within [min, viewport], origin so no edge leaves it. */
export function clampRect(r: Rect, vw: number, vh: number): Rect {
  const w = Math.min(Math.max(r.w, Math.min(MIN_W, vw)), vw);
  const h = Math.min(Math.max(r.h, Math.min(MIN_H, vh)), vh);
  return { w, h, x: Math.min(Math.max(r.x, 0), vw - w), y: Math.min(Math.max(r.y, 0), vh - h) };
}

const snap1 = (v: number, lim: number) => (Math.abs(v - lim) <= SNAP ? lim : v);

/** Move: snap the window's edges to the viewport edges. */
export function snapMove(r: Rect, vw: number, vh: number): Rect {
  const c = clampRect(r, vw, vh);
  return { ...c, x: snap1(snap1(c.x, 0) + c.w, vw) - c.w, y: snap1(snap1(c.y, 0) + c.h, vh) - c.h };
}

/** Resize by dragging `edge` (any of n/s/e/w, e.g. "se"); the opposite edges stay put, edges snap to the viewport, min size holds. */
export function resizeRect(r: Rect, edge: string, dx: number, dy: number, vw: number, vh: number): Rect {
  let l = r.x, t = r.y, rt = r.x + r.w, b = r.y + r.h;
  if (edge.includes('e')) rt = snap1(Math.min(rt + dx, vw), vw);
  if (edge.includes('w')) l = snap1(Math.max(l + dx, 0), 0);
  if (edge.includes('s')) b = snap1(Math.min(b + dy, vh), vh);
  if (edge.includes('n')) t = snap1(Math.max(t + dy, 0), 0);
  const mw = Math.min(MIN_W, vw), mh = Math.min(MIN_H, vh);
  if (rt - l < mw) edge.includes('w') ? (l = rt - mw) : (rt = l + mw);
  if (b - t < mh) edge.includes('n') ? (t = b - mh) : (b = t + mh);
  return clampRect({ x: l, y: t, w: rt - l, h: b - t }, vw, vh);
}

export interface Spot { x: number; y: number }
const overlap = (a: Rect, b: Rect) => Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)) * Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));

/**
 * Where a `box` goes inside an `area` so it covers none of the occupied rects: the four corners (inset `m`) first,
 * then spots flush against an occupant's left/right side along the top/bottom edge (a docked 360px panel leaves no
 * free corner). Least overlap wins (rightmost, bottom-most among equals); ties go to `prefer` (the current spot), then to the earlier candidate.
 */
export function pickSpot(occupied: Rect[], box: { w: number; h: number }, area: { w: number; h: number }, m = 12, prefer?: Spot): Spot {
  const cx = (x: number) => Math.round(Math.min(Math.max(x, m), Math.max(m, area.w - box.w - m)));
  const top = m, bottom = Math.max(m, Math.round(area.h - box.h - m));
  const cands: Spot[] = [
    { x: cx(area.w), y: bottom }, { x: cx(0), y: bottom }, { x: cx(area.w), y: top }, { x: cx(0), y: top },
    // Beside an occupant: rightmost first, bottom row before top, so a docked panel leaves the minimap flush at its
    // bottom-left (the true corner of the visible canvas) rather than parked mid-edge next to a toolbar (RC5 R03).
    ...occupied
      .flatMap((o) => [o.x - box.w - m, o.x + o.w + m])
      .map(cx)
      .sort((a, b) => b - a)
      .flatMap((x) => [{ x, y: bottom }, { x, y: top }]),
  ];
  if (prefer) cands.unshift(prefer);
  const cost = (c: Spot) => occupied.reduce((n, o) => n + overlap({ ...c, ...box }, o), 0);
  return cands.reduce((best, c) => (cost(c) < cost(best) ? c : best));
}

// No username in the key: the server copy (/api/ui-prefs) is already per user, and a key that changed when the auth
// store resolved its username made a floating panel come back docked after a remount.
const key = (panel: string) => `ng.dock.${panel}`;

export function loadDock(panel: string, fallback: DockState): DockState {
  try {
    const raw = localStorage.getItem(key(panel));
    if (!raw) return fallback;
    const p = JSON.parse(raw) as Partial<DockState>;
    const r = p.rect;
    const ok = r && [r.x, r.y, r.w, r.h].every((n) => typeof n === 'number' && Number.isFinite(n));
    if ((p.mode !== 'docked' && p.mode !== 'floating') || !ok) return fallback;
    return { mode: p.mode, rect: r as Rect, ...(p.collapsed === true ? { collapsed: true } : {}) };
  } catch {
    return fallback;
  }
}

export function saveDock(panel: string, s: DockState): void {
  try {
    localStorage.setItem(key(panel), JSON.stringify(s));
  } catch {
    /* storage unavailable: layout just isn't remembered */
  }
}

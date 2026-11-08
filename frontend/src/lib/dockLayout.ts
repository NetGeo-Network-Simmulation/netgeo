/** Dock/float state for in-app panels: pure helpers (clamp, persist). */
export type DockMode = 'docked' | 'floating';
export interface Rect { x: number; y: number; w: number; h: number }
export interface DockState { mode: DockMode; rect: Rect }

export const MIN_W = 280;
export const MIN_H = 160;

/** Keep the window inside the viewport: size within [min, viewport], origin so no edge leaves it. */
export function clampRect(r: Rect, vw: number, vh: number): Rect {
  const w = Math.min(Math.max(r.w, Math.min(MIN_W, vw)), vw);
  const h = Math.min(Math.max(r.h, Math.min(MIN_H, vh)), vh);
  return { w, h, x: Math.min(Math.max(r.x, 0), vw - w), y: Math.min(Math.max(r.y, 0), vh - h) };
}

const key = (panel: string, user: string) => `ng.dock.${user || 'anon'}.${panel}`;

export function loadDock(panel: string, user: string, fallback: DockState): DockState {
  try {
    const raw = localStorage.getItem(key(panel, user));
    if (!raw) return fallback;
    const p = JSON.parse(raw) as Partial<DockState>;
    const r = p.rect;
    const ok = r && [r.x, r.y, r.w, r.h].every((n) => typeof n === 'number' && Number.isFinite(n));
    if ((p.mode !== 'docked' && p.mode !== 'floating') || !ok) return fallback;
    return { mode: p.mode, rect: r as Rect };
  } catch {
    return fallback;
  }
}

export function saveDock(panel: string, user: string, s: DockState): void {
  try {
    localStorage.setItem(key(panel, user), JSON.stringify(s));
  } catch {
    /* storage unavailable: layout just isn't remembered */
  }
}

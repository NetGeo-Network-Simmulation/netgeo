/**
 * One shared canvas atlas for every device screen (`scr_main`). Only the N nearest visible devices own a slot; the rest
 * sample slot 0, a static standby tile. Redraw is throttled to 2 Hz and only touches slots whose text changed.
 */
import * as THREE from 'three';

export const ATLAS_PX = 2048;
export const TILE_W = 256;
export const TILE_H = 128;
export const COLS = ATLAS_PX / TILE_W;
export const ROWS = ATLAS_PX / TILE_H;
/** Live slots (slot 0 is standby). */
export const MAX_LIVE = 32;
export const REDRAW_MS = 500;

/** Font + colours per display kind from the GLB `scr_main.kind` extra. */
const STYLE: Record<string, { bg: string; fg: string; font: string }> = {
  lcd: { bg: '#0b1d12', fg: '#9be8a5', font: '16px ui-monospace, "DejaVu Sans Mono", monospace' },
  lcm: { bg: '#0b1a2e', fg: '#9cc8ff', font: '16px ui-monospace, "DejaVu Sans Mono", monospace' },
  oled: { bg: '#000000', fg: '#f2f2f2', font: '15px system-ui, "Helvetica Neue", sans-serif' },
  bmc: { bg: '#10141c', fg: '#d8dde6', font: '14px ui-monospace, "DejaVu Sans Mono", monospace' },
};
const stylOf = (kind?: string) => STYLE[kind ?? ''] ?? STYLE.lcd!;

export function slotUv(slot: number): [number, number, number, number] {
  const col = slot % COLS, row = Math.floor(slot / COLS);
  return [col / COLS, 1 - (row + 1) / ROWS, 1 / COLS, 1 / ROWS];
}

export class ScreenAtlas {
  readonly canvas = document.createElement('canvas');
  readonly texture: THREE.CanvasTexture;
  private readonly ctx: CanvasRenderingContext2D;
  private slotOf = new Map<string, number>();
  private lines = new Map<string, { kind?: string; lines: string[]; drawn: string }>();
  private last = -Infinity;
  constructor() {
    this.canvas.width = this.canvas.height = ATLAS_PX;
    this.ctx = this.canvas.getContext('2d')!;
    this.texture = new THREE.CanvasTexture(this.canvas);
    this.texture.colorSpace = THREE.SRGBColorSpace;
    this.texture.generateMipmaps = false;
    this.texture.minFilter = THREE.LinearFilter;
    this.drawStandby();
  }
  private drawStandby() {
    this.drawIdle(0, undefined);
    this.texture.needsUpdate = true;
  }
  /** Static front-panel state (header bar, menu rows, READY + status LED) so a screen without live lines is a lit LCD, never blank. */
  private drawIdle(slot: number, kind?: string) {
    const st = stylOf(kind), c = this.ctx;
    const [u, v] = slotUv(slot);
    const x = u * ATLAS_PX, y = (1 - v) * ATLAS_PX - TILE_H;
    c.fillStyle = st.bg;
    c.fillRect(x, y, TILE_W, TILE_H);
    c.fillStyle = st.fg;
    c.globalAlpha = 0.3;
    c.fillRect(x + 8, y + 8, TILE_W - 16, 14);
    c.globalAlpha = 0.5;
    [150, 112, 184].forEach((w, i) => c.fillRect(x + 12, y + 36 + i * 22, w, 8));
    c.globalAlpha = 0.9;
    c.font = st.font;
    c.textBaseline = 'top';
    c.fillText('READY', x + 12, y + TILE_H - 26);
    c.fillRect(x + TILE_W - 24, y + TILE_H - 22, 10, 10);
    c.globalAlpha = 1;
  }
  private idleSlot = new Map<string, number>();
  /** Draw the idle tile for `dev` once per slot assignment while it has no live lines. */
  ensureIdle(dev: string, slot: number, kind?: string) {
    if (slot <= 0 || this.lines.has(dev) || this.idleSlot.get(dev) === slot) return;
    for (const [d, s] of this.idleSlot) if (s === slot) this.idleSlot.delete(d);
    this.idleSlot.set(dev, slot);
    this.drawIdle(slot, kind);
    this.texture.needsUpdate = true;
  }
  /** Give the first MAX_LIVE devices (nearest first) a slot 1..MAX_LIVE; everyone else gets 0. Slots are sticky per device. */
  assign(devsNearestFirst: readonly string[]): Map<string, number> {
    const want = devsNearestFirst.slice(0, MAX_LIVE);
    const keep = new Map<string, number>();
    const used = new Set<number>();
    for (const d of want) { const s = this.slotOf.get(d); if (s) { keep.set(d, s); used.add(s); } }
    let next = 1;
    for (const d of want) {
      if (keep.has(d)) continue;
      while (used.has(next)) next++;
      keep.set(d, next); used.add(next);
      const l = this.lines.get(d); if (l) l.drawn = ''; // force a redraw into the recycled tile
    }
    this.slotOf = keep;
    return keep;
  }
  setLines(dev: string, lines: string[] | null, kind?: string) {
    if (!lines) { this.lines.delete(dev); this.idleSlot.delete(dev); return; }
    this.idleSlot.delete(dev);
    const cur = this.lines.get(dev);
    if (cur) { cur.lines = lines; cur.kind = kind ?? cur.kind; } else this.lines.set(dev, { kind, lines, drawn: '' });
    // A panel snapshot can arrive between two on-demand render ticks. Bypass the
    // 500 ms animation throttle once so the very next render uploads that state
    // instead of leaving the LCD on its black standby tile until another event.
    this.last = -Infinity;
  }
  /** Draw changed tiles, at most once per REDRAW_MS. Returns how many tiles were redrawn. */
  update(nowMs: number): number {
    if (nowMs - this.last < REDRAW_MS) return 0;
    this.last = nowMs;
    let n = 0;
    for (const [dev, slot] of this.slotOf) {
      const e = this.lines.get(dev);
      if (!e) continue;
      const sig = e.lines.join('\n');
      if (sig === e.drawn) continue;
      e.drawn = sig;
      const st = stylOf(e.kind);
      const [u, v] = slotUv(slot);
      const x = u * ATLAS_PX, y = (1 - v) * ATLAS_PX - TILE_H;
      const c = this.ctx;
      c.fillStyle = st.bg;
      c.fillRect(x, y, TILE_W, TILE_H);
      c.fillStyle = st.fg;
      c.textBaseline = 'top';
      // the letters are as large as the glass allows: a few short lines are read from farther away
      const rows = e.lines.slice(0, 6).map((t) => t.slice(0, 28));
      const px = Math.max(12, Math.min(34, Math.floor(Math.min((TILE_H - 12) / (rows.length * 1.18), (TILE_W - 16) / (0.6 * Math.max(8, ...rows.map((t) => t.length)))))));
      c.font = st.font.replace(/^\d+px/, `${px}px`);
      rows.forEach((t, i) => c.fillText(t, x + 8, y + 6 + i * px * 1.18, TILE_W - 16));
      n++;
    }
    if (n) this.texture.needsUpdate = true;
    return n;
  }
  dispose() { this.texture.dispose(); }
}

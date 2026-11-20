/** Greedy, collision-aware placement for canvas text (port labels, link tooltip). Pure. */

export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}
type P = { x: number; y: number };

export const overlapArea = (a: Box, b: Box) =>
  Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)) * Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));

/**
 * Place a w x h box beside a line through `p` running along unit `u`, offset `gap` px to one side.
 * `steps` are distances along `u`: from `p` to the box's near edge ('end', for a label next to a cable end)
 * or from `p` to the box centre ('mid'). Tries each step on both sides and keeps the first spot that
 * overlaps nothing in `taken` and stays within `maxAlong`; otherwise the least-overlapping one, flagged
 * `clear: false` so the caller can hide it instead of printing text over text.
 */
export function placeBeside(
  p: P,
  u: P,
  w: number,
  h: number,
  taken: Box[],
  { steps, gap, anchor, maxAlong = Infinity }: { steps: number[]; gap: number; anchor: 'end' | 'mid'; maxAlong?: number },
): Box & { clear: boolean } {
  const n = { x: -u.y, y: u.x };
  const eu = (Math.abs(u.x) * w + Math.abs(u.y) * h) / 2;
  const en = (Math.abs(n.x) * w + Math.abs(n.y) * h) / 2;
  let best: Box & { clear: boolean } = { x: p.x, y: p.y, w, h, clear: false };
  let bestCost = Infinity;
  for (const s of steps) {
    const along = anchor === 'end' ? s + eu : s;
    for (const side of [1, -1]) {
      const cx = p.x + u.x * along + n.x * side * (en + gap);
      const cy = p.y + u.y * along + n.y * side * (en + gap);
      const box = { x: cx - w / 2, y: cy - h / 2, w, h };
      // Past maxAlong is a soft cost: on a short link, sliding past the midpoint beats covering a node caption.
      let hit = 0;
      for (const t of taken) hit += overlapArea(box, t);
      const cost = (Math.abs(along) + eu > maxAlong ? 80 : 0) + Math.abs(s) * 1e-3 + hit;
      if (cost < 1) return { ...box, clear: true };
      if (cost < bestCost) [best, bestCost] = [{ ...box, clear: hit < 1 }, cost];
    }
  }
  return best;
}

/** Rough rendered width of system-ui text at `px` size (no DOM measure: placement runs every frame). */
export const textWidth = (text: string, px: number) => text.length * px * 0.58 + 4;

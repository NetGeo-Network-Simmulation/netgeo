/**
 * TooltipLayer — themed replacement for native `title` tooltips. The desktop
 * webview paints native tooltips as an empty black box (RC4 s4, RC10 "Modules &
 * power"), so on hover/focus the nearest [title] is moved to a data attribute
 * (native tooltip never fires) and drawn here with theme tokens. One document
 * listener set instead of touching ~70 call sites. The title is restored on
 * leave; icon-only elements keep an accessible name via aria-label meanwhile.
 */
import { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { zc } from '@/theme/z';

interface Tip { text: string; style: React.CSSProperties }

const TIP_W = 240;
const CONTROLS = 'button,a[href],input,select,textarea,[role=combobox],[role=tab]';

/** Side of the trigger where the tip covers the fewest other controls (below wins ties), so hovering one button never hides its neighbours (RC12 UI-06). */
function placeTip(el: HTMLElement, text: string): React.CSSProperties {
  const r = el.getBoundingClientRect(), vw = window.innerWidth, vh = window.innerHeight;
  const w = Math.min(TIP_W, text.length * 6.2 + 16), h = Math.ceil((text.length * 6.2) / (w - 16)) * 16 + 8;
  const cx = Math.max(w / 2 + 8, Math.min(r.left + r.width / 2, vw - w / 2 - 8));
  const cy = Math.max(h / 2 + 8, Math.min(r.top + r.height / 2, vh - h / 2 - 8));
  const sides = [
    { b: { l: cx - w / 2, r: cx + w / 2, t: r.bottom + 6, b: r.bottom + 6 + h }, css: { left: cx, top: r.bottom + 6, transform: 'translateX(-50%)' } },
    { b: { l: cx - w / 2, r: cx + w / 2, t: r.top - 6 - h, b: r.top - 6 }, css: { left: cx, bottom: vh - r.top + 6, transform: 'translateX(-50%)' } },
    { b: { l: r.right + 8, r: r.right + 8 + w, t: cy - h / 2, b: cy + h / 2 }, css: { left: r.right + 8, top: cy, transform: 'translateY(-50%)' } },
    { b: { l: r.left - 8 - w, r: r.left - 8, t: cy - h / 2, b: cy + h / 2 }, css: { left: r.left - 8, top: cy, transform: 'translate(-100%, -50%)' } },
  ];
  const others = [...document.querySelectorAll<HTMLElement>(CONTROLS)].filter((e) => e !== el && !el.contains(e) && !e.contains(el)).map((e) => e.getBoundingClientRect()).filter((b) => b.width > 0);
  let best = sides[0]!, bestCost = Infinity;
  for (const c of sides) {
    const off = c.b.l < 4 || c.b.r > vw - 4 || c.b.t < 4 || c.b.b > vh - 4;
    const cost = (off ? 1000 : 0) + others.filter((o) => o.left < c.b.r && o.right > c.b.l && o.top < c.b.b && o.bottom > c.b.t).length;
    if (cost < bestCost) [best, bestCost] = [c, cost];
  }
  return best.css;
}

export function TooltipLayer() {
  const [tip, setTip] = useState<Tip | null>(null);

  useEffect(() => {
    let timer = 0;
    let el: HTMLElement | null = null;
    const restore = () => {
      window.clearTimeout(timer);
      if (el) {
        const t = el.getAttribute('data-ng-tip');
        if (t !== null && !el.hasAttribute('title')) el.setAttribute('title', t);
        el.removeAttribute('data-ng-tip');
        if (el.hasAttribute('data-ng-tip-label')) { el.removeAttribute('aria-label'); el.removeAttribute('data-ng-tip-label'); }
      }
      el = null;
      setTip(null);
    };
    const enter = (e: Event) => {
      const next = (e.target as Element | null)?.closest?.('[title]') as HTMLElement | null;
      if (!next || next === el) return;
      restore();
      const text = next.getAttribute('title')?.trim();
      if (!text) return;
      el = next;
      next.setAttribute('data-ng-tip', text);
      next.removeAttribute('title');
      if (!next.hasAttribute('aria-label') && !next.textContent?.trim()) {
        next.setAttribute('aria-label', text);
        next.setAttribute('data-ng-tip-label', '');
      }
      timer = window.setTimeout(() => {
        setTip({ text, style: placeTip(next, text) });
      }, 450);
    };
    const leave = (e: Event) => {
      const rel = (e as MouseEvent).relatedTarget as Node | null;
      if (el && (!rel || !el.contains(rel))) restore();
    };
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') restore(); };
    document.addEventListener('mouseover', enter);
    document.addEventListener('focusin', enter);
    document.addEventListener('mouseout', leave);
    document.addEventListener('focusout', leave);
    document.addEventListener('keydown', key);
    document.addEventListener('scroll', restore, true);
    document.addEventListener('mousedown', restore, true);
    return () => {
      restore();
      document.removeEventListener('mouseover', enter);
      document.removeEventListener('focusin', enter);
      document.removeEventListener('mouseout', leave);
      document.removeEventListener('focusout', leave);
      document.removeEventListener('keydown', key);
      document.removeEventListener('scroll', restore, true);
      document.removeEventListener('mousedown', restore, true);
    };
  }, []);

  if (!tip) return null;
  return createPortal(
    <div
      role="tooltip"
      style={{ ...tip.style, maxWidth: TIP_W }}
      className={`panel pointer-events-none fixed rounded-md border border-fg/15 px-2 py-1 text-[11px] leading-4 text-fg shadow-glass ${zc.toast}`}
    >
      {tip.text}
    </div>,
    document.body,
  );
}

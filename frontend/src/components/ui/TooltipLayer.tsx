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

interface Tip { text: string; x: number; y: number; top: number }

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
        const r = next.getBoundingClientRect();
        setTip({ text, x: r.left + r.width / 2, y: r.bottom + 6, top: r.top - 6 });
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
  const vw = window.innerWidth;
  const w = 240;
  const left = Math.max(w / 2 + 8, Math.min(tip.x, vw - w / 2 - 8)); // centred via translateX; clamped for the widest case
  const flip = tip.y > window.innerHeight - 60;
  return createPortal(
    <div
      role="tooltip"
      style={{ left, transform: 'translateX(-50%)', top: flip ? undefined : tip.y, bottom: flip ? window.innerHeight - tip.top : undefined, maxWidth: w }}
      className={`panel pointer-events-none fixed rounded-md border border-fg/15 px-2 py-1 text-[11px] leading-4 text-fg shadow-glass ${zc.toast}`}
    >
      {tip.text}
    </div>,
    document.body,
  );
}

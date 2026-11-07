import rough from 'roughjs';

// Faithful port of the approved loader draft (memory-vault/research/design/netgeo-loader-pencil-draft.html).
const NS = 'http://www.w3.org/2000/svg';
const E = 44.5;
const R = 1.2;
// Per-phase tuning in one place (Surya, 7 Nov).
export const SP = { draw: 1.45, strokePause: [35, 95] as [number, number], packet: 1150, hold: 380, erase: 1.35, flip: 400, word: 0.7, letterPause: 120, finalHold: 1700, rest: 600 };
export const CAPTIONS = ['Starting engine…', 'Loading topology…', 'Mapping locations…'];
const WORD = ['M52 201 Q53 189 54 177 Q62 189 70 200 Q71 188 72 176', 'M78 194 Q90 192 88 186 Q84 181 79 187 Q75 196 84 200 Q89 201 92 197', 'M99 177 Q97 190 99 199 Q101 203 106 199', 'M93 186 L106 185', 'M132 180 Q124 174 116 180 Q109 188 113 197 Q118 203 126 200 Q131 197 131 191 L124 191', 'M136 194 Q148 192 146 186 Q142 181 137 187 Q133 196 142 200 Q147 201 150 197', 'M162 186 Q154 184 154 193 Q155 201 162 200 Q168 198 167 190 Q165 184 159 186', 'M56 212 Q100 218 150 209'];

const eio = (u: number) => -(Math.cos(Math.PI * u) - 1) / 2;
const eob = (u: number) => { const c = 1.35; return 1 + (c + 1) * Math.pow(u - 1, 3) + c * Math.pow(u - 1, 2); };
const big = (d: string) => { let k = 0; return d.replace(/-?\d+(\.\d+)?/g, (n) => (k++ % 2 === 0 ? +n * 1.5 - 65 : +n * 1.5 - 200).toFixed(1)); };
const o = (s: number, w?: number, multi?: unknown, r?: number) => ({ stroke: 'currentColor', strokeWidth: w || 2, roughness: r == null ? R : r, bowing: 1.3, seed: s, disableMultiStroke: !multi });
const seed = () => 1 + Math.floor(Math.random() * 9999);

export interface PencilParts {
  svg: SVGSVGElement; art: SVGGElement; L: SVGGElement; W: SVGGElement; A: SVGGElement;
  pk: SVGCircleElement; pen: SVGGElement; trail: SVGGElement; crumbs: SVGGElement;
}
export type PencilPhase = 'scene' | 'finale' | 'done';
export interface PencilHooks { onCaption?: (c: string) => void; onPhase?: (p: PencilPhase) => void }

const CANCELLED = Symbol('cancelled');

/** Draws the static wordmark (reduced motion). */
export function drawStaticWord(p: PencilParts) {
  const rc = rough.svg(p.svg);
  WORD.forEach((d, k) => p.W.appendChild(rc.path(big(d), o(7 + 20 + k, 3.2, 0, Math.min(R * 0.35, 0.9)))));
  p.pen.setAttribute('opacity', '0');
}

/** Starts the loop. `stop()` cancels every frame; `setReady()` triggers the finale + hand-over. */
export function startPencil(p: PencilParts, hooks: PencilHooks = {}) {
  const { svg, art, L, W, A, pk, pen, trail, crumbs } = p;
  const rc = rough.svg(svg);
  const P = { x: 186, y: 40, a: 0, tilt: -14 };
  let IDLE = true, SPD = 1, dead = false, ready = false, rush = false, inFinale = false, readyAt = 0, raf = 0;
  const DEADLINE = 1800, FINAL_HOLD = 450; // ready -> onDone budget (Surya)
  const live = new Set<number>(); // pending one-shot rAF ids, cancelled on stop()

  function frame(ms: number, step: (u: number, n: number) => void, detached = false) {
    return new Promise<void>((res, rej) => {
      const t0 = performance.now();
      let id = 0;
      const f = (n: number) => {
        live.delete(id);
        if (dead) { if (!detached) rej(CANCELLED); return; }
        const u = rush && !detached ? 1 : Math.min(1, (n - t0) / ms); step(u, n); // rush: ready fast-forwards every non-finale frame
        if (u < 1) { id = requestAnimationFrame(f); live.add(id); } else res();
      };
      id = requestAnimationFrame(f); live.add(id);
    });
  }
  // Hold that ready shortens to FINAL_HOLD after it arrives (or after the hold starts).
  const hold = (ms: number) => new Promise<void>((res, rej) => {
    const t0 = performance.now(); let id = 0;
    const f = () => {
      live.delete(id); if (dead) { rej(CANCELLED); return; }
      const t = performance.now();
      if (t >= (ready ? Math.min(t0 + ms, Math.max(t0, readyAt) + FINAL_HOLD) : t0 + ms)) res(); else { id = requestAnimationFrame(f); live.add(id); }
    };
    id = requestAnimationFrame(f); live.add(id);
  });
  function finish() { if (dead) return; dead = true; hooks.onPhase?.('done'); }
  const tick = (n: number) => { if (dead) return; if (ready && performance.now() - readyAt >= DEADLINE) { finish(); return; } if (IDLE) pose(n, false); raf = requestAnimationFrame(tick); };
  raf = requestAnimationFrame(tick);

  function pose(n: number, wob: boolean) {
    const k = P.a / 180, bob = IDLE ? Math.sin(n / 430) * 1.6 : 0, sway = IDLE ? Math.sin(n / 650) * 3 : (wob ? Math.sin(n / 70) * 3 : 0);
    pen.setAttribute('transform', `translate(${P.x} ${P.y + bob}) rotate(${P.a + P.tilt + sway}) translate(${-k * E} ${k * E})`);
  }
  function moveTo(b: { x: number; y: number }, lift: number, ms: number, ease = eio, tilt = 0) {
    IDLE = false; const a = { x: P.x, y: P.y }, t0 = P.tilt;
    return frame(ms, (u, n) => { const e = ease(u); P.x = a.x + (b.x - a.x) * e; P.y = a.y + (b.y - a.y) * e - Math.sin(u * Math.PI) * lift; P.tilt = t0 + (tilt - t0) * Math.min(1, u * 1.4); pose(n, false); });
  }
  // After drawing the pencil glides aside with overshoot, tilts, then idles.
  async function rest() {
    const b = { x: Math.min(184, Math.max(24, P.x + 24)), y: Math.min(186, Math.max(34, P.y + 12)) };
    await moveTo(b, 6, SP.rest / SPD, eob, -14); IDLE = true;
  }
  function flip(to: number) {
    IDLE = false; const a0 = P.a, t0 = P.tilt;
    return frame(SP.flip / SPD, (u, n) => { const e = eob(u); P.a = a0 + (to - a0) * e; P.tilt = t0 * (1 - u); pose(n, false); });
  }
  const pause = (r: [number, number]) => frame((r[0] + Math.random() * (r[1] - r[0])) / SPD, () => {});
  const hide = (ps: SVGPathElement[]) => ps.forEach((x) => { const l = x.getTotalLength(); x.style.strokeDasharray = `${l} ${l}`; x.style.strokeDashoffset = String(l); });
  const paths = (g: Element) => Array.from(g.querySelectorAll('path')) as SVGPathElement[];
  function split(g: Element) {
    paths(g).forEach((x) => {
      const parts = x.getAttribute('d')!.trim().split(/(?=M)/); if (parts.length < 2) return;
      parts.forEach((d) => { const c = x.cloneNode() as SVGPathElement; c.setAttribute('d', d); x.parentNode!.insertBefore(c, x); }); x.remove();
    });
  }

  function build(i: number, s: number) {
    const g: SVGGElement[] = [];
    if (i === 0) g.push(rc.circle(100, 96, 116, o(s, 2, 1)), rc.ellipse(100, 96, 50, 116, o(s + 1)), rc.curve([[44, 82], [100, 74], [156, 82]], o(s + 2)), rc.curve([[46, 112], [100, 120], [154, 112]], o(s + 3)), rc.circle(62, 66, 12, o(s + 5)), rc.circle(140, 72, 12, o(s + 6)), rc.circle(94, 138, 12, o(s + 7)));
    else if (i === 1) g.push(rc.circle(100, 50, 40, o(s)), rc.linearPath([[90, 44], [100, 38], [110, 44]], o(s + 1)), rc.linearPath([[90, 56], [100, 62], [110, 56]], o(s + 2)), rc.rectangle(26, 116, 58, 24, o(s + 3)), rc.linearPath([[36, 128], [74, 128]], o(s + 4)), rc.rectangle(120, 108, 52, 36, o(s + 5)), rc.linearPath([[134, 156], [158, 156]], o(s + 6)), rc.line(146, 144, 146, 156, o(s + 7)));
    else g.push(rc.curve([[18, 132], [60, 110], [100, 128], [140, 114], [182, 124]], o(s, 1.3)), rc.curve([[26, 152], [70, 132], [112, 148], [150, 136], [178, 144]], o(s + 1, 1.3)), rc.curve([[40, 168], [84, 156], [124, 164], [170, 162]], o(s + 2, 1.3)), rc.path('M100 126 C78 100 76 68 100 60 C124 68 122 100 100 126 Z', o(s + 3)), rc.circle(100, 82, 14, o(s + 4)), rc.arc(100, 82, 72, 72, -Math.PI / 3, Math.PI / 3, false, o(s + 5)), rc.arc(100, 82, 72, 72, 2 * Math.PI / 3, 4 * Math.PI / 3, false, o(s + 6)));
    const link = i === 0 ? rc.curve([[62, 66], [100, 42], [140, 72], [128, 116], [94, 138]], o(s + 4, 2.4)) : i === 1 ? rc.linearPath([[56, 116], [84, 68], [100, 72], [116, 68], [146, 108]], o(s + 8, 2.4)) : rc.arc(100, 82, 108, 108, -Math.PI / 3, Math.PI / 3, false, o(s + 8, 2.4));
    g.push(link); g.forEach((x) => L.appendChild(x));
    return link.querySelector('path') as SVGPathElement;
  }

  // `abort` lets "ready" cut a scene short between strokes.
  async function sketch(ps: SVGPathElement[], rate: number, gap?: [number, number], abort?: () => boolean) {
    for (const x of ps) {
      if (abort?.()) return;
      const l = x.getTotalLength(); if (l < 0.5) continue;
      const s = x.getPointAtLength(0), d = Math.hypot(s.x - P.x, s.y - P.y);
      if (d > 3) await moveTo(s, Math.min(12, d / 5), Math.min(300, 70 + d * 2.4) / SPD);
      await frame((60 + l / rate) / SPD, (u, n) => { const e = eio(u); x.style.strokeDashoffset = String(l * (1 - e)); const q = x.getPointAtLength(e * l); P.x = q.x; P.y = q.y; pose(n, true); });
      await pause(gap || SP.strokePause);
    }
  }
  function ripple(pt: { x: number; y: number }) {
    const c = document.createElementNS(NS, 'circle');
    c.setAttribute('cx', String(pt.x)); c.setAttribute('cy', String(pt.y)); c.setAttribute('fill', 'none'); c.setAttribute('stroke', 'currentColor'); c.setAttribute('stroke-width', '1.6');
    A.appendChild(c); void frame(650, (u) => { c.setAttribute('r', String(4 + u * 18)); c.setAttribute('opacity', String(1 - u)); }, true);
  }
  async function packet(path: SVGPathElement, back: boolean) {
    const l = path.getTotalLength(); pk.setAttribute('opacity', '1');
    await frame(SP.packet / SPD, (u) => { let e = u < .5 ? 2 * u * u : 1 - Math.pow(-2 * u + 2, 2) / 2; if (back) e = 1 - e; const q = path.getPointAtLength(e * l); pk.setAttribute('cx', String(q.x)); pk.setAttribute('cy', String(q.y)); });
    pk.setAttribute('opacity', '0'); ripple(path.getPointAtLength(back ? 0 : l));
  }
  function crumb(x: number, y: number) {
    const c = document.createElementNS(NS, 'circle');
    c.setAttribute('r', (0.8 + Math.random()).toFixed(2)); c.setAttribute('fill', Math.random() < .5 ? '#E88F9B' : '#9A9A9A'); crumbs.appendChild(c);
    const dx = (Math.random() - .5) * 14;
    void frame(600, (u) => { c.setAttribute('cx', String(x + dx * u)); c.setAttribute('cy', String(y + 4 + u * u * 16)); c.setAttribute('opacity', String(1 - u)); }, true).then(() => c.remove());
  }
  const clear = () => { L.innerHTML = ''; W.innerHTML = ''; A.innerHTML = ''; trail.innerHTML = ''; };
  async function erase() {
    const b = art.getBBox(); if (!b.width) return;
    const pts: { x: number; y: number }[] = []; let row = 0;
    for (let y = b.y; y <= b.y + b.height + 10; y += 13, row++) {
      const xs: number[] = []; for (let x = b.x - 6; x <= b.x + b.width + 6; x += 8) xs.push(x); if (row % 2) xs.reverse();
      xs.forEach((x, j) => pts.push({ x, y: y + (j % 2 ? 5 : -5) + Math.random() * 3 - 1.5 }));
    }
    const cum = [0]; for (let i = 1; i < pts.length; i++) cum.push(cum[i - 1]! + Math.hypot(pts[i]!.x - pts[i - 1]!.x, pts[i]!.y - pts[i - 1]!.y));
    const total = cum[cum.length - 1]!;
    await moveTo(pts[0]!, 14, 320 / SPD, eio, 0); await flip(180);
    const pl = document.createElementNS(NS, 'polyline');
    ([['fill', 'none'], ['stroke', 'black'], ['stroke-width', '16'], ['stroke-linecap', 'round'], ['stroke-linejoin', 'round']] as const).forEach(([k, v]) => pl.setAttribute(k, v));
    trail.appendChild(pl);
    let idx = 0, lastC = 0;
    await frame(total / (SP.erase * SPD), (u, n) => {
      const d = eio(u) * total; while (idx < cum.length - 2 && cum[idx + 1]! < d) idx++;
      const a = pts[idx]!, z = pts[idx + 1]!, f = (d - cum[idx]!) / Math.max(1e-6, cum[idx + 1]! - cum[idx]!);
      P.x = a.x + (z.x - a.x) * f; P.y = a.y + (z.y - a.y) * f; pose(n, true);
      pl.setAttribute('points', pts.slice(0, idx + 1).map((q) => `${q.x.toFixed(1)},${q.y.toFixed(1)}`).join(' ') + ` ${P.x.toFixed(1)},${P.y.toFixed(1)}`);
      if (n - lastC > 45) { lastC = n; crumb(P.x, P.y); }
    });
    await flip(0); clear(); await rest();
  }

  async function finale() {
    inFinale = true; rush = false; hooks.onPhase?.('finale'); hooks.onCaption?.('Ready');
    const s = seed();
    WORD.forEach((d, k) => W.appendChild(rc.path(big(d), o(s + 20 + k, 3.2, 0, Math.min(R * 0.35, 0.9)))));
    split(W); const wp = paths(W); hide(wp);
    await sketch(wp, SP.word, [SP.letterPause, SP.letterPause + 60]); await rest();
  }

  async function loop() {
    pose(0, false); await frame(ready ? 0 : 500, () => {});
    for (;;) {
      hooks.onPhase?.('scene');
      for (let i = 0; i < 3 && !ready; i++) {
        hooks.onCaption?.(CAPTIONS[i]!);
        const link = build(i, seed()); split(L); const ps = paths(L); hide(ps);
        await sketch(ps, SP.draw, undefined, () => ready);
        if (ready) { clear(); break; } // finish quickly: drop the unfinished scene, go straight to the wordmark
        await rest();
        const lp = ps[ps.length - 1]!;
        await packet(link.isConnected ? link : lp, false);
        if (!ready) await packet(link.isConnected ? link : lp, true);
        await frame(SP.hold, () => {});
        if (ready) { clear(); break; }
        await erase();
      }
      await finale();
      await hold(SP.finalHold);
      if (ready) { finish(); return; }
      inFinale = false; await erase();
    }
  }
  loop().catch((e) => { if (e !== CANCELLED) throw e; });

  return {
    setReady() { if (ready) return; ready = true; readyAt = performance.now(); SPD = 2.2; rush = !inFinale; }, // hurry whatever is left
    stop() { dead = true; cancelAnimationFrame(raf); live.forEach((id) => cancelAnimationFrame(id)); live.clear(); },
  };
}

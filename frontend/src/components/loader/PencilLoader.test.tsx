import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import PencilLoader from './PencilLoader';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// Manual rAF + clock so the animation can be driven deterministically.
let q = new Map<number, FrameRequestCallback>(), nextId = 1, now = 0;
const cancel = vi.fn((id: number) => { q.delete(id); });
async function run(ms: number) {
  for (let t = 0; t < ms; t += 16) {
    now += 16;
    const cbs = [...q.values()]; q = new Map();
    await act(async () => { cbs.forEach((f) => f(now)); await Promise.resolve(); await Promise.resolve(); });
  }
}
function mount(props: Parameters<typeof PencilLoader>[0]) {
  const host = document.createElement('div');
  const root = createRoot(host);
  act(() => root.render(<PencilLoader {...props} />));
  return { host, root, set: (p: Parameters<typeof PencilLoader>[0]) => act(() => root.render(<PencilLoader {...p} />)) };
}

beforeEach(() => {
  q = new Map(); nextId = 1; now = 0; cancel.mockClear();
  vi.stubGlobal('requestAnimationFrame', (f: FrameRequestCallback) => { q.set(nextId, f); return nextId++; });
  vi.stubGlobal('cancelAnimationFrame', cancel);
  vi.spyOn(performance, 'now').mockImplementation(() => now);
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {} }));
  // happy-dom has no SVG geometry
  Object.assign(Object.getPrototypeOf(document.createElementNS('http://www.w3.org/2000/svg', 'g')), { getBBox: () => ({ x: 0, y: 0, width: 100, height: 60 }) });
  Object.assign(Element.prototype, {
    getTotalLength: () => 40,
    getPointAtLength: () => ({ x: 20, y: 20 }),
    getBBox: () => ({ x: 0, y: 0, width: 100, height: 60 }),
  });
});
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe('PencilLoader', () => {
  it('plays the NetGeo finale once after ready, then hands over', async () => {
    const onDone = vi.fn();
    const m = mount({ ready: false, onDone });
    await run(1500);
    expect(m.host.firstElementChild!.getAttribute('data-phase')).toBe('scene');
    m.set({ ready: true, onDone });
    for (let i = 0; i < 40 && m.host.firstElementChild!.getAttribute('data-phase') !== 'finale'; i++) await run(50);
    expect(m.host.firstElementChild!.getAttribute('data-phase')).toBe('finale');
    expect(m.host.querySelectorAll('[data-p="W"] path').length).toBeGreaterThan(0);
    expect(onDone).not.toHaveBeenCalled();
    await run(3500);
    expect(onDone).toHaveBeenCalledTimes(1);
    act(() => m.root.unmount());
  });

  // ready -> onDone must stay within Surya's 1.8 s budget wherever ready lands.
  async function doneAfterReady(warm: (m: ReturnType<typeof mount>) => Promise<void>) {
    const onDone = vi.fn();
    const m = mount({ ready: false, onDone });
    await warm(m);
    expect(onDone).not.toHaveBeenCalled();
    m.set({ ready: true, onDone });
    const t0 = now;
    for (let i = 0; i < 200 && !onDone.mock.calls.length; i++) await run(16);
    expect(onDone).toHaveBeenCalledTimes(1);
    const dt = now - t0; act(() => m.root.unmount());
    return dt;
  }
  const until = (m: ReturnType<typeof mount>, ok: () => boolean) => async () => { for (let i = 0; i < 2000 && !ok(); i++) await run(16); expect(ok()).toBe(true); void m; };
  it('hands over within 1.8 s when ready arrives mid-draw', async () => {
    expect(await doneAfterReady(async () => { await run(700); })).toBeLessThanOrEqual(1800);
  });
  it('hands over within 1.8 s when ready arrives mid-erase', async () => {
    let erasing = () => false;
    const dt = await doneAfterReady(async (m) => { erasing = () => m.host.querySelector('[data-p="trail"]')!.childNodes.length > 0; await until(m, erasing)(); await run(160); });
    expect(dt).toBeLessThanOrEqual(1800);
  });
  it('hands over within 1.8 s when ready arrives during the final hold', async () => {
    const dt = await doneAfterReady(async (m) => {
      const fin = () => m.host.firstElementChild!.getAttribute('data-phase') === 'finale';
      await until(m, fin)(); await run(3000); // well into the hold (finale drawn, 1.7 s hold running)
    });
    expect(dt).toBeLessThanOrEqual(1800);
  });

  it('cancels pending animation frames on unmount', async () => {
    const m = mount({});
    await run(300);
    expect(q.size).toBeGreaterThan(0);
    act(() => m.root.unmount());
    expect(q.size).toBe(0);
    expect(cancel).toHaveBeenCalled();
  });

  it('renders a static wordmark under prefers-reduced-motion', async () => {
    vi.stubGlobal('matchMedia', (query: string) => ({ matches: true, media: query, addEventListener() {}, removeEventListener() {} }));
    const onDone = vi.fn();
    const m = mount({ ready: true, onDone });
    expect(m.host.firstElementChild!.getAttribute('data-phase')).toBe('static');
    expect(m.host.querySelectorAll('[data-p="W"] path').length).toBe(8);
    expect(q.size).toBe(0);
    await new Promise((r) => setTimeout(r, 350));
    expect(onDone).toHaveBeenCalledTimes(1);
    act(() => m.root.unmount());
  });
});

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

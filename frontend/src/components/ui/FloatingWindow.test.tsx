import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it } from 'vitest';
import { clearOfOverlays, CollapseToggle, DockToggle, FloatingWindow, useDock } from './FloatingWindow';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

function Probe() {
  const d = useDock('t', { mode: 'docked', rect: { x: 10, y: 10, w: 300, h: 200 } });
  return (
    <>
      <DockToggle mode={d.mode} onChange={d.setMode} edge="right" />
      {d.mode === 'floating' && (
        <FloatingWindow label="Probe" rect={d.rect} onRect={d.setRect}><div data-dock-drag>hdr</div></FloatingWindow>
      )}
    </>
  );
}

describe('dock toggle', () => {
  it('floats, moves with Alt+arrow, persists, and docks back', async () => {
    localStorage.clear();
    const el = document.createElement('div');
    document.body.appendChild(el);
    const root = createRoot(el);
    await act(async () => root.render(<Probe />));
    await act(async () => el.querySelector<HTMLButtonElement>('button')!.click());
    const win = el.querySelector<HTMLElement>('[data-floating-window]')!;
    expect(win).toBeTruthy();
    await act(async () => {
      win.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', altKey: true, bubbles: true }));
    });
    expect(el.querySelector<HTMLElement>('[data-floating-window]')!.style.left).toBe('34px');
    expect(localStorage.getItem('ng.dock.t')).toContain('"mode":"floating"');
    await act(async () => el.querySelector<HTMLButtonElement>('button')!.click());
    expect(el.querySelector('[data-floating-window]')).toBeNull();
    root.unmount();
  });

  it('allows a floating window to move onto an existing window without being relocated', async () => {
    localStorage.clear();
    function MoveProbe() {
      const d = useDock('free-move', { mode: 'docked', rect: { x: 10, y: 10, w: 300, h: 200 } });
      return (
        <>
          <DockToggle mode={d.mode} onChange={d.setMode} edge="right" />
          <button onClick={() => d.setRect({ x: 120, y: 90, w: 300, h: 200 })}>move</button>
          {d.mode === 'floating' && <FloatingWindow label="Free" rect={d.rect} onRect={d.setRect}><div data-dock-drag>hdr</div></FloatingWindow>}
        </>
      );
    }
    const obstacle = document.createElement('div');
    obstacle.setAttribute('data-floating-window', '');
    obstacle.setAttribute('data-dock-panel', 'other');
    obstacle.getBoundingClientRect = () => ({ left: 80, top: 60, right: 500, bottom: 360, width: 420, height: 300, x: 80, y: 60, toJSON() {} }) as DOMRect;
    document.body.appendChild(obstacle);
    const el = document.createElement('div');
    document.body.appendChild(el);
    const root = createRoot(el);
    await act(async () => root.render(<MoveProbe />));
    const buttons = () => el.querySelectorAll<HTMLButtonElement>('button');
    await act(async () => buttons()[0]!.click());
    await act(async () => buttons()[1]!.click());
    expect(el.querySelector<HTMLElement>('[data-floating-window]')!.style.left).toBe('120px');
    expect(el.querySelector<HTMLElement>('[data-floating-window]')!.style.top).toBe('90px');
    act(() => root.unmount());
    obstacle.remove();
  });
});

describe('window controls', () => {
  it('Esc closes, collapse hides the body but keeps the title bar, 8 grips resize, focus enters and returns', async () => {
    const el = document.createElement('div');
    document.body.appendChild(el);
    const opener = document.createElement('button');
    document.body.appendChild(opener);
    opener.focus();
    const root = createRoot(el);
    let closed = 0;
    const view = (collapsed: boolean) => (
      <FloatingWindow label="W" rect={{ x: 10, y: 10, w: 300, h: 200 }} onRect={() => {}} collapsed={collapsed} onClose={() => closed++}>
        <div data-dock-drag>bar<CollapseToggle collapsed={collapsed} onChange={() => {}} /></div>
        <div id="body">body</div>
      </FloatingWindow>
    );
    await act(async () => root.render(view(false)));
    const win = el.querySelector<HTMLElement>('[data-floating-window]')!;
    expect(document.activeElement).toBe(win);
    expect(win.hasAttribute('data-occupant')).toBe(true);
    expect(el.querySelectorAll('[data-grip]').length).toBe(8);
    await act(async () => { win.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); });
    expect(closed).toBe(1);
    await act(async () => root.render(view(true)));
    expect(win.dataset.collapsed).toBe('true');
    expect(el.querySelectorAll('[data-grip]').length).toBe(0);
    expect(win.style.height).toBe('');
    await act(async () => root.unmount());
    expect(document.activeElement).toBe(opener);
  });
});

describe('clearOfOverlays (RC8 M08)', () => {
  it('keeps a clear rect and moves one that sits on the toolbar', async () => {
    const { clearOfOverlays } = await import('./FloatingWindow');
    const tb = document.createElement('div');
    tb.getBoundingClientRect = () => ({ left: 0, top: 600, width: 400, height: 40, right: 400, bottom: 640, x: 0, y: 600, toJSON() {} }) as DOMRect;
    const r = { x: 100, y: 100, w: 300, h: 200 };
    expect(clearOfOverlays(r, [tb])).toEqual(r);
    const moved = clearOfOverlays({ x: 50, y: 500, w: 300, h: 200 }, [tb]);
    expect(moved.y + 200 <= 600 || moved.x >= 400).toBe(true);
  });
});

describe('clearOfOverlays (RC9 M08)', () => {
  const box = (cls: Record<string, string>, r: { l: number; t: number; w: number; h: number }) => {
    const e = document.createElement('div');
    for (const [k, v] of Object.entries(cls)) e.setAttribute(k, v);
    e.getBoundingClientRect = () => ({ left: r.l, top: r.t, right: r.l + r.w, bottom: r.t + r.h, width: r.w, height: r.h, x: r.l, y: r.t, toJSON() {} });
    return e;
  };
  it('never lands on the bottom toolbar or the selected node: it is trimmed instead', () => {
    const bar = box({ 'data-topo-toolbar': '' }, { l: 12, t: 700, w: 400, h: 42 });
    const rect = { x: 100, y: 300, w: 700, h: 440 };
    const out = clearOfOverlays(rect, [bar]);
    expect(out.y + out.h <= 700 || out.y >= 742 + 12).toBe(true);
    expect(out.h).toBeGreaterThanOrEqual(200);
  });
});

import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it } from 'vitest';
import { DockToggle, FloatingWindow, useDock } from './FloatingWindow';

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
    expect(localStorage.getItem('ng.dock.anon.t')).toContain('"mode":"floating"');
    await act(async () => el.querySelector<HTMLButtonElement>('button')!.click());
    expect(el.querySelector('[data-floating-window]')).toBeNull();
    root.unmount();
  });
});

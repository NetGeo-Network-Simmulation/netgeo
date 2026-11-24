import { act, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it } from 'vitest';
import { Popover } from './Popover';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

function Harness({ onPick }: { onPick: () => void }) {
  const [open, setOpen] = useState(true);
  const ref = useRef<HTMLDivElement>(null);
  return (
    <div ref={ref}>
      <button id="anchor">menu</button>
      {open && <Popover anchorRef={ref} onClose={() => setOpen(false)} role="menu"><button id="item" onClick={onPick}>Light theme</button></Popover>}
    </div>
  );
}

describe('Popover (RC12 UI-01)', () => {
  it('portals to body, takes clicks, and closes on outside mousedown or Escape', async () => {
    const host = document.createElement('div');
    document.body.append(host);
    const root = createRoot(host);
    let picked = 0;
    await act(async () => root.render(<Harness onPick={() => picked++} />));
    const menu = () => document.querySelector('[role=menu]');
    expect(menu()?.parentElement).toBe(document.body); // out of any backdrop-filter ancestor
    await act(async () => { document.getElementById('item')!.dispatchEvent(new MouseEvent('mousedown', { bubbles: true })); });
    await act(async () => { document.getElementById('item')!.click(); });
    expect(picked).toBe(1);
    expect(menu()).not.toBeNull(); // mousedown inside the menu must not close it before the click lands
    await act(async () => { document.body.dispatchEvent(new MouseEvent('mousedown', { bubbles: true })); });
    expect(menu()).toBeNull();
    await act(async () => root.unmount());
    host.remove();
  });

  it('Escape closes it', async () => {
    const host = document.createElement('div');
    document.body.append(host);
    const root = createRoot(host);
    await act(async () => root.render(<Harness onPick={() => {}} />));
    await act(async () => { document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); });
    expect(document.querySelector('[role=menu]')).toBeNull();
    await act(async () => root.unmount());
    host.remove();
  });
});

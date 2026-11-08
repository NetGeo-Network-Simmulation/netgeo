import { describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const written: string[][] = [];
let emit: ((c: string, k: string) => void) | null = null;

vi.mock('@xterm/xterm', () => ({
  Terminal: class {
    buf: string[] = [];
    cols = 80; rows = 24; options = {};
    constructor() { written.push(this.buf); }
    loadAddon() {}
    open() {}
    focus() {}
    attachCustomKeyEventHandler() {}
    write(t: string) { this.buf.push(t); }
    onData() { return { dispose() {} }; }
    onResize() { return { dispose() {} }; }
    clear() {}
    dispose() {}
    hasSelection() { return false; }
  },
}));
vi.mock('@xterm/addon-fit', () => ({ FitAddon: class { fit() {} } }));
vi.mock('@xterm/xterm/css/xterm.css', () => ({}));
vi.mock('@/hooks/useConsoleChannel', () => ({
  useConsoleChannel: () => ({
    getPrompt: () => 'sw#', state: 'open', ptyState: 'command', send() {}, openPty() {}, sendPtyInput() {}, resizePty() {},
    subscribe: (fn: (c: string, k: string) => void) => { emit = fn; return () => { emit = null; }; },
  }),
}));

import { ConsoleView } from './ConsolePanel';

describe('ConsoleView remount (dock <-> float)', () => {
  it('replays the session output into the new xterm', () => {
    const mount = () => {
      const root = createRoot(document.createElement('div'));
      act(() => root.render(<ConsoleView nodeId="n-hist" name="sw1" />));
      return root;
    };
    const a = mount();
    emit!('show version output\n', 'text');
    act(() => a.unmount());
    mount();
    expect(written[1]!.join('')).toContain('show version output');
  });
});

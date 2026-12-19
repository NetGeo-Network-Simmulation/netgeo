import { describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const written: string[][] = [];
let emit: ((c: string, k: string) => void) | null = null;
let key: (d: string) => void = () => {};
const sent: string[] = [];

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
    onData(fn: (d: string) => void) { key = fn; return { dispose() {} }; }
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
    getPrompt: () => 'sw#', state: 'open', ptyState: 'command', send(c: string) { sent.push(c); }, openPty() {}, sendPtyInput() {}, resizePty() {},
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

describe('ConsoleView paste (N-12)', () => {
  it('runs a pasted block line by line, each after the previous answer, and Ctrl+C stops it', () => {
    const root = createRoot(document.createElement('div'));
    act(() => root.render(<ConsoleView nodeId="n-paste" name="sw1" />));
    key('conf t\rbad line\rdescription why?\r\rend\rsh');
    expect(sent).toEqual(['conf t']);
    emit!('', 'text');
    expect(sent).toEqual(['conf t', 'bad line']);
    emit!('% Invalid input\n', 'text'); // an error does not stop the block; the `?` line is reported, not run
    expect(sent).toEqual(['conf t', 'bad line', 'end']);
    emit!('', 'text');
    key('\r');
    expect(sent.at(-1)).toBe('sh'); // unfinished tail stayed on the edit line
    emit!('', 'text'); // keys typed while 'sh' is unanswered would queue behind it (QA 18 Dec P3-6)

    key('a\rb\rc\r');
    key('\x03');
    emit!('', 'text');
    expect(sent.slice(-2)).toEqual(['sh', 'a']);
    act(() => root.unmount());
  });
});

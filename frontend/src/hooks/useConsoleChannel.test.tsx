import { act, useEffect } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ConsoleEvent } from '@/api/types';
import type { ConnState } from '@/api/ws';
import { useConsoleChannel, type ConsoleSession } from './useConsoleChannel';

class FakeChannel {
  sent: unknown[] = [];
  messages = new Set<(event: ConsoleEvent) => void>();
  states = new Set<(state: ConnState) => void>();
  connect() { return this; }
  close() {}
  send(payload: unknown) { this.sent.push(payload); }
  onMessage(listener: (event: ConsoleEvent) => void) {
    this.messages.add(listener);
    return () => this.messages.delete(listener);
  }
  onState(listener: (state: ConnState) => void) {
    this.states.add(listener);
    return () => this.states.delete(listener);
  }
  emit(event: ConsoleEvent) { this.messages.forEach((listener) => listener(event)); }
  emitState(state: ConnState) { this.states.forEach((listener) => listener(state)); }
}

let channel: FakeChannel;
vi.mock('@/api/ws', async (importOriginal) => {
  const original = await importOriginal<typeof import('@/api/ws')>();
  return { ...original, consoleChannel: () => (channel = new FakeChannel()) };
});

afterEach(() => {
  document.body.innerHTML = '';
});

describe('useConsoleChannel PTY negotiation', () => {
  it('sends a non-executing completion request and resolves its correlated answer', async () => {
    const host = document.createElement('div');
    document.body.append(host);
    const root = createRoot(host);
    let session: ConsoleSession | undefined;
    function Harness() {
      session = useConsoleChannel('node-complete');
      return null;
    }

    await act(async () => root.render(<Harness />));
    let answer: Promise<unknown>;
    act(() => {
      answer = session!.complete('sh', 2, 'tab');
    });
    const request = channel.sent.at(-1) as { request_id: string; type: string };
    expect(request).toMatchObject({ type: 'complete', line: 'sh', cursor: 2, trigger: 'tab' });
    act(() => channel.emit({
      type: 'complete',
      request_id: request.request_id,
      replace_start: 0,
      replace_end: 2,
      insert_text: 'show ',
      items: ['show'],
      help_text: '',
      prompt: 'r1# ',
    }));
    await expect(answer!).resolves.toMatchObject({ insert_text: 'show ', prompt: 'r1# ' });
    expect(session!.getPrompt()).toBe('r1# ');
    await act(async () => root.unmount());
  });

  it('opens, streams, resizes and closes PTY, then falls back to command mode', async () => {
    const host = document.createElement('div');
    document.body.append(host);
    const root = createRoot(host);
    let session: ConsoleSession | undefined;
    const out: string[] = [];
    function Harness() {
      session = useConsoleChannel('node-1');
      useEffect(() => session!.subscribe((c, k) => out.push(`${k}:${c}`)), []);
      return null;
    }

    await act(async () => root.render(<Harness />));
    act(() => {
      channel.emitState('open');
      channel.emit({ type: 'banner', text: 'FRR\n', prompt: 'r1> ', pty: true });
    });
    expect(session!.ptyState).toBe('available');
    act(() => session!.openPty(100, 30));
    expect(channel.sent).toContainEqual({ type: 'pty_open', cols: 100, rows: 30 });
    expect(session!.ptyState).toBe('opening');

    act(() => {
      channel.emit({ type: 'pty_open', ok: true });
      channel.emit({ type: 'output', text: '\x1b[32mr1#\x1b[0m\r' });
      session!.sendPtyInput('show ip route\r');
      session!.resizePty(132, 43);
    });
    expect(session!.ptyState).toBe('open');
    expect(out).toContain('stream:\x1b[32mr1#\x1b[0m\r'); // raw ANSI reaches xterm untouched
    expect(session!.getPrompt()).toBe('r1> ');
    expect(channel.sent).toContainEqual({ type: 'input', data: 'show ip route\r' });
    expect(channel.sent).toContainEqual({ type: 'resize', cols: 132, rows: 43 });

    act(() => channel.emit({ type: 'pty_closed', reason: 'idle timeout' }));
    expect(session!.ptyState).toBe('command');
    expect(out.join('\n')).toContain('using command mode');
    await act(async () => root.unmount());
  });

  it('starts a VM console on a clean screen, because the server replays it', async () => {
    const host = document.createElement('div');
    document.body.append(host);
    const root = createRoot(host);
    const out: string[] = [];
    let session: ConsoleSession | undefined;
    function Harness() {
      session = useConsoleChannel('node-vm');
      useEffect(() => session!.subscribe((c, k) => out.push(`${k}:${c}`)), []);
      return null;
    }
    await act(async () => root.render(<Harness />));
    act(() => {
      channel.emitState('open');
      channel.emit({ type: 'banner', text: 'r1\n', prompt: '', pty: true, vm: true });
    });
    act(() => session!.openPty(80, 24));
    act(() => {
      channel.emit({ type: 'pty_open', ok: true });
      channel.emit({ type: 'output', text: 'login: ' });
    });
    expect(out.slice(-2)).toEqual(['reset:', 'stream:login: ']);
    act(() => channel.emit({ type: 'pty_closed', reason: 'session ended' }));
    expect(out.at(-1)).toContain('console closed: session ended');
    await act(async () => root.unmount());
  });

  it('sends pty_close before a live terminal channel is torn down', async () => {
    const host = document.createElement('div');
    document.body.append(host);
    const root = createRoot(host);
    let session: ConsoleSession | undefined;
    function Harness() {
      session = useConsoleChannel('node-2');
      return null;
    }
    await act(async () => root.render(<Harness />));
    act(() => channel.emit({ type: 'banner', text: '', pty: true }));
    act(() => session!.openPty(80, 24));
    act(() => channel.emit({ type: 'pty_open', ok: true }));
    await act(async () => root.unmount());
    expect(channel.sent).toContainEqual({ type: 'pty_close' });
  });
});

describe('useConsoleChannel banner', () => {
  it('prints the banner once although every reconnect greets again (RC9 R14)', async () => {
    const host = document.createElement('div');
    document.body.append(host);
    const root = createRoot(host);
    const out: string[] = [];
    function Harness() {
      const session = useConsoleChannel('node-banner');
      useEffect(() => session.subscribe((c, k) => out.push(`${k}:${c}`)), []);
      return null;
    }
    await act(async () => root.render(<Harness />));
    act(() => {
      for (let i = 0; i < 3; i++) channel.emit({ type: 'banner', text: 'HostPC1 (forgeos) console\n', prompt: 'h> ' });
    });
    expect(out.filter((l) => l.includes('console'))).toHaveLength(1);
    // Re-selecting the node remounts the hook: the banner is not printed again (RC12 UI-09).
    act(() => root.unmount());
    const root2 = createRoot(host);
    await act(async () => root2.render(<Harness />));
    act(() => channel.emit({ type: 'banner', text: 'HostPC1 (forgeos) console\n', prompt: 'h> ' }));
    expect(out.filter((l) => l.includes('console'))).toHaveLength(1);
    act(() => root2.unmount());
  });

  it('reconnects on a host OS switch and wipes the old shell scrollback (R19-11)', async () => {
    const host = document.createElement('div');
    document.body.append(host);
    const root = createRoot(host);
    const out: string[] = [];
    const first = (os: string) => function Harness() {
      const session = useConsoleChannel('node-os', os);
      useEffect(() => session.subscribe((c, k) => out.push(`${k}:${c}`)), []);
      return null;
    };
    const Linux = first('linux');
    await act(async () => root.render(<Linux />));
    const before = channel;
    act(() => before.emit({ type: 'banner', text: '[linux host shell]\n', prompt: 'u$ ' }));
    const Windows = first('windows');
    await act(async () => root.render(<Windows />));
    expect(channel).not.toBe(before); // new channel = the new shell greets
    act(() => channel.emit({ type: 'banner', text: '[windows host shell]\n', prompt: 'C:\\> ' }));
    expect(out).toEqual(['text:[linux host shell]\n', 'reset:', 'text:[windows host shell]\n']);
    act(() => root.unmount());
  });
});

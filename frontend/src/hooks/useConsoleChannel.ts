/**
 * Per-node console hook. Opens /ws/console/{nodeId} and forwards everything the
 * device prints to `subscribe` listeners (the xterm view owns scrollback), and
 * exposes `send` / PTY input.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { consoleChannel } from '@/api/ws';
import type { ConnState } from '@/api/ws';
import type { ConsoleEvent } from '@/api/types';

/** 'stream' = raw PTY bytes (ANSI intact), 'text' = line-mode text, 'prompt' = prompt changed, 'reset' = banner changed (host OS switched): wipe scrollback. */
export type ConsoleChunkKind = 'stream' | 'text' | 'prompt' | 'reset';
export type ConsoleListener = (chunk: string, kind: ConsoleChunkKind) => void;
export interface ConsoleCompletion {
  request_id: string;
  replace_start: number;
  replace_end: number;
  insert_text: string;
  items: string[];
  help_text: string;
  prompt?: string;
}

export interface ConsoleSession {
  /** Prompt is also readable synchronously via `getPrompt` inside a listener. */
  getPrompt: () => string;
  subscribe: (fn: ConsoleListener) => () => void;
  state: ConnState;
  send: (cmd: string) => void;
  complete: (line: string, cursor: number, trigger: 'tab' | 'question' | 'double_tab') => Promise<ConsoleCompletion>;
  ptyState: 'command' | 'available' | 'opening' | 'open';
  openPty: (cols: number, rows: number) => void;
  sendPtyInput: (data: string) => void;
  resizePty: (cols: number, rows: number) => void;
}

/** Nodes whose banner this console session already printed: re-selecting a node remounts the hook but the xterm history survives (RC12 UI-09). */
/** Maps node -> the banner text printed; a changed banner (host OS switched) prints again (RC20 R19-11). */
const greetedNodes = new Map<string, string>();

export function useConsoleChannel(nodeId: string | null, os?: string): ConsoleSession {
  const listeners = useRef(new Set<ConsoleListener>());
  const pending = useRef(new Map<string, {
    resolve: (answer: ConsoleCompletion) => void;
    reject: (error: Error) => void;
    timer: ReturnType<typeof setTimeout>;
  }>());
  const [state, setState] = useState<ConnState>('connecting');
  const [ptyState, setPtyState] = useState<ConsoleSession['ptyState']>('command');
  const channelRef = useRef<ReturnType<typeof consoleChannel> | null>(null);
  const promptRef = useRef('');
  const getPrompt = useCallback(() => promptRef.current, []);
  const subscribe = useCallback((fn: ConsoleListener) => {
    listeners.current.add(fn);
    return () => void listeners.current.delete(fn);
  }, []);
  const replays = useRef(false); // a VM console replays its screen on every open
  const ptyStateRef = useRef<ConsoleSession['ptyState']>('command');
  ptyStateRef.current = ptyState;

  useEffect(() => {
    if (!nodeId) return;
    setPtyState('command');
    const channel = consoleChannel(nodeId);
    channelRef.current = channel;

    const emit: ConsoleListener = (chunk, kind) => listeners.current.forEach((fn) => fn(chunk, kind));
    const setPrompt = (p: string) => {
      promptRef.current = p;
      emit(p, 'prompt');
    };

    const offMsg = channel.onMessage((ev: ConsoleEvent) => {
      if (ev.type === 'complete') {
        const waiting = pending.current.get(ev.request_id);
        if (waiting) {
          clearTimeout(waiting.timer);
          pending.current.delete(ev.request_id);
          if (ev.prompt) promptRef.current = ev.prompt;
          waiting.resolve(ev);
        }
      } else if (ev.type === 'output') {
        if (ev.prompt) promptRef.current = ev.prompt; // before emit: view redraws with the new prompt
        if (ev.text != null) emit(ev.text, 'stream');
        else emit(ev.data ?? '', 'text');
      } else if (ev.type === 'banner' || ev.type === 'error') {
        // Backend greets with a `banner` (carrying the device prompt) and
        // reports failures via `error`; both are plain text to display.
        if (ev.type === 'banner' && ev.prompt) promptRef.current = ev.prompt;
        // every auto-reconnect is greeted again: print the banner once per console (R14)
        const seen = greetedNodes.get(nodeId);
        if (ev.type === 'banner' && seen !== undefined && seen !== ev.text) emit('', 'reset');
        if (ev.type === 'error' || seen !== ev.text) emit(ev.text, 'text');
        if (ev.type === 'banner') greetedNodes.set(nodeId, ev.text);
        if (ev.type === 'banner') replays.current = ev.vm === true;
        if (ev.type === 'banner') setPtyState(ev.pty ? 'available' : 'command');
      } else if (ev.type === 'prompt') {
        setPrompt(ev.prompt);
      } else if (ev.type === 'closed') {
        emit(`\n[session closed${ev.reason ? `: ${ev.reason}` : ''}]`, 'text');
      } else if (ev.type === 'pty_open') {
        if (replays.current) emit('', 'reset'); // before the replay arrives
        setPtyState('open');
      } else if (ev.type === 'pty_error') {
        emit(replays.current ? `\n[${ev.reason}]` : `\n[PTY unavailable: ${ev.reason}; using command mode]`, 'text');
        setPtyState('command');
      } else if (ev.type === 'pty_closed') {
        emit(replays.current ? `\n[console closed${ev.reason ? `: ${ev.reason}` : ''}]` : `\n[PTY closed${ev.reason ? `: ${ev.reason}` : ''}; using command mode]`, 'text');
        setPtyState('command');
      }
    });
    const offState = channel.onState(setState);
    channel.connect();

    return () => {
      offMsg();
      offState();
      pending.current.forEach((waiting) => {
        clearTimeout(waiting.timer);
        waiting.reject(new Error('console closed'));
      });
      pending.current.clear();
      if (ptyStateRef.current === 'opening' || ptyStateRef.current === 'open') {
        channel.send({ type: 'pty_close' });
      }
      channel.close();
      channelRef.current = null;
    };
  }, [nodeId, os]); // a host OS switch reconnects so the new shell greets (R19-11)

  const send = useCallback((cmd: string) => {
    channelRef.current?.send({ type: 'input', data: cmd });
  }, []);

  const complete = useCallback((
    line: string,
    cursor: number,
    trigger: 'tab' | 'question' | 'double_tab',
  ) => new Promise<ConsoleCompletion>((resolve, reject) => {
    if (!channelRef.current) {
      reject(new Error('console is not connected'));
      return;
    }
    const request_id = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    const timer = setTimeout(() => {
      pending.current.delete(request_id);
      reject(new Error('completion timed out'));
    }, 3000);
    pending.current.set(request_id, { resolve, reject, timer });
    channelRef.current.send({ type: 'complete', request_id, line, cursor, trigger });
  }), []);

  const openPty = useCallback((cols: number, rows: number) => {
    setPtyState((current) => {
      if (current !== 'available') return current;
      channelRef.current?.send({ type: 'pty_open', cols, rows });
      return 'opening';
    });
  }, []);

  const sendPtyInput = useCallback((data: string) => {
    channelRef.current?.send({ type: 'input', data });
  }, []);

  const resizePty = useCallback((cols: number, rows: number) => {
    channelRef.current?.send({ type: 'resize', cols, rows });
  }, []);

  return { getPrompt, subscribe, state, send, complete, ptyState, openPty, sendPtyInput, resizePty };
}

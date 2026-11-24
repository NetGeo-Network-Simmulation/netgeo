/**
 * Per-node console hook. Opens /ws/console/{nodeId} and forwards everything the
 * device prints to `subscribe` listeners (the xterm view owns scrollback), and
 * exposes `send` / PTY input.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { consoleChannel } from '@/api/ws';
import type { ConnState } from '@/api/ws';
import type { ConsoleEvent } from '@/api/types';

/** 'stream' = raw PTY bytes (ANSI intact), 'text' = line-mode text, 'prompt' = prompt changed. */
export type ConsoleChunkKind = 'stream' | 'text' | 'prompt';
export type ConsoleListener = (chunk: string, kind: ConsoleChunkKind) => void;

export interface ConsoleSession {
  /** Prompt is also readable synchronously via `getPrompt` inside a listener. */
  getPrompt: () => string;
  subscribe: (fn: ConsoleListener) => () => void;
  state: ConnState;
  send: (cmd: string) => void;
  ptyState: 'command' | 'available' | 'opening' | 'open';
  openPty: (cols: number, rows: number) => void;
  sendPtyInput: (data: string) => void;
  resizePty: (cols: number, rows: number) => void;
}

/** Nodes whose banner this console session already printed: re-selecting a node remounts the hook but the xterm history survives (RC12 UI-09). */
const greetedNodes = new Set<string>();

export function useConsoleChannel(nodeId: string | null): ConsoleSession {
  const listeners = useRef(new Set<ConsoleListener>());
  const [state, setState] = useState<ConnState>('connecting');
  const [ptyState, setPtyState] = useState<ConsoleSession['ptyState']>('command');
  const channelRef = useRef<ReturnType<typeof consoleChannel> | null>(null);
  const promptRef = useRef('');
  const getPrompt = useCallback(() => promptRef.current, []);
  const subscribe = useCallback((fn: ConsoleListener) => {
    listeners.current.add(fn);
    return () => void listeners.current.delete(fn);
  }, []);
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
      if (ev.type === 'output') {
        if (ev.prompt) promptRef.current = ev.prompt; // before emit: view redraws with the new prompt
        if (ev.text != null) emit(ev.text, 'stream');
        else emit(ev.data ?? '', 'text');
      } else if (ev.type === 'banner' || ev.type === 'error') {
        // Backend greets with a `banner` (carrying the device prompt) and
        // reports failures via `error`; both are plain text to display.
        if (ev.type === 'banner' && ev.prompt) promptRef.current = ev.prompt;
        // every auto-reconnect is greeted again: print the banner once per console (R14)
        if (ev.type === 'error' || !greetedNodes.has(nodeId)) emit(ev.text, 'text');
        if (ev.type === 'banner') greetedNodes.add(nodeId);
        if (ev.type === 'banner') setPtyState(ev.pty ? 'available' : 'command');
      } else if (ev.type === 'prompt') {
        setPrompt(ev.prompt);
      } else if (ev.type === 'closed') {
        emit(`\n[session closed${ev.reason ? `: ${ev.reason}` : ''}]`, 'text');
      } else if (ev.type === 'pty_open') {
        setPtyState('open');
      } else if (ev.type === 'pty_error') {
        emit(`\n[PTY unavailable: ${ev.reason}; using command mode]`, 'text');
        setPtyState('command');
      } else if (ev.type === 'pty_closed') {
        emit(`\n[PTY closed${ev.reason ? `: ${ev.reason}` : ''}; using command mode]`, 'text');
        setPtyState('command');
      }
    });
    const offState = channel.onState(setState);
    channel.connect();

    return () => {
      offMsg();
      offState();
      if (ptyStateRef.current === 'opening' || ptyStateRef.current === 'open') {
        channel.send({ type: 'pty_close' });
      }
      channel.close();
      channelRef.current = null;
    };
  }, [nodeId]);

  const send = useCallback((cmd: string) => {
    channelRef.current?.send({ type: 'input', data: cmd });
  }, []);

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

  return { getPrompt, subscribe, state, send, ptyState, openPty, sendPtyInput, resizePty };
}

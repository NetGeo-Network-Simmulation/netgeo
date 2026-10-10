/**
 * Per-node console hook. Opens /ws/console/{nodeId}, accumulates output lines
 * (capped to keep memory bounded), and exposes a `send` for keystrokes.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { consoleChannel } from '@/api/ws';
import type { ConnState } from '@/api/ws';
import type { ConsoleEvent } from '@/api/types';

const MAX_LINES = 2_000; // ring buffer cap — keeps long sessions light

export function plainPtyText(text: string): string {
  return text
    .replace(/\x1b(?:\[[0-?]*[ -\/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))/g, '')
    .replace(/\r\n/g, '\n')
    .replace(/\r/g, '\n');
}

export interface ConsoleSession {
  lines: string[];
  prompt: string;
  state: ConnState;
  send: (cmd: string) => void;
  ptyState: 'command' | 'available' | 'opening' | 'open';
  openPty: (cols: number, rows: number) => void;
  sendPtyInput: (data: string) => void;
  resizePty: (cols: number, rows: number) => void;
}

export function useConsoleChannel(nodeId: string | null): ConsoleSession {
  const [lines, setLines] = useState<string[]>([]);
  const [prompt, setPrompt] = useState<string>('');
  const [state, setState] = useState<ConnState>('connecting');
  const [ptyState, setPtyState] = useState<ConsoleSession['ptyState']>('command');
  const channelRef = useRef<ReturnType<typeof consoleChannel> | null>(null);
  const promptRef = useRef('');
  const ptyStateRef = useRef<ConsoleSession['ptyState']>('command');
  promptRef.current = prompt;
  ptyStateRef.current = ptyState;

  useEffect(() => {
    if (!nodeId) return;
    setLines([]);
    setPtyState('command');
    const channel = consoleChannel(nodeId);
    channelRef.current = channel;

    const append = (chunk: string) =>
      setLines((prev) => {
        const next = prev.concat(chunk.split('\n'));
        return next.length > MAX_LINES ? next.slice(next.length - MAX_LINES) : next;
      });

    const offMsg = channel.onMessage((ev: ConsoleEvent) => {
      if (ev.type === 'output') {
        append(ev.text != null ? plainPtyText(ev.text) : ev.data ?? '');
        if (ev.prompt) setPrompt(ev.prompt);
      } else if (ev.type === 'banner' || ev.type === 'error') {
        // Backend greets with a `banner` (carrying the device prompt) and
        // reports failures via `error`; both are plain text to display.
        append(ev.text);
        if (ev.type === 'banner') {
          if (ev.prompt) setPrompt(ev.prompt);
          setPtyState(ev.pty ? 'available' : 'command');
        }
      } else if (ev.type === 'prompt') {
        setPrompt(ev.prompt);
      } else if (ev.type === 'closed') {
        append(`\n[session closed${ev.reason ? `: ${ev.reason}` : ''}]`);
      } else if (ev.type === 'pty_open') {
        setPtyState('open');
      } else if (ev.type === 'pty_error') {
        append(`\n[PTY unavailable: ${ev.reason}; using command mode]`);
        setPtyState('command');
      } else if (ev.type === 'pty_closed') {
        append(`\n[PTY closed${ev.reason ? `: ${ev.reason}` : ''}; using command mode]`);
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
    // Local echo, terminal-style: show the prompt + typed command immediately.
    setLines((prev) => {
      const next = prev.concat(`${promptRef.current} ${cmd}`.trimStart());
      return next.length > MAX_LINES ? next.slice(next.length - MAX_LINES) : next;
    });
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

  return { lines, prompt, state, send, ptyState, openPty, sendPtyInput, resizePty };
}

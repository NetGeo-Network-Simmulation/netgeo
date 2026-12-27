/**
 * ConsolePanel — interactive device terminal bound to /ws/console/{node_id},
 * rendered with xterm.js (real cursor, ANSI, scrollback, copy/paste, resize).
 * Command mode keeps the Cisco-style feel through a small line editor
 * (lib/consoleLine.ts): dynamic server-authoritative prompt, cursor editing,
 * history (↑/↓), backend Tab/`?` completion, Ctrl+C and Ctrl+L. PTY mode
 * forwards raw keys to the device. Inline config diff/export (NG-CFG-01/03)
 * sit in the header.
 * The same view backs the drawer tab and the pop-out window (`/console/<id>`).
 */
import { useEffect, useRef, useState } from 'react';
import { Download, ExternalLink, GitCompareArrows, TerminalSquare, X } from 'lucide-react';
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import '@xterm/xterm/css/xterm.css';
import { useConsoleChannel } from '@/hooks/useConsoleChannel';
import { useTopologyStore } from '@/store/topologyStore';
import { useUiStore } from '@/store/uiStore';
import { configsApi, type ConfigDiff } from '@/api/client';
import { cn } from '@/lib/cn';
import { Select } from '@/components/ui/Select';
import { emulUnavailable } from '@/lib/emulNos';
import { useVm } from '@/hooks/useVm';
import { applyCompletion, editLine, NEW_LINE, PasteQueue, promptText, redraw, type LineState } from '@/lib/consoleLine';
import { popOutConsole } from '@/lib/consolePopout';
import { applyTheme } from '@/theme/tokens';

// Vendors the backend can render/diff to (mirrors configgen._TEMPLATE_MAP; the
// server is authoritative and 422s on anything it lacks a template for).
// "native" → each node's own NOS. ponytail: static list, resync if templates change.
const VENDORS = ['native', 'ios', 'junos', 'eos', 'routeros', 'vyos', 'frr', 'forgeos', 'sros', 'srl', 'vrp'];
const VENDOR_OPTIONS = VENDORS.map((v) => ({ value: v, label: v }));

const cssVar = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

/** xterm theme from the app's CSS tokens (re-read on every theme switch). */
function terminalTheme() {
  const rgb = (v: string) => `rgb(${cssVar(v)})`;
  return {
    // Panel ground, not the recess well: in the light theme the well is dark brown and the ink text vanished on it.
    background: document.documentElement.classList.contains('dark') ? rgb('--ng-recess-rgb') : cssVar('--ng-panel'),
    foreground: rgb('--ng-fg-rgb'),
    cursor: rgb('--ng-accent-rgb'),
    selectionBackground: `rgb(${cssVar('--ng-accent-rgb')} / 0.35)`,
    green: cssVar('--ng-success'),
    red: cssVar('--ng-danger'),
    yellow: cssVar('--ng-warning'),
    cyan: cssVar('--ng-info'),
  };
}

/** Drawer tab: the console of the node selected on the canvas. */
export function ConsolePanel() {
  const nodeId = useTopologyStore((s) => s.selectedNodeId);
  // Closing the Inspector clears the canvas selection. Keep this terminal
  // bound to its last device so that action never disposes xterm or its scrollback.
  const [consoleNodeId, setConsoleNodeId] = useState(nodeId);
  useEffect(() => {
    if (nodeId) setConsoleNodeId(nodeId);
  }, [nodeId]);
  const node = useTopologyStore((s) => (consoleNodeId ? s.nodes.get(consoleNodeId) : null));
  const gone = useTopologyStore((s) => Boolean(consoleNodeId) && s.nodes.size > 0 && !s.nodes.has(consoleNodeId!));
  if (!consoleNodeId || gone) {
    return (
      <div className="grid h-full place-items-center text-center text-fg/40">
        <div className="space-y-2">
          <TerminalSquare className="mx-auto h-8 w-8" />
          <p className="text-sm">{gone ? 'This device was deleted' : 'No device console open'}</p>
          <p className="text-xs">Select a device to open its console here.</p>
        </div>
      </div>
    );
  }
  if (node && node.mode === 'emul' && node.vm) return <VmConsole nodeId={consoleNodeId} name={node.name} />;
  const unavailable = node?.mode === 'emul' ? emulUnavailable(node.nos, 'console') : null;
  return <ConsoleView nodeId={consoleNodeId} name={node?.name ?? consoleNodeId} unavailable={unavailable} />;
}

/** A VM's serial console: the terminal while it runs, a start button otherwise. */
function VmConsole({ nodeId, name }: { nodeId: string; name: string }) {
  const { status, act, busy, error } = useVm(nodeId);
  if (status?.state === 'running') return <ConsoleView key={`${nodeId}:${status.boot}`} nodeId={nodeId} name={name} />;
  return (
    <div className="grid h-full place-items-center text-center text-fg/60">
      <div className="max-w-md space-y-2 px-4">
        <TerminalSquare className="mx-auto h-8 w-8 text-fg/40" />
        <p className="text-sm">{status?.state === 'failed' ? `${name} has stopped` : `${name} is switched off`}</p>
        {(error ?? status?.error) && <p role="alert" className="text-xs text-danger">{error ?? status?.error}</p>}
        <button
          type="button"
          disabled={busy || !status}
          onClick={() => act('start')}
          className="rounded-md bg-accent px-3 py-2 text-sm font-medium text-accent-fg transition-colors hover:bg-accent-soft disabled:opacity-45"
        >
          {busy ? 'Starting…' : 'Start virtual machine'}
        </button>
      </div>
    </div>
  );
}

/** Per-node output history so a remount (dock/float) does not blank the session. */
const HISTORY = new Map<string, string>();
const HISTORY_MAX = 200_000;

export function ConsoleView({
  nodeId,
  name,
  unavailable = null,
  popout = false,
}: {
  nodeId: string;
  name: string;
  unavailable?: string | null;
  popout?: boolean;
}) {
  const theme = useUiStore((s) => s.theme);
  const hostOs = useTopologyStore((s) => s.nodes.get(nodeId)?.os);
  const { getPrompt, subscribe, state, send, complete, ptyState, openPty, sendPtyInput, resizePty } = useConsoleChannel(nodeId, hostOs);
  const [vendor, setVendor] = useState('native');
  const [diff, setDiff] = useState<ConfigDiff | null>(null);
  const [busy, setBusy] = useState<null | 'diff' | 'export'>(null);
  const [err, setErr] = useState<string | null>(null);
  const hostRef = useRef<HTMLDivElement>(null);
  const termRef = useRef<Terminal | null>(null);
  const lineRef = useRef<LineState>(NEW_LINE);
  const paste = useRef(new PasteQueue()); // outlives the xterm mount (diff view toggles)
  // Latest PTY plumbing for the long-lived xterm callbacks below.
  const live = useRef({ ptyState, sendPtyInput, resizePty, send, getPrompt, complete });
  live.current = { ptyState, sendPtyInput, resizePty, send, getPrompt, complete };

  // A new device is a new session — drop history/diff/errors.
  useEffect(() => {
    lineRef.current = NEW_LINE;
    paste.current.clear();
    setDiff(null);
    setErr(null);
  }, [nodeId]);

  // No answer will come for lines sent to a dropped session.
  useEffect(() => {
    if (state !== 'open') paste.current.clear();
  }, [state]);

  // One xterm per (node, diff-closed) mount; the diff view replaces the host div.
  useEffect(() => {
    const host = hostRef.current;
    if (!host || diff) return;
    const term = new Terminal({
      fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, "DejaVu Sans Mono", monospace',
      fontSize: 13,
      cursorBlink: true,
      scrollback: 5000,
      theme: terminalTheme(),
    });
    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(host);
    termRef.current = term;
    const refit = () => {
      try { fit.fit(); } catch { /* host hidden (0 size) — next resize refits */ }
    };
    refit();
    term.focus();
    // Dock<->float (and tab/diff switches) remount xterm: replay what this node's session showed.
    const put = (t: string) => {
      HISTORY.set(nodeId, ((HISTORY.get(nodeId) ?? '') + t).slice(-HISTORY_MAX));
      term.write(t);
    };
    const past = HISTORY.get(nodeId);
    if (past) term.write(past);
    // Ctrl+C copies when text is selected (else it is ^C to the device).
    term.attachCustomKeyEventHandler((e) => {
      if (e.type === 'keydown' && e.ctrlKey && e.key.toLowerCase() === 'c' && term.hasSelection()) {
        void navigator.clipboard?.writeText(term.getSelection());
        return false;
      }
      return true;
    });

    const prompt = () => promptText(live.current.getPrompt());
    const norm = (t: string) => t.replace(/(?<!\r)\n/g, '\r\n');
    let disposed = false;
    const off = subscribe((chunk, kind) => {
      if (kind === 'reset') { // banner changed (host OS switched): drop the old shell's scrollback
        HISTORY.delete(nodeId);
        term.reset();
        lineRef.current = NEW_LINE;
        paste.current.clear();
        return;
      }
      if (kind === 'stream') return void put(chunk);
      if (live.current.ptyState === 'open') return void (kind === 'text' && put(norm(chunk)));
      if (kind === 'text') {
        const t = norm(chunk);
        put(`\r\x1b[K${t}${t.endsWith('\n') || !t ? '' : '\r\n'}`);
      }
      put(redraw(prompt(), lineRef.current.cmd, lineRef.current.cursor));
      if (kind === 'text') {
        paste.current.answered();
        pump();
      }
    });

    const pump = () => {
      for (let item = paste.current.next(); item; item = paste.current.next()) {
        const l = live.current;
        const { cmd, cursor } = lineRef.current;
        const line = cmd.slice(0, cursor) + item.text + cmd.slice(cursor);
        const at = cursor + item.text.length;
        lineRef.current = { ...lineRef.current, cmd: line, cursor: at, idx: -1, draft: '' };
        put(redraw(l.getPrompt(), line, at));
        if (item.last) return;
        if (line.trim().endsWith('?')) { // a help key inside a block must not run or stall the rest
          lineRef.current = { ...lineRef.current, cmd: '', cursor: 0 };
          put('\r\n% pasted line ending in "?" was not run\r\n');
          continue;
        }
        const r = editLine(lineRef.current, '\r', l.getPrompt());
        lineRef.current = r.s;
        put(r.out);
        if (r.run) {
          paste.current.sent();
          l.send(r.run);
        }
      }
    };
    paste.current.answered(); // an answer may have arrived while no view was mounted

    const keys = term.onData((data) => {
      const l = live.current;
      if (l.ptyState === 'open') return l.sendPtyInput(data);
      if (data === '\x03') paste.current.clear();
      else if (paste.current.active && data.startsWith('\x1b')) return; // arrows/history wait for the answer
      else if (paste.current.active || PasteQueue.isBlock(data)) {
        paste.current.add(data);
        return pump();
      }
      const r = editLine(lineRef.current, data, l.getPrompt());
      lineRef.current = r.s;
      if (r.clear) {
        term.clear();
        HISTORY.delete(nodeId);
        put(redraw(l.getPrompt(), r.s.cmd, r.s.cursor));
        return;
      }
      if (r.complete) {
        const asked = r.s.cmd;
        const askedAt = r.s.cursor;
        void l.complete(asked, askedAt, r.complete).then((answer) => {
          if (disposed || lineRef.current.cmd !== asked || lineRef.current.cursor !== askedAt) return;
          lineRef.current = applyCompletion(lineRef.current, answer);
          const listing = answer.help_text.trimEnd() || (answer.items.length > 1 ? answer.items.join('\n') : '');
          if (listing) put(`\r\n${norm(listing)}\r\n`);
          put(redraw(answer.prompt ?? l.getPrompt(), lineRef.current.cmd, lineRef.current.cursor));
        }).catch(() => {
          if (!disposed) put(redraw(l.getPrompt(), lineRef.current.cmd, lineRef.current.cursor));
        });
        return;
      }
      put(r.out);
      if (r.run) {
        paste.current.sent(); // keys typed before the answer queue behind it, so output stays in order
        l.send(r.run);
      } else if (r.out === '\r\n' || r.interrupt) put(prompt()); // empty Enter / Ctrl+C
    });
    pump();
    const resized = term.onResize(({ cols, rows }) => live.current.ptyState === 'open' && live.current.resizePty(cols, rows));
    const ro = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(refit);
    ro?.observe(host);

    return () => {
      disposed = true;
      ro?.disconnect();
      off();
      keys.dispose();
      resized.dispose();
      term.dispose();
      termRef.current = null;
    };
  }, [nodeId, diff, subscribe]);

  // Theme: tokens must be applied before they are read (child effects run first).
  useEffect(() => {
    applyTheme(theme);
    if (termRef.current) termRef.current.options.theme = terminalTheme();
  }, [theme, diff]);

  // Server offers a PTY → take it, sized to the visible terminal.
  useEffect(() => {
    const term = termRef.current;
    if (ptyState === 'available' && state === 'open' && term) openPty(term.cols, term.rows);
  }, [openPty, ptyState, state]);

  // Leaving PTY mode (or entering command mode) → show a fresh prompt.
  const wasPty = useRef(false);
  useEffect(() => {
    if (ptyState === 'command' && wasPty.current && termRef.current) {
      { const t = redraw(getPrompt(), lineRef.current.cmd, lineRef.current.cursor); HISTORY.set(nodeId, ((HISTORY.get(nodeId) ?? '') + t).slice(-HISTORY_MAX)); termRef.current.write(t); }
    }
    wasPty.current = ptyState === 'opening' || ptyState === 'open';
  }, [ptyState, getPrompt]);

  const showDiff = async () => {
    setBusy('diff');
    setErr(null);
    try {
      setDiff(await configsApi.diff(nodeId, vendor === 'native' ? undefined : vendor));
    } catch (e) {
      setErr((e as { message?: string })?.message ?? 'Diff failed');
    } finally {
      setBusy(null);
    }
  };

  const doExport = async () => {
    setBusy('export');
    setErr(null);
    try {
      await configsApi.downloadNodeConfig(nodeId, vendor === 'native' ? undefined : vendor);
    } catch (e) {
      setErr((e as { message?: string })?.message ?? 'Export failed');
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="flex h-full flex-col bg-panel font-mono text-[12.5px]">
      <div className="flex items-center gap-2 border-b border-fg/10 px-3 py-1 text-[11px] text-fg/50">
        <span className="text-fg/70">{name}</span>
        <span className="rounded border border-fg/10 px-1.5 py-0.5 text-[10px] text-fg/50">
          {ptyState === 'open' ? 'PTY' : ptyState === 'opening' ? 'PTY…' : 'command'}
        </span>
        <span className={state === 'open' ? 'text-success' : 'text-warning'}>● {state}</span>

        <div className="ml-auto flex items-center gap-1.5">
          <label htmlFor="cfg-vendor" className="sr-only">
            Target vendor for diff/export
          </label>
          <Select
            id="cfg-vendor"
            aria-label="Target vendor for diff/export"
            value={vendor}
            onChange={setVendor}
            options={VENDOR_OPTIONS}
            className="w-24"
          />
          <button
            type="button"
            onClick={showDiff}
            disabled={busy !== null}
            aria-label="Show config diff for this device"
            className="flex h-7 items-center gap-1 rounded px-1.5 text-[11px] text-fg/70 hover:bg-fg/10 disabled:opacity-40"
          >
            <GitCompareArrows className="h-3.5 w-3.5" /> Diff
          </button>
          <button
            type="button"
            onClick={doExport}
            disabled={busy !== null}
            aria-label="Export this device config"
            className="flex h-7 items-center gap-1 rounded px-1.5 text-[11px] text-fg/70 hover:bg-fg/10 disabled:opacity-40"
          >
            <Download className="h-3.5 w-3.5" /> Export
          </button>
          {!popout && (
            <button
              type="button"
              onClick={() => popOutConsole(nodeId, name)}
              aria-label="Open this console in its own window"
              title="Pop out"
              className="grid h-7 w-7 place-items-center rounded text-fg/70 hover:bg-fg/10"
            >
              <ExternalLink className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      {err && (
        <div role="alert" className="border-b border-danger/30 bg-danger/10 px-3 py-1 text-[11px] text-danger">
          {err}
        </div>
      )}

      {diff ? (
        <DiffView diff={diff} onClose={() => setDiff(null)} />
      ) : unavailable ? (
        <p role="status" className="px-3 py-2 text-warning">{unavailable}</p>
      ) : (
        <div ref={hostRef} aria-label="Device terminal" className="min-h-0 flex-1 overflow-hidden px-2 py-1" />
      )}
    </div>
  );
}

/** Colored unified-diff view. The leading +/- char carries meaning too, so the
 *  diff stays legible without color (WCAG color-not-only). */
function DiffView({ diff, onClose }: { diff: ConfigDiff; onClose: () => void }) {
  const status = !diff.had_stored
    ? 'no stored config — all lines are new'
    : diff.changed
      ? 'changes pending'
      : 'no changes';
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center gap-2 border-b border-fg/10 px-3 py-1 text-[11px] text-fg/60">
        <span className="text-fg/70">diff, {diff.vendor}</span>
        <span className="text-fg/40">{status}</span>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close diff and return to console"
          className="ml-auto grid h-6 w-6 place-items-center rounded text-fg/60 hover:bg-fg/10"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>
      <div className="ng-scroll flex-1 overflow-auto bg-recess/40 px-3 py-2 leading-relaxed">
        {!diff.diff ? (
          <p className="text-fg/40">
            {diff.had_stored
              ? 'Stored config already matches the regenerated config.'
              : 'No stored config to compare against yet — generate one from the Config viewer first.'}
          </p>
        ) : (
          diff.diff.split('\n').map((line, i) => (
            <div key={i} className={cn('whitespace-pre-wrap break-words', diffLineClass(line))}>
              {line || ' '}
            </div>
          ))
        )}
      </div>
    </div>
  );
}

function diffLineClass(line: string): string {
  if (line.startsWith('+++') || line.startsWith('---')) return 'text-fg/50'; // file headers
  if (line.startsWith('@@')) return 'text-info'; // hunk header
  if (line.startsWith('+')) return 'bg-success/10 text-success';
  if (line.startsWith('-')) return 'bg-danger/10 text-danger';
  return 'text-fg/70';
}

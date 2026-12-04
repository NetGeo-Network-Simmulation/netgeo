/**
 * Cursor-aware line editor for command-mode consoles. xterm hands us raw
 * keystrokes; Tab and `?` ask the backend's dialect command tree, while local
 * keys own cursor movement, editing and per-node history. PTY mode bypasses it.
 */
import type { ConsoleCompletion } from '@/hooks/useConsoleChannel';

export interface LineState {
  cmd: string;
  cursor: number;
  history: string[];
  idx: number; // -1 = composing a fresh line
  draft: string; // line to restore when moving down past the newest history item
}

export interface LineResult {
  s: LineState;
  out: string;
  run?: string;
  interrupt?: boolean;
  clear?: boolean;
  complete?: 'tab' | 'question';
}

export const NEW_LINE: LineState = { cmd: '', cursor: 0, history: [], idx: -1, draft: '' };

export const promptText = (prompt: string) => (prompt.endsWith(' ') ? prompt : `${prompt} `);

/** Redraw the line and leave the terminal cursor at the editor cursor. */
export const redraw = (prompt: string, cmd: string, cursor = cmd.length) => {
  const at = Math.max(0, Math.min(cursor, cmd.length));
  const move = cmd.length - at;
  return `\r\x1b[K${promptText(prompt)}${cmd}${move ? `\x1b[${move}D` : ''}`;
};

/** Apply the server's token-span replacement to the current editor state. */
export function applyCompletion(s: LineState, answer: ConsoleCompletion): LineState {
  const start = Math.max(0, Math.min(answer.replace_start, s.cmd.length));
  const end = Math.max(start, Math.min(answer.replace_end, s.cmd.length));
  const cmd = s.cmd.slice(0, start) + answer.insert_text + s.cmd.slice(end);
  return { ...s, cmd, cursor: start + answer.insert_text.length, idx: -1 };
}

export function editLine(s: LineState, data: string, prompt: string): LineResult {
  const set = (cmd: string, cursor = cmd.length, idx = -1, draft = s.draft): LineResult => ({
    s: { ...s, cmd, cursor, idx, draft },
    out: redraw(prompt, cmd, cursor),
  });
  const submit = (raw: string): LineResult => {
    const command = raw.trim();
    if (command.endsWith('?')) return { s, out: '', complete: 'question' }; // a help key never runs the line
    const history = command && s.history[s.history.length - 1] !== command ? [...s.history, command] : s.history;
    return {
      s: { cmd: '', cursor: 0, history, idx: -1, draft: '' },
      out: '\r\n',
      run: command || undefined,
    };
  };

  switch (data) {
    case '\r':
      return submit(s.cmd);
    case '\x7f':
      if (!s.cursor) return { s, out: '' };
      return set(s.cmd.slice(0, s.cursor - 1) + s.cmd.slice(s.cursor), s.cursor - 1);
    case '\x1b[3~':
      if (s.cursor >= s.cmd.length) return { s, out: '' };
      return set(s.cmd.slice(0, s.cursor) + s.cmd.slice(s.cursor + 1), s.cursor);
    case '\x1b[D':
      return s.cursor ? set(s.cmd, s.cursor - 1) : { s, out: '' };
    case '\x1b[C':
      return s.cursor < s.cmd.length ? set(s.cmd, s.cursor + 1) : { s, out: '' };
    case '\x01':
    case '\x1b[H':
    case '\x1b[1~':
      return set(s.cmd, 0);
    case '\x05':
    case '\x1b[F':
    case '\x1b[4~':
      return set(s.cmd, s.cmd.length);
    case '\x15':
      return s.cursor ? set(s.cmd.slice(s.cursor), 0) : { s, out: '' };
    case '\x17': {
      let start = s.cursor;
      while (start && /\s/.test(s.cmd[start - 1] ?? '')) start -= 1;
      while (start && !/\s/.test(s.cmd[start - 1] ?? '')) start -= 1;
      return start === s.cursor ? { s, out: '' } : set(s.cmd.slice(0, start) + s.cmd.slice(s.cursor), start);
    }
    case '\x03':
      return { s: { ...s, cmd: '', cursor: 0, idx: -1, draft: '' }, out: '^C\r\n', interrupt: true };
    case '\x0c':
      return { s, out: '', clear: true };
    case '\x1b[A': {
      if (!s.history.length) return { s, out: '' };
      const draft = s.idx < 0 ? s.cmd : s.draft;
      const idx = s.idx < 0 ? s.history.length - 1 : Math.max(0, s.idx - 1);
      return set(s.history[idx] ?? '', (s.history[idx] ?? '').length, idx, draft);
    }
    case '\x1b[B': {
      if (s.idx < 0) return { s, out: '' };
      const idx = s.idx + 1;
      return idx >= s.history.length
        ? set(s.draft, s.draft.length, -1, '')
        : set(s.history[idx] ?? '', (s.history[idx] ?? '').length, idx, s.draft);
    }
    case '\t':
      return { s, out: '', complete: 'tab' };
    case '?':
      return { s, out: '', complete: 'question' };
  }
  if (data.startsWith('\x1b')) return { s, out: '' };
  let text = data.replace(/[\x00-\x1f\x7f]/g, '');
  // A typed/pasted chunk ending in `?` (e.g. "/ip address add ?") is the help key, not literal text.
  const ask = text.length > 1 && text.endsWith('?');
  if (ask) text = text.slice(0, -1);
  if (!text) return { s, out: '' };
  const r = set(s.cmd.slice(0, s.cursor) + text + s.cmd.slice(s.cursor), s.cursor + text.length, -1, '');
  return ask ? { ...r, complete: 'question' } : r;
}

/**
 * A pasted block runs one line at a time, like a terminal on a serial line: the next line is
 * released when the device answered the previous one (N-12). Text after the last newline stays on the edit line.
 */
export class PasteQueue {
  private buf = '';
  private waiting = false;

  get active() {
    return this.waiting || this.buf !== '';
  }

  /** Text holding a line break is a paste; a lone Enter is a key. */
  static isBlock(data: string) {
    return data.length > 1 && !data.startsWith('\x1b') && /[\r\n]/.test(data);
  }

  add(data: string) {
    this.buf += data;
  }

  /** The device answered: the next line may run. */
  answered() {
    this.waiting = false;
  }

  clear() {
    this.buf = '';
    this.waiting = false;
  }

  /** Next full line, or the unfinished tail (`last`); undefined while waiting or empty. */
  next(): { text: string; last: boolean } | undefined {
    if (this.waiting || !this.buf) return undefined;
    const m = /\r\n|\r|\n/.exec(this.buf);
    const text = (m ? this.buf.slice(0, m.index) : this.buf).replace(/\t/g, ' ').replace(/[\x00-\x1f\x7f]/g, '');
    this.buf = m ? this.buf.slice(m.index + m[0].length) : '';
    return { text, last: !m };
  }

  sent() {
    this.waiting = true;
  }
}

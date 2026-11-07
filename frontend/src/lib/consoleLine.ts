/**
 * Line editor for command-mode consoles. xterm hands us raw keystrokes
 * (onData); this pure reducer turns them into echo output plus an optional
 * effect for the view. PTY mode bypasses it (keys go straight to the device).
 * shortcut: cursor is always at end of line (no mid-line ←/→ editing).
 */
export interface LineState {
  cmd: string;
  history: string[];
  idx: number; // -1 = composing a fresh line
}

export interface LineResult {
  s: LineState;
  out: string; // bytes to echo into the terminal
  run?: string; // command to send to the device
  interrupt?: boolean;
  clear?: boolean;
}

export const NEW_LINE: LineState = { cmd: '', history: [], idx: -1 };

/** Prompt + single trailing space (servers send it with or without one). */
export const promptText = (prompt: string) => (prompt.endsWith(' ') ? prompt : `${prompt} `);
export const redraw = (prompt: string, cmd: string) => `\r\x1b[K${promptText(prompt)}${cmd}`;

/** Longest common prefix — used for multi-match Tab completion. */
export function longestCommonPrefix(strs: string[]): string {
  let p = strs[0] ?? '';
  for (const s of strs) while (p && !s.startsWith(p)) p = p.slice(0, -1);
  return p;
}

export function editLine(s: LineState, data: string, prompt: string): LineResult {
  const set = (cmd: string, idx = s.idx): LineResult => ({ s: { ...s, cmd, idx }, out: redraw(prompt, cmd) });
  const submit = (raw: string): LineResult => {
    const c = raw.trim();
    const history = c && s.history[s.history.length - 1] !== c ? [...s.history, c] : s.history;
    return { s: { cmd: '', history, idx: -1 }, out: '\r\n', run: c || undefined };
  };

  switch (data) {
    case '\r':
      return submit(s.cmd);
    case '\x7f':
      return s.cmd ? set(s.cmd.slice(0, -1)) : { s, out: '' };
    case '\x03':
      return { s: { ...s, cmd: '', idx: -1 }, out: '^C\r\n', interrupt: true };
    case '\x0c':
      return { s, out: '', clear: true };
    case '\x1b[A': {
      if (!s.history.length) return { s, out: '' };
      const i = s.idx < 0 ? s.history.length - 1 : Math.max(0, s.idx - 1);
      return set(s.history[i] ?? '', i);
    }
    case '\x1b[B': {
      if (s.idx < 0) return { s, out: '' };
      const i = s.idx + 1;
      return i >= s.history.length ? set('', -1) : set(s.history[i] ?? '', i);
    }
    case '\t': {
      // History-prefix completion only: the server owns the CLI grammar (`?` asks it).
      const m = [...new Set(s.history.filter((h) => h.startsWith(s.cmd) && h !== s.cmd))];
      return m.length === 1 ? set(m[0] ?? '') : m.length > 1 ? set(longestCommonPrefix(m)) : { s, out: '' };
    }
    case '?':
      // Cisco reflex: a bare `?` asks the device for help immediately.
      if (s.cmd === '') return { s, out: '?\r\n', run: '?' };
  }
  if (data.startsWith('\x1b')) return { s, out: '' }; // unhandled escape sequence (arrows, Fn…)
  const text = data.replace(/[\x00-\x1f\x7f]/g, ''); // typed char or paste: drop control bytes
  return text ? { s: { ...s, cmd: s.cmd + text, idx: -1 }, out: text } : { s, out: '' };
}

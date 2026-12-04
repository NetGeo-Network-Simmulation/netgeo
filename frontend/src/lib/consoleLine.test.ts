import { describe, expect, it } from 'vitest';
import { applyCompletion, editLine, NEW_LINE, PasteQueue, redraw, type LineState } from './consoleLine';

const P = '[admin@R1] >';
const type = (s: LineState, ...keys: string[]) => keys.reduce((st, k) => editLine(st, k, P).s, s);

describe('console line editor', () => {
  it('edits at the cursor and submits trimmed commands with per-session history', () => {
    let s = type(NEW_LINE, 's', 'h', 'x', '\x1b[D', 'o', '\r');
    expect(s.history).toEqual(['shox']);
    s = type(s, 's', 'h', 'o', '\r');
    expect(s.history).toEqual(['shox', 'sho']);
    expect(editLine(NEW_LINE, '\r', P).run).toBeUndefined();
  });

  it('supports arrows, Home/End, Backspace/Delete and redraw at the exact cursor', () => {
    let s = type(NEW_LINE, 'show ver', '\x1b[D', '\x1b[D', '\x1b[D');
    expect(s.cursor).toBe(5);
    s = type(s, '\x7f');
    expect(s).toMatchObject({ cmd: 'showver', cursor: 4 });
    s = type(s, '\x1b[3~');
    expect(s).toMatchObject({ cmd: 'shower', cursor: 4 });
    s = type(s, '\x1b[H', 'x');
    expect(s).toMatchObject({ cmd: 'xshower', cursor: 1 });
    expect(editLine(s, '\x05', P).out).toMatch(/xshower$/);
    expect(redraw(P, s.cmd, s.cursor)).toBe('\r\x1b[K[admin@R1] > xshower\x1b[6D');
  });

  it('implements Ctrl-A/E/U/W and keeps Ctrl-C/Ctrl-L view effects', () => {
    const s: LineState = { ...NEW_LINE, cmd: 'show ip route now', cursor: 13 };
    expect(type(s, '\x01').cursor).toBe(0);
    expect(type(s, '\x05').cursor).toBe(s.cmd.length);
    expect(type(s, '\x15')).toMatchObject({ cmd: ' now', cursor: 0 });
    expect(type(s, '\x17')).toMatchObject({ cmd: 'show ip  now', cursor: 8 });
    expect(editLine(s, '\x03', P)).toMatchObject({ interrupt: true, s: { cmd: '' } });
    expect(editLine(s, '\x0c', P).clear).toBe(true);
  });

  it('preserves the draft while walking history', () => {
    const s: LineState = { cmd: 'draft', cursor: 5, history: ['a', 'b'], idx: -1, draft: '' };
    const up = editLine(s, '\x1b[A', P);
    expect(up.s).toMatchObject({ cmd: 'b', idx: 1, draft: 'draft' });
    const top = editLine(up.s, '\x1b[A', P);
    expect(top.s.cmd).toBe('a');
    expect(type(top.s, '\x1b[B', '\x1b[B')).toMatchObject({ cmd: 'draft', idx: -1 });
  });

  it('requests backend Tab/? completion instead of using history', () => {
    const s = { ...NEW_LINE, cmd: 'sh', cursor: 2, history: ['show version'] };
    expect(editLine(s, '\t', P)).toMatchObject({ s: { cmd: 'sh' }, complete: 'tab', out: '' });
    expect(editLine(s, '?', P)).toMatchObject({ s: { cmd: 'sh' }, complete: 'question', out: '' });
  });

  it('applies the server token span and leaves the cursor after the insertion', () => {
    const s: LineState = { ...NEW_LINE, cmd: 'show  brief', cursor: 5 };
    const out = applyCompletion(s, {
      request_id: '1',
      replace_start: 5,
      replace_end: 6,
      insert_text: 'ip interface ',
      items: ['ip interface'],
      help_text: '',
    });
    expect(out).toMatchObject({ cmd: 'show ip interface brief', cursor: 18 });
  });

  it('pastes printable text at the cursor and drops controls/unknown escapes', () => {
    expect(type(NEW_LINE, 'show', '\x1b[D', 'x\x07 ver').cmd).toBe('shox verw');
    expect(editLine(NEW_LINE, '\x1b[Z', P).s.cmd).toBe('');
  });
});

describe('help key inside a chunk', () => {
  it('treats a trailing ? in a typed chunk as the help key', () => {
    const r = editLine(NEW_LINE, '/ip address add ?', 'r>');
    expect(r.complete).toBe('question');
    expect(r.s.cmd).toBe('/ip address add ');
  });
  it('never submits a line that ends in ? (help key, not Enter)', () => {
    const r = editLine({ ...NEW_LINE, cmd: 'ip nat ?', cursor: 8 }, '\r', 'r>');
    expect(r.run).toBeUndefined();
    expect(r.complete).toBe('question');
  });
});

describe('pasted block (N-12)', () => {
  it('releases one line per device answer and keeps the unfinished tail', () => {
    const q = new PasteQueue();
    expect(PasteQueue.isBlock('\r')).toBe(false);
    expect(PasteQueue.isBlock('show ver')).toBe(false);
    expect(PasteQueue.isBlock('a\rb')).toBe(true);
    q.add('conf t\r\n\thostname R1\rin');
    expect(q.next()).toEqual({ text: 'conf t', last: false });
    q.sent();
    expect(q.next()).toBeUndefined();
    q.answered();
    expect(q.next()).toEqual({ text: ' hostname R1', last: false });
    expect(q.next()).toEqual({ text: 'in', last: true });
    expect(q.active).toBe(false);
  });

  it('drops everything on interrupt', () => {
    const q = new PasteQueue();
    q.add('a\rb\r');
    q.next();
    q.sent();
    q.clear();
    expect(q.active).toBe(false);
    expect(q.next()).toBeUndefined();
  });
});

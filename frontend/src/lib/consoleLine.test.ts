import { describe, expect, it } from 'vitest';
import { editLine, NEW_LINE, type LineState } from './consoleLine';

const P = '[admin@R1] >';
const type = (s: LineState, ...keys: string[]) => keys.reduce((st, k) => editLine(st, k, P).s, s);

describe('console line editor', () => {
  it('types, backspaces and submits trimmed commands, skipping duplicate history', () => {
    let s = type(NEW_LINE, 's', 'h', 'x', '\x7f', 'o');
    expect(s.cmd).toBe('sho');
    const r = editLine(s, '\r', P);
    expect(r.run).toBe('sho');
    expect(r.out).toBe('\r\n');
    s = type(r.s, 's', 'h', 'o', '\r');
    expect(s.history).toEqual(['sho']);
    expect(editLine(NEW_LINE, '\r', P).run).toBeUndefined(); // empty Enter sends nothing
  });

  it('walks history with up/down and redraws prompt + command', () => {
    const s = { cmd: '', history: ['a', 'b'], idx: -1 };
    const up = editLine(s, '\x1b[A', P);
    expect(up.s.cmd).toBe('b');
    expect(up.out).toBe('\r\x1b[K[admin@R1] > b');
    expect(type(up.s, '\x1b[A').cmd).toBe('a');
    expect(type(up.s, '\x1b[B').cmd).toBe('');
  });

  it('Tab completes from history; bare ? runs help; Ctrl+C/Ctrl+L signal the view', () => {
    const s = { cmd: 'sh', history: ['show ip route', 'show ip ospf'], idx: -1 };
    expect(editLine(s, '\t', P).s.cmd).toBe('show ip ');
    expect(editLine(NEW_LINE, '?', P).run).toBe('?');
    expect(editLine({ ...NEW_LINE, cmd: 'ping ' }, '?', P).s.cmd).toBe('ping ?'); // mid-line ? is text
    expect(editLine(s, '\x03', P)).toMatchObject({ interrupt: true, s: { cmd: '' } });
    expect(editLine(s, '\x0c', P).clear).toBe(true);
  });

  it('pastes printable text, drops control bytes and unknown escapes', () => {
    expect(editLine(NEW_LINE, 'show\x07 ver', P).s.cmd).toBe('show ver');
    expect(editLine(NEW_LINE, '\x1b[D', P).s.cmd).toBe('');
  });
});

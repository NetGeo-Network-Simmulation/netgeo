import { afterEach, describe, expect, it, vi } from 'vitest';
import { consoleNodeIdFromPath, consoleRoutePath, popOutConsole } from './consolePopout';

afterEach(() => {
  vi.restoreAllMocks();
  delete (window as unknown as { pywebview?: unknown }).pywebview;
});

describe('console pop-out', () => {
  it('routes /console/<id> and rejects other paths', () => {
    expect(consoleNodeIdFromPath('/console/n%201')).toBe('n 1');
    expect(consoleNodeIdFromPath('/console/abc/')).toBe('abc');
    expect(consoleNodeIdFromPath('/')).toBeNull();
    expect(consoleNodeIdFromPath('/console/a/b')).toBeNull();
    expect(consoleRoutePath('n 1', 'R 1')).toBe('/console/n%201?name=R+1');
  });

  it('browser mode opens a named window per device (several consoles at once)', () => {
    const open = vi.spyOn(window, 'open').mockReturnValue(null);
    popOutConsole('a');
    popOutConsole('b');
    expect(open.mock.calls.map((c) => [c[0], c[1]])).toEqual([
      ['/console/a', 'netgeo-console-a'],
      ['/console/b', 'netgeo-console-b'],
    ]);
  });

  it('native mode asks the launcher for a real second window instead of window.open', () => {
    const open = vi.spyOn(window, 'open');
    const open_console = vi.fn();
    (window as unknown as { pywebview: unknown }).pywebview = { api: { open_console } };
    popOutConsole('a', 'CCR');
    expect(open_console).toHaveBeenCalledWith('/console/a?name=CCR');
    expect(open).not.toHaveBeenCalled();
  });
});

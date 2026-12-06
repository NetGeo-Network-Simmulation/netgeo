import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { RealtimeChannel, type ConnState } from './ws';

class FakeSocket {
  static OPEN = 1;
  static last: FakeSocket | null = null;
  readyState = 0;
  sent: string[] = [];
  closed = false;
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onclose: ((ev: { code: number }) => void) | null = null;
  onerror: (() => void) | null = null;
  constructor() { FakeSocket.last = this; }
  send(d: string) { this.sent.push(d); }
  close() { this.closed = true; }
}

describe('RealtimeChannel heartbeat (RC23 T-09)', () => {
  beforeEach(() => { vi.useFakeTimers(); vi.stubGlobal('WebSocket', FakeSocket); });
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

  it('drops a link whose engine stops answering and reports reconnecting', () => {
    const states: ConnState[] = [];
    const ch = new RealtimeChannel<unknown>('/ws/topology', { heartbeat: 1000 });
    ch.onState((s) => states.push(s));
    ch.connect();
    const sock = FakeSocket.last!;
    sock.readyState = 1;
    sock.onopen!();
    vi.advanceTimersByTime(1000);
    expect(sock.sent).toEqual(['ping']);
    sock.onmessage!({ data: 'pong' }); // alive
    vi.advanceTimersByTime(1000);
    expect(sock.closed).toBe(false);
    vi.advanceTimersByTime(1000); // second ping unanswered for a full interval
    expect(sock.closed).toBe(true);
    expect(states.at(-1)).toBe('reconnecting');
  });
});

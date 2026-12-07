import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it, vi } from 'vitest';
import type { ConnState } from '@/api/ws';
import { NOTIFY_ERROR_EVENT } from '@/components/ui/Toast';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let push: (s: ConnState) => void = () => undefined;
vi.mock('@/api/ws', () => ({
  topologyChannel: () => ({
    onMessage: () => () => undefined,
    onState: (cb: (s: ConnState) => void) => { push = cb; return () => undefined; },
    connect: () => undefined,
    close: () => undefined,
  }),
}));
vi.mock('@/api/client', () => ({ simApi: { status: () => Promise.resolve({}) } }));

import { useTopologyChannel } from './useTopologyChannel';

function Probe() {
  useTopologyChannel(true, 'p1');
  return null;
}

describe('useTopologyChannel outage notice (T-34)', () => {
  it('toasts once when an open engine connection drops, not on the first connect', async () => {
    const seen: string[] = [];
    const on = (e: Event) => seen.push((e as CustomEvent<string>).detail);
    window.addEventListener(NOTIFY_ERROR_EVENT, on);
    const root = createRoot(document.createElement('div'));
    await act(async () => root.render(<Probe />));
    await act(async () => { push('connecting'); push('reconnecting'); });
    expect(seen).toHaveLength(0);
    await act(async () => { push('open'); push('reconnecting'); push('reconnecting'); });
    expect(seen).toHaveLength(1);
    expect(seen[0]).toContain('NetGeo engine');
    window.removeEventListener(NOTIFY_ERROR_EVENT, on);
    root.unmount();
  });
});

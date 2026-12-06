import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider, focusManager, useQuery } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ledgerPollingOptions } from './EventLedgerPanel';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

function Probe({ onCall }: { onCall: () => void }) {
  useQuery({
    queryKey: ['ledger-background-probe'],
    queryFn: async () => {
      onCall();
      return { total: 1 };
    },
    ...ledgerPollingOptions('realtime'),
  });
  return null;
}

afterEach(() => {
  vi.useRealTimers();
  focusManager.setFocused(undefined);
});

describe('Event Ledger background polling (UI-16)', () => {
  it('keeps the realtime query interval active while the window is unfocused', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    focusManager.setFocused(false);
    const calls = vi.fn();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const host = document.createElement('div');
    document.body.appendChild(host);
    const root = createRoot(host);
    await act(async () => root.render(<QueryClientProvider client={client}><Probe onCall={calls} /></QueryClientProvider>));
    await act(async () => { await vi.advanceTimersByTimeAsync(1); });
    expect(calls).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(3200); });
    expect(calls.mock.calls.length).toBeGreaterThanOrEqual(2);
    act(() => root.unmount());
    client.clear();
  });
});

describe('ledger seek keeps the status bar time in step (T-25)', () => {
  it('applySimTick without a state leaves the transport state alone and moves t', async () => {
    const { useUiStore } = await import('@/store/uiStore');
    useUiStore.setState({ simState: 'paused', simTime: 129 });
    useUiStore.getState().applySimTick(124);
    expect(useUiStore.getState().simTime).toBe(124);
    expect(useUiStore.getState().simState).toBe('paused');
  });
});

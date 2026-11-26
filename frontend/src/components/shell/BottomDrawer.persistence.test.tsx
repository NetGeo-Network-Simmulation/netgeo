import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useUiStore } from '@/store/uiStore';
import { BottomDrawer } from './BottomDrawer';

vi.mock('@/components/ConsolePanel', () => ({ ConsolePanel: () => <div>console body</div> }));
vi.mock('@/components/EventLedgerPanel', () => ({ EventLedgerPanel: () => <div>ledger body</div> }));
vi.mock('@/components/ConfigViewer', () => ({ ConfigViewer: () => <div>config body</div> }));
vi.mock('@/components/DiagnosticsPanel', async () => {
  const { useState } = await import('react');
  return {
    DiagnosticsPanel: () => {
      const [tab, setTab] = useState<'ping' | 'capture'>('ping');
      const [filter, setFilter] = useState('');
      return (
        <div>
          <button onClick={() => setTab('capture')}>Capture</button>
          <span data-testid="diagnostics-tab">{tab}</span>
          <input aria-label="Display filter" value={filter} onChange={(event) => setFilter(event.target.value)} />
        </div>
      );
    },
  };
});

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

describe('BottomDrawer diagnostics persistence (UI-15)', () => {
  beforeEach(() => {
    vi.stubGlobal('innerWidth', 1440);
    localStorage.clear();
    useUiStore.setState({ drawerOpen: true, drawerTab: 'diagnostics', activeModal: null });
  });
  afterEach(() => document.body.replaceChildren());

  it('keeps the Diagnostics sub-tab and filter while another dock tab is active', async () => {
    const host = document.createElement('div');
    document.body.appendChild(host);
    const root = createRoot(host);
    await act(async () => root.render(<BottomDrawer />));

    const filter = host.querySelector<HTMLInputElement>('input[aria-label="Display filter"]')!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(filter, 'icmp');
      filter.dispatchEvent(new Event('input', { bubbles: true }));
      Array.from(host.querySelectorAll('button')).find((b) => b.textContent === 'Capture')!.click();
    });
    expect(host.querySelector('[data-testid="diagnostics-tab"]')?.textContent).toBe('capture');

    await act(async () => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.includes('Console'))!.click());
    expect(host.querySelector('[data-dock-panel-body="diagnostics"]')?.className).toContain('hidden');
    await act(async () => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.includes('Diagnostics'))!.click());

    expect(host.querySelector('[data-testid="diagnostics-tab"]')?.textContent).toBe('capture');
    expect(host.querySelector<HTMLInputElement>('input[aria-label="Display filter"]')?.value).toBe('icmp');
    act(() => root.unmount());
  });

  it('hides a closed drawer without unmounting its console body', async () => {
    useUiStore.setState({ drawerOpen: true, drawerTab: 'console' });
    const host = document.createElement('div');
    document.body.appendChild(host);
    const root = createRoot(host);
    await act(async () => root.render(<BottomDrawer />));
    const body = host.querySelector('[data-dock-panel-body="console"]');
    expect(body?.textContent).toContain('console body');

    await act(async () => useUiStore.getState().setDrawerOpen(false));
    expect(host.querySelector('[data-dock-panel-body="console"]')).toBe(body);
    expect(body?.closest('[data-docked="bottom"]')?.classList.contains('hidden')).toBe(true);

    await act(async () => useUiStore.getState().setDrawerOpen(true));
    expect(host.querySelector('[data-dock-panel-body="console"]')?.textContent).toContain('console body');
    act(() => root.unmount());
  });
});

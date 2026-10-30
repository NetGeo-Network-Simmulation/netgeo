import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { devicePacksApi, mapsApi, updateApi, type UpdateCheck } from '@/api/client';
import { useUiStore } from '@/store/uiStore';
import { SettingsPanel } from '../SettingsPanel';
import { UpdatesButton } from './UpdatesButton';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
let container: HTMLDivElement;

const CHECK: UpdateCheck = { current: '1.0.0', latest: '1.0.0', update_available: false, checked_at: 0 };

async function mount(ui: React.ReactNode) {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    root.render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
  });
  await act(async () => { await Promise.resolve(); });
}

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.useRealTimers();
  vi.restoreAllMocks();
  useUiStore.getState().closeModal();
});

describe('automatic update check is opt-in', () => {
  it('makes no GitHub call on open while the setting is off', async () => {
    vi.spyOn(updateApi, 'settings').mockResolvedValue({ auto_check: false });
    const check = vi.spyOn(updateApi, 'check').mockResolvedValue(CHECK);
    await mount(<UpdatesButton />);
    expect(check).not.toHaveBeenCalled();
  });

  it('makes no GitHub call when the setting cannot be read', async () => {
    vi.spyOn(updateApi, 'settings').mockRejectedValue(new Error('down'));
    const check = vi.spyOn(updateApi, 'check').mockResolvedValue(CHECK);
    await mount(<UpdatesButton />);
    expect(check).not.toHaveBeenCalled();
  });

  it('checks on open and every 24 h when enabled', async () => {
    vi.spyOn(updateApi, 'settings').mockResolvedValue({ auto_check: true });
    const check = vi.spyOn(updateApi, 'check').mockResolvedValue(CHECK);
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await mount(<UpdatesButton />);
    expect(check).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(24 * 60 * 60 * 1000); });
    expect(check).toHaveBeenCalledTimes(2);
  });

  it('"Check now" checks on demand even when the setting is off', async () => {
    vi.spyOn(updateApi, 'settings').mockResolvedValue({ auto_check: false });
    const check = vi.spyOn(updateApi, 'check').mockResolvedValue(CHECK);
    await mount(<UpdatesButton />);
    await act(async () => { useUiStore.getState().openModal('updates'); });
    const btn = Array.from(container.querySelectorAll('button')).find((b) => b.textContent?.includes('Check now'));
    await act(async () => { btn!.click(); await Promise.resolve(); });
    expect(check).toHaveBeenCalledTimes(1);
  });

  it('settings toggle is off by default and persists the choice', async () => {
    vi.spyOn(devicePacksApi, 'list').mockResolvedValue([]);
    vi.spyOn(mapsApi, 'status').mockResolvedValue({ available: false, path: null, region: null, attribution: null });
    vi.spyOn(updateApi, 'settings').mockResolvedValue({ auto_check: false });
    const save = vi.spyOn(updateApi, 'setSettings').mockResolvedValue({ auto_check: true });
    await mount(<SettingsPanel />);
    const box = container.querySelector<HTMLInputElement>('input[aria-label="Check for updates automatically"]')!;
    expect(box.checked).toBe(false);
    await act(async () => { box.click(); await Promise.resolve(); });
    expect(save).toHaveBeenCalledWith(true);
  });
});

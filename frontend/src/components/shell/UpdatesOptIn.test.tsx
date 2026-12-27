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

// Real timer captured before any test installs fake ones.
const realSetTimeout = globalThis.setTimeout;
const tick = (ms = 5) => act(async () => { await new Promise((r) => realSetTimeout(r, ms)); });

/** react-query settles through its own scheduler, so wait for the effect instead of counting microtasks. */
async function until(cond: () => boolean) {
  for (let i = 0; i < 200 && !cond(); i++) await tick();
  expect(cond()).toBe(true);
}

/** Let the settings query resolve and any effect it triggers run. */
async function settled(settings: { mock: { calls: unknown[] } }) {
  await until(() => settings.mock.calls.length > 0);
  await tick(30);
}

async function mount(ui: React.ReactNode) {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    root.render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
  });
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
    const settings = vi.spyOn(updateApi, 'settings').mockResolvedValue({ auto_check: false });
    const check = vi.spyOn(updateApi, 'check').mockResolvedValue(CHECK);
    await mount(<UpdatesButton />);
    await settled(settings);
    expect(check).not.toHaveBeenCalled();
  });

  it('makes no GitHub call when the setting cannot be read', async () => {
    const settings = vi.spyOn(updateApi, 'settings').mockRejectedValue(new Error('down'));
    const check = vi.spyOn(updateApi, 'check').mockResolvedValue(CHECK);
    await mount(<UpdatesButton />);
    await settled(settings);
    expect(check).not.toHaveBeenCalled();
  });

  it('checks on open and every 24 h when enabled', async () => {
    vi.spyOn(updateApi, 'settings').mockResolvedValue({ auto_check: true });
    const check = vi.spyOn(updateApi, 'check').mockResolvedValue(CHECK);
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await mount(<UpdatesButton />);
    await until(() => check.mock.calls.length === 1);
    await act(async () => { await vi.advanceTimersByTimeAsync(24 * 60 * 60 * 1000); });
    await until(() => check.mock.calls.length === 2);
  });

  it('"Check now" checks on demand even when the setting is off', async () => {
    vi.spyOn(updateApi, 'settings').mockResolvedValue({ auto_check: false });
    const check = vi.spyOn(updateApi, 'check').mockResolvedValue(CHECK);
    await mount(<UpdatesButton />);
    await act(async () => { useUiStore.getState().openModal('updates'); });
    const btn = Array.from(document.querySelectorAll('button')).find((b) => b.textContent?.includes('Check now'));
    await act(async () => { btn!.click(); });
    await until(() => check.mock.calls.length === 1);
  });

  it('asks once, saves the answer, and starts checking on yes', async () => {
    const settings = vi.spyOn(updateApi, 'settings').mockResolvedValue({ auto_check: false, asked: false });
    const save = vi.spyOn(updateApi, 'setSettings').mockResolvedValue({ auto_check: true, asked: true });
    const check = vi.spyOn(updateApi, 'check').mockResolvedValue(CHECK);
    await mount(<UpdatesButton />);
    await settled(settings);
    const yes = () => Array.from(document.querySelectorAll('button')).find((b) => b.textContent === 'Turn on');
    await until(() => !!yes());
    expect(check).not.toHaveBeenCalled();
    await act(async () => { yes()!.click(); });
    await until(() => check.mock.calls.length === 1);
    expect(save).toHaveBeenCalledWith(true);
    expect(yes()).toBeUndefined();
  });

  it('does not ask while a first-run dialog is open or once answered', async () => {
    const settings = vi.spyOn(updateApi, 'settings').mockResolvedValue({ auto_check: false, asked: true });
    await mount(<UpdatesButton />);
    await settled(settings);
    expect(document.body.textContent).not.toContain('Check for updates automatically?');
    act(() => root.unmount());
    settings.mockResolvedValue({ auto_check: false, asked: false });
    useUiStore.getState().openModal('onboarding');
    await mount(<UpdatesButton />);
    await tick(30);
    expect(document.body.textContent).not.toContain('Check for updates automatically?');
  });

  it('offers a download link where the app cannot update itself', async () => {
    vi.spyOn(updateApi, 'settings').mockResolvedValue({ auto_check: true, asked: true });
    vi.spyOn(updateApi, 'check').mockResolvedValue({ ...CHECK, latest: '1.1.0', update_available: true, can_apply: false, url: 'https://example.test/r' });
    await mount(<UpdatesButton />);
    await act(async () => { useUiStore.getState().openModal('updates'); });
    const link = () => document.querySelector<HTMLAnchorElement>('a[href="https://example.test/r"]');
    await until(() => link() !== null);
    expect(link()!.textContent).toContain('Download update');
    expect(document.body.textContent).not.toContain('Update & restart');
  });

  it('settings toggle is off by default and persists the choice', async () => {
    vi.spyOn(devicePacksApi, 'list').mockResolvedValue([]);
    vi.spyOn(mapsApi, 'status').mockResolvedValue({ available: false, path: null, region: null, attribution: null });
    vi.spyOn(updateApi, 'settings').mockResolvedValue({ auto_check: false });
    const save = vi.spyOn(updateApi, 'setSettings').mockResolvedValue({ auto_check: true });
    await mount(<SettingsPanel />);
    const find = () => container.querySelector<HTMLInputElement>('input[aria-label="Check for updates automatically"]');
    await until(() => find() !== null && !find()!.disabled); // enabled once the setting has loaded
    expect(find()!.checked).toBe(false);
    await act(async () => { find()!.click(); });
    await until(() => save.mock.calls.length === 1);
    expect(save).toHaveBeenCalledWith(true);
  });
});

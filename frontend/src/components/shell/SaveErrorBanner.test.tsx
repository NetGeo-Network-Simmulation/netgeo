import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AxiosError, type AxiosAdapter } from 'axios';
import { http } from '@/api/client';
import { ENGINE_UNREACHABLE, useSaveStatus } from '@/store/saveStatusStore';
import { SaveErrorBanner } from './SaveErrorBanner';

const original = http.defaults.adapter;
let root: Root | undefined;
let host: HTMLDivElement | undefined;
afterEach(() => {
  if (root) act(() => root!.unmount());
  host?.remove();
  http.defaults.adapter = original;
  useSaveStatus.setState({ error: null });
});
const mount = () => {
  host = document.createElement('div');
  document.body.append(host);
  root = createRoot(host);
  act(() => root!.render(<SaveErrorBanner />));
};
const banner = () => document.querySelector('[data-testid="save-error-banner"]');
const answer = (headers: Record<string, string>, data: unknown = {}): AxiosAdapter => async (cfg) => ({ data, status: 200, statusText: 'OK', headers, config: cfg });

describe('T-08 failed saves are visible', () => {
  it('a write answered with x-netgeo-save-error shows a persistent banner; Retry clears it once the disk takes it', async () => {
    mount();
    http.defaults.adapter = answer({ 'x-netgeo-save-error': 'PermissionError: [Errno 13] state.tmp' });
    await act(async () => { await http.post('/nodes', {}); });
    expect(banner()?.textContent).toContain('PermissionError');
    http.defaults.adapter = answer({});
    await act(async () => { await http.get('/projects'); }); // reads never clear it
    expect(banner()).toBeTruthy();
    http.defaults.adapter = answer({}, { last_save_ok: true, error: null });
    await act(async () => { (banner()!.querySelector('button') as HTMLButtonElement).click(); });
    await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
    expect(banner()).toBeNull();
  });

  it('a write the disk refuses after the answer (debounced drag save) is caught by the follow-up health check', async () => {
    vi.useFakeTimers();
    try {
      mount();
      http.defaults.adapter = async (cfg) => ({
        data: cfg.url === '/health' ? { store: { last_save_ok: false, error: 'OSError: No space left on device' } } : {},
        status: 200, statusText: 'OK', headers: {}, config: cfg,
      });
      await act(async () => { await http.patch('/nodes/x', { x: 1 }); });
      expect(banner()).toBeNull();
      await act(async () => { await vi.advanceTimersByTimeAsync(1600); });
      expect(banner()?.textContent).toContain('No space left');
    } finally {
      vi.useRealTimers();
    }
  });

  it('a write the engine never answered is flagged too', async () => {
    mount();
    http.defaults.adapter = async (cfg) => { throw new AxiosError('Network Error', 'ERR_NETWORK', cfg, null, undefined); };
    await act(async () => { await http.patch('/nodes/x', {}).catch(() => undefined); });
    expect(useSaveStatus.getState().error).toBe(ENGINE_UNREACHABLE);
    expect(banner()?.textContent).toContain('Engine not responding');
  });
});

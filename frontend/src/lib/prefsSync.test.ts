import { afterEach, describe, expect, it, vi } from 'vitest';
import { prefsApi } from '@/api/client';
import { hydratePrefs, isSyncedKey } from './prefsSync';

afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers(); localStorage.clear(); });

describe('prefsSync', () => {
  it('syncs prefs keys and never the token or runtime profile', () => {
    for (const k of ['netgeo.theme', 'netgeo.onboarding.done', 'ng.dock.root.console']) expect(isSyncedKey(k)).toBe(true);
    for (const k of ['netgeo.token', 'netgeo.runtime-profile', 'other']) expect(isSyncedKey(k)).toBe(false);
  });

  it('a fresh origin gets the server copy, local-only keys go up, later writes are mirrored', async () => {
    vi.useFakeTimers();
    localStorage.setItem('netgeo.recentDevices', '["a"]');
    vi.spyOn(prefsApi, 'get').mockResolvedValue({ 'netgeo.theme': 'light', 'netgeo.onboarding.done': 'true' });
    const put = vi.spyOn(prefsApi, 'put').mockResolvedValue(undefined);
    await hydratePrefs();
    expect(localStorage.getItem('netgeo.theme')).toBe('light');
    expect(localStorage.getItem('netgeo.onboarding.done')).toBe('true');
    await vi.advanceTimersByTimeAsync(1600);
    expect(put).toHaveBeenCalledWith({ 'netgeo.recentDevices': '["a"]' });
    localStorage.setItem('netgeo.theme', 'dark');
    localStorage.setItem('netgeo.token', 'secret');
    await vi.advanceTimersByTimeAsync(1600);
    expect(put).toHaveBeenLastCalledWith({ 'netgeo.theme': 'dark' });
  });
});

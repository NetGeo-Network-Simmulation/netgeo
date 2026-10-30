import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  applyRuntimeProfile,
  checkRemoteEngine,
  modeForEngine,
  normalizeLocalOrigin,
  normalizeRemoteOrigin,
  readRuntimeProfile,
  remoteTransport,
  runtimeApiBase,
  runtimeProfileFromSearch,
  runtimeWebSocketBase,
  saveRuntimeProfile,
} from './runtimeProfile';

beforeEach(() => {
  localStorage.clear();
  delete window.pywebview;
});

describe('runtime profile', () => {
  it('keeps local API and socket defaults for the offline profile', () => {
    expect(runtimeApiBase()).toBe('/api');
    expect(runtimeWebSocketBase()).toBeUndefined();
    expect(modeForEngine('native-remote', false)).toBe('native-offline');
    expect(modeForEngine('headless', false)).toBe('headless');
  });

  it('uses a normalized remote origin for REST and WebSocket connections', () => {
    saveRuntimeProfile({ mode: 'native-remote', remoteOrigin: 'https://netgeo.example.test:8443/path' });

    expect(readRuntimeProfile()).toEqual({ mode: 'native-remote', remoteOrigin: 'https://netgeo.example.test:8443', localOrigin: '' });
    expect(runtimeApiBase()).toBe('https://netgeo.example.test:8443/api');
    expect(runtimeWebSocketBase()).toBe('wss://netgeo.example.test:8443');
    expect(modeForEngine('native-offline', true)).toBe('native-remote');
    expect(modeForEngine('full-online', true)).toBe('full-online');
    expect(runtimeApiBase()).toBe('https://netgeo.example.test:8443/api');
  });

  it('accepts one validated launcher endpoint for REST and WebSocket startup', () => {
    const nativeLoopback = { origin: 'http://127.0.0.1:8123', native: true };
    expect(runtimeProfileFromSearch('?netgeoRuntime=native-remote&netgeoEngine=https%3A%2F%2Fengine.test%3A9443%2Fignored', nativeLoopback)).toEqual({
      mode: 'native-remote',
      remoteOrigin: 'https://engine.test:9443',
      localOrigin: '',
    });
    expect(runtimeProfileFromSearch('?netgeoRuntime=headless&netgeoEngine=http%3A%2F%2F127.0.0.1%3A8123')).toEqual({
      mode: 'headless',
      remoteOrigin: '',
      localOrigin: 'http://127.0.0.1:8123',
    });
    expect(runtimeProfileFromSearch('?netgeoRuntime=native-offline&netgeoEngine=https%3A%2F%2Funused.test')).toEqual({
      mode: 'native-offline',
      remoteOrigin: '',
      localOrigin: '',
    });
    expect(runtimeProfileFromSearch('?netgeoRuntime=headless&netgeoEngine=https%3A%2F%2Fremote.test')).toBeNull();
    expect(runtimeProfileFromSearch('?netgeoRuntime=native-remote&netgeoEngine=ftp%3A%2F%2Fengine.test', nativeLoopback)).toBeNull();
  });

  it('SEC-2: a query cannot re-point a plain browser page at a foreign engine', () => {
    const browser = { origin: 'https://netgeo.example.test', native: false };
    const evil = '?netgeoRuntime=full-online&netgeoEngine=https%3A%2F%2Fevil.test';
    expect(runtimeProfileFromSearch(evil, browser)).toBeNull();
    expect(runtimeProfileFromSearch('?netgeoRuntime=native-remote&netgeoEngine=http%3A%2F%2F10.0.0.5%3A8000', browser)).toBeNull();
    // same-origin and loopback engines stay allowed
    expect(runtimeProfileFromSearch('?netgeoRuntime=full-online&netgeoEngine=https%3A%2F%2Fnetgeo.example.test', browser)?.remoteOrigin)
      .toBe('https://netgeo.example.test');
    expect(runtimeProfileFromSearch('?netgeoRuntime=native-remote&netgeoEngine=http%3A%2F%2Flocalhost%3A8000', browser)?.remoteOrigin)
      .toBe('http://localhost:8000');
    // native shell served from a non-loopback page origin is not trusted either
    expect(runtimeProfileFromSearch(evil, { origin: 'https://netgeo.example.test', native: true })).toBeNull();
  });

  it('consumes launcher startup data once and keeps REST and WebSocket paired', () => {
    window.pywebview = { api: {} as never, platform: 'qt', token: 'test' };
    window.history.replaceState({}, '', '/?netgeoRuntime=native-remote&netgeoEngine=https%3A%2F%2Fengine.test%3A9443');

    expect(readRuntimeProfile().remoteOrigin).toBe('https://engine.test:9443');
    expect(window.location.search).toBe('');
    expect(runtimeApiBase()).toBe('https://engine.test:9443/api');
    expect(runtimeWebSocketBase()).toBe('wss://engine.test:9443');
  });

  it('uses an optional loopback endpoint only for headless clients', () => {
    saveRuntimeProfile({ mode: 'headless', remoteOrigin: '', localOrigin: 'http://[::1]:8001/api' });
    expect(readRuntimeProfile().localOrigin).toBe('http://[::1]:8001');
    expect(runtimeApiBase()).toBe('http://[::1]:8001/api');
    expect(runtimeWebSocketBase()).toBe('ws://[::1]:8001');

    saveRuntimeProfile({ mode: 'native-offline', remoteOrigin: 'https://remote.test:8443', localOrigin: 'http://localhost:8000' });
    expect(runtimeApiBase()).toBe('/api');
    expect(runtimeWebSocketBase()).toBeUndefined();
    saveRuntimeProfile({ mode: 'headless', remoteOrigin: '', localOrigin: '' });
    expect(runtimeApiBase()).toBe('/api');
    expect(runtimeWebSocketBase()).toBeUndefined();
  });

  it('rejects non-HTTP remote origins', () => {
    expect(normalizeRemoteOrigin('javascript:alert(1)')).toBeNull();
    expect(normalizeRemoteOrigin('https://user:secret@netgeo.example.test')).toBeNull();
    expect(normalizeRemoteOrigin('http://netgeo.example.test:0')).toBeNull();
    expect(normalizeRemoteOrigin('http://netgeo.example.test:65536')).toBeNull();
    expect(normalizeLocalOrigin('http://localhost:1234')).toBe('http://localhost:1234');
    expect(normalizeLocalOrigin('http://127.0.0.1:65535')).toBe('http://127.0.0.1:65535');
    expect(normalizeLocalOrigin('http://[::1]:8000')).toBe('http://[::1]:8000');
    expect(normalizeLocalOrigin('http://example.test:8000')).toBeNull();
    expect(normalizeLocalOrigin('http://127.0.0.2:8000')).toBeNull();
    expect(normalizeLocalOrigin('http://user:secret@localhost:8000')).toBeNull();
    expect(() => saveRuntimeProfile({ mode: 'headless', remoteOrigin: '', localOrigin: 'http://example.test:8000' })).toThrow('loopback');
    expect(() => saveRuntimeProfile({ mode: 'full-online', remoteOrigin: 'ftp://netgeo.example.test' })).toThrow();
    expect(runtimeApiBase()).toBe('/api');
    localStorage.setItem('netgeo.runtime-profile', JSON.stringify({ mode: 'native-remote', remoteOrigin: 'ftp://netgeo.example.test' }));
    expect(readRuntimeProfile().mode).toBe('native-offline');
    localStorage.setItem('netgeo.runtime-profile', JSON.stringify({ mode: 'headless', localOrigin: 'http://example.test:8000' }));
    expect(runtimeApiBase()).toBe('/api');
  });

  it('checks a remote backend before applying and does not persist failures', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => ({
      ok: true,
      url: String(url),
      json: async () => ({ status: 'ok', app: 'NetGeo', version: '1.2.126' }),
    } as Response));
    expect(await checkRemoteEngine('https://netgeo.example.test/path')).toBe('1.2.126');
    expect(fetchMock).toHaveBeenCalledWith('https://netgeo.example.test/api/health', expect.any(Object));
    expect(localStorage.length).toBe(0);
    expect(await checkRemoteEngine('http://localhost:8000')).toBe('1.2.126');
    expect(fetchMock).toHaveBeenLastCalledWith('http://localhost:8000/api/health', expect.any(Object));
    fetchMock.mockResolvedValue({ ok: true, url: 'https://netgeo.example.test/api/health', json: async () => ({ status: 'ok', app: 'Other' }) } as Response);
    await expect(checkRemoteEngine('https://netgeo.example.test')).rejects.toThrow('healthy NetGeo');
    fetchMock.mockResolvedValue({ ok: false, status: 401, url: 'https://netgeo.example.test/api/health' } as Response);
    await expect(checkRemoteEngine('https://netgeo.example.test')).rejects.toThrow('authentication');
    fetchMock.mockRejectedValue(new TypeError('Failed to fetch'));
    await expect(checkRemoteEngine('https://netgeo.example.test')).rejects.toThrow('CORS');
    fetchMock.mockRestore();
  });

  it('rejects redirected health responses before accepting a server', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch');
    for (const url of ['https://other.test/api/health', 'https://engine.test/login']) {
      fetchMock.mockResolvedValueOnce({
        ok: true,
        status: 200,
        url,
        redirected: true,
        json: async () => ({ status: 'ok', app: 'NetGeo' }),
      } as Response);
      await expect(checkRemoteEngine('https://engine.test')).rejects.toThrow('redirected');
    }
    fetchMock.mockResolvedValueOnce({ type: 'opaqueredirect', status: 0 } as Response);
    await expect(checkRemoteEngine('https://engine.test')).rejects.toThrow('redirected');
    expect(fetchMock).toHaveBeenCalledWith('https://engine.test/api/health', expect.objectContaining({ redirect: 'manual' }));
    fetchMock.mockRestore();
  });

  it('health-checks configured endpoints before persistence and reload', async () => {
    const reload = vi.fn();
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => ({
      ok: true,
      url: String(url),
      json: async () => ({ status: 'ok', app: 'NetGeo' }),
    } as Response));
    await applyRuntimeProfile({ mode: 'native-remote', remoteOrigin: 'https://netgeo.example.test/path' }, reload);
    expect(readRuntimeProfile().remoteOrigin).toBe('https://netgeo.example.test');
    expect(reload).toHaveBeenCalledOnce();
    fetchMock.mockRejectedValue(new TypeError('Failed to fetch'));
    await expect(applyRuntimeProfile({ mode: 'headless', remoteOrigin: '', localOrigin: 'http://localhost:8000' }, reload)).rejects.toThrow('CORS');
    expect(readRuntimeProfile().mode).toBe('native-remote');
    await expect(applyRuntimeProfile({ mode: 'full-online', remoteOrigin: 'ftp://bad.test' }, reload)).rejects.toThrow();
    expect(reload).toHaveBeenCalledOnce();
    fetchMock.mockRestore();
  });

  it('hands both native local and remote switches to the launcher lifecycle', async () => {
    const reload = vi.fn();
    const switchRuntime = vi.fn().mockResolvedValue({ restarting: true, version: '1.2.126' });
    window.pywebview = {
      api: { switch_runtime_profile: switchRuntime } as never,
      platform: 'qt',
      token: 'test',
    };
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => ({
      ok: true,
      url: String(url),
      json: async () => ({ status: 'ok', app: 'NetGeo', version: '1.2.126' }),
    } as Response));

    await applyRuntimeProfile({ mode: 'native-remote', remoteOrigin: 'https://engine.test:9443/path' }, reload);
    await applyRuntimeProfile({ mode: 'native-offline', remoteOrigin: '' }, reload);

    expect(switchRuntime).toHaveBeenNthCalledWith(1, 'native-remote', 'https://engine.test:9443', false);
    expect(switchRuntime).toHaveBeenNthCalledWith(2, 'native-offline', '', false);
    expect(reload).not.toHaveBeenCalled();
    expect(localStorage.length).toBe(0);
    fetchMock.mockRestore();
  });

  it('L7: plain http to a remote engine needs https, or an explicit LAN opt-in', async () => {
    expect(remoteTransport('https://engine.example.com')).toBe('secure');
    expect(remoteTransport('http://localhost:8000')).toBe('secure');
    for (const lan of ['http://10.0.0.5:8000', 'http://172.16.0.1', 'http://172.31.9.9', 'http://192.168.1.2', 'http://100.64.0.1', 'http://100.127.9.9', 'http://box.ts.net', 'http://[fd12::1]:8000']) {
      expect(remoteTransport(lan)).toBe('lan');
    }
    for (const bad of ['http://engine.example.com', 'http://203.0.113.9', 'http://172.32.0.1', 'http://100.128.0.1', 'http://192.169.1.1', 'http://[2001:db8::1]']) {
      expect(remoteTransport(bad)).toBe('blocked');
    }

    expect(() => saveRuntimeProfile({ mode: 'native-remote', remoteOrigin: 'http://10.0.0.5:8000' })).toThrow('plain http');
    expect(() => saveRuntimeProfile({ mode: 'native-remote', remoteOrigin: 'http://203.0.113.9:8000', allowInsecureLan: true })).toThrow('https://');
    saveRuntimeProfile({ mode: 'native-remote', remoteOrigin: 'http://10.0.0.5:8000', allowInsecureLan: true });
    expect(readRuntimeProfile()).toEqual({ mode: 'native-remote', remoteOrigin: 'http://10.0.0.5:8000', localOrigin: '', allowInsecureLan: true });

    // a stored cleartext profile without the opt-in is dropped, not trusted
    localStorage.setItem('netgeo.runtime-profile', JSON.stringify({ mode: 'native-remote', remoteOrigin: 'http://203.0.113.9:8000', allowInsecureLan: true }));
    expect(readRuntimeProfile().mode).toBe('native-offline');

    const fetchMock = vi.spyOn(globalThis, 'fetch');
    await expect(checkRemoteEngine('http://10.0.0.5:8000')).rejects.toThrow('plain http');
    expect(fetchMock).not.toHaveBeenCalled();
    fetchMock.mockRestore();

    const nativeLoopback = { origin: 'http://127.0.0.1:8123', native: true };
    const q = '?netgeoRuntime=native-remote&netgeoEngine=http%3A%2F%2F10.0.0.5%3A8000';
    expect(runtimeProfileFromSearch(q, nativeLoopback)).toBeNull();
    expect(runtimeProfileFromSearch(`${q}&netgeoInsecureLan=1`, nativeLoopback)).toEqual({
      mode: 'native-remote', remoteOrigin: 'http://10.0.0.5:8000', localOrigin: '', allowInsecureLan: true,
    });
  });
});

import { beforeEach, describe, expect, it, vi } from 'vitest';

describe('token persistence window', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.resetModules();
  });

  it('restores a browser session only while the server-provided period is live', async () => {
    const token = await import('./token');
    token.setToken('signed-jwt', 60);
    expect(token.getToken()).toBe('signed-jwt');

    vi.resetModules();
    const restored = await import('./token');
    expect(restored.getToken()).toBe('signed-jwt');
  });

  it('drops an expired persisted token before any API request can use it', async () => {
    localStorage.setItem('netgeo.token', JSON.stringify({ value: 'expired-jwt', expiresAt: Date.now() - 1 }));
    const token = await import('./token');
    expect(token.getToken()).toBeNull();
    expect(localStorage.getItem('netgeo.token')).toBeNull();
  });

  it('removes both current and legacy storage on logout', async () => {
    const token = await import('./token');
    token.setToken('signed-jwt', 60);
    sessionStorage.setItem('netgeo.token', 'legacy');
    token.setToken(null);
    expect(token.getToken()).toBeNull();
    expect(localStorage.getItem('netgeo.token')).toBeNull();
    expect(sessionStorage.getItem('netgeo.token')).toBeNull();
  });
});

describe('session renewal (T5)', () => {
  it('shares one renewal across concurrent 401s and reports failure as false', async () => {
    vi.resetModules();
    const token = await import('./token');
    expect(await token.renewSession()).toBe(false); // no renewer: 401 is final
    const fn = vi.fn().mockResolvedValue(true);
    token.setSessionRenewer(fn);
    expect(await Promise.all([token.renewSession(), token.renewSession()])).toEqual([true, true]);
    expect(fn).toHaveBeenCalledTimes(1);
    token.setSessionRenewer(() => Promise.reject(new Error('cookie gone')));
    expect(await token.renewSession()).toBe(false);
  });

  it('client retries a 401 once after renewal, and signs out when renewal fails', async () => {
    vi.resetModules();
    localStorage.clear();
    const token = await import('./token');
    const { http } = await import('./client');
    token.setToken('old', 60);
    const unauth = vi.fn();
    token.setUnauthorizedHandler(unauth);
    let calls = 0;
    http.defaults.adapter = async (cfg) => {
      calls += 1;
      const auth = (cfg.headers as unknown as Record<string, string>).Authorization;
      if (auth === 'Bearer new') return { data: { ok: 1 }, status: 200, statusText: 'OK', headers: {}, config: cfg };
      const { AxiosError } = await import('axios');
      throw new AxiosError('x', '401', cfg, null, { data: {}, status: 401, statusText: '', headers: {}, config: cfg });
    };
    token.setSessionRenewer(async () => { token.setToken('new', 60); return true; });
    expect((await http.get('/projects')).data).toEqual({ ok: 1 });
    expect(calls).toBe(2);
    expect(unauth).not.toHaveBeenCalled();
    token.setToken('old', 60);
    token.setSessionRenewer(async () => false);
    await expect(http.get('/projects')).rejects.toMatchObject({ status: 401 });
    expect(unauth).toHaveBeenCalledTimes(1);
  });
});

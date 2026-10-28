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

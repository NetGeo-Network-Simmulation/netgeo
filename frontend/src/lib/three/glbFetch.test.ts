import { describe, expect, it, vi } from 'vitest';
import { fetchGlb, overlayUrl } from './glbFetch';

const glb = new Uint8Array([0x67, 0x6c, 0x54, 0x46, 2, 0, 0, 0]).buffer; // "glTF"
const res = (body: ArrayBuffer | string, ok = true) =>
  ({ ok, status: ok ? 200 : 404, arrayBuffer: async () => (typeof body === 'string' ? new TextEncoder().encode(body).buffer : body) }) as Response;

describe('fetchGlb overlay', () => {
  it('maps only /3d/ urls to the overlay', () => {
    expect(overlayUrl('/3d/brands/a/b.glb')).toBe('/3d-local/brands/a/b.glb');
    expect(overlayUrl('/api/device-packs/x.glb')).toBeUndefined();
  });

  it('never touches the overlay when the flag is off', async () => {
    const f = vi.fn(async () => res(glb));
    await fetchGlb('/3d/boot-lc.glb', false, f as unknown as typeof fetch);
    expect(f.mock.calls.map((c) => (c as unknown[])[0])).toEqual(['/3d/boot-lc.glb']);
  });

  it('prefers the overlay when on, and falls back on 404 or an index.html answer', async () => {
    const hit = vi.fn(async () => res(glb));
    expect(await fetchGlb('/3d/a.glb', true, hit as unknown as typeof fetch)).toBe(glb);
    expect(hit).toHaveBeenCalledTimes(1);
    for (const miss of [res('', false), res('<!doctype html>')]) {
      const f = vi.fn(async (u: RequestInfo | URL) => (String(u).startsWith('/3d-local/') ? miss : res(glb)));
      await fetchGlb('/3d/a.glb', true, f as unknown as typeof fetch);
      expect(f.mock.calls.map((c) => (c as unknown[])[0])).toEqual(['/3d-local/a.glb', '/3d/a.glb']);
    }
  });
});

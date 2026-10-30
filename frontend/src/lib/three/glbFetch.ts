/**
 * GLB fetch with an opt-in local overlay. Tracked `/3d/**` models are logo-free; the logo originals live in the
 * git-ignored `public/3d-local/` (same relative paths). The overlay is preferred only when `VITE_LOCAL_3D=1`
 * (default off, so a production build never reaches for it); a missing overlay file falls back to the tracked model.
 */
const LOCAL = import.meta.env.VITE_LOCAL_3D === '1';

export function overlayUrl(url: string): string | undefined {
  return url.startsWith('/3d/') ? `/3d-local/${url.slice(4)}` : undefined;
}

const isGlb = (buf: ArrayBuffer) => buf.byteLength > 4 && new TextDecoder().decode(buf.slice(0, 4)) === 'glTF';

export async function fetchGlb(
  url: string,
  local: boolean = LOCAL,
  fetcher: typeof fetch = fetch,
): Promise<ArrayBuffer> {
  const twin = local ? overlayUrl(url) : undefined;
  if (twin) {
    try {
      const hit = await fetcher(twin);
      // the dev server answers a missing file with index.html (200), so check the magic bytes
      if (hit.ok) { const buf = await hit.arrayBuffer(); if (isGlb(buf)) return buf; }
    } catch { /* fall through to the tracked model */ }
  }
  const response = await fetcher(url);
  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
  return response.arrayBuffer();
}

/** Test-only: logo originals sit in the git-ignored public/3d-local/ overlay; CI has only the pruned tracked models. The overlay counts only when VITE_LOCAL_3D=1 (same opt-in as glbFetch), so a stray or partial local overlay cannot change results. */
import { existsSync } from 'node:fs';
import path from 'node:path';

const PUBLIC = path.resolve(__dirname, '../../../public');
export const HAS_LOGOS = import.meta.env.VITE_LOCAL_3D === '1' && existsSync(path.join(PUBLIC, '3d-local'));

/** Absolute file for a `/3d/...` url: the logo original when the overlay has it, else the tracked model. */
export function glbFile(url: string): string {
  const rel = url.replace(/^\//, '');
  const twin = path.join(PUBLIC, rel.replace(/^3d\//, '3d-local/'));
  return HAS_LOGOS && rel.startsWith('3d/') && existsSync(twin) ? twin : path.join(PUBLIC, rel);
}

/** Logo mesh expectation: present when the overlay supplies originals, absent from the pruned tracked models. */
export function expectLogo(scene: { getObjectByName(n: string): unknown }, expectFn: (v: unknown) => { toBe(x: unknown): void; toBeDefined(): void; toBeUndefined(): void }): void {
  const logo = (scene.getObjectByName('logo') ?? scene.getObjectByName('cover_logo')) as { material?: { name: string } } | undefined;
  if (HAS_LOGOS) { expectFn(logo).toBeDefined(); expectFn(logo?.material?.name).toBe('logo'); } else expectFn(logo).toBeUndefined();
}

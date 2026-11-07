import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { describe, expect, it } from 'vitest';

// Mono-UI guard: components use theme tokens (fg/recess/accent/status), not hex.
// Ratchet: files below hold map/data-vis/semantic-status or print-document
// colours (max hex count each). New hex anywhere else fails; never raise a cap
// for decoration — use a token.
const ALLOW: Record<string, number> = {
  'components/map/MapView.tsx': 63, // MapLibre paint needs literals (RF/LoS status, node kinds)
  'components/map/MapDevicePanel.tsx': 4, // LoS status
  'components/map/ProfileChart.tsx': 3, // LoS status
  'components/map/ElevationProfilePanel.tsx': 5, // status chips
  'components/rf/rfLogic.ts': 3, // RF quality status
  'components/reports/ReportsWorkspace.tsx': 13, // printed BOM page is always paper-light
  'components/rack/DeviceFaceplate.tsx': 71, // device hardware rendering
  'components/rack/deviceTypes.ts': 209, // vendor hardware brand data
};
const SKIP = ['components/canvas/', 'components/loader/'];
const HEX = /#[0-9a-fA-F]{3,8}\b/g;

function walk(dir: string): string[] {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    return statSync(p).isDirectory() ? walk(p) : /\.(tsx?|css)$/.test(n) && !/\.test\./.test(n) ? [p] : [];
  });
}

describe('no hardcoded hex colours in components', () => {
  it('stays within the allowlist', () => {
    const root = join(__dirname, '..');
    const bad: string[] = [];
    for (const f of walk(join(root, 'components'))) {
      const rel = relative(root, f).replace(/\\/g, '/');
      if (SKIP.some((s) => rel.startsWith(s))) continue;
      const n = (readFileSync(f, 'utf8').match(HEX) ?? []).length;
      if (n > (ALLOW[rel] ?? 0)) bad.push(`${rel}: ${n} > ${ALLOW[rel] ?? 0}`);
    }
    expect(bad).toEqual([]);
  });
});

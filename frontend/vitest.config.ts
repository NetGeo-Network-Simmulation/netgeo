import { defineConfig } from 'vitest/config';
import path from 'node:path';
import { readFileSync } from 'node:fs';

const pkg = JSON.parse(readFileSync(path.resolve(__dirname, 'package.json'), 'utf-8'));

// NG-PH3D P4: minimal test runner, added only for this slice's invariant
// (rack3d.ts cable routing must never cross a solid). No React/component
// tests live here yet — see docs/qa/plant-3d-qa-2026-08-29.md for why this
// repo had zero frontend test tooling before.
export default defineConfig({
  define: {
    __APP_VERSION__: JSON.stringify(pkg.version as string),
  },
  resolve: {
    alias: { '@': path.resolve(__dirname, './src') },
  },
  test: {
    testTimeout: 30_000, // building a full rack scene passes 5 s when both halves of the suite load the machine
    environment: 'happy-dom',
    setupFiles: ['./vitest.setup.ts'],
  },
});

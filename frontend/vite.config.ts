import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import path from 'node:path';
import { readFileSync, rmSync } from 'node:fs';

// NetGeo dev server. Proxies REST + WS to the FastAPI backend so the
// browser talks to a single origin (avoids CORS in dev, keeps prod parity).
const BACKEND = process.env.VITE_BACKEND_ORIGIN ?? 'http://localhost:8000';

// Single source of truth for the UI version string — package.json, kept in
// lockstep with the backend's APP_VERSION constant by the release process.
const pkg = JSON.parse(readFileSync(path.resolve(__dirname, 'package.json'), 'utf-8'));

export default defineConfig({
  plugins: [
    react(),
    // public/ is copied verbatim; the logo overlay must never ship in dist/.
    // maplibre's worker (copied as a hashed asset by the `?url` import in MapView) imports ./maplibre-gl-shared.mjs by its plain
    // name; without this file next to it the request 404s every session (RC7 M16).
    { name: 'maplibre-shared', apply: 'build' as const, generateBundle() { this.emitFile({ type: 'asset', fileName: 'assets/maplibre-gl-shared.mjs', source: readFileSync(path.resolve(__dirname, 'node_modules/maplibre-gl/dist/maplibre-gl-shared.mjs')) }); } },
    { name: 'drop-3d-local', apply: 'build' as const, closeBundle() { rmSync(path.resolve(__dirname, 'dist/3d-local'), { recursive: true, force: true }); } },
  ],
  define: {
    __APP_VERSION__: JSON.stringify(pkg.version as string),
  },
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    port: 5180,
    proxy: {
      '/api': { target: BACKEND, changeOrigin: true },
      '/ws': { target: BACKEND, ws: true, changeOrigin: true },
    },
  },
  build: {
    target: 'es2022',
    sourcemap: true,
    // Manual chunks keep the heavy canvas/query libs out of the shell bundle so
    // first paint of the window-manager is fast and stays under the RAM budget.
    rollupOptions: {
      output: {
        manualChunks: {
          react: ['react', 'react-dom'],
          flow: ['@xyflow/react'],
          query: ['@tanstack/react-query'],
        },
      },
    },
  },
});

/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_BACKEND_ORIGIN?: string;
  /** '1' = prefer the git-ignored logo models under public/3d-local/ (local review only). */
  readonly VITE_LOCAL_3D?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}

/** App version injected at build time from package.json (vite.config define). */
declare const __APP_VERSION__: string;

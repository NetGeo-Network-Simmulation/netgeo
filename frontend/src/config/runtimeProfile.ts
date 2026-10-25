export type DistributionMode =
  | 'native-offline'
  | 'native-google'
  | 'native-remote'
  | 'headless'
  | 'full-online';

export interface RuntimeProfile {
  mode: DistributionMode;
  remoteOrigin: string;
  localOrigin?: string;
}

const STORAGE_KEY = 'netgeo.runtime-profile';
const DEFAULT_PROFILE: RuntimeProfile = { mode: 'native-offline', remoteOrigin: '' };

const MODES = new Set<DistributionMode>([
  'native-offline',
  'native-google',
  'native-remote',
  'headless',
  'full-online',
]);

export function normalizeRemoteOrigin(value: string): string | null {
  try {
    const url = new URL(value.trim());
    return (url.protocol === 'http:' || url.protocol === 'https:') && url.hostname && url.port !== '0' && !url.username && !url.password
      ? url.origin : null;
  } catch {
    return null;
  }
}

export function normalizeLocalOrigin(value: string): string | null {
  const origin = normalizeRemoteOrigin(value);
  if (!origin) return null;
  const { hostname } = new URL(origin);
  return hostname === 'localhost' || hostname === '127.0.0.1' || hostname === '[::1]' ? origin : null;
}

export function readsRemoteBackend(mode: DistributionMode): boolean {
  return mode === 'native-remote' || mode === 'full-online';
}

export function modeForEngine(mode: DistributionMode, remote: boolean): DistributionMode {
  if (remote) return mode === 'full-online' ? 'full-online' : 'native-remote';
  return mode === 'headless' ? 'headless' : 'native-offline';
}

interface PageContext {
  origin: string;
  native: boolean;
}

function currentPage(): PageContext {
  if (typeof window === 'undefined') return { origin: '', native: false };
  return { origin: window.location.origin, native: 'pywebview' in window };
}

/** SEC-2: a URL query must never re-point the engine to an arbitrary origin
 *  (a crafted link would send login/setup credentials to it). Accept only the
 *  page's own origin or a loopback engine; the one legitimate cross-origin
 *  case is the native launcher (pywebview shell serving the UI from loopback)
 *  attaching to a user-configured remote engine. */
function queryEngineAllowed(origin: string, page: PageContext): boolean {
  if (origin === page.origin || normalizeLocalOrigin(origin)) return true;
  return page.native && normalizeLocalOrigin(page.origin) !== null;
}

export function runtimeProfileFromSearch(search: string, page: PageContext = currentPage()): RuntimeProfile | null {
  const params = new URLSearchParams(search);
  const mode = params.get('netgeoRuntime');
  const engine = params.get('netgeoEngine') ?? '';
  if (mode === 'native-remote' || mode === 'full-online') {
    const remoteOrigin = normalizeRemoteOrigin(engine);
    return remoteOrigin && queryEngineAllowed(remoteOrigin, page) ? { mode, remoteOrigin, localOrigin: '' } : null;
  }
  if (mode === 'headless') {
    const localOrigin = normalizeLocalOrigin(engine);
    return localOrigin ? { mode, remoteOrigin: '', localOrigin } : null;
  }
  if (mode === 'native-offline') {
    return { mode, remoteOrigin: '', localOrigin: '' };
  }
  return null;
}

function consumeLauncherProfile(): RuntimeProfile | null {
  if (typeof window === 'undefined') return null;
  const profile = runtimeProfileFromSearch(window.location.search);
  if (!profile) return null;
  saveRuntimeProfile(profile);
  const url = new URL(window.location.href);
  url.searchParams.delete('netgeoRuntime');
  url.searchParams.delete('netgeoEngine');
  try {
    window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`);
  } catch {
    // Embedded runtimes can deny history mutation. The validated profile still applies.
  }
  return profile;
}

export async function checkRemoteEngine(origin: string): Promise<string> {
  const normalized = normalizeRemoteOrigin(origin);
  if (!normalized) throw new Error('Enter a valid http:// or https:// server origin.');
  const healthUrl = `${normalized}/api/health`;
  let response: Response;
  try {
    response = await fetch(healthUrl, { redirect: 'manual', signal: AbortSignal.timeout(5000) });
  } catch (cause) {
    if (cause instanceof Error && cause.name === 'TimeoutError') {
      throw new Error('Server did not respond within 5 seconds. Check its address and network connection.');
    }
    throw new Error('Could not reach the server. Check its address, HTTPS compatibility, and whether it allows this app origin through CORS.');
  }
  if (response.redirected || response.type === 'opaqueredirect' || response.url !== healthUrl || (response.status >= 300 && response.status < 400)) {
    throw new Error('Server health check redirected. Use the final NetGeo server origin directly.');
  }
  if (response.status === 401 || response.status === 403) {
    throw new Error('Server denied the health check. Check its authentication or proxy configuration.');
  }
  if (!response.ok) throw new Error(`Server health check failed (${response.status}).`);
  const health = await response.json() as { status?: string; app?: string; version?: string };
  if (health.status !== 'ok' || health.app !== 'NetGeo') {
    throw new Error('This server did not identify itself as a healthy NetGeo backend.');
  }
  return health.version ?? 'unknown version';
}

export function readRuntimeProfile(): RuntimeProfile {
  try {
    const launcherProfile = consumeLauncherProfile();
    if (launcherProfile) return launcherProfile;
    const stored = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? 'null') as Partial<RuntimeProfile> | null;
    const mode = stored?.mode && MODES.has(stored.mode) ? stored.mode : DEFAULT_PROFILE.mode;
    const remoteOrigin = normalizeRemoteOrigin(stored?.remoteOrigin ?? '') ?? '';
    const localOrigin = normalizeLocalOrigin(stored?.localOrigin ?? '') ?? '';
    return { mode: readsRemoteBackend(mode) && !remoteOrigin ? 'native-offline' : mode, remoteOrigin, localOrigin };
  } catch {
    return DEFAULT_PROFILE;
  }
}

export function saveRuntimeProfile(profile: RuntimeProfile): void {
  const remoteOrigin = normalizeRemoteOrigin(profile.remoteOrigin) ?? '';
  const localOrigin = profile.localOrigin?.trim() ? normalizeLocalOrigin(profile.localOrigin) : '';
  if (readsRemoteBackend(profile.mode) && !remoteOrigin) throw new Error('A valid remote server origin is required.');
  if (localOrigin === null) throw new Error('Local engine must use a loopback HTTP(S) address and a port from 1 to 65535.');
  localStorage.setItem(
    STORAGE_KEY,
    JSON.stringify({ ...profile, remoteOrigin, localOrigin }),
  );
}

export async function applyRuntimeProfile(profile: RuntimeProfile, reload: () => void): Promise<void> {
  const endpoint = readsRemoteBackend(profile.mode)
    ? normalizeRemoteOrigin(profile.remoteOrigin)
    : profile.mode === 'headless' && profile.localOrigin?.trim()
      ? normalizeLocalOrigin(profile.localOrigin)
      : null;
  if (endpoint) await checkRemoteEngine(endpoint);
  const nativeApi = typeof window !== 'undefined' ? window.pywebview?.api : undefined;
  if (nativeApi?.switch_runtime_profile) {
    await nativeApi.switch_runtime_profile(profile.mode, endpoint ?? '');
    return;
  }
  saveRuntimeProfile(profile);
  reload();
}

export function runtimeApiBase(): string {
  const origin = runtimeEngineOrigin();
  return origin ? `${origin}/api` : '/api';
}

export function runtimeWebSocketBase(): string | undefined {
  const origin = runtimeEngineOrigin();
  return origin ? origin.replace(/^http/, 'ws') : undefined;
}

export function runtimeEngineOrigin(): string | undefined {
  const profile = readRuntimeProfile();
  if (readsRemoteBackend(profile.mode)) return profile.remoteOrigin || undefined;
  return profile.mode === 'headless' ? profile.localOrigin || undefined : undefined;
}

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
  /** User opted in to plain http:// toward a private/tailnet host (default: https only). */
  allowInsecureLan?: boolean;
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

function isLanHost(hostname: string): boolean {
  const host = hostname.toLowerCase();
  if (host.endsWith('.ts.net')) return true;
  if (/^\[f[cd][0-9a-f]{2}:/.test(host)) return true; // IPv6 ULA fc00::/7
  const m = /^(\d{1,3})\.(\d{1,3})\.\d{1,3}\.\d{1,3}$/.exec(host);
  if (!m) return false;
  const [a, b] = [Number(m[1]), Number(m[2])];
  return a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168) || (a === 100 && b >= 64 && b <= 127);
}

/** 'secure' = https or loopback; 'lan' = plain http to a private/tailnet host (needs the
 *  explicit opt-in); 'blocked' = plain http anywhere else (password/JWT would cross the
 *  network in cleartext). shortcut: other hostnames are 'blocked' since DNS could point
 *  anywhere; only IP literals and *.ts.net are recognised as private. */
export function remoteTransport(origin: string): 'secure' | 'lan' | 'blocked' {
  const url = new URL(origin);
  if (url.protocol === 'https:' || normalizeLocalOrigin(origin)) return 'secure';
  return isLanHost(url.hostname) ? 'lan' : 'blocked';
}

export function remoteTransportError(origin: string, allowInsecureLan: boolean | undefined): string | null {
  const kind = remoteTransport(origin);
  if (kind === 'secure' || (kind === 'lan' && allowInsecureLan)) return null;
  return kind === 'lan'
    ? 'This server uses plain http://. Your password and session token would cross the network unencrypted; allow insecure LAN only for a network you trust, or use https://.'
    : 'Remote servers must use https:// (plain http would expose your password and session token).';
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
function queryEngineAllowed(origin: string, page: PageContext, allowInsecureLan: boolean): boolean {
  if (remoteTransportError(origin, allowInsecureLan)) return false;
  if (origin === page.origin || normalizeLocalOrigin(origin)) return true;
  return page.native && normalizeLocalOrigin(page.origin) !== null;
}

export function runtimeProfileFromSearch(search: string, page: PageContext = currentPage()): RuntimeProfile | null {
  const params = new URLSearchParams(search);
  const mode = params.get('netgeoRuntime');
  const engine = params.get('netgeoEngine') ?? '';
  if (mode === 'native-remote' || mode === 'full-online') {
    const remoteOrigin = normalizeRemoteOrigin(engine);
    const allowInsecureLan = params.get('netgeoInsecureLan') === '1';
    if (!remoteOrigin || !queryEngineAllowed(remoteOrigin, page, allowInsecureLan)) return null;
    return { mode, remoteOrigin, localOrigin: '', ...(allowInsecureLan && { allowInsecureLan }) };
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
  url.searchParams.delete('netgeoInsecureLan');
  try {
    window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`);
  } catch {
    // Embedded runtimes can deny history mutation. The validated profile still applies.
  }
  return profile;
}

export async function checkRemoteEngine(origin: string, allowInsecureLan = false): Promise<string> {
  const normalized = normalizeRemoteOrigin(origin);
  if (!normalized) throw new Error('Enter a valid http:// or https:// server origin.');
  const insecure = remoteTransportError(normalized, allowInsecureLan);
  if (insecure) throw new Error(insecure);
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
    const allowInsecureLan = stored?.allowInsecureLan === true;
    const storedOrigin = normalizeRemoteOrigin(stored?.remoteOrigin ?? '') ?? '';
    const remoteOrigin = storedOrigin && !remoteTransportError(storedOrigin, allowInsecureLan) ? storedOrigin : '';
    const localOrigin = normalizeLocalOrigin(stored?.localOrigin ?? '') ?? '';
    return { mode: readsRemoteBackend(mode) && !remoteOrigin ? 'native-offline' : mode, remoteOrigin, localOrigin, ...(allowInsecureLan && { allowInsecureLan }) };
  } catch {
    return DEFAULT_PROFILE;
  }
}

export function saveRuntimeProfile(profile: RuntimeProfile): void {
  const remoteOrigin = normalizeRemoteOrigin(profile.remoteOrigin) ?? '';
  const localOrigin = profile.localOrigin?.trim() ? normalizeLocalOrigin(profile.localOrigin) : '';
  if (readsRemoteBackend(profile.mode) && !remoteOrigin) throw new Error('A valid remote server origin is required.');
  const insecure = remoteOrigin ? remoteTransportError(remoteOrigin, profile.allowInsecureLan) : null;
  if (insecure) throw new Error(insecure);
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
  if (endpoint) await checkRemoteEngine(endpoint, profile.allowInsecureLan);
  const nativeApi = typeof window !== 'undefined' ? window.pywebview?.api : undefined;
  if (nativeApi?.switch_runtime_profile) {
    await nativeApi.switch_runtime_profile(profile.mode, endpoint ?? '', profile.allowInsecureLan === true);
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

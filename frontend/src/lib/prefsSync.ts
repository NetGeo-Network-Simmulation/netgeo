/**
 * UI prefs live on the server per user; localStorage is only a cache.
 * The native app gets a new loopback port (= a new origin, empty localStorage) on every launch, so after login we pull the
 * server copy into localStorage before the shell mounts, and every later write to a synced key is pushed back (polled).
 */
import { prefsApi } from '@/api/client';

/** Pre-login / origin-bound keys (token, runtime profile) are deliberately not synced. */
export const isSyncedKey = (k: string) =>
  /^(netgeo\.(theme|onboarding\.done|lastProject|recentProjects|recentDevices|customIcons|customNos|deviceTypes)|ng\.(edgeRouting|dock\..+))$/.test(k);

let last: Record<string, string> = {};
let started = false;

function snapshot(): Record<string, string> {
  const out: Record<string, string> = {};
  for (let i = 0; i < localStorage.length; i++) {
    const k = localStorage.key(i);
    if (k && isSyncedKey(k)) out[k] = localStorage.getItem(k) ?? '';
  }
  return out;
}

/** Push what changed since the last look (a poll, so every existing localStorage writer stays untouched). */
function push() {
  const now = snapshot();
  const diff: Record<string, string | null> = {};
  for (const [k, v] of Object.entries(now)) if (last[k] !== v) diff[k] = v;
  for (const k of Object.keys(last)) if (!(k in now)) diff[k] = null;
  if (!Object.keys(diff).length) return;
  last = now;
  void prefsApi.put(diff).catch(() => { last = {}; /* retry everything on the next tick */ });
}

/** Pull the server copy into localStorage (server wins), push local-only keys up, then start mirroring writes. */
export async function hydratePrefs(): Promise<void> {
  try {
    const server = await prefsApi.get();
    for (const [k, v] of Object.entries(server)) if (isSyncedKey(k)) localStorage.setItem(k, v);
    last = Object.fromEntries(Object.entries(server).filter(([k]) => isSyncedKey(k))); // local-only keys go up on the first poll
  } catch {
    /* offline or storage blocked: run on the local cache */
  }
  if (!started) {
    started = true;
    setInterval(push, 1500);
  }
}

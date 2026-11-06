/**
 * Bearer-token holder for the authenticated session.
 *
 * Kept in its own module (not the auth store) so the REST client (client.ts)
 * and the WebSocket layer (ws.ts) can read the token and react to 401/4401
 * without importing the Zustand store — which would create an import cycle
 * (store → client → store).
 *
 * Storage: in-memory (authoritative) mirrored into localStorage with the
 * server-provided expiry. A browser asks for credentials again when that
 * period ends; closing and reopening the same official origin inside the
 * period does not create needless login prompts. The bearer is still scoped
 * by the browser's same-origin policy and removed immediately on 401/expiry.
 */
const STORAGE_KEY = 'netgeo.token';

interface StoredToken {
  value: string;
  expiresAt: number;
}

let token: string | null = readInitial();
let onUnauthorized: (() => void) | null = null;

function readInitial(): string | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const stored = JSON.parse(raw) as Partial<StoredToken>;
      if (typeof stored.value === 'string' && typeof stored.expiresAt === 'number' && stored.expiresAt > Date.now()) {
        return stored.value;
      }
      localStorage.removeItem(STORAGE_KEY);
    }
    // One-release migration: keep a still-live legacy tab session. Its JWT
    // remains authoritative and a 401 will clear it normally.
    const legacy = sessionStorage.getItem(STORAGE_KEY);
    if (legacy) sessionStorage.removeItem(STORAGE_KEY);
    return legacy;
  } catch {
    return null;
  }
}

export function getToken(): string | null {
  return token;
}

export function setToken(next: string | null, expiresInSeconds = 60 * 60): void {
  token = next;
  try {
    sessionStorage.removeItem(STORAGE_KEY);
    if (next) {
      const stored: StoredToken = {
        value: next,
        expiresAt: Date.now() + Math.max(1, expiresInSeconds) * 1000,
      };
      localStorage.setItem(STORAGE_KEY, JSON.stringify(stored));
    } else {
      localStorage.removeItem(STORAGE_KEY);
    }
  } catch {
    /* Web storage unavailable (private mode) — in-memory still works */
  }
}

/** Register the handler invoked when a 401/4401 indicates the session is dead. */
export function setUnauthorizedHandler(fn: (() => void) | null): void {
  onUnauthorized = fn;
}

/** Called by the REST client (HTTP 401) and WS layer (close 4401). */
export function notifyUnauthorized(): void {
  onUnauthorized?.();
}

let renewer: (() => Promise<boolean>) | null = null;
let renewing: Promise<boolean> | null = null;

/** Register how a dead session is renewed without credentials (native-offline
 *  re-claims its loopback session). Unset elsewhere: a 401 is final there. */
export function setSessionRenewer(fn: (() => Promise<boolean>) | null): void {
  renewer = fn;
}

/** True when a session was renewed. Concurrent callers share one attempt. */
export function renewSession(): Promise<boolean> {
  if (!renewer) return Promise.resolve(false);
  renewing ??= renewer().catch(() => false).finally(() => { renewing = null; });
  return renewing;
}

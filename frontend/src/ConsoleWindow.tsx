/**
 * Pop-out console window (`/console/<nodeId>`): just the terminal, no shell.
 * Same bundle and auth as the main app — native windows re-claim a local
 * session, browser tabs reuse the stored token.
 */
import { useEffect } from 'react';
import { ConsoleView } from '@/components/ConsolePanel';
import { useAuthStore } from '@/store/authStore';
import { useUiStore } from '@/store/uiStore';
import { applyTheme } from '@/theme/tokens';

export default function ConsoleWindow({ nodeId }: { nodeId: string }) {
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated);
  const bootstrapNativeSession = useAuthStore((s) => s.bootstrapNativeSession);
  const theme = useUiStore((s) => s.theme);
  const name = new URLSearchParams(window.location.search).get('name') ?? nodeId;

  useEffect(() => applyTheme(theme), [theme]);
  useEffect(() => {
    document.title = `${name} - NetGeo console`;
    // Not gated on window.pywebview: a pop-out window is created without a js_api, so the flag can be missing
    // there. The endpoint simply 404s outside the native app and the browser path keeps its stored token.
    if (!isAuthenticated) void bootstrapNativeSession();
  }, [name, isAuthenticated, bootstrapNativeSession]);

  if (!isAuthenticated) {
    return <p className="grid h-screen place-items-center text-sm text-fg/60">Sign in from the main NetGeo window first.</p>;
  }
  return (
    <div className="h-screen w-screen bg-panel">
      <ConsoleView nodeId={nodeId} name={name} popout />
    </div>
  );
}

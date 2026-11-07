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
  const native = 'pywebview' in window;

  useEffect(() => applyTheme(theme), [theme]);
  useEffect(() => {
    document.title = `${name} - NetGeo console`;
    if (native && !isAuthenticated) void bootstrapNativeSession();
  }, [name, native, isAuthenticated, bootstrapNativeSession]);

  if (!isAuthenticated) {
    return <p className="grid h-screen place-items-center text-sm text-fg/60">Sign in from the main NetGeo window first.</p>;
  }
  return (
    <div className="h-screen w-screen bg-panel">
      <ConsoleView nodeId={nodeId} name={name} popout />
    </div>
  );
}

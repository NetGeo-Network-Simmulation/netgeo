/**
 * Pop a device console out into its own window (`/console/<nodeId>`).
 * Browser: window.open. Native (pywebview): a real second OS window via the
 * launcher's js_api `open_console` (window.open is not honoured by the webview).
 */
export function consoleRoutePath(nodeId: string, name?: string): string {
  const qs = new URLSearchParams(window.location.search); // keeps netgeoRuntime/netgeoEngine
  if (name) qs.set('name', name);
  const q = qs.toString();
  return `/console/${encodeURIComponent(nodeId)}${q ? `?${q}` : ''}`;
}

export function consoleNodeIdFromPath(pathname: string): string | null {
  const m = /^\/console\/([^/]+)\/?$/.exec(pathname);
  return m ? decodeURIComponent(m[1]!) : null;
}

type NativeApi = { open_console?: (path: string) => Promise<unknown> | unknown };

export function popOutConsole(nodeId: string, name?: string): void {
  const path = consoleRoutePath(nodeId, name);
  const api = (window as unknown as { pywebview?: { api?: NativeApi } }).pywebview?.api;
  if (api?.open_console) void api.open_console(path);
  else window.open(path, `netgeo-console-${nodeId}`, 'popup,width=900,height=560');
}

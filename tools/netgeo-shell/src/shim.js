// Same names as launcher.py's _WindowBridge, so the frontend does not know which shell hosts it.
(() => {
  if (window.pywebview) return;
  const waiting = new Map();
  let next = 0;
  const call = (fn) => (...args) => new Promise((resolve, reject) => {
    waiting.set(++next, { resolve, reject });
    window.ipc.postMessage(JSON.stringify({ id: next, fn, args }));
  });
  Object.defineProperty(window, '__netgeoShell', { value: (id, ok, value) => {
    const w = waiting.get(id);
    waiting.delete(id);
    if (w) ok ? w.resolve(value) : w.reject(new Error(value));
  } });
  const api = {};
  for (const fn of ['minimize', 'toggle_maximize', 'close', 'begin_move', 'begin_resize', 'button_layout', 'open_console', 'switch_runtime_profile']) api[fn] = call(fn);
  api.save_pdf = async () => { window.print(); return true; }; // WebView2 has a real print dialog with Save as PDF
  window.pywebview = { api, platform: 'webview2', token: '' };
})();

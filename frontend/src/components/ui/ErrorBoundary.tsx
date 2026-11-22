import { Component, type ReactNode } from 'react';

/** Top-level render-crash net: the native window has no reload, so a throw must never leave a blank window (RC8 N01). */
export class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  componentDidCatch(error: Error) { console.error('UI render crash', error); }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div role="alert" className="flex h-screen w-screen flex-col items-center justify-center gap-3 bg-surface p-6 text-center text-fg">
        <h1 className="text-lg font-semibold">Something went wrong</h1>
        <p className="max-w-md text-sm text-fg-muted">{this.state.error.message}</p>
        <p className="text-xs text-fg-muted">Your data is saved. Reload to continue.</p>
        <button type="button" autoFocus onClick={() => window.location.reload()} className="rounded-md bg-accent px-4 py-2 text-sm font-medium text-accent-fg focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2">Reload</button>
      </div>
    );
  }
}

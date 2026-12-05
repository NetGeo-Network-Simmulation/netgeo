/**
 * RC24 T-08: a write the disk refused (permission, disk full) or the engine never answered stays on
 * screen until it is fixed: reason, what it means for the user's work, and a Retry that writes now.
 */
import { useState } from 'react';
import { AlertTriangle, Loader2, RotateCw } from 'lucide-react';
import { healthApi } from '@/api/client';
import { ENGINE_UNREACHABLE, useSaveStatus } from '@/store/saveStatusStore';
import { zc } from '@/theme/z';
import { cn } from '@/lib/cn';

export function SaveErrorBanner() {
  const error = useSaveStatus((s) => s.error);
  const [busy, setBusy] = useState(false);
  if (!error) return null;
  const engine = error === ENGINE_UNREACHABLE;
  const retry = async () => {
    setBusy(true);
    try {
      const st = await healthApi.retrySave();
      useSaveStatus.getState().setError(st.last_save_ok ? null : st.error ?? 'unknown error');
    } catch {
      /* the client interceptor already set the reason */
    } finally {
      setBusy(false);
    }
  };
  return (
    <div
      role="alert"
      data-testid="save-error-banner"
      className={cn('glass-strong fixed left-1/2 top-14 flex w-[min(44rem,calc(100vw-2rem))] -translate-x-1/2 items-start gap-2 rounded-xl border border-danger/60 px-3 py-2 text-xs shadow-glass', zc.toast)}
    >
      <AlertTriangle className="mt-0.5 size-4 shrink-0 text-danger" aria-hidden />
      <div className="min-w-0 flex-1 leading-5 text-fg/90">
        <p className="font-semibold text-danger">{engine ? 'Engine not responding' : 'Changes are not being saved to disk'}</p>
        <p>
          {engine
            ? `${error} Check that NetGeo is still running, then Retry and repeat the change.`
            : 'Your edits are kept while NetGeo stays open, but they are not on disk yet. Free disk space or fix the folder permissions, then Retry. Do not close NetGeo until this banner is gone.'}
        </p>
        {!engine && <p className="mt-0.5 break-all font-mono text-[11px] text-fg/70">{error}</p>}
      </div>
      <button
        type="button"
        onClick={() => void retry()}
        disabled={busy}
        className="flex min-h-8 shrink-0 items-center gap-1.5 rounded-lg border border-fg/20 bg-panel px-3 font-medium text-fg hover:bg-fg/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fg/60 disabled:opacity-60"
      >
        {busy ? <Loader2 className="size-3.5 animate-spin" aria-hidden /> : <RotateCw className="size-3.5" aria-hidden />} Retry
      </button>
    </div>
  );
}

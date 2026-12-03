import { useEffect, useState } from 'react';
import { AlertTriangle, X } from 'lucide-react';
import { useUiStore } from '@/store/uiStore';
import { zc } from '@/theme/z';

type ByoiIssue = 'BYOI_IMAGE_REQUIRED' | 'BYOI_ACK_REQUIRED';

const copy: Record<ByoiIssue, { title: string; body: string }> = {
  BYOI_IMAGE_REQUIRED: {
    title: 'This NOS needs an image',
    body: 'Add an image you obtained yourself in My images, then choose it for the device.',
  },
  BYOI_ACK_REQUIRED: {
    title: 'This NOS needs EULA acknowledgment',
    body: 'Review and accept the vendor EULA for your registered image before continuing.',
  },
};

export function ByoiActionNotice() {
  const [issue, setIssue] = useState<ByoiIssue | null>(null);
  const openSettings = useUiStore((state) => state.openSettings);

  useEffect(() => {
    const onRequired = (event: Event) => setIssue((event as CustomEvent<ByoiIssue>).detail);
    window.addEventListener('netgeo:byoi-required', onRequired);
    return () => window.removeEventListener('netgeo:byoi-required', onRequired);
  }, []);

  if (!issue) return null;
  return (
    <div className={`fixed bottom-16 right-4 ${zc.toast}`} role="alert">
      <div className="glass-strong flex max-w-sm items-start gap-3 rounded-xl border border-warning/40 p-4 shadow-glass-lg">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold text-fg/90">{copy[issue].title}</p>
          <p className="mt-1 text-xs leading-5 text-fg/60">{copy[issue].body}</p>
          <button
            type="button"
            onClick={() => { openSettings('nos'); setIssue(null); }}
            className="mt-3 min-h-11 rounded-md bg-accent px-3 text-xs font-medium text-accent-fg transition-colors hover:bg-accent-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fg/40"
          >
            Manage my images
          </button>
        </div>
        <button type="button" onClick={() => setIssue(null)} aria-label="Dismiss" className="grid h-11 w-11 shrink-0 place-items-center rounded-md text-fg/45 hover:bg-fg/10 hover:text-fg">
          <X className="h-4 w-4" />
        </button>
      </div>
    </div>
  );
}

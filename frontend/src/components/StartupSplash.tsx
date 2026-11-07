import { lazy, Suspense, useEffect } from 'react';

const PencilLoader = lazy(() => import('./loader/PencilLoader'));

/** Native-only launch transition. Plays the pencil loader until `ready`, then its wordmark finale, then `onDone`. */
export function StartupSplash({ ready, onDone }: { ready: boolean; onDone: () => void }) {
  // Safety net: if the loader chunk never mounts, never trap the user on the splash.
  useEffect(() => {
    if (!ready) return;
    const t = setTimeout(onDone, 4000);
    return () => clearTimeout(t);
  }, [ready, onDone]);
  return (
    <div className="relative flex h-full min-h-[360px] w-full items-center justify-center overflow-hidden bg-surface text-fg">
      <Suspense fallback={null}>
        <PencilLoader ready={ready} onDone={onDone} />
      </Suspense>
    </div>
  );
}

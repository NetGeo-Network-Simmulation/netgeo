import { LoaderCircle } from 'lucide-react';

/** Short native-only launch transition. Browser deployments keep the login page. */
export function StartupSplash() {
  return (
    <div className="relative flex h-full min-h-[360px] w-full items-center justify-center overflow-hidden bg-[#0f1115] text-white">
      <div className="absolute inset-0 opacity-60 [background:radial-gradient(circle_at_50%_42%,rgba(50,142,255,.20),transparent_36%)]" />
      <div className="relative flex w-72 flex-col items-center text-center" role="status" aria-label="Starting NetGeo">
        <div className="relative mb-7 grid h-24 w-24 place-items-center">
          <div className="absolute inset-0 rounded-full border border-sky-400/15" />
          <div className="absolute inset-2 animate-[spin_2.8s_linear_infinite] rounded-full border-2 border-transparent border-r-sky-300 border-t-sky-500" />
          <div className="absolute inset-5 animate-[spin_2s_linear_infinite_reverse] rounded-full border border-transparent border-b-cyan-300 border-l-cyan-500" />
          <span className="text-xl font-semibold tracking-[-0.05em]">NG</span>
        </div>
        <h1 className="text-lg font-semibold tracking-tight">NetGeo</h1>
        <p className="mt-1 text-xs text-white/45">Preparing your local workspace</p>
        <div className="mt-7 h-1 w-52 overflow-hidden rounded-full bg-white/10">
          <div className="h-full w-1/2 animate-[ng-startup_1.25s_ease-in-out_infinite] rounded-full bg-gradient-to-r from-sky-500 to-cyan-300" />
        </div>
        <div className="mt-3 flex items-center gap-2 text-[11px] text-white/35">
          <LoaderCircle className="h-3 w-3 animate-spin" />
          Loading device catalog and workspace
        </div>
      </div>
    </div>
  );
}

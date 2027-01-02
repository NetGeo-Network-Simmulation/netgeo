/**
 * WslEngine — Settings > Runtime on the Windows app: run the engine in the user's own Linux (WSL 2), where virtual
 * machines (QEMU, Dynamips) and containers work. Projects and account stay the same on both engines.
 */
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { wslApi, type ApiError, type WslStatus } from '@/api/client';
import { cn } from '@/lib/cn';

const btn = 'rounded-md px-3 py-1.5 text-xs font-medium transition-colors disabled:opacity-50';
const plain = `${btn} border border-fg/10 bg-fg/5 text-fg/70 hover:border-fg/40 hover:text-fg`;
const primary = `${btn} bg-accent text-accent-fg hover:bg-accent-soft`;

/** What this Linux still lacks for virtual machines, in plain words. */
export function wslGaps(s: WslStatus): string[] {
  return [
    s.problem,
    s.ready && !s.prepared && 'The NetGeo engine is not set up there yet.',
    !s.qemu && 'QEMU is not installed.',
    !s.sandbox && 'bubblewrap, which isolates a virtual machine, is not installed.',
    s.kvm === 'missing' && 'Hardware virtualisation (KVM) is not available in WSL: turn on virtualisation in the BIOS and nestedVirtualization in .wslconfig.',
    !s.dynamips && (s.manager === 'apt-get' ? 'Dynamips is not installed.'
      : 'Dynamips is not installed, and this system has no package for it: build it from github.com/GNS3/dynamips.'),
  ].filter((x): x is string => Boolean(x));
}

/** True when the install button can close at least one gap. */
export function wslFixable(s: WslStatus): boolean {
  const packages = !s.ready || !s.qemu || !s.sandbox || (!s.dynamips && s.manager === 'apt-get');
  return packages ? s.packages.length > 0 : !s.prepared;
}

export function WslEngine() {
  const queryClient = useQueryClient();
  const [picked, setPicked] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const hostQ = useQuery({
    queryKey: ['wsl'], queryFn: wslApi.host, retry: 0,
    refetchInterval: (q) => (q.state.data?.job.state === 'running' ? 1500 : false),
  });
  const host = hostQ.data;
  const name = picked ?? host?.distros.find((d) => d.default)?.name ?? host?.distros[0]?.name ?? null;
  const job = host?.job.distro === name ? host?.job : undefined;
  const statusQ = useQuery({
    queryKey: ['wsl', name, job?.state], queryFn: () => wslApi.status(name!), enabled: Boolean(name) && job?.state !== 'running', retry: 0,
  });
  const switchTo = window.pywebview?.api.switch_runtime_profile;
  if (!host?.supported || !switchTo) return null;

  const run = async (work: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (e) {
      setError((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };
  const status = statusQ.data;
  const gaps = status ? wslGaps(status) : [];

  return (
    <section aria-label="Linux engine" className="space-y-3 rounded-lg border border-fg/10 bg-fg/5 p-4">
      <div>
        <h4 className="text-sm font-medium text-fg/85">Virtual machines on Windows</h4>
        <p className="mt-0.5 text-xs text-fg/45">
          QEMU, Dynamips and containers need Linux. NetGeo can run its engine in a Linux you have in WSL; your projects and account stay the same.
        </p>
      </div>
      {host.error && <p role="alert" className="text-xs text-danger">The Linux engine did not start, so NetGeo opened with the Windows engine. {host.error}</p>}

      {host.active ? (
        <div className="flex flex-wrap items-center gap-3">
          <p className="text-xs text-fg/80">The engine runs in {host.active}.</p>
          <button type="button" className={plain} disabled={busy} onClick={() => void run(() => switchTo('native-offline', '', false))}>
            Go back to the Windows engine
          </button>
        </div>
      ) : host.distros.length === 0 ? (
        <p className="text-xs text-fg/60">No Linux was found in WSL 2. Run <code>wsl --install Ubuntu</code> in PowerShell, start it once to create your user, then open this page again.</p>
      ) : (
        <>
          <div role="radiogroup" aria-label="Linux system" className="flex flex-wrap gap-2">
            {host.distros.map((d) => (
              <button key={d.name} type="button" role="radio" aria-checked={d.name === name} disabled={busy || host.job.state === 'running'}
                onClick={() => { setPicked(d.name); setError(null); }}
                className={cn('rounded-lg border px-3 py-2 text-sm', d.name === name ? 'border-fg/40 bg-fg/10 text-fg' : 'border-fg/10 bg-fg/5 text-fg/70')}>
                {d.name}
              </button>
            ))}
          </div>
          {statusQ.isFetching && <p role="status" className="text-xs text-fg/60">Checking {name}…</p>}
          {statusQ.error && <p role="alert" className="text-xs text-danger">{(statusQ.error as unknown as ApiError).message}</p>}
          {status && !statusQ.isFetching && (gaps.length > 0
            ? <ul className="list-disc space-y-1 pl-4 text-xs text-fg/70">{gaps.map((g) => <li key={g}>{g}</li>)}</ul>
            : <p className="text-xs text-fg/80">{status.os} has everything virtual machines need.</p>)}
          {job && job.state !== 'idle' && job.log.length > 0 && (
            <div role="status" className={cn('text-xs', job.state === 'failed' ? 'text-danger' : 'text-fg/60')}>
              <p>{job.state === 'running' ? `Installing in ${job.distro}…` : job.state === 'failed' ? 'The installation stopped.' : 'Installed.'}</p>
              <p className="break-words font-mono text-[11px]">{job.log[job.log.length - 1]}</p>
            </div>
          )}
          {status && wslFixable(status) && job?.state !== 'running' && (
            <p className="text-xs text-fg/45">Installing takes a few minutes. {status.name} gets NetGeo&apos;s engine in your home folder there, and
              these packages where they are missing: {status.packages.join(', ')}{status.manager === 'apt-get' && ', dynamips'}.</p>
          )}
          <div className="flex flex-wrap gap-2">
            {status && wslFixable(status) && (
              <button type="button" className={plain} disabled={busy || job?.state === 'running'}
                onClick={() => void run(async () => { await wslApi.install(status.name); await queryClient.invalidateQueries({ queryKey: ['wsl'] }); })}>
                Install what is missing
              </button>
            )}
            {status?.ready && status.prepared && (
              <button type="button" className={primary} disabled={busy || job?.state === 'running'}
                onClick={() => void run(() => switchTo('native-wsl', status.name, false))}>
                Run the engine in {status.name}
              </button>
            )}
          </div>
          {status?.ready && status.prepared && (
            <p className="text-xs text-fg/45">NetGeo restarts. Each start gives the users of this Linux access to hardware virtualisation (/dev/kvm).</p>
          )}
        </>
      )}
      {error && <p role="alert" className="text-xs text-danger">{error}</p>}
    </section>
  );
}

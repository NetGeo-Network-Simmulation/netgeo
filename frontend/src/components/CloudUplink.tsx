/**
 * CloudUplink — properties section for a **cloud** node: binds the simulation to
 * a simulated internet, a real host ethernet adapter or the internet. Lists the NICs the backend
 * detected (`GET /api/system/interfaces`), shows live internet reachability, and
 * persists the choice on the node at `intent.uplink` ({ adapter, mode }).
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Globe, RefreshCw, Wifi, WifiOff } from 'lucide-react';
import { systemApi } from '@/api/client';
import type { HostInterface, InternetStatus, NodeModel, Uplink, UplinkMode } from '@/api/types';
import { Select } from '@/components/ui/Select';
import { InternetSimFields } from '@/components/InternetSimFields';

const MODES: { id: UplinkMode; label: string }[] = [
  { id: 'internet', label: 'Simulated' },
  { id: 'nat', label: 'NAT' },
  { id: 'bridge', label: 'Bridge' },
];

export function CloudUplink({
  node,
  patch,
}: {
  node: NodeModel;
  patch: (p: Partial<NodeModel>) => void;
}) {
  const [ifaces, setIfaces] = useState<HostInterface[] | null>(null);
  const [net, setNet] = useState<InternetStatus | null>(null);
  const [loading, setLoading] = useState(false);

  const uplink = node.intent?.uplink as Uplink | undefined;
  const uplinkRef = useRef(uplink); // the scan below may answer after the user already picked a mode
  uplinkRef.current = uplink;
  const simulated = uplink?.mode === 'internet';

  const setUplink = useCallback(
    (u: Uplink) => patch({ intent: { ...(node.intent ?? {}), uplink: u } }),
    [node.intent, patch],
  );

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [list, status] = await Promise.all([systemApi.interfaces(), systemApi.internet()]);
      setIfaces(list);
      setNet(status);
      // Auto-pick a sensible uplink the first time (primary → real/up → first); not on the temporary
      // node a placement shows until the server's copy replaces it (that one reloads and picks).
      if (!uplinkRef.current && list.length && !node.id.startsWith('tmp-node-')) {
        const pick =
          list.find((i) => i.is_primary) ??
          list.find((i) => !i.is_virtual && i.is_up) ??
          list[0];
        if (pick) setUplink({ adapter: pick.name, mode: 'nat' });
      }
    } catch {
      setIfaces([]);
    } finally {
      setLoading(false);
    }
  }, [setUplink, node.id]);

  useEffect(() => {
    void load();
    // Reload when switching to a different cloud node.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [node.id]);

  const selected = uplink?.adapter;

  return (
    <section className="space-y-2 rounded-md border border-fg/25 bg-fg/5 p-2.5">
      <div className="flex items-center justify-between">
        <h4 className="flex items-center gap-1.5 text-[11px] font-medium text-fg/60">
          <Globe className="h-3.5 w-3.5" /> {simulated ? 'Simulated internet' : 'Real-world uplink'}
        </h4>
        {!simulated && <button
          onClick={() => void load()}
          title="Re-scan adapters"
          className="grid h-6 w-6 place-items-center rounded hover:bg-fg/10"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
        </button>}
      </div>

      {/* Simulated internet, NAT or bridge */}
      <div className="space-y-1">
        <span className="text-[10px] font-medium text-fg/45">Mode</span>
        <div role="group" aria-label="Uplink mode" className="flex rounded-md border border-fg/10 bg-recess/20 p-0.5">
          {MODES.map((m) => (
            <button
              key={m.id}
              aria-pressed={uplink?.mode === m.id}
              onClick={() => setUplink({ adapter: selected ?? '', mode: m.id })}
              disabled={m.id !== 'internet' && !ifaces?.length}
              className={`flex-1 rounded px-2 py-1 text-xs ${
                uplink?.mode === m.id ? 'bg-fg/15 text-fg' : 'text-fg/60'
              } disabled:opacity-40`}
            >
              {m.label}
            </button>
          ))}
        </div>
      </div>

      {simulated ? <InternetSimFields key={node.id} node={node} patch={patch} /> : <>

      {/* Internet status */}
      <div
        className={`flex items-center gap-1.5 text-xs ${
          net?.online ? 'text-success' : 'text-warning'
        }`}
      >
        {net?.online ? <Wifi className="h-3.5 w-3.5" /> : <WifiOff className="h-3.5 w-3.5" />}
        {net == null
          ? 'Checking internet…'
          : net.online
            ? `Internet reachable, ${net.latency_ms ?? '?'} ms${net.source_ip ? `, src ${net.source_ip}` : ''}`
            : 'No internet from host'}
      </div>

      {/* Adapter selector */}
      <label className="block space-y-1">
        <span className="text-[10px] font-medium text-fg/45">
          Host adapter
        </span>
        {ifaces == null ? (
          <p className="text-xs text-fg/40">Detecting adapters…</p>
        ) : ifaces.length === 0 ? (
          <p className="text-xs text-warning">No adapters detected.</p>
        ) : (
          <Select
            aria-label="Host adapter"
            value={selected ?? ''}
            onChange={(v) => setUplink({ adapter: v, mode: uplink?.mode ?? 'nat' })}
            placeholder="Select adapter…"
            options={ifaces.map((i) => ({
              value: i.name,
              label:
                i.name +
                (i.is_primary ? ' ★' : '') +
                (i.is_virtual ? ' (virtual)' : '') +
                (i.ipv4[0] ? `, ${i.ipv4[0]}` : '') +
                (i.is_up ? '' : ', down'),
            }))}
            className="w-full"
          />
        )}
      </label>

      <p className="text-[10px] leading-snug text-fg/40">
        {uplink?.mode === 'bridge'
          ? 'Bridge is not available yet. Choose NAT for a VM, or Simulated for lab devices.'
          : 'NAT takes a VM on this cable to the real internet through this computer (Linux only). Simulated devices do not use it: choose Simulated for them.'}
      </p>
      </>}
    </section>
  );
}

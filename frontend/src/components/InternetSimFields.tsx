/** InternetSimFields — the simulated internet of a Cloud (`intent.internet`): addresses per cable, own sites, link quality. */
import { useState } from 'react';
import type { InternetSim, NodeModel } from '@/api/types';

const FIELD = 'w-full rounded-md border border-fg/10 bg-recess/20 px-2 py-1.5 text-xs text-fg/90 outline-none focus:border-fg/50';
const IPV4 = /^(25[0-5]|2[0-4]\d|1?\d?\d)(\.(25[0-5]|2[0-4]\d|1?\d?\d)){3}$/;

/** One `name address` per line; an error names the first line that is not. */
export function parseSites(text: string): { sites: Record<string, string>; error?: string } {
  const sites: Record<string, string> = {};
  for (const line of text.split('\n').map((l) => l.trim()).filter(Boolean)) {
    const [name, ip, ...rest] = line.split(/[\s=]+/);
    if (!name || !ip || rest.length || !IPV4.test(ip)) return { sites, error: `"${line}": write a name and an IPv4 address` };
    if (ip.startsWith('198.51.100.')) return { sites, error: `"${line}": 198.51.100.x is used by the cables` };
    sites[name.toLowerCase()] = ip;
  }
  return { sites };
}

export function InternetSimFields({ node, patch }: { node: NodeModel; patch: (p: Partial<NodeModel>) => void }) {
  const cfg = (node.intent?.internet ?? {}) as InternetSim;
  const [text, setText] = useState(() => Object.entries(cfg.sites ?? {}).map(([n, ip]) => `${n} ${ip}`).join('\n'));
  const [error, setError] = useState<string>();
  const set = (p: InternetSim) => patch({ intent: { ...(node.intent ?? {}), internet: { ...cfg, ...p } } });

  return (
    <div className="space-y-2">
      <p className="text-[10px] leading-snug text-fg/55">
        Lives inside the simulator and never touches this computer&apos;s network. Ping 8.8.8.8, 1.1.1.1 or example.com. A
        router on the cable needs a default route to the gateway below, and NAT for the private addresses behind it.
      </p>
      <div className="max-h-32 overflow-y-auto text-[10px] text-fg/55">
        {node.interfaces.slice(0, 64).map((i, k) => (
          <div key={i.id} className="flex justify-between gap-2">
            <span>{i.name}</span>
            <span className="tabular-nums">{i.ip?.length ? i.ip[0] : `198.51.100.${4 * k + 2}/30, gateway .${4 * k + 1}`}</span>
          </div>
        ))}
      </div>
      <p className="text-[10px] text-fg/45">Address of the device on each cable: by DHCP or by hand. DNS 192.0.2.53.</p>
      <label className="block space-y-1">
        <span className="text-[10px] font-medium text-fg/45">Your own sites (name and IPv4, one per line)</span>
        <textarea
          aria-label="Your own sites"
          rows={3}
          value={text}
          placeholder="shop.example 203.0.113.30"
          onChange={(e) => setText(e.target.value)}
          onBlur={() => {
            const r = parseSites(text);
            setError(r.error);
            if (!r.error && JSON.stringify(r.sites) !== JSON.stringify(cfg.sites ?? {})) set({ sites: r.sites });
          }}
          className={FIELD}
        />
      </label>
      {error && <p role="alert" className="text-[10px] text-danger">{error}</p>}
      <div className="grid grid-cols-2 gap-2">
        {([['latency_ms', 'Latency (ms)', 10000], ['loss_pct', 'Loss (%)', 100]] as const).map(([key, label, max]) => (
          <label key={key} className="block space-y-1">
            <span className="text-[10px] font-medium text-fg/45">{label}</span>
            <input
              type="number"
              min={0}
              max={max}
              aria-label={label}
              key={cfg[key] ?? 0}
              defaultValue={cfg[key] ?? 0}
              onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()}
              onBlur={(e) => {
                const v = Math.min(max, Math.max(0, Number(e.target.value) || 0));
                e.target.value = String(v);
                if (v !== (cfg[key] ?? 0)) set({ [key]: v });
              }}
              className={FIELD}
            />
          </label>
        ))}
      </div>
      <label className="flex items-center gap-2 text-xs text-fg/75">
        <input type="checkbox" checked={!!cfg.down} onChange={(e) => set({ down: e.target.checked })} className="h-4 w-4 accent-accent" /> Uplink down
      </label>
    </div>
  );
}

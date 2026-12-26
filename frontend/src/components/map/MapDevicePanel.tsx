/**
 * MapDevicePanel — radio and antenna of the device selected on the map. Everything the coverage layer and the link planner read is
 * edited here and saved on the device itself. Shows nothing for devices without a radio.
 */
import { useState } from 'react';
import { RadioTower, X } from 'lucide-react';
import { nodesApi } from '@/api/client';
import type { NodeModel, Radio } from '@/api/types';
import { useTopologyStore } from '@/store/topologyStore';
import { antennaHeightM } from '@/lib/antenna';

const FIELD = 'w-full rounded-md border border-fg/15 bg-panel px-2 py-1.5 font-mono text-xs text-fg outline-none focus-visible:border-fg/50 focus-visible:ring-2 focus-visible:ring-fg/40';

function Num({ label, value, min, max, step = 1, onCommit }: { label: string; value: number; min?: number; max?: number; step?: number | 'any'; onCommit: (v: number) => void }) {
  return (
    <label className="grid min-w-0 gap-0.5 text-[11px] text-fg/60">
      {label}
      <input key={value} type="number" defaultValue={value} min={min} max={max} step={step} className={FIELD}
        onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); }}
        onBlur={(e) => { const v = e.currentTarget.valueAsNumber; if (v !== value && Number.isFinite(v) && e.currentTarget.validity.valid) onCommit(v); else e.currentTarget.value = String(value); }} />
    </label>
  );
}

export function MapDevicePanel() {
  const node = useTopologyStore((s) => (s.selectedNodeId ? s.nodes.get(s.selectedNodeId) : undefined));
  const select = useTopologyStore((s) => s.select);
  const upsert = useTopologyStore((s) => s.upsertNode);
  const [error, setError] = useState('');
  const radio = node?.radio;
  if (!node || !radio || node.lat == null || node.lon == null) return null;

  const save = (patch: Partial<NodeModel>) => {
    setError('');
    nodesApi.update(node.id, patch).then(upsert, (e: { message?: string }) => setError(e.message || 'Could not save the radio.'));
  };
  const set = (patch: Partial<Radio>) => save({ radio: { ...radio, ...patch } });
  const sector = radio.azimuth_deg != null;
  return (
    <section aria-label={`Radio of ${node.name}`} className="glass-strong pointer-events-auto flex min-h-0 w-64 animate-fade-in flex-col overflow-hidden rounded-xl border border-fg/15 shadow-glass-lg">
      <div className="flex items-center gap-2 border-b border-fg/10 px-3 py-2">
        <RadioTower className="h-4 w-4 shrink-0 text-fg" aria-hidden />
        <h2 className="min-w-0 flex-1 truncate text-xs font-medium text-fg" title={node.name}>{node.name}</h2>
        <button type="button" onClick={() => select({})} aria-label="Close radio panel" className="grid h-6 w-6 place-items-center rounded text-fg/50 hover:bg-fg/10 hover:text-fg"><X className="h-3.5 w-3.5" aria-hidden /></button>
      </div>
      <div className="ng-scroll min-h-0 space-y-2.5 overflow-y-auto p-3">
        <div className="grid grid-cols-2 gap-2">
          <Num label="TX power, dBm" value={radio.tx_power_dbm} step="any" onCommit={(v) => set({ tx_power_dbm: v })} />
          <Num label="Antenna gain, dBi" value={radio.antenna_gain_dbi} step="any" onCommit={(v) => set({ antenna_gain_dbi: v })} />
          <Num label="Frequency, GHz" value={radio.frequency_ghz} min={0.1} max={100} step="any" onCommit={(v) => set({ frequency_ghz: v })} />
          <Num label="Channel, MHz" value={radio.bandwidth_mhz} min={0.1} step="any" onCommit={(v) => set({ bandwidth_mhz: v })} />
          <Num label="Height, m" value={antennaHeightM(node) ?? 6} min={0.1} step="any"
            onCommit={(v) => save({ radio: { ...radio, height_agl_m: v }, ...(node.mount?.height_agl_m != null && { mount: { ...node.mount, height_agl_m: v } }) })} />
        </div>
        <label className="flex items-center gap-2 text-xs text-fg">
          <input type="checkbox" checked={sector} onChange={(e) => set({ azimuth_deg: e.target.checked ? 0 : null })} /> Sector antenna
        </label>
        {sector ? (
          <div className="grid grid-cols-2 gap-2">
            <Num label="Azimuth, °" value={radio.azimuth_deg!} min={0} max={359} onCommit={(v) => set({ azimuth_deg: v })} />
            <Num label="Down tilt, °" value={radio.downtilt_deg ?? 0} min={-30} max={60} step="any" onCommit={(v) => set({ downtilt_deg: v })} />
            <Num label="Beam width, °" value={radio.beamwidth_deg ?? 65} min={1} max={360} step="any" onCommit={(v) => set({ beamwidth_deg: v })} />
            <Num label="Beam height, °" value={radio.beamwidth_v_deg ?? 10} min={1} max={180} step="any" onCommit={(v) => set({ beamwidth_v_deg: v })} />
          </div>
        ) : <p className="text-[11px] text-fg/60">It radiates the same in every direction.</p>}
        {error && <p role="alert" className="text-[11px] text-danger">{error}</p>}
      </div>
    </section>
  );
}

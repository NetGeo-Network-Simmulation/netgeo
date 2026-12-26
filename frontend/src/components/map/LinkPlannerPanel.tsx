/**
 * LinkPlannerPanel — one panel for "how far, what is in between, and does the radio link work" between two points,
 * sites or placed radios: an end card on each side, capacity + terrain profile with its Fresnel zone in the middle.
 * Opens once both ends are set (the Measure tool, or a click on a link line). State and requests: store/linkStore.
 */
import { useEffect, useState } from 'react';
import { AlertTriangle, ArrowLeftRight, ChevronDown, ChevronUp, Loader2, Minus, Plus, RefreshCw, Route, Save, Trash2, X } from 'lucide-react';
import { useLinkStore, type LinkEnd } from '@/store/linkStore';
import { rainRateLabel, useMapStore } from '@/store/mapStore';
import { useRfStore } from '@/store/rfStore';
import { useUiStore } from '@/store/uiStore';
import { Select } from '@/components/ui/Select';
import { cn } from '@/lib/cn';
import { zc } from '@/theme/z';
import type { PtpDirection, PtpResult } from '@/api/client';
import { ProfileChart, RuleNotice, TerrainSourceNotice, fmtKm, verdictOf } from './ProfileChart';

const FIELD = 'ng-field w-full min-w-0 rounded-md border border-fg/15 bg-fg/5 px-2 py-1 text-xs text-fg focus:border-fg/40 focus:outline-none';
const WIDTHS = [10, 20, 40, 80, 100, 160, 2160].map((w) => ({ value: String(w), label: `${w} MHz` }));
const EARTH_M = (4 / 3) * 6_371_000;

/** Antenna tilt (degrees, down is negative) from one mast top to the other, earth curvature included. */
export function tiltDeg(fromM: number, toM: number, distanceM: number): number {
  return distanceM > 0 ? (Math.atan((toM - fromM) / distanceM - distanceM / (2 * EARTH_M)) * 180) / Math.PI : 0;
}

/** Signal bar fill: 0 at the receiver's sensitivity, full 35 dB above it. */
const signalPct = (marginDb: number) => Math.max(0, Math.min(100, (marginDb / 35) * 100));
const signalColor = (marginDb: number) => (marginDb >= 20 ? 'bg-success' : marginDb >= 10 ? 'bg-warning' : 'bg-danger');

function NumberField({ label, unit, value, min, step = 1, stepper, onCommit }: {
  label: string; unit: string; value: number; min?: number; step?: number; stepper?: boolean; onCommit: (v: number) => void;
}) {
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);
  const commit = (raw: string) => {
    const n = Number(raw);
    if (raw.trim() !== '' && Number.isFinite(n) && (min === undefined || n >= min)) onCommit(n);
    else setText(String(value));
  };
  const button = (delta: number, Icon: typeof Plus) => (
    <button
      type="button"
      aria-label={`${delta > 0 ? 'Raise' : 'Lower'} ${label}`}
      onClick={() => commit(String(Math.max(min ?? -Infinity, value + delta)))}
      className="grid h-6 w-6 shrink-0 place-items-center rounded-md border border-fg/15 text-fg/70 hover:bg-fg/10 hover:text-fg"
    >
      <Icon className="h-3 w-3" />
    </button>
  );
  return (
    <label className="block min-w-0">
      <span className="text-[10px] text-fg/60">{label} ({unit})</span>
      <span className="mt-0.5 flex items-center gap-1">
        {stepper && button(-step, Minus)}
        <input
          type="text"
          inputMode="decimal"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onBlur={(e) => commit(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()}
          aria-label={`${label} (${unit})`}
          className={cn(FIELD, 'font-mono', stepper && 'text-center')}
        />
        {stepper && button(step, Plus)}
      </span>
    </label>
  );
}

const Fact = ({ label, value }: { label: string; value: string }) => (
  <div className="min-w-0">
    <p className="text-[10px] text-fg/60">{label}</p>
    <p className="truncate font-mono text-xs text-fg" title={value}>{value}</p>
  </div>
);

function EndCard({ index, end, received, azimuth, tilt }: {
  index: 0 | 1; end: LinkEnd; received?: PtpDirection | null; azimuth?: number | null; tilt: number | null;
}) {
  const patch = useLinkStore((s) => s.patchEnd);
  const setRadio = useLinkStore((s) => s.setRadio);
  const radios = useRfStore((s) => s.radios).filter((r) => r.type !== 'antenna');
  const side = index === 0 ? 'A' : 'B';
  return (
    <section aria-label={`End ${side}`} className="flex min-w-0 flex-col gap-2 rounded-lg border border-fg/10 bg-fg/[0.03] p-2.5">
      <div className="flex items-center gap-2">
        <span className="grid h-5 w-5 shrink-0 place-items-center rounded-full bg-accent text-[10px] font-bold text-accent-fg">{side}</span>
        <input value={end.name} onChange={(e) => patch(index, { name: e.target.value })} aria-label={`Name of end ${side}`} maxLength={60} className={cn(FIELD, 'font-semibold')} />
      </div>
      <p className="truncate font-mono text-[10px] text-fg/60" title="Latitude, longitude">
        {end.lat.toFixed(6)}, {end.lng.toFixed(6)}
      </p>
      <Select
        aria-label={`Radio at end ${side}`}
        value={end.radioId || 'custom'}
        onChange={(id) => setRadio(index, radios.find((r) => r.id === id) ?? null)}
        options={[{ value: 'custom', label: 'Custom radio' }, ...radios.map((r) => ({ value: r.id, label: r.eol ? `${r.name} (EOL)` : r.name }))]}
        className="w-full"
        menuPosition="top"
      />
      <div className="grid grid-cols-2 gap-2">
        <NumberField label="TX power" unit="dBm" value={end.txPowerDbm} onCommit={(v) => patch(index, { txPowerDbm: v })} />
        <NumberField label="Antenna" unit="dBi" value={end.gainDbi} onCommit={(v) => patch(index, { gainDbi: v })} />
      </div>
      <NumberField label="Height above ground" unit="m" value={end.heightM} min={0} stepper onCommit={(v) => patch(index, { heightM: v })} />
      <div className="grid grid-cols-2 gap-2">
        <Fact label="Azimuth" value={azimuth == null ? '-' : `${azimuth.toFixed(1)}°`} />
        <Fact label="Tilt" value={tilt == null ? '-' : `${tilt.toFixed(2)}°`} />
      </div>
      <div className="mt-auto">
        <div className="flex items-baseline justify-between">
          <span className="text-[10px] text-fg/60">Expected signal</span>
          <span className="font-mono text-xs font-semibold text-fg">{received ? `${received.rssi_dbm.toFixed(0)} dBm` : '-'}</span>
        </div>
        <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-fg/10">
          {received && <div className={cn('h-full rounded-full', signalColor(received.fade_margin_db))} style={{ width: `${signalPct(received.fade_margin_db)}%` }} />}
        </div>
      </div>
    </section>
  );
}

const capacity = (d: PtpDirection | null | undefined, a: LinkEnd, b: LinkEnd) =>
  d ? Math.round(Math.min(d.throughput_mbps, a.maxMbps ?? Infinity, b.maxMbps ?? Infinity)) : null;

/** Both directions of the modelled rate, capped by each radio's datasheet. Shared with the map label. */
export const capacities = (r: PtpResult | null, ends: LinkEnd[]) =>
  [capacity(r?.a_to_b, ends[0]!, ends[1]!), capacity(r?.b_to_a, ends[0]!, ends[1]!)] as const;

export function LinkPlannerPanel() {
  const { ends, freqGhz, bwMhz, modelId, result, loading, error, savedId, collapsed } = useLinkStore();
  const { setParams, swap, clear, run, save, removeSaved, setCollapsed } = useLinkStore();
  const models = useRfStore((s) => s.models);
  const busy = useRfStore((s) => s.studyBusy);
  const rainRate = useMapStore((s) => s.rainRate);
  const projectId = useUiStore((s) => s.projectId);
  const open = ends.length === 2;

  useEffect(() => {
    if (!open) return;
    void useRfStore.getState().loadModels();
    void useRfStore.getState().loadRadios();
  }, [open]);
  useEffect(() => {
    if (useLinkStore.getState().ends.length === 2 && useLinkStore.getState().result) void run();
  }, [rainRate, run]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && !(e.target as HTMLElement).closest?.('[role="listbox"],input') && clear();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, clear]);

  if (!open) return null;
  const [a, b] = ends as [LinkEnd, LinkEnd];
  const points = result?.profile?.points ?? [];
  const ground = [points[0]?.elevation_m ?? 0, points[points.length - 1]?.elevation_m ?? 0] as const;
  const top = [ground[0] + a.heightM, ground[1] + b.heightM] as const;
  const [down, up] = capacities(result, ends);
  const verdict = result && verdictOf({ losClear: result.los_clear, fresnelClear: result.fresnel_clear, marginDb: result.fade_margin_db });
  const iconButton = 'grid h-7 w-7 place-items-center rounded-md text-fg/60 hover:bg-fg/10 hover:text-fg disabled:opacity-40';

  return (
    <section
      role="region"
      aria-label="Link planner"
      data-link-planner
      className={cn('glass-strong pointer-events-auto absolute bottom-4 left-[212px] right-4 mx-auto flex max-h-[calc(100%-6rem)] max-w-[72rem] flex-col rounded-xl border border-fg/15 shadow-glass-lg animate-fade-in', zc.workspace)}
    >
      <header className="flex items-center gap-2 border-b border-fg/10 px-3 py-2">
        <Route className="h-4 w-4 shrink-0 text-fg" />
        <h2 className="truncate text-xs font-semibold text-fg">{a.name} to {b.name}</h2>
        <span className="shrink-0 font-mono text-xs text-fg/80">{result ? fmtKm(result.distance_m) : ''}</span>
        {verdict && (
          <span className={cn('flex shrink-0 items-center gap-1 text-[11px] font-medium', !result.los_clear || result.fade_margin_db < 0 ? 'text-danger' : !result.fresnel_clear ? 'text-warning' : 'text-success')}>
            <verdict.icon className="h-3.5 w-3.5" /> {verdict.label}
          </span>
        )}
        {loading && <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-fg/60" aria-label="Calculating" />}
        <div className="ml-auto flex shrink-0 items-center gap-0.5">
          <button type="button" onClick={swap} title="Swap ends" aria-label="Swap ends" className={iconButton}><ArrowLeftRight className="h-3.5 w-3.5" /></button>
          <button type="button" onClick={() => void save()} disabled={!projectId || !result || busy} title="Save this link on the map" aria-label="Save link" className={iconButton}><Save className="h-3.5 w-3.5" /></button>
          {savedId && <button type="button" onClick={() => void removeSaved()} disabled={busy} title="Delete the saved link" aria-label="Delete saved link" className={iconButton}><Trash2 className="h-3.5 w-3.5" /></button>}
          <button type="button" onClick={() => setCollapsed(!collapsed)} aria-expanded={!collapsed} title={collapsed ? 'Expand' : 'Minimize'} aria-label={collapsed ? 'Expand link planner' : 'Minimize link planner'} className={iconButton}>
            {collapsed ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
          </button>
          <button type="button" onClick={clear} title="Close" aria-label="Close link planner" className={iconButton}><X className="h-3.5 w-3.5" /></button>
        </div>
      </header>

      {!collapsed && (
        <div className="ng-scroll grid min-h-0 grid-cols-[minmax(9.5rem,13rem)_minmax(0,1fr)_minmax(9.5rem,13rem)] gap-2.5 overflow-y-auto p-2.5">
          <EndCard index={0} end={a} received={result?.b_to_a} azimuth={result?.bearing_a_to_b} tilt={result ? tiltDeg(top[0], top[1], result.distance_m) : null} />

          <div className="flex min-w-0 flex-col gap-2">
            <div className="flex flex-wrap items-end gap-x-4 gap-y-2">
              <div className="min-w-0">
                <p className="text-[10px] text-fg/60">Modelled capacity</p>
                <p className="whitespace-nowrap font-mono text-sm font-semibold text-fg" title="From the received signal and channel width, capped by each radio's datasheet">
                  {down == null || up == null ? '-' : down === up ? `${down} Mbps` : `${down} / ${up} Mbps`}
                </p>
              </div>
              <Fact label="Fade margin" value={result ? `${result.fade_margin_db.toFixed(0)} dB` : '-'} />
              <Fact label="Terrain loss" value={result ? `${(result.terrain_loss_db ?? 0).toFixed(0)} dB` : '-'} />
              <Fact label="Rain" value={rainRate > 0 ? `${rainRateLabel(rainRate)}, -${(result?.rain_fade_db ?? 0).toFixed(1)} dB` : 'Clear sky'} />
              <div className="ml-auto flex items-end gap-2">
                <div className="w-20"><NumberField label="Frequency" unit="GHz" value={freqGhz} min={0.1} onCommit={(v) => setParams({ freqGhz: v })} /></div>
                <label className="block">
                  <span className="text-[10px] text-fg/60">Channel width</span>
                  <Select aria-label="Channel width" value={String(bwMhz)} onChange={(v) => setParams({ bwMhz: Number(v) })} options={WIDTHS} className="mt-0.5 w-24" menuPosition="top" />
                </label>
                <label className="hidden xl:block">
                  <span className="text-[10px] text-fg/60">Model</span>
                  <Select aria-label="Propagation model" value={modelId} onChange={(v) => setParams({ modelId: v })} options={models.length ? models.map((m) => ({ value: m.id, label: m.name || m.id })) : [{ value: modelId, label: 'Free space' }]} className="mt-0.5 w-32" menuPosition="top" />
                </label>
              </div>
            </div>

            {error ? (
              <div className="grid flex-1 place-items-center gap-2 py-6 text-center text-xs text-fg/80">
                <AlertTriangle className="h-5 w-5 text-warning" />
                <p className="max-w-xs">{error}</p>
                <button type="button" onClick={() => void run()} className="flex items-center gap-1.5 rounded-lg border border-fg/20 px-3 py-1.5 hover:bg-fg/10"><RefreshCw className="h-3.5 w-3.5" /> Retry</button>
              </div>
            ) : result ? (
              <>
                <RuleNotice warnings={result.rule_warnings} />
                {result.profile && <TerrainSourceNotice source={result.profile.terrain_source} />}
                <ProfileChart points={points} totalDistanceM={result.distance_m} losClear={result.los_clear} fresnelClear={result.fresnel_clear} txH={a.heightM} rxH={b.heightM} freqGhz={freqGhz} fresnelBand ends={['A', 'B']} />
                <p className="text-[10px] text-fg/60">
                  {result.worst_obstruction_m > 0
                    ? `Ground rises ${result.worst_obstruction_m.toFixed(1)} m above the line of sight.`
                    : `Least clearance: ${Math.max(0, Math.round(result.min_clearance_ratio * 100))}% of the first Fresnel zone (60% is needed).`}{' '}
                  Terrain only: buildings and trees are not in the data.
                </p>
              </>
            ) : (
              <div className="grid flex-1 place-items-center py-10 text-xs text-fg/70">Reading the terrain...</div>
            )}
          </div>

          <EndCard index={1} end={b} received={result?.a_to_b} azimuth={result?.bearing_b_to_a} tilt={result ? tiltDeg(top[1], top[0], result.distance_m) : null} />
        </div>
      )}
    </section>
  );
}

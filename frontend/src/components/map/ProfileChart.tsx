/**
 * ProfileChart — self-contained inline-SVG terrain/LoS profile (no chart dep).
 *
 * Presentational only: a filled terrain silhouette with a straight TX→RX sight
 * line coloured by the backend verdict. Shared by the map's link planner
 * and the RF Planning workspace so the SVG geometry lives in exactly one place.
 * All LoS/Fresnel *verdicts* come from the server; the Fresnel zone, earth bulge and
 * obstruction marks drawn here only picture that same geometry.
 */
import { useEffect, useRef, useState } from 'react';
import { Check, Ban, AlertTriangle } from 'lucide-react';

const M = { top: 14, right: 14, bottom: 24, left: 46 };
const EFFECTIVE_EARTH_M = (4 / 3) * 6_371_000; // k = 4/3, as engine/wireless.py line_of_sight

export interface ChartPoint {
  distance_m: number;
  elevation_m: number;
}

interface Verdict {
  color: string; // status token hex (theme-independent, AA on both surfaces)
  dashed: boolean;
  label: string;
  icon: typeof Check;
}

/** `marginDb` (a budget's fade margin): a clear path whose signal is under the receiver's sensitivity is still no link. */
export function verdictOf(d: { losClear: boolean; fresnelClear: boolean; marginDb?: number }): Verdict {
  const bad = '#FF4D4F';
  if (d.losClear && (d.marginDb ?? 0) < 0) return { color: bad, dashed: false, label: 'Signal too weak', icon: Ban };
  if (!d.losClear) return { color: bad, dashed: true, label: 'Line of sight blocked', icon: Ban };
  if (!d.fresnelClear)
    return { color: '#F5A623', dashed: true, label: 'Fresnel zone obstructed', icon: AlertTriangle };
  return { color: '#27C28B', dashed: false, label: 'Line of sight clear', icon: Check };
}

export function fmtKm(m: number): string {
  const km = m / 1000;
  return km >= 10 ? `${km.toFixed(1)} km` : `${km.toFixed(2)} km`;
}

/**
 * F67 — honest terrain provenance. The backend degrades to a flat-terrain
 * profile (elevation_m=0 everywhere) when its DEM provider is unreachable, so
 * offline/homelab installs keep working — but that result must never look
 * like a real terrain measurement. A visible (not shouty) reliability notice,
 * shown wherever a `terrain_source` profile is rendered.
 */
export function TerrainSourceNotice({ source }: { source: 'dem' | 'flat_fallback' }) {
  if (source !== 'flat_fallback') return null;
  return (
    <div className="flex items-start gap-1.5 rounded-lg border border-warning/25 bg-warning/10 px-2.5 py-1.5 text-[11px] text-fg/70">
      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" />
      <span>
        Flat-terrain estimate — the elevation provider is unreachable, so this result assumes flat ground instead of real terrain.
      </span>
    </div>
  );
}

/** What the radio rules of the country say about a link. It is a warning: the plan still stands. */
export function RuleNotice({ warnings }: { warnings?: readonly string[] }) {
  if (!warnings?.length) return null;
  return (
    <div role="status" className="flex items-start gap-1.5 rounded-lg border border-warning/25 bg-warning/10 px-2.5 py-1.5 text-[11px] text-fg/70">
      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" aria-hidden />
      <ul className="min-w-0 space-y-1">{warnings.map((w) => <li key={w}>{w[0]!.toUpperCase() + w.slice(1)}</li>)}</ul>
    </div>
  );
}

export function ProfileChart({
  points,
  totalDistanceM,
  losClear,
  fresnelClear,
  txH,
  rxH,
  freqGhz,
  fresnelBand = false,
  ends = ['TX', 'RX'],
}: {
  points: ChartPoint[];
  totalDistanceM: number;
  losClear: boolean;
  fresnelClear: boolean;
  txH: number;
  rxH: number;
  /** Link frequency (GHz) — required to draw the Fresnel band. */
  freqGhz?: number;
  /** Draw the first Fresnel zone around the sight line. */
  fresnelBand?: boolean;
  /** Names at the two masts. */
  ends?: [string, string];
}) {
  // Drawn at its real pixel width, so the labels keep their size in a narrow panel instead of shrinking with the picture.
  const box = useRef<SVGSVGElement>(null);
  const [VB_W, setWidth] = useState(600);
  useEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(() => el.clientWidth > 0 && setWidth(Math.max(260, el.clientWidth)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const VB_H = VB_W < 460 ? 170 : 220;
  const PLOT_W = VB_W - M.left - M.right;
  const PLOT_H = VB_H - M.top - M.bottom;

  const total = totalDistanceM || points[points.length - 1]?.distance_m || 1;
  // Terrain as the radio path sees it: raised by the earth bulge, like the server's check. Without it a long flat link
  // showed an untouched Fresnel zone beside an "obstructed" verdict.
  const pts = points.map((p) => ({ ...p, elevation_m: p.elevation_m + (p.distance_m * Math.max(0, total - p.distance_m)) / (2 * EFFECTIVE_EARTH_M) }));

  // Antenna tops (metres ASL) anchor the sight line.
  const h1 = (pts[0]?.elevation_m ?? 0) + txH;
  const h2 = (pts[pts.length - 1]?.elevation_m ?? 0) + rxH;

  // First Fresnel zone radius r1(d) = sqrt(λ·d1·d2 / D); 60 % of it must stay clear.
  const lambda = fresnelBand && freqGhz && freqGhz > 0 ? 0.299792458 / freqGhz : 0;
  const losAt = (d: number) => h1 + (h2 - h1) * (d / total);
  const r1 = (d: number) => (lambda > 0 && d > 0 && d < total ? Math.sqrt((lambda * d * (total - d)) / total) : 0);

  const terrainVals = pts.map((p) => p.elevation_m);
  let yMin = Math.min(...terrainVals);
  let yMax = Math.max(...terrainVals, h1, h2, ...pts.map((p) => losAt(p.distance_m) + r1(p.distance_m)));
  if (yMax - yMin < 1) yMax = yMin + 1; // avoid a zero range on flat terrain
  const pad = (yMax - yMin) * 0.08;
  yMin -= pad;
  yMax += pad;

  const xOf = (d: number) => M.left + (d / total) * PLOT_W;
  const yOf = (v: number) => M.top + (1 - (v - yMin) / (yMax - yMin)) * PLOT_H;
  const baseline = M.top + PLOT_H;

  const terrainLine = pts.map((p) => `${xOf(p.distance_m).toFixed(1)},${yOf(p.elevation_m).toFixed(1)}`).join(' ');
  const terrainArea =
    `M ${xOf(0).toFixed(1)},${baseline.toFixed(1)} ` +
    `L ${terrainLine.split(' ').join(' L ')} ` +
    `L ${xOf(total).toFixed(1)},${baseline.toFixed(1)} Z`;

  const v = verdictOf({ losClear, fresnelClear });

  const zone = (part: number) => {
    const edge = (sign: number) => pts.map((p) => `${xOf(p.distance_m).toFixed(1)},${yOf(losAt(p.distance_m) + sign * part * r1(p.distance_m)).toFixed(1)}`);
    return `M ${edge(1).join(' L ')} L ${edge(-1).reverse().join(' L ')} Z`;
  };
  // Where the ground enters the 60 % zone: a dot per run, at its highest intrusion.
  const hits: ChartPoint[] = [];
  let run: ChartPoint | null = null;
  const over = (p: ChartPoint) => p.elevation_m - (losAt(p.distance_m) - 0.6 * r1(p.distance_m));
  for (const p of lambda > 0 ? pts.slice(1, -1) : []) {
    if (over(p) > 0) run = !run || over(p) > over(run) ? p : run;
    else if (run) {
      hits.push(run);
      run = null;
    }
  }
  if (run) hits.push(run);

  const yTicks = [yMin + pad, (yMin + yMax) / 2, yMax - pad];
  const xTicks = [0, total / 2, total];

  return (
    <svg
      viewBox={`0 0 ${VB_W} ${VB_H}`}
      ref={box}
      className="block w-full"
      style={{ height: VB_H }}
      role="img"
      aria-label={`Elevation profile over ${fmtKm(total)}. ${v.label}.`}
    >
      {/* Y grid + labels */}
      {yTicks.map((t) => (
        <g key={`y${t}`}>
          <line x1={M.left} x2={VB_W - M.right} y1={yOf(t)} y2={yOf(t)} className="stroke-fg/10" strokeWidth={1} />
          <text x={M.left - 6} y={yOf(t) + 3} textAnchor="end" className="fill-fg/45" style={{ fontSize: 11 }}>
            {Math.round(t)}
          </text>
        </g>
      ))}

      {/* X labels */}
      {xTicks.map((t, i) => (
        <text
          key={`x${t}`}
          x={xOf(t)}
          y={VB_H - 8}
          textAnchor={i === 0 ? 'start' : i === xTicks.length - 1 ? 'end' : 'middle'}
          className="fill-fg/45"
          style={{ fontSize: 11 }}
        >
          {fmtKm(t)}
        </text>
      ))}

      {/* Terrain silhouette */}
      <path d={terrainArea} className="fill-fg/[0.14] stroke-fg/40" strokeWidth={1.5} strokeLinejoin="round" />

      {/* First Fresnel zone (outline) and the 60 % of it that must stay clear (dashed) */}
      {lambda > 0 && (
        <g data-fresnel fill={v.color} stroke={v.color} strokeLinejoin="round">
          <path d={zone(1)} fillOpacity={0.08} strokeWidth={1} strokeOpacity={0.55} />
          <path d={zone(0.6)} fillOpacity={0.08} strokeWidth={1} strokeOpacity={0.75} strokeDasharray="4 4" />
        </g>
      )}
      {hits.map((p) => (
        <circle key={p.distance_m} data-obstruction cx={xOf(p.distance_m)} cy={yOf(p.elevation_m)} r={3.5} className="fill-warning stroke-fg/60" strokeWidth={1} />
      ))}

      {/* Antenna masts */}
      <line x1={xOf(0)} x2={xOf(0)} y1={yOf(pts[0]?.elevation_m ?? 0)} y2={yOf(h1)} stroke={v.color} strokeWidth={1.5} opacity={0.7} />
      <line x1={xOf(total)} x2={xOf(total)} y1={yOf(pts[pts.length - 1]?.elevation_m ?? 0)} y2={yOf(h2)} stroke={v.color} strokeWidth={1.5} opacity={0.7} />

      {/* Line of sight */}
      <line
        x1={xOf(0)}
        y1={yOf(h1)}
        x2={xOf(total)}
        y2={yOf(h2)}
        stroke={v.color}
        strokeWidth={2}
        strokeDasharray={v.dashed ? '7 5' : undefined}
        strokeLinecap="round"
      />

      {/* Antenna markers */}
      <circle cx={xOf(0)} cy={yOf(h1)} r={4} fill={v.color} />
      <circle cx={xOf(total)} cy={yOf(h2)} r={4} fill={v.color} />
      <text x={xOf(0) + 6} y={yOf(h1) - 6} className="fill-fg/70" style={{ fontSize: 11, fontWeight: 600 }}>{ends[0]}</text>
      <text x={xOf(total) - 6} y={yOf(h2) - 6} textAnchor="end" className="fill-fg/70" style={{ fontSize: 11, fontWeight: 600 }}>{ends[1]}</text>
    </svg>
  );
}

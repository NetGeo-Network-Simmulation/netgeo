/**
 * TelemetryPanel — the twin's "reported state" switch (NG-TW-04). On: the canvas paints each link with the
 * state pushed to `POST /api/projects/{id}/telemetry`, and links that disagree with the simulation are listed.
 */
import { Activity } from 'lucide-react';
import type { TelemetryOverlay } from '@/api/types';

export function TelemetryPanel({
  on,
  onChange,
  data,
  failed,
}: {
  on: boolean;
  onChange: (on: boolean) => void;
  data?: TelemetryOverlay;
  failed: boolean;
}) {
  const mismatches = data?.links.filter((l) => l.mismatch) ?? [];
  return (
    <div className="glass pointer-events-auto w-[272px] rounded-lg border border-fg/10 px-3 py-2 shadow-glass">
      <label className="flex cursor-pointer items-center gap-2 text-xs font-semibold text-fg/80">
        <Activity className="h-4 w-4 text-fg/60" aria-hidden />
        <span className="flex-1">Reported state</span>
        <input type="checkbox" className="h-4 w-4" checked={on} onChange={(e) => onChange(e.target.checked)} />
      </label>
      {on && (
        <div className="ng-scroll mt-2 max-h-48 space-y-1.5 overflow-y-auto border-t border-fg/10 pt-2 text-[11px] text-fg/70">
          <p>
            Shows what your own collector pushes to <code>/api/projects/{'{id}'}/telemetry</code>. NetGeo has no
            SNMP poller. Cable labels are reported state, end lights are simulated.
          </p>
          {failed && <p role="alert" className="text-danger">Could not load telemetry.</p>}
          {data && data.links.length === 0 && <p>No readings yet.</p>}
          {data && data.links.length > 0 && (
            <p className="font-medium text-fg/85">
              {mismatches.length} of {data.links.length} reported links differ from the simulation. Readings go stale
              after {Math.round(data.stale_after_s / 60)} min.
            </p>
          )}
          <ul className="space-y-1">
            {mismatches.map((l) => (
              <li key={l.link_id}>
                <span className="text-fg/85">{l.ends.map((e) => `${e.node} ${e.interface}`).join(' / ')}</span>: reported{' '}
                {l.reported}, simulated {l.simulated}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/**
 * ResultsTable — graded attempts for one activity (#22), newest first, with the
 * existing CSV export for the full record. Read-only; refetches when opened.
 */
import { useQuery } from '@tanstack/react-query';
import { Download, Loader2 } from 'lucide-react';
import { educationApi } from '@/api/client';
import { cn } from '@/lib/cn';

function fmtElapsed(s: number | null): string {
  if (s == null) return '—';
  const m = Math.floor(s / 60);
  return `${m}:${String(Math.round(s % 60)).padStart(2, '0')}`;
}

export function ResultsTable({ activityId }: { activityId: string }) {
  const { data, isLoading, isError } = useQuery({
    queryKey: ['activity-results', activityId],
    queryFn: () => educationApi.results(activityId),
  });

  return (
    <section className="border-t border-fg/10 pt-3" aria-label="Results">
      <div className="mb-2 flex items-center">
        <h3 className="text-[11px] font-medium text-fg/50">Results{data ? ` (${data.length})` : ''}</h3>
        {!!data?.length && (
          <button
            onClick={() => void educationApi.downloadResultsCsv(activityId)}
            className="ml-auto inline-flex items-center gap-1 text-[11px] text-fg/55 hover:text-fg"
          >
            <Download className="h-3 w-3" /> CSV
          </button>
        )}
      </div>
      {isLoading ? (
        <Loader2 className="h-4 w-4 animate-spin text-fg/40" />
      ) : isError ? (
        <p className="text-[11px] text-warning">Could not load results.</p>
      ) : !data?.length ? (
        <p className="text-[11px] text-fg/40">No submissions yet.</p>
      ) : (
        <table className="w-full text-[11px]">
          <thead className="text-left text-fg/70">
            <tr>
              <th className="py-1 font-medium">Student</th>
              <th className="py-1 text-right font-medium">Score</th>
              <th className="py-1 text-right font-medium">Time</th>
              <th className="py-1 text-right font-medium">Submitted</th>
            </tr>
          </thead>
          <tbody className="text-fg/80">
            {data.map((r) => (
              <tr key={r.id} className="border-t border-fg/5">
                <td className="max-w-[110px] truncate py-1" title={r.student}>{r.student}</td>
                <td className="py-1 text-right tabular-nums">{r.score_pct.toFixed(0)}%</td>
                <td className={cn('py-1 text-right tabular-nums', r.within_time === false && 'text-warning')}>
                  {fmtElapsed(r.elapsed_s)}
                </td>
                <td className="py-1 text-right text-fg/50">{new Date(r.graded_at).toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

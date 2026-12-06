/**
 * SimulationBar — transport controls for the discrete-event engine.
 * Play / pause / step / stop + speed selector. Calls the REST sim endpoints
 * and reflects optimistic state; the authoritative state arrives via sim.tick
 * events on /ws/topology.
 */
import { Pause, Play, Square, StepForward } from 'lucide-react';
import { simApi } from '@/api/client';
import { useUiStore } from '@/store/uiStore';
import { cn } from '@/lib/cn';
import { Select } from '@/components/ui/Select';
import { NOTIFY_ERROR_EVENT } from '@/components/ui/Toast';

const SPEEDS = [0.5, 1, 2, 4, 8];
const SPEED_OPTIONS = SPEEDS.map((s) => ({ value: String(s), label: `${s}×` }));

export function SimulationBar() {
  // Field selectors, not the whole store: sim.tick rewrites simTime 4x a second (F-11).
  const simState = useUiStore((s) => s.simState);
  const simSpeed = useUiStore((s) => s.simSpeed);
  const setSimState = useUiStore((s) => s.setSimState);
  const setSimSpeed = useUiStore((s) => s.setSimSpeed);
  const projectId = useUiStore((s) => s.projectId);

  const guarded = (nextState: typeof simState, fn: () => Promise<unknown>) => {
    if (!projectId) return;
    setSimState(nextState);
    void fn().catch((e: { message?: string }) => {
      setSimState('idle');
      // Play on a lab the engine cannot run says why (T-27), instead of a silent "System ready".
      window.dispatchEvent(new CustomEvent(NOTIFY_ERROR_EVENT, { detail: e?.message || 'The simulation could not start.' }));
    });
  };

  const onPlay = () =>
    // Resume a paused/stepped run; only a fresh `idle` engine is (re)started.
    guarded('running', () =>
      simState === 'idle'
        ? simApi.start({ project_id: projectId!, realtime: true })
        : simApi.resume(projectId!),
    );
  const onPause = () =>
    guarded('paused', () => simApi.pause(projectId!));
  // After a single step the engine is paused — reflect that so Play resumes.
  const onStep = () =>
    guarded('paused', () => simApi.step(projectId!));
  const onStop = () => {
    guarded('idle', () => simApi.stop(projectId!));
    useUiStore.getState().applySimTick(0); // Stop drops the lab, so the footer clock restarts at 0 (RC6 N09)
  };

  const running = simState === 'running';

  return (
    <div className="flex items-center gap-1 rounded-md border border-fg/10 bg-fg/5 px-1 py-0.5">
      <CtrlButton label={running ? 'Pause' : 'Play'} onClick={running ? onPause : onPlay} active={running}>
        {running ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
      </CtrlButton>
      {/* One step = one engine batch (128 events): between protocol timers that can be ~50 s of sim time (RC23 T-13). */}
      <CtrlButton label="Step" hint="Step: run the next 128 events, then pause. Idle protocol timers can make the clock jump tens of seconds; to go one event at a time use Step 1 event in the Event Ledger." onClick={onStep}>
        <StepForward className="h-4 w-4" />
      </CtrlButton>
      <CtrlButton label="Stop" onClick={onStop}>
        <Square className="h-4 w-4" />
      </CtrlButton>

      <Select
        aria-label="Simulation speed"
        value={String(simSpeed)}
        onChange={(v) => setSimSpeed(Number(v))}
        options={SPEED_OPTIONS}
        className="ml-1 w-16"
      />
    </div>
  );
}

function CtrlButton({
  label,
  hint,
  onClick,
  active,
  children,
}: {
  label: string;
  hint?: string;
  onClick: () => void;
  active?: boolean;
  children: React.ReactNode;
}) {
  return (
    <button
      onClick={onClick}
      aria-label={label}
      title={hint ?? label}
      className={cn(
        'grid h-7 w-7 place-items-center rounded transition-colors',
        active ? 'bg-fg/15 text-fg' : 'text-fg/80 hover:bg-fg/10',
      )}
    >
      {children}
    </button>
  );
}

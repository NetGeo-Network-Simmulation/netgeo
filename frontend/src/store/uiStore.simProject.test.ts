import { describe, expect, it } from 'vitest';
import { useUiStore } from './uiStore';

describe('simulation status belongs to the open project (RC24 T-02)', () => {
  it('switching project drops the previous run state, clock and drop counter', () => {
    const ui = useUiStore.getState();
    ui.setProject('lab-a');
    ui.applySimTick(7268, { dropped: 5 }, 'running');
    expect(useUiStore.getState()).toMatchObject({ simState: 'running', simTime: 7268 });
    useUiStore.getState().setProject('s200');
    expect(useUiStore.getState()).toMatchObject({ projectId: 's200', simState: 'idle', simTime: 0, simMetrics: null });
  });

  it('re-selecting the same project keeps its live state', () => {
    useUiStore.getState().setProject('lab-a');
    useUiStore.getState().applySimTick(12, undefined, 'running');
    useUiStore.getState().setProject('lab-a');
    expect(useUiStore.getState().simState).toBe('running');
  });
});

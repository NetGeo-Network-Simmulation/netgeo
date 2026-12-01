import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useHistoryStore } from './historyStore';
import { useTopologyStore } from './topologyStore';
import { useUiStore } from './uiStore';
import { createAnnotation } from '@/components/canvas/annotationLogic';

describe('canvas undo/redo history (F-07)', () => {
  beforeEach(() => {
    useUiStore.setState({ projectId: 'p1' });
    useHistoryStore.setState({ projectId: 'p1', past: [], future: [], busy: false });
    useTopologyStore.setState({ annotations: new Map(), annotationRevision: 0 });
  });

  it('undoes and redoes in order', async () => {
    const log: string[] = [];
    const h = useHistoryStore.getState();
    h.push('p1', { label: 'a', undo: () => void log.push('-a'), redo: () => void log.push('+a') });
    h.push('p1', { label: 'b', undo: () => void log.push('-b'), redo: () => void log.push('+b') });
    await h.undo();
    await h.undo();
    await h.redo();
    expect(log).toEqual(['-b', '-a', '+a']);
    expect(useHistoryStore.getState().past.map((e) => e.label)).toEqual(['a']);
    expect(useHistoryStore.getState().future.map((e) => e.label)).toEqual(['b']);
  });

  it('merges a burst with one key and a new edit clears redo', async () => {
    const h = useHistoryStore.getState();
    h.push('p1', { label: 'x', key: 'k', undo: () => {}, redo: () => {} });
    h.push('p1', { label: 'x', key: 'k', undo: () => {}, redo: () => {} });
    expect(useHistoryStore.getState().past).toHaveLength(1);
    await h.undo();
    h.push('p1', { label: 'y', undo: () => {}, redo: () => {} });
    expect(useHistoryStore.getState().future).toHaveLength(0);
  });

  it('drops a step that fails and reports it', async () => {
    const seen = vi.fn();
    window.addEventListener('netgeo:notify-error', seen);
    useHistoryStore.getState().push('p1', { label: 'bad', undo: () => Promise.reject(new Error('409')), redo: () => {} });
    await useHistoryStore.getState().undo();
    expect(useHistoryStore.getState().past).toHaveLength(0);
    expect(useHistoryStore.getState().future).toHaveLength(0);
    expect(seen).toHaveBeenCalled();
    window.removeEventListener('netgeo:notify-error', seen);
  });

  it('switching project clears history', () => {
    useHistoryStore.getState().push('p1', { label: 'a', undo: () => {}, redo: () => {} });
    useUiStore.setState({ projectId: 'p2' });
    expect(useHistoryStore.getState().past).toHaveLength(0);
  });

  it('annotation add / edit / delete undo back to the exact list', async () => {
    const t = useTopologyStore.getState();
    const a = createAnnotation('rectangle', 0, 0, 'r1');
    t.upsertAnnotation(a);
    useHistoryStore.setState((s) => ({ past: s.past.map((e) => ({ ...e, at: 0 })) })); // end the merge window
    t.updateAnnotation('r1', { width: 400 });
    useHistoryStore.setState((s) => ({ past: s.past.map((e) => ({ ...e, at: 0 })) }));
    t.removeAnnotation('r1');
    const h = useHistoryStore.getState();
    await h.undo();
    expect(useTopologyStore.getState().annotations.get('r1')?.width).toBe(400);
    await h.undo();
    expect(useTopologyStore.getState().annotations.get('r1')?.width).toBe(240);
    await h.undo();
    expect(useTopologyStore.getState().annotations.size).toBe(0);
    await h.redo();
    await h.redo();
    await h.redo();
    expect(useTopologyStore.getState().annotations.size).toBe(0);
  });
});

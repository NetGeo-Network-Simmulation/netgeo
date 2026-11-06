import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it, vi } from 'vitest';
import type { Topology } from '@/api/types';
import { pickProject } from '@/store/uiStore';
import { useTopologySnapshot } from './useTopologySnapshot';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

function Probe({ t, load }: { t: Topology; load: (t: Topology) => void }) {
  useTopologySnapshot(t, load);
  return null;
}

describe('useTopologySnapshot (T4)', () => {
  it('does not reload from the cache when only cables change', async () => {
    const load = vi.fn();
    const base = { nodes: [], links: [], cables: [] } as unknown as Topology;
    const root = createRoot(document.createElement('div'));
    await act(async () => root.render(<Probe t={base} load={load} />));
    await act(async () => root.render(<Probe t={{ ...base, cables: [{ id: 'c' }] } as unknown as Topology} load={load} />));
    expect(load).toHaveBeenCalledTimes(1);
    await act(async () => root.render(<Probe t={{ ...base, links: [{ id: 'l' }] } as unknown as Topology} load={load} />));
    expect(load).toHaveBeenCalledTimes(2);
  });
});

describe('pickProject (T10)', () => {
  const ps = [{ id: 'a' }, { id: 'b' }];
  it('reopens the remembered project, else the first', () => {
    expect(pickProject(ps, 'b').id).toBe('b');
    expect(pickProject(ps, 'gone').id).toBe('a');
    expect(pickProject(ps, null).id).toBe('a');
  });
});

import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it } from 'vitest';
import type { Topology } from '@/api/types';
import { TopologyThumb } from './ProjectsWorkspace';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

describe('TopologyThumb', () => {
  it('draws one dot per node and one line per resolvable link', () => {
    const iface = (id: string) => ({ id, name: id });
    const topology = {
      nodes: [
        { id: 'a', x: 0, y: 0, interfaces: [iface('a1')] },
        { id: 'b', x: 200, y: 100, interfaces: [iface('b1')] },
      ],
      links: [{ id: 'l1', a_iface: 'a1', b_iface: 'b1' }, { id: 'l2', a_iface: 'a1', b_iface: 'missing' }],
    } as unknown as Topology;
    const container = document.createElement('div');
    const root = createRoot(container);
    act(() => root.render(<TopologyThumb topology={topology} />));
    expect(container.querySelectorAll('circle')).toHaveLength(2);
    expect(container.querySelectorAll('line')).toHaveLength(1);
    act(() => root.unmount());
  });
});

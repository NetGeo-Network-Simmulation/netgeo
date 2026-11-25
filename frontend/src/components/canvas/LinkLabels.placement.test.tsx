import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { ReactFlowProvider, useStoreApi, type Edge, type InternalNode, type Node } from '@xyflow/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { placeBeside } from './labelPlacement';
import { LinkLabels } from './LinkLabels';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

vi.mock('./labelPlacement', async () => {
  const actual = await vi.importActual<typeof import('./labelPlacement')>('./labelPlacement');
  return { ...actual, placeBeside: vi.fn(actual.placeBeside) };
});

const edges = [{
  id: 'e1',
  source: 'a',
  target: 'b',
  data: { aPort: 'Gi0/1', bPort: 'Gi0/2', label: 'Ethernet' },
}] as Edge[];

const nodes = new Map([
  ['a', {
    id: 'a',
    measured: { width: 144, height: 96 },
    internals: { positionAbsolute: { x: 0, y: 0 } },
    data: { name: 'A', ip: '', gateway: '' },
    selected: false,
  }],
  ['b', {
    id: 'b',
    measured: { width: 144, height: 96 },
    internals: { positionAbsolute: { x: 320, y: 0 } },
    data: { name: 'B', ip: '', gateway: '' },
    selected: false,
  }],
]) as unknown as Map<string, InternalNode<Node>>;

let store: ReturnType<typeof useStoreApi>;

function Probe({ moving }: { moving: boolean }) {
  store = useStoreApi();
  return <LinkLabels edges={edges} activeId="e1" moving={moving} />;
}

describe('link label placement', () => {
  afterEach(() => vi.mocked(placeBeside).mockClear());

  it('recomputes once after a simulated pan settles while the portal keeps labels attached', async () => {
    const host = document.createElement('div');
    const root = createRoot(host);
    await act(async () => {
      root.render(<ReactFlowProvider><Probe moving /></ReactFlowProvider>);
    });
    await act(async () => {
      store.setState({ nodeLookup: nodes, width: 800, height: 600, transform: [0, 0, 1] });
    });
    const settledCalls = vi.mocked(placeBeside).mock.calls.length;
    expect(settledCalls).toBeGreaterThan(0);

    for (let x = 10; x <= 100; x += 10) {
      await act(async () => {
        store.setState({ transform: [x, -x, 1] });
      });
    }
    expect(vi.mocked(placeBeside)).toHaveBeenCalledTimes(settledCalls);

    await act(async () => {
      root.render(<ReactFlowProvider><Probe moving={false} /></ReactFlowProvider>);
    });
    expect(vi.mocked(placeBeside).mock.calls.length).toBeGreaterThan(settledCalls);

    act(() => root.unmount());
  });
});

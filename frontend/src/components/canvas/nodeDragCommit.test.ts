import { describe, expect, it, vi } from 'vitest';
import { commitDraggedNodePositions } from './nodeDragCommit';

describe('node drag commit', () => {
  it('commits each dragged node once on stop, including a multi-selection', async () => {
    const moveNode = vi.fn();
    const updateAnnotation = vi.fn();
    const persist = vi.fn(() => Promise.resolve());
    const onError = vi.fn();

    commitDraggedNodePositions({
      nodes: [
        { id: 'n1', position: { x: 32, y: 48 } },
        { id: 'a1', position: { x: 96, y: 128 } },
        { id: 'n2', position: { x: 160, y: 192 } },
        { id: 'n1', position: { x: 32, y: 48 } },
      ],
      annotations: new Map([['a1', {}]]),
      moveNode,
      updateAnnotation,
      persist,
      onError,
    });

    expect(moveNode.mock.calls).toEqual([
      ['n1', 32, 48],
      ['n2', 160, 192],
    ]);
    expect(updateAnnotation).toHaveBeenCalledOnce();
    expect(updateAnnotation).toHaveBeenCalledWith('a1', { x: 96, y: 128 });
    expect(persist.mock.calls).toEqual([
      ['n1', 32, 48],
      ['n2', 160, 192],
    ]);
    await Promise.resolve();
    expect(onError).not.toHaveBeenCalled();
  });
});

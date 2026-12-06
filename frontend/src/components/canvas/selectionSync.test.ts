import { describe, expect, it } from 'vitest';
import { keyboardSelectedNode } from './selectionSync';

describe('keyboardSelectedNode (T-22)', () => {
  it('follows a single device React Flow selected on its own', () => {
    expect(keyboardSelectedNode(['n1'], null)).toBe('n1');
    expect(keyboardSelectedNode(['n1'], 'n2')).toBe('n1');
  });
  it('ignores no-ops, empty and multi selections', () => {
    expect(keyboardSelectedNode(['n1'], 'n1')).toBeNull();
    expect(keyboardSelectedNode([], 'n1')).toBeNull();
    expect(keyboardSelectedNode(['a', 'b'], null)).toBeNull();
  });
});

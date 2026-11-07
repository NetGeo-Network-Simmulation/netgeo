import { describe, expect, it } from 'vitest';
import { hasUnknownPort } from './cablePorts';

describe('hasUnknownPort', () => {
  const nodes = [{ interfaces: [{ id: 'a1' }] }, { interfaces: [{ id: 'b1' }] }];
  it('is false when both ends belong to stored nodes', () => expect(hasUnknownPort(nodes, ['a1', 'b1'])).toBe(false));
  it('is true for an auto-provisioned port the store has not seen', () => expect(hasUnknownPort(nodes, ['a1', 'new-eth0'])).toBe(true));
});

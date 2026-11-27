import { describe, expect, it } from 'vitest';
import { osLabel } from './DeviceNode';

describe('osLabel (node tooltip suffix)', () => {
  it('names the operating system of hosts and servers only', () => {
    expect(osLabel({ kind: 'host', os: 'windows' })).toBe(' — Windows');
    expect(osLabel({ kind: 'server', os: 'linux' })).toBe(' — Linux');
    expect(osLabel({ kind: 'host' })).toBe('');
    expect(osLabel({ kind: 'router', os: 'linux' })).toBe('');
  });
});

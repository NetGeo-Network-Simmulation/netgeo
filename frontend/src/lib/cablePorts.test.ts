import { describe, expect, it } from 'vitest';
import type { Interface } from '@/api/types';
import { candidatePorts, sharedMedia as shared } from './cablePorts';

const port = (name: string, peer: string | null): Interface => ({
  id: `n1-${name}`, node_id: 'n1', name, type: 'eth', ip: [], mac: '', speed: 1000, mtu: 1500,
  peer_link_id: peer, admin_enabled: true, poe_enabled: false,
});

describe('candidatePorts', () => {
  it('offers to auto-provision the next ethN once every port is used (RC8 N03)', () => {
    expect(candidatePorts([], 'n1').map((p) => p.name)).toEqual(['Auto-provision eth0']);
    const ports = candidatePorts([port('eth0', 'l1')], 'n1');
    expect(ports.map((p) => p.name)).toEqual(['eth0', 'Auto-provision eth1']);
    expect(ports[1]?.id).toBe('n1');
  });

  it('lists only the real ports while one is free', () => {
    expect(candidatePorts([port('eth0', 'l1'), port('eth1', null)], 'n1').map((p) => p.name)).toEqual(['eth0', 'eth1']);
  });
});

describe('sharedMedia (link Inspector cable type, RC23 T-04)', () => {
  const port = (type: 'eth' | 'sfp' | 'gpon') => ({ id: type, node_id: 'n', name: type, type, ip: [], mac: '', speed: 1000, mtu: 1500, peer_link_id: null, admin_enabled: true }) as never;
  it('offers only media both ports take', () => {
    expect(shared(port('eth'), port('eth'))).toEqual(['cat5e', 'cat6', 'cat6a']);
    expect(shared(port('sfp'), port('gpon'))).toEqual(['smf_os2']);
    expect(shared(port('eth'), port('sfp'))).toEqual([]);
  });
});

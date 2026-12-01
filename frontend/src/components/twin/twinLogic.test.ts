import { describe, expect, it } from 'vitest';
import { deriveValidationIssues } from './twinLogic';
import type { Interface, LinkModel, NodeModel } from '@/api/types';

const iface = (id: string, peer: string | null): Interface => ({ id, node_id: 'n', name: id, type: 'eth', ip: [], mac: '', speed: 1000, mtu: 1500, peer_link_id: peer, admin_enabled: true, poe_enabled: false });
const node = (id: string, interfaces: Interface[]): NodeModel => ({ id, project_id: 'p', name: id, kind: 'router', nos: 'forgeos', mode: 'sim', x: 0, y: 0, interfaces, config_ref: null, status: 'stopped' });

describe('deriveValidationIssues (RC8 N05)', () => {
  it('flags a cabled port without IP but not the empty unlinked ones', () => {
    const nodes = [node('a', [iface('a1', 'l1'), iface('a2', null), iface('a3', null)]), node('b', [iface('b1', 'l1')])];
    const links = [{ id: 'l1', a_iface: 'a1', b_iface: 'b1' } as LinkModel];
    expect(deriveValidationIssues(nodes, links).map((i) => i.id)).toEqual(['noip:a1', 'noip:b1']);
  });

  it('does not ask layer-2 ports (switch, OLT/ONU, PON) for an address (F-23)', () => {
    const sw = { ...node('sw', [iface('s1', 'l1')]), kind: 'switch' as const };
    const olt = { ...node('olt', [{ ...iface('o1', 'l2'), type: 'gpon' as const }]), kind: 'olt' as const };
    const links = [{ id: 'l1', a_iface: 's1', b_iface: 'r1' }, { id: 'l2', a_iface: 'o1', b_iface: 'r1' }] as LinkModel[];
    expect(deriveValidationIssues([sw, olt, node('r', [iface('r1', 'l1')])], links).map((i) => i.id)).toEqual(['noip:r1']);
  });
});

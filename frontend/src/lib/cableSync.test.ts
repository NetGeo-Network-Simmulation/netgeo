import { describe, expect, it } from 'vitest';
import type { Cable, Interface, LinkModel } from '@/api/types';
import { planRePort } from './cableSync';

const port = (id: string, speed = 1000, mtu = 1500): Interface => ({
  id,
  node_id: id.split('-')[0]!,
  name: id,
  type: 'eth',
  speed,
  mtu,
  mac: '02:00:00:00:00:01',
  ip: [],
  admin_enabled: true,
  poe_enabled: false,
  peer_link_id: null,
});

const link: LinkModel = {
  id: 'link-1', project_id: 'p1', a_iface: 'a-old', b_iface: 'b-fixed',
  type: 'copper', bandwidth: 1000, delay: 1, loss: 0, mtu: 1500, status: 'up',
};

const cable: Cable = {
  id: 'cable-1', project_id: 'p1', link_id: link.id, media: 'cat6',
  length_m: 3, label: '',
};

describe('planRePort', () => {
  it('keeps the Link id and builds a reversible endpoint/cable update', () => {
    const plan = planRePort(link, 'a', port('b-fixed'), port('c-new', 10_000, 9000), 'copper', cable, 'cat6a', 5);

    expect(plan.linkId).toBe('link-1');
    expect(plan.after).toMatchObject({
      a_iface: 'c-new', b_iface: 'b-fixed', type: 'copper', bandwidth: 1000, mtu: 1500,
    });
    expect(plan.cableAfter).toEqual({ media: 'cat6a', length_m: 5 });
    expect(plan.before).toMatchObject({
      a_iface: 'a-old', b_iface: 'b-fixed', type: 'copper', bandwidth: 1000, mtu: 1500,
    });
  });
});

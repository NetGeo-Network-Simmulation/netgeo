import { afterEach, describe, expect, it, vi } from 'vitest';
import { linksApi, physicalApi } from '@/api/client';
import type { Cable, Interface, LinkModel } from '@/api/types';
import { applyRePort, planRePort, rePortErrorMessage } from './cableSync';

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

afterEach(() => vi.restoreAllMocks());

describe('planRePort', () => {
  it('keeps the Link id and builds a reversible endpoint update', () => {
    const plan = planRePort(link, 'a', port('b-fixed'), port('c-new', 10_000, 9000), cable, 3);

    expect(plan.linkId).toBe('link-1');
    expect(plan.after).toEqual({ a_iface: 'c-new', b_iface: 'b-fixed', bandwidth: 1000, mtu: 1500 });
    expect(plan.before).toEqual({ a_iface: 'a-old', b_iface: 'b-fixed', bandwidth: 1000, mtu: 1500 });
    expect(plan.cableAfter).toBeNull();
  });

  it('keeps a bandwidth and MTU the user set, and follows the ports otherwise', () => {
    const fast = port('c-new', 10_000, 9000), far = port('b-fixed', 10_000, 9000);
    expect(planRePort({ ...link, bandwidth: 10, mtu: 1400 }, 'a', far, fast, cable, 3, false, port('a-old')).after).toMatchObject({ bandwidth: 10, mtu: 1400 });
    expect(planRePort({ ...link, mtu: 9000 }, 'a', port('b-fixed'), port('c-new'), cable, 3, false, port('a-old')).after.mtu).toBe(9000);
    expect(planRePort(link, 'a', far, fast, cable, 3, false, port('a-old')).after).toMatchObject({ bandwidth: 10_000, mtu: 9000 });
  });

  it('plans a cable length update only when the run length changed', () => {
    const plan = planRePort(link, 'b', port('a-old'), port('c-new'), cable, 5, true);
    expect(plan.after.b_iface).toBe('c-new');
    expect(plan.cableAfter).toEqual({ length_m: 5, label: 'estimate' });
  });
});

describe('applyRePort', () => {
  it('moves the end with one PATCH and no delete/create, and undo PATCHes the old ifaces back', async () => {
    const plan = planRePort(link, 'a', port('b-fixed'), port('c-new'), cable, 5, true);
    const update = vi.spyOn(linksApi, 'update').mockImplementation(async (id, patch) => ({ ...link, id, ...patch }));
    const create = vi.spyOn(linksApi, 'create');
    const remove = vi.spyOn(linksApi, 'remove');
    const updateCable = vi.spyOn(physicalApi, 'updateCable').mockImplementation(async (id, patch) => ({ ...cable, id, ...patch }));
    const createCable = vi.spyOn(physicalApi, 'createCable');

    const applied = await applyRePort(plan, 'after');
    expect(update).toHaveBeenLastCalledWith('link-1', plan.after);
    expect(applied.link).toMatchObject({ id: 'link-1', a_iface: 'c-new' });
    expect(applied.cable).toMatchObject({ id: 'cable-1', length_m: 5 });

    const undone = await applyRePort(applied.undoPlan, 'before');
    expect(update).toHaveBeenLastCalledWith('link-1', plan.before);
    expect(undone.link.a_iface).toBe('a-old');
    expect(updateCable).toHaveBeenLastCalledWith('cable-1', { length_m: 3, label: '' });
    expect(undone.cable?.length_m).toBe(3);
    expect(create).not.toHaveBeenCalled();
    expect(remove).not.toHaveBeenCalled();
    expect(createCable).not.toHaveBeenCalled();
  });

  it('rejects with the backend error and touches no cable when the PATCH is refused', async () => {
    const plan = planRePort(link, 'a', port('b-fixed'), port('c-new'), cable, 5);
    vi.spyOn(linksApi, 'update').mockRejectedValue({ status: 409, code: 'port_occupied', message: 'SW2:Gi0/2 is already cabled to another link' });
    const updateCable = vi.spyOn(physicalApi, 'updateCable');
    await expect(applyRePort(plan, 'after')).rejects.toMatchObject({ code: 'port_occupied' });
    expect(updateCable).not.toHaveBeenCalled();
  });
});

describe('rePortErrorMessage', () => {
  it.each([
    ['port_not_found', /no longer exists/],
    ['same_port', /two different ports/],
    ['media_port_mismatch', /does not fit that port/],
    ['cage_mismatch', /cage/],
    ['port_occupied', /already cabled/],
  ])('explains %s in words and keeps the backend reason', (code, copy) => {
    const message = rePortErrorMessage({ status: 422, code, message: 'SW1:Gi0/1 detail' });
    expect(message).toMatch(copy);
    expect(message).toContain('SW1:Gi0/1 detail');
    expect(message).not.toBe(code);
  });

  it('falls back to the raw backend message for an unknown code', () => {
    expect(rePortErrorMessage({ status: 500, message: 'boom' })).toBe('Re-port failed: boom');
  });
});

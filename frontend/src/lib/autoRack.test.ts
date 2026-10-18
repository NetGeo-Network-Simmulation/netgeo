import { afterEach, describe, expect, it, vi } from 'vitest';
import { autoRackApi, type AutoRackPreview } from '@/api/client';
import { confirmAutoRack } from './autoRack';

const preview = (revision: string): AutoRackPreview => ({
  project_id: 'p1', revision, order: ['role', 'ru', 'id'],
  placements: [{ node_id: 'n1', name: 'SW1', kind: 'switch', rack_id: 'r1', rack: 'Rack A', ru_start: 3, ru_span: 1, watts: 120 }],
  rejected: [], capacity_violations: [], racks: [], unknown_power: [],
});

afterEach(() => vi.restoreAllMocks());

describe('confirmAutoRack', () => {
  it('confirms with the preview revision and only the placement fields the backend takes', async () => {
    const confirm = vi.spyOn(autoRackApi, 'confirm').mockResolvedValue({
      revision: 'rev-2', applied: [{ node_id: 'n1', rack_id: 'r1', ru_start: 3, ru_span: 1, site_id: null }],
    });
    const outcome = await confirmAutoRack('p1', preview('rev-1'), ['r1']);
    expect(confirm).toHaveBeenCalledWith('p1', expect.objectContaining({ revision: 'rev-1' }));
    expect(outcome).toMatchObject({ status: 'applied', applied: [{ node_id: 'n1' }] });
  });

  it('refreshes the preview and says the rack state changed on 409 stale_revision', async () => {
    vi.spyOn(autoRackApi, 'confirm').mockRejectedValue({ status: 409, code: 'stale_revision', message: 'changed' });
    const fresh = preview('rev-2');
    const refetch = vi.spyOn(autoRackApi, 'preview').mockResolvedValue(fresh);
    const outcome = await confirmAutoRack('p1', preview('rev-1'), ['r1']);
    expect(refetch).toHaveBeenCalledWith('p1', { rack_ids: ['r1'] });
    expect(outcome).toMatchObject({ status: 'refused', preview: fresh });
    expect(outcome.status === 'refused' && outcome.message).toMatch(/rack state changed/i);
  });

  it('refreshes the preview and shows the backend reason on 422 invalid_placement', async () => {
    vi.spyOn(autoRackApi, 'confirm').mockRejectedValue({ status: 422, code: 'invalid_placement', message: 'SW1 overlaps U3' });
    vi.spyOn(autoRackApi, 'preview').mockResolvedValue(preview('rev-2'));
    const outcome = await confirmAutoRack('p1', preview('rev-1'));
    expect(outcome.status === 'refused' && outcome.message).toContain('SW1 overlaps U3');
  });

  it('rethrows any other failure without refetching', async () => {
    vi.spyOn(autoRackApi, 'confirm').mockRejectedValue({ status: 500, message: 'boom' });
    const refetch = vi.spyOn(autoRackApi, 'preview');
    await expect(confirmAutoRack('p1', preview('rev-1'))).rejects.toMatchObject({ status: 500 });
    expect(refetch).not.toHaveBeenCalled();
  });
});

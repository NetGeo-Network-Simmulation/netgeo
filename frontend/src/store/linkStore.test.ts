import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { PtpRequest, RfStudy } from '@/api/client';
import type { NodeModel, Site } from '@/api/types';

const ptp = vi.hoisted(() => vi.fn());
vi.mock('@/api/client', async (load) => {
  const real = await load<typeof import('@/api/client')>();
  return { ...real, rfApi: { ...real.rfApi, ptp } };
});
const { endFromSite, freeEnd, savedLink, useLinkStore } = await import('./linkStore');
const { tiltDeg, capacities } = await import('@/components/map/LinkPlannerPanel');

const answer = (mbps: number) => ({ distance_m: 1000, a_to_b: { throughput_mbps: mbps }, b_to_a: { throughput_mbps: mbps } });

describe('link planner store', () => {
  beforeEach(() => {
    ptp.mockReset();
    useLinkStore.getState().clear();
  });

  it('asks for the link once both ends are picked, with each side\'s own radio', async () => {
    ptp.mockResolvedValue(answer(100));
    const s = useLinkStore.getState();
    s.pick({ ...freeEnd(-2.99, 104.79, 'A'), txPowerDbm: 20, heightM: 23 });
    expect(ptp).not.toHaveBeenCalled();
    s.pick({ ...freeEnd(-2.95, 104.95, 'B'), txPowerDbm: 27, heightM: 25 });
    await vi.waitFor(() => expect(useLinkStore.getState().result).not.toBeNull());
    const body = ptp.mock.calls[0]![0] as PtpRequest;
    expect(body).toMatchObject({ tx_height_m: 23, rx_height_m: 25, radio_a: { tx_power_dbm: 20 }, radio_b: { tx_power_dbm: 27 } });
  });

  it('a late answer never replaces a newer one', async () => {
    let first: (v: unknown) => void = () => {};
    ptp.mockReturnValueOnce(new Promise((r) => { first = r; })).mockResolvedValueOnce(answer(200));
    useLinkStore.getState().open(freeEnd(0, 0, 'A'), freeEnd(0, 1, 'B'));
    useLinkStore.getState().swap();
    await vi.waitFor(() => expect(useLinkStore.getState().result).not.toBeNull());
    first(answer(1));
    await Promise.resolve();
    expect(useLinkStore.getState().result?.a_to_b?.throughput_mbps).toBe(200);
  });

  it('a site uses its own mast height and the radio placed on it', () => {
    const site = { id: 's', name: 'Plaju', lat: -3, lon: 104.8, height_agl_m: 30 } as Site;
    const radio = { id: 'n', site_id: 's', name: 'AP', radio: { tx_power_dbm: 27, antenna_gain_dbi: 14, rx_sensitivity_dbm: -90, height_agl_m: 6 } } as NodeModel;
    expect(endFromSite(site, [radio])).toMatchObject({ name: 'Plaju', ref: 's', lat: -3, heightM: 30, txPowerDbm: 27, gainDbi: 14 });
    expect(endFromSite({ ...site, height_agl_m: null }, [])).toMatchObject({ heightM: 15 });
  });

  it('only reopens studies it saved itself', () => {
    const ends = [freeEnd(0, 0, 'A'), freeEnd(0, 1, 'B')];
    expect(savedLink({ kind: 'ptp', request: { ends } } as unknown as RfStudy)).not.toBeNull();
    expect(savedLink({ kind: 'ptp', request: { a_lat: 0 } } as unknown as RfStudy)).toBeNull();
    expect(savedLink({ kind: 'ptmp', request: { ends } } as unknown as RfStudy)).toBeNull();
  });

  it('capacity stops at the datasheet, tilt points down over distance', () => {
    const ends = [{ ...freeEnd(0, 0, 'A'), maxMbps: 450 }, freeEnd(0, 1, 'B')];
    expect(capacities(answer(800) as never, ends)).toEqual([450, 450]);
    expect(tiltDeg(30, 30, 18_000)).toBeLessThan(0);
    expect(tiltDeg(10, 110, 1000)).toBeCloseTo(5.71, 1);
  });
});

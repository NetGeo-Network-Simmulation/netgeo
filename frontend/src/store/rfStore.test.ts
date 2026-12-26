import { beforeEach, describe, expect, it, vi } from 'vitest';
import { rfApi, type PtpResult } from '@/api/client';
import type { NodeModel } from '@/api/types';
import { useRfStore } from './rfStore';
import { useTopologyStore } from './topologyStore';

const node = (id: string, lon: number, radio: object) => ({ id, name: id, kind: 'ap', lat: -6.2, lon, interfaces: [], radio }) as unknown as NodeModel;

describe('point to point planning', () => {
  beforeEach(() => {
    useTopologyStore.setState({ nodes: new Map([
      ['a', node('a', 106.8, { tx_power_dbm: 20, frequency_ghz: 5.775, antenna_gain_dbi: 16, bandwidth_mhz: 20, rx_sensitivity_dbm: -90, misc_loss_db: 0, max_range_m: null, height_agl_m: 30 })],
      ['b', node('b', 106.85, { tx_power_dbm: 18, frequency_ghz: 5.775, antenna_gain_dbi: 24, bandwidth_mhz: 20, rx_sensitivity_dbm: -88, misc_loss_db: 0, max_range_m: null, height_agl_m: 12 })],
    ]) });
    useRfStore.setState({ aId: 'a', bId: 'b', bwMhz: 20, result: null });
  });
  it('uses the radio of each end, and asks again when the channel width changes', async () => {
    const ptp = vi.spyOn(rfApi, 'ptp').mockResolvedValue({ rule_warnings: [] } as unknown as PtpResult);
    await useRfStore.getState().calculate();
    expect(ptp.mock.calls[0]![0]).toMatchObject({ tx_gain_dbi: 16, rx_gain_dbi: 24, tx_height_m: 30, rx_height_m: 12, rx_sensitivity_dbm: -88,
      radio_a: { tx_power_dbm: 20, gain_dbi: 16, bandwidth_mhz: 20, sensitivity_dbm: -90 }, radio_b: { tx_power_dbm: 18, gain_dbi: 24, bandwidth_mhz: 20 } });
    useRfStore.getState().setBw(40);
    expect(ptp).toHaveBeenCalledTimes(2);
    expect(ptp.mock.calls[1]![0].radio_a).toMatchObject({ bandwidth_mhz: 40 });
  });
});

import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { nodesApi } from '@/api/client';
import type { NodeModel } from '@/api/types';
import { antennaHeightM } from '@/lib/antenna';
import { useTopologyStore } from '@/store/topologyStore';
import { MapDevicePanel } from './MapDevicePanel';

const radio = { tx_power_dbm: 27, frequency_ghz: 1.8, antenna_gain_dbi: 17, bandwidth_mhz: 20, rx_sensitivity_dbm: -90, misc_loss_db: 2, max_range_m: null, height_agl_m: 6 };
const tower = { id: 't', name: 'TWR-1', kind: 'ap', lat: -6.2, lon: 106.8, interfaces: [], radio, mount: { type: 'pole', height_agl_m: 42 } } as unknown as NodeModel;

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

describe('radio panel on the map', () => {
  const container = document.createElement('div');
  document.body.append(container);
  const root = createRoot(container);
  const show = (node: NodeModel) => act(async () => { useTopologyStore.setState({ nodes: new Map([['t', node]]), selectedNodeId: 't' }); root.render(<MapDevicePanel />); });
  const field = (label: string) => [...container.querySelectorAll('label')].find((l) => l.textContent!.trim() === label)?.querySelector('input');
  const update = vi.spyOn(nodesApi, 'update');
  beforeEach(() => { update.mockReset().mockResolvedValue(tower); });

  it('has one antenna height for the tower in 3D and the map', async () => {
    await show(tower);
    const height = field('Height, m')!;
    expect(height.value).toBe('42');
    expect(antennaHeightM({ mount: null, radio })).toBe(6);
    await act(async () => { height.focus(); height.value = '50'; height.blur(); });
    expect(update).toHaveBeenCalledWith('t', { radio: { ...radio, height_agl_m: 50 }, mount: { type: 'pole', height_agl_m: 50 } });
  });
  it('turns the antenna into a sector', async () => {
    await show(tower);
    expect(field('Azimuth, °')).toBeUndefined();
    await act(async () => { field('Sector antenna')!.click(); });
    expect(update).toHaveBeenLastCalledWith('t', { radio: { ...radio, azimuth_deg: 0 } });
    await show({ ...tower, radio: { ...radio, azimuth_deg: 120 } } as unknown as NodeModel);
    expect(field('Azimuth, °')!.value).toBe('120');
  });
  it('stays away from devices without a radio', async () => {
    await show({ ...tower, radio: undefined } as unknown as NodeModel);
    expect(container.innerHTML).toBe('');
  });
});

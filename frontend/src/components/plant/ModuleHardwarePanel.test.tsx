import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { deviceTypesApi, modulesApi, type CompatibleModule, type DeviceType, type ModuleType, type NodeModuleState, type RackPowerReport } from '@/api/client';
import type { NodeModel, Rack } from '@/api/types';
import { ModuleHardwarePanel } from './ModuleHardwarePanel';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | undefined;
let container: HTMLDivElement | undefined;

const node: NodeModel = {
  id: 'node-1', project_id: 'project-1', name: 'Core switch', kind: 'switch', nos: 'ios', mode: 'sim',
  x: 0, y: 0, interfaces: [], config_ref: null, status: 'stopped', rack_id: 'rack-1', ru_start: 1,
  device_type_id: 'cisco-c9300-48p-access',
};
const rack: Rack = { id: 'rack-1', project_id: 'project-1', site_id: 'site-1', name: 'Rack A', ru_height: 42 };
const device: DeviceType = {
  id: 'cisco-c9300-48p-access', name: 'Cisco C9300-48P', category: 'switch', description: '', builtin: false,
  slots: [
    { id: 'nm', slot_type: 'network-module', accepts: ['netmodule'], form_factor: 'C9300-NM', position: 'rear' },
    { id: 'psu1', slot_type: 'psu', accepts: ['psu'], position: 'rear' },
    { id: 'fan1', slot_type: 'fan', accepts: ['fan'], position: 'rear' },
  ],
};
const nm8: ModuleType = { part: 'C9300-NM-8X', display_name: 'Cisco C9300-NM-8X', vendor: 'Cisco', category: 'netmodule', form_factor: 'C9300-NM', width: 'full', consumes: 1, ports: [{ count: 8, type: 'sfp+', speed_mbps: 10000 }], field_provenance: {} };
const nm2q: ModuleType = { ...nm8, part: 'C9300-NM-2Q', display_name: 'Cisco C9300-NM-2Q', ports: [{ count: 2, type: 'qsfp', speed_mbps: 40000 }] };
const optic: ModuleType = { part: 'S+85DLC03D', display_name: 'MikroTik S+85DLC03D', vendor: 'MikroTik', category: 'transceiver', form_factor: 'sfp+', width: 'full', consumes: 1, speed_mbps: 10000, ports: [], field_provenance: {}, pmd: '10GBASE-SR' };
const nic: ModuleType = { part: '7XC7A05523', display_name: 'ThinkSystem 2-port 100GbE OCP', vendor: 'Lenovo', category: 'nic-ocp', form_factor: 'ocp3', width: 'full', consumes: 1, lanes: 16, ports: [{ count: 2, type: 'qsfp', speed_mbps: 100000 }], field_provenance: {} };

const power: RackPowerReport = {
  rack_id: rack.id, rack: rack.name, node_count: 1,
  totals: { typical_w: 110, max_w: 310, typical_btu_h: 375.3, max_btu_h: 1057.7, psu_capacity_w: 715 },
  redundancy: { redundant: 0, 'non-redundant': 1, insufficient: 0, unknown: 0, unmodeled: 0 },
  nodes: [],
  unknown: [{ node_id: node.id, node: node.name, item: 'C9300-NM-8X', field: 'typical_w', reason: 'not-published' }],
  unknown_count: 1,
};

async function renderPanel(overrides?: { node?: NodeModel; device?: DeviceType; state?: NodeModuleState; compatible?: CompatibleModule[] }) {
  const state: NodeModuleState = overrides?.state ?? {
    slots: [
      { ...device.slots![0]!, state: 'installed', part: 'C9300-NM-8X' },
      { ...device.slots![1]!, state: 'installed', part: 'PWR-C1-715WAC-P' },
      { ...device.slots![2]!, state: 'installed', part: 'C9300-FAN-3' },
    ],
    cages: [], installed_modules: [], warnings: [],
  };
  vi.spyOn(modulesApi, 'list').mockResolvedValue([nm8, nm2q, optic, nic]);
  vi.spyOn(deviceTypesApi, 'compatibleModules').mockResolvedValue([{ module: nm2q, ok: true }]);
  vi.spyOn(modulesApi, 'state').mockResolvedValue(state);
  vi.spyOn(modulesApi, 'compatible').mockResolvedValue(overrides?.compatible ?? [{ module: nm2q, ok: true }]);
  vi.spyOn(modulesApi, 'rackPower').mockResolvedValue(power);
  vi.spyOn(modulesApi, 'install').mockResolvedValue({ node: overrides?.node ?? node, modules: state });
  vi.spyOn(modulesApi, 'remove').mockResolvedValue({ node: overrides?.node ?? node, modules: state });

  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    root!.render(<QueryClientProvider client={client}><ModuleHardwarePanel node={overrides?.node ?? node} deviceType={overrides?.device ?? device} racks={[rack]} projectId="project-1" onClose={() => {}} /></QueryClientProvider>);
  });
}

function button(text: string) {
  return Array.from(container!.querySelectorAll('button')).find((item) => item.textContent?.includes(text)) as HTMLButtonElement;
}

async function waitForText(text: string) {
  // React batches updates until act() exits, so a waitFor *inside* act never
  // sees React Query's resolved state. Poll outside, flushing via small acts.
  await vi.waitFor(async () => {
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
    expect(container!.textContent).toContain(text);
  });
}

afterEach(() => {
  if (root) act(() => root!.unmount());
  container?.remove();
  root = undefined;
  container = undefined;
  vi.restoreAllMocks();
});

describe('ModuleHardwarePanel', () => {
  it('asks the server which parts fit each slot of the device type before a slot is chosen', async () => {
    await renderPanel();
    await waitForText('Pilih slot atau cage');
    expect(deviceTypesApi.compatibleModules).toHaveBeenCalledWith('cisco-c9300-48p-access', { slot_id: 'nm' });
    expect(deviceTypesApi.compatibleModules).toHaveBeenCalledWith('cisco-c9300-48p-access', { slot_id: 'psu1' });
    expect(container!.textContent).toContain('Cisco C9300-NM-2Q');
  });

  it('shows C9300 network, PSU and fan slots and can swap NM-8X for NM-2Q', async () => {
    await renderPanel();
    await waitForText('C9300-NM-8X');
    expect(container!.textContent).toContain('psu1');
    expect(container!.textContent).toContain('fan1');
    expect(container!.textContent).toContain('8× sfp+ 10G');

    await act(async () => { button('C9300-NM-8X').click(); });
    await waitForText('C9300-NM-2Q');
    expect(container!.textContent).toContain('2× qsfp 40G');
    await act(async () => { button('Install').click(); await Promise.resolve(); });
    expect(modulesApi.install).toHaveBeenCalledWith(node.id, { part: 'C9300-NM-2Q', slot_id: 'nm' });
  });

  it('sends one install for a double click and keeps the success message (no stale "already holds")', async () => {
    await renderPanel();
    await waitForText('C9300-NM-8X');
    await act(async () => { button('C9300-NM-8X').click(); });
    await waitForText('C9300-NM-2Q');
    vi.mocked(modulesApi.install).mockClear();
    await act(async () => { const b = button('Install'); b.click(); b.click(); await Promise.resolve(); });
    await waitForText('Hardware terpasang');
    expect(modulesApi.install).toHaveBeenCalledTimes(1);
  });

  it('shows a MikroTik optic in its SFP+ cage and reports incompatible vendor locking', async () => {
    const state: NodeModuleState = { slots: [], cages: [{ port: 'sfp-sfpplus1', cage: 'sfp+', speed_mbps: 10000, max_speed_mbps: 10000, part: 'S+85DLC03D' }], installed_modules: [], warnings: [] };
    await renderPanel({ state, compatible: [{ module: optic, ok: false, code: 'host_incompatible', reason: 'Cisco-coded optic is not listed for MikroTik CCR2116' }] });
    await waitForText('S+85DLC03D');
    expect(container!.textContent).toContain('10GBASE-SR');
    await act(async () => { button('S+85DLC03D').click(); });
    await waitForText('Cisco-coded optic is not listed for MikroTik CCR2116');
    expect(button('Install').disabled).toBe(true);
  });

  it('places a server NIC into OCP and makes unknown watts explicit', async () => {
    const serverNode = { ...node, id: 'server-1', name: 'Compute 1', kind: 'server' as const, device_type_id: 'lenovo-sr650-v4' };
    const serverDevice = { ...device, id: 'lenovo-sr650-v4', name: 'Lenovo SR650 V4', slots: [{ id: 'ocp0', slot_type: 'ocp3', accepts: ['nic-ocp'], form_factor: 'ocp3', lanes: 16, position: 'rear' as const }] };
    const state: NodeModuleState = { slots: [{ ...serverDevice.slots[0]!, state: 'empty' }], cages: [], installed_modules: [], warnings: [] };
    await renderPanel({ node: serverNode, device: serverDevice, state, compatible: [{ module: nic, ok: true }] });
    await waitForText('Drop module here');
    await act(async () => { button('Drop module here').click(); });
    await waitForText('ThinkSystem 2-port 100GbE OCP');
    expect(container!.textContent).toContain('1 wattage figures unknown (not zero)');
    await act(async () => { button('Install').click(); await Promise.resolve(); });
    expect(modulesApi.install).toHaveBeenCalledWith(serverNode.id, { part: nic.part, slot_id: 'ocp0' });
  });
});

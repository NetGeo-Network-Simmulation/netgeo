import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { modulesApi, type CompatibleModule, type DeviceType, type ModuleType, type NodeModuleState, type RackPowerReport } from '@/api/client';
import type { NodeModel, Rack } from '@/api/types';
import { HARDWARE_PANEL_WIDTH, ModuleHardwarePanel, slotLabel } from './ModuleHardwarePanel';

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
  it('stands on the right as a narrow list, beside the racks', async () => {
    await renderPanel();
    const panel = container!.querySelector('aside[aria-label="Device physical hardware"]') as HTMLElement;
    expect(panel.hasAttribute('data-occupant')).toBe(true);
    expect(panel.className).toContain('right-3');
    expect(panel.style.width).toBe(`${HARDWARE_PANEL_WIDTH}px`);
    expect(HARDWARE_PANEL_WIDTH).toBeLessThanOrEqual(400);
  });

  it('names bays in plain words', () => {
    expect(['psu2', 'fan1', 'nm', 'svc12', 'fabric-b', 'r4s1'].map(slotLabel)).toEqual(['Power supply 2', 'Fan 1', 'Network module', 'Service slot 12', 'Fabric card B', 'R4S1']);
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
    await act(async () => { button('Replace').click(); await Promise.resolve(); });
    expect(modulesApi.install).toHaveBeenCalledWith(node.id, { part: 'C9300-NM-2Q', slot_id: 'nm', replace: true });
  });

  it('sends one install for a double click and keeps the success message (no stale "already holds")', async () => {
    await renderPanel();
    await waitForText('C9300-NM-8X');
    await act(async () => { button('C9300-NM-8X').click(); });
    await waitForText('C9300-NM-2Q');
    vi.mocked(modulesApi.install).mockClear();
    await act(async () => { const b = button('Replace'); b.click(); b.click(); await Promise.resolve(); });
    await waitForText('Cisco C9300-NM-2Q installed.');
    expect(modulesApi.install).toHaveBeenCalledTimes(1);
  });

  it('shows a MikroTik optic in its SFP+ cage and reports incompatible vendor locking', async () => {
    const state: NodeModuleState = { slots: [], cages: [{ port: 'sfp-sfpplus1', cage: 'sfp+', speed_mbps: 10000, max_speed_mbps: 10000, part: 'S+85DLC03D' }], installed_modules: [], warnings: [] };
    await renderPanel({ state, compatible: [{ module: optic, ok: false, code: 'host_incompatible', reason: 'Cisco-coded optic is not listed for MikroTik CCR2116' }] });
    await waitForText('1 of 1 filled');
    await act(async () => { (container!.querySelector('[aria-label="sfp-sfpplus1, S+85DLC03D"]') as HTMLButtonElement).click(); });
    await waitForText('Cisco-coded optic is not listed for MikroTik CCR2116');
    expect(container!.textContent).toContain('10GBASE-SR');
    expect(button('Replace').disabled).toBe(true);
  });

  it('a PSU bay lists only fitting parts, own vendor first; other vendors\' locked PSUs need "Show all" (RC4 F15)', async () => {
    const psu = (part: string, vendor: string): ModuleType => ({ part, display_name: `${vendor} ${part}`, vendor, category: 'psu', form_factor: 'psu', width: 'full', consumes: 1, ports: [], field_provenance: {} });
    await renderPanel({ device: { ...device, vendor: 'Cisco' }, compatible: [
      { module: psu('HW-PAC600', 'Huawei'), ok: false, code: 'host_incompatible', reason: 'HW-PAC600 is not listed for Cisco Catalyst 9300-48P' },
      { module: psu('NEUTRAL-1', ''), ok: true },
      { module: psu('PWR-C1-1100WAC-P', 'Cisco'), ok: true },
    ] });
    await waitForText('PWR-C1-715WAC-P');
    await act(async () => { button('PWR-C1-715WAC-P').click(); });
    await waitForText('PWR-C1-1100WAC-P');
    const text = container!.textContent!;
    expect(text).not.toContain('HW-PAC600');
    expect(text.indexOf('PWR-C1-1100WAC-P')).toBeLessThan(text.indexOf('NEUTRAL-1'));
    expect(text).toContain('+1 hidden');
  });

  it('asks before replacing the only power supply, not before replacing one of two', async () => {
    const psu: ModuleType = { ...nm8, part: 'PWR-C1-1100WAC-P', display_name: 'Cisco 1100 W', category: 'psu', ports: [] };
    const base: NodeModuleState = { slots: [{ ...device.slots![1]!, state: 'installed', part: 'PWR-C1-715WAC-P' }], cages: [], installed_modules: [], warnings: [] };
    const health = { psu_state: 'degraded', powered: true, psu_bays: 2, fans_installed: 0, fans_required: 0 };
    await renderPanel({ state: { ...base, power: { ...health, psu_installed: 1 } } as unknown as NodeModuleState, compatible: [{ module: psu, ok: true }] });
    await waitForText('PWR-C1-715WAC-P');
    await act(async () => { button('PWR-C1-715WAC-P').click(); });
    await waitForText('Cisco 1100 W');
    await act(async () => { button('Replace').click(); });
    expect(modulesApi.install).not.toHaveBeenCalled();
    expect(document.body.textContent).toContain('It is the only power supply');
  });

  it('asks before pulling a PSU and only removes on confirm (RC4 F22)', async () => {
    await renderPanel();
    await waitForText('PWR-C1-715WAC-P');
    await act(async () => { button('PWR-C1-715WAC-P').click(); });
    const trash = container!.querySelector('[aria-label="Remove PWR-C1-715WAC-P"]') as HTMLElement;
    await act(async () => { trash.click(); });
    expect(modulesApi.remove).not.toHaveBeenCalled();
    expect(document.body.textContent).toContain('Removing a power supply can power the device off');
    const confirm = Array.from(document.body.querySelectorAll('button')).find((b) => b.textContent === 'Remove')!;
    await act(async () => { confirm.click(); await Promise.resolve(); });
    expect(modulesApi.remove).toHaveBeenCalledWith(node.id, { slot_id: 'psu1' });
  });

  it('places a server NIC into OCP and makes unknown watts explicit', async () => {
    const serverNode = { ...node, id: 'server-1', name: 'Compute 1', kind: 'server' as const, device_type_id: 'lenovo-sr650-v4' };
    const serverDevice = { ...device, id: 'lenovo-sr650-v4', name: 'Lenovo SR650 V4', slots: [{ id: 'ocp0', slot_type: 'ocp3', accepts: ['nic-ocp'], form_factor: 'ocp3', lanes: 16, position: 'rear' as const }] };
    const state: NodeModuleState = { slots: [{ ...serverDevice.slots[0]!, state: 'empty' }], cages: [], installed_modules: [], warnings: [] };
    await renderPanel({ node: serverNode, device: serverDevice, state, compatible: [{ module: nic, ok: true }] });
    await waitForText('OCP network card 0');
    await act(async () => { button('OCP network card 0').click(); });
    await waitForText('ThinkSystem 2-port 100GbE OCP');
    expect(container!.textContent).toContain('1 wattage figures unknown (not zero)');
    await act(async () => { button('Install').click(); await Promise.resolve(); });
    expect(modulesApi.install).toHaveBeenCalledWith(serverNode.id, { part: nic.part, slot_id: 'ocp0' });
  });
});

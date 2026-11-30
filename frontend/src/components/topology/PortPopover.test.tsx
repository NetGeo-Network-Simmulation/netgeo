import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Interface, NodeModel } from '@/api/types';
import { PortPopover } from './PortPopover';
import { useTopologyStore } from '@/store/topologyStore';

function iface(id: string, type: Interface['type'], peer_link_id: string | null = null): Interface {
  return { id, node_id: 'n', name: id, type, ip: [], mac: '', speed: 1000, mtu: 1500, peer_link_id, admin_enabled: true, poe_enabled: false };
}

const node = (interfaces: Interface[]): NodeModel => ({
  id: 'n2', project_id: 'p', name: 'Access switch', kind: 'switch', nos: 'forgeos', mode: 'sim', x: 0, y: 0,
  interfaces, config_ref: null, status: 'running',
});

let root: Root | undefined;
let host: HTMLDivElement | undefined;
afterEach(() => {
  if (root) act(() => root!.unmount());
  host?.remove();
  root = undefined;
  host = undefined;
});

describe('PortPopover', () => {
  it('Esc cancels the picker (R14)', () => {
    host = document.createElement('div');
    document.body.append(host);
    root = createRoot(host);
    const close = vi.fn();
    act(() => root!.render(<PortPopover node={node([iface('eth1', 'eth')])} choice="cat6" onPick={() => {}} onClose={close} />));
    act(() => { window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })); });
    expect(close).toHaveBeenCalledTimes(1);
  });
  it('shows availability and rejects used or media-incompatible ports with reasons', () => {
    host = document.createElement('div');
    document.body.append(host);
    root = createRoot(host);
    const pick = vi.fn();
    act(() => root!.render(<PortPopover node={node([iface('eth1', 'eth'), iface('sfp1', 'sfp'), iface('eth2', 'eth', 'link-7')])} source={iface('source', 'eth')} choice="cat6" onPick={pick} onClose={() => {}} />));
    const buttons = [...host.querySelectorAll('button')];
    expect(host.textContent).toContain('Used by link to another device');
    expect(host.textContent).toContain('do not share cat6');
    expect(buttons.find((button) => button.textContent?.includes('eth1'))?.disabled).toBe(false);
    expect(buttons.find((button) => button.textContent?.includes('sfp1'))?.disabled).toBe(true);
    expect(buttons.find((button) => button.textContent?.includes('eth2'))?.disabled).toBe(true);
    act(() => buttons.find((button) => button.textContent?.includes('eth1'))!.click());
    expect(pick).toHaveBeenCalledWith(expect.objectContaining({ id: 'eth1' }));
  });
  it('names the peer device and port instead of the link id (N07)', () => {
    const peer = { ...node([iface('p-eth1', 'eth')]), id: 'n1', name: 'CCR2004', interfaces: [{ ...iface('p-eth1', 'eth'), name: 'ether1' }] };
    useTopologyStore.setState({ nodes: new Map([['n1', peer]]), links: new Map([['link-7', { id: 'link-7', project_id: 'p', a_iface: 'p-eth1', b_iface: 'eth2', type: 'eth', bandwidth: 1000, delay: 0, loss: 0, mtu: 1500 } as never]]) });
    host = document.createElement('div');
    document.body.append(host);
    root = createRoot(host);
    act(() => root!.render(<PortPopover node={node([iface('eth2', 'eth', 'link-7')])} source={iface('source', 'eth')} choice="cat6" onPick={() => {}} onClose={() => {}} />));
    expect(host.textContent).toContain('Used by link to CCR2004 ether1');
    useTopologyStore.setState({ nodes: new Map(), links: new Map() });
  });
  it('hides an unused combo-port -sfp twin next to its copper base (R19-13)', () => {
    host = document.createElement('div');
    document.body.append(host);
    root = createRoot(host);
    act(() => root!.render(<PortPopover node={node([iface('Gi0/0/1', 'eth'), iface('Gi0/0/1-sfp', 'sfp'), iface('Gi0/0/2', 'eth')])} choice="auto" onPick={() => {}} onClose={() => {}} />));
    expect(host.textContent).toContain('Gi0/0/1');
    expect(host.textContent).not.toContain('Gi0/0/1-sfp');
  });
  it('hides a combo twin whose copper base has another speed name (C8235, R19-13)', () => {
    host = document.createElement('div');
    document.body.append(host);
    root = createRoot(host);
    act(() => root!.render(<PortPopover node={node([iface('TwoPointFiveGigE0/0/1', 'eth'), iface('GigabitEthernet0/0/1-sfp', 'sfp'), iface('GigabitEthernet0/0/3-sfp', 'sfp')])} choice="auto" onPick={() => {}} onClose={() => {}} />));
    expect(host.textContent).not.toContain('GigabitEthernet0/0/1-sfp');
    expect(host.textContent).toContain('GigabitEthernet0/0/3-sfp'); // no copper sibling: a real SFP cage
  });
});

import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Interface, NodeModel } from '@/api/types';
import { PortPopover } from './PortPopover';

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
    expect(host.textContent).toContain('Used by link link-7');
    expect(host.textContent).toContain('do not share cat6');
    expect(buttons.find((button) => button.textContent?.includes('eth1'))?.disabled).toBe(false);
    expect(buttons.find((button) => button.textContent?.includes('sfp1'))?.disabled).toBe(true);
    expect(buttons.find((button) => button.textContent?.includes('eth2'))?.disabled).toBe(true);
    act(() => buttons.find((button) => button.textContent?.includes('eth1'))!.click());
    expect(pick).toHaveBeenCalledWith(expect.objectContaining({ id: 'eth1' }));
  });
});

import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { HostInterface, NodeModel } from '@/api/types';

let answer: (l: HostInterface[]) => void = () => {};
vi.mock('@/api/client', () => ({
  systemApi: {
    interfaces: () => new Promise((r) => { answer = r; }),
    internet: () => Promise.resolve({ online: false }),
  },
}));
import { CloudUplink } from './CloudUplink';
import { parseSites } from './InternetSimFields';

const node = (intent: object) =>
  ({ id: 'c1', kind: 'cloud', name: 'net', intent, interfaces: [{ id: 'a', name: 'eth0', ip: [] }, { id: 'b', name: 'eth1', ip: [] }] }) as unknown as NodeModel;
const nic = { name: 'Ethernet', is_primary: true, is_up: true, is_virtual: false, ipv4: [] } as unknown as HostInterface;

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;
beforeEach(() => {
  host = document.body.appendChild(document.createElement('div'));
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

const show = (intent: object, patch: (p: Partial<NodeModel>) => void) =>
  act(async () => root.render(<CloudUplink node={node(intent)} patch={patch} />));
const button = (name: string) => [...host.querySelectorAll('button')].find((b) => b.textContent === name)!;
const fill = async (label: string, value: string) => {
  await act(async () => {
    const el = host.querySelector(`[aria-label="${label}"]`) as HTMLInputElement | HTMLTextAreaElement;
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value')!.set!.call(el, value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  });
  await act(async () => {
    host.querySelector(`[aria-label="${label}"]`)!.dispatchEvent(new FocusEvent('focusout', { bubbles: true }));
  });
};
const internet = { uplink: { adapter: '', mode: 'internet' } };

describe('CloudUplink', () => {
  it('chooses the simulated internet without a host adapter, and a late scan does not undo it', async () => {
    const patch = vi.fn();
    await show({}, patch);
    act(() => button('Simulated').click());
    expect(patch).toHaveBeenLastCalledWith({ intent: internet });
    await show(internet, patch);
    await act(async () => answer([nic]));
    expect(button('NAT').disabled).toBe(false);
    expect(patch).toHaveBeenCalledTimes(1);
  });

  it('shows the address of each cable and saves sites and link quality', async () => {
    const patch = vi.fn();
    await show(internet, patch);
    expect(host.textContent).toContain('198.51.100.6/30, gateway .5');
    await fill('Your own sites', 'shop.example 203.0.113.300');
    expect(host.querySelector('[role="alert"]')).toBeTruthy();
    expect(patch).not.toHaveBeenCalled();
    await fill('Your own sites', 'Shop.example 203.0.113.30');
    expect(patch.mock.lastCall?.[0].intent.internet).toEqual({ sites: { 'shop.example': '203.0.113.30' } });
    await fill('Loss (%)', '250');
    expect(patch.mock.lastCall?.[0].intent.internet).toEqual({ loss_pct: 100 });
  });

  it('refuses an address of the cable range', () => {
    expect(parseSites('x 198.51.100.9').error).toContain('used by the cables');
  });
});

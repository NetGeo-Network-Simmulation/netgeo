import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it, vi } from 'vitest';
import { ConfigTabs, cidrError } from './DeviceConsoleSections';
import type { NodeModel } from '@/api/types';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

describe('IP row', () => {
  it('has an accessible name and commits on Enter, not only on blur (QA F04)', async () => {
    const node = { id: 'n', interfaces: [{ id: 'i1', name: 'ether2', ip: [], admin_enabled: true }] } as unknown as NodeModel;
    const patch = vi.fn();
    const el = document.createElement('div');
    document.body.appendChild(el);
    const root = createRoot(el);
    await act(async () => root.render(<ConfigTabs node={node} ports={[]} patchInterface={patch} />));
    const input = el.querySelector<HTMLInputElement>('input[aria-label="IP address for ether2"]')!;
    expect(input).toBeTruthy();
    input.focus();
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
    await act(async () => { set.call(input, '10.0.12.1/30'); input.dispatchEvent(new Event('input', { bubbles: true })); });
    await act(async () => { input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); });
    expect(patch).toHaveBeenCalledWith('i1', { ip: ['10.0.12.1/30'] });
    root.unmount();
  });

  it('keeps the IP column wide enough for the "unassigned" placeholder (T-28)', async () => {
    const node = { id: 'n', interfaces: [{ id: 'i1', name: 'TwoPointFiveGigE0/0/1', ip: [], admin_enabled: true }] } as unknown as NodeModel;
    const el = document.createElement('div');
    document.body.appendChild(el);
    const root = createRoot(el);
    await act(async () => root.render(<ConfigTabs node={node} ports={[]} patchInterface={vi.fn()} />));
    const input = el.querySelector<HTMLInputElement>('input[aria-label^="IP address for"]')!;
    expect(input.placeholder).toBe('unassigned');
    expect(input.className).toContain('min-w-[12ch]');
    root.unmount();
  });

  it('refuses a bad address inline and keeps the stored one (T-27)', async () => {
    const node = { id: 'n', interfaces: [{ id: 'i1', name: 'eth0', ip: ['10.10.10.11/24'], admin_enabled: true }] } as unknown as NodeModel;
    const patch = vi.fn();
    const el = document.createElement('div');
    document.body.appendChild(el);
    const root = createRoot(el);
    await act(async () => root.render(<ConfigTabs node={node} ports={[]} patchInterface={patch} />));
    const input = el.querySelector<HTMLInputElement>('input[aria-label="IP address for eth0"]')!;
    input.focus();
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
    await act(async () => { set.call(input, 'abc'); input.dispatchEvent(new Event('input', { bubbles: true })); });
    await act(async () => { input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); });
    expect(patch).not.toHaveBeenCalled();
    expect(el.querySelector('[role="alert"]')?.textContent).toContain("'abc'");
    expect(input.value).toBe('10.10.10.11/24');
    root.unmount();
  });
});

describe('cidrError', () => {
  it('accepts address/length and refuses the QA cases', () => {
    for (const ok of ['10.0.0.1/24', '0.0.0.0/0', '2001:db8::1/64', 'fe80::1/128']) expect(cidrError(ok)).toBeNull();
    for (const bad of ['abc', '10.10.10.300/24', '10.10.10.12/33', '10.10.10.11', '/33', '2001:db8::zz/64', '2001:db8::1/129']) {
      expect(cidrError(bad)).toBeTruthy();
    }
  });
});

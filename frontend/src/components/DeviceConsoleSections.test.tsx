import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it, vi } from 'vitest';
import { ConfigTabs } from './DeviceConsoleSections';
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
});

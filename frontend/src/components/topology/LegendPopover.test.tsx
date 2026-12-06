import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it } from 'vitest';
import { LegendPopover } from './LegendPopover';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

describe('LegendPopover (T-33)', () => {
  it('draws Serial as a zig-zag so it differs from Copper', () => {
    const host = document.createElement('div');
    const root = createRoot(host);
    act(() => root.render(<LegendPopover />));
    act(() => host.querySelector('button')!.click());
    const rows = Array.from(host.querySelectorAll('[aria-label="Topology legend"] > div'));
    const row = (name: string) => rows.find((r) => r.textContent?.startsWith(name))!;
    expect(row('Serial').querySelector('polyline')).not.toBeNull();
    expect(row('Copper').querySelector('polyline')).toBeNull();
    act(() => root.unmount());
  });
});

import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it } from 'vitest';
import { TooltipLayer } from './TooltipLayer';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

describe('TooltipLayer', () => {
  it('swaps the native title for a themed tooltip and restores it on leave', async () => {
    const host = document.createElement('div');
    document.body.appendChild(host);
    await act(async () => { createRoot(host).render(<><TooltipLayer /><button title="Manage modules">x</button></>); });
    const b = host.querySelector('button')!;
    b.dispatchEvent(new MouseEvent('mouseover', { bubbles: true }));
    expect(b.hasAttribute('title')).toBe(false); // native tooltip never fires
    b.dispatchEvent(new MouseEvent('mouseout', { bubbles: true, relatedTarget: document.body }));
    expect(b.getAttribute('title')).toBe('Manage modules');
  });
});

import { describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { ErrorBoundary } from './ErrorBoundary';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

describe('ErrorBoundary', () => {
  it('shows a Reload button instead of a blank tree', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const Bomb = () => { throw new TypeError('boom'); };
    const host = document.createElement('div');
    act(() => createRoot(host).render(<ErrorBoundary><Bomb /></ErrorBoundary>));
    expect(host.querySelector('button')?.textContent).toBe('Reload');
    expect(host.textContent).toContain('boom');
  });
});

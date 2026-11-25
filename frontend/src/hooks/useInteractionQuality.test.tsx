import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { beginInteraction, endInteraction, useInteractionQuality } from './useInteractionQuality';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

function Probe() {
  useInteractionQuality();
  return null;
}

describe('interaction quality', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal('matchMedia', () => ({
      matches: true,
      media: '(prefers-reduced-transparency: reduce)',
      addEventListener() {},
      removeEventListener() {},
    }));
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    document.documentElement.removeAttribute('data-interacting');
    document.documentElement.removeAttribute('data-reduced-transparency');
  });

  it('toggles the root interaction flag and clears it 200 ms after the last end', () => {
    const host = document.createElement('div');
    const root = createRoot(host);
    act(() => root.render(<Probe />));
    expect(document.documentElement.hasAttribute('data-reduced-transparency')).toBe(true);

    act(() => beginInteraction('map'));
    expect(document.documentElement.hasAttribute('data-interacting')).toBe(true);
    act(() => endInteraction('map'));
    vi.advanceTimersByTime(199);
    expect(document.documentElement.hasAttribute('data-interacting')).toBe(true);
    vi.advanceTimersByTime(1);
    expect(document.documentElement.hasAttribute('data-interacting')).toBe(false);
    expect(document.documentElement.hasAttribute('data-reduced-transparency')).toBe(true);

    act(() => root.unmount());
  });
});

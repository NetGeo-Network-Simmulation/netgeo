import { useEffect } from 'react';

const START_EVENT = 'netgeo:interaction-start';
const END_EVENT = 'netgeo:interaction-end';
const CLEAR_AFTER_MS = 200;

type InteractionSource = 'topology' | 'topology-node' | 'rack' | 'map';

function emit(type: string, source: InteractionSource) {
  if (typeof window !== 'undefined') window.dispatchEvent(new CustomEvent(type, { detail: source }));
}

export const beginInteraction = (source: InteractionSource) => emit(START_EVENT, source);
export const endInteraction = (source: InteractionSource) => emit(END_EVENT, source);

/** One global owner keeps the interaction/material preference off the React tree. */
export function useInteractionQuality() {
  useEffect(() => {
    const root = document.documentElement;
    const active = new Set<string>();
    let clearTimer: ReturnType<typeof setTimeout> | undefined;
    const media = window.matchMedia?.('(prefers-reduced-transparency: reduce)');

    // Stacked backdrop blurs make some Intel drivers present half-drawn frames on Windows (panels blink). The WebView2
    // shell turns the faulty path off; a browser tab cannot, so it gets the opaque surfaces.
    const blinks = /Windows/.test(navigator.userAgent) && window.pywebview?.platform !== 'webview2';
    const syncTransparency = () => root.toggleAttribute('data-reduced-transparency', blinks || Boolean(media?.matches));
    const start = (event: Event) => {
      active.add((event as CustomEvent<InteractionSource>).detail);
      if (clearTimer !== undefined) clearTimeout(clearTimer);
      clearTimer = undefined;
      root.setAttribute('data-interacting', '');
    };
    const end = (event: Event) => {
      active.delete((event as CustomEvent<InteractionSource>).detail);
      if (active.size > 0) return;
      if (clearTimer !== undefined) clearTimeout(clearTimer);
      clearTimer = setTimeout(() => {
        clearTimer = undefined;
        root.removeAttribute('data-interacting');
      }, CLEAR_AFTER_MS);
    };

    syncTransparency();
    window.addEventListener(START_EVENT, start);
    window.addEventListener(END_EVENT, end);
    media?.addEventListener('change', syncTransparency);
    return () => {
      if (clearTimer !== undefined) clearTimeout(clearTimer);
      window.removeEventListener(START_EVENT, start);
      window.removeEventListener(END_EVENT, end);
      media?.removeEventListener('change', syncTransparency);
      root.removeAttribute('data-interacting');
      root.removeAttribute('data-reduced-transparency');
    };
  }, []);
}

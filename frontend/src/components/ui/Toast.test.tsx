import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MAX_TOASTS, TOAST_MS, ToastProvider, useToast } from './Toast';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let api: ReturnType<typeof useToast>;
function Probe() { api = useToast(); return null; }

let root: Root;
let container: HTMLDivElement;
const q = (sel: string) => container.querySelectorAll(sel);
// Fake timers are installed after mount, so act() only has to flush React, not wait on a real clock.
const advance = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

beforeEach(async () => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => { root.render(<ToastProvider><Probe /></ToastProvider>); });
  vi.useFakeTimers();
});
afterEach(async () => {
  vi.useRealTimers();
  await act(async () => root.unmount());
  container.remove();
});

describe('ToastProvider', () => {
  it('announces errors via role=alert and success/info via polite role=status', async () => {
    await act(async () => { api.error('boom'); api.success('saved'); api.info('fyi'); });
    expect(container.querySelector('[role="alert"]')?.textContent).toContain('boom');
    const status = container.querySelector('[role="status"]')!;
    expect(status.getAttribute('aria-live')).toBe('polite');
    expect(status.textContent).toContain('saved');
    expect(status.textContent).toContain('fyi');
    expect(status.textContent).not.toContain('boom');
  });

  it('auto-dismisses after the kind-specific delay', async () => {
    await act(async () => { api.success('saved'); api.error('boom'); });
    await advance(TOAST_MS.success - 1);
    expect(q('[data-toast]').length).toBe(2);
    await advance(1);
    expect(q('[data-toast]').length).toBe(1);
    await advance(TOAST_MS.error - TOAST_MS.success);
    expect(q('[data-toast]').length).toBe(0);
  });

  it('pauses on hover and resumes with the remaining time', async () => {
    await act(async () => { api.info('hold'); });
    await advance(3000);
    const card = container.querySelector('[data-toast]')!;
    await act(async () => { card.dispatchEvent(new MouseEvent('mouseover', { bubbles: true })); });
    await advance(60_000);
    expect(q('[data-toast]').length).toBe(1);
    await act(async () => { card.dispatchEvent(new MouseEvent('mouseout', { bubbles: true, relatedTarget: document.body })); });
    await advance(999);
    expect(q('[data-toast]').length).toBe(1);
    await advance(1);
    expect(q('[data-toast]').length).toBe(0);
  });

  it('caps the stack and drops the oldest', async () => {
    await act(async () => { for (let i = 1; i <= MAX_TOASTS + 2; i++) api.info(`m${i}`); });
    const texts = Array.from(q('[data-toast]')).map((n) => n.textContent);
    expect(texts.length).toBe(MAX_TOASTS);
    expect(texts.join('|')).not.toContain('m1');
    expect(texts.join('|')).toContain(`m${MAX_TOASTS + 2}`);
  });

  it('dedupes identical messages and restarts their timer', async () => {
    await act(async () => { api.error('same'); });
    await advance(5000);
    await act(async () => { api.error('same'); api.info('same'); });
    expect(q('[data-toast="error"]').length).toBe(1);
    expect(q('[data-toast="info"]').length).toBe(1); // different kind is not a duplicate
    await advance(5000); // would have expired without the restart
    expect(q('[data-toast="error"]').length).toBe(1);
    await advance(3000);
    expect(q('[data-toast="error"]').length).toBe(0);
  });

  it('closes via the button and via Escape without moving focus', async () => {
    await act(async () => { api.success('a'); api.success('b'); });
    const before = document.activeElement;
    await act(async () => { (q('button[aria-label="Dismiss notification"]')[0] as HTMLButtonElement).click(); });
    expect(q('[data-toast]').length).toBe(1);
    expect(document.activeElement).toBe(before);
    const card = container.querySelector('[data-toast]')!;
    await act(async () => { card.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); });
    expect(q('[data-toast]').length).toBe(0);
  });

  it('throws a clear error without a provider', async () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
    const c = document.createElement('div');
    const r = createRoot(c);
    await expect(act(async () => { r.render(<Probe />); })).rejects.toThrow(/ToastProvider/);
    spy.mockRestore();
  });
});

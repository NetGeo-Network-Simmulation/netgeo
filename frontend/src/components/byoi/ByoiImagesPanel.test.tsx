import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { emulationImagesApi, type EmulationImage } from '@/api/client';
import { ByoiImagesPanel } from './ByoiImagesPanel';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | undefined;
let container: HTMLDivElement | undefined;

const row = (acknowledged: boolean): EmulationImage => ({
  id: 'image-1',
  owner: 'alice',
  image_ref: 'localhost/vendor/srlinux:24.10',
  image_id: 'abc123456789',
  digest: 'sha256:def456',
  kind: 'srlinux',
  license_class: 'eula',
  registered: '2026-10-11T18:00:00Z',
  eula_ack: acknowledged
    ? { user: 'alice', time: '2026-10-11T18:05:00Z', text_hash: 'hash', url: 'https://vendor.example/eula' }
    : null,
});

async function renderPanel() {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    root!.render(<QueryClientProvider client={client}><ByoiImagesPanel /></QueryClientProvider>);
  });
  for (let i = 0; i < 20 && container.textContent?.includes('Loading your images'); i++) {
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 5)); });
  }
}

function button(label: string): HTMLButtonElement {
  return Array.from(container!.querySelectorAll('button')).find((item) => item.textContent?.trim() === label) as HTMLButtonElement;
}

function input(element: HTMLInputElement | HTMLTextAreaElement, value: string) {
  const prototype = element instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(prototype, 'value')!.set!.call(element, value);
  element.dispatchEvent(new Event('input', { bubbles: true }));
}

afterEach(() => {
  if (root) act(() => root!.unmount());
  container?.remove();
  root = undefined;
  container = undefined;
  vi.restoreAllMocks();
});

describe('ByoiImagesPanel', () => {
  it('shows the needs-image state when the user has no registered image', async () => {
    vi.spyOn(emulationImagesApi, 'list').mockResolvedValue([]);
    await renderPanel();

    expect(container!.textContent).toContain('Needs image');
    expect(container!.textContent).toContain('Load a licensed image into podman');
    expect(container!.textContent).toContain('does not download, bundle, or export');
  });

  it('keeps consent disabled until exact EULA text is shown and checked', async () => {
    vi.spyOn(emulationImagesApi, 'list').mockResolvedValue([row(false)]);
    const acknowledge = vi.spyOn(emulationImagesApi, 'acknowledge').mockResolvedValue(row(true));
    await renderPanel();

    expect(container!.textContent).toContain('Needs acknowledgment');
    await act(async () => { button('Review EULA').click(); });
    const accept = button('Accept and enable image');
    expect(accept.disabled).toBe(true);

    await act(async () => {
      input(container!.querySelector('input[type="url"]')!, 'https://vendor.example/eula');
      input(container!.querySelector('textarea')!, 'Exact vendor terms shown to the user.');
    });
    expect(accept.disabled).toBe(true);

    await act(async () => {
      (container!.querySelector('input[type="checkbox"]') as HTMLInputElement).click();
    });
    expect(accept.disabled).toBe(false);
    await act(async () => { accept.click(); await Promise.resolve(); });

    expect(acknowledge).toHaveBeenCalledWith(
      'image-1',
      'Exact vendor terms shown to the user.',
      'https://vendor.example/eula',
    );
  });

  it('shows an acknowledged image as ready', async () => {
    vi.spyOn(emulationImagesApi, 'list').mockResolvedValue([row(true)]);
    await renderPanel();

    expect(container!.textContent).toContain('Ready');
    expect(container!.textContent).toContain('EULA acknowledged');
    expect(button('Review EULA')).toBeUndefined();
  });
});

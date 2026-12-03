import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { emulationImagesApi, vmApi, type EmulationImage, type VmHost } from '@/api/client';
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

const host: VmHost = {
  enabled: true, reason: null, qemu: true, kvm: 'ok', dynamips: false, sandbox: true,
  kinds: [
    { key: 'chr', label: 'MikroTik RouterOS CHR', engine: 'qemu', nos: 'routeros', ram_mb: 1024, vcpus: 1, nic_model: 'virtio-net-pci', nics: 8, disk_bus: 'virtio', vendor_url: 'https://vendor.example/chr', doc: '', verified: true, note: '' },
    { key: 'c3725', label: 'Dynamips c3725', engine: 'dynamips', nos: 'ios', ram_mb: 128, vcpus: 1, nic_model: 'virtio-net-pci', nics: 0, disk_bus: 'virtio', vendor_url: '', doc: '', verified: false, note: '' },
  ],
};

async function renderPanel(vmHost: VmHost = { enabled: false, reason: 'Virtual machines need Linux.', kinds: [] }) {
  vi.spyOn(vmApi, 'host').mockResolvedValue(vmHost);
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

  it('explains why VM images are not offered on this system', async () => {
    vi.spyOn(emulationImagesApi, 'list').mockResolvedValue([]);
    await renderPanel();
    expect(container!.textContent).toContain('Virtual machines need Linux.');
    expect(button('Add image')).toBeUndefined();
  });

  it('adds a VM image by path, shows the rejection, then asks for the vendor licence', async () => {
    vi.spyOn(emulationImagesApi, 'list').mockResolvedValue([]);
    const register = vi.spyOn(emulationImagesApi, 'register')
      .mockRejectedValueOnce({ status: 422, code: 'VM_IMAGE_REJECTED', message: 'chr.zip is a compressed archive; extract it and choose the disk inside' })
      .mockResolvedValue({ ...row(false), kind: 'chr', image_ref: 'chr.img' });
    await renderPanel(host);
    await act(async () => { button('Add image').click(); });
    const form = container!.querySelector('form')!;
    const path = form.querySelector('input')!;
    await act(async () => { input(path, ' /home/me/chr.zip '); });
    await act(async () => { form.requestSubmit(); await Promise.resolve(); });
    await act(async () => { await new Promise((r) => setTimeout(r, 10)); });
    expect(register).toHaveBeenCalledWith('/home/me/chr.zip', 'chr');
    expect(container!.querySelector('[role="alert"]')!.textContent).toContain('compressed archive');
    await act(async () => { input(path, '/home/me/chr.img'); });
    await act(async () => { form.requestSubmit(); await new Promise((r) => setTimeout(r, 10)); });
    expect((document.querySelector('input[type="url"]') as HTMLInputElement).value).toBe('https://vendor.example/chr');
    expect((document.querySelector('textarea') as HTMLTextAreaElement).value).toContain('I accept that licence (vendor page: https://vendor.example/chr)');
  });

  it('removes an image from the list only after confirmation', async () => {
    vi.spyOn(emulationImagesApi, 'list').mockResolvedValue([row(true)]);
    const forget = vi.spyOn(emulationImagesApi, 'forget').mockResolvedValue(undefined);
    await renderPanel(host);
    await act(async () => { (container!.querySelector('button[aria-label^="Remove "]') as HTMLButtonElement).click(); });
    expect(forget).not.toHaveBeenCalled();
    await act(async () => { button('Remove').click(); await Promise.resolve(); });
    expect(forget).toHaveBeenCalledWith('image-1');
  });
});

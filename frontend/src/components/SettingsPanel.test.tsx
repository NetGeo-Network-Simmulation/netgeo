import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { devicePacksApi, mapsApi, type DevicePack } from '@/api/client';
import { ToastProvider } from '@/components/ui/Toast';
import { SettingsPanel } from './SettingsPanel';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
let container: HTMLDivElement;

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.restoreAllMocks();
});

describe('SettingsPanel device packs', () => {
  it('shows a rights note only when the pack provides one', async () => {
    const pack = (id: string, rights_note?: string): DevicePack => ({
      id,
      name: id,
      version: '1.0.0',
      categories: ['switches'],
      device_count: 1,
      enabled_by_default: true,
      source_note: 'Vendor documentation',
      rights_note,
      enabled: true,
    });
    vi.spyOn(devicePacksApi, 'list').mockResolvedValue([
      pack('licensed-pack', "Vendor names remain their owners' property."),
      pack('no-rights-pack'),
    ]);
    vi.spyOn(mapsApi, 'status').mockResolvedValue({
      available: false,
      path: null,
      region: null,
      attribution: null,
    });

    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    await act(async () => {
      root.render(<QueryClientProvider client={client}><ToastProvider><SettingsPanel /></ToastProvider></QueryClientProvider>);
    });
    await act(async () => {
      (Array.from(container.querySelectorAll('button')).find((button) => button.textContent === 'Device Packs') as HTMLButtonElement).click();
      await Promise.resolve();
    });
    for (let i = 0; i < 10 && container.textContent?.includes('Loading packs'); i++) {
      await act(async () => { await new Promise((resolve) => setTimeout(resolve, 10)); });
    }

    expect(container.textContent).toContain("Rights: Vendor names remain their owners' property.");
    expect(Array.from(container.querySelectorAll('p')).filter((paragraph) => paragraph.textContent?.startsWith('Rights:'))).toHaveLength(1);
  });
});

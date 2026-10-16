import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { devicePacksApi, modulesApi, type DeviceType, type ModuleType } from '@/api/client';
import { compatibleModules, DeviceLibraryBrowser, devicePlacement, evidenceTier } from './DeviceLibraryBrowser';

vi.mock('./DevicePreview3D', () => ({ DevicePreview3D: ({ label }: { label: string }) => <div>Preview {label}</div> }));
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
let container: HTMLDivElement;
afterEach(() => {
  act(() => root?.unmount());
  container?.remove();
  vi.restoreAllMocks();
});

const indoor: DeviceType = {
  id: 'switches:cisco-c9300', name: 'Catalyst C9300', vendor: 'Cisco', category: 'wired',
  icon: 'switch', description: 'Campus switch', builtin: true, chassis_asset: 'chassis-cisco-c9300',
  physical: { ru: 1, form_factor: '1U-rackmount' }, power_provenance: { typical_w: 'V', max_w: 'UNVERIFIED' },
  slots: [{ id: 'nm', slot_type: 'network', accepts: ['network-module'], form_factor: 'C9300-NM' }],
};
const outdoor: DeviceType = {
  id: 'cell-site:tarana-g2', name: 'G2 Base Node', vendor: 'Tarana', category: 'wireless',
  icon: 'tower', description: 'Outdoor radio', builtin: true, physical: { ru: 0, form_factor: 'pole-mount' },
};

describe('DeviceLibraryBrowser', () => {
  it('derives placement, evidence, and slot compatibility from existing API fields', () => {
    expect(devicePlacement(indoor)).toBe('indoor');
    expect(devicePlacement(outdoor)).toBe('outdoor');
    expect(evidenceTier(indoor)).toBe('Mixed');
    const module = { part: 'C9300-NM-8X', display_name: '8-port NM', vendor: 'Cisco', category: 'network-module', form_factor: 'C9300-NM', width: 'full', consumes: 1, ports: [], field_provenance: {} } satisfies ModuleType;
    expect(compatibleModules(indoor, indoor.slots![0]!, [module]).map((item) => item.part)).toEqual(['C9300-NM-8X']);
  });

  it('renders the selected SKU and supports arrow-key navigation into its module detail', async () => {
    vi.spyOn(devicePacksApi, 'list').mockResolvedValue([]);
    vi.spyOn(modulesApi, 'list').mockResolvedValue([]);
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    await act(async () => root.render(<QueryClientProvider client={client}><DeviceLibraryBrowser types={[indoor, outdoor]} isLoading={false} isError={false} error={null} onChanged={() => {}} /></QueryClientProvider>));
    await act(async () => { await Promise.resolve(); });
    expect(container.textContent).toContain('Catalyst C9300');
    const listbox = container.querySelector('[role="listbox"]') as HTMLElement;
    await act(async () => listbox.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true })));
    expect(container.textContent).toContain('G2 Base Node');
    const modulesTab = Array.from(container.querySelectorAll('[role="tab"]')).find((tab) => tab.textContent?.startsWith('Modules')) as HTMLButtonElement;
    await act(async () => modulesTab.click());
    expect(container.textContent).toContain('Fixed-configuration device');
  });
});

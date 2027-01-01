import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { devicePacksApi, deviceTypesApi, type DeviceType, type ModuleType } from '@/api/client';
import { DeviceLibraryBrowser, devicePlacement, evidenceTier, whereItGoes } from './DeviceLibraryBrowser';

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
  // The typed fields win over anything the free-text fields might suggest.
  physical: { ru: 1, form_factor: 'pole-mount' }, power_provenance: { typical_w: 'UNVERIFIED' },
  evidence_tier: 'V', lifecycle_status: 'eos', placement: 'indoor',
  slots: [{ id: 'nm', slot_type: 'network', accepts: ['network-module'], form_factor: 'C9300-NM' }],
};
const outdoor: DeviceType = {
  id: 'cell-site:tarana-g2', name: 'G2 Base Node', vendor: 'Tarana', category: 'wireless',
  icon: 'tower', description: 'Outdoor radio', builtin: true, physical: { ru: 0, form_factor: 'rackmount' },
  evidence_tier: 'Unverified', lifecycle_status: 'current', placement: 'outdoor',
};
const legacy: DeviceType = { id: 'core-router', name: 'Router', category: 'router', description: 'Old backend row', builtin: true };

const module8x = { part: 'C9300-NM-8X', display_name: '8-port NM', vendor: 'Cisco', category: 'network-module', form_factor: 'C9300-NM', width: 'full', consumes: 1, ports: [], field_provenance: {} } satisfies ModuleType;

async function mount(types: DeviceType[]) {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => root.render(<QueryClientProvider client={client}><DeviceLibraryBrowser types={types} isLoading={false} isError={false} error={null} onChanged={() => {}} /></QueryClientProvider>));
  await act(async () => { await Promise.resolve(); });
}

const settle = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });

describe('DeviceLibraryBrowser', () => {
  it('reads placement and evidence from the typed fields, and shows neutral values when absent', () => {
    expect(devicePlacement(indoor)).toBe('indoor');
    expect(devicePlacement(outdoor)).toBe('outdoor');
    expect(evidenceTier(indoor)).toBe('V');
    expect(evidenceTier(outdoor)).toBe('Unverified');
    expect(devicePlacement(legacy)).toBe('indoor');
    expect(evidenceTier(legacy)).toBe('Core');
    expect(evidenceTier({ ...legacy, id: 'pack:thing' })).toBe('Mixed');
  });

  it('says in words where a unit is installed', () => {
    const at = (form_factor: string, ru = 0, placement: DeviceType['placement'] = 'indoor') => whereItGoes({ ...legacy, placement, physical: { ru, form_factor } });
    expect(at('1U-fixed', 1)).toBe('Goes in a rack, takes 1U');
    expect(at('ceiling-or-wall-mount')).toBe('Goes on a ceiling or wall');
    expect(at('pole-mount', 0, 'outdoor')).toBe('Goes outdoors, on a pole or a wall');
    expect(at('desktop')).toBe('Stands on a desk, or on a shelf in a rack');
    expect(at('0U-vertical')).toContain('rear post');
    expect(whereItGoes(legacy)).toContain('topology only');
  });

  it('badges the typed evidence tier and lifecycle status', async () => {
    vi.spyOn(devicePacksApi, 'list').mockResolvedValue([]);
    vi.spyOn(deviceTypesApi, 'compatibleModules').mockResolvedValue([]);
    await mount([indoor, outdoor]);
    expect(container.textContent).toContain('Evidence V');
    expect(container.textContent).toContain('EoS');
    const listbox = container.querySelector('[role="listbox"]') as HTMLElement;
    await act(async () => listbox.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true })));
    expect(container.textContent).toContain('Evidence Unverified');
    expect(container.textContent).toContain('Current');
    expect(container.textContent).not.toContain('EoS');
  });

  it('marks unverified models as Preview model and verified ones as Verified', async () => {
    vi.spyOn(devicePacksApi, 'list').mockResolvedValue([]);
    await mount([{ ...indoor, fidelity: 'verified' }, { ...outdoor, fidelity: 'preview' }]);
    expect(container.textContent).toContain('Verified');
    expect(container.textContent).toContain('Preview model');
    expect(container.querySelectorAll('[title="Geometry not yet verified against official drawings"]').length).toBeGreaterThan(0);
  });

  it('shows a figure as fact only when its maker publishes it', async () => {
    vi.spyOn(devicePacksApi, 'list').mockResolvedValue([]);
    await mount([{ ...indoor, power_watts_idle: 350, power_watts_max: null, size_estimated: true, physical: { width_mm: 442, depth_mm: 65, weight_max_kg: 9.4 } }]);
    const row = (term: string) => Array.from(container.querySelectorAll('dt')).find((dt) => dt.textContent === term)?.nextElementSibling?.textContent;
    expect([row('Typical power'), row('Maximum power')]).toEqual(['Not published', 'Not published']); // the first is UNVERIFIED in the pack
    expect(row('Size')).toBe('442 W x 65 D mm, estimated');
    expect(row('Weight')).toBe('9.4 kg at most');
  });

  it('labels each row with the typed placement', async () => {
    vi.spyOn(devicePacksApi, 'list').mockResolvedValue([]);
    await mount([indoor, outdoor]);
    expect(container.textContent).toContain('2 of 2 SKUs');
    expect(container.textContent).toContain('wireless, outdoor');
  });

  it('asks the server which modules fit each slot instead of deriving it', async () => {
    vi.spyOn(devicePacksApi, 'list').mockResolvedValue([]);
    const fits = vi.spyOn(deviceTypesApi, 'compatibleModules').mockResolvedValue([{ module: module8x, ok: true }]);
    await mount([indoor]);
    const modulesTab = Array.from(container.querySelectorAll('[role="tab"]')).find((tab) => tab.textContent?.startsWith('Modules')) as HTMLButtonElement;
    await act(async () => modulesTab.click());
    await settle();
    expect(fits).toHaveBeenCalledWith('switches:cisco-c9300', { slot_id: 'nm' });
    expect(container.textContent).toContain('C9300-NM-8X');
  });

  it('says so when the server reports no compatible module, and when the lookup fails', async () => {
    vi.spyOn(devicePacksApi, 'list').mockResolvedValue([]);
    const fits = vi.spyOn(deviceTypesApi, 'compatibleModules').mockResolvedValue([]);
    await mount([indoor]);
    const modulesTab = Array.from(container.querySelectorAll('[role="tab"]')).find((tab) => tab.textContent?.startsWith('Modules')) as HTMLButtonElement;
    await act(async () => modulesTab.click());
    await settle();
    expect(container.textContent).toContain('No compatible modules in enabled packs.');
    fits.mockRejectedValue({ status: 404, message: "no pack device 'x' (is its pack enabled?)" });
    act(() => root.unmount());
    container.remove();
    await mount([{ ...indoor, id: 'switches:other' }]);
    const tab2 = Array.from(container.querySelectorAll('[role="tab"]')).find((tab) => tab.textContent?.startsWith('Modules')) as HTMLButtonElement;
    await act(async () => tab2.click());
    await settle();
    expect(container.querySelector('[role="alert"]')?.textContent).toContain('is its pack enabled?');
  });

  it('renders the selected SKU and supports arrow-key navigation into its module detail', async () => {
    vi.spyOn(devicePacksApi, 'list').mockResolvedValue([]);
    await mount([indoor, outdoor]);
    expect(container.textContent).toContain('Catalyst C9300');
    const listbox = container.querySelector('[role="listbox"]') as HTMLElement;
    await act(async () => listbox.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true })));
    expect(container.textContent).toContain('G2 Base Node');
    const modulesTab = Array.from(container.querySelectorAll('[role="tab"]')).find((tab) => tab.textContent?.startsWith('Modules')) as HTMLButtonElement;
    await act(async () => modulesTab.click());
    expect(container.textContent).toContain('Fixed-configuration device');
  });
});

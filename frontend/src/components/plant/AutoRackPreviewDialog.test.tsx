import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AutoRackPreview } from '@/api/client';
import { AutoRackPreviewDialog } from './AutoRackPreviewDialog';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
let container: HTMLDivElement;
afterEach(() => { act(() => root?.unmount()); container?.remove(); });

const preview: AutoRackPreview = {
  project_id: 'p1', revision: 'rev-1', order: ['role', 'ru', 'id'],
  placements: [
    { node_id: 'n1', name: 'Core-1', kind: 'router', rack_id: 'r1', rack: 'Rack A', ru_start: 1, ru_span: 2, watts: 300 },
    { node_id: 'n2', name: 'Edge-2', kind: 'switch', rack_id: 'r1', rack: 'Rack A', ru_start: 3, ru_span: 1, watts: 0 },
  ],
  rejected: [
    { node_id: 'n3', name: 'AP-3', kind: 'ap', reason: 'not_rackmountable', message: 'AP-3 is not rack equipment (kind ap, mount or 0 RU)' },
    { node_id: 'n4', name: 'SRV-4', kind: 'server', reason: 'power_capacity', message: 'SRV-4 would exceed a rack\'s power capacity' },
  ],
  capacity_violations: [
    { rack_id: 'r1', rack: 'Rack A', kind: 'power', capacity_w: 1000, projected_w: 1200, node_id: 'n1' },
    { rack_id: 'r2', rack: 'Rack B', kind: 'heat', capacity_w: 500, projected_w: 900 },
  ],
  racks: [{ rack_id: 'r1', name: 'Rack A', ru_height: 42, ru_used: 3, power_w: 300, power_capacity_w: 1000, heat_w: 300, heat_capacity_w: null }],
  unknown_power: ['n2'],
};

function mount(props: Partial<React.ComponentProps<typeof AutoRackPreviewDialog>> = {}) {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  const onConfirm = vi.fn();
  const onClose = vi.fn();
  act(() => root.render(<AutoRackPreviewDialog preview={preview} busy={false} onConfirm={onConfirm} onClose={onClose} {...props} />));
  return { onConfirm, onClose };
}

describe('AutoRackPreviewDialog', () => {
  it('lists placements, every rejection reason, capacity violations and unknown power', () => {
    mount();
    const text = container.textContent ?? '';
    expect(text).toContain('Core-1');
    expect(text).toContain('Rack A, U1–2');
    expect(text).toContain('AP-3 is not rack equipment');
    expect(text).toContain("SRV-4 would exceed a rack's power capacity");
    expect(text).toContain('Core-1 would raise power load to 1200 W, over the 1000 W ceiling');
    expect(text).toContain('Rack B: already at 900 W, over its 500 W heat ceiling');
    expect(text).toContain('Power is unknown or unverified for Edge-2');
  });

  it('shows the stale-revision notice as an alert and confirms from the keyboard-focused button', () => {
    const { onConfirm } = mount({ notice: 'The rack state changed since this preview' });
    expect(container.querySelector('[role="alert"]')?.textContent).toContain('rack state changed');
    const confirm = Array.from(container.querySelectorAll('button')).find((b) => b.textContent?.startsWith('Place 2 devices')) as HTMLButtonElement;
    expect(document.activeElement).toBe(confirm);
    act(() => confirm.click());
    expect(onConfirm).toHaveBeenCalled();
  });

  it('disables confirm when nothing can be placed but still explains why', () => {
    mount({ preview: { ...preview, placements: [] } });
    const confirm = Array.from(container.querySelectorAll('button')).find((b) => b.textContent?.startsWith('Place 0')) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    expect(container.textContent).toContain('AP-3 is not rack equipment');
  });

  it('labels unpublished power without printing zero watts and excludes it from the rack total', () => {
    mount({
      preview: {
        ...preview,
        placements: [{ node_id: 'n5', name: 'DS5000', kind: 'switch', rack_id: 'r1', rack: 'Rack A', ru_start: 1, ru_span: 2, watts: 0, power_w: null, power_status: 'not-published' }],
        rejected: [],
        capacity_violations: [],
        racks: [{ ...preview.racks[0]!, power_w: 0 }],
        unknown_power: ['n5'],
      },
    });
    const text = container.textContent ?? '';
    expect(text).toContain('power not published');
    expect(text).toContain('no verified load counted');
    expect(text).toContain('Power is unknown or unverified for DS5000');
    expect(text).not.toMatch(/0 W counted/);
  });
  it('labels a placement by the shared device type, not the plan role (R19-14)', () => {
    mount({ typeOf: (id) => (id === 'n2' ? 'ups' : undefined) });
    const text = container.textContent ?? '';
    expect(text).toContain('ups');
    expect(text).toContain('router');
  });
});

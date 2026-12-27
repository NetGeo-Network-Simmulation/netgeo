import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { canRackMount } from '@/lib/three/plantAdapter';
import { fidelityBadge, plantZoomFactor } from './plantControls';

describe('RC15 N-20 Plant controls and rack gate', () => {
  it('handles both minus key layouts, turns the racks from the tool column, labels verified geometry, and refuses non-rack packs', () => {
    expect(plantZoomFactor({ key: '-', code: 'Minus' })).toBe(1.12);
    expect(plantZoomFactor({ key: 'Unidentified', code: 'NumpadSubtract' })).toBe(1.12);
    expect(plantZoomFactor({ key: '+', code: 'Equal' })).toBe(0.88);
    expect(fidelityBadge('verified')).toBe('verified');
    expect(fidelityBadge('spec-verified')).toBe('spec-verified');
    expect(fidelityBadge('preview')).toBeNull();
    expect(canRackMount('ceiling-mount')).toBe(false);
    expect(canRackMount('outdoor-cpe')).toBe(false);
    const source = readFileSync('src/components/plant/Rack3DElevationPanel.tsx', 'utf8');
    expect(source).toContain("label: 'Front'");
    expect(source).toContain("label: 'Back'");
    expect(source).toContain('fidelityBadge(');
  });
});

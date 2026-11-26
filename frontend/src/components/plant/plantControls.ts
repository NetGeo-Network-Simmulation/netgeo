import type { DeviceType } from '@/api/client';

/** Zoom factors for the Plant's visible controls and physical `+` / `-` keys. */
export function plantZoomFactor(event: Pick<KeyboardEvent, 'key' | 'code'>): number | null {
  if (event.key === '+' || event.key === '=' || event.code === 'Equal' || event.code === 'NumpadAdd') return 0.88;
  if (event.key === '-' || event.key === '_' || event.code === 'Minus' || event.code === 'NumpadSubtract') return 1.12;
  return null;
}

export function fidelityBadge(fidelity: DeviceType['fidelity'] | undefined): string | null {
  return fidelity === 'verified' || fidelity === 'spec-verified' ? fidelity : null;
}

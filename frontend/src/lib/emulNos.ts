import type { Nos } from '@/api/types';

/** Emulated L3 routers (config push + console). Mirrors backend ROUTING_KINDS. */
export const isEmulatedRouterNos = (nos?: string): nos is 'frr' | 'bird' | 'vyos' | 'srl' | 'eos' =>
  nos === 'frr' || nos === 'bird' || nos === 'vyos' || nos === 'srl' || nos === 'eos';

/** Why an emulated node can't do `what`, or null. Texts mirror the backend's 422s. */
export function emulUnavailable(nos: Nos | string | undefined, what: 'console' | 'capture'): string | null {
  if (nos === 'ovs') return 'console/capture not supported for ovs nodes yet';
  if (nos === 'bird' && what === 'capture') return 'capture not supported for bird nodes: the capture image is FRR-only';
  return null;
}

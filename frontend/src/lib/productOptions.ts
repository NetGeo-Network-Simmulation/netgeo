import type { DeviceType } from '@/api/client';

/** Product Model choices for a node: catalog models of its own kind (T-31), plus the one it already has. */
export function productOptionsFor(kind: string, types: DeviceType[], currentId: string): { value: string; label: string }[] {
  const ofKind = types.filter((t) => t.icon === kind);
  // a kind the catalog has no icon match for (ap, cpe, custom) keeps the full list
  const pool = ofKind.length ? ofKind.filter((t) => t.id !== currentId).concat(types.filter((t) => t.id === currentId)) : types;
  return pool.map((t) => ({ value: t.id, label: t.name })).sort((a, b) => a.label.localeCompare(b.label));
}

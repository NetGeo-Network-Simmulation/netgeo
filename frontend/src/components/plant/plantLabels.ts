import type { InletType } from '@/api/client';
import { MEDIA, type CableMeta } from '@/lib/three/rack3d';

/** What the cord of a supply ends in, by the inlet it goes into (IEC 60320 names the cord side by the odd number below). */
const CORD_END: Record<InletType, string> = {
  'iec-c14': 'C13 plug', 'iec-c16': 'C15 plug', 'iec-c20': 'C19 plug', 'iec-c22': 'C21 plug', anderson: 'Anderson plug',
  'dc-ring-lug': 'ring lugs', 'dc-fork-lug': 'fork lugs', 'dc-two-hole-lug': 'two-hole lugs', 'dc-terminal-block': 'terminal block',
  'dc-plug': 'plug-in DC connector', 'dc-dsub': 'D-sub power connector',
};

/** A cable in words: where it goes, what it is, its ends and its length. `port` and `node` name what it is plugged into. */
export function cableText(meta: CableMeta, node: (id: string) => string, port: (dev: string, port: number) => string): string {
  const kind = MEDIA[meta.media]?.label.split(', ')[0] ?? 'Cable', length = meta.stockLengthM ? `, ${meta.stockLengthM} m` : '';
  if (meta.ends) return `${meta.ends.map((e) => (e ? port(e.dev, e.port) : 'outside')).join(' to ')}: ${kind}${length}`;
  const p = meta.power;
  if (!p || !p.psuSlot || !meta.devs[0]) return `${kind}${length}`;
  const end = p.inlet && `, ${CORD_END[p.inlet]}${p.unpublished ? ' (the maker does not say which, this is the usual one)' : ''}`;
  return `${node(meta.devs[0])}, supply ${p.psuSlot.replace(/\D+/, '') || 1}, feed ${p.side}: ${MEDIA[meta.media]?.label.startsWith('AC') ? 'AC power cord' : kind}${end ?? ''}${length}`;
}

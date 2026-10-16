import type { SVGProps } from 'react';
import type { NodeKind, NodeModel } from '@/api/types';

export type NetworkIconKind =
  | 'router'
  | 'switch-l2'
  | 'switch-l3'
  | 'firewall'
  | 'server'
  | 'olt'
  | 'onu'
  | 'ap'
  | 'ptp-radio'
  | 'desktop'
  | 'laptop'
  | 'cloud';

export function networkIconKind(node: Pick<NodeModel, 'kind' | 'name' | 'device_type_id'>): NetworkIconKind {
  const hint = `${node.name} ${node.device_type_id ?? ''}`.toLowerCase();
  if (node.kind === 'switch') return /(?:l3|layer[ -]?3|core|distribution)/.test(hint) ? 'switch-l3' : 'switch-l2';
  if (node.kind === 'cpe') return /(?:onu|ont)/.test(hint) ? 'onu' : 'ptp-radio';
  if (node.kind === 'ap') return /(?:ptp|radio|bridge|backhaul)/.test(hint) ? 'ptp-radio' : 'ap';
  if (node.kind === 'host') return /laptop|notebook/.test(hint) ? 'laptop' : 'desktop';
  return node.kind as Exclude<NodeKind, 'switch' | 'cpe' | 'ap' | 'host'>;
}

export function vendorBadge(node: Pick<NodeModel, 'name' | 'device_type_id'>): string {
  const source = node.device_type_id?.split(':', 1)[0] ?? node.name.split(/\s+/, 1)[0] ?? 'NG';
  return source.replace(/[^a-z0-9]/gi, '').slice(0, 4).toUpperCase() || 'NG';
}

const common = { fill: 'none', stroke: 'currentColor', strokeWidth: 1.7, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const };

export function NetworkDeviceIcon({ kind, ...props }: SVGProps<SVGSVGElement> & { kind: NetworkIconKind }) {
  const glyph = {
    router: <><rect x="3" y="7" width="18" height="10" rx="3" /><path d="m8 12 3-3m-3 3 3 3m5-3-3-3m3 3-3 3" /></>,
    'switch-l2': <><rect x="3" y="7" width="18" height="10" rx="2" /><path d="M6 11h2m2 0h2m2 0h2m2 0h1M6 14h3m2 0h3m2 0h3" /></>,
    'switch-l3': <><rect x="3" y="7" width="18" height="10" rx="2" /><path d="M6 11h12M8 9l-2 2 2 2m8-4 2 2-2 2M12 14v-3m0 3-2-2m2 2 2-2" /></>,
    firewall: <><path d="M5 4h14v16H5zM5 9h14M5 14h14M10 4v5m4 0v5m-4 0v6" /></>,
    server: <><rect x="5" y="3" width="14" height="18" rx="2" /><path d="M8 7h6m2 0h.01M8 12h6m2 0h.01M8 17h6m2 0h.01" /></>,
    olt: <><rect x="3" y="6" width="18" height="12" rx="2" /><path d="M6 10h5m-5 4h5m4-5v6m3-6v6" /></>,
    onu: <><rect x="5" y="8" width="14" height="10" rx="3" /><path d="M8 13h.01M11 13h.01m3 0h2M12 8V5m-3 0h6" /></>,
    ap: <><circle cx="12" cy="14" r="3" /><path d="M7.8 9.8a6 6 0 0 1 8.4 0M5 7a10 10 0 0 1 14 0M12 17v3" /></>,
    'ptp-radio': <><path d="M7 18a8 8 0 0 1 0-12l5 6-5 6Zm5-6 5-5m-2-2 4 4M12 12l7 7" /></>,
    desktop: <><rect x="3" y="4" width="18" height="13" rx="2" /><path d="M8 21h8m-4-4v4" /></>,
    laptop: <><path d="M6 5h12v11H6zM3 19h18l-2-3H5l-2 3Z" /></>,
    cloud: <path d="M6 18h12a4 4 0 0 0 .5-8 7 7 0 0 0-13-1A4.5 4.5 0 0 0 6 18Z" />,
  }[kind];
  return <svg viewBox="0 0 24 24" aria-hidden="true" {...common} {...props}>{glyph}</svg>;
}

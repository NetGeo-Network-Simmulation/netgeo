import type { ReactElement, SVGProps } from 'react';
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
  | 'cloud'
  | 'modem'
  | 'tower'
  | 'phone'
  | 'rack';

/** Every drawable kind, for tests and the contact sheet. */
export const NETWORK_ICON_KINDS: NetworkIconKind[] = ['router', 'switch-l2', 'switch-l3', 'firewall', 'server', 'olt', 'onu', 'ap', 'ptp-radio', 'desktop', 'laptop', 'cloud', 'modem', 'tower', 'phone', 'rack'];

export function networkIconKind(node: Pick<NodeModel, 'kind' | 'name' | 'device_type_id'>): NetworkIconKind {
  const hint = `${node.name} ${node.device_type_id ?? ''}`.toLowerCase();
  if (node.kind === 'switch') return /(?:l3|layer[ -]?3|core|distribution)/.test(hint) ? 'switch-l3' : 'switch-l2';
  if (node.kind === 'cpe') return /(?:onu|ont)/.test(hint) ? 'onu' : 'ptp-radio';
  if (node.kind === 'ap') return /(?:ptp|radio|bridge|backhaul)/.test(hint) ? 'ptp-radio' : 'ap';
  if (node.kind === 'host') return /laptop|notebook/.test(hint) ? 'laptop' : 'desktop';
  return node.kind as Exclude<NodeKind, 'switch' | 'cpe' | 'ap' | 'host'>;
}

const CATEGORY = new Set(['routers', 'switches', 'firewalls', 'servers', 'hosts', 'olts', 'onus', 'access-points', 'accesspoints', 'cpes']);

/** Caption under the node name: first device_type_id segment in sentence case ("Juniper"); pack categories ("ROUTERS") become the singular ("Router"), whatever the data casing. No device type -> no caption. */
export function vendorBadge(node: Pick<NodeModel, 'name' | 'device_type_id'>): string {
  const w = (node.device_type_id?.split(':', 1)[0] ?? '').replace(/[^a-z0-9]/gi, '').toLowerCase();
  const one = CATEGORY.has(w) ? w.slice(0, w.endsWith('ches') ? -2 : -1) : w;
  return one.charAt(0).toUpperCase() + one.slice(1);
}

// Calm silhouettes: muted-fg fill, fg outline at one moderate weight, one quiet detail line at most.
// Generic device shapes, not derived from any vendor artwork. Selected = accent outline only.
const common = { fill: 'var(--ng-fg-muted, currentColor)', fillOpacity: 0.28, stroke: 'currentColor', strokeWidth: 1.5, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const };
const D = { fill: 'none' }; // single detail stroke

const GLYPHS: Record<NetworkIconKind, ReactElement> = {
  router: <><path d="M3 13.5c0-3.6 4-6 9-6s9 2.4 9 6v3c0 1.9-4 3.5-9 3.5s-9-1.6-9-3.5v-3Z" /><path d="M3 13.5c0 1.9 4 3.5 9 3.5s9-1.6 9-3.5" {...D} /></>,
  'switch-l2': <><rect x="2.5" y="8" width="19" height="8" rx="1" /><path d="M6 12h12" {...D} /></>,
  'switch-l3': <><rect x="2.5" y="8" width="19" height="8" rx="1" /><path d="M6 12h12M12 9.5v5" {...D} /></>,
  firewall: <><rect x="3" y="5" width="18" height="14" rx="1" /><path d="M3 12h18M9 5v7M15 12v7" {...D} /></>,
  server: <><rect x="6" y="3" width="12" height="18" rx="1" /><path d="M6 9h12M6 15h12" {...D} /></>,
  olt: <><rect x="2.5" y="6" width="19" height="12" rx="1" /><path d="M2.5 12h19" {...D} /></>,
  onu: <><rect x="4" y="10" width="16" height="9" rx="1.5" /><path d="M8 10V5M16 10V5" {...D} /></>,
  ap: <><ellipse cx="12" cy="16" rx="9" ry="4" /><path d="M8.5 11.5c2-1.6 5-1.6 7 0" {...D} /></>,
  'ptp-radio': <><path d="M5 6c3-3 9-2 10 2 1 4-1 8-5 9C8 14 6.5 9 5 6Z" /><path d="M9 17v3.5M6 21h6" {...D} /></>,
  desktop: <><rect x="3" y="4" width="18" height="12" rx="1" /><path d="M12 16v4M7.5 20.5h9" {...D} /></>,
  laptop: <><rect x="5.5" y="5" width="13" height="10" rx="1" /><path d="M2.5 19.5h19l-2-4.5H4.5l-2 4.5Z" /></>,
  cloud: <path d="M6.6 19c-3.4 0-4.8-4.3-2-6.1.2-3.4 4-5 6.7-3.2 1.7-3.3 7-2.4 7.6 1.6 3.5.6 3.5 7.7-1 7.7H6.6Z" />,
  modem: <><rect x="3" y="12" width="18" height="7.5" rx="1.5" /><path d="M7 12L5.5 5M17 12l1.5-7" {...D} /></>,
  tower: <><path d="M12 5L6 21h12L12 5Z" /><path d="M8.5 15h7" {...D} /></>,
  phone: <><rect x="6.5" y="3" width="11" height="18" rx="2" /><path d="M10.5 18h3" {...D} /></>,
  rack: <><rect x="4" y="3" width="16" height="18" rx="1" /><path d="M4 9h16M4 15h16" {...D} /></>,
};

export function NetworkDeviceIcon({ kind, selected, ...props }: SVGProps<SVGSVGElement> & { kind: NetworkIconKind; selected?: boolean }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" data-icon={kind} {...common} {...(selected ? { stroke: 'var(--ng-primary, currentColor)', 'data-selected': '' } : {})} {...props}>
      {GLYPHS[kind]}
    </svg>
  );
}

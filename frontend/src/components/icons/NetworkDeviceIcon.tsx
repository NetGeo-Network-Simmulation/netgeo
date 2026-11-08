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
  // Identity marks (crossing arrows, opposing arrows, bricks, arcs) are generic network notation, drawn from scratch.
  router: <><path d="M2.5 9v7c0 2.5 4.2 4.5 9.5 4.5s9.5-2 9.5-4.5V9" /><ellipse cx="12" cy="9" rx="9.5" ry="5.5" /><path d="M12 5.8v6.4M8.8 9h6.4M10.7 7.1L12 5.8l1.3 1.3M10.7 10.9l1.3 1.3 1.3-1.3M10.1 7.7L8.8 9l1.3 1.3M13.9 7.7L15.2 9l-1.3 1.3" {...D} /></>,
  'switch-l2': <><rect x="2" y="6.5" width="20" height="11" rx="1.2" /><path d="M6 10h12M16.6 8.6L18 10l-1.4 1.4M18 14H6M7.4 12.6L6 14l1.4 1.4" {...D} /></>,
  'switch-l3': <><rect x="2" y="6.5" width="20" height="11" rx="1.2" /><path d="M5 10h6M9.6 8.6L11 10l-1.4 1.4M11 14H5M6.4 12.6L5 14l1.4 1.4" {...D} /><circle cx="17.5" cy="12" r="3.2" /><path d="M17.5 9.8v4.4M15.3 12h4.4" {...D} /></>,
  firewall: <><rect x="2.5" y="4.5" width="19" height="15" rx="1" /><path d="M2.5 9.5h19M2.5 14.5h19M12 4.5v5M7.25 9.5v5M16.75 9.5v5M12 14.5v5" {...D} /></>,
  server: <><rect x="5" y="2.5" width="14" height="19" rx="1.2" /><path d="M5 9h14M5 15.5h14" {...D} /></>,
  olt: <><rect x="2" y="5" width="20" height="14" rx="1.2" /><path d="M2 12h20" {...D} /></>,
  onu: <><rect x="3" y="10" width="18" height="10" rx="1.5" /><path d="M7 10V3M17 10V3" {...D} /></>,
  ap: <><path d="M2.5 17.5c0-2 4.2-3.5 9.5-3.5s9.5 1.5 9.5 3.5-4.2 3.5-9.5 3.5-9.5-1.5-9.5-3.5Z" /><path d="M7.5 11.5c2.6-2 6.4-2 9 0M4 8.2c4.6-4 11.4-4 16 0" {...D} /></>,
  'ptp-radio': <><path d="M3 5.5c3.5-3.5 10.5-2.5 12 2.5 1.2 4.8-1.2 9-6 10.5C7.5 14.5 5 9.5 3 5.5Z" /><path d="M9 18.5v3M5.5 21.5h7M17.5 4.5c2 .8 3.5 2.4 4 4.5" {...D} /></>,
  desktop: <><rect x="2" y="3" width="20" height="14" rx="1.2" /><path d="M12 17v4M7 21.5h10" {...D} /></>,
  laptop: <><rect x="5" y="4" width="14" height="11" rx="1.2" /><path d="M2 20h20l-2.5-5h-15L2 20Z" /></>,
  cloud: <path d="M6.5 20C2.5 20 1.5 14.5 5 12.5 5.5 8.5 10 6.5 13 9c2-4 8.5-3 9 2 2.5.5 3.2 9-1.5 9H6.5Z" />,
  modem: <><rect x="2" y="12" width="20" height="8" rx="1.5" /><path d="M6.5 12L5 3.5M17.5 12L19 3.5" {...D} /></>,
  tower: <><path d="M12 3L5 21h14L12 3Z" /><path d="M8.5 15h7M10.5 10h3" {...D} /></>,
  phone: <><rect x="6" y="2" width="12" height="20" rx="2" /><path d="M10 18.5h4" {...D} /></>,
  rack: <><rect x="3.5" y="2" width="17" height="20" rx="1.2" /><path d="M3.5 8.7h17M3.5 15.3h17" {...D} /></>,
};

export function NetworkDeviceIcon({ kind, selected, ...props }: SVGProps<SVGSVGElement> & { kind: NetworkIconKind; selected?: boolean }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" data-icon={kind} {...common} {...(selected ? { stroke: 'var(--ng-primary, currentColor)', 'data-selected': '' } : {})} {...props}>
      {GLYPHS[kind]}
    </svg>
  );
}

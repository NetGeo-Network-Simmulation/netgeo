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

const BODY = 'color-mix(in srgb, currentColor 16%, transparent)';
const common = { fill: BODY, stroke: 'currentColor', strokeWidth: 1.5, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const };

// Original solid-silhouette set: tinted body, strong fg outline, solid fg detail marks.
// Drawn from generic device shapes (puck, slab, brick, tower); not derived from any vendor artwork.
const L = { fill: 'none' }; // outline-only detail
const S = { fill: 'currentColor', strokeWidth: 0 }; // solid detail

const GLYPHS: Record<NetworkIconKind, ReactElement> = {
  router: <><ellipse cx="12" cy="12" rx="9" ry="6.5" /><path d="M3 12v2.5c0 3.6 4 6.5 9 6.5s9-2.9 9-6.5V12" /><path d="M7 12h10M14.5 9.6l2.5 2.4-2.5 2.4M9.5 9.6L7 12l2.5 2.4M12 8.6v6.8M10 10.6l2-2 2 2" {...L} /></>,
  'switch-l2': <><rect x="2.5" y="7.5" width="19" height="9" rx="1.8" /><path d="M6 11.2h7m-2-1.6l2 1.6-2 1.6M18 13.2h-7m2-1.6l-2 1.6 2 1.6" {...L} /><path d="M5 19.5h2M17 19.5h2" /></>,
  'switch-l3': <><rect x="2.5" y="7.5" width="19" height="9" rx="1.8" /><path d="M5.5 10.8h5m-1.6-1.4l1.6 1.4-1.6 1.4M12 13.4H7m1.6-1.4L7 13.4l1.6 1.4" {...L} /><circle cx="17" cy="12" r="3.2" {...S} fillOpacity="0.9" /><path d="M15.2 12h3.6M17 10.2v3.6" stroke="var(--ng-bg-0, Canvas)" {...L} strokeWidth={1.1} /><path d="M5 19.5h2M17 19.5h2" /></>,
  firewall: <><rect x="3" y="4" width="18" height="16" rx="1" /><path d="M3 9.3h18M3 14.7h18M9 4v5.3M15 4v5.3M6 9.3v5.4M12 9.3v5.4M18 9.3v5.4M9 14.7V20M15 14.7V20" {...L} /><path d="M12 6.3c1.3 1.1 1.4 2-.1 2.7-.6-1.2-.6-1.8.1-2.7Z" {...S} /></>,
  server: <><rect x="5.5" y="2.8" width="13" height="18.4" rx="1.6" /><path d="M5.5 9h13M5.5 15h13" {...L} /><circle cx="8.6" cy="5.9" r="1" {...S} /><circle cx="8.6" cy="12" r="1" {...S} /><circle cx="8.6" cy="18.1" r="1" {...S} /><path d="M12 5.9h4M12 12h4M12 18.1h4" {...L} /></>,
  olt: <><rect x="2.5" y="5" width="19" height="14" rx="1.6" /><path d="M2.5 9.7h19M2.5 14.3h19" {...L} /><path d="M5.5 7.4h3M5.5 12h3M5.5 16.7h3" {...L} /><circle cx="12.5" cy="7.4" r="0.9" {...S} /><circle cx="15.4" cy="7.4" r="0.9" {...S} /><circle cx="12.5" cy="12" r="0.9" {...S} /><circle cx="15.4" cy="12" r="0.9" {...S} /><path d="M18.4 12l2-1.2M18.4 12l2 1.2M18.4 12h-1.2" {...L} strokeWidth={1.2} /></>,
  onu: <><rect x="4" y="9.5" width="16" height="9" rx="2" /><path d="M8 9.5V5.5M16 9.5V5.5" /><circle cx="8.5" cy="14" r="1" {...S} /><circle cx="11.7" cy="14" r="1" {...S} /><path d="M15 14h2.6" {...L} /></>,
  ap: <><ellipse cx="12" cy="17" rx="8" ry="3.2" /><path d="M4 17v1.4c0 1.8 3.6 3.2 8 3.2s8-1.4 8-3.2V17" {...L} /><path d="M8.2 12.8c2.2-1.7 5.4-1.7 7.6 0M5.4 9.8c3.7-3.2 9.5-3.2 13.2 0" {...L} /><circle cx="12" cy="15.2" r="1" {...S} /></>,
  'ptp-radio': <><path d="M4 6.5c3-3 8.6-2.3 10 1.7 1.2 3.6-1.2 7.4-5 8.4C8.4 13 6.4 9.2 4 6.5Z" /><path d="M9 16.6l-.4 3.2M5.8 20.6h6.4" /><path d="M16.2 5.6c2 .7 3.4 2.2 4 4.2M18.2 2.8c2.9.9 4.8 3.2 5.2 6" {...L} /><circle cx="9" cy="9" r="1.1" {...S} /></>,
  desktop: <><rect x="2.8" y="3.6" width="18.4" height="12.4" rx="1.4" /><rect x="5" y="5.8" width="14" height="8" rx="0.5" fill="currentColor" fillOpacity="0.14" strokeWidth={0.8} /><path d="M12 16v3.4M7.5 20.4h9" /></>,
  laptop: <><rect x="5.5" y="4.4" width="13" height="10.4" rx="1.3" /><rect x="7.4" y="6.2" width="9.2" height="6.8" rx="0.4" fill="currentColor" fillOpacity="0.14" strokeWidth={0.8} /><path d="M2.5 19.2h19l-2.2-4.4H4.7l-2.2 4.4Z" /></>,
  cloud: <><path d="M6.6 19c-3.4 0-4.8-4.3-2-6.1.2-3.4 4-5 6.7-3.2 1.7-3.3 7-2.4 7.6 1.6 3.5.6 3.5 7.7-1 7.7H6.6Z" /><path d="M8.5 14.5h7m-2-1.6l2 1.6-2 1.6" {...L} /></>,
  modem: <><rect x="3" y="12" width="18" height="7.5" rx="1.8" /><path d="M7.2 12L5.6 4.6M16.8 12l1.6-7.4" /><circle cx="7.5" cy="15.8" r="1" {...S} /><circle cx="10.7" cy="15.8" r="1" {...S} /><path d="M14 15.8h4" {...L} /></>,
  tower: <><path d="M12 7L6 21h12L12 7Z" /><path d="M8.6 15h6.8M10.3 11h3.4M7.4 18l9.2-3M16.6 18L7.4 15" {...L} /><circle cx="12" cy="5.4" r="1.4" {...S} /><path d="M8.6 3.2c-1.6 1.8-1.6 4.2 0 6M15.4 3.2c1.6 1.8 1.6 4.2 0 6M6 1.6c-3 3-3 8.2 0 11.2M18 1.6c3 3 3 8.2 0 11.2" {...L} strokeWidth={1.1} /></>,
  phone: <><rect x="6.5" y="2.5" width="11" height="19" rx="2.4" /><rect x="8.3" y="5" width="7.4" height="11" rx="0.6" fill="currentColor" fillOpacity="0.14" strokeWidth={0.8} /><circle cx="12" cy="18.8" r="0.9" {...S} /></>,
  rack: <><rect x="4" y="2.5" width="16" height="19" rx="1.4" /><path d="M4 8.8h16M4 15.2h16" {...L} /><circle cx="7.2" cy="5.7" r="0.9" {...S} /><circle cx="7.2" cy="12" r="0.9" {...S} /><circle cx="7.2" cy="18.3" r="0.9" {...S} /><path d="M11 5.7h6M11 12h6M11 18.3h6" {...L} /></>,
};

export function NetworkDeviceIcon({ kind, selected, ...props }: SVGProps<SVGSVGElement> & { kind: NetworkIconKind; selected?: boolean }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" data-icon={kind} {...common} {...props}>
      {GLYPHS[kind]}
      {selected && <circle cx="20" cy="4" r="2.2" fill="var(--ng-primary, currentColor)" stroke="none" data-accent />}
    </svg>
  );
}

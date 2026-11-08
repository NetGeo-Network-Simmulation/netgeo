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

/** Full vendor slug ("JUNIPER"); no device type -> no badge (the old name-prefix fallback cut words: "Switch" -> "SWIT"). */
export function vendorBadge(node: Pick<NodeModel, 'name' | 'device_type_id'>): string {
  return (node.device_type_id?.split(':', 1)[0] ?? '').replace(/[^a-z0-9]/gi, '').toUpperCase();
}

const common = { fill: 'none', stroke: 'currentColor', strokeWidth: 1.6, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const };

// Hand-drawn sketch set: original paths, slightly off-true corners (no uniform rects),
// light hatching in a faint stroke. Not derived from any vendor's icon artwork.
const H = { strokeWidth: 1, opacity: 0.45 };

const GLYPHS: Record<NetworkIconKind, ReactElement> = {
  router: <><path d="M3.2 9.4c5.6-.5 11.6-.4 17.7.1.3 2.6.2 5.2-.1 7.6-5.8.4-11.7.3-17.5 0-.3-2.6-.3-5.1-.1-7.7Z" /><path d="M6 13.5l3-2.6M6 13.5l3 2.4M18 13.5l-3-2.4M18 13.5l-3 2.6" /><path d="M5 18.2l2 1M9 18.4l2 1" {...H} /></>,
  'switch-l2': <><path d="M3 8.6c6-.4 12-.5 18 .1.2 2.6.2 5.1-.1 7.5-6 .3-12 .3-17.8 0-.3-2.5-.3-5-.1-7.6Z" /><path d="M6.2 11.2v1.8M9 11.3v1.8M11.9 11.2v1.8M14.8 11.3v1.8M17.7 11.2v1.8" /><path d="M5 18l2 1M9 18l2 1" {...H} /></>,
  'switch-l3': <><path d="M3 8.6c6-.4 12-.5 18 .1.2 2.6.2 5.1-.1 7.5-6 .3-12 .3-17.8 0-.3-2.5-.3-5-.1-7.6Z" /><path d="M7 12.6l2.4-2m-2.4 2l2.4 2m7.6-2l-2.4-2m2.4 2l-2.4 2M10.5 12.5h3" /><path d="M5 18l2 1M9 18l2 1" {...H} /></>,
  firewall: <><path d="M4.6 4.2c4.8-.3 9.6-.2 14.8 0 .2 5.2.2 10.6 0 15.6-4.9.3-9.9.3-14.9.1-.2-5.2-.2-10.5.1-15.7Z" /><path d="M4.7 9.4c4.9.3 9.8.2 14.6 0M4.6 14.6c5 .3 9.9.2 14.7 0M9.6 4.3c.2 1.7.1 3.4 0 5m4.6.1c.2 1.9.1 3.6 0 5.2M9.7 14.6c.2 1.8.1 3.4 0 5.2" /><path d="M6 6.5l2 1M16 11.5l2 1" {...H} /></>,
  server: <><path d="M5.2 3.4c4.5-.3 9-.3 13.6 0 .2 5.7.2 11.5 0 17.2-4.6.3-9.1.3-13.6 0-.3-5.8-.3-11.5 0-17.2Z" /><path d="M5.3 9.2c4.4.2 8.9.2 13.4 0M5.2 14.9c4.5.2 8.9.2 13.5 0M8 6.3h4.4M8 12h4.4M8 17.7h4.4M16 6.3h.01M16 12h.01M16 17.7h.01" /><path d="M7.5 7.8l1.5.7M7.5 13.5l1.5.7" {...H} /></>,
  olt: <><path d="M3 6.3c6-.4 12-.4 18 .1.3 3.8.3 7.5 0 11.3-6 .4-12 .4-18 0-.3-3.8-.3-7.6 0-11.4Z" /><path d="M6 9.6c1.6.1 3.2.1 4.8 0M6 14.2c1.6.1 3.2.1 4.8 0M14 9v6M17.5 9.1v5.9" /><path d="M5.5 11.4l3 .2" {...H} /></>,
  onu: <><path d="M5.2 9c4.5-.5 9.2-.4 13.7 0 .4 2.9.3 5.8 0 8.6-4.6.4-9.2.4-13.7 0-.4-2.9-.4-5.7 0-8.6Z" /><path d="M8.6 13.3h.01M11.5 13.3h.01M14.4 13.4h1.8M9 9V5.3m6 3.6V5.4M8.7 5.3h6.5" /><path d="M7 15.5l2 .8" {...H} /></>,
  ap: <><path d="M6.4 15.6c1.7-1.3 9.3-1.3 11.2 0 .2 1.7-.2 2.7-1 3.2-2.7.6-6.4.6-9.1 0-.9-.6-1.3-1.7-1.1-3.2Z" /><path d="M8.6 12.4c2.1-1.8 4.7-1.8 6.8 0M5.6 9.6c3.7-3.4 9.1-3.4 12.8-.1M12 12.6v.01" /><path d="M8.5 17.2l2 .5" {...H} /></>,
  'ptp-radio': <><path d="M5.2 5.4c3.6-1.7 7.4.4 8.4 3.9.8 3.2-1 6.7-4.4 8.1-.9-3.9-1.8-8.3-4-12Z" /><path d="M9.2 17.4l-.5 3.1M7 20.6h5M14.8 5.6c2.2.6 3.8 2.3 4.4 4.5M16.5 2.9c3 .9 5.1 3.3 5.7 6.2" /><path d="M7 8l2.2 3.3M8.5 7.2l2.6 3.8" {...H} /></>,
  desktop: <><path d="M3.3 4.6c5.7-.4 11.5-.4 17.4 0 .3 3.9.3 7.7 0 11.6-5.8.3-11.6.3-17.3 0-.3-3.9-.3-7.8-.1-11.6Z" /><path d="M8.2 20.6c2.6-.3 5.1-.3 7.7 0M12 16.3c.1 1.4.1 2.8 0 4.2" /><path d="M5.8 7l3 .1M5.8 9.5l5 .1" {...H} /></>,
  laptop: <><path d="M6 5.2c3.9-.3 8-.3 12 0 .2 3.5.2 7 0 10.6-4 .2-8 .2-12 0-.2-3.6-.2-7.1 0-10.6Z" /><path d="M2.8 19.2c6.2-.5 12.2-.5 18.4 0l-2.1-3.5H4.9l-2.1 3.5Z" /><path d="M8 7.5l2.5.1M8 10l4 .1" {...H} /></>,
  cloud: <><path d="M6.2 18.4c4-.4 8-.4 11.8 0 3.4-.4 4.6-5 .8-7.4-.8-4.6-6.4-6.4-9.4-3.2-1.3-.7-3.2.1-3.7 2.1-3.1.8-2.9 7.8.5 8.5Z" /><path d="M8 15.6l3-2.8M11 15.8l3.6-3.3" {...H} /></>,
  modem: <><path d="M3.6 12.6c5.6-.5 11.2-.5 16.8 0 .3 2.1.3 4.1 0 6.2-5.6.4-11.2.4-16.8 0-.3-2.1-.3-4.1 0-6.2Z" /><path d="M7.2 12.5L5.8 4.6M16.8 12.5l1.4-7.9" /><path d="M7 15.7h.01M10 15.7h.01M13 15.8h3.6" /><path d="M6 17.8l2 .5" {...H} /></>,
  tower: <><path d="M12 8.2L6.4 20.8M12 8.2l5.6 12.6M8.2 16.4c2.6.5 5.1.5 7.7 0M9.6 12.8c1.6.3 3.1.3 4.7 0M6.4 20.8l11.2.1" /><path d="M12 8.2v-.01M8.4 5.4c-1.4 1.5-1.4 3.7 0 5.2M15.6 5.4c1.4 1.5 1.4 3.7 0 5.2M5.8 3.4c-2.6 2.6-2.6 6.5 0 9M18.2 3.4c2.6 2.6 2.6 6.5 0 9" /><path d="M9.5 17.5l5 .5" {...H} /></>,
  phone: <><path d="M7.6 3.2c2.9-.3 5.9-.3 8.8 0 .4 5.9.4 11.8 0 17.6-2.9.3-5.9.3-8.8 0-.3-5.9-.3-11.7 0-17.6Z" /><path d="M10.4 5.9h3.2M11.8 18.1h.01" /><path d="M9.5 8.5l5 .2M9.5 11l3 .1" {...H} /></>,
  rack: <><path d="M5 3.2c4.6-.3 9.2-.3 14 0 .3 5.9.3 11.8 0 17.6-4.7.3-9.4.3-14 0-.3-5.9-.3-11.7 0-17.6Z" /><path d="M5.2 8.2c4.5.2 8.9.2 13.6 0M5.1 13.2c4.6.2 9.1.2 13.8 0M8 5.7h.01M8 10.7h.01M8 16.7h.01M11.4 5.7h5M11.5 10.7h5M11.4 16.7h5" /><path d="M7 19l2 .1M15 19l2 .1" {...H} /></>,
};

export function NetworkDeviceIcon({ kind, ...props }: SVGProps<SVGSVGElement> & { kind: NetworkIconKind }) {
  return <svg viewBox="0 0 24 24" aria-hidden="true" data-icon={kind} {...common} {...props}>{GLYPHS[kind]}</svg>;
}

import type { CableMedia, IfaceType, Interface, LinkType } from '@/api/types';

export type CableChoice = 'auto' | CableMedia | 'wireless';

const MEDIA_BY_PORT: Record<IfaceType, readonly CableChoice[]> = {
  eth: ['cat5e', 'cat6', 'cat6a'],
  sfp: ['mmf_om3', 'mmf_om4', 'smf_os2', 'dac'],
  sfp28: ['mmf_om3', 'mmf_om4', 'smf_os2', 'dac'],
  qsfp: ['mmf_om3', 'mmf_om4', 'smf_os2', 'dac'],
  gpon: ['gpon_drop', 'smf_os2'],
  wifi: ['wireless'],
};

export interface PortCompatibility {
  ok: boolean;
  reason: string;
  media: CableMedia | null;
  linkType: LinkType;
}

/** Cable media both ports take. */
export const sharedMedia = (a: Interface, b: Interface): CableChoice[] =>
  (MEDIA_BY_PORT[a.type] ?? []).filter((media) => (MEDIA_BY_PORT[b.type] ?? []).includes(media));

export function portCompatibility(a: Interface, b: Interface, choice: CableChoice): PortCompatibility {
  const shared = sharedMedia(a, b);
  const picked = choice === 'auto' ? shared[0] : choice;
  if (!picked || picked === 'auto' || !shared.includes(picked)) {
    return {
      ok: false,
      reason: `${a.name.replace(/^Auto-provision /, 'new port ')} (${a.type}) and ${b.name.replace(/^Auto-provision /, 'new port ')} (${b.type}) do not share ${choice === 'auto' ? 'a compatible medium' : choice}.`,
      media: null,
      linkType: 'virtual',
    };
  }
  if (picked === 'wireless') return { ok: true, reason: 'Wireless radios are compatible.', media: null, linkType: 'wireless' };
  const linkType: LinkType = ['mmf_om3', 'mmf_om4', 'smf_os2', 'gpon_drop'].includes(picked) ? 'fiber' : 'copper';
  return { ok: true, reason: `${picked}, ${Math.min(a.speed, b.speed)} Mbps`, media: picked, linkType };
}

/** An unused `-sfp` twin of a copper port in the same slot (`TwoPointFiveGigE0/0/1` + `GigabitEthernet0/0/1-sfp`): one physical port, not a second choice (R19-13). */
export function isComboTwin(p: Interface, all: Interface[]): boolean {
  if (!p.name.endsWith('-sfp') || p.peer_link_id != null) return false;
  const slot = (n: string) => /(\d+(?:\/\d+)*)$/.exec(n)?.[1];
  const base = p.name.slice(0, -4);
  return all.some((o) => !o.name.endsWith('-sfp') && (o.name === base || (slot(base) !== undefined && slot(o.name) === slot(base))));
}

/** The node's ports, plus "Auto-provision ethN" (id = node id: the backend mints the port) when none is free (RC8 N03). */
export function candidatePorts(interfaces: Interface[], nodeId: string): Interface[] {
  if (interfaces.some((i) => i.peer_link_id == null && i.type !== 'wifi')) return interfaces;
  const names = new Set(interfaces.map((i) => i.name));
  let n = 0;
  while (names.has(`eth${n}`)) n += 1;
  return [...interfaces, {
    id: nodeId,
    node_id: nodeId,
    name: `Auto-provision eth${n}`,
    type: 'eth',
    ip: [],
    mac: '',
    speed: 1000,
    mtu: 1500,
    peer_link_id: null,
    admin_enabled: true,
    poe_enabled: false,
  }];
}

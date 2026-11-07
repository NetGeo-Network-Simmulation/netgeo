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

export function portCompatibility(a: Interface, b: Interface, choice: CableChoice): PortCompatibility {
  const shared = MEDIA_BY_PORT[a.type].filter((media) => MEDIA_BY_PORT[b.type].includes(media));
  const picked = choice === 'auto' ? shared[0] : choice;
  if (!picked || picked === 'auto' || !shared.includes(picked)) {
    return {
      ok: false,
      reason: `${a.name} (${a.type}) and ${b.name} (${b.type}) do not share ${choice === 'auto' ? 'a compatible medium' : choice}.`,
      media: null,
      linkType: 'virtual',
    };
  }
  if (picked === 'wireless') return { ok: true, reason: 'Wireless radios are compatible.', media: null, linkType: 'wireless' };
  const linkType: LinkType = ['mmf_om3', 'mmf_om4', 'smf_os2', 'gpon_drop'].includes(picked) ? 'fiber' : 'copper';
  return { ok: true, reason: `${picked} · ${Math.min(a.speed, b.speed)} Mbps`, media: picked, linkType };
}

export function candidatePorts(interfaces: Interface[], nodeId: string): Interface[] {
  if (interfaces.length) return interfaces;
  return [{
    id: nodeId,
    node_id: nodeId,
    name: 'Auto-provision eth0',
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

/** True when a link end names a port no stored node owns yet (the backend auto-provisioned it, e.g. a host's eth0),
 *  so the edge cannot attach until the node list is refreshed. */
export function hasUnknownPort(nodes: Iterable<{ interfaces: { id: string }[] }>, ifaceIds: string[]): boolean {
  const known = new Set<string>();
  for (const n of nodes) for (const i of n.interfaces) known.add(i.id);
  return ifaceIds.some((id) => !known.has(id));
}

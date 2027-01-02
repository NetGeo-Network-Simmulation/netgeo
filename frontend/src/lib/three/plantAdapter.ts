/**
 * plantAdapter — the only place that translates a project's `Topology` into
 * the `BuildOptions` the 2.5D scene builder (rack3d.ts) consumes. Replaces
 * the handoff prototype's hard-coded `FITOUT`/`LINKS` (NG-PH3D P1).
 *
 * Port ordinals are derived from `frontPortList()` (rack/portList.ts)
 * — the same walk the 2D rack elevation already uses to place cable ends on
 * real ports — rather than a second port-layout implementation. rack3d's own
 * `portLayout()` only understands one port *type* per device and assigns
 * ordinals 0..n-1 in array order, so what this file needs from
 * `frontPortList()` is its ordinal walk: the
 * order in which a device type's real front-panel slots line up with
 * `node.interfaces`. That order is exactly what rack3d expects.
 */
import type { Cable, CableMedia, LinkModel, NodeKind, NodeModel, PowerFeed, Rack, Topology } from '@/api/types';
import type { DeviceType as CatalogEntry, InletType, ModuleType } from '@/api/client';
import { frontPortList, IFACE_PORT } from '@/components/rack/portList';
import { resolveDeviceType, type PortType as CatalogPortType } from '@/components/rack/deviceTypes';
import { chassisFamilyForDeviceSlug, chassisFamilyForType, type ChassisFamily } from './bootAssets';
import { emptyModuleFor, moduleAnchor } from './moduleAssets';
import { DEFAULT_OUTLET_STANDARD } from './rackHardware';
import {
  devicePortWorld,
  RACK_SPECS,
  stockLength,
  U,
  type BuildOptions,
  type DeviceDef,
  type DeviceKind,
  type LinkDef,
  type MountedDevice,
  type PortType,
  type PowerInletDef,
  type RackPowerDomain,
  type RackBay,
  type Registry, HEAVY_KG, type CableMeta } from './rack3d';

export const DEFAULT_ENCLOSURE = 'apc';

/** NodeKind → rack3d chassis art. rack3d has no dedicated router/host/ap/cpe/
 *  cloud model; those render as a generic 1U switch chassis until P5/P6 adds
 *  more art. odf/patch/duct (passive infra) have no NodeKind at all — they
 *  only ever existed as prototype fixtures, so there is nothing to map them
 *  from. */
const KIND_MAP: Partial<Record<NodeKind, DeviceKind>> = {
  switch: 'switch',
  firewall: 'fw',
  server: 'server',
  olt: 'olt',
};

const PASSIVE_KIND_BY_CLASS: Record<string, DeviceKind> = {
  'patch-panel-copper': 'patch',
  'patch-panel-fiber': 'odf',
  pdu: 'pdu',
  'cable-manager': 'duct',
};

/** Catalog port type → rack3d's coarser port-type set. Exported for direct
 *  unit testing (plantAdapter.ptypeMap.test.ts) — `fxs` (RJ-11 voice) must
 *  never collapse into 'rj45' (physically a different, smaller connector;
 *  keputusan Surya 2026-09-06). */
export const PTYPE_MAP: Record<CatalogPortType, PortType> = {
  rj45: 'rj45',
  'console-rj45': 'rj45',
  sfp: 'sfp28',
  sfp28: 'sfp28',
  qsfp28: 'qsfp28',
  pon: 'pon',
  usb: 'rj45',
  lc: 'lc',
  c13: 'bay',
  c20: 'bay',
  fxs: 'fxs',
};

/** Backend `CableMedia` (9 values) → rack3d `MEDIA` key (22-PLANT-3D-PLAN §4.P1.a). */
const MEDIA_MAP: Record<CableMedia, string> = {
  cat5e: 'cat6a',
  cat6: 'cat6a',
  cat6a: 'cat6a',
  mmf_om3: 'om3',
  mmf_om4: 'om4',
  smf_os2: 'os2',
  dac: 'dac',
  coax: 'coax',
  gpon_drop: 'os2apc',
};

/** rack3d `MEDIA` key → backend `CableMedia`, for saving a new patch made in
 *  the 3D view (NG-PH3D P2). `MEDIA_MAP` above is lossy (9 backend values →
 *  7 visual ones), so this is a representative preimage per visual key, not
 *  a true inverse. Only covers the keys `mediaFor()` in rack3d.ts can
 *  actually produce; 'mpo' has no backend media at all (P1 §5 dead code) so
 *  it falls back to the closest real fiber trunk type. */
const VISUAL_TO_CABLE_MEDIA: Record<string, CableMedia> = {
  cat6a: 'cat6a',
  os2: 'smf_os2',
  om3: 'mmf_om3',
  om4: 'mmf_om4',
  dac: 'dac',
  coax: 'coax',
  os2apc: 'gpon_drop',
  mpo: 'mmf_om4',
};

export function cableMediaForVisual(visualKey: string): CableMedia {
  return VISUAL_TO_CABLE_MEDIA[visualKey] ?? 'cat6a';
}

const DEAD_LINK_STATUS = new Set(['down', 'admin_down', 'errored']);

function hexNum(hex: string, fallback: number): number {
  const n = Number.parseInt(hex.replace('#', ''), 16);
  return Number.isFinite(n) ? n : fallback;
}

const VIRTUAL_IFACE = /^(lo|vlan|br|bond|docker|tun|port-channel|irb)/i;

/** A device's cableable ports in rack3d ordinal order: those of its panel, then those its modules and NICs add. */
function cablePorts(node: NodeModel, deviceTypesById?: Map<string, CatalogEntry>): { ifaceId: string; name: string; type: PortType }[] {
  const front = frontPortList(node, deviceTypesById).flatMap((port) => port.iface ? [{ iface: port.iface, type: PTYPE_MAP[port.type] }] : []);
  const placed = new Set(front.map((port) => port.iface.id));
  const added = (node.interfaces ?? []).flatMap((iface) => {
    const type = placed.has(iface.id) ? undefined : IFACE_PORT[iface.type];
    return type ? [{ iface, type: PTYPE_MAP[type] }] : [];
  });
  return [...front, ...added].filter(({ iface }) => !VIRTUAL_IFACE.test(iface.name)).map(({ iface, type }) => ({ ifaceId: iface.id, name: iface.name, type }));
}

/** Real front-panel port families in left-to-right order — e.g. a switch's
 *  48× RJ45 access bank followed by 4× SFP+ uplinks render as two distinct
 *  connector families in rack3d, instead of the old single "most common
 *  type wins" collapse. Run-length-encoded from `cablePorts()`. */
function devicePortGroups(ports: readonly { type: PortType }[]): { type: PortType; count: number }[] {
  const groups: { type: PortType; count: number }[] = [];
  for (const { type: mapped } of ports) {
    const last = groups[groups.length - 1];
    if (last && last.type === mapped) last.count++;
    else groups.push({ type: mapped, count: 1 });
  }
  return groups;
}

/** A rack's effective domain. A rectifier/DC plant in the rack selects DC;
 *  otherwise the saved choice (AC by default) wins. */
export function effectiveRackPowerDomain(
  rack: Rack,
  nodes: readonly NodeModel[],
  deviceTypesById?: Map<string, CatalogEntry>,
): RackPowerDomain {
  if (rack.power_domain === 'mixed') return 'mixed';
  const hasPlant = nodes.some((node) => node.rack_id === rack.id
    && deviceTypesById?.get(node.device_type_id ?? '')?.power_source?.kind?.match(/^(rectifier|dc-pdu)/));
  return hasPlant ? 'dc' : rack.power_domain === 'dc' ? 'dc' : 'ac';
}

/** Most the -48 V devices of a rack draw together; null when one of them has no published figure. */
function dcLoadOf(devices: readonly DeviceDef[], nodes: readonly NodeModel[], deviceTypesById?: Map<string, CatalogEntry>): number | null {
  const own = devices.filter((d) => d.powerInlets?.some((i) => i.domain === 'dc')).map((d) => deviceTypesById?.get(nodes.find((n) => n.id === d.id)?.device_type_id ?? '')?.power_watts_max);
  return own.some((w) => w == null) ? null : own.reduce<number>((sum, w) => sum + w!, 0);
}

/** The inlet of a supply whose maker does not publish it. AC: a C14 up to what its 10 A carry at 230 V (IEC 60320-1), above that a C20. */
const usualInlet = (domain: 'ac' | 'dc', ratedW?: number | null): InletType => (domain === 'dc' ? 'dc-ring-lug' : (ratedW ?? 0) > 2300 ? 'iec-c20' : 'iec-c14');

/** A rack is drawn with two PDU strips: cords of a third source (C) go to the strip of B. */
const strip = (side?: PowerFeed['side']) => (side === 'C' ? 'B' : side);

function powerInletsForNode(
  node: NodeModel,
  pack: CatalogEntry | undefined,
  modulesById?: Map<string, ModuleType>,
  feeds: readonly PowerFeed[] = [],
): PowerInletDef[] | undefined {
  if (pack?.power_source && ['battery', 'dc-pdu'].includes(pack.power_source.kind ?? '')) return []; // wired by the plant itself, no mains cord
  const psuSlots = (pack?.slots ?? []).filter((slot) => slot.accepts.includes('psu'));
  const feedBySlot = new Map(feeds.filter((feed) => feed.to_node_id === node.id && feed.to_psu)
    .map((feed) => [feed.to_psu!, feed]));
  if (psuSlots.length > 0) {
    if (node.installed_modules === null || node.installed_modules === undefined) {
      if (!psuSlots.some((slot) => slot.default_module)) return [];
    }
    if (node.installed_modules?.length === 0) return [];
    const rows = psuSlots.flatMap((slot, index): PowerInletDef[] => {
      const part = node.installed_modules === null || node.installed_modules === undefined
        ? slot.default_module ?? undefined
        : node.installed_modules.find((module) => module.slot_id === slot.id)?.part;
      if (!part) return [];
      const module = modulesById?.get(part);
      const input = module?.input ?? pack?.power_supply?.input;
      const domain = input === 'dc' ? 'dc' : input === 'ac' || input === 'ac-hvdc' ? 'ac' : null;
      if (!domain) return [];
      const inferredInlet = !module?.inlet_type;
      const inletType = module?.inlet_type ?? usualInlet(domain, module?.power?.rated_w);
      const feed = feedBySlot.get(slot.id);
      return [{
        slotId: slot.id, domain, inletType, part,
        side: strip(feed?.side) ?? (index % 2 === 0 ? 'A' : 'B'),
        feedId: feed?.id, circuitId: feed?.circuit_id ?? undefined, sourceDev: feed?.from_node_id ?? undefined,
        inferred: inferredInlet || !feed, ...(inferredInlet ? { unpublished: true } : {}),
      }];
    });
    return rows;
  }
  const fixed = pack?.power_supply;
  if (fixed?.input && fixed.count) {
    // External AC adapter (wall-wart/brick): its mains side plugs into the PDU, even when the device input is DC.
    const domain = fixed.kind === 'external-adapter' ? 'ac'
      : fixed.input === 'dc' ? 'dc' : fixed.input === 'ac' || fixed.input === 'ac-hvdc' ? 'ac' : null;
    if (!domain) return undefined;
    const known = fixed.kind === 'external-adapter' ? null : fixed.inlet_type;
    return Array.from({ length: fixed.count }, (_, index) => {
      const slotId = `fixed${index + 1}`;
      const feed = feedBySlot.get(slotId);
      return {
        slotId, domain,
        inletType: known ?? usualInlet(domain, fixed.rated_w),
        side: strip(feed?.side) ?? (index % 2 === 0 ? 'A' : 'B'),
        feedId: feed?.id, circuitId: feed?.circuit_id ?? undefined, sourceDev: feed?.from_node_id ?? undefined,
        inferred: true, ...(known ? {} : { unpublished: true }),
        ...(fixed.kind === 'external-adapter' ? { adapter: true } : {}),
      };
    });
  }
  return undefined;
}

/** One rack's placed devices, plus the port ordinal each of its interfaces
 *  landed on (needed to resolve LinkDef port indices below). Nodes with an
 *  invalid or RU-colliding placement are skipped, not thrown. */
function adaptRackDevices(
  rack: Rack,
  nodes: NodeModel[],
  deviceTypesById?: Map<string, CatalogEntry>,
  modulesById?: Map<string, ModuleType>,
  powerFeeds: readonly PowerFeed[] = [],
): { devices: DeviceDef[]; ordinals: Map<string, number>; ifaceByDevPort: Map<string, string> } {
  const devices: DeviceDef[] = [];
  const ordinals = new Map<string, number>();
  const ifaceByDevPort = new Map<string, string>();
  const occupied = new Set<number>();

  for (const node of nodes) {
    if (node.rack_id !== rack.id) continue;
    const pack = node.device_type_id ? deviceTypesById?.get(node.device_type_id) : undefined;
    const packedSpan = pack?.physical?.ru;
    const span = typeof packedSpan === 'number' && packedSpan >= 1 ? packedSpan : node.ru_span ?? 1;
    const start = node.ru_start;
    if (start == null || span < 1 || start < 1 || start + span - 1 > rack.ru_height) continue;
    const cells = Array.from({ length: span }, (_, i) => start + i);
    if (cells.some((c) => occupied.has(c))) continue; // colliding placement — skip, don't crash
    for (const c of cells) occupied.add(c);

    const dt = resolveDeviceType(node.kind, pack);
    const powerInlets = powerInletsForNode(node, pack, modulesById, powerFeeds);
    const chassisAsset = pack?.chassis_asset?.includes(':')
      ? pack.chassis_asset as `${string}:${string}`
      : chassisFamilyForDeviceSlug(dt.slug);
    const moduleMounts = (pack?.slots ?? []).flatMap((slot) => {
      if (!moduleAnchor(slot.id)) return [];
      const explicit = node.installed_modules?.find((module) => module.slot_id === slot.id)?.part;
      const part = explicit ?? (node.installed_modules == null ? slot.default_module : undefined)
        ?? slot.blank_part
        ?? emptyModuleFor(chassisAsset, slot.id);
      return part ? [{ slotId: slot.id, part }] : [];
    });
    // Bay LEDs mirror the backend verdict (see modules.power_health): no PSU -> all off, 1 of >=2 -> amber, else green.
    const psuSlots = (pack?.slots ?? []).filter((slot) => slot.accepts.includes('psu'));
    const filled = (slot: { id: string; blank_part?: string | null }) => {
      const part = moduleMounts.find((mount) => mount.slotId === slot.id)?.part;
      return Boolean(part && part !== slot.blank_part && !/blank/i.test(part));
    };
    const psuCount = psuSlots.filter(filled).length;
    const dead = node.power_state === 'off' || (psuSlots.length > 0 && psuCount === 0);
    const bayLeds = (pack?.slots ?? []).flatMap((slot) => {
      if (!/^(psu|fan)\d+$/.test(slot.id)) return [];
      const state = dead || !filled(slot) ? 'off' as const
        : slot.accepts.includes('psu') && psuCount < 2 && psuSlots.length >= 2 ? 'amber' as const : 'green' as const;
      return [{ slotId: slot.id, state }];
    });
    const devicePorts = cablePorts(node, deviceTypesById);
    const orderedIfaceIds = devicePorts.map((port) => port.ifaceId);
    orderedIfaceIds.forEach((ifaceId, ordinal) => {
      ordinals.set(ifaceId, ordinal);
      ifaceByDevPort.set(`${node.id}:${ordinal}`, ifaceId);
    });

    devices.push({
      id: node.id,
      u: start,
      h: span,
      kind: (pack?.power_source?.kind?.startsWith('rectifier') ? 'rectifier' as const : undefined)
        || (pack?.device_class && PASSIVE_KIND_BY_CLASS[pack.device_class])
        || KIND_MAP[node.kind] || 'switch',
      brand: dt.brand.label,
      model: dt.model,
      accent: hexNum(dt.brand.accent, 0x847e75),
      chassis: hexNum(dt.brand.chassis, 0x1c1c1a),
      ports: orderedIfaceIds.length,
      portNames: devicePorts.map((port) => port.name),
      portGroups: orderedIfaceIds.length ? devicePortGroups(devicePorts) : undefined,
      // drawn with the "approximate shape" border: no product, or one whose maker does not publish the size
      generic: !pack || pack.generic || pack.size_estimated || pack.physical?.width_mm == null || pack.physical.depth_mm == null,
      bodyWidthM: pack?.physical?.width_mm != null ? pack.physical.width_mm / 1000 : undefined,
      weightKg: pack?.physical?.weight_kg ?? pack?.physical?.weight_max_kg ?? undefined,
      bodyDepthM: pack?.physical?.depth_mm != null ? pack.physical.depth_mm / 1000 : undefined,
      rackMounted: dt.rackMounted,
      chassisAsset,
      hasLcd: dt.hasLcd,
      moduleMounts,
      optics: (node.installed_modules ?? []).flatMap((m) => {
        const port = m.port ? devicePorts.findIndex((p) => p.name === m.port) : -1;
        return port >= 0 ? [{ port, part: m.part }] : [];
      }),
      powerInlets,
      bayLeds,
    });
  }
  return { devices, ordinals, ifaceByDevPort };
}

/** "brand model" without repeating the vendor the model name already starts with (F5). */
export function deviceLabel(brand: string, model: string): string {
  return model.toLowerCase().startsWith(brand.toLowerCase()) ? model : `${brand} ${model}`;
}

/** Every real rack in `topology` that belongs to `siteId` ('' / null bucket
 *  for a rack with no site), in the topology's own order — the incremental-
 *  reveal contract (Surya's spec): whatever the backend returns for the
 *  currently viewed site, no more, no fewer, no manual A/B picking. */
export function racksForSite(racks: Rack[], siteId: string | null): string[] {
  return racks.filter((r) => (r.site_id ?? null) === siteId).map((r) => r.id);
}

/** Rack creation follows the site on screen unless the user selects another. */
export function rackSiteForView(viewSiteId: string, chosenSiteId: string | null): string {
  return chosenSiteId ?? viewSiteId;
}

/**
 * Build the N-bay scene input from a real project. `rackIds` is the
 * left-to-right row of real racks to show (NG-PH3D P41: was a fixed
 * rackAId/rackBId pair — rack3d.ts now lays out however many bays it's
 * given). Unknown ids are dropped. Returns null when that resolves to zero
 * real racks — the caller must not build a scene at all in that case
 * (buildScene's own contract: at least one real bay, see its BuildOptions
 * comment).
 */
export function adaptTopology(
  topology: Topology,
  rackIds: string[],
  /** N4: caller's already-fetched /device-types list, keyed by id — resolves
   *  each node's `device_type_id` to real pack port data for its faceplate. */
  deviceTypesById?: Map<string, CatalogEntry>,
  /** Installed/default PSU metadata (`input`, `inlet_type`) from `/module-types`. */
  modulesById?: Map<string, ModuleType>,
  /** Saved power edges, used to preserve the A/B side and circuit identity. */
  powerFeeds: readonly PowerFeed[] = [],
): (BuildOptions & { ifaceByDevPort: Map<string, string>; cableIds: string[] }) | null {
  const allRacks = topology.racks ?? [];
  const rackById = new Map(allRacks.map((r) => [r.id, r]));
  const shown = rackIds.map((id) => rackById.get(id)).filter((r): r is Rack => !!r);
  if (shown.length === 0) return null;

  const nodes = topology.nodes ?? [];
  const nodeByIface = new Map<string, NodeModel>();
  for (const node of nodes) {
    for (const iface of node.interfaces ?? []) nodeByIface.set(iface.id, node);
  }

  const bays: RackBay[] = [];
  const ordinalsByIface = new Map<string, number>();
  const devIdToKey = new Map<string, string>();
  const ifaceByDevPort = new Map<string, string>();
  const nodeById = new Map(nodes.map((n) => [n.id, n]));
  const mounted = (topology.sites ?? []).filter((s) => shown.some((r) => r.site_id === s.id)).flatMap((s) => s.room?.mounts ?? []).flatMap((m): MountedDevice[] => {
    const n = nodeById.get(m.id), type = n?.device_type_id ? deviceTypesById?.get(n.device_type_id) : undefined;
    return n && !n.rack_id ? [{ id: n.id, name: n.name, chassisAsset: (type && chassisFamilyForType(type)) as ChassisFamily | undefined }] : [];
  });
  for (const rack of shown) {
    const { devices, ordinals, ifaceByDevPort: devPorts } =
      adaptRackDevices(rack, nodes, deviceTypesById, modulesById, powerFeeds);
    bays.push({
      key: rack.id, name: rack.name, dcLoadW: dcLoadOf(devices, nodes, deviceTypesById), enclosure: rack.enclosure_profile ?? DEFAULT_ENCLOSURE, devices, ruHeight: rack.ru_height, row: rack.row_id,
      powerDomain: effectiveRackPowerDomain(rack, nodes, deviceTypesById),
      outletStandard: topology.sites?.find((site) => site.id === rack.site_id)?.outlet_standard ?? DEFAULT_OUTLET_STANDARD,
    });
    for (const d of devices) devIdToKey.set(d.id, rack.id);
    for (const [ifaceId, ordinal] of ordinals) ordinalsByIface.set(ifaceId, ordinal);
    for (const [key, ifaceId] of devPorts) ifaceByDevPort.set(key, ifaceId);
  }

  const linkById = new Map<string, LinkModel>((topology.links ?? []).map((l) => [l.id, l]));
  const links: LinkDef[] = [];
  // Parallel to `links` (same index) — the backend Cable id that realizes
  // each entry, so a caller can PATCH the right row back (NG-PH3D P3 §5:
  // recompute length_m after a placement change, reusing this join instead
  // of re-deriving it a second time).
  const cableIds: string[] = [];
  for (const cable of (topology.cables ?? []) as Cable[]) {
    const link = linkById.get(cable.link_id);
    if (!link) continue;
    const aNode = nodeByIface.get(link.a_iface);
    const bNode = nodeByIface.get(link.b_iface);
    if (!aNode || !bNode) continue;
    const aIn = devIdToKey.has(aNode.id);
    const bIn = devIdToKey.has(bNode.id);
    // NG-PH3D 3e (Surya): a link with exactly one endpoint outside the shown
    // bays — a different site, or a wireless radio on a tower with no rack
    // of its own — is kept, not dropped; rack3d.ts routes the in-scene half
    // up into the cable tray and caps it there instead of reaching a real
    // far-end position. Only drop a link when NEITHER end is shown.
    if (!aIn && !bIn) continue;
    const aOrd = aIn ? ordinalsByIface.get(link.a_iface) : 0;
    const bOrd = bIn ? ordinalsByIface.get(link.b_iface) : 0;
    // the in-scene endpoint still needs a real cable-able front port; the
    // off-scene one never renders, so its ordinal is a harmless placeholder
    if ((aIn && aOrd === undefined) || (bIn && bOrd === undefined)) continue;
    links.push({
      a: [aNode.id, aOrd ?? 0],
      b: [bNode.id, bOrd ?? 0],
      m: MEDIA_MAP[cable.media] ?? 'cat6a',
      live: !DEAD_LINK_STATUS.has(link.status ?? 'up'),
      endpoints: cable.transceivers?.map((optic) => optic ? ({
        vendor: optic.vendor || 'generic',
        sku: optic.sku || 'generic',
        connector: optic.connector ?? 'generic',
        headFamily: optic.head_family ?? 'generic',
      }) : undefined) as LinkDef['endpoints'],
      cable: {
        profileKey: cable.cable_profile ?? undefined,
        stockLengthM: cable.stock_length_m ?? undefined,
        dressing: cable.dressing ?? undefined,
      },
    });
    cableIds.push(cable.id);
    const far = aIn ? bNode : aNode;
    if (aIn !== bIn && far.kind === 'cloud') links[links.length - 1]!.outside = far.name;
  }
  // what hangs on the ceiling or a wall of a room is fed by the fixed cabling of the building: drawn without a cable record too
  // A cloud is the provider's side: nothing stands in the room for it, its line leaves through the wall. It is drawn without
  // a cable record as well, because no patch cord is ever planned to it.
  const drawn = new Set((topology.cables ?? []).map((c) => c.link_id));
  for (const link of linkById.values()) {
    const ends = [nodeByIface.get(link.a_iface), nodeByIface.get(link.b_iface)];
    const near = ends.findIndex((n) => n && devIdToKey.has(n.id)), far = ends[1 - near];
    const ordinal = near < 0 ? undefined : ordinalsByIface.get(near ? link.b_iface : link.a_iface);
    const hangs = !!far && mounted.some((m) => m.id === far.id);
    if (drawn.has(link.id) || (far?.kind !== 'cloud' && !hangs) || link.type === 'wireless' || ordinal === undefined || devIdToKey.has(far.id)) continue;
    const here: [string, number] = [ends[near]!.id, ordinal], there: [string, number] = [far!.id, 0];
    links.push({ a: near ? there : here, b: near ? here : there, m: link.type === 'fiber' && ends[near]!.interfaces?.find((i) => i.id === (near ? link.b_iface : link.a_iface))?.type !== 'eth' ? 'os2' : 'cat6a', // an RJ45 jack never shows a fibre plug
      live: !DEAD_LINK_STATUS.has(link.status ?? 'up'), outside: hangs ? undefined : far!.name });
    cableIds.push('');
  }

  return { racks: bays, links, ifaceByDevPort, cableIds, mounted };
}

export const ENCLOSURE_KEYS = Object.keys(RACK_SPECS);

/** The kinds of rack, as somebody chooses one. */
export const ENCLOSURE_GROUPS: { label: string; hint: string; keys: string[] }[] = [
  { label: 'Closed cabinet, 600 mm', hint: 'Doors and a lock; the usual server rack', keys: ENCLOSURE_KEYS.filter((k) => RACK_SPECS[k]!.door && !RACK_SPECS[k]!.outer && k !== 'outdoor-nema') },
  { label: 'Wide cabinet', hint: 'Room for thick bundles beside the units', keys: ENCLOSURE_KEYS.filter((k) => RACK_SPECS[k]!.outer) },
  { label: 'Open frame', hint: 'No doors or panels: cheaper, cooler, easy to reach; for a locked room', keys: ENCLOSURE_KEYS.filter((k) => RACK_SPECS[k]!.post) },
  { label: 'Outdoor cabinet', hint: 'Weatherproof', keys: ['outdoor-nema'] },
];
/** Width x depth of a kind of rack, in millimetres. */
export const enclosureSize = (key: string) => { const s = RACK_SPECS[key]!; return `${s.post ? s.post * 2 : s.outer ?? s.w} x ${s.post ? 747 : s.d} mm`; };
export const enclosureName = (key: string) => RACK_SPECS[key]!.label.replace(/ \d+U.*| \(.*\)/, '');

/**
 * NG-PH3D P3 §5: `Cable.length_m` is only ever set once, at creation
 * (`createPatch` in Rack3DElevationPanel, straight-line port distance
 * rounded by `stockLength()`) — moving one of the two devices afterwards
 * never touches it, so the stored length silently understates reality.
 *
 * Called right after a moved/placed node's rack rebuilds the scene: for
 * every cable that touches `nodeId` and has both endpoints in the just-built
 * registry, recompute the same way `createPatch` originally did and report
 * which cables actually changed. Pure — no network call here, the caller
 * PATCHes `/cables/{id}`. Reuses `devicePortWorld`/`stockLength`, no second
 * length formula.
 */
export const sameEnds = (ends: CableMeta['ends'], l: LinkDef) => !!ends && ([l.a, l.b] as const).every(([dev, port], k) => !ends[k] || (ends[k]!.dev === dev && ends[k]!.port === port));

export function cableLengthUpdatesForNode(
  registry: Registry,
  adapted: { links: LinkDef[]; cableIds: string[] },
  cables: Cable[],
  nodeId: string,
): { cableId: string; lengthM: number }[] {
  const cableById = new Map(cables.map((c) => [c.id, c]));
  const updates: { cableId: string; lengthM: number }[] = [];
  adapted.links.forEach((l, i) => {
    if (l.a[0] !== nodeId && l.b[0] !== nodeId) return;
    const cable = cableById.get(adapted.cableIds[i]!);
    if (!cable) return;
    const pa = devicePortWorld(registry, l.a[0], l.a[1]);
    const pb = devicePortWorld(registry, l.b[0], l.b[1]);
    if (!pa || !pb) return;
    const drawn = registry.cables.find((c) => sameEnds(c.meta.ends, l));
    const lengthM = drawn?.stockLengthM ?? stockLength(pa.distanceTo(pb), l.m);
    if (lengthM !== cable.length_m) updates.push({ cableId: cable.id, lengthM });
  });
  return updates;
}

/* ------------------------------ Drag-to-move ------------------------------ */
/**
 * Direct 3D device move (Surya: "pindah perangkat bisa langsung di rack 3D
 * tanpa perlu ada lagi mode elevasi ... semua 3D"). These three pure
 * functions are the whole decision surface for a drag in
 * Rack3DElevationPanel — the panel's pointer handlers only turn a raycast
 * hit into world coordinates and call these, so "does this drop send a
 * request, and what does it send" is unit-testable without a WebGL context.
 */

/** Nearest rack (by x-distance) to a raycast hit point, and the RU slot at
 *  that height — the same nearest-bay + U arithmetic the click-to-add-device
 *  flow (`handleAddDevice`) already used inline; factored out so drag-move
 *  shares it instead of a second copy. Returns null when the hit is too far
 *  from every rack's centre line (`tolerance`, metres) to sensibly belong to
 *  one — matches `handleAddDevice`'s own 0.45 m default. */
export const RACK_RAIL_BASE_Y = 0.055;

/** EIA-310 rack units are fixed 44.45 mm boundaries. Snap by containment,
 *  with a tiny epsilon so a ray that lands exactly on a rail hole does not
 *  flicker into the previous U through floating-point error. */
export function rackUnitAtY(
  y: number,
  baseY = RACK_RAIL_BASE_Y,
  unitHeight = U,
): number {
  return Math.floor((y - baseY + 1e-9) / unitHeight) + 1;
}

export function resolveDropTarget(
  rackXs: { key: string; x: number }[],
  hit: { x: number; y: number },
  tolerance = 0.45,
): { rackKey: string; ru: number } | null {
  if (rackXs.length === 0) return null;
  let best = rackXs[0]!;
  let bd = Math.abs(hit.x - best.x);
  for (const r of rackXs.slice(1)) {
    const d = Math.abs(hit.x - r.x);
    if (d < bd) { bd = d; best = r; }
  }
  if (bd >= tolerance) return null;
  return { rackKey: best.key, ru: rackUnitAtY(hit.y) };
}

/** Outdoor-placement vocabulary (NG-PH3D, keputusan Surya 2026-09-06): a
 *  device whose catalog `physical.form_factor` clearly names a non-rack
 *  mount (pole/wall/strand/ceiling, or any `outdoor-*` marker) can never
 *  belong in a 19" rack slot, no matter what the RU arithmetic says — an
 *  RRU meant for a pole must not "succeed" into a rack silently. Anything
 *  else, including `undefined` (data from before `form_factor` existed, or
 *  a value not on this short list), is allowed — the entire existing
 *  indoor catalog (rackmount/modular/desktop/etc.) must see zero change. */
export function canRackMount(formFactor: string | undefined): boolean {
  if (!formFactor) return true;
  if (formFactor.startsWith('outdoor-')) return false;
  return !['pole-mount', 'wall-mount', 'strand-mount', 'ceiling-mount'].includes(formFactor);
}

/** Would `span` RUs starting at `ru` in `rackKey` be a legal placement? Same
 *  two checks the backend's `update_node` makes (in-range, no RU overlap —
 *  memory.py) run client-side first, so an occupied or oversized drop is
 *  refused before any request goes out (Surya: "slot yang sudah terisi atau
 *  tidak muat ditolak dengan jelas sebelum request dikirim"). `excludeId` is
 *  the device being moved itself, which must not collide with its own
 *  current slot. `formFactor` gates non-rackmount devices (see
 *  `canRackMount`); omitted by every caller that already knows the device
 *  is a real rack occupant (drag-move of a device already placed). */
export function canPlaceDevice(
  bays: RackBay[],
  rackKey: string,
  ru: number,
  span: number,
  ruHeight: number,
  excludeId?: string,
  formFactor?: string,
): boolean {
  return placementVerdict(bays, rackKey, ru, span, ruHeight, excludeId, formFactor).valid;
}

export type PlacementProblem =
  | 'free'
  | 'not-rackmount'
  | 'unknown-rack'
  | 'invalid-span'
  | 'outside'
  | 'too-tall'
  | 'occupied';

/** One drag target verdict shared by the ghost colour, U-range tooltip and
 *  drop gate. `occupied` and `too-tall` stay distinct: both are red, but the
 *  UI must say which rule blocked the placement before a PATCH is sent. */
export function placementVerdict(
  bays: RackBay[],
  rackKey: string,
  ru: number,
  span: number,
  ruHeight: number,
  excludeId?: string,
  formFactor?: string,
  weightKg?: number,
): {
  valid: boolean;
  problem: PlacementProblem;
  reason: string;
  ruStart: number;
  ruEnd: number;
} {
  const ruStart = ru;
  const ruEnd = ru + Math.max(1, span) - 1;
  if (!canRackMount(formFactor)) {
    return { valid: false, problem: 'not-rackmount', reason: `Not rackmount hardware (${formFactor})`, ruStart, ruEnd };
  }
  if (!Number.isInteger(span) || span < 1) {
    return { valid: false, problem: 'invalid-span', reason: `Invalid ${span}U device span`, ruStart, ruEnd };
  }
  const bay = bays.find((b) => b.key === rackKey);
  if (!bay) {
    return { valid: false, problem: 'unknown-rack', reason: 'Not over a rack', ruStart, ruEnd };
  }
  if (ru < 1 || ruEnd > ruHeight) {
    const tooTallAtTop = ru >= 1 && ru <= ruHeight && ruEnd > ruHeight;
    return {
      valid: false,
      problem: tooTallAtTop ? 'too-tall' : 'outside',
      reason: tooTallAtTop
        ? `${span}U does not fit above this rack's top rail`
        : 'Outside the rack rails',
      ruStart,
      ruEnd,
    };
  }
  const overlap = bay.devices.find((device) => {
    if (device.id === excludeId) return false;
    const oLo = device.u;
    const oHi = device.u + device.h - 1;
    return ruStart <= oHi && oLo <= ruEnd;
  });
  if (overlap) {
    const oHi = overlap.u + overlap.h - 1;
    return {
      valid: false,
      problem: 'occupied',
      reason: `Occupied by ${overlap.brand} ${overlap.model} (U${overlap.u}${oHi > overlap.u ? `-${oHi}` : ''})`,
      ruStart,
      ruEnd,
    };
  }
  // allowed, but said: 20 kg and more belongs in the lowest third, where it keeps the cabinet from tipping
  const weight = weightKg ?? bays.flatMap((b) => b.devices).find((device) => device.id === excludeId)?.weightKg ?? 0;
  const low = Math.floor(ruHeight / 3);
  if (weight >= HEAVY_KG && ruEnd > low) {
    return { valid: true, problem: 'free', reason: `Free, but ${weight} kg is safer low in the rack (U1-${low})`, ruStart, ruEnd };
  }
  return { valid: true, problem: 'free', reason: 'Free', ruStart, ruEnd };
}

/** What a released drag should do: commit a PATCH, or send nothing at all.
 *  Nothing goes out for a target that's unresolved (dropped off every
 *  rack), invalid (`canPlaceDevice`), or identical to where the device
 *  already was — that last case matters as much as the others: without it,
 *  a plain reselect-and-release would fire an identical, pointless PATCH. */
export function dropDecision(
  target: { rackKey: string; ru: number } | null,
  span: number,
  ruHeightByRack: Record<string, number>,
  bays: RackBay[],
  origin: { rackKey: string; ru: number },
  deviceId: string,
): { commit: false } | { commit: true; rackId: string; ruStart: number } {
  if (!target) return { commit: false };
  if (target.rackKey === origin.rackKey && target.ru === origin.ru) return { commit: false };
  const ruHeight = ruHeightByRack[target.rackKey];
  if (ruHeight == null) return { commit: false };
  if (!canPlaceDevice(bays, target.rackKey, target.ru, span, ruHeight, deviceId)) return { commit: false };
  return { commit: true, rackId: target.rackKey, ruStart: target.ru };
}

/** Exact-fit orthographic half-extent (before Rack3DElevationPanel's own
 *  POV.span looseness multiplier) that keeps a rack row — floor to mesh-top
 *  plus tray headroom — entirely inside the camera frustum. Slice F: pulled
 *  out of that panel's spanFor() as a pure function so the arithmetic can be
 *  tested without a WebGL context (spanFor() itself just supplies the
 *  ref-derived inputs and returns `zoomed ? span*0.42 : span*scale`).
 *
 *  A naive `(railTopM + pad) / 2` used to undershoot: the look-at height
 *  (`cy`, kept in lockstep with placeCamera's own 0.46 factor) is well below
 *  the true vertical centre of [floor, meshTop], so halving the top alone
 *  left the frustum's top edge short of the real mesh top — the rack's own
 *  head got clipped regardless of any outer zoom factor. */
/** Above the rails: frame cap, overhead tray and its drop rods (RC4 F14: the rods were cut by the header). */
export const FRAME_TOP_PAD_M = 0.55;
/** Casters/plinth sit slightly below the rail zero, and a strip of the raised floor shows in front of them. */
export const FRAME_FLOOR_Y = -0.2;
/** Unfocused look-at height: the middle of floor..tray-rod top, so the frustum frames both ends evenly. */
export const frameCenterY = (railTopM: number) => (railTopM + FRAME_TOP_PAD_M + FRAME_FLOOR_Y) / 2;

export function frustumSpan(opts: {
  /** Tallest shown rack's real rail height (ru_height * U), metres. */
  railTopM: number;
  /** Real-rack row width, metres (0 before anything is built). */
  rowWidthM: number;
  /** Viewport width / height. */
  aspect: number;
  zoomed: boolean;
}): number {
  const heightSpan = (opts.railTopM + FRAME_TOP_PAD_M - FRAME_FLOOR_Y) / 2;
  const widthSpan = !opts.zoomed && opts.rowWidthM > 0 ? (opts.rowWidthM + 1.2) / 2 / opts.aspect : 0;
  return Math.max(heightSpan, widthSpan);
}

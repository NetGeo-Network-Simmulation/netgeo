/**
 * rack3d — port of the "Desain Rackmount 2.5" handoff prototype
 * (design_handoff_rack_3d/rack3d.js) into the NetGeo frontend.
 *
 * Pure three.js scene builder: no DOM stage, no React. It returns a root
 * Group plus a registry the host component uses for picking, toggles and
 * the animation tick. Geometry is EIA-310 real-world metres throughout.
 *
 * ponytail: kept the prototype's imperative builder as-is instead of
 * rewriting ~700 lines of scene graph into JSX — react-three-fiber would
 * buy nothing here; the host owns one renderer and one ortho camera.
 */
import * as THREE from 'three';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';
import { getBootGeometry, getVisualChassis, type AssetFamily, type BootFamily, type CageFamily, type ChassisFamily, type StructureFamily } from './bootAssets';
import { getModuleAsset, moduleAnchor } from './moduleAssets';
import { getRackAsset } from './rackAssets';
import { R1_PORT_ANCHORS } from './r1Anchors';
import { DeviceInstancer, LARGE_SCENE, type LodView } from './deviceInstancing';
import {
  EIA_HOLE_OFFSETS_M, EIA_HOLE_SQUARE_M, U_M, managerGeometry, mountHardware, pduOutlets, pickManagerSlots,
  rackUnitYRange,
} from './rackHardware';
import { applyFinish } from './surfaceDetail';

/* ─── Real-world geometry (EIA-310): 1U = 44.45 mm, 19" panel = 482.6 mm ─── */
export const U = 0.04445;
const PANEL_W = 0.4826;
const MOUNT_W = 0.4651; // 19" mounting-hole centre spacing (EIA-310)
/* Chassis BODY width (not the faceplate/ears above) — 482.6mm faceplate and
 * 465.1mm hole-spacing are NOT the body width; a device's actual sheet-metal
 * box is narrower so it clears the rack rails. 437mm is the doc's derived
 * mid-point of the 435–440mm industry-common body width (docs/design/
 * 24-DEVICE-PHYSICAL-SPEC.md §1.2.1, status V(2nd)/derived — no primary EIA-
 * 310 text was read). Same for every 19" rackmount device; not a per-SKU
 * number, so it lives here once instead of being duplicated onto every
 * DeviceDef. */
const CHASSIS_BODY_W = 0.437;

export type ExitKind = 'top' | 'rear' | 'side';

export interface RackSpec {
  label: string;
  u: number;
  w: number;
  d: number;
  h: number;
  frame: number;
  door: boolean;
  exit: ExitKind;
}

/* Enclosure datasheets — width × depth × height in mm, per vendor spec. */
// QA 2026-09-01 (Slice G bug 2): these were 0x17171a..0x2e2e30 — within a
// few percent of the scene's own near-black background (--ng-bg-0 #0F0F0E),
// so every enclosure read as a flat silhouette instead of dark metal. Lifted
// each to sit clearly above the background while keeping the per-vendor
// shade differences (still reads as "dark rack", not light gray).
export const RACK_SPECS: Record<string, RackSpec> = {
  apc: { label: 'APC NetShelter SX AR3100', u: 42, w: 600, d: 1070, h: 1991, frame: 0x35353a, door: true, exit: 'top' },
  dell: { label: 'Dell PowerEdge 4210', u: 42, w: 600, d: 1200, h: 2010, frame: 0x38393e, door: true, exit: 'top' },
  hpe: { label: 'HPE G2 Enterprise 42U', u: 42, w: 600, d: 1075, h: 2015, frame: 0x3d3f45, door: true, exit: 'rear' },
  vertiv: { label: 'Vertiv VR3350', u: 42, w: 600, d: 1100, h: 2000, frame: 0x363639, door: true, exit: 'side' },
  eaton: { label: 'Eaton RE 42U', u: 42, w: 600, d: 1000, h: 2000, frame: 0x393a3e, door: true, exit: 'side' },
  // TS IT 5508.110 exterior envelope (technical sheet), not the rounded
  // 600 x 1000 x 2000 nominal catalog size.
  rittal: { label: 'Rittal TS IT 5508.110', u: 42, w: 597, d: 1024, h: 1998.5, frame: 0x4c4f52, door: true, exit: 'top' },
  // ZetaFrame ZA12-A1000-71. The previous two-post 55053-703 entry used its
  // 76mm channel-profile depth as the whole rack footprint and rendered flat.
  cpi: { label: 'CPI ZetaFrame ZA12-A1000-71', u: 42, w: 600, d: 1000, h: 2017, frame: 0x525356, door: true, exit: 'top' },
  // Outdoor weatherproof cabinet (NG-PH3D outdoor-placement vocabulary) —
  // Rittal TS 8 Type 3R, SKU 8608548, NEMA 3R rated, 600x800x2000mm
  // (rittal.com product page, V). Matches backend
  // RackEnclosureProfile['outdoor-nema'] in schemas.py — keep both in sync.
  'outdoor-nema': { label: 'Rittal TS 8 Type 3R Outdoor (8608548)', u: 42, w: 600, d: 800, h: 2000, frame: 0x46483f, door: true, exit: 'top' },
};

/** A rack's real backend `ru_height` almost never matches its enclosure
 *  profile's datasheet U count (RACK_SPECS is a fixed template per vendor
 *  SKU) — Slice F: derive the mesh spec actually built from the real height
 *  instead of always building the template's own U count regardless. The
 *  frame cap / base thickness above the rail zone is real hardware, not
 *  proportional to U count, so it's held constant (taken from the template)
 *  while only the rail section scales. */
function deriveSpec(specKey: string, ruHeight?: number): RackSpec {
  const t = RACK_SPECS[specKey]!;
  if (!ruHeight || ruHeight === t.u) return t;
  const capMm = t.h - t.u * U * 1000;
  return { ...t, u: ruHeight, h: ruHeight * U * 1000 + capMm };
}

export interface MediaSpec {
  label: string;
  jacket: number;
  boot: number;
  r: number;
  /** Minimum installed bend radius (metres), docs/design/24-DEVICE-PHYSICAL-
   *  SPEC.md §2.b. Undefined where the doc has no verified number for this
   *  media (dac/aoc) — the invariant test skips those rather than
   *  guessing a threshold. */
  minBendM?: number;
}

export interface CableProfile {
  key: string;
  radiusM: number;
  minBendM?: number;
  /** Published minimum diameter when excess stock is dressed into a coil. */
  minCoilDiameterM?: number;
  /** False when the vendor explicitly says this SKU cannot be safely coiled. */
  serviceLoopAllowed?: boolean;
  /** Required straight distance from faceplate before the first bend. */
  faceplateClearanceM?: number;
  connectorFrontM?: number;
}

/* ─── Cable media: jacket colour per TIA-598 / datacenter practice ─────────
 * os2/os2apc/om3/om4/cat6a/dac/coax map onto the 9 backend `CableMedia`
 * values (see plantAdapter.ts). om5/mpo/cat6a_xc/cat6a_oob/aoc/pwrA/pwrB have
 * no backend counterpart yet — dead in the P1 production path, kept for
 * P5/P6 (backend enum growth, patch-panel hops, PDU visuals). */
// Bend-radius numbers: docs/design/24-DEVICE-PHYSICAL-SPEC.md §2.b. Fibre
// patch (os2/os2apc) uses the "typ" installed figure for that exact cable
// class (20mm); MM/MPO use the loose-tube figure (25-30mm, upper bound);
// Cat6A/coax use the doc's own numbers directly (no range to pick from, or
// the single value given).
export const MEDIA: Record<string, MediaSpec> = {
  os2: { label: 'OS2 single-mode, LC/UPC', jacket: 0xd4ae2e, boot: 0x2f68b8, r: 0.0017, minBendM: 0.02 },
  os2apc: { label: 'OS2 single-mode, LC/APC', jacket: 0xd4ae2e, boot: 0x2e8f4e, r: 0.0017, minBendM: 0.02 },
  om3: { label: 'OM3 multimode, aqua', jacket: 0x3aa5a0, boot: 0x3aa5a0, r: 0.0017, minBendM: 0.03 },
  om4: { label: 'OM4 multimode, violet', jacket: 0xae7bc6, boot: 0xae7bc6, r: 0.0017, minBendM: 0.03 },
  cat6a: { label: 'Cat6A horizontal, blue', jacket: 0x3f68bd, boot: 0x3f68bd, r: 0.0034, minBendM: 0.051 },
  // Runtime refines DAC by endpoint family/stock length below. This base is
  // FS SFP-10G-AC01's maximum documented 6.0mm OD / 5xOD bend.
  dac: { label: 'DAC twinax 25/100G, black', jacket: 0x16150f, boot: 0x2a2a26, r: 0.003, minBendM: 0.03 },
  coax: { label: 'Coax 50Ω, black', jacket: 0x16150f, boot: 0x1a1a1c, r: 0.004, minBendM: 0.05 },
  // DEAD CODE — P6: no backend CableMedia counterpart today.
  om5: { label: 'OM5 wideband, lime', jacket: 0x8fb024, boot: 0x8fb024, r: 0.0017, minBendM: 0.03 },
  mpo: { label: 'MPO/MTP trunk 12F', jacket: 0x36c6c0, boot: 0x15171b, r: 0.0032, minBendM: 0.03 },
  cat6a_xc: { label: 'Cat6A cross-connect, orange', jacket: 0xc4672e, boot: 0xc4672e, r: 0.0034, minBendM: 0.051 },
  cat6a_oob: { label: 'Cat6A mgmt / OOB, green', jacket: 0x3f9a7b, boot: 0x3f9a7b, r: 0.003, minBendM: 0.051 },
  // Cisco QSFP-100G-AOC: 3.5mm OD and 30mm minimum bend. Endpoint-family
  // resolution below prevents this optical profile being reused as DAC.
  aoc: { label: 'AOC active optical, aqua', jacket: 0x2fa9a4, boot: 0x15171b, r: 0.00175, minBendM: 0.03 },
  // Feed colours follow vendor PDU practice (A red / B blue; Raritan, Server
  // Technology, Panduit, a convention, not a standard), muted so they sit
  // beside the monochrome UI. 5xOD bend for 7.6 mm OD H05VV-F = 0.038 m.
  pwrA: { label: 'Power C13/C14, feed A', jacket: 0xb23a30, boot: 0xb23a30, r: 0.0042, minBendM: 0.038 },
  pwrB: { label: 'Power C13/C14, feed B', jacket: 0x3a64c8, boot: 0x3a64c8, r: 0.0042, minBendM: 0.038 },
};

/** Official cable profiles used by routing, tube radius and strain relief.
 *  FS SFP: https://resource.fs.com/mall/resource/10g-sfp-to-sfp-active-dac-datasheet.pdf
 *  FS QSFP: https://resource.fs.com/mall/doc/20230703110149v6v5nr.pdf
 *  Cisco AOC: https://www.cisco.com/c/en/us/products/collateral/interfaces-modules/transceiver-modules/datasheet-c78-736282.html
 *  Cisco StackWise/StackPower: https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9300/hardware/install/b_c9300_hig/connector-cable-specs.html
 */
export const CABLE_PROFILES: Record<string, CableProfile> = {
  'fs-sfp10-ac01': { key: 'fs-sfp10-ac01', radiusM: 0.003, minBendM: 0.03, connectorFrontM: 0.010 },
  'fs-q28-pc01': { key: 'fs-q28-pc01', radiusM: 0.0033, minBendM: 0.033, faceplateClearanceM: 0.07245, connectorFrontM: 0.0135 },
  'fs-q28-pc05': { key: 'fs-q28-pc05', radiusM: 0.0042, minBendM: 0.042, faceplateClearanceM: 0.08325, connectorFrontM: 0.0135 },
  'cisco-qsfp100-aoc': { key: 'cisco-qsfp100-aoc', radiusM: 0.00175, minBendM: 0.03, connectorFrontM: 0.0135 },
  // Cisco publishes stock length and StackWise bend/coil limits, but not cable
  // OD or connector dimensions. radiusM is therefore an authored visual cue.
  'cisco-stack-t1-50cm': { key: 'cisco-stack-t1-50cm', radiusM: 0.0045, minBendM: 0.041, serviceLoopAllowed: false },
  'cisco-stack-t1-1m': { key: 'cisco-stack-t1-1m', radiusM: 0.0045, minBendM: 0.041, minCoilDiameterM: 0.132 },
  'cisco-stack-t1-3m': { key: 'cisco-stack-t1-3m', radiusM: 0.0045, minBendM: 0.082, minCoilDiameterM: 0.182 },
  'cisco-cab-spwr-30cm': { key: 'cisco-cab-spwr-30cm', radiusM: 0.005, serviceLoopAllowed: false },
  'cisco-cab-spwr-150cm': { key: 'cisco-cab-spwr-150cm', radiusM: 0.005 },
  // Missing optic metadata must not silently become an FS/Cisco SKU. These
  // generic envelopes use the conservative dimensions of the verified
  // family above while preserving honest provenance in `profileKey`.
  'generic-sfp-dac': { key: 'generic-sfp-dac', radiusM: 0.003, minBendM: 0.03, connectorFrontM: 0.010 },
  'generic-qsfp-dac-short': { key: 'generic-qsfp-dac-short', radiusM: 0.0033, minBendM: 0.033, faceplateClearanceM: 0.07245, connectorFrontM: 0.0135 },
  'generic-qsfp-dac-long': { key: 'generic-qsfp-dac-long', radiusM: 0.0042, minBendM: 0.042, faceplateClearanceM: 0.08325, connectorFrontM: 0.0135 },
  'generic-qsfp-aoc': { key: 'generic-qsfp-aoc', radiusM: 0.00175, minBendM: 0.03, connectorFrontM: 0.0135 },
};

export function resolveServiceLoop(
  profile: CableProfile,
  excessLengthM: number,
): { radiusM: number; maxRadiusM: number } | null {
  if (profile.serviceLoopAllowed === false) return null;
  const bend = profile.minBendM ?? Math.max(.02, profile.radiusM * 6);
  const minimum = Math.max(bend * 1.12, (profile.minCoilDiameterM ?? 0) / 2, profile.radiusM * 6);
  const maximum = profile.minCoilDiameterM ? .11 : .06;
  if (minimum > maximum || excessLengthM <= 2 * Math.PI * minimum * 1.08) return null;
  return {
    radiusM: Math.min(maximum, Math.max(minimum, Math.min(maximum, excessLengthM / (2 * Math.PI)))),
    // Leave a few millimetres for adjacent turns without crossing the tray rail.
    maxRadiusM: maximum + .004,
  };
}

export type ConnectorHeadFamily =
  | 'generic' | 'rj45' | 'lc' | 'mpo'
  | 'sfp-lc' | 'sfp-dac' | 'sfp-rj45'
  | 'qsfp-dac' | 'qsfp-lc' | 'qsfp-mpo';

export interface LinkEndpointOptic {
  vendor?: string;
  sku?: string;
  connector?: 'generic' | 'rj45' | 'lc-duplex' | 'mpo';
  headFamily?: ConnectorHeadFamily;
}

export interface LinkCableSpec {
  profileKey?: string;
  stockLengthM?: number;
}

export interface CableProfileSelection {
  endpoints?: readonly (LinkEndpointOptic | undefined)[];
  endpointTypes?: readonly (PortType | undefined)[];
  cable?: LinkCableSpec;
}

export function resolveCableProfile(
  mediaKey: string,
  selectionOrTypes: CableProfileSelection | readonly (PortType | undefined)[] = {},
  routedLengthM = 1,
): CableProfile {
  const selection: CableProfileSelection = Array.isArray(selectionOrTypes)
    ? { endpointTypes: selectionOrTypes as readonly (PortType | undefined)[] }
    : selectionOrTypes as CableProfileSelection;
  const explicit = selection.cable?.profileKey;
  if (explicit && CABLE_PROFILES[explicit]) return CABLE_PROFILES[explicit]!;
  const sku = selection.endpoints?.map((e) => e?.sku?.toUpperCase() ?? '').join(' ') ?? '';
  if (sku.includes('SFP-10G-AC01')) return CABLE_PROFILES['fs-sfp10-ac01']!;
  if (sku.includes('Q28-PC05')) return CABLE_PROFILES['fs-q28-pc05']!;
  if (sku.includes('Q28-PC01')) return CABLE_PROFILES['fs-q28-pc01']!;
  const heads = selection.endpoints?.map((e) => e?.headFamily);
  const qsfp = heads?.some((h) => h?.startsWith('qsfp-'))
    || selection.endpointTypes?.includes('qsfp28');
  const nominalLengthM = selection.cable?.stockLengthM ?? routedLengthM;
  if (mediaKey === 'dac') {
    if (qsfp) return CABLE_PROFILES[nominalLengthM <= 1.5 ? 'generic-qsfp-dac-short' : 'generic-qsfp-dac-long']!;
    return CABLE_PROFILES['generic-sfp-dac']!;
  }
  if (mediaKey === 'aoc' && qsfp) return CABLE_PROFILES['generic-qsfp-aoc']!;
  const spec = MEDIA[mediaKey] ?? MEDIA.cat6a!;
  return { key: mediaKey, radiusM: spec.r, minBendM: spec.minBendM };
}

export type PortType = 'rj45' | 'sfp28' | 'qsfp28' | 'bay' | 'lc' | 'pon' | 'mpo' | 'fxs';
export type DeviceKind = 'odf' | 'patch' | 'duct' | 'pdu' | 'switch' | 'fw' | 'server' | 'olt';

export interface DeviceDef {
  id: string;
  u: number;
  h: number;
  kind: DeviceKind;
  brand: string;
  model: string;
  accent: number;
  ports: number;
  ptype?: PortType;
  chassis?: number;
  /** Real front-panel port families in left-to-right order (e.g. a switch's
   *  48× RJ45 access bank followed by 4× SFP+ uplinks) — sourced from a real
   *  device's own port catalog (deviceTypes.ts, via plantAdapter), not
   *  guessed. When absent, `ports`/`ptype` above render as a single uniform
   *  family — the generic/legacy fallback path (manual DeviceDef literals,
   *  or a node that resolved to a `generic-*` device type). */
  portGroups?: { type: PortType; count: number }[];
  /** True when this device resolved to deviceTypes.ts's `generic-*` fallback
   *  (no real model matched) rather than a curated real SKU — surfaced as an
   *  "approximate shape" marker, never used to fake real geometry. */
  generic?: boolean;
  /** Real chassis body width/depth in metres, from deviceTypes.ts's
   *  `chassisMm` (docs/design/24-DEVICE-PHYSICAL-SPEC.md §8.1, V/V(2nd)
   *  only). Undefined falls back to CHASSIS_BODY_W / the kind-based depth
   *  heuristic below — never a guessed per-model number. */
  bodyWidthM?: number;
  bodyDepthM?: number;
  /** False for a desktop/wall chassis shown on a shelf without 19-inch ears. */
  rackMounted?: boolean;
  /** Blender-authored verified case envelope. Undefined or not-yet-loaded
   *  keeps the procedural body as the generic first-paint fallback. */
  chassisAsset?: ChassisFamily;
  /** True only for deviceTypes.ts entries with `front.hasLcd` (§8.2 V(2nd) —
   *  currently just ubiquiti-usw-pro-48) — draws a small LCD touchscreen. */
  hasLcd?: boolean;
  /** Rear FRUs resolved from node state/default slots; mounted at named GLB anchors. */
  moduleMounts?: { slotId: string; part: string }[];
  /** Rear power inlet: C14 (10 A, default) or C20 (16 A, takes a C19 cord). */
  powerInlet?: 'c14' | 'c20';
  /** PSU/fan bay LED colour from the backend power model (hot-swap). */
  bayLeds?: { slotId: string; state: 'off' | 'amber' | 'green' }[];
}

export interface LinkDef {
  a: [string, number];
  b: [string, number];
  m: string;
  live: boolean;
  /** Optional per-end optic identity. Absence is intentionally generic. */
  endpoints?: [LinkEndpointOptic | undefined, LinkEndpointOptic | undefined];
  cable?: LinkCableSpec;
}

function connectorFamilyForEndpoint(
  mediaKey: string, portType?: PortType, endpoint?: LinkEndpointOptic,
): BootFamily | undefined {
  const explicit = endpoint?.headFamily;
  if (explicit && explicit !== 'generic') return explicit;
  const sku = endpoint?.sku?.toUpperCase() ?? '';
  if (endpoint?.connector === 'mpo') {
    return portType === 'qsfp28' && /QSFP.*SR4|SR4.*QSFP/.test(sku) ? 'qsfp-mpo' : 'mpo';
  }
  if (['cat6a', 'cat6a_xc', 'cat6a_oob'].includes(mediaKey)) return 'rj45';
  if (mediaKey === 'dac' || mediaKey === 'aoc') return portType === 'qsfp28' ? 'qsfp-dac' : 'sfp-dac';
  if (mediaKey === 'mpo') return 'mpo';
  if (['os2', 'os2apc', 'om3', 'om4', 'om5'].includes(mediaKey)) return 'lc';
  return undefined;
}

export interface CableMeta {
  name: string;
  devs: string[];
  live: boolean;
  media: string;
  /** Purchased/installed cable length. Longer-than-route stock is dressed
   *  into a service loop on the overhead tray instead of vanishing. */
  stockLengthM?: number;
}

export interface RackEntry {
  group: THREE.Group;
  spec: RackSpec;
  specKey: string;
  w: number;
  d: number;
  h: number;
  x: number;
}

export interface DeviceEntry {
  def: DeviceDef;
  group: THREE.Group;
  rackKey: string;
  portRefs: Record<number, THREE.Vector3>;
  faceZ: number;
}

export interface CableEntry {
  mesh: THREE.Mesh;
  /** Loose end meshes (procedural plugs, stub cap) — hidden together with the cable in large plants. */
  parts: THREE.Mesh[];
  serviceLoops: THREE.Mesh[];
  curve: THREE.Curve<THREE.Vector3>;
  mediaKey: string;
  meta: CableMeta;
  length: number;
  profileKey: string;
  radiusM: number;
  minBendM?: number;
  minCoilDiameterM?: number;
  serviceLoopAllowed: boolean;
  faceplateClearanceM?: number;
  stockLengthM?: number;
  excessLengthM: number;
}

export interface Registry {
  racks: Record<string, RackEntry>;
  devices: Record<string, DeviceEntry>;
  cables: CableEntry[];
  fans: THREE.Group[];
  packets: { dot: THREE.Mesh; curve: THREE.Curve<THREE.Vector3>; t: number; speed: number }[];
  labels: THREE.Sprite[];
  doors: THREE.Object3D[];
  disposables: (THREE.BufferGeometry | THREE.Material | THREE.Texture)[];
  /** NG-PH3D 3b LOD: per-port fine detail (cages, latch notches, LC bores,
   *  LED pips) — hidden by `applyLod()` once the camera is zoomed out past
   *  a full rack, shown up close. Not chassis/faceplate: those stay visible
   *  at every zoom (faceTexture() already paints the port pattern at low
   *  res, so hiding the 3D detail on top of it reads as one continuous
   *  simplification, not a pop). */
  fineDetail: THREE.Object3D[];
  /** One baked-faceplate box per authored chassis, visible only in far LOD. */
  coarseDetail: THREE.Object3D[];
  /** Per-SKU instancing, per-device LOD, LED/screen/button runtime (3D-PERF-1). */
  instancer: DeviceInstancer;
  /** Large plants only: one instanced back-slab standing in for every rack drawn from far away. */
  rackImpostor?: THREE.InstancedMesh;
}

function mat(name: string, color: number, opts: THREE.MeshStandardMaterialParameters = {}) {
  const m = new THREE.MeshStandardMaterial({ color, roughness: 0.62, metalness: 0.22, ...opts });
  m.name = name;
  return m;
}

function makeMaterials() {
  const m = {
    frame: mat('rack-frame', 0x35353a, { roughness: 0.5, metalness: 0.35 }),
    // QA 2026-09-01 (Slice G bug 2): panelDark/mesh were 0x121211/0x232325 —
    // the side panels and mesh front door are the largest visible surfaces
    // in the 2.5D POV, so leaving them this dark is most of why the whole
    // enclosure read as a black silhouette even after the frame/rail lift.
    panelDark: mat('panel-dark', 0x3c3b38, { roughness: 0.7 }),
    mesh: mat('mesh-door', 0x505055, { roughness: 0.55, metalness: 0.3, transparent: true, opacity: 0.55 }),
    tray: mat('ladder-tray', 0x3a3a3c, { roughness: 0.45, metalness: 0.4 }),
    port: mat('port-cage', 0x0b0b0c, { roughness: 0.85, metalness: 0.08 }),
    ledOn: mat('led-green', 0x27c28b, { emissive: 0x27c28b, emissiveIntensity: 0.9, roughness: 0.4 }),
    ledAmber: mat('led-amber', 0xf5a623, { emissive: 0xf5a623, emissiveIntensity: 0.8, roughness: 0.4 }),
    fan: mat('fan-blade', 0x2a2a28, { roughness: 0.6 }),
    pdu: mat('pdu-body', 0x1a1a1c, { roughness: 0.6, metalness: 0.3 }),
    velcro: mat('velcro-strap', 0x101010, { roughness: 0.9, metalness: 0.05 }),
    bezel: mat('server-bezel', 0x4a4a4e, { roughness: 0.55, metalness: 0.3 }),
    plugShell: mat('plug-housing', 0x121214, { roughness: 0.42, metalness: 0.18 }),
    plugClip: mat('plug-latch', 0xc9cdd4, { roughness: 0.32, metalness: 0.55 }),
    handle: mat('bay-handle', 0x76767c, { roughness: 0.4, metalness: 0.5 }),
  };
  // media jackets/boots live in their own map: one entry per MEDIA key, so a
  // lookup by media string cannot collide with a named part material.
  const media: Record<string, { jk: THREE.MeshStandardMaterial; jkDim: THREE.MeshStandardMaterial; bt: THREE.MeshStandardMaterial }> = {};
  for (const [k, spec] of Object.entries(MEDIA)) {
    const jacket = mat('jacket-' + k, spec.jacket, { roughness: 0.88, metalness: 0 });
    media[k] = {
      jk: jacket,
      jkDim: jacket.clone(),
      bt: mat('boot-' + k, spec.boot, { roughness: 0.45, metalness: 0.15 }),
    };
    media[k]!.jkDim.name = 'jacket-dim-' + k;
    media[k]!.jkDim.transparent = true;
    media[k]!.jkDim.opacity = 0.12;
  }
  for (const k of ['frame', 'panelDark', 'tray', 'pdu', 'bezel'] as const) applyFinish(m[k], 'powder');
  applyFinish(m.handle, 'brushed');
  return { ...m, media };
}

function railTexture(u: number) {
  const perU = 48; // px per U in the texture
  const cvs = document.createElement('canvas');
  cvs.width = 32;
  cvs.height = perU * u;
  const ctx = cvs.getContext('2d')!;
  // QA 2026-09-01 (Slice G bug 2): was #1B1B1D, near the scene's own
  // near-black background — matches the RACK_SPECS frame lift above.
  ctx.fillStyle = '#35353A';
  ctx.fillRect(0, 0, cvs.width, cvs.height);
  // EIA-310: three 9.5 mm square holes per U at 15.875 / 15.875 / 12.7 mm centres
  // (rackHardware.ts). Row 0 is the top U, so offsets above the U's lower
  // boundary are mirrored. Texture is 32 px for the 22 mm rail.
  const offs = EIA_HOLE_OFFSETS_M.map((o) => (1 - o / U_M) * perU);
  const holeH = (EIA_HOLE_SQUARE_M / U_M) * perU, holeW = (EIA_HOLE_SQUARE_M / 0.022) * 32;
  for (let i = 0; i < u; i++) {
    const y0 = i * perU;
    ctx.fillStyle = '#141416';
    for (const o of offs) ctx.fillRect(16 - holeW / 2, y0 + o - holeH / 2, holeW, holeH);
    ctx.fillStyle = 'rgba(250,249,245,0.42)';
    ctx.font = '600 11px monospace';
    ctx.fillText(String(u - i), 1, y0 + perU * 0.62);
  }
  const tex = new THREE.CanvasTexture(cvs);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  return tex;
}

/** `DeviceDef.portGroups` if present, else the single legacy `ports`/`ptype`
 *  pair wrapped as one group — the one place both `portLayout()` (3D cages)
 *  and `faceTexture()` (the outline artwork behind them) read a device's
 *  port families from, so the two never drift apart. */
function portGroupsOf(def: DeviceDef): { type: PortType; count: number }[] {
  if (def.portGroups?.length) return def.portGroups;
  if (!def.ports) return [];
  return [{ type: def.ptype ?? 'rj45', count: def.ports }];
}

/** Resolve a `--ng-*-rgb` theme token (theme/tokens.ts, applied to
 *  `document.documentElement` by `applyTheme()`) into an rgba() string —
 *  canvas 2D doesn't understand `var()`, so this is the one spot that reads
 *  the live cascade instead of hardcoding a colour. Falls back to a neutral
 *  grey outside a browser (tests). */
function themeRgba(cssVar: string, alpha: number, fallback = '148,163,184'): string {
  const triplet = typeof document !== 'undefined'
    ? getComputedStyle(document.documentElement).getPropertyValue(cssVar).trim()
    : '';
  return `rgba(${(triplet || fallback).replace(/\s+/g, ',')},${alpha})`;
}

function faceTexture(def: DeviceDef, rear: boolean) {
  const uPx = 96;
  const cvs = document.createElement('canvas');
  cvs.width = 1024;
  cvs.height = uPx * def.h;
  const ctx = cvs.getContext('2d')!;
  const pale = def.kind === 'patch' || def.kind === 'odf' || def.kind === 'duct';
  const base = pale ? '#8C8C90' : def.chassis === 0xe6e3db ? '#D8D5CD' : '#2A2A2C';
  const ink = pale || def.chassis === 0xe6e3db ? 'rgba(20,20,19,0.75)' : 'rgba(250,249,245,0.62)';
  ctx.fillStyle = base;
  ctx.fillRect(0, 0, cvs.width, cvs.height);
  // brushed horizontal grain
  for (let y = 0; y < cvs.height; y += 3) {
    ctx.fillStyle = 'rgba(255,255,255,' + (y % 6 ? 0.012 : 0.028) + ')';
    ctx.fillRect(0, y, cvs.width, 1.4);
  }
  const midY = cvs.height / 2;
  if (rear) {
    // exhaust honeycomb + PSU bays
    ctx.fillStyle = 'rgba(0,0,0,0.55)';
    for (let x = 210; x < 700; x += 13) {
      for (let y = 16; y < cvs.height - 16; y += 13) {
        ctx.beginPath();
        ctx.arc(x + (Math.floor(y / 13) % 2 ? 6 : 0), y, 4.1, 0, 7);
        ctx.fill();
      }
    }
    ctx.strokeStyle = 'rgba(0,0,0,0.5)';
    ctx.lineWidth = 2;
    ctx.strokeRect(720, 12, 260, cvs.height - 24);
    ctx.fillStyle = ink;
    ctx.font = '600 20px monospace';
    ctx.fillText('PSU 1', 742, 40);
  } else {
    if (def.chassisAsset === 'chassis-cisco-asr9006') {
      // Figure 19 front order, top to bottom: two fan trays, LC3..LC0,
      // RSP1/RSP0, then the four-module power shelf.
      const left = 112, right = 912, cardH = cvs.height * 0.085;
      const cards = [
        ['SLOT 5 / LC3', 'FILLER'], ['SLOT 4 / LC2', 'FILLER'], ['SLOT 3 / LC1', 'FILLER'],
        ['SLOT 2 / LC0', 'A9K-24X10GE-1G-SE'], ['SLOT 1 / RSP1', 'A9K-RSP5-SE'],
        ['SLOT 0 / RSP0', 'A9K-RSP5-SE'],
      ] as const;
      const firstY = cvs.height * 0.34;
      cards.forEach(([slot, detail], row) => {
        const y = firstY + row * (cardH + 4);
        ctx.fillStyle = 'rgba(18,20,22,0.88)';
        ctx.fillRect(left, y, right - left, cardH);
        ctx.strokeStyle = 'rgba(245,245,240,0.45)';
        ctx.lineWidth = 1.5;
        ctx.strokeRect(left, y, right - left, cardH);
        ctx.fillStyle = ink;
        ctx.font = '600 12px monospace';
        ctx.fillText(slot, left + 8, y + 16);
        ctx.fillText(detail, left + 150, y + 16);
        if (row === 3) {
          for (let port = 0; port < 24; port++) {
            const px = left + 360 + port * 16;
            ctx.fillStyle = 'rgba(0,0,0,0.9)';
            ctx.fillRect(px, y + cardH * 0.48, 11, cardH * 0.32);
            ctx.strokeStyle = 'rgba(245,245,240,0.55)';
            ctx.strokeRect(px, y + cardH * 0.48, 11, cardH * 0.32);
          }
        } else if (row >= 4) {
          for (let port = 0; port < 2; port++) {
            const px = left + 360 + port * 18;
            ctx.fillStyle = 'rgba(0,0,0,0.9)';
            ctx.fillRect(px, y + cardH * 0.38, 13, cardH * 0.44);
          }
        }
      });
      for (const x of [cvs.width * 0.29, cvs.width * 0.55]) {
        ctx.fillStyle = 'rgba(8,9,10,0.8)';
        ctx.fillRect(x, cvs.height * 0.12, cvs.width * 0.18, cvs.height * 0.12);
        ctx.strokeStyle = 'rgba(245,245,240,0.38)';
        ctx.strokeRect(x, cvs.height * 0.12, cvs.width * 0.18, cvs.height * 0.12);
      }
      for (let bay = 0; bay < 4; bay++) {
        const bw = cvs.width * 0.16;
        ctx.fillStyle = 'rgba(8,9,10,0.78)';
        ctx.fillRect(112 + bay * (bw + 18), cvs.height * 0.91, bw, cvs.height * 0.06);
      }
      ctx.fillStyle = ink;
      ctx.font = '700 20px system-ui, sans-serif';
      ctx.fillText('CISCO', 112, 26);
      ctx.font = '600 16px monospace';
      ctx.fillText('ASR 9006', 220, 26);
      ctx.fillText('FAN TRAY A', cvs.width * 0.31, cvs.height * 0.105);
      ctx.fillText('FAN TRAY B', cvs.width * 0.57, cvs.height * 0.105);
      ctx.fillText('POWER', 112, cvs.height * 0.90);
    }
    // port field outlines: roughly where the 3D cages sit (decorative — the
    // real geometry in buildDevice()/portLayout() is the source of truth).
    // Walks the same left-to-right port groups so a multi-family device
    // (e.g. 48× RJ45 + 8× SFP+) doesn't paint one giant fake RJ45 block.
    const groups = portGroupsOf(def);
    const n = groups.reduce((s, gr) => s + gr.count, 0);
    const ma5800X7 = def.chassisAsset === 'chassis-huawei-ma5800-x7';
    if (n && def.chassisAsset !== 'chassis-cisco-asr9006') {
      const usableTotal = cvs.width * 0.79;
      let x0 = cvs.width * 0.115;
      let i = 0;
      for (const grp of groups) {
        const gn = grp.count;
        const twoRow = grp.type === 'rj45' && gn >= 20;
        const rows = twoRow ? 2 : 1;
        const perRow = Math.ceil(gn / rows);
        const bankOf = grp.type === 'rj45' ? 6 : 4;
        const banks = Math.ceil(perRow / bankOf);
        const groupW = usableTotal * (gn / n);
        const gap = banks > 1 ? cvs.width * 0.0115 : 0;
        const pitch = (groupW - gap * (banks - 1)) / perRow;
        for (let k = 0; k < gn; k++) {
          const r = Math.floor(k / perRow);
          const c = k % perRow;
          const bank = Math.floor(c / bankOf);
          const px = x0 + c * pitch + bank * gap;
          const py = rows === 1 ? midY - uPx * 0.2 : r === 0 ? midY - uPx * 0.36 : midY + uPx * 0.02;
          const pw = pitch * 0.8;
          const ph = uPx * 0.34;
          ctx.fillStyle = 'rgba(0,0,0,0.82)';
          ctx.fillRect(px, py, pw, ph);
          ctx.strokeStyle = pale ? 'rgba(250,249,245,0.85)' : 'rgba(250,249,245,0.28)';
          ctx.lineWidth = 2;
          ctx.strokeRect(px - 1, py - 1, pw + 2, ph + 2);
          if (ma5800X7 || i % 2 === 0) {
            ctx.fillStyle = ink;
            ctx.font = '600 13px monospace';
            ctx.fillText(String(i + 1), px + 1, py + ph + 15);
          }
          i++;
        }
        x0 += groupW;
      }
    }
    // brand + model; X7 has a dense one-row field, so keep its identification
    // in the header band instead of letting it cover ports 1-3.
    if (def.chassisAsset !== 'chassis-cisco-asr9006') {
      ctx.fillStyle = ink;
      ctx.font = '700 ' + Math.round(uPx * 0.2) + 'px system-ui, sans-serif';
      ctx.fillText(def.brand.toUpperCase(), 30, ma5800X7 ? midY - uPx * 0.72 : midY - uPx * 0.1);
      ctx.font = '500 ' + Math.round(uPx * 0.15) + 'px monospace';
      ctx.fillText(def.model.replace(/^.*?(?= )/, '').trim() || def.model, 30,
        ma5800X7 ? midY - uPx * 0.5 : midY + uPx * 0.14);
    }
    if (def.kind === 'server') {
      // drive-bay carriers as artwork, not geometry
      const bays = def.h >= 2 ? 8 : 10;
      const bw = (cvs.width - 160) / bays;
      for (let i = 0; i < bays; i++) {
        const bx = 80 + i * bw;
        ctx.fillStyle = 'rgba(255,255,255,0.1)';
        ctx.fillRect(bx + 3, 14, bw - 8, cvs.height - 28);
        ctx.strokeStyle = 'rgba(0,0,0,0.45)';
        ctx.lineWidth = 2;
        ctx.strokeRect(bx + 3, 14, bw - 8, cvs.height - 28);
        ctx.fillStyle = 'rgba(0,0,0,0.35)';
        ctx.fillRect(bx + 7, 22, 7, cvs.height - 44);
      }
    }
    if (def.generic) {
      // Approximate-shape marker: dashed hachure border, drawn as discrete
      // filled segments via fillRect (not strokeRect+setLineDash, which the
      // test suite's canvas 2D stub — vitest.setup.ts — doesn't implement).
      // This device didn't match a curated real SKU (deviceTypes.ts
      // genericFor()) — the faceplate art is a plausible stand-in, not a
      // verified chassis.
      ctx.fillStyle = themeRgba('--ng-fg-rgb', 0.5);
      const dash = 18, gap = 10, bw = 4;
      for (let x = 6; x < cvs.width - 6; x += dash + gap) {
        ctx.fillRect(x, 6, Math.min(dash, cvs.width - 6 - x), bw);
        ctx.fillRect(x, cvs.height - 6 - bw, Math.min(dash, cvs.width - 6 - x), bw);
      }
      for (let y = 6; y < cvs.height - 6; y += dash + gap) {
        ctx.fillRect(6, y, bw, Math.min(dash, cvs.height - 6 - y));
        ctx.fillRect(cvs.width - 6 - bw, y, bw, Math.min(dash, cvs.height - 6 - y));
      }
    }
  }
  const tex = new THREE.CanvasTexture(cvs);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  return tex;
}

/**
 * NG-PH3D 3a: the physically correct hang of a cable between two points —
 * not an eyeballed bezier bow. A catenary `y(u) = a·cosh((u−x0)/a) + c` has
 * curvature radius `a·cosh²((u−x0)/a) ≥ a` everywhere, minimum exactly `a`
 * at its vertex — so using the media's own minimum bend radius AS the
 * catenary parameter `a` (with a small safety margin) guarantees the hang
 * itself never bends tighter than the cable can physically take, by
 * construction, no invariant-test-and-adjust loop required. `x0` (the
 * vertex's horizontal offset from p0) is the standard closed-form two-point
 * solution once `a` is fixed. The hang is computed in the vertical plane
 * through both endpoints (x/z lerp linearly with the horizontal parameter)
 * — cable sagging sideways out of that plane isn't a real catenary effect
 * gravity produces, so it isn't modelled. Falls back to a straight line
 * when the two points coincide or have no horizontal separation.
 */
export function catenarySpan(p0: THREE.Vector3, p1: THREE.Vector3, minRadius: number, n: number): THREE.Vector3[] {
  const dx = p1.x - p0.x, dz = p1.z - p0.z;
  const L = Math.hypot(dx, dz);
  const dy = p1.y - p0.y;
  if (L < 1e-5) {
    return Array.from({ length: n + 1 }, (_, i) => p0.clone().lerp(p1, i / n));
  }
  const a = Math.max(1e-4, minRadius) * 1.2; // 20% margin over the enforced floor
  const x0 = L / 2 - a * Math.asinh(dy / (2 * a * Math.sinh(L / (2 * a))));
  const ux = dx / L, uz = dz / L;
  const pts: THREE.Vector3[] = [];
  for (let i = 0; i <= n; i++) {
    const u = (i / n) * L;
    const y = a * (Math.cosh((u - x0) / a) - Math.cosh(x0 / a));
    pts.push(new THREE.Vector3(p0.x + ux * u, p0.y + y, p0.z + uz * u));
  }
  return pts;
}


/* ─── Rack power cords ───────────────────────────────────────────────────── */

/** Round every interior corner of `pts` with a circular fillet of radius `r`.
 *  Returns the dense path, or null when a leg is too short to hold both
 *  neighbouring tangent lengths (a fillet that small would break `r`). */
export function filletPolyline(pts: THREE.Vector3[], r: number): THREE.Vector3[] | null {
  const out: THREE.Vector3[] = [pts[0]!.clone()];
  const tl: number[] = [0];
  const dirs = pts.slice(1).map((p, i) => p.clone().sub(pts[i]!).normalize());
  for (let i = 1; i < pts.length - 1; i++) {
    const cosT = THREE.MathUtils.clamp(dirs[i - 1]!.dot(dirs[i]!), -1, 1);
    tl[i] = r * Math.tan(Math.acos(cosT) / 2);
  }
  tl.push(0);
  for (let i = 0; i < pts.length - 1; i++) {
    if (tl[i]! + tl[i + 1]! > pts[i]!.distanceTo(pts[i + 1]!) + 1e-9) return null;
  }
  for (let i = 1; i < pts.length - 1; i++) {
    const d1 = dirs[i - 1]!, d2 = dirs[i]!, t = tl[i]!;
    const theta = Math.acos(THREE.MathUtils.clamp(d1.dot(d2), -1, 1));
    if (theta < 1e-4) { out.push(pts[i]!.clone()); continue; }
    const n = d2.clone().addScaledVector(d1, -d1.dot(d2)).normalize();
    const t1 = pts[i]!.clone().addScaledVector(d1, -t);
    const c = t1.clone().addScaledVector(n, r);
    const steps = Math.max(2, Math.ceil((theta * r) / 0.0015));
    for (let k = 0; k <= steps; k++) {
      const phi = (theta * k) / steps;
      out.push(c.clone().addScaledVector(n, -r * Math.cos(phi)).addScaledVector(d1, r * Math.sin(phi)));
    }
  }
  out.push(pts[pts.length - 1]!.clone());
  return out;
}

/** One power cord: straight pig-tail out of the inlet (-z), filleted bends
 *  (radius 1.12 x minBend), a gravity
 *  droop on the free span behind the chassis (depth from catenarySpan, shrunk
 *  until the bends still fit) and a straight final run into the PDU outlet.
 *  Everything lies at z <= inlet.z, i.e. behind the chassis rear face. */
export function powerCordCurve(
  inlet: THREE.Vector3, laneX: number, sweepZ: number, endZ: number, minBend: number,
): THREE.CatmullRomCurve3 {
  const r = minBend * 1.12; // margin over the spline estimate; 1.2 would not fit the 43 mm outlet leg
  const c1 = new THREE.Vector3(inlet.x, inlet.y, sweepZ);
  const c2 = new THREE.Vector3(laneX, inlet.y, sweepZ);
  const e = new THREE.Vector3(laneX, inlet.y, endZ);
  const full = -catenarySpan(c1, c2, minBend, 2)[1]!.y + c1.y;
  let dense: THREE.Vector3[] | null = null;
  // 0.065 keeps the droop above the rack's base frame (the U1 cord otherwise dips into it)
  for (let s = Math.min(0.06, full, Math.max(0, inlet.y - 0.065)), k = 0; k < 8 && s > 0.004 && !dense; k++, s *= 0.75) {
    const d = c1.clone().lerp(c2, 0.5); d.y -= s;
    dense = filletPolyline([inlet, c1, d, c2, e], r);
  }
  dense ??= filletPolyline([inlet, c1, c2, e], r) ?? [inlet, c1, c2, e];
  // spline fidelity: no span longer than 1.5 mm, so straight legs stay straight and arcs keep their radius
  const pts: THREE.Vector3[] = [];
  dense.forEach((p, i) => {
    const q = dense![i - 1];
    if (q) for (let k = 1, n = Math.ceil(p.distanceTo(q) / 0.0015); k < n; k++) pts.push(q.clone().lerp(p, k / n));
    if (!q || p.distanceTo(q) > 1e-4) pts.push(p);
  });
  return new THREE.CatmullRomCurve3(pts, false, 'centripetal');
}

/** Generic IEC C13 cord-end (UNVERIFIED dimensions, research 2026-11-08 §1:
 *  moulded body ~19 x 25 mm face, strain-relief boot 25-30 mm). Tip at the
 *  origin, cable leaves along +y. Vertex colour: dark body, white boot, so the
 *  per-instance colour tints only the boot with the feed colour. */
function c13PlugGeometry(odRadius: number, wide = 1, deep = 1): THREE.BufferGeometry {
  // moulded body: rectangle with chamfered tip corners, extruded for depth
  const w = 0.0095 * wide, c = 0.0045, l = 0.03;
  const sh = new THREE.Shape();
  sh.moveTo(-w + c, 0); sh.lineTo(w - c, 0); sh.lineTo(w, c); sh.lineTo(w, l); sh.lineTo(-w, l); sh.lineTo(-w, c); sh.closePath();
  const body = new THREE.ExtrudeGeometry(sh, { depth: 0.025 * deep, bevelEnabled: false });
  body.translate(0, 0, -0.0125 * deep);
  const boot = new THREE.CylinderGeometry(odRadius, 0.0095, 0.028, 10).toNonIndexed(); boot.translate(0, 0.044, 0);
  const paint = (g: THREE.BufferGeometry, v: number) => {
    const a = g.getAttribute('position').count;
    g.setAttribute('color', new THREE.BufferAttribute(new Float32Array(a * 3).fill(v), 3));
  };
  paint(body, 0.1); paint(boot, 1);
  const merged = mergeGeometries([body, boot], false)!;
  body.dispose(); boot.dispose();
  return merged;
}

/* ─── Scene builder ──────────────────────────────────────────────────────── */

/** One real, user-created rack bay. `key` is the caller's stable id for it
 *  (the backend rack id in production) — used as the `registry.racks`/
 *  `DeviceEntry.rackKey` join, so it must be unique per call. */
export interface RackBay {
  key: string;
  /** RACK_SPECS enclosure key */
  enclosure: string;
  devices: DeviceDef[];
  /** Real backend `ru_height` (RU) — when it differs from the enclosure
   *  profile's own U count, the built mesh follows this instead (Slice F).
   *  Undefined/omitted keeps the profile's own U count (existing fixtures). */
  ruHeight?: number;
}

/** The current site's own tower/mast (Slice 6) — `{family, scale}` as
 *  computed by `outdoorPlacement.ts`'s `structureSpecFor()`. `buildScene`
 *  stays free of `Site`'s real shape; the host resolves that. */
export interface StructureSpec {
  family: StructureFamily;
  scale: number;
}

/** A node placed directly on the site (no rack) — Slice 6's minimum render:
 *  just enough to place *something* at the node's real mount height, not a
 *  faceplate/chassis (that needs a device pack, out of scope here). */
export interface OutdoorNodeMarker {
  id: string;
  name: string;
  /** World Y, metres — `mountElevationM()`'s output. */
  y: number;
}

export interface BuildOptions {
  /** Left-to-right row of real racks, in display order. At least one —
   *  callers that have zero real racks to show should not call buildScene
   *  at all (NG-PH3D P41: an empty scene is "nothing built", not a scene
   *  with zero bays). Slice 6: this still holds even for an outdoor site
   *  with a tower and zero racks — `structure`/`outdoorNodes` only ever
   *  render alongside a real rack row today, not standalone; a bare-tower
   *  site (no racks at all) is a known gap, not yet handled. */
  racks: RackBay[];
  links: LinkDef[];
  /** The viewed site's own structure mesh, or `undefined`/`null` for none
   *  (no `structure_type` recorded, or a disguised rooftop install — see
   *  `isHiddenStructure()`). Skipped if its GLB isn't loaded yet, same as
   *  the outdoor cabinet swap below — no procedural fallback for towers. */
  structure?: StructureSpec | null;
  /** Nodes with this site but no rack (`Node.mount`) — rendered as simple
   *  markers next to the structure, not real chassis geometry. */
  outdoorNodes?: OutdoorNodeMarker[];
  /** Side panels on doored racks are solid by default; 'perforated' swaps in
   *  an alpha-tested hole pattern (20 mm pitch, 5 mm holes, authored). */
  sidePanels?: 'solid' | 'perforated';
}

export interface BuiltScene {
  root: THREE.Group;
  registry: Registry;
  trayY: number;
  /** Total real-rack row width in metres (sum of enclosure widths + 0.1m
   *  gaps, N-1 gaps for N bays). Exposed so the host panel's camera framing
   *  can widen the frustum for a wide row instead of duplicating this
   *  arithmetic (NG-PH3D P41). */
  rowWidthM: number;
}

/** Exact non-brand GLB families needed for one scene. The host calls this
 * before rebuilding, avoiding the old startup download of every connector,
 * cage, cabinet and tower. Generic MPO deliberately has no GLB until a
 * primary standalone-plug envelope is available. */
export function assetFamiliesForScene(
  opts: BuildOptions,
): Set<Exclude<AssetFamily, ChassisFamily>> {
  const result = new Set<Exclude<AssetFamily, ChassisFamily>>();
  const devices = new Map<string, DeviceDef>();
  for (const rack of opts.racks) {
    if (rack.enclosure === 'outdoor-nema') result.add('cabinet-outdoor');
    for (const device of rack.devices) {
      devices.set(device.id, device);
      for (const group of portGroupsOf(device)) {
        if (group.type === 'sfp28') result.add('cage-sfp');
        if (group.type === 'qsfp28') result.add('cage-qsfp');
        if (group.type === 'fxs') result.add('cage-rj11');
      }
    }
  }
  if (opts.structure) result.add(opts.structure.family);
  const typeAt = (endpoint: [string, number]): PortType | undefined => {
    const device = devices.get(endpoint[0]);
    if (!device) return undefined;
    let offset = 0;
    for (const group of portGroupsOf(device)) {
      if (endpoint[1] < offset + group.count) return group.type;
      offset += group.count;
    }
    return device.ptype;
  };
  for (const link of opts.links) {
    ([link.a, link.b] as const).forEach((endpoint, index) => {
      const family = connectorFamilyForEndpoint(link.m, typeAt(endpoint), link.endpoints?.[index]);
      if (family && family !== 'mpo') result.add(family);
      if ((link.m === 'dac' || link.m === 'aoc') && family) result.add('strain-relief');
      if (family?.startsWith('qsfp-')) result.add('qsfp-pull-loop');
    });
  }
  return result;
}

export function buildScene(opts: BuildOptions): BuiltScene {
  const mats = makeMaterials();
  const registry: Registry = {
    racks: {}, devices: {}, cables: [], fans: [], packets: [], labels: [], doors: [], disposables: [], fineDetail: [], coarseDetail: [],
    instancer: new DeviceInstancer(),
  };
  const root = new THREE.Group();
  root.name = 'netgeo-physical-plant';

  // NG-PH3D 3a: instance transforms for the Blender-authored rj45/lc boot
  // assets, collected while cables are built and flushed into one
  // InstancedMesh per family right before buildScene returns.
  const bootInstances: Record<BootFamily, {
    pos: THREE.Vector3; quat: THREE.Quaternion; color: THREE.Color; scale?: THREE.Vector3;
  }[]> = {
    rj45: [], lc: [], mpo: [], 'sfp-lc': [], 'sfp-dac': [], 'sfp-rj45': [],
    'qsfp-dac': [], 'qsfp-lc': [], 'qsfp-mpo': [],
    'strain-relief': [], 'qsfp-pull-loop': [],
  };

  // NG-PH3D 3b: same idea for the Blender-authored SFP/QSFP cage shells —
  // one InstancedMesh per family instead of a box (+ EMI lip) per port, so a
  // 48-port switch with 8 SFP+ uplinks costs one draw call for its cages,
  // not eight. `dev`/`port` ride along per-instance so click-to-patch
  // picking (Rack3DElevationPanel's raycaster) can resolve an InstancedMesh
  // hit's `instanceId` back to a real port — see the portMap stashed on the
  // flushed mesh below.
  const cageInstances: Record<CageFamily, { pos: THREE.Vector3; dev: string; port: number }[]> = {
    'cage-sfp': [], 'cage-qsfp': [], 'cage-rj11': [],
  };
  const CAGE_FAM: Record<'sfp28' | 'qsfp28' | 'fxs', CageFamily> = {
    sfp28: 'cage-sfp', qsfp28: 'cage-qsfp', fxs: 'cage-rj11',
  };
  // Every cage is authored with its length along local Y, origin at the
  // front mouth, body extending -Y into the chassis (build_assets.py header
  // comment). Devices always face +Z (portRefs sit in front of faceZ, see
  // devicePortWorld), so the same fixed rotation mounts every cage flush
  // with the faceplate — no per-port orientation needed.
  const CAGE_QUAT = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), new THREE.Vector3(0, 0, 1));

  /* Sesi LOD tuning (2026-09-02): the procedural RJ45/LC port decoration —
   * cage box, latch notch, keystone body, port LED, LC bores, LC adapter —
   * used to be one THREE.Mesh per port per part (a 48-port switch alone
   * cost ~190 draw calls just for these). Every part shares one fixed
   * material (mats.port/bezel/ledOn) and only differs by position + a
   * per-device box/cylinder size (faceplate height scales with U count), so
   * the same InstancedMesh-with-non-uniform-scale trick the SFP/QSFP cages
   * already use (above) applies: a single unit geometry (1x1x1 box, or a
   * unit cylinder for the LC bore) with each instance's real w/h/d baked
   * into that instance's own TRS matrix scale, not the shared geometry.
   * `dev`/`port` ride along so click-to-patch picking can resolve an
   * InstancedMesh hit back to a real port exactly like the cage instancing
   * above (see the portMap comment there). */
  interface PortDetailInstance { pos: THREE.Vector3; quat: THREE.Quaternion; scale: THREE.Vector3; dev: string; port: number }
  const portDetailInstances = {
    'rj45-cage': [] as PortDetailInstance[],
    'rj45-notch': [] as PortDetailInstance[],
    'keystone': [] as PortDetailInstance[],
    'port-led': [] as PortDetailInstance[],
    'lc-bore': [] as PortDetailInstance[],
    'lc-adapter': [] as PortDetailInstance[],
  };
  const IDENTITY_QUAT = new THREE.Quaternion();
  const LC_BORE_QUAT = new THREE.Quaternion().setFromEuler(new THREE.Euler(Math.PI / 2, 0, 0));

  const track = <T extends THREE.BufferGeometry | THREE.Material | THREE.Texture>(x: T): T => {
    registry.disposables.push(x);
    return x;
  };
  for (const [k, m] of Object.entries(mats)) {
    if (k === 'media') continue;
    track(m as THREE.MeshStandardMaterial);
  }
  for (const pair of Object.values(mats.media)) {
    track(pair.jk);
    track(pair.jkDim);
    track(pair.bt);
  }

  const box = (w: number, h: number, d: number, material: THREE.Material, name?: string) => {
    const mesh = new THREE.Mesh(track(new THREE.BoxGeometry(w, h, d)), material);
    mesh.name = name || 'part';
    return mesh;
  };

  /** Bake a local transform into a geometry's vertices — the same transform
   *  an Object3D with this position/Euler rotation would apply at render
   *  time, computed the same way (compose from position+quaternion) so a
   *  merged part lands exactly where the individual mesh it replaces would
   *  have. Mutates and returns `g`; used only on geometries about to be
   *  merged, never on one already in the scene. */
  const place = (g: THREE.BufferGeometry, x: number, y: number, z: number, rx = 0, ry = 0, rz = 0) => {
    if (rx || ry || rz) {
      const q = new THREE.Quaternion().setFromEuler(new THREE.Euler(rx, ry, rz, 'XYZ'));
      g.applyMatrix4(new THREE.Matrix4().compose(new THREE.Vector3(x, y, z), q, new THREE.Vector3(1, 1, 1)));
    } else {
      g.translate(x, y, z);
    }
    return g;
  };

  /** A positioned (never-added-to-scene) box geometry, for `mergeParts` below.
   *  Not tracked — it's consumed and disposed by the merge, never rendered
   *  on its own. */
  const boxGeo = (w: number, h: number, d: number, x: number, y: number, z: number) =>
    place(new THREE.BoxGeometry(w, h, d), x, y, z);

  /** NG-PH3D P4: fold N identical-material, non-interactive part copies (rail
   *  holes aside — those are already a texture) into one draw call instead of
   *  N. Only for parts nothing ever picks individually (no `userData.dev`) —
   *  callers are responsible for that invariant, since a merged mesh can't
   *  carry per-part pick data. Inputs are disposed after merging; only the
   *  merged result is tracked for scene cleanup.
   *
   *  Also stashes each input's own local bounding box in `userData.partBoxes`
   *  *before* disposing it — one enclosing `Box3.setFromObject` over parts
   *  scattered on opposite sides of a rack (e.g. left+right side panels)
   *  would falsely claim the empty gap between them as solid. The
   *  no-intersection test (rack3d.test.ts) reads this instead of the mesh's
   *  own envelope for exactly that reason. */
  const mergeParts = (name: string, material: THREE.Material, geoms: THREE.BufferGeometry[]) => {
    const partBoxes = geoms.map((g) => {
      g.computeBoundingBox();
      return g.boundingBox!.clone();
    });
    const merged = track(mergeGeometries(geoms, false));
    for (const g of geoms) g.dispose();
    const mesh = new THREE.Mesh(merged, material);
    mesh.name = name;
    mesh.userData.partBoxes = partBoxes;
    return mesh;
  };

  const perforatedPanelMat = (specKey: string, d: number, h: number) => {
    const c = document.createElement('canvas');
    c.width = c.height = 16;
    const cx = c.getContext('2d')!;
    cx.fillStyle = '#fff'; cx.fillRect(0, 0, 16, 16);
    cx.globalCompositeOperation = 'destination-out';
    cx.beginPath(); cx.arc(8, 8, 4, 0, Math.PI * 2); cx.fill();
    const t = track(new THREE.CanvasTexture(c));
    t.wrapS = t.wrapT = THREE.RepeatWrapping;
    t.repeat.set(d / 0.02, h / 0.02);
    const pm = track(mat('side-panel-perf-' + specKey, 0x2a2a2d, { roughness: 0.55, metalness: 0.3, side: THREE.DoubleSide }));
    pm.map = t; pm.alphaTest = 0.5;
    return pm;
  };

  /* ─── Enclosure ───────────────────────────────────────────────────────── */
  function buildRack(key: string, specKey: string, x: number, ruHeight?: number, devices: readonly DeviceDef[] = []) {
    const s = deriveSpec(specKey, ruHeight);
    const w = s.w / 1000, d = s.d / 1000, h = s.h / 1000;
    const g = new THREE.Group();
    g.name = 'rack-' + key + '-' + specKey;
    g.position.set(x, 0, 0);

    // Slice 6 (outdoor placement): 'outdoor-nema' has a real Blender-
    // authored shell (cabinet-outdoor.glb, true 600x800x2000mm, base-centre
    // origin — build_assets.py) instead of the generic procedural frame
    // below. Swap to it once loaded; fall back to the procedural build
    // otherwise (same loader-then-fallback convention bootAssets.ts already
    // documents for the rj45/lc/cage families) so a scene built before
    // loadBootAssets() resolves still renders something. `registry.racks`
    // still carries the real w/d/h either way, so device RU placement
    // inside this cabinet (buildDevice) is unaffected by which shell drew.
    if (specKey === 'outdoor-nema') {
      const cabGeo = getBootGeometry('cabinet-outdoor');
      if (cabGeo) {
        const shell = new THREE.Mesh(cabGeo, track(mat('cabinet-outdoor', s.frame, { roughness: 0.6, metalness: 0.2 })));
        shell.name = 'cabinet-outdoor-shell';
        g.add(shell);
        registry.racks[key] = { group: g, spec: s, specKey, w, d, h, x };
        return g;
      }
    }

    // RACK-1: a vendor GLB (Blender-authored from V sources) replaces the procedural frame, rails, casters, panels,
    // doors and roof entries. The EIA rail planes inside it are the ones the procedural build uses, so device RU
    // placement is identical; PDU, vertical manager and cable routing below are unchanged. A rack whose U count
    // differs from the template SKU has no model (a different real SKU), so it stays procedural.
    const shell = !ruHeight || ruHeight === RACK_SPECS[specKey]!.u ? getRackAsset(specKey)?.clone(true) : undefined;
    if (shell) {
      shell.name = 'rack-shell-' + specKey;
      g.add(shell);
      for (const [pivot, rear] of [['door_front', 0], ['door_rear_l', 1], ['door_rear_r', -1]] as const) {
        const hinge = shell.getObjectByName(pivot);
        if (!hinge) continue;
        hinge.userData.doorPivot = true;
        if (rear) hinge.userData.rear = rear; // GLB pivots swing outward (the procedural rear pair swings inward)
        registry.doors.push(hinge);
      }
    }
    const frameMat = track(mat('frame-' + specKey, s.frame, { roughness: 0.5, metalness: 0.35 }));
    const mgX = w / 2 - 0.041, mgZ = d / 2 - 0.115;
    const railTop = 0.055 + s.u * U;
    if (!shell) {
      const postW = 0.024, postD = 0.05;
      const railX = MOUNT_W / 2; // EIA-310 hole centres, 465.1 mm apart
      const postX = w / 2 - postW / 2;

      // four 16-gauge corner uprights; EIA rails front and rear, square-punched
      const railMat = track(mat('rail-' + specKey, 0xffffff, { roughness: 0.55, metalness: 0.35 }));
      railMat.map = track(railTexture(s.u));
      const railH = s.u * U;
      // NG-PH3D P4: uprights/rails/accessory channels/frame rails/roof/base
      // beams/casters/feet are fixed per rack (not device-count-scaled) but
      // were still ~30 draw calls of static, never-picked geometry — accumulate
      // by material below, merge once each instead of one draw per part.
      const frameGeos: THREE.BufferGeometry[] = [];
      const railGeos: THREE.BufferGeometry[] = [];
      for (const sx of [-1, 1]) {
        for (const sz of [-1, 1]) {
          frameGeos.push(boxGeo(postW, h, postD, sx * postX, h / 2, sz * (d / 2 - postD / 2)));
        }
        for (const rz of [d / 2 - 0.09, -d / 2 + 0.16]) {
          railGeos.push(boxGeo(0.022, railH, 0.02, sx * railX, 0.055 + railH / 2, rz));
        }
      }
      // zero-U accessory channels in the rear corners (PDU / organiser bays)
      for (const sx of [-1, 1]) {
        frameGeos.push(boxGeo(0.05, railH, 0.05, sx * (w / 2 - 0.028), 0.055 + railH / 2, -d / 2 + 0.095));
      }
      // top/bottom frame rails
      for (const sz of [-1, 1]) {
        for (const sy of [0.02, h - 0.02]) {
          frameGeos.push(boxGeo(w, 0.03, postD, 0, sy, sz * (d / 2 - postD / 2)));
        }
      }
      // roof + plinth + side panels
      const ex = { x: w / 2 - 0.13, z: d / 2 - 0.2, w: 0.21, d: 0.11 };
      if (s.exit === 'top') {
        // roof in four pieces around the brush-plate aperture
        const parts: [number, number, number, number][] = [
          [w, d / 2 - ex.z - ex.d / 2, 0, (ex.z + ex.d / 2 + d / 2) / 2],
          [w, ex.z - ex.d / 2 + d / 2, 0, (ex.z - ex.d / 2 - d / 2) / 2],
          [ex.x - ex.w / 2 + w / 2, ex.d, (ex.x - ex.w / 2 - w / 2) / 2, ex.z],
          [w / 2 - (ex.x + ex.w / 2), ex.d, (ex.x + ex.w / 2 + w / 2) / 2, ex.z],
        ];
        for (const [pw, pd, px, pz] of parts) {
          if (pw <= 0.001 || pd <= 0.001) continue;
          frameGeos.push(boxGeo(pw, 0.02, pd, px, h + 0.01, pz));
        }
      } else {
        frameGeos.push(boxGeo(w, 0.02, d, 0, h + 0.01, 0));
      }
      for (const sz of [-1, 1]) {
        frameGeos.push(boxGeo(w, 0.035, 0.045, 0, -0.018, sz * (d / 2 - 0.03)));
      }
      // folded into the frame merge (same material): nameplate, plus 1U
      // horizontal cable managers in free U
      frameGeos.push(boxGeo(0.16, 0.02, 0.004, 0, h + 0.03, d / 2 - 0.02));
      const faceZ0 = d / 2 - 0.088;
      for (const u of pickManagerSlots(devices, s.u)) frameGeos.push(...managerGeometry(u, PANEL_W - 0.016, faceZ0));
      g.add(mergeParts('rack-frame-merged', frameMat, frameGeos));
      g.add(mergeParts('rack-rails-merged', railMat, railGeos));
      // M6 screws (front) and cage nuts (behind the front rail), one merged draw
      const hw = mountHardware(devices.filter((dv) => dv.rackMounted !== false && dv.u >= 1 && dv.u + dv.h - 1 <= s.u), MOUNT_W, faceZ0, d / 2 - 0.1 - 0.002);
      if (hw.length) {
        const steel = mergeParts('mount-hardware-merged', track(mat('mount-steel', 0xa9acb0, { roughness: 0.4, metalness: 0.8 })), hw);
        g.add(steel);
        registry.fineDetail.push(steel);
      }

      const casterGeos: THREE.BufferGeometry[] = [];
      const footGeos: THREE.BufferGeometry[] = [];
      for (const sx of [-1, 1]) {
        for (const sz of [-1, 1]) {
          casterGeos.push(place(new THREE.CylinderGeometry(0.026, 0.026, 0.016, 12), sx * (w / 2 - 0.06), -0.044, sz * (d / 2 - 0.07), 0, 0, Math.PI / 2));
          footGeos.push(place(new THREE.CylinderGeometry(0.016, 0.019, 0.03, 10), sx * (w / 2 - 0.022), -0.037, sz * (d / 2 - 0.028)));
        }
      }
      g.add(mergeParts('casters-merged', mats.velcro, casterGeos));
      g.add(mergeParts('feet-merged', mats.handle, footGeos));
      if (s.door) {
        const sideExit = s.exit === 'side';
        const sideGeos: THREE.BufferGeometry[] = [];
        const latchGeos: THREE.BufferGeometry[] = [];
        for (const sx of [-1, 1]) {
          if (sideExit && sx === 1) {
            // right-hand panel split around the cable cutout
            const cy = h * 0.86, cz = d / 2 - 0.22, ch = 0.36, cd = 0.12;
            const segs: [number, number, number, number][] = [
              [h - 0.08 - (cy + ch / 2 - 0.04), d - 0.06, (cy + ch / 2 + h - 0.04) / 2, 0],
              [cy - ch / 2 - 0.04, d - 0.06, (0.04 + cy - ch / 2) / 2, 0],
              [ch, d / 2 - 0.03 - (cz + cd / 2), cy, (cz + cd / 2 + d / 2 - 0.03) / 2],
              [ch, cz - cd / 2 + (d / 2 - 0.03), cy, (cz - cd / 2 - d / 2 + 0.03) / 2],
            ];
            for (const [ph, pd, py, pz] of segs) {
              if (ph <= 0.001 || pd <= 0.001) continue;
              sideGeos.push(boxGeo(0.008, ph, pd, w / 2 - 0.004, py, pz));
            }
          } else {
            for (const half of [0, 1]) {
              const ph = (h - 0.1) / 2;
              sideGeos.push(boxGeo(0.008, ph - 0.004, d - 0.06, sx * (w / 2 - 0.004), 0.05 + ph / 2 + half * ph, 0));
              latchGeos.push(boxGeo(0.01, 0.03, 0.012, sx * (w / 2 - 0.008), 0.05 + ph * (half + 0.5), d / 2 - 0.09));
            }
          }
        }
        if (sideGeos.length) g.add(mergeParts('side-panels-merged', opts.sidePanels === 'perforated' ? perforatedPanelMat(specKey, d, h) : mats.panelDark, sideGeos));
        if (latchGeos.length) g.add(mergeParts('panel-latches-merged', mats.handle, latchGeos));
        // perforated front door on a hinge group
        const hinge = new THREE.Group();
        hinge.name = 'door-hinge-' + key;
        hinge.position.set(-w / 2, h / 2, d / 2 + 0.115);
        const door = box(w, h - 0.06, 0.014, mats.mesh, 'mesh-door');
        door.position.set(w / 2, 0, 0.007);
        hinge.add(door);
        // stand-off brackets that carry the door clear of the patch field
        for (const sy of [h * 0.47, -h * 0.47]) {
          const arm = box(0.016, 0.016, 0.115, frameMat, 'door-standoff');
          arm.position.set(0, sy, -0.0575);
          hinge.add(arm);
        }
        const handle = box(0.022, 0.13, 0.026, mats.handle, 'door-handle');
        handle.position.set(w - 0.052, 0, 0.022);
        hinge.add(handle);
        const lockRod = box(0.008, h - 0.3, 0.01, frameMat, 'three-point-rod');
        lockRod.position.set(w - 0.052, 0, 0.014);
        hinge.add(lockRod);
        g.add(hinge);
        registry.doors.push(hinge);

        // rear pair of split doors, hinged outboard on each side
        for (const sx of [-1, 1]) {
          const rh = new THREE.Group();
          rh.name = 'rear-door-hinge-' + key + (sx > 0 ? '-r' : '-l');
          rh.position.set(sx * (w / 2), h / 2, -d / 2 - 0.01);
          const leaf = box(w / 2, h - 0.08, 0.012, mats.mesh, 'rear-door');
          leaf.position.set(-sx * (w / 4), 0, -0.006);
          rh.add(leaf);
          const rHandle = box(0.02, 0.1, 0.022, mats.handle, 'rear-door-handle');
          rHandle.position.set(-sx * (w / 2 - 0.05), 0, -0.016);
          rh.add(rHandle);
          rh.userData.rear = sx;
          g.add(rh);
          registry.doors.push(rh);
        }
      }
    }
    // 0U PDUs in the rear channels: feed A at +x, feed B at -x, each with a
    // C19 block and C13 rows (rackHardware.pduOutlets; counts UNVERIFIED).
    // NG-PH3D P4: bodies and outlets are two merged meshes, not 2 + 20 draws.
    const pduH = h * 0.78, pduBottom = h * 0.5 - pduH / 2;
    const pduBodies: THREE.BufferGeometry[] = [];
    const outletGeos: THREE.BufferGeometry[] = [];
    for (const sx of [1, -1]) {
      pduBodies.push(boxGeo(0.052, pduH, 0.05, sx * (w / 2 - 0.05), h * 0.5, -d / 2 + 0.1));
      for (const o of pduOutlets(pduH)) {
        outletGeos.push(boxGeo(o.w, o.h, 0.006, sx * (w / 2 - 0.05), pduBottom + o.y, -d / 2 + 0.075));
      }
    }
    g.add(mergeParts('pdu-vertical', mats.pdu, pduBodies));
    g.add(mergeParts('pdu-outlets-merged', mats.panelDark, outletGeos));
    if (!shell) {
      // cable exit: brush plate on the roof, side cutout, or rear gland plate
      if (s.exit === 'top') {
        // AR3100 roof: brush-filled slots. Plates + bristles were up to ~60
        // draw calls per rack on their own (the plan's own named worst offender)
        // — merged per material into two meshes instead of one per part.
        const slots: [number, number, number, number][] = [
          [0.09, 0.06, w / 2 - 0.048, d / 2 - 0.2], [0.175, 0.06, -(w / 2 - 0.13), d / 2 - 0.2],
          [0.175, 0.06, 0, d / 2 - 0.2], [0.175, 0.06, w / 2 - 0.13, -0.02],
          [0.175, 0.06, -(w / 2 - 0.13), -0.02], [0.167, 0.079, 0, -0.02],
          [0.167, 0.079, w / 2 - 0.13, -d / 2 + 0.16], [0.245, 0.079, -0.06, -d / 2 + 0.16],
        ];
        const plateGeos: THREE.BufferGeometry[] = [];
        const bristleGeos: THREE.BufferGeometry[] = [];
        for (const [sw, sd, sx2, sz2] of slots) {
          plateGeos.push(boxGeo(Math.min(sw, w - 0.06), 0.005, sd, sx2, h + 0.012, sz2));
          const n = Math.max(3, Math.round(sd / 0.012));
          for (let i = 0; i < n; i++) {
            bristleGeos.push(boxGeo(Math.min(sw, w - 0.07), 0.012, 0.0035, sx2, h + 0.019, sz2 - sd / 2 + 0.004 + i * (sd / n)));
          }
        }
        g.add(mergeParts('exit-brush-plates-merged', mats.panelDark, plateGeos));
        g.add(mergeParts('exit-brush-bristles-merged', mats.velcro, bristleGeos));
      } else if (s.exit === 'side') {
        const cut = box(0.008, 0.34, 0.1, mats.panelDark, 'exit-side-cutout');
        cut.position.set(w / 2 - 0.004, h * 0.86, d / 2 - 0.22);
        g.add(cut);
      } else {
        const gland = box(0.2, 0.1, 0.006, mats.panelDark, 'exit-gland-plate');
        gland.position.set(0, h * 0.9, -d / 2 + 0.02);
        g.add(gland);
      }
    }

    // vertical manager: backing trough + D-ring anchors every 2U
    const trough = box(0.03, railTop - 0.1, 0.012, frameMat, 'manager-trough');
    trough.position.set(mgX + 0.017, 0.075 + (railTop - 0.1) / 2, mgZ - 0.012);
    g.add(trough);
    // NG-PH3D P4: up to ~20 ring+post pairs on a 42U rack (40 draws) for
    // parts nothing ever picks — merged per material (ring/post use
    // different geometry AND material, so two merges, not one).
    const ringGeos: THREE.BufferGeometry[] = [];
    const postGeos: THREE.BufferGeometry[] = [];
    for (let uu = 2; uu < s.u - 1; uu += 2) {
      const y = 0.055 + uu * U;
      ringGeos.push(place(new THREE.TorusGeometry(0.019, 0.0022, 5, 14, Math.PI * 1.35), mgX, y, mgZ, 0, Math.PI / 2, -Math.PI * 0.32));
      postGeos.push(boxGeo(0.006, 0.006, 0.026, mgX + 0.012, y, mgZ - 0.006));
    }
    if (ringGeos.length) {
      g.add(mergeParts('manager-d-rings-merged', mats.handle, ringGeos));
      g.add(mergeParts('d-ring-posts-merged', frameMat, postGeos));
    }

    registry.racks[key] = { group: g, spec: s, specKey, w, d, h, x };
    return g;
  }

  /* ─── Devices ─────────────────────────────────────────────────────────── */
  /** Real faceplates: RJ45 switches run two rows of 24 in banks of 6; patch
   *  panels run one row of 24 in two banks of 12; SFP cages sit in one row.
   *  Walks `portGroupsOf(def)` left-to-right, each group getting a width
   *  slice proportional to its own port count, so a device with several
   *  real port families (e.g. 48× RJ45 + 8× SFP+ uplinks) draws each family
   *  with its own connector geometry instead of one uniform block. */
  function portLayout(def: DeviceDef, panelW: number) {
    const groups = portGroupsOf(def);
    const total = groups.reduce((s, gr) => s + gr.count, 0);
    if (!total) return [] as { i: number; ptype: PortType; row: number; bank: number; x: number; y: number; w: number }[];
    const marginFor = (t: PortType) => (t === 'bay' ? 0.12 : 0.155); // room for LEDs + uplinks
    const margin = Math.min(panelW * 0.35, Math.max(...groups.map((gr) => marginFor(gr.type))));
    const usableTotal = panelW - margin;
    const out: { i: number; ptype: PortType; row: number; bank: number; x: number; y: number; w: number }[] = [];
    let i = 0;
    let x0 = -panelW / 2 + Math.min(0.085, panelW * 0.2);
    for (const grp of groups) {
      const n = grp.count;
      const ptype = grp.type;
      const twoRow = (ptype === 'rj45' && n >= 20) || (ptype === 'bay' && def.h >= 2);
      const bankOf = ptype === 'rj45' ? 6 : ptype === 'bay' ? 0 : 4;
      const rows = twoRow ? 2 : 1;
      const perRow = Math.ceil(n / rows);
      const banks = bankOf ? Math.ceil(perRow / bankOf) : 1;
      const groupW = usableTotal * (n / total);
      const gap = banks > 1 ? 0.0055 : 0;
      const pitch = (groupW - gap * (banks - 1)) / perRow;
      for (let k = 0; k < n; k++) {
        const r = Math.floor(k / perRow), c = k % perRow;
        const bank = bankOf ? Math.floor(c / bankOf) : 0;
        const rowY = rows === 1
          ? ptype === 'bay' ? 0 : def.h * U * 0.04
          : r === 0 ? def.h * U * 0.21 : -def.h * U * 0.2;
        out.push({
          i, ptype, row: r, bank,
          x: x0 + c * pitch + pitch / 2 + bank * gap,
          y: rowY,
          w: Math.min(pitch * 0.78, ptype === 'rj45' ? 0.0115 : 0.0135),
        });
        i++;
      }
      x0 += groupW;
    }
    return out;
  }

  const deferTextures = opts.racks.reduce((n, b) => n + b.devices.length, 0) > LARGE_SCENE;

  function buildDevice(def: DeviceDef, rackKey: string) {
    const rack = registry.racks[rackKey]!;
    const g = new THREE.Group();
    g.name = 'device-' + def.id;
    const h = def.h * U - 0.0015;
    // world Y this device's group lands at (set on `g` at the end, computed
    // here too since NG-PH3D 3b's scene-level cage InstancedMesh needs each
    // port's world position while devices are still being built).
    const [unitLo, unitHi] = rackUnitYRange(def.u, def.h);
    const devY = (unitLo + unitHi) / 2;
    const heuristicDepth = def.kind === 'server' ? Math.min(0.72, rack.d - 0.18) : def.kind === 'switch' ? 0.42 : 0.16;
    // Real per-SKU depth (§8.1), clamped so a deep-but-real chassis (e.g.
    // Dell R740's 737.5mm) never pokes out of a shallow enclosure profile —
    // same safety margin the server heuristic above already applies.
    const depth = def.bodyDepthM != null ? Math.min(def.bodyDepthM, Math.max(0.05, rack.d - 0.18)) : heuristicDepth;
    const bodyW = def.bodyWidthM ?? CHASSIS_BODY_W;
    // A verified desktop/wall chassis is the device itself, not a 19-inch
    // faceplate. Width alone is not enough: some real rack chassis are narrow
    // between their ears, so only explicit catalog evidence disables them.
    const rackMounted = def.rackMounted !== false;
    const panelW = rackMounted ? PANEL_W : bodyW;
    // faceplate art is dim under an ortho key light; lift the chassis tone so
    // the panel reads at 2.5D scale instead of going to mud. QA 2026-09-01:
    // the old 2.6x lift plus a very hot "faceplate-fill" key light (see
    // makeMaterials's caller below) blew this out to near-white next to the
    // rack's near-black frame — toned down together with that light so the
    // faceplate reads as "lit metal" rather than "overexposed", not just
    // uniformly dimmer (a single-light cut alone would still clip here).
    const lift = (hex: number) => {
      const c = new THREE.Color(hex).convertSRGBToLinear();
      c.r = Math.min(1, c.r * 1.7 + 0.05);
      c.g = Math.min(1, c.g * 1.7 + 0.05);
      c.b = Math.min(1, c.b * 1.7 + 0.055);
      return c.convertLinearToSRGB();
    };
    const baseHex = def.chassis ?? (def.kind === 'patch' || def.kind === 'odf' || def.kind === 'duct' ? 0x3a3a3c : 0x1c1c1a);
    const chassisMat = track(new THREE.MeshStandardMaterial({ color: lift(baseHex), roughness: 0.5, metalness: 0.34 }));
    applyFinish(chassisMat, 'powder');
    chassisMat.name = 'chassis-' + def.id;
    // body is the sheet-metal box between the rack ears — narrower than the
    // 482.6mm faceplate/ears (CHASSIS_BODY_W, see its own comment above).
    const chassisGeo = def.chassisAsset ? getBootGeometry(def.chassisAsset) : undefined;
    const visualChassis = def.chassisAsset ? getVisualChassis(def.chassisAsset, rackMounted) : undefined;
    // Cached GLB geometry is shared across scene rebuilds and therefore is
    // deliberately not registered in this scene's disposable list.
    // A Blender SKU is never cloned per device: `body` is an empty anchor and the DeviceInstancer draws one instance
    // of the SKU's shared meshes at its world matrix (chassis, LEDs, FRU modules, far impostor).
    const body: THREE.Object3D = visualChassis ? new THREE.Group()
      : chassisGeo ? new THREE.Mesh(chassisGeo, chassisMat) : box(bodyW, h, depth, chassisMat, 'chassis');
    body.name = 'chassis';
    body.position.set(0, 0, rack.d / 2 - 0.09 - depth / 2);
    body.userData.dev = def.id;
    g.add(body);
    let instModules: { slotId: string; part: string; asset: THREE.Object3D; anchorName: string }[] = [];
    if (visualChassis) {
      for (const mount of def.moduleMounts ?? []) {
        const anchorName = moduleAnchor(mount.slotId);
        const anchor = anchorName ? visualChassis.getObjectByName(anchorName) : undefined;
        const asset = getModuleAsset(mount.part);
        if (anchor && asset) {
          // empty marker keeps the node addressable (`module-<slot>-<part>`); the module meshes are instanced
          const marker = new THREE.Group();
          marker.name = `module-${mount.slotId}-${mount.part}`;
          marker.userData.dev = def.id;
          marker.userData.slot = mount.slotId;
          body.add(marker);
          instModules.push({ slotId: mount.slotId, part: mount.part, asset, anchorName: anchorName! });
        }
      }
    }
    if (visualChassis) {
      // Full visual chassis own their ports, metal and rack brackets. Their
      // decorative sockets never create logical ports; transparent hit meshes
      // carry catalog ordinals for raycasting/cabling. Position cues are
      // authored with the matching Blender model and remain separate from the
      // data-driven interface list.
      const faceZ = rack.d / 2 - 0.088;
      const portRefs: Record<number, THREE.Vector3> = {};
      const anchors: { x: number; y: number; w: number; h: number }[] = [];
      if (def.chassisAsset && R1_PORT_ANCHORS[def.chassisAsset]) {
        for (const [x, y, w, h] of R1_PORT_ANCHORS[def.chassisAsset]!) anchors.push({ x, y, w, h });
      } else if (def.chassisAsset === 'chassis-mikrotik-rb5009-k79') {
        for (const x of [-0.083, -0.039, -0.0197, -0.0004, 0.0189,
          0.0382, 0.0575, 0.0768, 0.0961]) anchors.push({ x, y: 0, w: 0.016, h: 0.014 });
      } else if (def.chassisAsset === 'chassis-mikrotik-ccr2116-12g-4splus') {
        // Logical order follows the routers pack: ether1..12, ether13/MGMT,
        // SFP+1..4, then console. Positions mirror the Blender visual.
        for (let col = 0; col < 6; col++) for (const y of [0.0082, -0.0082]) anchors.push({
          x: -0.111 + col * 0.015, y, w: 0.0119, h: 0.0091,
        });
        anchors.push({ x: -0.006, y: 0.0082, w: 0.0119, h: 0.0091 });
        for (const x of [-0.190, -0.1745, -0.159, -0.1435]) anchors.push({
          x, y: 0, w: 0.0134, h: 0.0085,
        });
        anchors.push({ x: 0.013, y: 0.0082, w: 0.0119, h: 0.0091 });
      } else if (def.chassisAsset === 'chassis-mikrotik-hex-rb750gr3') {
        // Logical order follows the routers pack: ether1..5. Positions mirror
        // the Blender visual; USB and DC remain non-cableable visual sockets.
        for (const x of [-0.027, -0.0135, 0, 0.0135, 0.027]) anchors.push({
          x, y: -0.001, w: 0.012, h: 0.0085,
        });
      } else if (def.chassisAsset === 'chassis-forcepoint-n60l') {
        // Logical pack order is Ethernet 0..3 then console. The connectors
        // are rear-facing in the authored GLB; these transparent anchors use
        // the matching X/Y layout while preserving catalog ordinals.
        for (const x of [-0.047, -0.031]) for (const y of [0.007, -0.007]) anchors.push({
          x, y, w: 0.012, h: 0.009,
        });
        anchors.push({ x: 0.006, y: 0.007, w: 0.012, h: 0.009 });
      } else if (def.chassisAsset === 'chassis-supermicro-sys-112c-tn') {
        // Only the dedicated BMC LAN is a fixed network interface; AIOM data
        // ports depend on optional modules and are intentionally not invented.
        anchors.push({ x: 0.060, y: 0, w: 0.012, h: 0.009 });
      } else if (def.chassisAsset === 'chassis-gigabyte-r264-s30-aav1') {
        // Pack order is fixed LAN then management LAN; the manual's rear strip
        // places MLAN left of LAN, so ordinal zero deliberately starts right.
        anchors.push({ x: 0.068, y: -0.025, w: 0.012, h: 0.009 });
        anchors.push({ x: 0.050, y: -0.025, w: 0.012, h: 0.009 });
      } else if (def.chassisAsset === 'chassis-netapp-aff-a90') {
        for (const y of [0.047, -0.047]) anchors.push({ x: 0.025, y, w: 0.012, h: 0.009 });
        for (const y of [0.047, -0.047]) for (const x of [-0.030, -0.010]) anchors.push({
          x, y, w: 0.0162, h: 0.009,
        });
      } else if (def.chassisAsset === 'chassis-ibm-flashsystem-5600') {
        for (const x of [-0.102, -0.078, 0.078, 0.102]) anchors.push({
          x, y: 0, w: 0.013, h: 0.0085,
        });
      } else if (def.chassisAsset === 'chassis-ruijie-rg-nbr6215-e') {
        // The exact copper name-to-socket mapping is UNVERIFIED; keep the
        // logical WAN/LAN/switchable sequence in a stable left-to-right walk.
        for (let index = 0; index < 8; index++) anchors.push({
          x: -0.115 + index * 0.029, y: -0.003, w: 0.012, h: 0.009,
        });
        // Pack order is 1G SFP then 10G SFP+, opposite the physical left-right order.
        anchors.push({ x: 0.149, y: -0.003, w: 0.014, h: 0.0085 });
        anchors.push({ x: 0.130, y: -0.003, w: 0.014, h: 0.0085 });
      } else if (def.chassisAsset === 'chassis-baicells-neutrino430') {
        anchors.push({ x: 0.018, y: 0, w: 0.012, h: 0.009 });
        anchors.push({ x: 0.050, y: 0, w: 0.014, h: 0.0085 });
      } else if (def.chassisAsset === 'chassis-cisco-c9300-48p-nm8x') {
        for (const y of [0.0082, -0.0082]) {
          for (let col = 0; col < 24; col++) anchors.push({
            x: -0.172 + col * 0.0129, y, w: 0.0119, h: 0.0091,
          });
        }
        for (const y of [0.008, -0.008]) {
          for (let col = 0; col < 4; col++) anchors.push({
            x: 0.158 + col * 0.0152, y, w: 0.014, h: 0.00895,
          });
        }
      } else if (def.chassisAsset === 'chassis-huawei-s5735-l48t4s-a-v2') {
        // Huawei numbers top to bottom, then left to right, from 1/0/1; the
        // 4 SFP (2x2 block) continue that walk. Mirrors the Blender builder.
        for (let col = 0; col < 24; col++) for (const y of [0.0082, -0.0082]) anchors.push({
          x: -0.2075 + col * 0.013 + Math.floor(col / 6) * 0.006, y, w: 0.0119, h: 0.0091,
        });
        for (let col = 0; col < 2; col++) for (const y of [0.0082, -0.0082]) anchors.push({
          x: 0.1335 + col * 0.015, y, w: 0.0134, h: 0.0085,
        });
      }
      // Pack-provided visual chassis without a hand-authored anchor table
      // still use the same catalog-driven layout as the procedural faceplate.
      // This keeps passive patch/ODF/PDU ports cableable without pretending
      // decorative Blender sockets are the topology's source of truth.
      if (anchors.length === 0 && def.ports > 0) {
        for (const port of portLayout(def, panelW)) {
          anchors.push({ x: port.x, y: port.y, w: port.w, h: h * 0.3 });
        }
      }
      const proxyCount = Math.min(def.ports, anchors.length);
      // Port hit boxes are shared scene-level instances (DeviceInstancer): local [x y z sx sy sz] per port.
      const portLocal = new Float32Array(proxyCount * 6);
      for (let i = 0; i < proxyCount; i++) {
        const anchor = anchors[i]!;
        portLocal.set([anchor.x, anchor.y, faceZ + 0.003, anchor.w, anchor.h, 0.002], i * 6);
        portRefs[i] = new THREE.Vector3(anchor.x, anchor.y, faceZ + 0.01);
      }
      registry.instancer.addGlb({
        dev: def.id, skuKey: `${def.chassisAsset}|${rackMounted}`, source: visualChassis, node: body,
        dims: new THREE.Vector3(bodyW, h, depth), vendor: def.brand, modules: instModules, portLocal, portCount: proxyCount,
        // Same model => same baked face texture, so a 5 000-node plant allocates one texture per model, not per device.
        impKey: `${def.chassisAsset}|${def.brand}|${def.model}|${def.ports}|${def.h}|${rackMounted}`,
        impMat: () => {
          const m = new THREE.MeshStandardMaterial({ color: lift(baseHex), roughness: 0.58, metalness: 0.25 });
          m.name = `chassis-lod-far-${def.chassisAsset}`;
          m.map = faceTexture(def, false);
          registry.disposables.push(m.map);
          return m;
        },
      });
      g.position.y = devY;
      registry.devices[def.id] = { def, group: g, rackKey, portRefs, faceZ };
      return g;
    }
    // Rack ears only belong to real rackmount-width equipment. A desktop ONU
    // placed on a shelf must not masquerade as a full-width faceplate.
    if (rackMounted) {
      for (const sx of [-1, 1]) {
        const ear = box(0.016, h, 0.004, chassisMat, 'rack-ear');
        ear.position.set(sx * (PANEL_W / 2 + 0.008), 0, rack.d / 2 - 0.088);
        ear.userData.dev = def.id;
        g.add(ear);
      }
    }
    const faceZ = rack.d / 2 - 0.088;
    // Large plants build a procedural device's two 0.5 MB canvases only when it is first drawn (see DeviceInstancer).
    const lazyTextures: (() => void)[] = [];
    const setMap = (m: THREE.MeshStandardMaterial, rear: boolean) => {
      const make = () => { m.map = track(faceTexture(def, rear)); m.needsUpdate = true; };
      if (deferTextures) lazyTextures.push(make); else make();
    };
    const faceMat = track(mat('face-' + def.id, 0xffffff, { roughness: 0.52, metalness: 0.28 }));
    applyFinish(faceMat, 'powder');
    setMap(faceMat, false);
    const plate = box(panelW - 0.006, h - 0.0018, 0.003, faceMat, 'front-plate');
    plate.position.set(0, 0, faceZ - 0.0005);
    plate.userData.dev = def.id;
    g.add(plate);
    // brand accent stripe
    const stripe = box(0.006, h * 0.7, 0.003, track(mat('accent-' + def.id, def.accent, { roughness: 0.4 })), 'brand-stripe');
    stripe.position.set(-panelW / 2 + 0.014, 0, faceZ + 0.001);
    g.add(stripe);
    // white designation label, as on every real panel
    const labelStrip = box(panelW * 0.34, h * 0.16, 0.0025, mats.handle, 'designation-label');
    labelStrip.position.set(-panelW / 2 + 0.09 + panelW * 0.17, h * 0.34, faceZ + 0.002);
    g.add(labelStrip);

    // status LEDs
    for (let i = 0; i < 2; i++) {
      const led = new THREE.Mesh(track(new THREE.CylinderGeometry(0.0022, 0.0022, 0.003, 12)), i ? mats.ledAmber : mats.ledOn);
      led.name = 'led';
      led.rotation.x = Math.PI / 2;
      led.position.set(-panelW / 2 + 0.032 + i * 0.009, h * 0.22, faceZ + 0.002);
      g.add(led);
    }
    // LCD touchscreen — a verified faceplate feature (§8.2 V(2nd)), only set
    // for ubiquiti-usw-pro-48 among the 9 curated models; a no-op otherwise.
    if (def.hasLcd) {
      const lcdBezel = box(0.05, h * 0.55, 0.003, mats.panelDark, 'lcd-bezel');
      lcdBezel.position.set(-panelW / 2 + 0.075, 0, faceZ + 0.0015);
      g.add(lcdBezel);
      const lcdScreen = box(0.042, h * 0.4, 0.001, mats.ledOn, 'lcd-screen');
      lcdScreen.position.set(-panelW / 2 + 0.075, 0, faceZ + 0.003);
      g.add(lcdScreen);
      registry.fineDetail.push(lcdBezel, lcdScreen);
    }
    // ports / drive bays / duct fingers
    const ports = portLayout(def, panelW);
    const portRefs: Record<number, THREE.Vector3> = {};
    for (const p of ports) {
      // aspect ratios follow the real connector families
      const geoms: Record<string, { w: number; h: number }> = {
        rj45: { w: Math.min(p.w, 0.0125), h: h * 0.3 },
        sfp28: { w: Math.min(p.w, 0.0145), h: h * 0.2 },
        qsfp28: { w: Math.min(p.w, 0.0165), h: h * 0.23 },
        bay: { w: p.w, h: h * 0.3 },
        lc: { w: Math.min(p.w, 0.0092), h: h * 0.17 },
        pon: { w: Math.min(p.w, 0.0088), h: h * 0.16 },
        mpo: { w: Math.min(p.w, 0.0135), h: h * 0.15 },
        // RJ-11 6P voice jack — narrower/shorter than the 8P8C rj45 row
        // above by the real opening ratio (9.85/11.68 width, 6.60/8.75
        // height; see tools/blender/build_assets.py build_rj11_cage() for
        // the sourced numbers), so it reads as a visibly smaller connector
        // even in the pre-asset-load fallback box.
        fxs: { w: Math.min(p.w, 0.0105), h: h * 0.226 },
      };
      const geo = geoms[p.ptype] ?? { w: p.w, h: h * 0.28 };
      const pw = geo.w, ph = geo.h;
      // NG-PH3D 3b: real SFP/QSFP/RJ11 cage geometry, once loaded, replaces
      // the procedural box+lip with a queued InstancedMesh transform — no
      // per-port mesh at all, so this branch adds nothing to `g` and skips
      // the box-cage fallback below entirely.
      const cageFam = (p.ptype === 'sfp28' || p.ptype === 'qsfp28' || p.ptype === 'fxs') ? CAGE_FAM[p.ptype] : undefined;
      const cageGeo = cageFam ? getBootGeometry(cageFam) : undefined;
      let cage: THREE.Mesh | undefined;
      if (cageFam && cageGeo) {
        // world position: this InstancedMesh is flushed straight into
        // `root`, not `g` — bake in rack.x and the device's own Y (g's own
        // position.y, computed above as `devY`) since there's no parent
        // transform to inherit it from.
        cageInstances[cageFam].push({
          pos: new THREE.Vector3(rack.x + p.x, devY + p.y, faceZ + 0.0005),
          dev: def.id, port: p.i,
        });
      } else if (p.ptype === 'pon' || p.ptype === 'lc') {
        // LC duplex: two bores side by side inside one bezel — queued for
        // InstancedMesh flush (Sesi LOD tuning, see portDetailInstances
        // comment) instead of a mesh per bore/adapter.
        for (const off of [-pw * 0.3, pw * 0.3]) {
          portDetailInstances['lc-bore'].push({
            pos: new THREE.Vector3(rack.x + p.x + off, devY + p.y, faceZ - 0.002),
            quat: LC_BORE_QUAT, scale: new THREE.Vector3(pw * 0.24, 0.007, pw * 0.24),
            dev: def.id, port: p.i,
          });
        }
        portDetailInstances['lc-adapter'].push({
          pos: new THREE.Vector3(rack.x + p.x, devY + p.y, faceZ - 0.0035),
          quat: IDENTITY_QUAT, scale: new THREE.Vector3(pw, ph, 0.005),
          dev: def.id, port: p.i,
        });
      } else if (p.ptype === 'rj45') {
        // RJ45 cage + latch notch + keystone (below) — by far the densest
        // port family (a 48-port switch alone used to cost ~190 draw calls
        // here), so these are the ones that actually move the draw-call
        // budget; queued for InstancedMesh flush instead of one mesh each.
        portDetailInstances['rj45-cage'].push({
          pos: new THREE.Vector3(rack.x + p.x, devY + p.y, faceZ - 0.0025),
          quat: IDENTITY_QUAT, scale: new THREE.Vector3(pw, ph, 0.006),
          dev: def.id, port: p.i,
        });
        portDetailInstances['rj45-notch'].push({
          pos: new THREE.Vector3(rack.x + p.x, devY + p.y + ph * 0.5, faceZ - 0.002),
          quat: IDENTITY_QUAT, scale: new THREE.Vector3(pw * 0.36, ph * 0.3, 0.005),
          dev: def.id, port: p.i,
        });
      } else {
        cage = box(pw, ph, 0.006, mats.port, 'port-' + p.ptype + '-' + p.i);
        cage.position.set(p.x, p.y, faceZ - 0.0025);
        if (p.ptype === 'sfp28' || p.ptype === 'qsfp28') {
          // fallback only — real cage asset not loaded yet. SFP/QSFP: bright
          // EMI cage lip around a wide, shallow slot
          const lip = box(pw * 1.12, ph * 1.3, 0.0022, mats.handle, 'sfp-cage-lip');
          lip.position.set(p.x, p.y, faceZ - 0.0012);
          lip.userData.dev = def.id;
          g.add(lip);
          registry.fineDetail.push(lip);
        }
      }
      if (cage) {
        cage.userData.dev = def.id;
        cage.userData.port = p.i;
        g.add(cage);
        registry.fineDetail.push(cage);
      }
      if (p.ptype === 'rj45') {
        portDetailInstances['keystone'].push({
          pos: new THREE.Vector3(rack.x + p.x, devY + p.y, faceZ - 0.0002),
          quat: IDENTITY_QUAT, scale: new THREE.Vector3(pw * 1.16, ph * 1.22, 0.004),
          dev: def.id, port: p.i,
        });
      }
      if (p.ptype === 'rj45' || p.ptype === 'sfp28' || p.ptype === 'qsfp28') {
        portDetailInstances['port-led'].push({
          pos: new THREE.Vector3(rack.x + p.x - pw * 0.26, devY + p.y + ph * 0.32, faceZ + 0.004),
          quat: IDENTITY_QUAT, scale: new THREE.Vector3(pw * 0.28, 0.0016, 0.002),
          dev: def.id, port: p.i,
        });
      }
      portRefs[p.i] = new THREE.Vector3(p.x, p.y, faceZ + 0.01);
    }
    if (rackMounted && (def.kind === 'switch' || def.kind === 'fw' || def.kind === 'olt')) {
      // bezel lip + louvred intake beside the port field
      const lip = box(panelW - 0.004, 0.003, 0.005, mats.bezel, 'bezel-lip');
      lip.position.set(0, h / 2 - 0.002, faceZ + 0.002);
      g.add(lip);
      const lipB = lip.clone();
      lipB.position.y = -h / 2 + 0.002;
      g.add(lipB);
      for (let i = 0; i < 5; i++) {
        const louvre = box(0.02, 0.0035, 0.003, mats.port, 'intake-louvre');
        louvre.position.set(panelW / 2 - 0.028, -h * 0.3 + i * (h * 0.14), faceZ + 0.001);
        g.add(louvre);
      }
      // console + mgmt ports at the left
      // Real catalog layouts already include their console/mgmt ports.
      // Keep this decoration only for the generic legacy path.
      if (!def.portGroups?.length) {
        const cons = box(0.012, h * 0.3, 0.005, mats.port, 'console-port');
        cons.position.set(-panelW / 2 + 0.05, -h * 0.24, faceZ + 0.001);
        g.add(cons);
      }
    }
    if (def.kind === 'duct') {
      for (let i = 0; i < 9; i++) {
        const finger = box(0.012, h * 0.8, 0.05, mats.frame, 'duct-finger');
        finger.position.set(-panelW / 2 + 0.04 + i * 0.05, 0, faceZ + 0.026);
        g.add(finger);
      }
    }
    // ── rear detail: PSUs, IEC inlets, mgmt ports, exhaust grille ─────────
    const rearZ = rack.d / 2 - 0.09 - depth;
    const rearMat = track(mat('rear-face-' + def.id, 0xffffff, { roughness: 0.55, metalness: 0.3 }));
    setMap(rearMat, true);
    const rearPlate = box(panelW - 0.006, h - 0.0018, 0.003, rearMat, 'rear-plate');
    rearPlate.position.set(0, 0, rearZ - 0.0015);
    rearPlate.userData.dev = def.id;
    rearPlate.visible = !visualChassis;
    g.add(rearPlate);
    if (!visualChassis && rackMounted && (def.kind === 'server' || def.kind === 'switch' || def.kind === 'olt')) {
      const psus = def.h >= 2 ? 2 : def.kind === 'server' ? 2 : 1;
      for (let i = 0; i < psus; i++) {
        const psu = box(0.096, h * (def.h >= 2 ? 0.42 : 0.76), 0.01, mats.bezel, 'psu-module');
        psu.position.set(panelW / 2 - 0.062, def.h >= 2 ? (i ? -h * 0.24 : h * 0.24) : 0, rearZ - 0.005);
        psu.userData.dev = def.id;
        g.add(psu);
        // C14 / C20 inlet: a dark pocket just proud of the PSU face (the cord's plug
        // body is seated inside, so the recess reads from the opening). C20 ~1.4x
        // wider than C14, UNVERIFIED (research 2026-11-08).
        const c20 = def.powerInlet === 'c20';
        const inlet = c20
          ? box(0.0266, 0.019, 0.003, mats.port, 'iec-c20-inlet')
          : box(0.019, 0.014, 0.003, mats.port, 'iec-c14-inlet');
        inlet.position.set(panelW / 2 - 0.062, psu.position.y - h * 0.1, rearZ - 0.0115);
        g.add(inlet);
        const clip = box(0.026, 0.0025, 0.004, mats.handle, 'psu-clip');
        clip.position.set(panelW / 2 - 0.062, psu.position.y + h * 0.22, rearZ - 0.012);
        g.add(clip);
        const psuLed = new THREE.Mesh(track(new THREE.CylinderGeometry(0.0018, 0.0018, 0.003, 10)), mats.ledOn);
        psuLed.rotation.x = Math.PI / 2;
        psuLed.name = 'psu-led';
        psuLed.position.set(panelW / 2 - 0.03, psu.position.y, rearZ - 0.008);
        g.add(psuLed);
        const psuHandle = box(0.03, 0.006, 0.006, mats.handle, 'psu-handle');
        psuHandle.position.set(panelW / 2 - 0.062, psu.position.y - h * 0.28, rearZ - 0.012);
        g.add(psuHandle);
      }
      // rear mgmt/console ports + exhaust grille: 11 identical-material
      // (mats.port), never-picked boxes per device — one merged mesh
      // instead of 11 draw calls (NG-PH3D P4 perf budget).
      const rearVentGeos: THREE.BufferGeometry[] = [];
      for (let i = 0; i < 3; i++) {
        rearVentGeos.push(boxGeo(0.012, h * 0.3, 0.005, -panelW / 2 + 0.045 + i * 0.02, -h * 0.2, rearZ - 0.004));
      }
      for (let i = 0; i < 8; i++) {
        rearVentGeos.push(boxGeo(0.014, h * 0.5, 0.003, -panelW / 2 + 0.13 + i * 0.019, h * 0.06, rearZ - 0.003));
      }
      g.add(mergeParts('rear-vents-merged-' + def.id, mats.port, rearVentGeos));
    }

    // rear fans (they spin)
    if (!visualChassis && rackMounted && (def.kind === 'switch' || def.kind === 'server' || def.kind === 'olt')) {
      const fanCount = def.h >= 2 ? 4 : 2;
      for (let i = 0; i < fanCount; i++) {
        const hub = new THREE.Group();
        hub.name = 'fan-' + def.id + '-' + i;
        hub.position.set(-0.12 + i * 0.08, 0, rack.d / 2 - 0.09 - depth + 0.012);
        const ring = new THREE.Mesh(track(new THREE.TorusGeometry(h * 0.32, 0.0022, 8, 24)), mats.frame);
        ring.name = 'fan-ring';
        hub.add(ring);
        const rotor = new THREE.Group();
        rotor.name = 'fan-rotor';
        // 5 blades, one draw call instead of 5 (NG-PH3D P4) — merged as one
        // static shape; `rotor` (the parent Group) still spins every frame
        // in `tick()`, so the whole fanned shape rotates exactly as before.
        const bladeGeos: THREE.BufferGeometry[] = [];
        for (let b = 0; b < 5; b++) {
          bladeGeos.push(place(new THREE.BoxGeometry(h * 0.5, 0.004, 0.006), 0, 0, 0, 0, 0, (b / 5) * Math.PI * 2));
        }
        rotor.add(mergeParts('fan-blades-merged', mats.fan, bladeGeos));
        hub.add(rotor);
        registry.fans.push(rotor);
        g.add(hub);
      }
    }

    g.position.y = devY;
    registry.devices[def.id] = { def, group: g, rackKey, portRefs, faceZ };
    // Large plants collapse far/off-screen procedural devices into one shared impostor per model (see DeviceInstancer).
    let cost = 0;
    g.traverse((o) => { if ((o as THREE.Mesh).isMesh) cost++; });
    registry.instancer.addProc({
      dev: def.id, group: g, vendor: def.brand, cost, ensure: lazyTextures,
      center: new THREE.Vector3(0, 0, faceZ), dims: new THREE.Vector3(panelW - 0.006, h - 0.0018, 0.004),
      impKey: `proc|${def.kind}|${def.brand}|${def.model}|${JSON.stringify(portGroupsOf(def))}|${def.h}|${def.chassis ?? ''}|${rackMounted}`,
      impMat: () => {
        const m = mat('face-lod-' + def.model, 0xffffff, { roughness: 0.52, metalness: 0.28 });
        m.map = faceTexture(def, false);
        registry.disposables.push(m.map);
        return m;
      },
    });
    return g;
  }

  /* ─── Overhead ladder tray + cable runway between racks ────────────────── */
  function buildTray(minX: number, maxX: number, y: number) {
    const g = new THREE.Group();
    g.name = 'overhead-ladder-tray';
    const len = maxX - minX;
    for (const sz of [-0.14, 0.14]) {
      const side = box(len, 0.05, 0.008, mats.tray, 'tray-rail');
      side.position.set((minX + maxX) / 2, y, sz);
      g.add(side);
    }
    const rungs = Math.max(1, Math.floor(len / 0.16));
    // one merged mesh: a 100-rack row has hundreds of rungs
    const rungGeos: THREE.BufferGeometry[] = [];
    for (let i = 0; i <= rungs; i++) rungGeos.push(boxGeo(0.012, 0.012, 0.3, minX + i * (len / rungs), y - 0.018, 0));
    g.add(mergeParts('tray-rungs-merged', mats.tray, rungGeos));
    // threaded drop rods to the ceiling
    for (const x of [minX + 0.15, (minX + maxX) / 2, maxX - 0.15]) {
      // short enough to stay inside the framed view (plantAdapter FRAME_TOP_PAD_M)
      const rod = new THREE.Mesh(track(new THREE.CylinderGeometry(0.006, 0.006, 0.22, 10)), mats.tray);
      rod.name = 'drop-rod';
      rod.position.set(x, y + 0.11, 0);
      g.add(rod);
    }
    return g;
  }

  /* ─── Cables as real tubes, routed like a datacenter ───────────────────── */
  function worldPort(devId: string, index: number) {
    const d = registry.devices[devId];
    if (!d) return null;
    const local = d.portRefs[index] || d.portRefs[0] || new THREE.Vector3(0, 0, d.faceZ + 0.01);
    const v = local.clone();
    d.group.localToWorld(v);
    return v;
  }

  // 2 x Cat6A radius (3.4 mm) + 5% gap. shortcut: coax (r 4 mm) can touch its neighbour lane; widening the pitch breaks the 51 mm Cat6A bend floor in the channel, so it needs a re-tuned channel first.
  const LANE_PITCH = 0.0072;
  const LANE_WRAP = 4; // the channel holds five lanes; beyond that runs bundle
  const OUT_Z = 0.026; // lead standoff: just proud of the faceplate
  const COMB_Z = 0.03; // channel depth: inside the rack, clear of the posts

  /** Chaikin-style corner cutting: replaces every sharp joint with a fillet, so
   *  a tube through these points reads as bent cable, not folded pipe. */
  function chaikin(pts: THREE.Vector3[], passes: number) {
    let p = pts.map((v) => v.clone());
    for (let k = 0; k < passes; k++) {
      const out = [p[0]!];
      for (let i = 0; i < p.length - 1; i++) {
        const a = p[i]!, b = p[i + 1]!;
        out.push(a.clone().lerp(b, 0.26), a.clone().lerp(b, 0.74));
      }
      out.push(p[p.length - 1]!);
      p = out;
    }
    return p;
  }

  function smoothCurve(pts: THREE.Vector3[], passes = 3) {
    return new THREE.CatmullRomCurve3(chaikin(pts, passes), false, 'catmullrom', 0.5);
  }

  /** NG-PH3D 3a: a TRUE circular fillet of radius R at vertex V (incoming
   *  from A, outgoing to B), lying in the A-V-B plane. Chaikin corner-
   *  cutting on its own can't be trusted for this: it's angle-driven and
   *  converges to a fixed limit shape as passes increase (confirmed
   *  empirically — 8 passes reproduced the same violating radius as 5, to
   *  the tenth of a millimetre), and just lerping extra points toward a
   *  sharp vertex creates uneven spacing that provoked Catmull-Rom
   *  overshoot and made curvature WORSE at neighbouring joints (measured
   *  while chasing this). An exact tangent-circle construction (this
   *  function) is the only way to GUARANTEE the resulting radius instead
   *  of hoping a spline behaves. Returns the polyline with V replaced by
   *  `segs+1` points along the fillet arc; A and B are untouched (the
   *  caller supplies them as the neighbours either side). Clamped to at
   *  most 49% of each adjacent edge so two fillets sharing an edge can
   *  never overlap. */
  function filletCorner(A: THREE.Vector3, V: THREE.Vector3, B: THREE.Vector3, R: number, segs = 32): THREE.Vector3[] {
    const d1 = V.clone().sub(A);
    const d2 = B.clone().sub(V);
    const len1 = d1.length(), len2 = d2.length();
    if (len1 < 1e-6 || len2 < 1e-6 || R <= 0) return [V];
    d1.normalize();
    d2.normalize();
    const cosTurn = THREE.MathUtils.clamp(d1.dot(d2), -1, 1);
    if (cosTurn > 0.999) return [V]; // already ~straight — nothing to fillet
    const halfInterior = (Math.PI - Math.acos(cosTurn)) / 2;
    const tanHalf = Math.tan(halfInterior);
    if (tanHalf < 1e-6) return [V]; // ~180° reversal — no well-defined fillet
    let t = R / tanHalf;
    t = Math.min(t, len1 * 0.49, len2 * 0.49);
    const achievedR = t * tanHalf;
    const sinHalf = Math.sin(halfInterior);
    if (achievedR < 1e-6 || sinHalf < 1e-6) return [V];
    const p0 = V.clone().sub(d1.clone().multiplyScalar(t)); // tangent point on A→V
    const p1 = V.clone().add(d2.clone().multiplyScalar(t)); // tangent point on V→B
    const bisector = d2.clone().sub(d1);
    if (bisector.lengthSq() < 1e-12) return [V];
    bisector.normalize();
    const center = V.clone().add(bisector.multiplyScalar(achievedR / sinHalf));
    const u = p0.clone().sub(center); // |u| === |v| === achievedR by construction
    const v = p1.clone().sub(center);
    const out: THREE.Vector3[] = [];
    for (let i = 0; i <= segs; i++) {
      const s = i / segs;
      const dir = u.clone().multiplyScalar(1 - s).add(v.clone().multiplyScalar(s)).normalize();
      out.push(center.clone().add(dir.multiplyScalar(achievedR)));
    }
    return out;
  }

  /** Fillets every interior vertex of a raw control-point run at radius R,
   *  then Chaikin-smooths only the plain straight-run stretches BETWEEN
   *  fillets — never the arcs themselves. Running Chaikin over an arc's own
   *  points shrinks it: Chaikin corner-cutting treats an arc's short
   *  segments as more corners to cut, eating back into the very radius the
   *  fillet just guaranteed (measured — a uniform 5-pass Chaikin after
   *  filleting pushed cables back under their own minimum). Splitting the
   *  route into alternating plain/arc runs and only Chaikin-ing the plain
   *  ones keeps the fillet's radius exact while still rounding every joint
   *  filletCorner declined (near-straight, no fillet needed). */
  function routeCurve(pts: THREE.Vector3[], R: number, chaikinPasses: number, from = 1, to = pts.length - 2) {
    const runs: THREE.Vector3[][] = [];
    let plain: THREE.Vector3[] = [pts[0]!];
    for (let i = 1; i < pts.length - 1; i++) {
      const arc = i >= from && i <= to ? filletCorner(pts[i - 1]!, pts[i]!, pts[i + 1]!, R) : [pts[i]!];
      if (arc.length === 1) {
        plain.push(arc[0]!); // near-straight — stays part of the plain run
        continue;
      }
      plain.push(arc[0]!); // tangent-in point closes this plain run
      runs.push(plain, arc);
      plain = [arc[arc.length - 1]!]; // tangent-out point opens the next one
    }
    plain.push(pts[pts.length - 1]!);
    runs.push(plain);

    const combined: THREE.Vector3[] = [];
    runs.forEach((run, idx) => {
      const chunk = idx % 2 === 1 ? run : chaikin(run, chaikinPasses);
      for (let i = combined.length ? 1 : 0; i < chunk.length; i++) combined.push(chunk[i]!);
    });
    return new THREE.CatmullRomCurve3(combined, false, 'catmullrom', 0.5);
  }

  /** World-space point where a rack lets cable out, per its datasheet. */
  function exitPoint(rack: RackEntry) {
    const kind = rack.spec.exit;
    // must agree with the aperture cut in buildRack (ex.x / ex.z)
    const chx = rack.x + rack.w / 2 - 0.13;
    if (kind === 'side') return { p: new THREE.Vector3(rack.x + rack.w / 2 + 0.016, rack.h * 0.86, rack.d / 2 - 0.22), kind, d: rack.d };
    if (kind === 'rear') return { p: new THREE.Vector3(chx, rack.h * 0.93, -rack.d / 2 + 0.1), kind, d: rack.d };
    return { p: new THREE.Vector3(chx, rack.h + 0.028, rack.d / 2 - 0.2), kind, d: rack.d };
  }

  /** NG-PH3D 3d: the two EIA rail uprights (buildRack's `railGeos`) sit at
   *  a fixed x per rack half (`MOUNT_W/2`) and each occupies a narrow,
   *  fixed z band (`d/2-0.09` and `-d/2+0.16`) running the rack's full
   *  height — a side-exit rack's cable lane sits close enough to that x
   *  that a z-only nudge meant to buy a filleted corner more shared-edge
   *  length can walk the STRAIGHT SEGMENT to its neighbour through one of
   *  those bands, even when the nudged point itself lands safely outside
   *  it (confirmed empirically: capping only the endpoint still left the
   *  segment from a neighbour on the band's far side clipping it).
   *  `from` is that neighbour's own z (assumed already safe, since it's
   *  never itself nudged) — the target is capped at the near edge of
   *  whichever band sits between the two, so the whole segment stays on
   *  `from`'s side of it. */
  function clampZAwayFromRail(from: number, to: number, d: number): number {
    // rail's own 20mm z-depth/2, plus enough margin for the Catmull-Rom
    // curve through this waypoint to overshoot past it before the next
    // control point pulls it back (measured empirically chasing this
    // invariant's violations — a margin sized to the rail's own physical
    // edge alone left the smoothed curve clipping it anyway).
    const half = 0.01 + 0.02;
    let z = to;
    for (const rz of [d / 2 - 0.09, -d / 2 + 0.16]) {
      const lo = rz - half, hi = rz + half;
      if (from <= lo) z = Math.min(z, lo);
      else if (from >= hi) z = Math.max(z, hi);
    }
    return z;
  }

  /** Short front jumper between two panels in the same rack: a true
   *  two-point catenary hang from port to port (NG-PH3D 3a — patch cords
   *  are the one cable run in this scene that's actually free-hanging, not
   *  dressed into a channel; see catenarySpan's own doc for why the
   *  channel-routed cableCurve below doesn't get the same treatment).
   *
   *  No separate "straight out of the faceplate" lead-out stub: an early
   *  version added one for visual polish, but *any* stub whose direction
   *  doesn't exactly match the catenary's own tangent at that end creates a
   *  corner, and Chaikin/Catmull-Rom cannot be trusted to round an
   *  arbitrary corner back out to a specific minimum radius — verified
   *  empirically while chasing this invariant's violations (see git log for
   *  this file). catenarySpan's curvature is >= its own parameter `a`
   *  everywhere BY CONSTRUCTION (proof in its own doc comment), so feeding
   *  its samples straight into the curve, with nothing else, is what
   *  actually guarantees the invariant instead of hoping smoothing
   *  preserves it. The minor cost: the cable can leave a port at a slight
   *  angle instead of dead perpendicular to the faceplate. */
  function jumperCurve(a: THREE.Vector3, b: THREE.Vector3, minBend: number) {
    const hang = catenarySpan(a, b, minBend, 32);
    return new THREE.CatmullRomCurve3(hang, false, 'catmullrom', 0.5);
  }

  /** Collinear ladder: Chaikin preserves collinear runs exactly, so a straight
   *  descent survives smoothing where a single waypoint gets filleted away.
   *  NG-PH3D 3a: `steps` (still 5 by default) can end up dividing a SHORT
   *  climb into segments too short for routeCurve's fillet to reach a stiff
   *  cable's own minimum — filletCorner clamps its tangent length to 49% of
   *  the shorter adjacent edge, so it needs edge >= R/0.49 to hit the
   *  requested radius R exactly. Passing `minSeg` (from the cable's own
   *  minBendM) caps how many steps a short climb gets divided into, so its
   *  own segments stay long enough for that clamp to actually deliver. */
  const tzOf = (i: number) => ((i % 7) - 3) * 0.0115;
  function descend(pts: THREE.Vector3[], x: number, z: number, yFrom: number, yTo: number, steps = 5, minSeg = 0) {
    if (minSeg > 0) steps = Math.max(1, Math.min(steps, Math.floor(Math.abs(yTo - yFrom) / minSeg)));
    for (let i = 0; i <= steps; i++) {
      pts.push(new THREE.Vector3(x, yFrom + (yTo - yFrom) * (i / steps), z));
    }
  }

  type ExitRef = { p: THREE.Vector3; kind: ExitKind; d: number };

  // lane → 2-D grid: x from lane % WRAP, z from the wrap count, both steps
  // larger than the widest jacket so neighbours cannot interpenetrate.
  // Hoisted out of cableCurve (NG-PH3D 3e) so externalCableCurve below can
  // build the exact same port→lane→exit leg for a cable whose other end
  // isn't in this scene, instead of a second copy of this math.
  const lane = (ch: number, n: number) => ch - 0.004 + ((n % LANE_WRAP) - (LANE_WRAP - 1) / 2) * LANE_PITCH;
  // a run sags in proportion to how far it has to reach — real cable behaviour
  const dropSag = (from: number, to: number) => Math.min(0.012, Math.abs(to - from) * 0.045 + 0.002);
  const combDepth = (tier: number, minBend: number, clearance: number) =>
    Math.max(COMB_Z + tier, clearance > 0 ? clearance + minBend * 6 : 0);
  // NG-PH3D 3a: the port->channel jog's own standoff/depth (OUT_Z/COMB_Z)
  // are physical rack dimensions, too small on their own to give a stiff
  // cable (Cat6A's 51mm) room to turn without violating its own minimum
  // bend radius — floor them at a fraction of minBend for this jog only,
  // not the shared constants (those also size the comb channel itself).
  function legIn(
    p: THREE.Vector3, l: number, tier: number, minBend: number,
    faceplateClearance = 0,
  ) {
    const sag = dropSag(p.x, l);
    const oz = Math.max(OUT_Z, minBend * 0.6) + tier;
    // The published faceplate value is a minimum straight clearance, not a
    // target bend datum. Keep an extra bend-radius of straight cable before
    // the first control turn so the fillet cannot consume that clearance.
    const lead = Math.max(oz * 0.5,
      faceplateClearance > 0 ? faceplateClearance + minBend * 1.5 : 0);
    const cz = combDepth(tier, minBend, faceplateClearance);
    const afterLead = faceplateClearance > 0
      ? Math.max(oz * 1.5, lead + minBend * 2.5) : oz * 1.5;
    return [
      // FS specifies a straight faceplate clearance before the first bend on
      // Q28-PC01/PC05; make it an explicit first collinear control point.
      new THREE.Vector3(p.x, p.y, p.z + lead),
      new THREE.Vector3(p.x + (l - p.x) * 0.2, p.y - sag * 0.4,
        p.z + afterLead),
      new THREE.Vector3(p.x + (l - p.x) * 0.62, p.y - sag, p.z + cz * 0.95),
      new THREE.Vector3(l, p.y - sag * 0.3, p.z + cz),
    ];
  }

  /** Structured run: port → forward → droop → side comb → (tray) → back in. */
  function cableCurve(
    a: THREE.Vector3, b: THREE.Vector3, chanA: number, chanB: number, trayY: number,
    sameRack: boolean, laneA: number, laneB: number, exitA: ExitRef, exitB: ExitRef, runIx = 0,
    minBend = 0.02, faceplateClearance = 0,
  ) {
    // lane → 2-D grid: x from lane % WRAP, z from the wrap count, both steps
    // larger than the widest jacket so neighbours cannot interpenetrate
    const tierA = (laneA % 7) * 0.012; // 7 is coprime with LANE_WRAP
    const tierB = (laneB % 7) * 0.012;
    const combA = combDepth(tierA, minBend, faceplateClearance);
    const combB = combDepth(tierB, minBend, faceplateClearance);
    const la = lane(chanA, laneA);
    const lb = lane(chanB, laneB);
    const pts = [a.clone(), ...legIn(a, la, tierA, minBend, faceplateClearance)];
    const prefixEnd = pts.length; // legIn(a)'s own joints are already fine — never fillet them
    if (sameRack) {
      const mid = (a.y + b.y) / 2;
      pts.push(new THREE.Vector3(chanA, mid, a.z + combA));
      pts.push(new THREE.Vector3(la, b.y - dropSag(b.x, lb) * 0.3, b.z + combB));
    } else {
      const ea = exitA.p, eb = exitB.p;
      // NG-PH3D 3a: floored like legIn's own oz/cz — a fixed 60mm drop is
      // too short a leg for routeCurve's fillet clamp to reach a stiff
      // cable's minimum bend radius (measured while chasing this
      // invariant's last violations).
      const preDrop = Math.max(0.06, minBend * 3);
      // NG-PH3D 3a: the P4 sweep below is two consecutive ~90° turns
      // sharing ONE edge (la → ea.x) — routeCurve's fillet clamps each to
      // 49% of it, so both together can claim at most ~98% of that edge's
      // OWN length no matter how much margin is requested. A short
      // lane-to-aperture gap (this rack's real ~100mm) is the actual
      // limit, not the fillet math — nudge the lane-side x outward for
      // this one sweep (not `la` itself, so the comb-channel merge point
      // used elsewhere is untouched) to give a stiff cable's two turns
      // enough shared edge to both reach their own minimum. top/rear widen
      // the lane-side x for this one sweep (not `la` itself, so the
      // comb-channel merge point used elsewhere is untouched). A side-exit
      // rack's mounting rail sits in that x band instead, and the cutout
      // it must thread through is only ~360mm tall — both a y nudge and an
      // x nudge each walked a sample into one of those (caught by P4's own
      // no-intersection invariant when tried; a y nudge also flips the
      // corner at the lane end into a much sharper reversal whenever
      // climbA is skipped, made worse not better). z is the one axis nudged
      // in this file, this test) — instead of sharing one z (their
      // midpoint) as top/rear's sweep does, pull each end toward the z its
      // OWN other neighbour already sits at: the lane end toward legIn's
      // own z, the exit end toward the exit aperture's own z. That's a
      // strictly gentler turn at both neighbouring joints too (each point
      // moves toward, not away from, its other neighbour) as well as a
      // longer shared edge.
      const laX = exitA.kind === 'side' ? la : la + Math.sign(ea.x - la || 1) * minBend * 1.2;
      const climbA = ea.y - 0.22;
      if (climbA > a.y + 0.03) pts.push(new THREE.Vector3(la, climbA, a.z + combA));
      const zBefore = a.z + combA;
      const preExitZA = (zBefore + ea.z) / 2;
      // NG-PH3D 3d: the two ends split this z-spread unevenly — the lane
      // end (deep inside the rack, nowhere near the cutout regardless of
      // z) can move freely, but the exit end sits right at the aperture,
      // so it's pulled almost all the way to ea.z specifically (not just
      // partway) since that's the exit's own already-verified-safe centre,
      // not merely "some direction away from the midpoint".
      const sideZFracLane = exitA.kind === 'side' ? 0.35 : 0;
      const sideZFracExit = exitA.kind === 'side' ? 0.85 : 0;
      pts.push(new THREE.Vector3(laX, ea.y - preDrop, preExitZA + (zBefore - preExitZA) * sideZFracLane));
      // NG-PH3D P4: sweep x from the lane to the exit point at a fixed z
      // first — going straight from (la, preExitZA) to ea.x/ea.clone() (x and
      // z changing together) could cut through the mounting rail sitting
      // between them for a rear/top-exit rack (same class of bug as the
      // PDU/tray-descent fixes above).
      pts.push(new THREE.Vector3(ea.x, ea.y - preDrop, preExitZA + (ea.z - preExitZA) * sideZFracExit));
      const sx = ((runIx % 5) - 2) * 0.016; // across the 210 mm aperture
      const sz = tzOf(runIx);
      if (exitA.kind === 'top') {
        pts.push(new THREE.Vector3(ea.x + sx, ea.y, ea.z + sz * 0.5));
        pts.push(new THREE.Vector3(ea.x + sx, trayY - 0.015, ea.z * 0.55 + sz));
      } else {
        // NG-PH3D 3a: no separate ea.clone() lead-in — it sat only 20mm from
        // descend's own first point, a segment too short for a stiff
        // cable's fillet clamp to reach its own minimum bend radius, and
        // redundant besides (descend already starts right at the exit).
        descend(pts, ea.x, ea.z + sz, ea.y, trayY - 0.02, 5, minBend * 2.8);
      }
      const tz = ((runIx % 9) - 4) * 0.0115; // spread the crossing across the tray
      pts.push(new THREE.Vector3(ea.x + (eb.x - ea.x) * 0.28, trayY + 0.012, tz * 0.6));
      pts.push(new THREE.Vector3((ea.x + eb.x) / 2, trayY + 0.012, tz));
      pts.push(new THREE.Vector3(eb.x - (eb.x - ea.x) * 0.28, trayY + 0.012, tz * 0.6));
      if (exitB.kind === 'top') {
        pts.push(new THREE.Vector3(eb.x + sx, trayY - 0.015, eb.z * 0.55 + sz));
        pts.push(new THREE.Vector3(eb.x + sx, eb.y, eb.z + sz * 0.5));
      } else {
        // NG-PH3D 3a: symmetric — no separate trailing eb.clone(), same
        // reason as the A-side entry above.
        descend(pts, eb.x, eb.z + sz, trayY - 0.02, eb.y, 5, minBend * 2.8);
      }
      // NG-PH3D P4: this used to jump straight from (eb.x, eb.z) to
      // (lb, avgZ) in one step — a diagonal that, for a rear/top-exit rack,
      // crosses exactly the x-z corner the mounting rail occupies (caught by
      // the no-intersection test). Sweep x to `lb` first at the
      // already-clear exit z, then move z to the average — same
      // one-axis-at-a-time fix as the PDU power-cord path above.
      pts.push(new THREE.Vector3(lb, eb.y - preDrop, eb.z + sz));
      pts.push(new THREE.Vector3(lb, eb.y - preDrop, (b.z + combB + eb.z) / 2));
      const climbB = eb.y - 0.22;
      if (climbB > b.y + 0.03) pts.push(new THREE.Vector3(lb, climbB, b.z + combB));
      // NG-PH3D 3d: this point stands in for legIn(b)'s own last point (the
      // reversed spread below drops the real one via slice(1)) so THIS end
      // of the run has a fillet-able corner symmetric with legIn(a)'s at
      // the top of this function — but unlike that one, it's exposed to
      // routeCurve's fillet (it's inside [prefixEnd, suffixStart]), and its
      // only neighbour on the far side is legIn(b)'s own 62%-of-gap point,
      // never moved. When a port already sits close to the lane in x, that
      // shared edge is too short for a stiff cable's own minimum bend
      // radius no matter how it's filleted (confirmed empirically chasing
      // this invariant's last violations, only reachable through this
      // slice's own side-exit scenario — top/rear's tested devices never
      // land close enough to the lane to trip it, so this floor is scoped
      // to `exitB.kind === 'side'` rather than risking their proven-fine
      // geometry). y looked free the same way the sweep's did, but this
      // point's OTHER neighbour (climbB, or the zmove point when climbB is
      // skipped) shares its exact y-formula-derived z already, and its
      // incoming edge is often a long straight drop — nudging y here
      // either shortens that drop into the same short-shared-edge problem
      // this is meant to fix, or, worse, reverses partway back up into it
      // (confirmed empirically). z moves this point off both neighbours'
      // near-identical z without touching either one's own position — but
      // this lane sits close enough to its own rail's x that the nudge can
      // land inside the rail's own z band, so it's run through the same
      // clamp the P4 fix above needed.
      const legInPt2X = b.x + (lb - b.x) * 0.62;
      const tailGap = Math.abs(lb - legInPt2X);
      const mergeMinTail = minBend * 2.4;
      const mergeExtraZ = exitB.kind === 'side' && tailGap < mergeMinTail
        ? Math.sqrt(mergeMinTail * mergeMinTail - tailGap * tailGap) : 0;
      const mergeZBase = b.z + combB;
      // the actual preceding point's own z — climbB's when it was pushed
      // (same formula as mergeZBase), otherwise the zmove point just
      // above, which can already sit clear on the OTHER side of a band
      // this shift would otherwise be needlessly clamped against.
      const mergePrevZ = climbB > b.y + 0.03 ? mergeZBase : (b.z + combB + eb.z) / 2;
      const mergeZ = clampZAwayFromRail(mergePrevZ, mergeZBase - mergeExtraZ, exitB.d);
      pts.push(new THREE.Vector3(lb, b.y - dropSag(b.x, lb) * 0.3, mergeZ));
    }
    const suffixStart = pts.length - 1; // index of the last "middle" point, before legIn(b)'s own joints
    pts.push(...legIn(b, lb, tierB, minBend, faceplateClearance).reverse().slice(1));
    pts.push(b.clone());
    // NG-PH3D 3a: 5 Chaikin passes for the whole route (unchanged from the
    // original tuning — legIn's own S-curve and the sameRack "full-height"
    // path are already comfortably within every verified minBendM this
    // way). The cross-rack "middle" section (tray-crossing + exit-aperture
    // jog) is a different story: it has NO term that scales with the
    // media's own stiffness, so a wide-enough cable eventually exceeds
    // whatever fixed radius that fixed-angle geometry happens to produce —
    // more Chaikin passes don't help there either (confirmed empirically:
    // 8 passes reproduced the same violating radius as 5, to the tenth of
    // a millimetre — Chaikin's corner-cutting converges to an angle-fixed
    // limit shape). routeCurve's true circular fillet (guaranteed radius
    // by construction, see its own + filletCorner's doc) is scoped to only
    // that middle span — legIn's own already-fine joints at both ends are
    // explicitly excluded so this doesn't disturb geometry that was never
    // the problem.
    // A DAC profile with a documented faceplate clearance needs its complete
    // span filleted, not only the tray middle. Catmull-Rom interpolation of
    // sampled arcs draws inside the control polygon, so use a conservative
    // 2.5x construction radius; the measured curve is asserted against the
    // actual profile radius in rack3d.bendradius.test.ts.
    if (faceplateClearance > 0) return routeCurve(pts, minBend * 3.2, 5, 1, pts.length - 2);
    if (!sameRack) return routeCurve(pts, minBend * 1.45, 5, prefixEnd, suffixStart);
    return smoothCurve(pts, 5);
  }

  /** NG-PH3D 3e: same run as `cableCurve`'s cross-rack A-side (port → lane →
   *  climb → exit aperture → down into the tray) for a link whose OTHER end
   *  isn't in this scene — a different site, or a wireless radio on a tower
   *  with no rack of its own. Surya: cables like this still have to "tetap
   *  melewati cable tray di atas dan harus natural serta rapih ... boleh
   *  terlihat terpotong ... tapi harus tetap rapih" — so it doesn't stop at
   *  the exit aperture, it continues a short way along the tray (toward
   *  its own rack's centre, so it ends inside the tray) and stops there, where
   *  `addCable`'s stub cap reads as "this run continues past the tray edge"
   *  instead of a cable dangling in mid-air. */
  function externalCableCurve(
    a: THREE.Vector3, chanA: number, trayY: number, laneA: number, exitA: ExitRef, rackA: RackEntry, runIx = 0,
    minBend = 0.02, faceplateClearance = 0,
  ) {
    const tierA = (laneA % 7) * 0.012;
    const la = lane(chanA, laneA);
    const pts = [a.clone(), ...legIn(a, la, tierA, minBend, faceplateClearance)];
    // NG-PH3D 3e/D2: legIn's own last leg (its 62%-of-span point -> la) is a
    // fixed-mm z hop (oz/cz — see legIn's own comment — never scaled by
    // span) that a SHORT span (a device port close to its own rack's lane,
    // e.g. a side-exit rack's channel sitting near the rail) leaves
    // disproportionately tight: measured 45.8mm on a repro, under cat6a's
    // own 51mm minimum, entirely inside legIn's exempted "never fillet"
    // stretch. Pulling this point's own x earlier (40% of span instead of
    // 62%) trades length from the segment before it (never the tightest
    // one measured) to the one after — the one actually failing — without
    // touching legIn() itself or any of its other callers.
    pts[3] = pts[3]!.clone();
    pts[3].x = a.x + (la - a.x) * 0.4;
    const prefixEnd = pts.length - 1; // let routeCurve fillet the la corner too — see comment below
    const ea = exitA.p;
    const preDrop = Math.max(0.06, minBend * 3);
    const laX = exitA.kind === 'side' ? la : la + Math.sign(ea.x - la || 1) * minBend * 1.2;
    const climbA = ea.y - 0.22;
    if (climbA > a.y + 0.03) pts.push(new THREE.Vector3(la, climbA, a.z + COMB_Z + tierA));
    const zBefore = a.z + COMB_Z + tierA;
    const preExitZA = (zBefore + ea.z) / 2;
    const sideZFracLane = 0.35;
    const sideZFracExit = 0.85;
    // NG-PH3D 3e/D2: a top/rear exit's aperture sits directly above whatever
    // device occupies the rack's topmost U slots (confirmed via repro: the
    // exit x/z the sweep below lands on falls squarely inside a full-width
    // device's own footprint, e.g. a switch at U41 right under an apc's top
    // exit) — this preDrop dip is still below ea.y, so pulling z toward the
    // aperture here cuts straight through that device's chassis. `side`'s
    // exit sits well below the rack ceiling and has its own tested
    // rail-clearance fractions (NG-PH3D 3d, graduated pull below); top/rear
    // hold z at legIn's own comb z (already clear of every device's front
    // face, same margin legIn itself relies on) through this whole dip and
    // only pull toward ea.z once y has climbed past ea.y in the branch
    // below, where no device ever reaches (ea.y sits above the rack's own
    // usable U range by construction).
    const z4 = exitA.kind === 'side' ? preExitZA + (zBefore - preExitZA) * sideZFracLane : zBefore;
    const z5 = exitA.kind === 'side' ? preExitZA + (ea.z - preExitZA) * sideZFracExit : zBefore;
    // top/rear: laX's small offset from `la` only ever existed to buy the
    // side-exit fillet a longer shared edge (comment above) — with z held
    // flat through this dip, the laX->ea.x leg is short on every axis and
    // clamps its own corner instead. One point straight to ea.x removes
    // that corner rather than widening it.
    if (exitA.kind === 'side') pts.push(new THREE.Vector3(laX, ea.y - preDrop, z4));
    pts.push(new THREE.Vector3(ea.x, ea.y - preDrop, z5));
    const sx = ((runIx % 5) - 2) * 0.016;
    const sz = tzOf(runIx);
    if (exitA.kind === 'top') {
      pts.push(new THREE.Vector3(ea.x + sx, ea.y, ea.z + sz * 0.5));
      pts.push(new THREE.Vector3(ea.x + sx, trayY - 0.015, ea.z * 0.55 + sz));
    } else {
      descend(pts, ea.x, ea.z + sz, ea.y, trayY - 0.02, 5, minBend * 2.8);
    }
    // continue a short way into the tray, toward the nearer end of the row
    // (the row is centred on x=0 — see buildScene's rowOffset), then stop.
    // NG-PH3D 3e: the elbow this makes (vertical tray-entry -> horizontal
    // tray run) is exactly the two-turns-one-shared-edge problem cableCurve's
    // own comment already names for the lane->aperture sweep — routeCurve's
    // fillet clamps each turn to 49% of its adjacent edge, so `half` (below)
    // has to clear minBend*1.45/0.49 on its own for a stiff cable (cat6a,
    // 51mm) to hit its own minimum radius here; the first new edge is kept
    // purely horizontal (off the actual landing point, not a fixed height)
    // so its full length counts, not just its x-component.
    // Turn along the tray toward the rack's own centre and stop inside the tray (RC4 s6: the old outward stub overshot
    // the tray end and hung in mid-air). The run already sits above the roof here, so no rack part is in the way.
    const land = pts[pts.length - 1]!;
    const dir = land.x > rackA.x ? -1 : 1;
    const half = minBend * 3.3; // fillet-clamp floor: minBend*1.45/0.49
    const tz = ((runIx % 9) - 4) * 0.0115 * 0.6; // same spread as cross-rack runs, on the tray centreline
    pts.push(new THREE.Vector3(land.x + dir * half, trayY + 0.012, (land.z + tz) / 2));
    pts.push(new THREE.Vector3(land.x + dir * half * 2, trayY + 0.012, tz));
    return routeCurve(pts, minBend * 1.45, 5, prefixEnd);
  }

  function portTypeAt(deviceId: string, index: number): PortType | undefined {
    const def = registry.devices[deviceId]?.def;
    if (!def) return undefined;
    let offset = 0;
    for (const group of portGroupsOf(def)) {
      if (index < offset + group.count) return group.type;
      offset += group.count;
    }
    return def.ptype;
  }

  function connectorVariantColor(brand: string | undefined, base: THREE.Color): THREE.Color {
    const vendor = brand?.toLowerCase() ?? '';
    // One MSA mesh, visible material variants: no per-vendor geometry copy.
    if (vendor.includes('cisco')) return new THREE.Color(0x2f7fb8);
    if (vendor === 'fs' || vendor.includes('fs.com')) return new THREE.Color(0x35a99c);
    if (vendor.includes('coherent')) return new THREE.Color(0xb66b35);
    return base.clone();
  }

  /** `stubEnd`: the b-end (t=0.996) has no real device to plug into (NG-PH3D
   *  3e external cable) — cap it with a dark bushing instead of a connector
   *  boot, so it reads as "passes into a fitting and continues", not a plug
   *  floating in the tray. */
  function addCable(
    curve: THREE.Curve<THREE.Vector3>, mediaKey: string, meta: CableMeta,
    stubEnd = false, endpointTypes?: [PortType | undefined, PortType | undefined],
    endpoints?: [LinkEndpointOptic | undefined, LinkEndpointOptic | undefined],
    selectedProfile?: CableProfile,
  ) {
    const profile = selectedProfile ?? resolveCableProfile(mediaKey, endpointTypes, curve.getLength());
    const geo = track(new THREE.TubeGeometry(curve as THREE.Curve<THREE.Vector3> & { getPointAt: (t: number) => THREE.Vector3 }, 140, profile.radiusM, 8, false));
    const pair = mats.media[mediaKey]!;
    const mesh = new THREE.Mesh(geo, pair.jk);
    mesh.userData.litMaterial = pair.jk;
    mesh.userData.dimMaterial = pair.jkDim;
    mesh.name = 'cable-' + mediaKey + '-' + meta.name;
    mesh.userData.link = meta;
    root.add(mesh);
    const routedLength = curve.getLength();
    const stockLengthM = meta.stockLengthM;
    const excessLengthM = Math.max(0, (stockLengthM ?? routedLength) - routedLength);
    const serviceLoops: THREE.Mesh[] = [];
    const parts: THREE.Mesh[] = [];
    // A real pre-terminated patch lead is not cut to the calculated route.
    // Dress meaningful slack into one-to-three horizontal service loops on
    // the ladder tray. The loop radius is never smaller than the cable's own
    // minimum bend radius. Profiles with a published coil diameter may use up
    // to a 220 mm diameter; other profiles retain the conservative 120 mm cap.
    // Both stay between the tray's 280 mm side rails. The routed curve remains
    // unchanged, so packet animation and the already-proven rack/door
    // intersection invariants do not regress; the loop is the installed slack
    // that sits on the tray.
    const loopSpec = resolveServiceLoop(profile, excessLengthM);
    if (stockLengthM && loopSpec) {
      let bestT = 0;
      let bestDelta = Infinity;
      for (let i = 1; i < 80; i++) {
        const t = i / 80;
        const p = curve.getPointAt(t);
        const delta = Math.abs(p.y - (trayY - .018));
        if (delta < bestDelta) { bestDelta = delta; bestT = t; }
      }
      if (bestDelta < .075) {
        const anchor = curve.getPointAt(bestT);
        const tangent = curve.getTangentAt(bestT).normalize();
        const along = tangent.x < 0 ? -1 : 1;
        const towardCentre = anchor.z > 0 ? -1 : 1;
        const radius = loopSpec.radiusM;
        const circumference = 2 * Math.PI * radius;
        const count = Math.min(3, Math.max(1, Math.floor(excessLengthM / circumference)));
        for (let turn = 0; turn < count; turn++) {
          const rr = Math.min(loopSpec.maxRadiusM, radius + turn * (profile.radiusM * 2.4 + .002));
          const start = -towardCentre * Math.PI / 2;
          const spin = along * towardCentre;
          const centreZ = anchor.z + towardCentre * rr;
          const points: THREE.Vector3[] = [];
          const segments = 64;
          for (let i = 0; i <= segments; i++) {
            const theta = start + spin * Math.PI * 2 * i / segments;
            points.push(new THREE.Vector3(
              anchor.x + rr * Math.cos(theta),
              anchor.y + .008 + turn * profile.radiusM * 2.2,
              centreZ + rr * Math.sin(theta),
            ));
          }
          const loopCurve = new THREE.CatmullRomCurve3(points, false, 'centripetal', .5);
          const loopGeo = track(new THREE.TubeGeometry(loopCurve, 96, profile.radiusM, 8, false));
          const loop = new THREE.Mesh(loopGeo, pair.jk);
          loop.name = `service-loop-${mediaKey}-${meta.name}-${turn + 1}`;
          loop.userData.link = meta;
          loop.userData.litMaterial = pair.jk;
          loop.userData.dimMaterial = pair.jkDim;
          root.add(loop);
          serviceLoops.push(loop);
        }
      }
    }
    if (stubEnd) {
      const tan = curve.getTangentAt(1).normalize();
      const q = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), tan);
      const cap = new THREE.Mesh(track(new THREE.CylinderGeometry(profile.radiusM * 1.9, profile.radiusM * 1.5, 0.026, 10)), mats.plugShell);
      cap.name = 'cable-stub-cap-' + meta.name;
      cap.quaternion.copy(q);
      cap.position.copy(curve.getPointAt(1)).addScaledVector(tan, -0.01);
      root.add(cap);
      parts.push(cap);
    }
    // Connector family is resolved per endpoint, not just per cable media:
    // the same optical run can terminate at an LC panel on one side and an
    // SFP-family transceiver on the other; DAC picks SFP or QSFP by port.
    for (const [endIndex, t] of [[0, 0.004], [1, 0.996]] as const) {
      if (stubEnd && t > 0.5) continue; // capped above, no connector boot at the open end
      const tan = curve.getTangentAt(t).normalize();
      const inwardAxis = t < 0.5 ? tan.clone().negate() : tan.clone();
      const q = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), inwardAxis);
      const endSign = t < 0.5 ? 1 : -1;
      // seat the body just off the panel so it is not buried in the faceplate
      const f = Math.min(0.4, 0.01 / Math.max(0.05, curve.getLength()));
      const seat = curve.getPointAt(t < 0.5 ? f : 1 - f);
      const cm = mats.plugShell; // dark housing, not the jacket colour
      const add = (m: THREE.Mesh, along: number, up = 0) => {
        m.quaternion.copy(q);
        m.position.copy(seat).addScaledVector(tan, along * endSign);
        if (up) m.position.y += up;
        root.add(m);
        parts.push(m);
        return m;
      };
      // NG-PH3D 3a: rj45/lc are the two connector families with a Blender-
      // authored, dimension-verified asset (tools/blender/build_assets.py —
      // §2.a RJ45/LC, docs/design/24-DEVICE-PHYSICAL-SPEC.md). When that
      // geometry has been loaded (loadBootAssets(), a host-component
      // concern — buildScene() itself stays synchronous/network-free) an
      // instance transform is queued instead of building the old procedural
      // body+boot meshes, so every cable end of that family becomes one
      // InstancedMesh draw call instead of N per-cable meshes. Falls back to
      // the original procedural shapes (unchanged below) whenever the asset
      // isn't cached yet — first paint, or any test that never loads it.
      const fam = connectorFamilyForEndpoint(mediaKey, endpointTypes?.[endIndex], endpoints?.[endIndex]);
      const bootGeo = fam ? getBootGeometry(fam) : undefined;
      if (fam && bootGeo) {
        const tip = curve.getPointAt(t < 0.5 ? 0 : 1);
        bootInstances[fam].push({
          pos: tip, quat: q.clone(),
          color: connectorVariantColor(endpoints?.[endIndex]?.vendor, pair.bt.color),
        });
        if (fam.startsWith('qsfp-')) {
          bootInstances['qsfp-pull-loop'].push({
            pos: tip, quat: q.clone(),
            color: connectorVariantColor(endpoints?.[endIndex]?.vendor, pair.bt.color),
          });
        }
        if (mediaKey === 'dac' || mediaKey === 'aoc') {
          const front = profile.connectorFrontM ?? (fam === 'qsfp-dac' ? 0.0135 : 0.010);
          bootInstances['strain-relief'].push({
            pos: tip.clone().addScaledVector(inwardAxis, -front), quat: q.clone(),
            color: pair.bt.color.clone(),
            scale: new THREE.Vector3(
              profile.radiusM,
              fam === 'qsfp-dac' ? 0.018 : 0.014,
              profile.radiusM,
            ),
          });
        }
        continue;
      }
      const fallbackFam = fam ?? (['pwrA', 'pwrB'].includes(mediaKey) ? 'iec' : 'lc');
      if (fallbackFam === 'rj45') {
        add(box(0.0117, 0.024, 0.0085, cm, 'rj45-plug'), 0);
        const tab = box(0.0068, 0.012, 0.0042, mats.plugClip, 'rj45-latch-tab');
        tab.rotation.x = -0.32;
        add(tab, -0.012, 0.008);
      } else if (fallbackFam === 'sfp-lc' || fallbackFam === 'sfp-dac' || fallbackFam === 'sfp-rj45') {
        add(box(0.0138, 0.04, 0.0092, cm, 'sfp-module'), 0);
        add(box(0.0125, 0.0135, 0.0022, mats.handle, 'sfp-bail-latch'), 0.019);
      } else if (fallbackFam === 'qsfp-dac' || fallbackFam === 'qsfp-lc' || fallbackFam === 'qsfp-mpo') {
        add(box(0.0184, 0.06, 0.0135, cm, 'qsfp-module'), 0);
        add(box(0.017, 0.014, 0.0022, mats.handle, 'qsfp-pull-tab'), 0.027);
      } else if (fallbackFam === 'mpo') {
        // Inferred generic MPO cue: deliberately not dimension-verified until
        // a primary standalone-plug drawing enters the asset matrix.
        add(box(0.012, 0.024, 0.008, cm, 'mpo-connector-generic'), 0);
        add(box(0.010, 0.006, 0.002, mats.handle, 'mpo-key'), -0.012, 0.005);
      } else if (fallbackFam === 'iec') {
        add(box(0.0148, 0.032, 0.0148, cm, 'iec-connector'), 0);
        add(box(0.0168, 0.0062, 0.0168, mats.plugClip, 'iec-grip-rib'), -0.009);
      } else {
        // LC duplex: two ferrule bodies under one uniboot clip
        for (const off of [-0.0033, 0.0033]) {
          const leg = box(0.0054, 0.024, 0.0054, mats.plugClip, 'lc-connector');
          add(leg, 0).position.x += off;
        }
        add(box(0.0128, 0.0075, 0.0062, mats.handle, 'lc-uniboot-clip'), -0.014);
      }
      const boot = new THREE.Mesh(
        track(new THREE.CylinderGeometry(profile.radiusM * 2.3, profile.radiusM * 1.05, 0.024, 10)), pair.bt);
      boot.name = 'strain-relief';
      add(boot, -0.026);
    }
    const length = routedLength;
    registry.cables.push({
      mesh, parts, serviceLoops, curve, mediaKey, meta, length,
      profileKey: profile.key, radiusM: profile.radiusM,
      minBendM: profile.minBendM,
      minCoilDiameterM: profile.minCoilDiameterM,
      serviceLoopAllowed: profile.serviceLoopAllowed !== false,
      faceplateClearanceM: profile.faceplateClearanceM,
      stockLengthM,
      excessLengthM,
    });
    if (meta.live) {
      const dotMat = track(mat('packet-' + meta.name, 0xeaf7f0, { emissive: 0xeaf7f0, emissiveIntensity: 1.1, roughness: 0.3 }));
      const dot = new THREE.Mesh(track(new THREE.SphereGeometry(profile.radiusM * 1.15, 8, 8)), dotMat);
      dot.name = 'packet';
      root.add(dot);
      registry.packets.push({ dot, curve, t: Math.random(), speed: 0.16 + Math.random() * 0.1 });
    }
    return length;
  }

  function makeLabel(text: string, pos: THREE.Vector3) {
    const cvs = document.createElement('canvas');
    cvs.width = 512;
    cvs.height = 96;
    const ctx = cvs.getContext('2d')!;
    ctx.fillStyle = 'rgba(15,15,14,0.86)';
    ctx.beginPath();
    ctx.roundRect(2, 20, 508, 56, 12);
    ctx.fill();
    ctx.fillStyle = '#FAF9F5';
    ctx.font = '600 38px ui-monospace, monospace';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, 18, 49);
    const tex = track(new THREE.CanvasTexture(cvs));
    tex.colorSpace = THREE.SRGBColorSpace;
    const spriteMat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false });
    registry.disposables.push(spriteMat);
    const sprite = new THREE.Sprite(spriteMat);
    sprite.name = 'cable-label';
    sprite.scale.set(0.86, 0.161, 1);
    sprite.position.copy(pos);
    sprite.visible = false;
    root.add(sprite);
    sprite.userData.devs = null;
    registry.labels.push(sprite);
    return sprite;
  }

  /* ─── Assembly ─────────────────────────────────────────────────────────── */
  // NG-PH3D P41: N real bays laid left-to-right (was a fixed A/B pair) —
  // each bay's centre-x is a running cursor over the row's real widths, then
  // the whole row is re-centred on x=0 so a 2-bay call produces the exact
  // same xA/xB the old fixed formula did (verified: for equal widths this
  // reduces to -(w+gap)/2 / (w+gap)/2).
  const bays = opts.racks;
  const specs = bays.map((b) => deriveSpec(b.enclosure, b.ruHeight));
  const gap = 0.1;
  let cursor = 0;
  const rawX = specs.map((s) => {
    const x = cursor + s.w / 2000;
    cursor += s.w / 1000 + gap;
    return x;
  });
  const rowWidth = cursor - gap;
  const rowOffset = rowWidth / 2;
  const xOf = new Map<string, number>();
  bays.forEach((b, i) => {
    const x = rawX[i]! - rowOffset;
    xOf.set(b.key, x);
    root.add(buildRack(b.key, b.enclosure, x, b.ruHeight, b.devices));
  });
  for (const b of bays) {
    for (const def of b.devices) registry.racks[b.key]!.group.add(buildDevice(def, b.key));
  }

  root.updateMatrixWorld(true); // port anchors are read in world space below

  const trayY = Math.max(...specs.map((s) => s.h)) / 1000 + 0.11;
  const firstX = xOf.get(bays[0]!.key)!;
  const lastSpec = specs[specs.length - 1]!;
  const lastX = xOf.get(bays[bays.length - 1]!.key)!;
  // Same 0.1m overhang past the row on both ends (mirrors the left edge
  // below) — used to derive from the decorative CPI cabinet's position, but
  // that prop never belonged in the scene (Slice G bug 1: it drew a second,
  // user-never-added rack next to whatever the user actually built).
  root.add(buildTray(firstX - specs[0]!.w / 2000 - 0.1, lastX + lastSpec.w / 2000 + 0.1, trayY));

  // vertical manager channel per bay: between the 19" rail and the side panel
  const chanOf = new Map<string, number>();
  bays.forEach((b, i) => chanOf.set(b.key, xOf.get(b.key)! + specs[i]!.w / 2000 - 0.037));

  // Sort every run by the height of its endpoints first: the comb then reads as
  // a parallel fan (reference photos) instead of a cat's cradle of crossings.
  const rackOf = (id: string) => registry.devices[id]?.rackKey;
  const laneOrder = new Map<string, number>();
  for (const b of bays) {
    const key = b.key;
    const ys = opts.links
      .map((l, i) => ({
        i,
        y: Math.max(
          registry.devices[l.a[0]] && rackOf(l.a[0]) === key ? worldPort(l.a[0]!, l.a[1]!)!.y : -9,
          registry.devices[l.b[0]] && rackOf(l.b[0]) === key ? worldPort(l.b[0]!, l.b[1]!)!.y : -9,
        ),
      }))
      .filter((o) => o.y > -9)
      .sort((p, q) => q.y - p.y);
    ys.forEach((o, n) => laneOrder.set(key + ':' + o.i, n));
  }
  const laneCount: Record<string, number> = {};
  for (const b of bays) laneCount[b.key] = 0;
  const nextLane = (key: string) => {
    const n = laneCount[key] ?? 0;
    laneCount[key] = n + 1;
    return n;
  };
  let crossIx = 0;
  for (const [i, l] of opts.links.entries()) {
    const aPresent = !!registry.devices[l.a[0]];
    const bPresent = !!registry.devices[l.b[0]];
    if (!aPresent && !bPresent) continue; // neither endpoint renders in this scene
    if (!aPresent || !bPresent) {
      // NG-PH3D 3e: exactly one endpoint is in this scene — plantAdapter.ts
      // now keeps a link like this (different site, or a wireless radio on
      // a tower with no rack of its own) instead of dropping it. Route the
      // real half up into the tray like any cross-rack run and stop there.
      const end = aPresent ? l.a : l.b;
      const p = worldPort(end[0], end[1]);
      if (!p) continue;
      const endpointType = portTypeAt(end[0], end[1]);
      const endpointIndex = aPresent ? 0 : 1;
      const endpoint = l.endpoints?.[endpointIndex];
      const selection: CableProfileSelection = {
        endpoints: [endpoint], endpointTypes: [endpointType], cable: l.cable,
      };
      let cableProfile = resolveCableProfile(l.m, selection, l.cable?.stockLengthM ?? 1);
      const key = rackOf(end[0])!;
      const ln = laneOrder.get(key + ':' + i) ?? nextLane(key);
      const routeIndex = crossIx++;
      const route = (profile: CableProfile) => externalCableCurve(
        p, chanOf.get(key)!, trayY - 0.03, ln,
        exitPoint(registry.racks[key]!), registry.racks[key]!, routeIndex,
        profile.minBendM ?? 0.02, profile.faceplateClearanceM ?? 0,
      );
      let curve = route(cableProfile);
      const routedProfile = resolveCableProfile(l.m, selection, curve.getLength());
      if (routedProfile.key !== cableProfile.key) {
        cableProfile = routedProfile;
        curve = route(cableProfile);
      }
      const len = addCable(curve, l.m, {
        name: end[0] + ':' + end[1] + ' → luar scene',
        devs: [end[0]], live: l.live, media: l.m,
        stockLengthM: l.cable?.stockLengthM,
      }, true, [endpointType, undefined],
      [endpoint, undefined], cableProfile);
      const sprite = makeLabel(
        MEDIA[l.m]!.label.split(', ')[0] + '  ' + (l.cable?.stockLengthM ?? stockLength(len)) + ' m',
        curve.getPointAt(0.5).clone().add(new THREE.Vector3(0, 0.06, 0)),
      );
      sprite.userData.devs = [end[0]];
      sprite.userData.keyRun = true; // external runs are always worth naming
      continue;
    }
    const a = worldPort(l.a[0], l.a[1]);
    const b = worldPort(l.b[0], l.b[1]);
    if (!a || !b) continue;
    const ka = rackOf(l.a[0])!, kb = rackOf(l.b[0])!;
    const same = ka === kb;
    const cA = chanOf.get(ka)!;
    const cB = chanOf.get(kb)!;
    const endpointTypes: [PortType | undefined, PortType | undefined] = [
      portTypeAt(l.a[0], l.a[1]), portTypeAt(l.b[0], l.b[1]),
    ];
    const selection: CableProfileSelection = {
      endpoints: l.endpoints, endpointTypes, cable: l.cable,
    };
    let cableProfile = resolveCableProfile(l.m, selection, l.cable?.stockLengthM ?? 1);
    const kindOf = (id: string) => registry.devices[id]!.def.kind;
    const nearBy = Math.abs(a.y - b.y) <= U * 3.2;
    const panelHop = same && nearBy
      && (['patch', 'odf'].includes(kindOf(l.a[0])) || ['patch', 'odf'].includes(kindOf(l.b[0])));
    const lnA = laneOrder.get(ka + ':' + i) ?? nextLane(ka);
    const lnB = same ? lnA : (laneOrder.get(kb + ':' + i) ?? nextLane(kb));
    const routeIndex = same ? 0 : crossIx++;
    const route = (profile: CableProfile): THREE.Curve<THREE.Vector3> => panelHop
      ? jumperCurve(a, b, profile.minBendM ?? 0.02)
      : cableCurve(a, b, cA, cB, trayY - 0.03, same, lnA, lnB,
        exitPoint(registry.racks[ka]!), exitPoint(registry.racks[kb]!), routeIndex,
        profile.minBendM ?? 0.02, profile.faceplateClearanceM ?? 0);
    let curve = route(cableProfile);
    const routedProfile = resolveCableProfile(l.m, selection, curve.getLength());
    if (routedProfile.key !== cableProfile.key) {
      cableProfile = routedProfile;
      curve = route(cableProfile);
    }
    const len = addCable(curve, l.m, {
      name: l.a[0] + ':' + l.a[1] + '→' + l.b[0] + ':' + l.b[1],
      devs: [l.a[0], l.b[0]], live: l.live, media: l.m,
      stockLengthM: l.cable?.stockLengthM,
    }, false, endpointTypes,
    l.endpoints, cableProfile);
    const sprite = makeLabel(
      MEDIA[l.m]!.label.split(', ')[0] + '  ' + (l.cable?.stockLengthM ?? stockLength(len)) + ' m',
      curve.getPointAt(0.5).clone().add(new THREE.Vector3(0, 0.06, 0)),
    );
    sprite.userData.devs = [l.a[0], l.b[0]];
    sprite.userData.keyRun = !same; // cross-rack runs are the ones worth naming
  }

  // Power cords: one per PSU inlet (servers and 2U+ devices: PSU1 -> feed A,
  // PSU2 -> feed B; other devices one inlet, feeds alternating). All cords of
  // one rack+feed are merged into ONE mesh; plugs are one InstancedMesh.
  const POWER_STOCK_M = [0.6, 1, 1.5, 2, 3]; // common stock lengths (research §3)
  const plugs: { pos: THREE.Vector3; quat: THREE.Quaternion; color: THREE.Color; c19: boolean }[] = [];
  const C19_R = 0.005, C19_BEND = 0.05; // SJT 12/3 ~10 mm OD, 5xOD (UNVERIFIED OD)
  for (const b of bays) {
    const rack = registry.racks[b.key]!;
    const groups = new Map<string, { feed: string; geoms: THREE.BufferGeometry[]; cords: Omit<CableEntry, 'mesh'>[] }>();
    b.devices.filter((d) => d.kind === 'server' || d.kind === 'switch').forEach((def, i) => {
      const d = registry.devices[def.id];
      if (!d) return;
      const heuristicDepth = def.kind === 'server' ? Math.min(0.72, rack.d - 0.18) : 0.42;
      const depth = def.bodyDepthM != null ? Math.min(def.bodyDepthM, Math.max(0.05, rack.d - 0.18)) : heuristicDepth;
      const rearZ = rack.d / 2 - 0.09 - depth;
      const y = d.group.position.y;
      const laneOff = rack.w / 2 - 0.05 - 0.042; // clear of the 52 mm PDU body
      const sweepZ = -rack.d / 2 + 0.04; // behind every rail/channel hazard (NG-PH3D P4)
      const endZ = -rack.d / 2 + 0.075 + 0.008; // PDU outlet strip face
      const psus = def.kind === 'server' || def.h >= 2 ? 2 : 1;
      const dx = Math.min(0.12, (def.bodyWidthM ?? CHASSIS_BODY_W) * 0.27);
      for (let j = 0; j < psus; j++) {
        const feed = (psus === 2 ? j : i) % 2 === 0 ? 'pwrA' : 'pwrB';
        const inletX = psus === 2 ? rack.x + (j === 0 ? dx : -dx) : rack.x - dx;
        // feed A runs down the +x rear channel to PDU A, feed B down -x to PDU B
        const laneX = rack.x + (feed === 'pwrA' ? laneOff : -laneOff);
        const c19 = def.powerInlet === 'c20';
        const minBend = c19 ? C19_BEND : MEDIA[feed]!.minBendM!;
        const curve = powerCordCurve(new THREE.Vector3(inletX, y, rearZ), laneX, sweepZ, endZ, minBend);
        const r = c19 ? C19_R : MEDIA[feed]!.r;
        const len = curve.getLength();
        const geo = new THREE.TubeGeometry(curve, Math.min(160, Math.max(24, Math.ceil(len / 0.012))), r, 8, false);
        const stock = POWER_STOCK_M.find((m) => m >= len) ?? Math.ceil(len);
        const g = groups.get(b.key + feed) ?? { feed, geoms: [], cords: [] };
        groups.set(b.key + feed, g);
        g.geoms.push(geo);
        g.cords.push({
          parts: [], serviceLoops: [], curve, mediaKey: feed, length: len, profileKey: feed, radiusM: r,
          minBendM: minBend, serviceLoopAllowed: false, stockLengthM: stock, excessLengthM: stock - len,
          meta: { name: 'power-' + def.id + '-psu' + (j + 1), devs: [def.id], live: false, media: feed, stockLengthM: stock },
        });
        const color = mats.media[feed]!.bt.color;
        for (const t of [0, 1]) {
          const dir = curve.getTangentAt(t).normalize();
          plugs.push({
            pos: curve.getPointAt(t), color, c19,
            quat: new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), t === 0 ? dir : dir.negate()),
          });
        }
      }
    });
    for (const g of groups.values()) {
      const pair = mats.media[g.feed]!;
      const mesh = new THREE.Mesh(track(mergeGeometries(g.geoms, false)!), pair.jk);
      g.geoms.forEach((x) => x.dispose());
      mesh.name = 'power-cords-' + b.key + '-' + g.feed;
      mesh.userData.litMaterial = pair.jk;
      mesh.userData.dimMaterial = pair.jkDim;
      mesh.userData.link = g.cords[0]!.meta;
      root.add(mesh);
      for (const c of g.cords) registry.cables.push({ ...c, mesh });
    }
  }
  const plugMat = plugs.length ? track(mat('power-plug', 0xffffff, { roughness: 0.85, metalness: 0, vertexColors: true })) : null;
  for (const c19 of [false, true]) {
    const list = plugs.filter((p) => p.c19 === c19);
    if (!list.length) continue;
    const im = new THREE.InstancedMesh(track(c19 ? c13PlugGeometry(C19_R, 1.4, 1.3) : c13PlugGeometry(MEDIA.pwrA!.r)), plugMat!, list.length);
    im.name = c19 ? 'power-plugs-c19' : 'power-plugs-c13';
    const m4 = new THREE.Matrix4();
    list.forEach((p, k) => { m4.compose(p.pos, p.quat, new THREE.Vector3(1, 1, 1)); im.setMatrixAt(k, m4); im.setColorAt(k, p.color); });
    root.add(im);
    registry.fineDetail.push(im);
  }

  // NG-PH3D 3a: flush the queued rj45/lc boot instances — one InstancedMesh
  // draw call per family instead of the several per-cable-end meshes the
  // procedural fallback above builds. White base + per-instance colour
  // reproduces the doc's housing-colour convention (SFF-8432 Note 13 /
  // TIA-598-C) without a material per media.
  const ONE = new THREE.Vector3(1, 1, 1);
  for (const fam of [
    'rj45', 'lc', 'mpo', 'sfp-lc', 'sfp-dac', 'sfp-rj45',
    'qsfp-dac', 'qsfp-lc', 'qsfp-mpo', 'strain-relief', 'qsfp-pull-loop',
  ] as BootFamily[]) {
    const list = bootInstances[fam];
    if (!list.length) continue;
    const geo = getBootGeometry(fam);
    if (!geo) continue;
    const bootMat = track(mat('boot-instanced-' + fam, 0xffffff, { roughness: 0.45, metalness: 0.12 }));
    const im = new THREE.InstancedMesh(geo, bootMat, list.length);
    im.name = 'boot-instanced-' + fam;
    const m4 = new THREE.Matrix4();
    list.forEach((it, i) => {
      m4.compose(it.pos, it.quat, it.scale ?? ONE);
      im.setMatrixAt(i, m4);
      im.setColorAt(i, it.color);
    });
    im.instanceMatrix.needsUpdate = true;
    if (im.instanceColor) im.instanceColor.needsUpdate = true;
    root.add(im);
    if (fam === 'qsfp-pull-loop') registry.fineDetail.push(im);
  }

  // NG-PH3D 3b: flush the queued SFP/QSFP cage instances the same way — one
  // InstancedMesh per family for the whole scene. Uniform EMI-shield colour
  // (no per-instance tint, unlike the media-coloured boots above), so no
  // setColorAt. `userData.portMap[instanceId]` lets the click-to-patch
  // raycaster (Rack3DElevationPanel) resolve a hit back to a real
  // dev/port pair even though there's no per-port mesh to carry it.
  // QA 2026-09-01 (Slice G bug 2): was roughness 0.4/metalness 0.55 — glossy
  // enough that a packed SFP/QSFP row caught the key light as one continuous
  // hot (near-white) band instead of reading as individual metal cages.
  const cageMat = track(mat('cage-instanced', 0x6a6d72, { roughness: 0.62, metalness: 0.35 }));
  for (const fam of ['cage-sfp', 'cage-qsfp', 'cage-rj11'] as CageFamily[]) {
    const list = cageInstances[fam];
    if (!list.length) continue;
    const geo = getBootGeometry(fam)!;
    const im = new THREE.InstancedMesh(geo, cageMat, list.length);
    im.name = fam + '-instanced';
    const m4 = new THREE.Matrix4();
    list.forEach((it, i) => {
      m4.compose(it.pos, CAGE_QUAT, ONE);
      im.setMatrixAt(i, m4);
    });
    im.instanceMatrix.needsUpdate = true;
    im.userData.portMap = list.map((it) => ({ dev: it.dev, port: it.port }));
    root.add(im);
    registry.fineDetail.push(im);
  }

  // Sesi LOD tuning: flush the RJ45 cage/notch/keystone/LED + LC bore/
  // adapter queues (portDetailInstances, declared above) the same way — one
  // InstancedMesh per part, unit geometry with each instance's real box/
  // cylinder size baked into that instance's own scale (devices differ in
  // faceplate height by U count, so a shared fixed-size geometry like the
  // SFP/QSFP cages above can't be reused as-is). portMap on every one of
  // them, not just the ones most likely to be raycast-hit first (keystone
  // sits frontmost in front of the cage, matching pre-instancing z-order) —
  // cheap to carry, and keeps every layer resolvable if the visual stack
  // ever reorders.
  const UNIT_BOX = track(new THREE.BoxGeometry(1, 1, 1));
  const UNIT_CYL = track(new THREE.CylinderGeometry(1, 1, 1, 10));
  const portDetailMat: Record<keyof typeof portDetailInstances, THREE.Material> = {
    'rj45-cage': mats.port, 'rj45-notch': mats.port, keystone: mats.bezel,
    'port-led': mats.ledOn, 'lc-bore': mats.port, 'lc-adapter': mats.bezel,
  };
  for (const key of Object.keys(portDetailInstances) as (keyof typeof portDetailInstances)[]) {
    const list = portDetailInstances[key];
    if (!list.length) continue;
    const geo = key === 'lc-bore' ? UNIT_CYL : UNIT_BOX;
    const im = new THREE.InstancedMesh(geo, portDetailMat[key], list.length);
    im.name = key + '-instanced';
    const m4 = new THREE.Matrix4();
    list.forEach((it, i) => {
      m4.compose(it.pos, it.quat, it.scale);
      im.setMatrixAt(i, m4);
    });
    im.instanceMatrix.needsUpdate = true;
    im.userData.portMap = list.map((it) => ({ dev: it.dev, port: it.port }));
    root.add(im);
    registry.fineDetail.push(im);
  }

  // QA 2026-09-01: room ambient raised a touch so the near-black frame/rails
  // pick up some fill too — the faceplate-vs-rack imbalance wasn't just the
  // faceplate being too hot, the frame was also under-lit relative to it.
  // RC4 uplift: the panel's studio IBL now carries most of the fill, so the flat ambient terms are cut back.
  const amb = new THREE.HemisphereLight(0xdce6ff, 0x1a1a18, 0.6);
  amb.name = 'room-ambient';
  root.add(amb);
  // Slice G bug 2: HemisphereLight still scales with a surface normal's
  // vertical component — a side panel or a swung-open door (normal roughly
  // horizontal) sits far enough from every DirectionalLight below that it
  // read as flat black regardless of how much its own material was lifted.
  // A small orientation-independent AmbientLight is the one light every
  // face picks up no matter which way it's turned.
  const flat = new THREE.AmbientLight(0xd8d4cc, 0.3);
  flat.name = 'omni-fill';
  root.add(flat);
  // was 2.1 — paired with the chassis lift() above, this alone was enough to
  // clip the faceplate toward white next to the frame's own near-black
  // albedo (which no amount of this light could brighten in kind).
  const fill = new THREE.DirectionalLight(0xfff6ec, 1.35);
  fill.name = 'faceplate-fill';
  fill.position.set(-2.2, 2.0, 2.6);
  root.add(fill);
  const face = new THREE.DirectionalLight(0xffffff, 1.05);
  face.name = 'faceplate-key';
  face.position.set(-1.1, 1.3, 2.2);
  root.add(face);
  const rear = new THREE.DirectionalLight(0xe8f0ff, 0.7);
  rear.name = 'rear-fill';
  rear.position.set(-0.6, 2.2, -3.4);
  root.add(rear);
  const rim = new THREE.PointLight(0xbfe9ff, 0.9, 4.2, 2);
  rim.name = 'aisle-rim';
  rim.position.set(chanOf.get(bays[0]!.key)! - 0.9, trayY - 0.7, 1.5);
  root.add(rim);

  // Slice 6 (outdoor placement): the viewed site's own tower/mast, drawn
  // once at a fixed clearance left of the rack row — no real site layout/
  // GPS position feeds this yet (ponytail: fixed offset, revisit once site
  // placement matters for something other than "doesn't overlap the
  // racks"). Skipped entirely if its GLB isn't loaded (no procedural
  // fallback for structures — Surya's standing rule: geometry comes from
  // Blender, not new three.js code).
  const structureX = -(rowWidth / 2 + 2.5);
  if (opts.structure) {
    const structGeo = getBootGeometry(opts.structure.family);
    if (structGeo) {
      const structMesh = new THREE.Mesh(structGeo, track(mat('outdoor-structure', 0x7d7d80, { roughness: 0.55, metalness: 0.5 })));
      structMesh.name = 'site-structure';
      structMesh.scale.setScalar(opts.structure.scale);
      structMesh.position.set(structureX, 0, 0);
      root.add(structMesh);
    }
  }

  // Nodes placed directly on the site (mount, no rack): Slice 6's minimum
  // render is just a marker at the node's real install height next to the
  // structure — not a faceplate/chassis (that needs a device pack, out of
  // scope here). One shared geometry/material, one draw call regardless of
  // count would need InstancedMesh; skipped for now since outdoor node
  // counts are small (ponytail: revisit if that stops being true).
  if (opts.outdoorNodes?.length) {
    const markerGeo = track(new THREE.SphereGeometry(0.06, 10, 8));
    const markerMat = track(mat('outdoor-node-marker', 0xf2c14e, { emissive: 0xf2c14e, emissiveIntensity: 0.5 }));
    for (const n of opts.outdoorNodes) {
      const marker = new THREE.Mesh(markerGeo, markerMat);
      marker.name = 'outdoor-node-' + n.id;
      marker.position.set(structureX, n.y, 0);
      root.add(marker);
    }
  }

  root.updateMatrixWorld(true);
  registry.instancer.flush(root, track);
  if (registry.instancer.large) {
    const m = new THREE.InstancedMesh(track(new THREE.BoxGeometry(1, 1, 1)), track(mat('rack-lod-far', 0x1c1c1a)), bays.length);
    m.name = 'rack-lod-far-instanced';
    m.frustumCulled = false;
    m.count = 0;
    root.add(m);
    registry.rackImpostor = m;
  }
  return { root, registry, trayY, rowWidthM: rowWidth };
}

/* ─── Host-facing helpers ────────────────────────────────────────────────── */

/** doors: closed = swung open past the cable plane (default), so no lead ever
 *  crosses the slab; the toggle shuts them flush for the enclosure look. */
export function applyDoors(registry: Registry, closed: boolean) {
  for (const hinge of registry.doors) {
    const rear = hinge.userData.rear as number | undefined;
    if (rear) hinge.rotation.y = closed ? 0 : rear * 1.85; // split pair
    else hinge.rotation.y = closed ? 0 : -1.95; // front leaf
  }
}

/** The GLB door pivot (`door_front`, `door_rear_l/r`) under a raycast hit, if any. */
export function doorPivotOf(obj: THREE.Object3D): THREE.Object3D | undefined {
  for (let o: THREE.Object3D | null = obj; o; o = o.parent) if (o.userData.doorPivot) return o;
  return undefined;
}

/** Click-to-open: flip one door between shut and its open angle (applyDoors() sets them all again). */
export function toggleDoor(pivot: THREE.Object3D) {
  const rear = pivot.userData.rear as number | undefined;
  pivot.rotation.y = pivot.rotation.y === 0 ? (rear ? rear * 1.85 : -1.95) : 0;
}

/** with 25 runs in frame, showing every label at once is unreadable: without a
 *  selection show only the live fibre hops, with one show just that device's. */
export function applyLabels(registry: Registry, on: boolean, sel: string | null) {
  for (const s of registry.labels) {
    if (!on) {
      s.visible = false;
      continue;
    }
    const devs = (s.userData.devs as string[] | null) || [];
    s.visible = sel ? devs.includes(sel) : !!s.userData.keyRun;
  }
}

/** Dim every cable that does not touch the selected device. */
export function applySelection(registry: Registry, sel: string | null) {
  for (const c of registry.cables) {
    const on = !sel || (c.meta.devs && c.meta.devs.includes(sel));
    c.mesh.material = on ? c.mesh.userData.litMaterial as THREE.Material : c.mesh.userData.dimMaterial as THREE.Material;
    for (const loop of c.serviceLoops) {
      loop.material = on ? loop.userData.litMaterial as THREE.Material : loop.userData.dimMaterial as THREE.Material;
    }
  }
}

/** NG-PH3D 3b LOD threshold: the ortho camera's half-height (world metres —
 *  `spanFor()` in Rack3DElevationPanel) beyond which a full rack no longer
 *  needs per-port geometry. The panel's own default, unzoomed span for a
 *  ~2m/42U rack is ~1.6m (the whole rack already fits); 1.2m sits a bit
 *  below that so the out-of-the-box view is the simplified one, and zooming
 *  in (bigger `scale` in `spanFor`, smaller span) crosses it and reveals
 *  port-level detail. Not tuned against a device's own size — this is a
 *  scene-wide switch, not per-object distance culling (the camera sits at a
 *  fixed physical distance in this app; only its ortho frustum width
 *  changes with "zoom", so a real per-object THREE.LOD's distance-to-camera
 *  metric wouldn't track the user's actual zoom level). */
export const LOD_FAR_SPAN_M = 1.2;
/** Draw calls spent on individually drawn cables in a large plant. */
const CABLE_BUDGET = 60;

/** Hide (`spanHeightM` beyond `LOD_FAR_SPAN_M`) or show every per-port fine
 *  detail object queued into `registry.fineDetail` during buildScene — the
 *  cage/keystone/notch/bore/LED meshes and the SFP/QSFP InstancedMeshes.
 *  Chassis and faceplate stay visible at every zoom; the faceplate texture
 *  already paints the port pattern at low res (faceTexture()'s decorative
 *  outlines), so dropping the 3D detail on top of it reads as one
 *  simplification, not a pop-in. */
/** Visible world rectangle for LodView, from the ortho half-height `span` (metres), aspect and camera target. Generous
 *  margins: the camera orbits, so x is only culled when looking roughly front-on. */
export function lodViewFor(span: number, aspect: number, cx: number, cy: number, az = 0): Omit<LodView, 'far'> {
  const front = Math.abs(Math.sin(az)) < 0.6;
  return { cx, cy, halfW: front ? span * aspect * 1.15 + 0.35 : 1e9, halfH: span * 1.3 + 0.3 };
}

export function applyLod(registry: Registry, spanHeightM: number, view?: Omit<LodView, 'far'>) {
  const detailed = spanHeightM < LOD_FAR_SPAN_M;
  for (const o of registry.fineDetail) o.visible = detailed;
  for (const o of registry.coarseDetail) o.visible = !detailed;
  const inst = registry.instancer;
  inst.applyView({ ...view, far: !detailed });
  if (!inst.large) return;
  applyRackLod(registry, !detailed, view);
  // Large plant: a cable costs several draw calls, so only the nearest cables whose device is drawn in detail are shown,
  // up to CABLE_BUDGET calls (power cords only beside `near` devices).
  const cand: { c: CableEntry; d: number; cost: number }[] = [];
  for (const c of registry.cables) {
    const lv = c.meta.devs.map((d) => inst.levelOf(d));
    const ok = c.mediaKey.startsWith('pwr') ? lv.includes('near') : lv.includes('near') || lv.includes('mid');
    c.mesh.visible = false;
    for (const m of [...c.serviceLoops, ...c.parts]) m.visible = false;
    if (ok) cand.push({ c, d: Math.min(...c.meta.devs.map((x) => inst.distOf(x))), cost: 1 + c.serviceLoops.length + c.parts.length });
  }
  cand.sort((a, b) => a.d - b.d);
  let budget = CABLE_BUDGET;
  for (const { c, cost } of cand) {
    if (cost > budget) continue;
    budget -= cost;
    c.mesh.visible = true;
    for (const m of [...c.serviceLoops, ...c.parts]) m.visible = true;
  }
}

/** Large plants: racks outside the view are hidden; only the RACK_FULL_MAX racks nearest the view centre (and none from
 *  far away) keep their full enclosure, every other visible rack is one instance of a shared back-slab. */
const RACK_FULL_MAX = 3;
function applyRackLod(registry: Registry, far: boolean, view?: Omit<LodView, 'far'>) {
  const imp = registry.rackImpostor;
  const m4 = new THREE.Matrix4();
  const rect = view?.halfW != null && view.halfH != null && view.cx != null && view.cy != null;
  const inView = Object.values(registry.racks).filter((r) =>
    !rect || (Math.abs(r.x - view!.cx!) <= view!.halfW! + r.w / 2 && view!.cy! - view!.halfH! <= r.h));
  const full = new Set(far ? [] : [...inView].sort((a, b) => Math.abs(a.x - (view?.cx ?? 0)) - Math.abs(b.x - (view?.cx ?? 0))).slice(0, RACK_FULL_MAX));
  for (const r of Object.values(registry.racks)) r.group.visible = full.has(r);
  let k = 0;
  for (const r of inView) {
    if (full.has(r) || !imp || k >= imp.instanceMatrix.count) continue;
    m4.compose(new THREE.Vector3(r.x, r.h / 2, -r.d / 2 + 0.01), new THREE.Quaternion(), new THREE.Vector3(r.w, r.h, 0.02));
    imp.setMatrixAt(k++, m4);
  }
  if (imp) { imp.count = k; imp.visible = k > 0; imp.instanceMatrix.needsUpdate = true; imp.boundingSphere = null; }
}

/** One animation step: fans spin, packets crawl their curve. */
export function tick(registry: Registry, dt: number, anim: boolean) {
  if (!anim) {
    for (const p of registry.packets) p.dot.visible = false;
    return;
  }
  for (const rotor of registry.fans) rotor.rotation.z += dt * 9;
  for (const p of registry.packets) {
    if (!Number.isFinite(p.t)) p.t = 0;
    p.t += dt * p.speed;
    if (p.t >= 1) p.t -= Math.floor(p.t);
    // clamp inside the arc-length table: getPointAt(0) / (1) can walk off it
    const u = Math.min(0.999, Math.max(0.001, p.t));
    p.dot.position.copy(p.curve.getPointAt(u));
    p.dot.visible = true;
  }
}

/** Pick the media a new patch between two devices would actually use. */
export function mediaFor(a: DeviceDef, b: DeviceDef) {
  const t = [a.ptype, b.ptype];
  if (t.includes('mpo')) return 'mpo';
  if (t.includes('lc') || t.includes('pon')) return 'os2';
  if (t.every((x) => x === 'qsfp28')) return 'om4';
  if (t.includes('sfp28') || t.includes('qsfp28')) return 'dac';
  return 'cat6a';
}

/** Free every geometry/material/texture the build allocated. */
export function disposeScene(built: BuiltScene) {
  built.registry.instancer.dispose();
  for (const d of built.registry.disposables) d.dispose();
  built.registry.disposables.length = 0;
  built.root.removeFromParent();
}

/** Patch cords ship in fixed lengths; report the next size up. */
const STOCK_M = [0.25, 0.5, 1, 1.5, 2, 3, 5, 7, 10, 15, 20, 30];
export function stockLength(m: number) {
  return STOCK_M.find((s) => s >= m * 1.12) || Math.ceil(m / 5) * 5;
}

/** World-space position of an already-built device's port. For callers
 *  outside buildScene's own closure (NG-PH3D P2: estimating a new patch's
 *  length before it's saved) — same transform buildScene uses internally
 *  for cable routing, just addressed by the public Registry it returns. */
export function devicePortWorld(registry: Registry, devId: string, index: number): THREE.Vector3 | null {
  const d = registry.devices[devId];
  if (!d) return null;
  const local = d.portRefs[index] ?? d.portRefs[0] ?? new THREE.Vector3(0, 0, d.faceZ + 0.01);
  return d.group.localToWorld(local.clone());
}

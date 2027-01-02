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
import type { InletType } from '@/api/client';
import { cableGeometry, type CableEnd } from './cableGeometry';
import * as THREE from 'three';
import './fastCurve';
import { cableBody, type CableBody, CABLE_BODIES, evenly, settleCable, type Obstacle } from './cablePhysics';
import { FEEDER_POLES, dcDrop, dcFeeders, type DcFeeder } from './dcFeeders';
import { PLENUM, RECTIFIERS, powerRuns, runLength, type DcRun, type PduFeed } from './powerRuns';
import { OUTSIDE_Y, baseY, itemModel, type RoomMount, type RoomRow, type SiteRoom } from './roomPlan';
import { EAR_FRONT, RAIL_FACE, railFit } from './railFit';
import { badness, lieRight } from './cableStandard';
import { CEILING_CLEAR, HOOK_SAG, HOOK_SPAN, SpareLoop, planCeiling, type CeilingPlan, type CeilingWay } from './ceilingRoute';
import { solidCables, type SolidCable, type Limit } from './cableContact';
import { coilCurve, coilSpec, coilThickness, splitSides, lengthFor, stockFor, type CableDressing, type CoilSpec } from './cableTidy';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';
import BAYS from './bays.json';
import { getBootGeometry, getVisualChassis, type AssetFamily, type BootFamily, type CageFamily, type ChassisFamily, type MainsFamily, type RoomFamily, type StructureFamily, type TerminalFamily } from './bootAssets';
import { emptyModuleFor, getModuleAsset, moduleAnchor, moduleAssetUrl, moduleSocket } from './moduleAssets';
import { getRackAsset } from './rackAssets';
import { DeviceInstancer, LARGE_SCENE, type LodView } from './deviceInstancing';
import {
  EIA_HOLE_OFFSETS_M, EIA_HOLE_SQUARE_M, RAIL_BASE_M, U_M, fingerComb, managerGeometry, mountHardware, pduOutlets, pickManagerSlots, OUTLET_STANDARDS, type OutletStandard,
  rackUnitYRange,
} from './rackHardware';
import { applyFinish } from './surfaceDetail';
import { DC_TERMINALS, type DcTerminals } from './dcPlant';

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
  /** Width over all when the cabinet is wider than what is inside it. */
  outer?: number;
  /** Open frame: half the width over its front posts; cables pass outside them and go up beside the frame. */
  post?: number;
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
  hpe: { label: 'HPE G2 Enterprise 42U', u: 42, w: 600, d: 1075, h: 2015, frame: 0x3d3f45, door: true, exit: 'top' },
  // 600 x 1100 mm is the VR3100; the VR3350 (below) is 800 x 1200 mm (rack selection guide SL-11367, VR3350 submittal drawing).
  vertiv: { label: 'Vertiv VR3100', u: 42, w: 600, d: 1100, h: 2000, frame: 0x363639, door: true, exit: 'top' },
  eaton: { label: 'Eaton RE 42U', u: 42, w: 600, d: 1000, h: 2000, frame: 0x393a3e, door: true, exit: 'top' },
  // TS IT 5508.110 exterior envelope (technical sheet), not the rounded
  // 600 x 1000 x 2000 nominal catalog size.
  rittal: { label: 'Rittal TS IT 5508.110', u: 42, w: 597, d: 1024, h: 1998.5, frame: 0x4c4f52, door: true, exit: 'top' },
  // ZetaFrame ZA12-A1000-71. The previous two-post 55053-703 entry used its
  // 76mm channel-profile depth as the whole rack footprint and rendered flat.
  cpi: { label: 'CPI ZetaFrame ZA12-A1000-71', u: 42, w: 600, d: 1000, h: 2017, frame: 0x525356, door: true, exit: 'top' },
  // Wide cabinets: the cables, the power strips and the roof openings keep the places of a 600 mm one, the room beside them is free.
  'apc-wide': { label: 'APC NetShelter SX AR3150 (750 mm)', u: 42, w: 600, outer: 750, d: 1070, h: 1991, frame: 0x35353a, door: true, exit: 'top' },
  'vertiv-wide': { label: 'Vertiv VR3350 (800 mm)', u: 42, w: 600, outer: 800, d: 1200, h: 2000, frame: 0x363639, door: true, exit: 'top' },
  // Four posts, no doors or panels: 600 x 747 x 2130 mm (AR203A data sheet). Its posts are broad, so the cables run down a manager beside them;
  // `d` counts the cables in front of it and the power strips behind it.
  'apc-open4': { label: 'APC Open Frame AR203A (4-post)', u: 44, w: 711, d: 1000, h: 2130, frame: 0x2c2c30, door: false, exit: 'top', post: 300 },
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
  os2: { label: 'OS2 single-mode, LC/UPC', jacket: 0xc79a14, boot: 0x2456a0, r: 0.002, minBendM: 0.02 },
  os2apc: { label: 'OS2 single-mode, LC/APC', jacket: 0xc79a14, boot: 0x24783f, r: 0.002, minBendM: 0.02 },
  om3: { label: 'OM3 multimode, aqua', jacket: 0x258c88, boot: 0x258c88, r: 0.002, minBendM: 0.03 },
  om4: { label: 'OM4 multimode, violet', jacket: 0x8d5aa8, boot: 0x8d5aa8, r: 0.002, minBendM: 0.03 },
  // Cat6A patch cord, 6.0 mm OD (RC23). The installed floor is 4xOD (TIA-568.2-D),
  // not a 51mm/15xOD cable-manager allowance; the latter made a legal
  // faceplate-to-side-manager turn geometrically impossible inside a 19" bay.
  cat6a: { label: 'Cat6A patch cord, blue', jacket: 0x28498f, boot: 0x28498f, r: 0.003, minBendM: 0.024 },
  // Runtime refines DAC by endpoint family/stock length below. This base is
  // FS SFP-10G-AC01's maximum documented 6.0mm OD / 5xOD bend.
  dac: { label: 'DAC twinax 25/100G, black', jacket: 0x16150f, boot: 0x2a2a26, r: 0.003, minBendM: 0.03 },
  coax: { label: 'Coax 50Ω, black', jacket: 0x16150f, boot: 0x1a1a1c, r: 0.004, minBendM: 0.05 },
  // DEAD CODE — P6: no backend CableMedia counterpart today.
  om5: { label: 'OM5 wideband, lime', jacket: 0x8fb024, boot: 0x8fb024, r: 0.002, minBendM: 0.03 },
  mpo: { label: 'MPO/MTP trunk 12F', jacket: 0x36c6c0, boot: 0x15171b, r: 0.0032, minBendM: 0.03 },
  cat6a_xc: { label: 'Cat6A cross-connect, orange', jacket: 0xc4672e, boot: 0xc4672e, r: 0.0034, minBendM: 0.0272 },
  cat6a_oob: { label: 'Cat6A mgmt / OOB, green', jacket: 0x2a7a5e, boot: 0x2a7a5e, r: 0.003, minBendM: 0.024 },
  // Cisco QSFP-100G-AOC: 3.5mm OD and 30mm minimum bend. Endpoint-family
  // resolution below prevents this optical profile being reused as DAC.
  aoc: { label: 'AOC active optical, aqua', jacket: 0x2fa9a4, boot: 0x15171b, r: 0.00175, minBendM: 0.03 },
  // An AC cord is one black round cable with live, neutral and earth inside (H05VV-F 3G1.0, ~7.6 mm OD, 5xOD bend = 0.038 m).
  // `boot` is its feed colour, worn as a marker sleeve near both plugs: A red / B blue follows vendor PDU practice (Raritan,
  // Server Technology, Panduit), a convention, not a standard.
  pwrA: { label: 'AC power cord, feed A', jacket: 0x17171a, boot: 0x96281f, r: 0.0038, minBendM: 0.038 },
  pwrB: { label: 'AC power cord, feed B', jacket: 0x17171a, boot: 0x28489a, r: 0.0038, minBendM: 0.038 },
  // -48 V runs as a pair: IEC 60445:2021 clause 6.2.4, white for the negative line conductor, red for the positive one (the return, which is
  // earthed at the plant). Blue is kept for neutrals there; blue/black pairs are a vendor's habit. 10 mm² H07V-K, the most an output of a DCDU-12B takes.
  pwrDC: { label: 'DC -48 V lead', jacket: 0xe4e2da, boot: 0xe4e2da, r: 0.00315, minBendM: 0.0252 },
  // battery leads and earth: orange positive / black negative as supplied with Pylontech modules; green-and-yellow protective earth (IEC 60445)
  pwrBatP: { label: 'Battery + lead', jacket: 0xc4501a, boot: 0xc4501a, r: 0.0045, minBendM: 0.038 },
  pwrBatN: { label: 'Battery - lead', jacket: 0x17171a, boot: 0x17171a, r: 0.0045, minBendM: 0.038 },
  pwrPE: { label: 'Protective earth', jacket: 0xd6c21c, boot: 0x1f7a36, r: 0.0026, minBendM: 0.02 },
  pwrDCrtn: { label: 'DC RTN lead, 0 V (+)', jacket: 0xa81a1c, boot: 0xa81a1c, r: 0.00315, minBendM: 0.0252 },
  // between racks: rubber H07RN-F, which is made in black only, so its polarity is on sleeves at both ends
  pwrDCfeed: { label: 'DC -48 V feeder', jacket: 0x1b1b1d, boot: 0xe4e2da, r: 0.0067, minBendM: 0.0536 },
  pwrDCfeedrtn: { label: 'DC RTN feeder, 0 V (+)', jacket: 0x1b1b1d, boot: 0xa81a1c, r: 0.0067, minBendM: 0.0536 },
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
  dressing?: CableDressing;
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
export type DeviceKind = 'odf' | 'patch' | 'duct' | 'pdu' | 'switch' | 'fw' | 'server' | 'olt' | 'rectifier';
export type RackPowerDomain = 'ac' | 'dc' | 'mixed';
export type PowerInletType = InletType;
/** C16 and C22 are the hot versions of C14 and C20: their cords end in a C15 and a C21, the same bodies with a notch. */
const takesC19 = (inlet: PowerInletType) => inlet === 'iec-c20' || inlet === 'iec-c22';

/** One installed/default PSU inlet. The adapter resolves this from the module
 *  catalogue; legacy fixtures may omit it. */
export interface PowerInletDef {
  slotId: string;
  domain: 'ac' | 'dc';
  inletType: PowerInletType;
  part?: string;
  side?: 'A' | 'B';
  feedId?: string;
  circuitId?: string;
  inferred?: boolean;
  /** The maker does not say which connector this supply takes: the usual one is drawn. */
  unpublished?: boolean;
  /** Terminal screws of the model the lugs sit on: distance between them and depth below the panel, m. */
  seat?: { pitch: number; depth: number };
  /** The model takes this cord at its front. */
  front?: boolean;
  /** Rack device whose outlet this inlet is wired to by a saved power feed (a UPS or ATS in the same rack). */
  sourceDev?: string;
  /** Wall-wart / brick supply: the cord to the PDU ends in this AC adapter, the device itself takes DC. */
  adapter?: boolean;
}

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
  /** Interface names in the same order: a model's sockets carry them too. */
  portNames?: string[];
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
  /** Set by buildScene: the catalog depth, once `bodyDepthM` has been measured on the model. */
  publishedDepthM?: number;
  /** Published weight; heavy units stand on support rails and belong low in the rack. */
  weightKg?: number;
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
  /** Optics plugged into this device's cages, by port ordinal. One with a cable is drawn as that cable's end. */
  optics?: { port: number; part: string }[];
  /** Rear power inlet: C14 (10 A, default) or C20 (16 A, takes a C19 cord). */
  powerInlet?: 'c14' | 'c20';
  /** Actual installed/default PSU inlets. Empty means a modular chassis with
   *  no supply fitted; undefined keeps the legacy heuristic used by fixtures. */
  powerInlets?: PowerInletDef[];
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
  /** Name of the provider side (a cloud node) this line leaves the room for. */
  outside?: string;
  /** Set while one row of several is built: where this cable goes over the tray across the row ends, in that row's own frame. */
  cross?: { x: number; z: number; up: number; /** Out through the wall; otherwise it meets its other half there. */ through: boolean; /** Metres already drawn in the other row. */ before?: number; /** Ends at a device on the ceiling or a wall. */ way?: RoomWay };
}
/** A device of the topology that hangs in the room instead of standing in a rack. */
export interface MountedDevice { id: string; name: string; chassisAsset?: ChassisFamily }

/** A cable's way from the tray beside its rack to a device in the room: `hooks` carry it, `high` above the floor, and `end` is the device's jack side. */
interface RoomWay extends CeilingWay { high: number; end: THREE.Vector3; hooks: readonly THREE.Vector3[] }
const CAT6A_D = 0.0074; // what these devices hang on, and the widest copper cable here
/** The pathway above the ceiling of a room, and every cable's way through it by its place in `links`. `rows`: where the racks stand and which of their sides may be used. */
function ceilingWays(input: BuildOptions, room: SiteRoom, rows: readonly { half: number; z: number; /** Which way its front looks. */ front: 1 | -1; sides: readonly (1 | -1)[]; has: (id: string) => boolean }[], trayY: number) {
  const ends = new Map<number, THREE.Vector3>(), at = new Map((room.mounts ?? []).map((m) => [m.id, { m, end: mountPose(room, m, mountSize(input.mounted?.find((q) => q.id === m.id))).cable }]));
  const sources = rows.map((row) => ({
    risers: row.sides.map((out) => ({ out, x: out * Math.min(row.half + 0.35, room.width_m / 2 - 0.15), z: row.z + 0.09 * row.front, mid: row.z })),
    drops: input.links.flatMap((l, cable) => {
      const e = [[l.a, l.b], [l.b, l.a]].find(([far, near]) => at.has(far![0]) && row.has(near![0])), hit = e && at.get(e[0]![0]);
      if (!hit) return [];
      ends.set(cable, hit.end);
      return [{ cable, x: hit.end.x, z: hit.end.z, wall: hit.m.on === 'wall' }];
    }),
  })).filter((s) => s.drops.length);
  const plan = planCeiling(sources, CAT6A_D), high = Math.max(room.height_m + CEILING_CLEAR + HOOK_SAG + CAT6A_D / 2, trayY + 0.25);
  const hooks = plan.hooks.map((h) => new THREE.Vector3(h.x, high, h.z));
  return { plan, high, ways: new Map([...plan.ways].map(([k, w]): [number, RoomWay] => [k, { ...w, high: high + w.high, hooks, end: new THREE.Vector3(w.down.x, ends.get(k)!.y, w.down.z) }])) };
}

const mountSize = (d?: MountedDevice) => {
  const model = d?.chassisAsset && getVisualChassis(d.chassisAsset, false);
  return model ? new THREE.Box3().setFromObject(model).getSize(new THREE.Vector3()) : new THREE.Vector3(0.2, 0.04, 0.2);
};
/** How a unit hangs: its back (the underside of a flat one, the rear of an upright one) on the surface. `cable`: where its cable comes out of that surface. */
export function mountPose(room: SiteRoom, m: RoomMount, size: THREE.Vector3) {
  const flat = size.y <= size.z, thick = flat ? size.y : size.z, X = new THREE.Vector3(1, 0, 0), quat = new THREE.Quaternion();
  if (m.on === 'ceiling') {
    quat.setFromAxisAngle(X, flat ? Math.PI : Math.PI / 2);
    return { quat, at: new THREE.Vector3(m.x, room.height_m - thick / 2, m.z), cable: new THREE.Vector3(m.x, room.height_m - 0.002, m.z) };
  }
  const turn = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), (m.turn * Math.PI) / 180), out = new THREE.Vector3(0, 0, 1).applyQuaternion(turn);
  quat.copy(turn);
  if (flat) quat.multiply(new THREE.Quaternion().setFromAxisAngle(X, Math.PI / 2));
  const at = new THREE.Vector3(m.x, m.up, m.z).addScaledVector(out, thick / 2 + 0.001);
  return { quat, at, cable: new THREE.Vector3(m.x, m.up + (flat ? size.z : size.y) / 2 - 0.01, m.z).addScaledVector(out, 0.016) };
}

/** The optic of a fibre end: its bail is beige on multimode and blue on single mode (SFF-8679 section 6.2). */
const opticFor = (family: BootFamily, media: string): BootFamily => (family === 'sfp-lc' && media.startsWith('om') ? 'sfp-lc-mm' : family);

/** What an optic without a cable looks like in its cage; undefined for a DAC or AOC (that is a cable) and for an unknown part. */
export function opticFamily(part: string): BootFamily | undefined {
  const model = /(?:xcvr-|mikrotik-)([\w-]+)\.glb$/.exec(moduleAssetUrl(part) ?? '')?.[1];
  return ({ 'sfp-lc': 'sfp-lc', 'sfp-lc-mm': 'sfp-lc-mm', 'qsfp-lc': 'qsfp-lc', 'qsfp-mpo': 'qsfp-mpo-open', splusrj10: 'sfp-rj45' } as Record<string, BootFamily>)[model ?? ''];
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
  if (mediaKey === 'mpo') return portType === 'qsfp28' ? 'qsfp-mpo' : 'mpo';
  // a fibre in an SFP or QSFP cage always ends in an optic, planned or not
  if (['os2', 'os2apc', 'om3', 'om4', 'om5'].includes(mediaKey)) return portType === 'sfp28' ? 'sfp-lc' : portType === 'qsfp28' ? 'qsfp-lc' : 'lc';
  return undefined;
}

/** How a plug sits in its port: `seat` = how deep its nose goes behind the faceplate, `free` = where the jacket leaves the rigid
 *  body in front of it, `boot` = strain relief that bends with the cable (radii in cable radii). */
interface PlugFit { seat: number; free: number; boot: { length: number; r0: number; r1: number; ribbed?: boolean }; spread?: number }
const LC_BOOT = { length: 0.022, r0: 2.3, r1: 1.25, ribbed: true }; // per leg
const PLUG_FIT: Record<Exclude<BootFamily, 'rj45-hood' | 'qsfp-pull-loop' | 'qsfp-mpo-open' | 'iec-c13' | 'iec-c19'>, PlugFit> = {
  rj45: { seat: 0.0125, free: 0.0098, boot: { length: 0.019, r0: 1.75, r1: 1.18, ribbed: true } },
  lc: { seat: 0.012, free: 0.0185, boot: LC_BOOT, spread: 0.003125 },
  mpo: { seat: 0.01, free: 0.02, boot: { length: 0.02, r0: 1.7, r1: 1.15, ribbed: true } },
  'sfp-lc': { seat: 0, free: 0.0275, boot: LC_BOOT, spread: 0.003125 },
  'sfp-lc-mm': { seat: 0, free: 0.0275, boot: LC_BOOT, spread: 0.003125 },
  'sfp-dac': { seat: 0, free: 0.0098, boot: { length: 0.015, r0: 1.5, r1: 1.12, ribbed: true } },
  'sfp-rj45': { seat: 0, free: 0.0325, boot: { length: 0.019, r0: 1.75, r1: 1.18, ribbed: true } },
  'qsfp-dac': { seat: 0, free: 0.0133, boot: { length: 0.018, r0: 1.6, r1: 1.12, ribbed: true } },
  'qsfp-lc': { seat: 0, free: 0.032, boot: LC_BOOT, spread: 0.003125 },
  'qsfp-mpo': { seat: 0, free: 0.0335, boot: { length: 0.02, r0: 1.7, r1: 1.15, ribbed: true } },
};
/** Coax: a screwed-on hex nut, no strain relief to speak of. */
const COAX_FIT: PlugFit = { seat: 0, free: 0.012, boot: { length: 0.008, r0: 1.25, r1: 1.05 } };
const plugFit = (fam: BootFamily | undefined) => PLUG_FIT[fam as keyof typeof PLUG_FIT] ?? COAX_FIT;

/** Length (m) a plugged connector needs in front of the faceplate before its cable may turn: the rigid body plus the stretch in
 *  which the boot itself starts to bend. */
export function connectorLeadM(fam: BootFamily | undefined): number {
  return plugFit(fam).free + (fam?.startsWith('qsfp-dac') ? 0.034 : 0.0245);
}

export interface CableMeta {
  name: string;
  devs: string[];
  live: boolean;
  media: string;
  /** Rendered data-cable ends in curve order. Null for the outside-scene end
   *  of an external run; power cables omit this entirely. */
  ends?: [CableEndDef | null, CableEndDef | null];
  /** Purchased/installed cable length. Longer-than-route stock is dressed
   *  into a service loop on the overhead tray instead of vanishing. */
  stockLengthM?: number;
  /** Cut from the reel and crimped by a technician, not a factory cord. */
  onSite?: boolean;
  /** Power-specific traceability for rear cabling diagnostics. */
  power?: {
    domain: 'ac' | 'dc';
    side: 'A' | 'B';
    psuSlot: string;
    connector: string;
    sourceConnector: string;
    circuitId?: string;
    feedId?: string;
    polarity?: '-48V' | '+RTN';
    inferred: boolean;
    /** What the supply takes; `unpublished`: the usual one, its maker does not say. */
    inlet?: PowerInletType;
    unpublished?: boolean;
  };
}

export interface CableEndDef {
  dev: string;
  port: number;
}

export interface RackEntry {
  group: THREE.Group;
  spec: RackSpec;
  specKey: string;
  w: number;
  d: number;
  h: number;
  x: number;
  /** Which row of the room it stands in; ``x`` is measured in that row. */
  row?: number;
  /** Units with a horizontal cable manager of the rack's own. */
  managers?: number[];
}

export interface DeviceEntry {
  def: DeviceDef;
  group: THREE.Group;
  rackKey: string;
  portRefs: Record<number, THREE.Vector3>;
  /** Port opening size (local w, h) per port index: the front-view rect a cable must never cover (F-08 test). */
  portSizes: Record<number, THREE.Vector2>;
  faceZ: number;
}

export interface CableEntry {
  /** Where a tie, a ring or a foam strip holds it. */
  tied?: (p: THREE.Vector3) => boolean;
  mesh: THREE.Mesh;
  /** Loose end meshes (procedural plugs, stub cap) — hidden together with the cable in large plants. */
  parts: THREE.Mesh[];
  serviceLoops: THREE.Mesh[];
  curve: THREE.Curve<THREE.Vector3>;
  /** Sampled routed centerline used by invariants and diagnostics. */
  routePoints?: THREE.Vector3[];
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
  /** Length of the dressed route, whether or not it is strapped: what the cable has to reach. */
  routeM?: number;
  /** Not strapped: it lies where gravity left it. */
  loose?: boolean;
  /** Spare length wound up beside or on the run. */
  coil?: CoilSpec;
}

export interface Registry {
  /** What to hide of the cord of a supply, by `device/slot`. */
  cordParts: Map<string, ((hide: boolean) => void)[]>;
  /** What every -48 V lead ends in. */
  terminals: { family: TerminalFamily; at: THREE.Vector3; lead: string }[];
  /** Handles of the -48 V breakers. Several in parallel carry one circuit and are thrown together. */
  breakers: BreakerHandle[];
  /** Where -48 V feeders go through the floor, by `feeder:to|from:conductor`. */
  floorEnds: Map<string, THREE.Vector3>;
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

export interface BreakerHandle {
  /** What it feeds, as the backend names it: `load:<device>:<supply>`, `node:<distribution unit>`, `rack:<rack>:<side>`, `battery:<rectifier>`, `spare:<unit>:<n>`. */
  circuit: string; rack: string; dev?: string; /** Counted from the left as you stand in front of it. */ no: number;
  on: boolean; pos: THREE.Vector3; rest: THREE.Quaternion; scale: THREE.Vector3; flat: boolean; colour: number; area: readonly [number, number];
  /** The instanced handle and where it is in it. */
  mesh?: THREE.InstancedMesh; at: number;
}
const THROW = 0.42; // rad to either side of the middle
/** The model lies along its own y, into the panel, with up along -z. */
const leverMatrix = (b: BreakerHandle, on = b.on) => new THREE.Matrix4().compose(b.pos,
  b.rest.clone().multiply(b.flat ? new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), Math.PI / 2) : new THREE.Quaternion()).multiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), on ? THROW : -THROW)), b.scale);
/** A wired breaker is on and a spare one off, unless somebody threw it (`Rack.breakers`). */
export const breakerOn = (circuit: string, thrown?: Record<string, boolean>) => thrown?.[circuit] ?? !circuit.startsWith('spare:');
/** Puts every handle where the project says it is; true when one moved. */
export function applyBreakers(registry: Registry, thrown: (rack: string) => Record<string, boolean> | undefined): boolean {
  let moved = false;
  for (const b of registry.breakers) {
    const on = breakerOn(b.circuit, thrown(b.rack));
    if (on === b.on || !b.mesh) continue;
    b.on = on; moved = true;
    b.mesh.setMatrixAt(b.at, leverMatrix(b));
    b.mesh.instanceMatrix.needsUpdate = true;
  }
  return moved;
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
    // light grey on purpose: the old near-black body vanished against the dark rack interior (RC18 F-03)
    pdu: mat('pdu-body', 0x8c9199, { roughness: 0.55, metalness: 0.35 }),
    velcro: mat('velcro-strap', 0x101010, { roughness: 0.9, metalness: 0.05 }),
    bezel: mat('server-bezel', 0x4a4a4e, { roughness: 0.55, metalness: 0.3 }),
    plugShell: mat('plug-housing', 0x121214, { roughness: 0.42, metalness: 0.18 }),
    plugClip: mat('plug-latch', 0xc9cdd4, { roughness: 0.32, metalness: 0.55 }),
    handle: mat('bay-handle', 0x76767c, { roughness: 0.4, metalness: 0.5 }),
    // printed plates (designation / breaker labels): flat, never given the brushed finish (it smeared them, RC19 R19-02)
    label: mat('plate-label', 0xd9d6cf, { roughness: 0.6, metalness: 0 }),
  };
  // media jackets/boots live in their own map: one entry per MEDIA key, so a
  // lookup by media string cannot collide with a named part material.
  const media: Record<string, { jk: THREE.MeshStandardMaterial; jkDim: THREE.MeshStandardMaterial; bt: THREE.MeshStandardMaterial }> = {};
  for (const [k, spec] of Object.entries(MEDIA)) {
    const jacket = mat('jacket-' + k, spec.jacket, { roughness: 0.6, metalness: 0, vertexColors: true }); // matte PVC/LSZH; vertex colours carry the boots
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
/** Opening (w, h) m of a Blender `port_NNN` socket by its extras type (same sizes as the hand anchor tables). */
const GLB_PORT_HOLE: Record<string, [number, number]> = {
  rj45: [0.0119, 0.0091], rj11: [0.0099, 0.0066], sfp: [0.0134, 0.0085], 'sfp+': [0.0134, 0.0085], sfp28: [0.0134, 0.0085],
  'lc-sfp': [0.0134, 0.0085], qsfp: [0.0184, 0.0086], qsfp28: [0.0184, 0.0086], osfp: [0.0229, 0.0095], 'sc-apc': [0.0098, 0.0098],
};
/** Model sockets that are never catalog network ports (USB, display, empty OCP bay, radio). */
export const NON_NETWORK_SOCKET = new Set(['usb-a', 'usb-c', 'mini-dp', 'ocp3-slot', 'radio']);

/** A rack server (or storage head) keeps its NICs on the rear I/O panel and drive bays on the front. */
const hasRearIo = (def: DeviceDef) => def.kind === 'server' && def.rackMounted !== false && def.ports > 0; // a UPS is a portless 'server'

/** Procedural rear I/O NIC cluster (LOM + OCP/PCIe ports): real connector pitch, one row (two past 8 ports), centred
 *  between the two rear PSU bays (|x| >= 0.077 m) and low on the panel, clear of the exhaust vents above. */
function rearPortLayout(def: DeviceDef, h: number) {
  const pitchOf = (t: PortType) => (t === 'qsfp28' ? 0.0195 : t === 'rj45' ? 0.0145 : 0.016);
  const flat = portGroupsOf(def).flatMap((g, gi) => Array.from({ length: g.count }, () => ({ t: g.type, gi })));
  const rows = flat.length > 8 ? 2 : 1, perRow = Math.ceil(flat.length / rows);
  const y0 = rows === 1 ? -h * 0.3 : Math.max(-h * 0.3, -h / 2 + 0.011);
  const out: ReturnType<typeof portLayout> = [];
  for (let r = 0; r < rows; r++) {
    const row = flat.slice(r * perRow, (r + 1) * perRow);
    const steps = row.map((p, k) => pitchOf(p.t) + (k && row[k - 1]!.gi !== p.gi ? 0.006 : 0)); // a gap between NIC cards
    let x = -steps.reduce((s, w) => s + w, 0) / 2;
    row.forEach((p, k) => {
      x += steps[k]!;
      out.push({
        i: r * perRow + k, ptype: p.t, row: r, bank: p.gi, x: x - pitchOf(p.t) / 2,
        y: rows === 1 ? y0 : y0 + (r === 0 ? 0.0045 : -0.0045), w: pitchOf(p.t) * 0.8,
      });
    });
  }
  return out;
}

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
    const twoRow = ((ptype === 'rj45' || ptype === 'qsfp28') && n >= 20) || (ptype === 'sfp28' && n >= 24) || (ptype === 'bay' && def.h >= 2);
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
        w: ptype === 'bay' ? Math.min(pitch * 0.78, 0.0135) : pitch * 0.93, // room for the opening, capped at its real size in portOpening()
      });
      i++;
    }
    x0 += groupW;
  }
  return out;
}

/** Front opening (w, h) of one port: aspect ratios follow the real connector families; `pw` is the layout pitch cap. */
function portOpening(ptype: PortType, pw: number, h: number): { w: number; h: number } {
  const geoms: Record<string, { w: number; h: number }> = {
    rj45: { w: Math.min(pw, 0.0119), h: Math.min(0.0092, h * 0.3) },
    sfp28: { w: Math.min(pw, 0.0139), h: 0.0089 },
    qsfp28: { w: Math.min(pw, 0.0187), h: 0.0089 },
    bay: { w: pw, h: h * 0.3 },
    lc: { w: Math.min(pw, 0.0128), h: 0.0094 },
    pon: { w: Math.min(pw, 0.0088), h: h * 0.16 },
    mpo: { w: Math.min(pw, 0.0135), h: 0.0078 },
    // RJ-11 6P voice jack — narrower/shorter than the 8P8C rj45 row
    // above by the real opening ratio (9.85/11.68 width, 6.60/8.75
    // height; see tools/blender/build_assets.py build_rj11_cage() for
    // the sourced numbers), so it reads as a visibly smaller connector
    // even in the pre-asset-load fallback box.
    fxs: { w: Math.min(pw, 0.0099), h: 0.0068 },
  };
  return geoms[ptype] ?? { w: pw, h: h * 0.28 };
}

/** From this weight a unit needs support rails and a place near the bottom of the rack. */
export const HEAVY_KG = 20;
const PORT_RECESS = 0.013;
/** Centreline of the vertical PDUs from the cabinet's side: inboard of the rear posts, whose inner edge is 50 mm in. */
export const PDU_INSET = 0.078;
/** Middle of the vertical cable manager: in from the side of the rack, and back from its front (45 x 107 mm between rail and side panel). */
const SIDE_LANE = 0.0325, LANE_BACK = 0.139;

/** Sheet-metal box whose front and rear faces sit back behind the face plates, so an opening in a plate has depth behind it. */
function recessedBody(w: number, h: number, depth: number): THREE.BufferGeometry {
  const t = 0.0012, r = Math.min(PORT_RECESS, depth * 0.2), inner = new THREE.BoxGeometry(w, h, depth - 2 * r);
  const rims = [-1, 1].flatMap((s) => {
    const z = s * (depth / 2 - r / 2), d = r;
    return [
      new THREE.BoxGeometry(w, t, d).translate(0, h / 2 - t / 2, z), new THREE.BoxGeometry(w, t, d).translate(0, -h / 2 + t / 2, z),
      new THREE.BoxGeometry(t, h, d).translate(w / 2 - t / 2, 0, z), new THREE.BoxGeometry(t, h, d).translate(-w / 2 + t / 2, 0, z),
    ];
  });
  const merged = mergeGeometries([inner, ...rims], false)!;
  [inner, ...rims].forEach((g) => g.dispose());
  return merged;
}

/** Face plate (facing +z) with real rectangular openings; UVs span the whole plate like a box face's. */
function plateGeometry(w: number, h: number, holes: readonly { x: number; y: number; w: number; h: number }[]): THREE.BufferGeometry {
  const rect = (path: THREE.Path, x: number, y: number, hw: number, hh: number) =>
    path.moveTo(x - hw, y - hh).lineTo(x + hw, y - hh).lineTo(x + hw, y + hh).lineTo(x - hw, y + hh).closePath();
  const shape = new THREE.Shape();
  rect(shape, 0, 0, w / 2, h / 2);
  for (const o of holes) {
    const hole = new THREE.Path();
    rect(hole, o.x, o.y, o.w / 2, o.h / 2);
    shape.holes.push(hole);
  }
  const g = new THREE.ShapeGeometry(shape);
  const p = g.getAttribute('position'), uv = g.getAttribute('uv');
  for (let i = 0; i < p.count; i++) uv.setXY(i, p.getX(i) / w + 0.5, p.getY(i) / h + 0.5);
  // 3 mm folded edge back to the body
  const edge = (ew: number, eh: number, x: number, y: number) => {
    const e = new THREE.BoxGeometry(ew, eh, 0.003).translate(x, y, -0.0016), euv = e.getAttribute('uv');
    for (let i = 0; i < euv.count; i++) euv.setXY(i, 0.004, 0.5);
    return e;
  };
  const parts = [g, edge(w, 0.0008, 0, h / 2 - 0.0004), edge(w, 0.0008, 0, -h / 2 + 0.0004), edge(0.0008, h, w / 2 - 0.0004, 0), edge(0.0008, h, -w / 2 + 0.0004, 0)];
  const merged = mergeGeometries(parts, false)!;
  parts.forEach((e) => e.dispose());
  return merged;
}

function themeRgba(cssVar: string, alpha: number, fallback = '148,163,184'): string {
  const triplet = typeof document !== 'undefined'
    ? getComputedStyle(document.documentElement).getPropertyValue(cssVar).trim()
    : '';
  return `rgba(${(triplet || fallback).replace(/\s+/g, ',')},${alpha})`;
}

function faceTexture(def: DeviceDef, rear: boolean) {
  const uPx = 96;
  // RC19 R19-02: the canvas is painted in a 1024 x (96 per U) logical space but rasterised 2x (1x for very tall chassis) so
  // port numbers and brand text stay legible at rack zoom; all geometry below uses the logical W/H.
  const SS = def.h > 8 ? 1 : 2;
  const W = 1024, H = uPx * def.h;
  const cvs = document.createElement('canvas');
  cvs.width = W * SS;
  cvs.height = H * SS;
  const ctx = cvs.getContext('2d')!;
  ctx.scale(SS, SS);
  const pale = def.kind === 'patch' || def.kind === 'odf' || def.kind === 'duct';
  const base = pale ? '#8C8C90' : def.chassis === 0xe6e3db ? '#D8D5CD' : '#2A2A2C';
  const ink = pale || def.chassis === 0xe6e3db ? 'rgba(20,20,19,0.75)' : 'rgba(250,249,245,0.62)';
  ctx.fillStyle = base;
  ctx.fillRect(0, 0, W, H);
  // brushed horizontal grain
  for (let y = 0; y < H; y += 3) {
    ctx.fillStyle = 'rgba(255,255,255,' + (y % 6 ? 0.012 : 0.028) + ')';
    ctx.fillRect(0, y, W, 1.4);
  }
  const midY = H / 2;
  if (rear) {
    // exhaust honeycomb + PSU bays
    ctx.fillStyle = 'rgba(0,0,0,0.55)';
    for (let x = 210; x < 700; x += 13) {
      for (let y = 16; y < H - 16; y += 13) {
        ctx.beginPath();
        ctx.arc(x + (Math.floor(y / 13) % 2 ? 6 : 0), y, 4.1, 0, 7);
        ctx.fill();
      }
    }
    ctx.strokeStyle = 'rgba(0,0,0,0.5)';
    ctx.lineWidth = 2;
    ctx.strokeRect(720, 12, 260, H - 24);
    ctx.fillStyle = ink;
    ctx.font = '600 20px monospace';
    ctx.fillText('PSU 1', 742, 40);
  } else {
    if (def.chassisAsset === 'chassis-cisco-asr9006') {
      // Figure 19 front order, top to bottom: two fan trays, LC3..LC0,
      // RSP1/RSP0, then the four-module power shelf.
      const left = 112, right = 912, cardH = H * 0.085;
      const cards = [
        ['SLOT 5 / LC3', 'FILLER'], ['SLOT 4 / LC2', 'FILLER'], ['SLOT 3 / LC1', 'FILLER'],
        ['SLOT 2 / LC0', 'A9K-24X10GE-1G-SE'], ['SLOT 1 / RSP1', 'A9K-RSP5-SE'],
        ['SLOT 0 / RSP0', 'A9K-RSP5-SE'],
      ] as const;
      const firstY = H * 0.34;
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
      for (const x of [W * 0.29, W * 0.55]) {
        ctx.fillStyle = 'rgba(8,9,10,0.8)';
        ctx.fillRect(x, H * 0.12, W * 0.18, H * 0.12);
        ctx.strokeStyle = 'rgba(245,245,240,0.38)';
        ctx.strokeRect(x, H * 0.12, W * 0.18, H * 0.12);
      }
      for (let bay = 0; bay < 4; bay++) {
        const bw = W * 0.16;
        ctx.fillStyle = 'rgba(8,9,10,0.78)';
        ctx.fillRect(112 + bay * (bw + 18), H * 0.91, bw, H * 0.06);
      }
      ctx.fillStyle = ink;
      ctx.font = '700 20px system-ui, sans-serif';
      ctx.fillText('CISCO', 112, 26);
      ctx.font = '600 16px monospace';
      ctx.fillText('ASR 9006', 220, 26);
      ctx.fillText('FAN TRAY A', W * 0.31, H * 0.105);
      ctx.fillText('FAN TRAY B', W * 0.57, H * 0.105);
      ctx.fillText('POWER', 112, H * 0.90);
    }
    // port field outlines: roughly where the 3D cages sit (decorative — the
    // real geometry in buildDevice()/portLayout() is the source of truth).
    // Walks the same left-to-right port groups so a multi-family device
    // (e.g. 48× RJ45 + 8× SFP+) doesn't paint one giant fake RJ45 block.
    const groups = portGroupsOf(def);
    const n = groups.reduce((s, gr) => s + gr.count, 0);
    const ma5800X7 = def.chassisAsset === 'chassis-huawei-ma5800-x7';
    if (ma5800X7) {
      // seven horizontal service-board cages (the 32-port row sits in the middle one), each a recessed slot with latches
      const pitch = H * 0.128, bayH = pitch - 8;
      for (let k = -3; k <= 3; k++) {
        const y0 = midY + k * pitch - bayH / 2;
        ctx.fillStyle = 'rgba(2,3,4,0.92)';
        ctx.fillRect(W * 0.095, y0, W * 0.81, bayH);
        ctx.strokeStyle = 'rgba(250,249,245,0.75)';
        ctx.lineWidth = 3;
        ctx.strokeRect(W * 0.095, y0, W * 0.81, bayH);
        ctx.fillStyle = 'rgba(250,249,245,0.4)';
        for (const lx of [W * 0.1, W * 0.893]) ctx.fillRect(lx, y0 + bayH * 0.3, 6, bayH * 0.4);
      }
    }
    if (hasRearIo(def)) {
      // front of a rack server: hot-swap 2.5-inch drive carriers; its NICs are on the rear I/O panel
      const bays = def.h >= 2 ? 12 : 10, x0 = W * 0.16, bw = (W * 0.7) / bays;
      for (let b = 0; b < bays; b++) {
        const x = x0 + b * bw;
        ctx.fillStyle = 'rgba(12,13,14,0.82)';
        ctx.fillRect(x + 3, H * 0.14, bw - 6, H * 0.72);
        ctx.strokeStyle = 'rgba(250,249,245,0.22)';
        ctx.lineWidth = 1.5;
        ctx.strokeRect(x + 3, H * 0.14, bw - 6, H * 0.72);
        ctx.fillStyle = 'rgba(250,249,245,0.35)';
        ctx.fillRect(x + bw * 0.3, H * 0.2, bw * 0.4, 3); // carrier release latch
        ctx.fillStyle = 'rgba(80,200,120,0.75)';
        ctx.fillRect(x + bw - 12, H * 0.78, 4, 4); // drive activity LED
      }
    } else if (n && !def.chassisAsset) {
      // RC22 F-09: each opening is painted exactly where portLayout() puts its 3D cage, at that cage's own size, so a
      // generic chassis reads as a real port field instead of a few wide black blocks.
      const panelW = def.rackMounted === false ? def.bodyWidthM ?? CHASSIS_BODY_W : PANEL_W, hM = def.h * U - 0.0015;
      const dense = n > 16;
      for (const p of portLayout(def, panelW)) {
        const o = portOpening(p.ptype, p.w, hM);
        const pw = (o.w / panelW) * W, ph = (o.h / hM) * H;
        const px = (p.x / panelW + 0.5) * W - pw / 2, py = (0.5 - p.y / hM) * H - ph / 2;
        ctx.fillStyle = 'rgba(0,0,0,0.85)';
        ctx.fillRect(px - 1, py - 1, pw + 2, ph + 2);
        ctx.strokeStyle = pale ? 'rgba(20,20,19,0.35)' : 'rgba(250,249,245,0.16)';
        ctx.lineWidth = 1.5;
        ctx.strokeRect(px - 3, py - 3, pw + 6, ph + 6);
        if (!dense || p.i % 2 === 0) {
          ctx.fillStyle = ink;
          ctx.font = '600 13px monospace';
          ctx.textAlign = 'center';
          ctx.fillText(String(p.i + 1), px + pw / 2, p.row === 0 && p.y > 0.004 ? py - 7 : py + ph + 13); // top row labels above
          ctx.textAlign = 'left';
        }
      }
    } else if (n && def.chassisAsset !== 'chassis-cisco-asr9006') {
      const usableTotal = W * 0.79;
      let x0 = W * 0.115;
      let i = 0;
      for (const grp of groups) {
        const gn = grp.count;
        const twoRow = grp.type === 'rj45' && gn >= 20;
        const rows = twoRow ? 2 : 1;
        const perRow = Math.ceil(gn / rows);
        const bankOf = grp.type === 'rj45' ? 6 : 4;
        const banks = Math.ceil(perRow / bankOf);
        const groupW = usableTotal * (gn / n);
        const gap = banks > 1 ? W * 0.0115 : 0;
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
      ctx.fillText(def.brand.toUpperCase(), 30, ma5800X7 ? uPx * 0.3 : midY - uPx * 0.1);
      ctx.font = '500 ' + Math.round(uPx * 0.15) + 'px monospace';
      ctx.fillText(def.model.replace(/^.*?(?= )/, '').trim() || def.model, ma5800X7 ? 190 : 30,
        ma5800X7 ? uPx * 0.3 : midY + uPx * 0.14);
    }
    if (def.kind === 'server') {
      // drive-bay carriers as artwork, not geometry
      const bays = def.h >= 2 ? 8 : 10;
      const bw = (W - 160) / bays;
      for (let i = 0; i < bays; i++) {
        const bx = 80 + i * bw;
        ctx.fillStyle = 'rgba(255,255,255,0.1)';
        ctx.fillRect(bx + 3, 14, bw - 8, H - 28);
        ctx.strokeStyle = 'rgba(0,0,0,0.45)';
        ctx.lineWidth = 2;
        ctx.strokeRect(bx + 3, 14, bw - 8, H - 28);
        ctx.fillStyle = 'rgba(0,0,0,0.35)';
        ctx.fillRect(bx + 7, 22, 7, H - 44);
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
      for (let x = 6; x < W - 6; x += dash + gap) {
        ctx.fillRect(x, 6, Math.min(dash, W - 6 - x), bw);
        ctx.fillRect(x, H - 6 - bw, Math.min(dash, W - 6 - x), bw);
      }
      for (let y = 6; y < H - 6; y += dash + gap) {
        ctx.fillRect(6, y, bw, Math.min(dash, H - 6 - y));
        ctx.fillRect(W - 6 - bw, y, bw, Math.min(dash, H - 6 - y));
      }
    }
  }
  const tex = new THREE.CanvasTexture(cvs);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 16;
  return tex;
}

/* ─── Rack power cords ───────────────────────────────────────────────────── */

/** Round every interior corner of `pts` with a circular fillet of radius `r`.
 *  Returns the dense path, or null when a leg is too short to hold both
 *  neighbouring tangent lengths (a fillet that small would break `r`). */
/** True when every interior corner of `pts` can take a radius-`r` fillet (filletPolyline's own leg check, no arcs built). */
export function filletFits(pts: THREE.Vector3[], r: number | readonly number[]): boolean {
  let prevTl = 0;
  for (let i = 1; i < pts.length; i++) {
    const leg = pts[i]!.distanceTo(pts[i - 1]!);
    let tl = 0;
    if (i < pts.length - 1) {
      const d1 = pts[i]!.clone().sub(pts[i - 1]!).normalize(), d2 = pts[i + 1]!.clone().sub(pts[i]!).normalize();
      tl = (typeof r === 'number' ? r : r[i]!) * Math.tan(Math.acos(THREE.MathUtils.clamp(d1.dot(d2), -1, 1)) / 2);
    }
    if (prevTl + tl > leg + 1e-9) return false;
    prevTl = tl;
  }
  return true;
}

/** Exact circular arc (centre c, start radius vector -n, sweep theta in the d1/n plane) as a curve segment. */
class ArcCurve3 extends THREE.Curve<THREE.Vector3> {
  constructor(private c: THREE.Vector3, private n: THREE.Vector3, private d1: THREE.Vector3, private r: number, private theta: number) { super(); }
  override getPoint(t: number, out = new THREE.Vector3()) {
    const phi = this.theta * t;
    return out.copy(this.c).addScaledVector(this.n, -this.r * Math.cos(phi)).addScaledVector(this.d1, this.r * Math.sin(phi));
  }
  // an arc is even in its angle: its length and the point at any share of it need no sampling
  override getLength() { return this.r * this.theta; }
  override getPointAt(u: number, out = new THREE.Vector3()) { return this.getPoint(u, out); }
}
/** A straight piece; three.js samples even these 200 times to learn their length. */
class Straight extends THREE.LineCurve3 {
  override getLength() { return this.v1.distanceTo(this.v2); }
}

/** filletPolyline as a curve: straight legs plus exact arcs (few segments, true radius when sampled), or null. */
/** A straight run of a real, flexible lead: it leaves and enters its corners straight (sin^2 has no slope at the ends) and
 *  bows by `bow` in the middle. */
class SlackRun extends THREE.Curve<THREE.Vector3> {
  constructor(private a: THREE.Vector3, private b: THREE.Vector3, private bow: THREE.Vector3) { super(); }
  override getPoint(t: number, target = new THREE.Vector3()) {
    return target.lerpVectors(this.a, this.b, t).addScaledVector(this.bow, Math.sin(Math.PI * t) ** 2);
  }
}

/** Long straight runs sag under their own weight (level) or wander a few mm (vertical), each cable its own way, so a dressed
 *  bundle looks laid by hand, not extruded. Geometry only: same segment count, same draw calls. Runs above `restY` lie on the
 *  tray and stay flat. */
/** How far behind the wall the pipe that takes the provider lines down stands, metres. */
const WALL_PIPE = 0.2;

function relaxRuns(path: THREE.CurvePath<THREE.Vector3>, restY: number) {
  const curves = path.curves as THREE.Curve<THREE.Vector3>[];
  const first = (curves[0] as THREE.LineCurve3).v1 ?? curves[0]!.getPoint(0);
  const seed = Math.abs(Math.sin(first.x * 911.7 + first.y * 353.3 + first.z * 127.1) * 43758.5453) % 1; // stable per port
  curves.forEach((c, i) => {
    if (!(c instanceof THREE.LineCurve3) || Math.min(c.v1.y, c.v2.y) > restY) return;
    const len = c.v1.distanceTo(c.v2), level = Math.hypot(c.v1.x - c.v2.x, c.v1.z - c.v2.z) / len;
    if (len < 0.1) return;
    const wander = (((seed * 7.3 + i * 0.37) % 1) - 0.5) * 2 * Math.min(0.0025, len * 0.01);
    // a run across the front faceplates bows toward the viewer instead: sagging would cover the ports below it (F-08)
    const front = c.v1.z > 0 && Math.abs(c.v1.x - c.v2.x) > Math.abs(c.v1.z - c.v2.z);
    curves[i] = new SlackRun(c.v1, c.v2, level > 0.7 && front
      ? new THREE.Vector3(0, 0, Math.min(0.006, len * 0.025) * (0.3 + 0.7 * seed))
      : level > 0.7 ? new THREE.Vector3(0, -Math.min(0.009, len * 0.035) * (0.6 + 0.4 * seed), 0)
      : new THREE.Vector3(wander * 0.12, 0, Math.min(0.0004, len * 0.012) * seed)); // a strapped bundle keeps its cords together
  });
  return path;
}

/** Every corner opened up as far as its legs allow (between `r` and `max`), all growing together so neighbours share the room. */
function easedRadii(pts: THREE.Vector3[], r: number, max: number, yMax: number, over = Infinity): number[] {
  const radii = pts.map(() => r);
  const leg = pts.map((p, i) => (i ? p.distanceTo(pts[i - 1]!) : 0));
  const k = pts.map((p, i) => (i && i < pts.length - 1
    ? Math.tan(p.clone().sub(pts[i - 1]!).angleTo(pts[i + 1]!.clone().sub(p)) / 2) : 0)); // tangent length per unit radius
  for (let round = 0; round < 12; round++) {
    for (let i = 1; i < pts.length - 1; i++) {
      const crest = pts[i]!.y > over; // over the tray rail it lies on a drop-out plate: a wide, easy curve
      if (pts[i]!.y > yMax && !crest) continue; // the climb through the roof stays plumb
      const wide = Math.min(crest ? 0.1 : max, radii[i]! * 1.15);
      if (radii[i - 1]! * k[i - 1]! + wide * k[i]! <= leg[i]! && wide * k[i]! + radii[i + 1]! * k[i + 1]! <= leg[i + 1]!) radii[i] = wide;
    }
  }
  return radii;
}

export function filletPath(pts: THREE.Vector3[], radii: number | readonly number[]): THREE.CurvePath<THREE.Vector3> | null {
  if (!filletFits(pts, radii)) return null;
  const path = new THREE.CurvePath<THREE.Vector3>();
  let from = pts[0]!.clone();
  for (let i = 1; i < pts.length - 1; i++) {
    const d1 = pts[i]!.clone().sub(pts[i - 1]!).normalize(), d2 = pts[i + 1]!.clone().sub(pts[i]!).normalize();
    const theta = Math.acos(THREE.MathUtils.clamp(d1.dot(d2), -1, 1));
    if (theta < 1e-4) continue;
    const r = typeof radii === 'number' ? radii : radii[i]!;
    const t1 = pts[i]!.clone().addScaledVector(d1, -r * Math.tan(theta / 2));
    const n = d2.clone().addScaledVector(d1, -d1.dot(d2)).normalize();
    if (from.distanceToSquared(t1) > 1e-12) path.add(new Straight(from, t1));
    const arc = new ArcCurve3(t1.clone().addScaledVector(n, r), n, d1, r, theta);
    path.add(arc);
    from = arc.getPoint(1);
  }
  path.add(new Straight(from, pts[pts.length - 1]!.clone()));
  return path;
}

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

/** Duplex fibre patch cords are a zip cord: two 2.0 mm legs side by side, not one round tube. */
/** Boot colour relative to the jacket colour the cable's material already carries. */
const tintOver = (boot: number, jacket: number): [number, number, number] => {
  const a = new THREE.Color(boot), b = new THREE.Color(jacket);
  return [a.r / Math.max(0.004, b.r), a.g / Math.max(0.004, b.g), a.b / Math.max(0.004, b.b)];
};
const ZIP_CORD = new Set(['os2', 'os2apc', 'om3', 'om4', 'om5']);

/** Taubin smoothing of the points `from`..`to`: takes the ripple out without shrinking the bends. */
function even(pts: THREE.Vector3[], from: number, to: number, rounds: number) {
  let was = new Float64Array(pts.length * 3), now = new Float64Array(pts.length * 3);
  pts.forEach((p, i) => p.toArray(now, i * 3));
  for (let round = 0; round < rounds; round++) {
    const f = round % 2 ? -0.53 : 0.5;
    [was, now] = [now, was];
    now.set(was);
    for (let i = from * 3; i < (to + 1) * 3; i++) now[i] = was[i]! + f * ((was[i - 3]! + was[i + 3]!) / 2 - was[i]!);
  }
  for (let i = from; i <= to; i++) pts[i]!.fromArray(now, i * 3);
}
/** The drawn line with the movement of its nodes on top, spread by a cubic B-spline: what did not move keeps its exact shape. */
function moved(laid: readonly THREE.Vector3[], nodes: readonly THREE.Vector3[]): THREE.Vector3[] {
  const n = nodes.length - 1, by = evenly(laid, n).out.map((p, i) => nodes[i]!.clone().sub(p)), fine = evenly(laid, Math.max(12, Math.ceil(evenly(laid, 1).total / 0.004))).out;
  return fine.map((p, i) => {
    if (!i || i === fine.length - 1) return p; // a plug stays in its socket
    const t = (i / (fine.length - 1)) * n, a = Math.min(n - 1, Math.floor(t)), f = t - a, g = 1 - f, w = [g * g * g, 3 * f * f * f - 6 * f * f + 4, -3 * f * f * f + 3 * f * f + 3 * f + 1, f * f * f];
    w.forEach((k, o) => p.addScaledVector(by[Math.min(n, Math.max(0, a - 1 + o))]!, k / 6));
    return p;
  });
}
/** Every 4 mm along a coarser line, without the ripple between its points; the plugs keep their straight start. */
function finely(pts: readonly THREE.Vector3[]): THREE.Vector3[] {
  const lead = (a: THREE.Vector3, b: THREE.Vector3) => [0.25, 0.5, 0.75].map((t) => a.clone().lerp(b, t));
  const fine = new THREE.CatmullRomCurve3([pts[0]!, ...lead(pts[0]!, pts[1]!), ...pts.slice(1, -1), ...lead(pts.at(-2)!, pts.at(-1)!), pts.at(-1)!], false, 'centripetal');
  fine.arcLengthDivisions = pts.length * 8;
  const out = fine.getSpacedPoints(Math.max(12, Math.ceil(fine.getLength() / 0.004)));
  even(out, 5, out.length - 6, 24);
  return out;
}
/** Rest shapes of hanging leads by everything that shapes them, measured from the plug. */
const hungShapes = new Map<string, THREE.Vector3[]>();
const cordShapes = new Map<string, THREE.Vector3[]>();
/** Cords with a national plug are sold in these lengths (m), not cut to the rack. */
const MAINS_STOCK_M = [1, 1.8, 2.5, 3, 5];

/** Tightest turn (circumradius) along evenly spaced samples. */
function tightestBend(pts: THREE.Vector3[]): number {
  let min = Infinity;
  for (let i = 1; i < pts.length - 1; i++) {
    const a = pts[i - 1]!, b = pts[i]!, c = pts[i + 1]!;
    const area2 = b.clone().sub(a).cross(c.clone().sub(a)).length();
    if (area2 > 1e-12) min = Math.min(min, (a.distanceTo(b) * b.distanceTo(c) * c.distanceTo(a)) / (2 * area2));
  }
  return min;
}

/** Where a desk unit takes its adapter's plug, from the table its model is built with (metres, on its rear). */
function dcJack(chassis: string | undefined): { x: number; y: number } | undefined {
  const at = (BAYS as unknown as Record<string, Record<string, number[]>>)[chassis ?? '']?._dc;
  return at && { x: at[0]! / 1000, y: at[1]! / 1000 };
}

/** Cable ends by terminal: where the lead starts, `along` the way it leaves and `off` the panel; a two-pole plug holds both leads, `apart` each side of its middle. */
const DC_END: Record<TerminalFamily, { along: number; off: number; apart?: number }> = {
  'ferrule': { along: 0, off: -0.007 }, 'lug-ring': { along: 0.040, off: 0.006 }, 'lug-ring-small': { along: 0.028, off: 0.0031 }, 'lug-fork': { along: 0.028, off: 0.0031 },
  'lug-ring-90': { along: 0.010, off: 0.022 }, 'lug-two-hole-90': { along: 0.0195, off: 0.022 }, 'plug-epc': { along: 0, off: 0.0385, apart: 0.0054 }, 'plug-dc-inline': { along: 0, off: 0.0445, apart: 0.0065 }, 'plug-dc-dsub': { along: 0, off: 0.0400, apart: 0.0062 },
};
/** Distribution unit of a -48 V rack that has no plant of its own: a real 1U model, 65 mm deep, so it fits on the rear rails. */
export const REAR_DC: ChassisFamily = 'chassis-huawei-dcdu-12b';
const DCDU_DEPTH = 0.065;
/** Its outer breakers stay free: a lead from the lane beside them would have to turn too sharply. */
const DC_PER_SIDE = 4;
/** Where the DC leads climb: between the rear rail and the power strip, 27 mm deep. `x` from the middle of the rack to the outer edge, `z` from its rear. */
const DC_LANE = { x: 0.2475, z: 0.1415 };
export const hasOwnPlant = (devices: readonly DeviceDef[]) => devices.some((d) => d.chassisAsset && ['rectifier', 'distribution'].includes(DC_TERMINALS[d.chassisAsset]?.role ?? ''));
/** Rack position of each of these units: y in the middle of its U, z of its front, which looks to the rear. */
export function rearDcUnits(rack: { devices: readonly DeviceDef[]; powerDomain?: RackPowerDomain } | undefined, size: { d: number; h: number; u: number }): { y: number; z: number; side: 'A' | 'B' }[] {
  if (!rack || (rack.powerDomain ?? 'ac') === 'ac' || hasOwnPlant(rack.devices)) return [];
  const loads = { A: 0, B: 0 };
  for (const d of rack.devices) for (const i of powerInletsForDevice(d)) if (i.domain === 'dc') loads[i.side ?? 'A']++;
  // A and B never share a unit: each has one input. B on top, so the leads to it pass the other's studs on the far side
  const need = { A: Math.ceil(loads.A / DC_PER_SIDE), B: Math.ceil(loads.B / DC_PER_SIDE) }, sides = Array.from({ length: Math.max(need.A, need.B, 1) }, (_, i) => (['B', 'A'] as const).filter((q) => i < need[q])).flat();
  if (!sides.length) sides.push('A');
  const wanted = sides.length, out: { y: number; z: number; side: 'A' | 'B' }[] = [];
  const deep = (u: number) => rack.devices.some((d) => u >= d.u && u < d.u + d.h && (d.bodyDepthM ?? (d.kind === 'server' ? 0.72 : 0.42)) > size.d - 0.4);
  for (let u = size.u; u > 1 && out.length < wanted; u--) {
    if (deep(u)) continue;
    const [lo, hi] = rackUnitYRange(u, 1);
    out.push({ y: (lo + hi) / 2, z: -size.d / 2 + 0.165, side: sides[out.length]! });
    u -= sides.length > 2 ? 3 : 1; // the leads of side B hang in front of the half of the next unit that side A leaves free
  }
  return out;
}

/** One power cord the way a thick, springy cord lies: straight out of the inlet (-z) for the length of its plug, one long
 *  swing towards its PDU that hangs a little, and a round hook into the outlet from behind. `room` is how far it may hang.
 *  Where no such swing keeps the bend radius or clears the PDU's edges, it runs square through the lane at `sweepZ` instead.
 *  Everything lies at z <= inlet.z, i.e. behind the chassis rear face. */
export function powerCordCurve(
  inlet: THREE.Vector3, laneX: number, sweepZ: number, endZ: number, minBend: number, drop = 0, endY = inlet.y - drop, room = 0,
): THREE.CatmullRomCurve3 {
  const e = new THREE.Vector3(laneX, endY, endZ), body = new THREE.Vector3(inlet.x, inlet.y, inlet.z - 0.024);
  const depth = body.z - endZ, sag = drop + Math.min(room, body.distanceTo(e) * 0.09);
  // racks repeat: the same supply position towards the same outlet offset lies the same way
  const key = [laneX - inlet.x, endY - inlet.y, endZ - inlet.z, sweepZ - inlet.z, minBend, sag].map((v) => v.toFixed(4)).join();
  const at = (rel: readonly THREE.Vector3[]) => new THREE.CatmullRomCurve3(rel.map((p) => p.clone().add(inlet)), false, 'centripetal');
  const known = cordShapes.get(key);
  if (known) return at(known);
  // Hook: a quarter turn into the outlet from behind, entered from the supply's side, from above/below, or from in between.
  const dx = body.x - laneX, dy = body.y - endY, far = Math.hypot(dx, dy) || 1, turn = minBend * 1.28;
  let best: THREE.Vector3[] | null = null, bestBend = minBend * 1.05;
  search: for (const [ux, uy] of [[dx / far, dy / far], [Math.sign(dx) || 1, 0], [0, Math.sign(dy) || 1]] as const) {
    if (Math.abs(ux) < 0.6 && Math.abs(dx) > turn * 1.9) continue; // straight along the PDU only when there is no width beside it
    const m = new THREE.Vector3(laneX + ux * turn, endY + uy * turn, endZ - turn);
    const run = body.distanceTo(m);
    if ((m.x - body.x) * -ux + (m.y - body.y) * -uy < 0.012) continue; // the supply sits inside the hook
    const hook = new THREE.CubicBezierCurve3(m, new THREE.Vector3(m.x - ux * turn * 0.552, m.y - uy * turn * 0.552, m.z), new THREE.Vector3(laneX, endY, endZ - turn * 0.552), e);
    for (const out of [0.55, 0.8, 1, 0.35]) {
      for (const arrive of [0.35, 0.5, 0.22, 0.12]) {
        const swing = new THREE.CubicBezierCurve3(body, new THREE.Vector3(body.x, body.y, body.z - Math.max(0.04, depth * out)),
          new THREE.Vector3(m.x + ux * run * arrive, m.y + uy * run * arrive, m.z), m);
        const trace = (n: number) => {
          const pts = [...swing.getSpacedPoints(n), ...hook.getSpacedPoints(n / 4).slice(1)];
          for (let i = 1; i < n; i++) pts[i]!.y -= sag * Math.sin(Math.PI * (i / n)) ** 2;
          return pts;
        };
        const rough = trace(24);
        if (tightestBend(rough) <= bestBend || rough.some((p) => p.z < sweepZ - 0.028 || (Math.abs(p.x - laneX) < 0.031 && p.z > endZ + 0.0005)
          || (p.x - body.x) * Math.sign(dx) > 0.02)) continue;
        const pts = trace(96), bend = tightestBend(pts);
        if (bend > bestBend) { best = pts; bestBend = bend; }
        if (bend >= turn * 0.96) break search; // only the hook itself is this tight: as relaxed as it gets
      }
    }
  }
  if (best) {
    const rel = [inlet, new THREE.Vector3(inlet.x, inlet.y, inlet.z - 0.012), ...best].map((p) => p.clone().sub(inlet));
    if (cordShapes.size > 500) cordShapes.clear();
    cordShapes.set(key, rel);
    return at(rel);
  }
  const r = minBend * 1.12, y = inlet.y - drop; // margin over the spline estimate; 1.2 would not fit the 43 mm outlet leg
  const square = [inlet, new THREE.Vector3(inlet.x, y, sweepZ), new THREE.Vector3(laneX, endY, sweepZ), e];
  const pts: THREE.Vector3[] = [];
  (filletPolyline(square, r) ?? square).forEach((p, i, dense) => { // no span longer than 1.5 mm, so arcs keep their radius
    const q = dense[i - 1];
    if (q) for (let k = 1, n = Math.ceil(p.distanceTo(q) / 0.0015); k < n; k++) pts.push(q.clone().lerp(p, k / n));
    if (!q || p.distanceTo(q) > 1e-4) pts.push(p);
  });
  return new THREE.CatmullRomCurve3(pts, false, 'centripetal');
}

/** A cord where the usual swing is too tight or in the way: the shortest of many open loops between the same two plugs that `rate` finds nothing wrong with. */
function wideCord(from: THREE.Curve<THREE.Vector3>, minBend: number, rate: (c: THREE.Curve<THREE.Vector3>) => number): THREE.Curve<THREE.Vector3> {
  const a = from.getPointAt(0), b = from.getPointAt(1), out = from.getTangentAt(0), back = from.getTangentAt(1).negate(), body = a.clone().addScaledVector(out, 0.024), side = Math.sign(b.x - a.x) || 1;
  let best = from, least = Infinity;
  for (const h0 of [1.2, 1.8, 2.6, 4]) for (const h1 of [1.2, 1.8, 2.6, 4]) for (const fall of [0, 1, 2.2, 4, -1.5]) for (const wide of [0, 1.5, -1.5]) {
    const pull = new THREE.Vector3(-side * wide * minBend, -fall * minBend, 0), c = new THREE.CubicBezierCurve3(body, body.clone().addScaledVector(out, h0 * minBend), b.clone().addScaledVector(back, h1 * minBend).add(pull), b);
    const curve = new THREE.CatmullRomCurve3([a, a.clone().lerp(body, 0.5), ...c.getSpacedPoints(40)], false, 'centripetal'), score = Math.max(0.9, rate(curve)) + curve.getLength() * 0.15;
    if (score < least) { least = score; best = curve as THREE.Curve<THREE.Vector3>; }
  }
  return best;
}

/** Cord to an angled plug: out of the inlet, one swing, and into the plug's side from the direction `exit` its cord leaves it. */
function sideCordCurve(inlet: THREE.Vector3, end: THREE.Vector3, exit: THREE.Vector3, zMin: number, minBend: number, pdu: { x: number; z: number },
  chassis: readonly { lo: number; hi: number; z: number; x: number; /** Half its width, when it is not a 19-inch body. */ half?: number }[] = [], hang = true, plug = 0.024): THREE.CatmullRomCurve3 {
  // a shallow unit's cord must not hang into the deeper unit below it
  const near = chassis.filter((c) => c.hi > Math.min(inlet.y, end.y) - 0.5 && c.lo < Math.max(inlet.y, end.y) + 0.1);
  const hits = (pts: readonly THREE.Vector3[]) => near.some((c) => pts.some((p) => p.y > c.lo - 0.004 && p.y < c.hi + 0.004 && p.z > c.z - 0.004 && Math.abs(p.x - c.x) < (c.half ?? 0.226)));
  const key = [plug, ...near.flatMap((c) => [c.lo - inlet.y, c.hi - inlet.y, c.z - inlet.z, c.x - inlet.x, c.half ?? 0].map((v) => v.toFixed(3))), 'side', ...end.clone().sub(inlet).toArray(), exit.x, exit.y, zMin - inlet.z, minBend].map((v) => (typeof v === 'number' ? v.toFixed(4) : v)).join();
  const at = (rel: readonly THREE.Vector3[]) => new THREE.CatmullRomCurve3(rel.map((p) => p.clone().add(inlet)), false, 'centripetal');
  const known = cordShapes.get(key);
  if (known) return at(known);
  const body = new THREE.Vector3(inlet.x, inlet.y, inlet.z - plug), depth = Math.max(0.05, body.z - end.z), span = body.distanceTo(end);
  const sx = Math.sign(end.x - body.x) || 1;
  const inPdu = (p: THREE.Vector3) => Math.abs(p.x - pdu.x) < 0.03 && p.z > pdu.z && p.z < pdu.z + 0.056;
  let best: THREE.Vector3[] = [body, end], score = -Infinity;
  for (const droop of [0.05, 0.02, 0]) { // hanging free, or flatter where a shelf is right below
    if (score > -Infinity) break;
    for (const out of [0.6, 0.85, 0.4, 1.1]) {
      for (const back of [0.35, 0.5, 0.22, 0.75, 0.12]) {
        const swing = new THREE.CubicBezierCurve3(body, new THREE.Vector3(body.x, body.y, body.z - Math.max(0.045, depth * out)),
          end.clone().addScaledVector(exit, Math.max(0.05, span * back)), end);
        const trace = (n: number) => swing.getSpacedPoints(n).map((p, i) => p.setY(p.y - span * droop * Math.sin((Math.PI * i) / n) ** 2));
        const rough = trace(24);
        if (rough.some((p, i) => p.z < zMin || (i < 23 && inPdu(p))) || hits(rough)) continue;
        const bend = tightestBend(rough); // past three times what it needs a wider bend is no nicer, a shorter cord that hangs less is
        const s = Math.min(bend, minBend * 2.2) - swing.getLength() * 0.3 - Math.max(0, Math.min(inlet.y, end.y) - Math.min(...rough.map((p) => p.y))) * 0.6
          - Math.max(0, Math.min(sx * inlet.x, sx * end.x) - Math.min(...rough.map((p) => sx * p.x))) * 2; // nor does it swing out into the middle of the rack
        if (s > score) { best = trace(72); score = s; }
        if (bend < minBend) score -= 0.02;
      }
    }
  }
  // it hangs a little; what is left of the length it is sold in is wound up beside the outlet (see spareCord)
  const lengthOf = (pts: THREE.Vector3[]) => pts.reduce((m, p, i) => (i ? m + p.distanceTo(pts[i - 1]!) : 0), 0);
  const own = lengthOf(best), goal = Math.min(own + 0.07, (MAINS_STOCK_M.find((m) => m >= own * 1.02) ?? own) - 0.02);
  let slack = best;
  const obstacles: Obstacle[] = [ // the units around it, and the PDU it plugs into
    ...near.map((c): Obstacle => ({ lo: [c.x - (c.half ?? 0.226), c.lo, c.z], hi: [c.x + (c.half ?? 0.226), c.hi, c.z + 1] })),
    { lo: [pdu.x - 0.028, -1, pdu.z], hi: [pdu.x + 0.028, 9, pdu.z + 0.055] }, { lo: [-99, -1, zMin - 1], hi: [99, 9, zMin] },
  ];
  for (const f of hang ? [1, 0.5, 0.2] : []) { // hang it by its real weight and stiffness; less slack when that would kink it
    const sim = settleCable({ start: best, lengthM: own + (goal - own) * f, body: CABLE_BODIES.pwrA!, held: (i, n) => i < 2 || i > n - 2, obstacles, nodes: 40 }, 160);
    const next = new THREE.CatmullRomCurve3(sim, false, 'centripetal').getSpacedPoints(96);
    if (tightestBend(next) < minBend * 1.02 || next.some((p) => p.z < zMin || inPdu(p)) || hits(next)) continue;
    slack = next;
    break;
  }
  const rel = [inlet, new THREE.Vector3(inlet.x, inlet.y, inlet.z - 0.012), ...slack].map((p) => p.clone().sub(inlet));
  if (cordShapes.size > 500) cordShapes.clear();
  cordShapes.set(key, rel);
  return at(rel);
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

/** PSU inlets for legacy fixtures: real DeviceDefs carry the adapter-resolved
 *  list; only incomplete fixture data falls back to the old count heuristic. */
export function powerInletsForDevice(def: DeviceDef): PowerInletDef[] {
  if (def.powerInlets !== undefined) return def.powerInlets;
  if (!['server', 'switch', 'fw', 'olt'].includes(def.kind)) return [];
  const count = def.kind === 'server' || def.h >= 2 ? 2 : 1;
  return Array.from({ length: count }, (_, i) => ({
    slotId: `psu${i + 1}`,
    domain: 'ac' as const,
    inletType: def.powerInlet === 'c20' ? 'iec-c20' as const : 'iec-c14' as const,
    side: count > 1 ? (i === 0 ? 'A' as const : 'B' as const) : 'A' as const,
    inferred: true,
  }));
}

/** Where the model itself takes the cord of a supply: its node, null when it has fewer inlets than the pack supplies (a UPS has one, so it
 *  gets one cord), undefined when it draws none of this kind. */
function ownInlet(model: THREE.Object3D | undefined, inlet: PowerInletDef, i: number): THREE.Object3D | null | undefined {
  const first = model?.getObjectByName('inlet_1'), type = first?.userData.type as string | undefined;
  if (!first || (type && type.startsWith('dc') !== (inlet.domain === 'dc'))) return undefined;
  return model!.getObjectByName(`inlet_${/\d+$/.exec(inlet.slotId)?.[0] ?? i + 1}`) ?? null;
}

function powerInletSlots(def: DeviceDef, panelW: number, h: number) {
  const inlets = powerInletsForDevice(def);
  return inlets.map((inlet, i) => {
    const sameSide = inlets.filter((x) => (x.side ?? 'A') === (inlet.side ?? 'A'));
    const rank = sameSide.indexOf(inlet);
    return {
      inlet,
      // Keep enough horizontal run for the cable's bend radius between the
      // PSU inlet and the rear 0U channel; the PSU bodies still clear centre.
      x: (inlet.side === 'B' ? -1 : 1) * Math.min(0.125, panelW / 2 - 0.062),
      y: sameSide.length > 1 ? (rank - (sameSide.length - 1) / 2) * h * 0.42 : 0,
      index: i,
    };
  });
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
  /** Effective electrical domain. Missing keeps the legacy AC default. */
  powerDomain?: RackPowerDomain;
  /** Name on the labels. */
  name?: string;
  /** What its -48 V devices draw together at most, W; null = not published for one of them. */
  dcLoadW?: number | null;
  /** Mains outlets of the rack's PDUs (the site's national standard); omitted = IEC C13/C19 rack PDUs. */
  outletStandard?: OutletStandard;
  /** Id of the row in `room.rows` it stands in; unknown or omitted = the first. */
  row?: string | null;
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
  /** false: cables keep the line they were routed on instead of hanging by their weight. */
  gravity?: boolean;
  /** Room round the row: size, walls and free-standing equipment. */
  room?: SiteRoom | null;
  /** What hangs on the ceiling and the walls of `room`, by `room.mounts`. */
  mounted?: readonly MountedDevice[];
  /** Raised floor of 600 mm tiles under the row, perforated ones in the cold aisle. */
  floor?: boolean;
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
  /** What moves when another row is looked at: floor, walls, equipment and rows. The root itself while there is one row. */
  hall: THREE.Group;
  /** Rows as they stand in the room, only when there is more than the one in the middle. */
  rows?: { id: string; z: number; turn: 0 | 180; w: number; d: number }[];
  /** Puts row ``i`` at the origin facing +z, or with null the middle of the room; returns how the world moved. */
  stand?: (i: number | null) => THREE.Matrix4;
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
    if ((rack.powerDomain ?? 'ac') !== 'dc') {
      if (rack.devices.some((d) => d.powerInlets?.some((i) => i.adapter))) { result.add('adapter-wall'); result.add('plug-dc-barrel'); }
      const std = rack.outletStandard ?? 'iec';
      if (std === 'iec') { result.add('outlet-iec-c13'); result.add('outlet-iec-c19'); } else { result.add(`outlet-${std}`); result.add(`plug-${std}`); }
    }
    if ((rack.powerDomain ?? 'ac') !== 'ac') for (const f of [...Object.keys(DC_END) as TerminalFamily[], 'mcb-bridge' as const, 'mcb-lever' as const]) result.add(f);
    for (const device of rack.devices) {
      devices.set(device.id, device);
      if (device.chassisAsset && DC_TERMINALS[device.chassisAsset]?.role === 'battery') result.add('plug-battery');
      for (const { part } of device.optics ?? []) {
        const family = opticFamily(part);
        if (family) result.add(family);
        if (family?.startsWith('qsfp-')) result.add('qsfp-pull-loop');
      }
      for (const inlet of powerInletsForDevice(device)) if (inlet.domain === 'ac') result.add(takesC19(inlet.inletType) ? 'iec-c19' : 'iec-c13');
      for (const group of portGroupsOf(device)) {
        if (group.type === 'sfp28') result.add('cage-sfp');
        if (group.type === 'qsfp28') result.add('cage-qsfp');
        if (group.type === 'fxs') result.add('cage-rj11');
        if (!device.chassisAsset && (group.type === 'rj45' || group.type === 'lc')) result.add(`jack-${group.type}`);
      }
    }
  }
  if (opts.structure) result.add(opts.structure.family);
  for (const item of opts.room?.items ?? []) {
    const asset = itemModel(item).asset;
    if (asset.startsWith('room-')) result.add(asset as RoomFamily);
  }
  const home = new Map(opts.racks.flatMap((r) => r.devices.map((d) => [d.id, r.key] as const)));
  if (opts.links.some((l) => home.get(l.a[0]) !== home.get(l.b[0]))) result.add('tray-dropout'); // something goes up to the tray
  if (opts.room?.mounts?.length) { result.add('j-hook'); result.add('wall-conduit'); }
  if (opts.room && opts.links.some((l) => l.outside)) { result.add('wall-entry'); result.add('wall-conduit'); }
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
      if (family && family !== 'mpo') result.add(opticFor(family, link.m));
      if (family === 'rj45' || family === 'sfp-rj45') { result.add('rj45'); result.add('rj45-hood'); }
      if (family === 'sfp-lc' || family === 'qsfp-lc') result.add('lc');
      if (family?.startsWith('qsfp-')) result.add('qsfp-pull-loop');
    });
  }
  return result;
}

/** Depth and mounting taken from the model that will be drawn, not from a guess per kind of device. */
function measured(def: DeviceDef): DeviceDef {
  const fit = railFit(def.chassisAsset, def.bodyDepthM);
  return fit ? { ...def, publishedDepthM: def.bodyDepthM, bodyDepthM: fit.depth, rackMounted: def.rackMounted !== false && fit.ears } : def;
}

/** Shared by the rows of a room while each is built as if it were alone. */
interface RowPart { instancer: DeviceInstancer; trayY: number; feeders: DcFeeder[]; /** Where this row's tray meets the one across the row ends. */ crossX?: number; /** How far it reaches to the riser of the cables to the ceiling. */ riserX?: number }
/** The -48 V feeders of a room, sized for the longest way through it: along both walls, and up and down two racks. */
const feedersOf = (input: BuildOptions, room: Pick<SiteRoom, 'width_m' | 'depth_m'> = { width_m: input.racks.length * 0.7 + 3, depth_m: 4.8 }) => dcFeeders(input.racks, (b) => {
  const own = b.devices.filter((d) => d.chassisAsset && DC_TERMINALS[d.chassisAsset]?.role === 'distribution');
  if (own.length) return own.map((_, i) => (i % 2 ? 'B' : 'A'));
  const s = deriveSpec(b.enclosure, b.ruHeight);
  return rearDcUnits(b, { d: s.d / 1000, h: s.h / 1000, u: s.u }).map((u) => u.side);
}, room.width_m + room.depth_m + 5);
const CROSS_UP = 0.12;
const rowPlace = (r: RoomRow) => new THREE.Matrix4().makeRotationY((r.turn * Math.PI) / 180).setPosition(0, 0, r.z);
const topOfRacks = (racks: readonly RackBay[]) => Math.max(...racks.map((b) => deriveSpec(b.enclosure, b.ruHeight).h)) / 1000 + 0.11;

/** Builds every row in a frame of its own and sets it in its place. Cables between rows, and to a provider, go up to one tray across the row ends. */
function buildRows(input: BuildOptions, room: SiteRoom, rows: readonly RoomRow[], instancer: DeviceInstancer) {
  const feeders = feedersOf(input, room);
  const racksOf = rows.map((_, i) => input.racks.filter((b) => Math.max(0, rows.findIndex((q) => q.id === b.row)) === i));
  const size = racksOf.map((racks, i) => {
    const specs = racks.map((b) => deriveSpec(b.enclosure, b.ruHeight));
    return { ...rows[i]!, w: specs.reduce((m, s) => m + (s.outer ?? s.w) / 1000 + 0.1, -0.1), d: Math.max(0, ...specs.map((s) => s.d / 1000)) };
  });
  const rowOf = new Map(racksOf.flatMap((racks, i) => racks.flatMap((b) => b.devices.map((d) => [d.id, i] as const))));
  const trayY = topOfRacks(input.racks), widest = Math.max(...size.map((s) => s.w)) / 2, wallZ = -Math.round(room.depth_m / 0.6) * 0.3;
  const crossX = Math.max(widest + 0.2, Math.min(widest + 0.4, room.width_m / 2 - 0.35));
  const lanes = { through: 0, between: 0 }, met: number[] = [];
  // providers' lines take the middle of the tray, where the hole in the wall is; the others lie right beside them as one
  // bundle, layer on layer
  const out = input.links.some((l) => l.outside);
  const spot = input.links.map((l) => {
    const a = rowOf.get(l.a[0]), b = rowOf.get(l.b[0]), through = !!l.outside && (a ?? b) !== undefined;
    if (!through && (a === undefined || b === undefined || a === b)) return undefined;
    const n = through ? lanes.through++ : lanes.between++, z = through ? wallZ : (size[a!]!.z + size[b!]!.z) / 2;
    met.push(z, ...[a, b].flatMap((r) => (r === undefined ? [] : size[r]!.z)));
    return { x: crossX + (through ? ((n % 5) - 2) * 0.012 : -(out ? 0.034 : 0.012) - (n % 11) * 0.0088), z, up: CROSS_UP + Math.floor(n / (through ? 5 : 11)) * 0.012, through };
  });
  const above = ceilingWays(input, room, size.map((s, i) => ({ half: s.w / 2, z: s.z, front: s.turn ? -1 : 1, sides: met.length ? [-1] : [-1, 1], has: (id: string) => rowOf.get(id) === i })), trayY);
  const halves = new Map<number, CableEntry>(), cables: CableEntry[] = [], cords: CableEntry[] = [], packets: Registry['packets'] = [], built: { root: THREE.Group; registry: Registry; row: number }[] = [];
  racksOf.forEach((racks, i) => {
    if (!racks.length) return;
    const row = rows[i]!, s = row.turn ? -1 : 1, own: number[] = [];
    const links = input.links.flatMap((l, k) => {
      if (rowOf.get(l.a[0]) !== i && rowOf.get(l.b[0]) !== i) return [];
      own.push(k);
      const way = above.ways.get(k);
      if (way) { // the same way, seen from this row
        const own = (p: THREE.Vector3) => new THREE.Vector3(p.x * s, p.y, (p.z - row.z) * s), flat = (p: { x: number; z: number }) => ({ x: p.x * s, z: (p.z - row.z) * s });
        return [{ ...l, cross: { x: 0, z: 0, up: 0, through: true, way: { ...way, riser: { ...flat(way.riser), out: (way.riser.out * s) as 1 | -1 }, points: way.points.map(flat), end: own(way.end), hooks: way.hooks.map(own) } } }];
      }
      const c = spot[k];
      return [c ? { ...l, cross: { ...c, x: c.x * s, z: (c.z - row.z) * s, before: halves.get(k)?.length } } : l];
    });
    const part = buildScene({ ...input, racks, links, room: null, floor: false, structure: null, outdoorNodes: [] }, { instancer, trayY, feeders, crossX: links.some((l) => l.cross && !l.cross.way) ? crossX * s : undefined, riserX: links.find((l) => l.cross?.way)?.cross?.way?.riser.x });
    part.root.name = 'row-' + row.id;
    rowPlace(row).decompose(part.root.position, part.root.quaternion, part.root.scale);
    for (const r of Object.values(part.registry.racks)) r.row = i;
    part.registry.floorEnds.forEach((p) => p.applyMatrix4(rowPlace(row)));
    const flipped = new Set<THREE.Curve<THREE.Vector3>>();
    part.registry.cables.forEach((c, n) => {
      const k = own[n], l = k === undefined ? undefined : input.links[k]!;
      if (k === undefined || !l) { cords.push(c); return; }
      if (!spot[k] || spot[k].through) { cables[k] = c; return; }
      if (rowOf.get(l.b[0]) === i) flipped.add(c.curve); // it was drawn from its b end
      const first = halves.get(k);
      if (!first) { halves.set(k, c); return; }
      // the two halves are one cable
      const stock = c.stockLengthM === undefined ? undefined : c.stockLengthM + first.length, length = first.length + c.length;
      const meta: CableMeta = { ...c.meta, name: `${l.a[0]}:${l.a[1]}→${l.b[0]}:${l.b[1]}`, devs: [l.a[0], l.b[0]], ends: [{ dev: l.a[0], port: l.a[1] }, { dev: l.b[0], port: l.b[1] }], stockLengthM: stock };
      const serviceLoops = [...first.serviceLoops, c.mesh, ...c.serviceLoops];
      for (const m of [first.mesh, ...serviceLoops]) m.userData.link = meta;
      cables[k] = { ...first, meta, length, routeM: length, serviceLoops, parts: [...first.parts, ...c.parts], stockLengthM: stock, excessLengthM: Math.max(0, (stock ?? length) - length) };
    });
    packets.push(...part.registry.packets.map((p) => (flipped.has(p.curve) ? { ...p, curve: { getPointAt: (u: number) => p.curve.getPointAt(1 - u) } as THREE.Curve<THREE.Vector3> } : p)));
    built.push({ root: part.root, registry: part.registry, row: i });
  });
  return {
    built, size, trayY, above, crossX, wallZ, packets, cables: [...cables.filter(Boolean), ...cords], leaves: lanes.through > 0,
    over: met.length ? [lanes.through ? wallZ : Math.min(...met) - 0.18, Math.max(...met) + 0.18] as const : null,
  };
}

export function buildScene(input: BuildOptions, part?: RowPart): BuiltScene {
  const plan = !part && input.room?.rows?.some((r, i) => i > 0 || r.z || r.turn) ? input.room.rows : null;
  const opts: BuildOptions = { ...input, links: plan ? [] : input.links, racks: plan ? [] : input.racks.map((b) => ({ ...b, devices: b.devices.map(measured) })) };
  const mats = makeMaterials();
  const registry: Registry = { cordParts: new Map(), floorEnds: new Map(), terminals: [], breakers: [],
    racks: {}, devices: {}, cables: [], fans: [], packets: [], labels: [], doors: [], disposables: [], fineDetail: [], coarseDetail: [],
    instancer: part?.instancer ?? new DeviceInstancer(),
  };
  const root = new THREE.Group();
  root.name = 'netgeo-physical-plant';
  const lines = plan && buildRows(input, input.room!, plan, registry.instancer), hall = lines ? new THREE.Group() : root;
  if (lines) {
    hall.name = 'hall';
    root.add(hall);
    registry.cables.push(...lines.cables);
    registry.packets.push(...lines.packets);
    for (const { root: row, registry: own } of lines.built) {
      hall.add(row);
      Object.assign(registry.racks, own.racks);
      Object.assign(registry.devices, own.devices);
      registry.terminals.push(...own.terminals);
      registry.breakers.push(...own.breakers);
      own.floorEnds.forEach((v, k) => registry.floorEnds.set(k, v));
      own.cordParts.forEach((v, k) => registry.cordParts.set(k, v));
      for (const list of ['fans', 'labels', 'doors', 'disposables', 'fineDetail', 'coarseDetail'] as const) (registry[list] as unknown[]).push(...own[list]);
    }
  }

  // NG-PH3D 3a: instance transforms for the Blender-authored rj45/lc boot
  // assets, collected while cables are built and flushed into one
  // InstancedMesh per family right before buildScene returns.
  const bootInstances: Record<BootFamily, {
    pos: THREE.Vector3; quat: THREE.Quaternion; color: THREE.Color; scale?: THREE.Vector3;
  }[]> = {
    rj45: [], lc: [], mpo: [], 'sfp-lc': [], 'sfp-lc-mm': [], 'qsfp-mpo-open': [], 'sfp-dac': [], 'sfp-rj45': [],
    'qsfp-dac': [], 'qsfp-lc': [], 'qsfp-mpo': [],
    'rj45-hood': [], 'qsfp-pull-loop': [], 'iec-c13': [], 'iec-c19': [],
  };
  const connectorLatchInstances: {
    pos: THREE.Vector3; quat: THREE.Quaternion; color: THREE.Color;
  }[] = [];

  // NG-PH3D 3b: same idea for the Blender-authored SFP/QSFP cage shells —
  // one InstancedMesh per family instead of a box (+ EMI lip) per port, so a
  // 48-port switch with 8 SFP+ uplinks costs one draw call for its cages,
  // not eight. `dev`/`port` ride along per-instance so click-to-patch
  // picking (Rack3DElevationPanel's raycaster) can resolve an InstancedMesh
  // hit's `instanceId` back to a real port — see the portMap stashed on the
  // flushed mesh below.
  const cageInstances: Record<CageFamily, { pos: THREE.Vector3; dev: string; port: number; rear?: boolean; scale?: THREE.Vector3 }[]> = {
    'cage-sfp': [], 'cage-qsfp': [], 'cage-rj11': [], 'jack-rj45': [], 'jack-lc': [],
  };
  const CAGE_FAM: Partial<Record<PortType, CageFamily>> = {
    sfp28: 'cage-sfp', qsfp28: 'cage-qsfp', fxs: 'cage-rj11', rj45: 'jack-rj45', lc: 'jack-lc',
  };
  const JACK_SIZE: Partial<Record<PortType, [number, number]>> = { rj45: [0.0119, 0.0092], lc: [0.0128, 0.0094] }; // as modelled
  // Every cage is authored with its length along local Y, origin at the
  // front mouth, body extending -Y into the chassis (build_assets.py header
  // comment). Devices always face +Z (portRefs sit in front of faceZ, see
  // devicePortWorld), so the same fixed rotation mounts every cage flush
  // with the faceplate — no per-port orientation needed.
  const CAGE_QUAT = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), new THREE.Vector3(0, 0, 1));
  const CAGE_QUAT_REAR = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), new THREE.Vector3(0, 0, -1));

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
  /** Mains outlet tiles and national plugs, one instanced mesh per model. */
  const mainsInstances: { cord?: string; fam: MainsFamily; pos: THREE.Vector3; quat: THREE.Quaternion; color?: number }[] = [];
  /** Orientation of a mains model: its +y (outlet: out of the face, plug: into the socket) along `axis`, its cord side along `up`. */
  const mainsQuat = (axis: THREE.Vector3, up: THREE.Vector3) => {
    const z = up.clone().negate();
    return new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().makeBasis(new THREE.Vector3().crossVectors(axis, z), axis, z));
  };
  /** Way an angled plug's cord leaves a rear PDU on side `sx`: Schuko diagonally down towards the rack centre, BS 1363 level. */
  const cordExit = (standard: OutletStandard, sx: number) => (standard === 'cee7'
    ? new THREE.Vector3(-sx * Math.SQRT1_2, -Math.SQRT1_2, 0) : new THREE.Vector3(-sx, 0, 0));
  /** The outlet tile's own upright: Schuko inserts are modelled 45 degrees off it. */
  const tileUp = (standard: OutletStandard, sx: number) => {
    const exit = cordExit(standard, sx);
    if (standard !== 'cee7') return exit;
    const out = new THREE.Vector3(0, 0, -1);
    return exit.clone().multiplyScalar(Math.SQRT1_2).addScaledVector(new THREE.Vector3().crossVectors(out, exit), Math.SQRT1_2);
  };
  /** Rear supplies drawn for models with a blank back: unit boxes, one instanced mesh for the whole scene. */
  const supplyParts: { pos: THREE.Vector3; scale: THREE.Vector3; color: number }[] = [];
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
  function buildRack(key: string, specKey: string, x: number, ruHeight?: number,
                     devices: readonly DeviceDef[] = [], powerDomain: RackPowerDomain = 'ac', outletStandard: OutletStandard = 'iec') {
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
    // placement is identical; PDU, vertical manager and cable routing below are unchanged. A rack of another
    // height is the same model with its tall parts cut to length (rackAssets.ts).
    const shell = getRackAsset(specKey, s.u)?.clone(true);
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
    // A front vertical manager sits just proud of the faceplates, behind the
    // closed front door. The old 115mm setback put it between the front rail
    // and device bodies, where there is no usable cable lane.
    let managers: number[] = [];
    const mgX = w / 2 - SIDE_LANE, mgZ = d / 2 - LANE_BACK;
    const ex = { x: w / 2 - 0.16, z: -d / 2 + 0.2, w: 0.24, d: 0.13 };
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
        for (const rz of [d / 2 - RAIL_FACE - 0.01, -d / 2 + 0.16]) {
          railGeos.push(boxGeo(0.022, railH, 0.02, sx * railX, 0.055 + railH / 2, rz));
        }
      }
      // zero-U accessory channels in the rear corners (PDU / organiser bays)
      for (const sx of [-1, 1]) {
        frameGeos.push(boxGeo(0.02, railH, 0.05, sx * (w / 2 - 0.012), 0.055 + railH / 2, -d / 2 + 0.095)); // beside the PDU, not in front of it
      }
      // top/bottom frame rails
      for (const sz of [-1, 1]) {
        for (const sy of [0.02, h - 0.02]) {
          frameGeos.push(boxGeo(w, 0.03, postD, 0, sy, sz * (d / 2 - postD / 2)));
        }
      }
      // roof + plinth + side panels
      // Two real rear-corner grommets. Build the slab as five rectangles so
      // both cut-outs remain open while the roof stays one merged material.
      const holeRear = ex.z - ex.d / 2, holeFront = ex.z + ex.d / 2;
      const innerL = -ex.x + ex.w / 2, innerR = ex.x - ex.w / 2;
      const outerL = -ex.x - ex.w / 2, outerR = ex.x + ex.w / 2;
      const parts: [number, number, number, number][] = [
        [w, d / 2 - holeFront, 0, (d / 2 + holeFront) / 2],
        [w, holeRear + d / 2, 0, (holeRear - d / 2) / 2],
        [innerR - innerL, ex.d, (innerL + innerR) / 2, ex.z],
        [outerL + w / 2, ex.d, (-w / 2 + outerL) / 2, ex.z],
        [w / 2 - outerR, ex.d, (outerR + w / 2) / 2, ex.z],
      ];
      for (const [pw, pd, px, pz] of parts) {
        if (pw <= 0.001 || pd <= 0.001) continue;
        frameGeos.push(boxGeo(pw, 0.02, pd, px, h + 0.01, pz));
      }
      for (const sz of [-1, 1]) {
        frameGeos.push(boxGeo(w, 0.035, 0.045, 0, -0.018, sz * (d / 2 - 0.03)));
      }
      // folded into the frame merge (same material): nameplate, plus 1U
      // horizontal cable managers in free U
      frameGeos.push(boxGeo(0.16, 0.02, 0.004, 0, h + 0.03, d / 2 - 0.02));
      const faceZ0 = d / 2 - 0.088;
      managers = pickManagerSlots(devices, s.u);
      for (const u of managers) frameGeos.push(...managerGeometry(u, PANEL_W - 0.016, faceZ0));
      g.add(mergeParts('rack-frame-merged', frameMat, frameGeos));
      g.add(mergeParts('rack-rails-merged', railMat, railGeos));
      // M6 screws (front) and cage nuts (behind the front rail), one merged draw
      const hw = mountHardware(devices.filter((dv) => dv.rackMounted !== false && dv.u >= 1 && dv.u + dv.h - 1 <= s.u)
        .map((dv) => ({ u: dv.u, h: dv.h, z: railFit(dv.chassisAsset, dv.publishedDepthM) ? d / 2 - EAR_FRONT + 0.0012 : undefined })), MOUNT_W, faceZ0 + 0.0035, d / 2 - RAIL_FACE - (shell ? 0.004 : 0.022));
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
    // Rear-side distribution follows the rack's electrical domain: two 0U AC PDUs (A at +x / B at -x), -48 V distribution units, or both.
    if (powerDomain === 'ac' || powerDomain === 'mixed') {
      const pduH = h * 0.78, pduBottom = h * 0.5 - pduH / 2;
      const pduBodies: THREE.BufferGeometry[] = [];
      const outletGeos: THREE.BufferGeometry[] = [];
      const outlets = pduOutlets(pduH, outletStandard);
      const tileOf = (kind: string) => (outletStandard === 'iec' ? `outlet-iec-${kind}` : `outlet-${outletStandard}`) as MainsFamily;
      const tiled = outlets.length > 0 && outlets.every((o) => getBootGeometry(tileOf(o.kind)));
      for (const sx of [1, -1]) {
        const px = sx * (w / 2 - PDU_INSET), face = -d / 2 + 0.075;
        if (!tiled) {
          pduBodies.push(boxGeo(0.052, pduH, 0.05, px, h * 0.5, face + 0.025));
          for (const o of outlets) outletGeos.push(boxGeo(o.w, o.h, 0.006, px, pduBottom + o.y, face));
          continue;
        }
        // modelled outlets: their recesses reach 18 mm into the housing, so its front is made of the outlet tiles themselves
        const shell = [boxGeo(0.052, pduH, 0.0314, px, h * 0.5, face + 0.0343)];
        for (const e of [-1, 1]) shell.push(boxGeo(0.0012, pduH, 0.0186, px + e * 0.0254, h * 0.5, face + 0.0093));
        let y = 0;
        const blank = (to: number) => { if (to - y > 0.0004) shell.push(boxGeo(0.0498, to - y, 0.0186, px, pduBottom + (y + to) / 2, face + 0.0095)); };
        for (const o of outlets) {
          const half = (outletStandard === 'iec' ? (o.kind === 'c19' ? 0.04 : 0.032) : OUTLET_STANDARDS[outletStandard].pitch) / 2;
          blank(o.y - half);
          y = o.y + half;
          mainsInstances.push({
            fam: tileOf(o.kind), pos: new THREE.Vector3(x + px, pduBottom + o.y, face),
            quat: mainsQuat(new THREE.Vector3(0, 0, -1), outletStandard === 'cee7' || outletStandard === 'bs1363' ? tileUp(outletStandard, sx) : new THREE.Vector3(0, 1, 0)),
          });
        }
        blank(pduH);
        pduBodies.push(mergeGeometries(shell, false)!);
        shell.forEach((g2) => g2.dispose());
      }
      g.add(mergeParts('pdu-vertical', mats.pdu, pduBodies));
      if (outletGeos.length) g.add(mergeParts('pdu-outlets-merged', mats.port, outletGeos));
      for (const sx of [1, -1]) { // feed-coloured end cap: A red at +x, B blue at -x
        const cap = box(0.058, 0.012, 0.056, mats.media[sx > 0 ? 'pwrA' : 'pwrB']!.bt, 'pdu-feed-cap-' + (sx > 0 ? 'a' : 'b'));
        cap.position.set(sx * (w / 2 - PDU_INSET), pduBottom + pduH + 0.006, -d / 2 + 0.1);
        g.add(cap);
      }
    }
    // -48 V: without a plant of its own the rack gets distribution units on its rear rails, above the power strips (see `rearUnits`)
    for (const at of rearDcUnits(input.racks.find((q) => q.key === key), { d, h, u: s.u })) {
      const unit = new THREE.Group();
      unit.name = 'dc-distribution-unit';
      unit.position.set(0, at.y, at.z);
      unit.rotation.y = Math.PI;
      const model = getVisualChassis(REAR_DC, true)?.clone(true);
      if (model) { model.position.z = -DCDU_DEPTH / 2; unit.add(model); }
      else { const body = box(0.442, U - 0.002, DCDU_DEPTH, mats.pdu, 'dc-distribution-body'); body.position.z = -DCDU_DEPTH / 2; unit.add(body); }
      g.add(unit);
    }
    if (!shell) {
      // Rear-corner brush grommets. Their central cable gap is sized for a
      // data-cord bundle; the old 3mm slit visually pinched every cable.
      const slots: [number, number, number, number][] = [
        [ex.w, ex.d, ex.x, ex.z],
        [ex.w, ex.d, -ex.x, ex.z],
      ];
      const bristleGeos: THREE.BufferGeometry[] = [];
      for (const [sw, sd, sx2, sz2] of slots) {
        const gap = 0.018;
        const n = Math.max(3, Math.round((sd - gap) / 0.012));
        for (const side of [-1, 1]) {
          for (let i = 0; i < n; i++) {
            const z = sz2 + side * (gap / 2 + 0.002 + i * ((sd - gap - 0.004) / Math.max(1, n - 1)));
            bristleGeos.push(boxGeo(Math.min(sw, w - 0.07), 0.012, 0.0028, sx2, h + 0.018, z));
          }
        }
        // Raised grommet cheeks frame the opening without covering it.
        bristleGeos.push(boxGeo(0.008, 0.012, sd, sx2 - sw / 2 + 0.004, h + 0.018, sz2));
        bristleGeos.push(boxGeo(0.008, 0.012, sd, sx2 + sw / 2 - 0.004, h + 0.018, sz2));
      }
      g.add(mergeParts('exit-brush-bristles-merged', mats.velcro, bristleGeos));
    }

    // vertical managers on both sides, in the 45 mm between the rail and the side panel behind the front post, 107 mm deep (APC AR7721)
    for (const sx of [-1, 1]) {
      const trough = box(0.0025, railTop - 0.1, 0.107, frameMat, 'manager-trough');
      trough.position.set(sx * (w / 2 - 0.0125), 0.075 + (railTop - 0.1) / 2, mgZ - 0.02);
      g.add(trough);
    }
    // NG-PH3D P4: up to ~20 ring+post pairs on a 42U rack (40 draws) for
    // parts nothing ever picks — merged per material (ring/post use
    // different geometry AND material, so two merges, not one).
    const ringGeos: THREE.BufferGeometry[] = [];
    const postGeos: THREE.BufferGeometry[] = [];
    for (let uu = 2; uu < s.u - 1; uu += 2) {
      const y = 0.055 + uu * U;
      for (const sx of [-1, 1]) {
        // a flat ring round the bundle, open towards the rail for a cable to slip in
        ringGeos.push(boxGeo(0.039, 0.006, 0.0025, sx * mgX, y, mgZ + 0.0265), boxGeo(0.039, 0.006, 0.0025, sx * mgX, y, mgZ - 0.0725), boxGeo(0.0025, 0.006, 0.07, sx * (mgX - 0.0195), y, mgZ - 0.0385));
        postGeos.push(boxGeo(0.0025, 0.02, 0.099, sx * (mgX + 0.0195), y, mgZ - 0.023));
      }
    }
    if (ringGeos.length) {
      g.add(mergeParts('manager-d-rings-merged', mats.handle, ringGeos));
      g.add(mergeParts('d-ring-posts-merged', frameMat, postGeos));
    }

    registry.racks[key] = { group: g, spec: s, specKey, w, d, h, x, managers };
    return g;
  }

  /* ─── Devices ─────────────────────────────────────────────────────────── */
  /** Real faceplates: RJ45 switches run two rows of 24 in banks of 6; patch
   *  panels run one row of 24 in two banks of 12; SFP cages sit in one row.
   *  Walks `portGroupsOf(def)` left-to-right, each group getting a width
   *  slice proportional to its own port count, so a device with several
   *  real port families (e.g. 48× RJ45 + 8× SFP+ uplinks) draws each family
   *  with its own connector geometry instead of one uniform block. */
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
    let devY = (unitLo + unitHi) / 2;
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
      : chassisGeo ? new THREE.Mesh(chassisGeo, chassisMat) : new THREE.Mesh(track(recessedBody(bodyW, h, depth)), chassisMat);
    body.name = 'chassis';
    body.position.set(0, 0, rack.d / 2 - EAR_FRONT - (visualChassis ? railFit(def.chassisAsset, def.publishedDepthM)?.front ?? depth / 2 : depth / 2));
    body.userData.dev = def.id;
    g.add(body);
    const hingeAt = visualChassis?.getObjectByName('cover_hinge');
    if (hingeAt) { // a front cover let down on its lower edge like the doors standing open: behind it are the breakers and the cable ends
      visualChassis!.updateMatrixWorld(true);
      const lid = new THREE.Group(), at = hingeAt.getWorldPosition(new THREE.Vector3());
      lid.name = 'cover-hinge-' + def.id;
      lid.position.copy(body.position).add(at);
      visualChassis!.traverse((o) => {
        if (!(o as THREE.Mesh).isMesh || !o.name.startsWith('cover_')) return;
        const part = new THREE.Mesh((o as THREE.Mesh).geometry, (o as THREE.Mesh).material);
        o.getWorldPosition(part.position).sub(at);
        part.quaternion.copy(o.getWorldQuaternion(new THREE.Quaternion())); part.scale.copy(o.getWorldScale(new THREE.Vector3()));
        part.name = o.name;
        lid.add(part);
      });
      Object.assign(lid.userData, { doorPivot: true, lid: 1.62, rack: rackKey });
      g.add(lid);
      registry.doors.push(lid);
    }
    if (!rackMounted) {
      // RC22 F-10: a desk/wall unit never floats in the bay. It stands on a 1U cantilever shelf screwed to the front rails
      // (2 mm plate, 12 mm front lip, ears on the mounting holes), so the device's own bottom sits on the plate.
      const bodyH = visualChassis ? new THREE.Box3().setFromObject(visualChassis.updateMatrixWorld(true) ?? visualChassis).getSize(new THREE.Vector3()).y : h;
      const plate = 0.002, shelfD = Math.min(0.35, rack.d - 0.25), fz = rack.d / 2 - 0.088;
      devY = unitLo + plate + bodyH / 2; // a taller one rises into the next unit, it never sinks through its shelf
      const y0 = unitLo - devY, innerW = MOUNT_W - 0.03;
      const shelf = mergeParts('desk-shelf', mats.tray, [
        boxGeo(innerW, plate, shelfD, 0, y0 + plate / 2, fz - shelfD / 2),
        boxGeo(innerW, 0.012, 0.0015, 0, y0 + 0.006, fz - 0.001),
        ...[-1, 1].flatMap((sx) => [
          boxGeo(0.018, def.h * U - 0.002, 0.0015, sx * (MOUNT_W / 2 + 0.002), y0 + (def.h * U) / 2, rack.d / 2 - RAIL_FACE + 0.0008),
          boxGeo(0.0015, 0.03, shelfD - 0.02, sx * innerW / 2, y0 + 0.015, fz - shelfD / 2),
        ]),
      ]);
      shelf.userData.dev = def.id;
      g.add(shelf);
    }
    let instModules: { slotId: string; part: string; asset: THREE.Object3D; anchorName: string }[] = [];
    if (visualChassis) {
      for (const mount of def.moduleMounts ?? []) {
        const anchorName = moduleAnchor(mount.slotId);
        const anchor = anchorName ? visualChassis.getObjectByName(anchorName) : undefined;
        // A default board whose GLB is not installed (its module pack is off) shows the chassis filler, never an open
        // slot hole that reads as a blank cream plate with no cages (RC20 R19-02).
        const fallback = emptyModuleFor(def.chassisAsset, mount.slotId);
        const part = getModuleAsset(mount.part) || !fallback ? mount.part : fallback;
        const asset = getModuleAsset(part);
        if (anchor && asset) {
          // empty marker keeps the node addressable (`module-<slot>-<part>`); the module meshes are instanced
          const marker = new THREE.Group();
          marker.name = `module-${mount.slotId}-${part}`;
          marker.userData.dev = def.id;
          marker.userData.slot = mount.slotId;
          body.add(marker);
          instModules.push({ slotId: mount.slotId, part, asset, anchorName: anchorName! });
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
      const portSizes: Record<number, THREE.Vector2> = {};
      // `z`: the socket face (group frame) of a GLB-authored port; `rear`: it faces -Z (server/storage rear I/O)
      const anchors: { x: number; y: number; w: number; h: number; z?: number; rear?: boolean }[] = [];
      // The Blender model's own `port_NNN` sockets (extras: 1-based catalog ordinal, plane) say where its ports are, so a plug
      // always lands in the socket that is drawn.
      {
        const found: { o: number; name?: string; a: (typeof anchors)[number] }[] = [];
        visualChassis.updateMatrixWorld(true);
        const drawn = (o: THREE.Object3D, seat?: THREE.Object3D) => {
          const u = o.userData;
          if (!/^port_\d+$/.test(o.name) || typeof u.ordinal !== 'number' || NON_NETWORK_SOCKET.has(u.type)) return;
          const p = o.getWorldPosition(new THREE.Vector3());
          if (seat) p.applyMatrix4(seat.matrixWorld);
          p.add(body.position);
          const [w, hh] = GLB_PORT_HOLE[u.type as string] ?? [0.012, 0.009];
          found.push({ o: u.ordinal, name: u.ifname, a: { x: p.x, y: p.y, w, h: hh, z: p.z, rear: u.plane === 'rear' } });
        };
        visualChassis.traverse((o) => drawn(o));
        if (def.ports > 0 && found.length >= def.ports) found.sort((a, b) => a.o - b.o).forEach(({ a }) => anchors.push(a));
        else if (def.portNames && (found.length || instModules.length)) {
          // the rest, or all of them, sit in the modules it carries (an uplink module, line cards): every port by its own name, theirs in their order
          const byName = new Map(found.splice(0).map((f) => [f.name, f.a]));
          for (const m of instModules) {
            const seat = visualChassis.getObjectByName(m.anchorName);
            const from = found.length;
            m.asset.updateMatrixWorld(true);
            if (seat) m.asset.traverse((o) => drawn(o, seat));
            found.push(...found.splice(from).sort((a, b) => a.o - b.o));
          }
          const layout = byName.size || found.length ? portLayout(def, panelW) : []; // for a port neither the chassis nor a module draws
          if (layout.length) def.portNames.slice(0, def.ports).forEach((n, i) => anchors.push(byName.get(n) ?? found.shift()?.a ?? { x: layout[i]!.x, y: layout[i]!.y, w: layout[i]!.w, h: h * 0.3 }));
        }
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
        // hit boxes ride the chassis node (body frame); portRefs are group frame
        const hitZ = anchor.rear ? anchor.z! - 0.003 : faceZ + 0.003;
        portLocal.set([anchor.x, anchor.y, hitZ - body.position.z, anchor.w, anchor.h, 0.002], i * 6);
        portRefs[i] = new THREE.Vector3(anchor.x, anchor.y, anchor.rear ? anchor.z! - 0.001 : faceZ + 0.001);
        portSizes[i] = new THREE.Vector2(anchor.w, anchor.h);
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
      // A model without power sockets of its own (blank back plate) still shows the supplies its cords plug into.
      const model = visualChassis;
      const rearZ = rack.d / 2 - 0.09 - depth;
      const part = (color: number, w: number, ph: number, d: number, x: number, y: number, z: number) => supplyParts.push({
        pos: new THREE.Vector3(rack.x + x, devY + y, rearZ - z), scale: new THREE.Vector3(w, ph, d), color,
      });
      for (const { inlet, x, y, index } of rackMounted ? powerInletSlots(def, panelW, h) : []) {
        const bay = model.getObjectByName(moduleAnchor(inlet.slotId) ?? '');
        if (inlet.adapter || ownInlet(model, inlet, index) !== undefined || (bay && (inlet.domain === 'dc' || bay.position.z < 0))) continue; // a supply loaded from the front has its mains inlet on the back
        const ph = h * (def.h >= 2 ? 0.42 : 0.76);
        const out = inlet.side === 'B' ? -1 : 1; // vent grille on the outboard half of the supply, handle on the inboard edge
        part(0x2b2d31, 0.096, ph, 0.004, x, y, 0.002);
        if (inlet.domain === 'ac') part(0x08090a, takesC19(inlet.inletType) ? 0.0266 : 0.021, 0.016, 0.002, x, y - h * 0.1, 0.005);
        else part(0x08090a, 0.038, 0.017, 0.006, x, y - h * 0.08, 0.007);
        for (let i = 0; i < 4; i++) part(0x08090a, 0.0035, ph * 0.6, 0.001, x + out * (0.022 + i * 0.006), y, 0.0045);
        part(0x9a9da3, 0.004, ph * 0.7, 0.012, x - out * 0.038, y, 0.01);
      }
      addSupportRails(g, def, rack, h);
      g.position.y = devY;
      registry.devices[def.id] = { def, group: g, rackKey, portRefs, portSizes, faceZ };
      return g;
    }
    const faceZ = rack.d / 2 - 0.088;
    // Large plants build a procedural device's two 0.5 MB canvases only when it is first drawn (see DeviceInstancer).
    const lazyTextures: (() => void)[] = [];
    const setMap = (m: THREE.MeshStandardMaterial, rear: boolean) => {
      const make = () => { m.map = track(faceTexture(def, rear)); m.needsUpdate = true; };
      if (deferTextures) lazyTextures.push(make); else make();
    };
    // the printed plate stays clean: orange-peel noise on a texture-mapped face read as grain and smeared its labels (RC19 R19-02)
    const faceMat = track(mat('face-' + def.id, 0xffffff, { roughness: 0.52, metalness: 0.28 }));
    setMap(faceMat, false);
    // the ports are real openings in the plate: a jack or cage stands behind each one
    const opened = (list: ReturnType<typeof portLayout>, rear: boolean) => list.filter((p) => CAGE_FAM[p.ptype]).map((p) => {
      const [rw, rh] = GLB_PORT_HOLE[p.ptype] ?? [0.012, 0.009];
      const o = rear ? { w: rw, h: rh } : portOpening(p.ptype, p.w, h);
      return { x: rear ? -p.x : p.x, y: p.y, w: o.w, h: o.h };
    });
    const plate = new THREE.Mesh(track(plateGeometry(panelW - 0.006, h - 0.0018, hasRearIo(def) ? [] : opened(portLayout(def, panelW), false))), faceMat);
    plate.name = 'front-plate';
    plate.position.set(0, 0, faceZ + 0.001);
    plate.userData.dev = def.id;
    g.add(plate);
    // brand accent stripe
    const stripe = box(0.006, h * 0.7, 0.003, track(mat('accent-' + def.id, def.accent, { roughness: 0.4 })), 'brand-stripe');
    stripe.position.set(-panelW / 2 + 0.014, 0, faceZ + 0.001);
    g.add(stripe);
    // (no blank designation plate: it read as an untextured cream slab on every face, RC20 R19-02)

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
    // A rack server's NICs are on its rear I/O panel; `zAt(k)` is k metres proud of the face the port sits on.
    const rearIo = hasRearIo(def);
    const rearZ = rack.d / 2 - 0.09 - depth;
    const zAt = (k: number) => (rearIo ? rearZ - 0.002 - k : faceZ + k);
    const ports = rearIo ? rearPortLayout(def, h) : portLayout(def, panelW);
    const portRefs: Record<number, THREE.Vector3> = {};
    const portSizes: Record<number, THREE.Vector2> = {};
    for (const p of ports) {
      const [rw, rh] = GLB_PORT_HOLE[p.ptype] ?? [0.012, 0.009];
      const { w: pw, h: ph } = rearIo ? { w: rw, h: rh } : portOpening(p.ptype, p.w, h);
      // NG-PH3D 3b: real SFP/QSFP/RJ11 cage geometry, once loaded, replaces
      // the procedural box+lip with a queued InstancedMesh transform — no
      // per-port mesh at all, so this branch adds nothing to `g` and skips
      // the box-cage fallback below entirely.
      const cageFam = CAGE_FAM[p.ptype], jack = JACK_SIZE[p.ptype];
      const cageGeo = cageFam ? getBootGeometry(cageFam) : undefined;
      let cage: THREE.Mesh | undefined;
      if (cageFam && cageGeo) {
        // world position: this InstancedMesh is flushed straight into
        // `root`, not `g` — bake in rack.x and the device's own Y (g's own
        // position.y, computed above as `devY`) since there's no parent
        // transform to inherit it from.
        cageInstances[cageFam].push({
          pos: new THREE.Vector3(rack.x + p.x, devY + p.y, zAt(jack ? 0.0012 : 0.0005)),
          dev: def.id, port: p.i, rear: rearIo, scale: jack ? new THREE.Vector3(pw / jack[0], 1, ph / jack[1]) : undefined,
        });
      } else if (p.ptype === 'pon' || p.ptype === 'lc') {
        // LC duplex: two bores side by side inside one bezel — queued for
        // InstancedMesh flush (Sesi LOD tuning, see portDetailInstances
        // comment) instead of a mesh per bore/adapter.
        for (const off of [-pw * 0.3, pw * 0.3]) {
          portDetailInstances['lc-bore'].push({
            pos: new THREE.Vector3(rack.x + p.x + off, devY + p.y, zAt(-0.002)),
            quat: LC_BORE_QUAT, scale: new THREE.Vector3(pw * 0.24, 0.007, pw * 0.24),
            dev: def.id, port: p.i,
          });
        }
        portDetailInstances['lc-adapter'].push({
          pos: new THREE.Vector3(rack.x + p.x, devY + p.y, zAt(-0.0035)),
          quat: IDENTITY_QUAT, scale: new THREE.Vector3(pw, ph, 0.005),
          dev: def.id, port: p.i,
        });
      } else if (p.ptype === 'rj45') {
        // RJ45 cage + latch notch + keystone (below) — by far the densest
        // port family (a 48-port switch alone used to cost ~190 draw calls
        // here), so these are the ones that actually move the draw-call
        // budget; queued for InstancedMesh flush instead of one mesh each.
        portDetailInstances['rj45-cage'].push({
          pos: new THREE.Vector3(rack.x + p.x, devY + p.y, zAt(-0.0025)),
          quat: IDENTITY_QUAT, scale: new THREE.Vector3(pw, ph, 0.006),
          dev: def.id, port: p.i,
        });
        portDetailInstances['rj45-notch'].push({
          pos: new THREE.Vector3(rack.x + p.x, devY + p.y + ph * 0.5, zAt(-0.002)),
          quat: IDENTITY_QUAT, scale: new THREE.Vector3(pw * 0.36, ph * 0.3, 0.005),
          dev: def.id, port: p.i,
        });
      } else {
        cage = box(pw, ph, 0.006, mats.port, 'port-' + p.ptype + '-' + p.i);
        cage.position.set(p.x, p.y, zAt(-0.0025));
        if (p.ptype === 'sfp28' || p.ptype === 'qsfp28') {
          // fallback only — real cage asset not loaded yet. SFP/QSFP: bright
          // EMI cage lip around a wide, shallow slot
          const lip = box(pw * 1.12, ph * 1.3, 0.0022, mats.handle, 'sfp-cage-lip');
          lip.position.set(p.x, p.y, zAt(-0.0012));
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
      if (p.ptype === 'rj45' && !cageGeo) {
        portDetailInstances['keystone'].push({
          pos: new THREE.Vector3(rack.x + p.x, devY + p.y, zAt(-0.0019)), // rim only: its face sits 0.3 mm behind the dark jack opening
          quat: IDENTITY_QUAT, scale: new THREE.Vector3(pw * 1.16, ph * 1.22, 0.004),
          dev: def.id, port: p.i,
        });
      }
      if (p.ptype === 'rj45' || p.ptype === 'sfp28' || p.ptype === 'qsfp28') {
        portDetailInstances['port-led'].push({
          // a flush light pipe just above the opening's left corner (below it on a bottom row), not a block standing off the plate
          pos: new THREE.Vector3(rack.x + p.x - pw * 0.32, devY + p.y + (p.row ? -1 : 1) * (ph / 2 + 0.0014), zAt(0.0011)),
          quat: IDENTITY_QUAT, scale: new THREE.Vector3(0.0024, 0.0011, 0.0006),
          dev: def.id, port: p.i,
        });
      }
      portRefs[p.i] = new THREE.Vector3(p.x, p.y, zAt(0.001));
      portSizes[p.i] = new THREE.Vector2(pw, ph);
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
      g.add(mergeParts('duct-fingers-merged', mats.frame, fingerComb(panelW - 0.03, h, 0, faceZ + 0.001, 0.055, 13)));
    }
    // ── rear detail: PSUs, IEC inlets, mgmt ports, exhaust grille ─────────
    const rearMat = track(mat('rear-face-' + def.id, 0xffffff, { roughness: 0.55, metalness: 0.3 }));
    setMap(rearMat, true);
    const rearPlate = new THREE.Mesh(track(plateGeometry(panelW - 0.006, h - 0.0018, rearIo ? opened(ports, true) : [])), rearMat);
    rearPlate.name = 'rear-plate';
    rearPlate.rotation.y = Math.PI;
    rearPlate.position.set(0, 0, rearZ - 0.003);
    rearPlate.userData.dev = def.id;
    rearPlate.visible = !visualChassis;
    g.add(rearPlate);
    if (!visualChassis && rackMounted && powerInletsForDevice(def).length) {
      const inletSlots = powerInletSlots(def, panelW, h);
      for (const { inlet: powerInlet, x, y } of inletSlots) {
        const psu = box(0.096, h * (def.h >= 2 ? 0.42 : 0.76), 0.01, mats.bezel, 'psu-module');
        psu.name = 'psu-module-' + powerInlet.slotId;
        psu.position.set(x, y, rearZ - 0.005);
        psu.userData.dev = def.id;
        g.add(psu);
        if (powerInlet.domain === 'ac') {
          // C14/C20 socket on the PSU; the cord's source end is the opposite
          // C13/C19 coupler at the PDU.
          const c20 = takesC19(powerInlet.inletType);
          const inlet = c20
            ? box(0.0266, 0.019, 0.003, mats.port, 'iec-c20-inlet')
            : box(0.019, 0.014, 0.003, mats.port, 'iec-c14-inlet');
          inlet.name = c20 ? `iec-c20-inlet-${powerInlet.slotId}` : `iec-c14-inlet-${powerInlet.slotId}`;
          inlet.position.set(x, y - h * 0.1, rearZ - 0.0115);
          inlet.userData.dev = def.id;
          inlet.userData.psuSlot = powerInlet.slotId;
          g.add(inlet);
        } else {
          // -48 V PSU terminals: a dark terminal block and two studs. The
          // paired conductors start here and terminate in ring lugs.
          const block = box(0.038, 0.017, 0.008, mats.port, `dc-terminal-${powerInlet.slotId}`);
          block.position.set(x, y - h * 0.08, rearZ - 0.01);
          block.userData.dev = def.id;
          g.add(block);
          for (const [dx, name] of [[-0.007, 'dc-neg-terminal'], [0.007, 'dc-return-terminal']] as const) {
            const stud = new THREE.Mesh(track(new THREE.CylinderGeometry(0.0022, 0.0022, 0.008, 10)), mats.handle);
            stud.rotation.x = Math.PI / 2;
            stud.name = `${name}-${powerInlet.slotId}`;
            stud.position.set(x + dx, y - h * 0.08, rearZ - 0.016);
            stud.userData.dev = def.id;
            g.add(stud);
          }
        }
        const clip = box(0.026, 0.0025, 0.004, mats.handle, 'psu-clip');
        clip.position.set(x, y + h * 0.22, rearZ - 0.012);
        g.add(clip);
        const psuLed = new THREE.Mesh(track(new THREE.CylinderGeometry(0.0018, 0.0018, 0.003, 10)), mats.ledOn);
        psuLed.rotation.x = Math.PI / 2;
        psuLed.name = 'psu-led';
        psuLed.position.set(x + 0.032, y, rearZ - 0.008);
        g.add(psuLed);
        const psuHandle = box(0.03, 0.006, 0.006, mats.handle, 'psu-handle');
        psuHandle.position.set(x, y - h * 0.28, rearZ - 0.012);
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
    if (!visualChassis && rackMounted && def.kind === 'rectifier') {
      // Compact rectifier plant: slots on the left, -48 V busbar on the
      // right. The adjacent DC distribution panel is rack hardware.
      const modules: THREE.BufferGeometry[] = [];
      for (let i = 0; i < 4; i++) {
        modules.push(boxGeo(0.072, Math.max(0.018, h * 0.55), 0.008,
          -panelW / 2 + 0.108 + i * 0.083, 0, rearZ - 0.01));
      }
      g.add(mergeParts('rectifier-modules-merged-' + def.id, mats.bezel, modules));
      const busMat = track(mat('rectifier-bus-' + def.id, 0xb6743f, { roughness: 0.35, metalness: 0.75 }));
      g.add(box(0.018, h * 0.72, 0.008, busMat, 'dc-rectifier-busbar'));
      g.getObjectByName('dc-rectifier-busbar')!.position.set(panelW / 2 - 0.05, 0, rearZ - 0.012);
      g.userData.powerRole = 'rectifier-shelf';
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

    if (rackMounted) addSupportRails(g, def, rack, h);
    g.position.y = devY;
    registry.devices[def.id] = { def, group: g, rackKey, portRefs, portSizes, faceZ };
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

  /** A battery or UPS is never hung on its front ears: a pair of L rails, bolted to the front and rear posts, carries it. */
  function addSupportRails(g: THREE.Group, def: DeviceDef, rack: RackEntry, h: number) {
    if ((def.weightKg ?? 0) < HEAVY_KG || def.rackMounted === false) return;
    const zf = rack.d / 2 - RAIL_FACE - 0.003, zr = -rack.d / 2 + 0.17, len = zf - zr, mid = (zf + zr) / 2;
    const rails = [-1, 1].flatMap((s) => [
      boxGeo(0.03, 0.002, len, s * 0.212, -h / 2 - 0.0014, mid), boxGeo(0.002, 0.034, len, s * 0.2265, -h / 2 + 0.0156, mid),
      ...[zf, zr].map((z) => boxGeo(0.014, 0.038, 0.002, s * 0.2325, -h / 2 + 0.0176, z)),
    ]);
    g.add(mergeParts('support-rails', mats.handle, rails));
  }

  /* ─── Overhead ladder tray + cable runway between racks ────────────────── */
  /** What carries the cables above the ceiling: a ladder up beside the racks, hooks on rods, and a pipe down the wall to each device there. */
  function buildCeilingPath({ plan, high, ways }: { plan: CeilingPlan; high: number; ways: Map<number, RoomWay> }, trayY: number) {
    const g = new THREE.Group(), tall = high - 0.06 - trayY;
    g.name = 'ceiling-path';
    for (const r of plan.risers) {
      const ladder = buildTray(-tall / 2, tall / 2, 0);
      ladder.name = 'riser-ladder';
      ladder.remove(...ladder.children.filter((o) => o.name === 'drop-rod'));
      ladder.rotation.z = r.out * Math.PI / 2;
      ladder.position.set(r.x + r.out * 0.006, trayY + tall / 2, r.mid!);
      g.add(ladder);
    }
    const geo = getBootGeometry('j-hook');
    if (geo && plan.hooks.length) {
      const hooks = new THREE.InstancedMesh(geo, track(mat('j-hook', 0xffffff, { roughness: 0.55, metalness: 0.1, vertexColors: true })), plan.hooks.length);
      plan.hooks.forEach((h, i) => {
        const k = h.size / 0.0508;
        hooks.setMatrixAt(i, new THREE.Matrix4().makeRotationY(h.alongX ? 0 : Math.PI / 2).scale(new THREE.Vector3(k, k, k)).setPosition(h.x, high - CAT6A_D / 2, h.z));
      });
      hooks.name = 'ceiling-hooks';
      hooks.raycast = () => {};
      g.add(hooks);
    }
    const pipe = getBootGeometry('wall-conduit'), piped = new Set<string>();
    for (const [k, w] of ways) {
      const at = plan.ways.get(k)!, key = `${w.end.x.toFixed(2)}:${w.end.y.toFixed(2)}:${w.end.z.toFixed(2)}`, from = w.end.y + 0.07;
      if (!pipe || at.loop !== null || piped.has(key) || opts.room!.height_m - from < 0.1 || w.end.y > opts.room!.height_m - 0.05) continue;
      piped.add(key);
      const part = new THREE.Mesh(pipe, track(mat('wall-pipe', 0xe4e5e3, { roughness: 0.6, metalness: 0 })));
      part.name = 'wall-pipe';
      part.position.set(w.end.x, from, w.end.z);
      part.scale.set(0.2, opts.room!.height_m + 0.05 - from, 0.2); // 22 mm
      part.raycast = () => {};
      g.add(part);
    }
    return g;
  }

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
    const local = d.portRefs[index] || d.portRefs[0] || new THREE.Vector3(0, 0, d.faceZ + 0.001);
    const v = local.clone();
    d.group.localToWorld(v);
    return v;
  }

  // Cables that leave their device's channel are dressed as one bundle per rack: on the side most of the ports are nearer to, strapped to
  // the post, then along to where they go. Power leads take the other side (EN 50174-2 / TIA-942: separate pathways). At most
  // 24 cords to a bundle (BICSI practice, Cat6A heat and crosstalk), the next bundle lies in front of it.
  const BUNDLE_MAX = 24;
  const hexSpots = (pitch: number) => {
    const out: { x: number; z: number }[] = [];
    for (let j = -6; j <= 6; j++) for (let k = -4; k <= 4; k++) {
      const x = (k + (j & 1) / 2) * pitch, z = j * pitch * 0.866;
      if (Math.abs(x) <= Math.max(0.0129, pitch * 0.55)) out.push({ x, z });
    }
    return out.sort((a, b) => Math.hypot(a.x, a.z) - Math.hypot(b.x, b.z)).slice(0, BUNDLE_MAX);
  };
  const DATA_SPOTS = hexSpots(0.0064), POWER_SPOTS = hexSpots(0.019);
  let joinedEnd = false; // the open end of the cable being drawn meets its other half
  let powerRun = false; // the lead being routed belongs to the power side
  const bundled = new Map<string, number>(); // cables already in each rack's data / power bundle
  let laneDir: 1 | -1 = 1; // which way the run goes in the vertical manager
  const ROOMY = 0.5;
  let laneRoom = ROOMY; // height between the two channels of the run, which its falls into the manager share; more makes no difference
  let viaPost = false; // spare length to stow: go round by the side post instead of straight through a horizontal manager
  let ductSlack = 0; // spare length to fold into the horizontal manager: along it, a U-turn, and back
  let runSide: 1 | -1 | 0 = 0; // post the user wants this data run on
  let runLink = -1; // which link is being routed, for its place in `sideOf`
  /** Is this in the vertical cable manager beside the rail. */
  /** How much further out than in a 600 mm cabinet everything beside the front post lies. */
  const wider = (rack: RackEntry) => (rack.spec.post ? rack.spec.post / 1000 - 0.2445 : 0);
  const inLane = (rack: RackEntry, p: THREE.Vector3) => Math.abs(p.x - rack.x) > rack.w / 2 - 0.06 && Math.abs(p.x - rack.x) < rack.w / 2 && p.z < rack.d / 2 - LANE_BACK + 0.035 && p.z > rack.d / 2 - LANE_BACK - 0.09;
  const bundleKey = (rack: RackEntry) => `${rack.x}:${powerRun ? 'pwr' : 'data'}:${powerRun ? 0 : bundleSide(rack)}`;
  const majority = new Map<RackEntry, 1 | -1>();
  const bundleSide = (rack: RackEntry): 1 | -1 => {
    const own = powerRun ? undefined : runSide || sideOf.get(`${rack.x}:${runLink}`);
    if (own) return own;
    let side = majority.get(rack);
    if (side === undefined) {
      let sum = 0;
      for (const l of opts.links) for (const [dev, port] of [l.a, l.b]) {
        const d = registry.devices[dev], ref = d?.portRefs[port];
        if (d && ref && registry.racks[d.rackKey] === rack) sum += Math.sign(ref.x);
      }
      side = sum > 0 ? 1 : -1;
      majority.set(rack, side);
    }
    return (powerRun ? -side : side) as 1 | -1;
  };
  const bundleSpot = (rack: RackEntry) => {
    const n = bundled.get(bundleKey(rack)) ?? 0, spots = powerRun ? POWER_SPOTS : DATA_SPOTS, q = spots[n % spots.length]!;
    return { x: q.x, z: q.z - Math.floor(n / spots.length) * 0.034 };
  };
  /** Depth of a rack's front bundle: through the rings of the vertical cable manager. */
  const bundleZ = (rack: RackEntry) => rack.d / 2 - LANE_BACK + bundleSpot(rack).z;
  /** After a run is final: it takes its place in the bundle only if it really passes through it. */
  const joinBundle = (rack: RackEntry, curve: THREE.Curve<THREE.Vector3>) => {
    if (curve.getSpacedPoints(Math.ceil(curve.getLength() / 0.03)).some((q) => inLane(rack, q))) bundled.set(bundleKey(rack), (bundled.get(bundleKey(rack)) ?? 0) + 1);
  };

  /** World-space point where a data run enters the overhead tray. Every rack
   *  uses its rear-right roof grommet; side/rear accessory cut-outs remain
   *  enclosure details but are not a path through the roof. */
  function exitPoint(rack: RackEntry) {
    const { x, z } = bundleSpot(rack), chx = rack.x + bundleSide(rack) * (rack.w / 2 - 0.16);
    return {
      p: new THREE.Vector3(chx + x, rack.h + 0.008, -rack.d / 2 + 0.2 + z * 0.8),
      kind: 'top' as const, d: rack.d, rack,
    };
  }

  type ExitRef = { p: THREE.Vector3; kind: ExitKind; d: number; rack: RackEntry };
  /** Where cables leave the tray for a rack. */
  const drops = new Map<string, { x: number; back: number }>();
  /** Lane of a run in the tray: in the half away from the racks' cable entries, so it has room to come down and turn. */
  const tzOf = (i: number) => 0.038 + ((i % 9) - 4) * 0.0065; // beside the rods in the middle
  /** Height of a cable on the rungs, and of one going over the side rail, above the ``trayY`` the routes are given. */
  const ON_RUNGS = 0.024, OVER_RAIL = 0.075;
  /** From the plumb climb behind the tray over its rail, on the drop-out plate, and down into a lane: nothing passes through the rail or a rung. */
  const overRail = (x: number, z: number, y: number, tz: number) => {
    const s = Math.sign(z) || -1;
    return [new THREE.Vector3(x, y + OVER_RAIL, z), new THREE.Vector3(x, y + OVER_RAIL, s * 0.11), new THREE.Vector3(x, y + ON_RUNGS, s * 0.055), new THREE.Vector3(x, y + ON_RUNGS, tz)];
  };

  // The clear corridor between device-ear outer edges and the right rack post
  // fits two closely dressed centerlines but not a full cable-diameter pitch.
  // Keeping distinct x values avoids coincident tube surfaces without clipping
  // either mechanical envelope.
  const LANE_PITCH = 0.0026;
  const LANE_WRAP = 2;
  const laneX = (managerX: number, n: number) =>
    managerX + ((n % LANE_WRAP) - (LANE_WRAP - 1) / 2) * LANE_PITCH;

  /** Remove duplicate/collinear control points before exact corner filleting. */
  function cleanRoutePoints(input: readonly THREE.Vector3[]) {
    const out: THREE.Vector3[] = [];
    for (const p of input) {
      const q = p.clone();
      if (out.length && q.distanceToSquared(out[out.length - 1]!) < 1e-12) continue;
      if (out.length >= 2) {
        const a = out[out.length - 2]!, b = out[out.length - 1]!;
        const d1 = b.clone().sub(a).normalize(), d2 = q.clone().sub(b).normalize();
        if (d1.dot(d2) > 0.999999) {
          out[out.length - 1] = q;
          continue;
        }
      }
      out.push(q);
    }
    return out;
  }

  /** Exact filleted centerline. CurvePath keeps every straight leg straight and
   *  every sampled arc at the requested radius; there is no Catmull overshoot
   *  that can put a smoothed curve back inside a device envelope. A route whose
   *  corners cannot all take the radius keeps its sharp corners rather than
   *  changing path (the callers try every bend-safe variant first). */
  // 4 % over the floor: a sampled arc reads ~2 % tight, never under the media's own minimum
  const smoother = opts.links.length <= 120 ? 4 : 0; // extra sides per jacket while a rack is small enough to be looked at closely
  let comfort = 1; // a hand-laid cable takes a wider turn than its limit wherever there is room
  const bendR = (minBend: number) => {
    const floor = Math.max(0.004, minBend * 1.04);
    return Math.max(floor, Math.min(0.038, floor * comfort));
  };
  let routeLead = 0.04;
  let routeRigid = 0.01; // plug body at each end: no bend may start inside it
  let routeRadius = 0.003;
  let routeOver = false; // the turn is so wide that the run would lie in front of its bundle instead of in it
  let routeOk = true; // the last routed curve took its full bend radius everywhere
  let routeOpen = false; // external run: its far end is a loose stub, not a plug
  /** The route without the rigid plug bodies at its ends. */
  function bendable(input: readonly THREE.Vector3[]) {
    const pts = cleanRoutePoints(input), n = pts.length;
    const cut = (from: number, to: number) => {
      const d = pts[to]!.clone().sub(pts[from]!), len = d.length();
      return pts[from]!.clone().addScaledVector(d, Math.min(routeRigid, len * 0.5) / len);
    };
    if (n < 3) return pts;
    const a = cut(0, 1), b = routeOpen ? pts[n - 1]! : cut(n - 1, n - 2);
    return [a, ...pts.slice(1, -1), b];
  }
  function routedCurve(input: readonly THREE.Vector3[], minBend: number) {
    const clean = cleanRoutePoints(input), core = bendable(input);
    const radius = bendR(minBend);
    // too tight for the full radius: the widest bend that fits, a real cable never folds at a hard corner
    const k = [1, 0.8, 0.6, 0.45, 0.3, 0.15].find((x) => filletFits(core, radius * x));
    routeOk = k === 1;
    const path = new THREE.CurvePath<THREE.Vector3>();
    if (k === undefined) {
      for (let i = 1; i < clean.length; i++) path.add(new Straight(clean[i - 1]!, clean[i]!));
      return path;
    }
    const inner = relaxRuns(filletPath(core, easedRadii(core, radius * k, Math.max(radius, Math.min(0.055, radius * 2.4)), trayY - 0.35, trayY + 0.03))!, trayY - 0.2);
    if (core[0]!.distanceToSquared(clean[0]!) > 1e-10) path.add(new Straight(clean[0]!, core[0]!));
    for (const c of inner.curves) path.add(c);
    const e = clean[clean.length - 1]!, ce = core[core.length - 1]!;
    if (ce.distanceToSquared(e) > 1e-10) path.add(new Straight(ce, e));
    return path;
  }
  const fits = (pts: readonly THREE.Vector3[], minBend: number) =>
    filletFits(bendable(pts), bendR(minBend));

  // RC23 F-08 (strict): a data cable never runs sideways at port height. It leaves its port straight for the rigid
  // length of its connector, rises/drops in the y-z plane (so, seen from the front, it moves only vertically over its
  // own device) into the channel beside that device — the middle of a free U when there is one, else the seam between
  // two devices — runs sideways ONLY in that channel and turns into the side vertical manager.
  /** `fingers`: of a horizontal manager, [x of the first, pitch, how many, half the width of a finger], from the middle of the rack. */
  interface Span { lo: number; hi: number; duct: boolean; fingers?: readonly [number, number, number, number] }
  const spanCache = new Map<RackEntry, Span[]>();
  function deviceSpanAt(rack: RackEntry, y: number) {
    let spans = spanCache.get(rack);
    if (!spans) {
      spans = [];
      const tmp = new THREE.Vector3();
      for (const d of Object.values(registry.devices)) {
        if (d.group.parent !== rack.group) continue;
        const cy = d.group.getWorldPosition(tmp).y, hh = d.def.h * U / 2;
        spans.push({ lo: cy - hh, hi: cy + hh, duct: d.def.kind === 'duct', fingers: d.def.kind !== 'duct' ? undefined : d.def.chassisAsset ? [-0.198, 0.036, 12, 0.006] : [-(PANEL_W - 0.03) / 2 + 0.008, (PANEL_W - 0.046) / 12, 13, 0.0048] });
      }
      for (const u of rack.managers ?? []) spans.push({ lo: RAIL_BASE_M + (u - 1) * U, hi: RAIL_BASE_M + u * U, duct: true, fingers: [-(PANEL_W - 0.016) / 2 + 0.008, (PANEL_W - 0.032) / 13, 14, 0.0048] });
      spanCache.set(rack, spans);
    }
    return spans.find((s) => y >= s.lo - 1e-4 && y <= s.hi + 1e-4);
  }
  /** The open space between two fingers of a manager that is nearest to `x`: its edges, in the world. */
  const gapAt = (rack: RackEntry, s: Span, x: number): [number, number] => {
    const [first, pitch, n, half] = s.fingers!, k = Math.max(-1, Math.min(n - 1, Math.floor((x - rack.x - first) / pitch)));
    return [k < 0 ? rack.x - 0.24 : rack.x + first + k * pitch + half, k >= n - 1 ? rack.x + 0.24 : rack.x + first + (k + 1) * pitch - half];
  };
  /** A port on a device's rear face (world z well behind the front faceplates; racks sit at z = 0). */
  const isRearPort = (rack: RackEntry, p: THREE.Vector3) => p.z < rack.d / 2 - 0.12;
  /** Another port of the same unit within `reach` on side `dir`, at a height the cable passes on its way from the plug to `y`. */
  const besides = new Map<string, boolean>(); // the same port is asked about for every shape its lead could take
  const portBeside = (rack: RackEntry, p: THREE.Vector3, dir: number, reach: number, y: number) => {
    const id = `${rack.x},${p.x.toFixed(4)},${p.y.toFixed(4)},${p.z > 0},${dir},${reach.toFixed(4)},${y.toFixed(4)},${routeRadius}`;
    let found = besides.get(id);
    if (found === undefined) besides.set(id, (found = lookBeside(rack, p, dir, reach, y)));
    return found;
  };
  const lookBeside = (rack: RackEntry, p: THREE.Vector3, dir: number, reach: number, y: number) => Object.values(registry.devices).some((d) => {
    const cy = d.group.position.y;
    if (registry.racks[d.rackKey] !== rack || Math.abs(cy - p.y) > (d.def.h * U) / 2 || d.def.kind === 'duct') return false;
    return Object.entries(d.portRefs).some(([k, q]) => {
      const dx = dir * (rack.x + q.x - p.x), py = cy + q.y, half = (d.portSizes[Number(k)]?.y ?? 0.01) / 2 + routeRadius;
      return dx > 0.004 && dx < reach && q.z > 0 === p.z > 0 && py > Math.min(p.y, y) - half && py < Math.max(p.y, y) + half;
    });
  });
  const portUp = (rack: RackEntry, p: THREE.Vector3, other?: THREE.Vector3) => {
    const sp = deviceSpanAt(rack, p.y);
    // a single row of ports has a free way both up and down: it leaves towards where it is going
    if (sp && other && Math.abs(p.y - (sp.lo + sp.hi) / 2) < 0.006 && Math.abs(other.y - p.y) > sp.hi - sp.lo) return other.y > p.y;
    return !sp || p.y >= (sp.lo + sp.hi) / 2 - 0.002; // top row / single row climbs, bottom row drops
  };

  /** The middle of the horizontal cable manager between two ports' devices (only managers or free U between them), or null:
   *  a patch lead between a switch and the patch panel next to it drops through that manager's fingers, as racks are dressed. */
  function managerBetween(rack: RackEntry, a: THREE.Vector3, b: THREE.Vector3): number | null {
    const sa = deviceSpanAt(rack, a.y), sb = deviceSpanAt(rack, b.y);
    if (!sa || !sb || sa === sb) return null;
    const [top, bottom] = sa.lo > sb.lo ? [sa, sb] : [sb, sa];
    if (top.lo - bottom.hi > U * 3.5) return null;
    const between = (spanCache.get(rack) ?? []).filter((s) => s.lo >= bottom.hi - 1e-4 && s.hi <= top.lo + 1e-4 && s !== top && s !== bottom);
    if (!between.length || between.some((s) => !s.duct)) return null;
    const duct = between.reduce((m, s) => (Math.abs((s.lo + s.hi) / 2 - (top.lo + bottom.hi) / 2) < Math.abs((m.lo + m.hi) / 2 - (top.lo + bottom.hi) / 2) ? s : m));
    return (duct.lo + duct.hi) / 2;
  }

  interface Leg { y: number; lx: number; lz: number; /** Points before the run turns into the side lane. */ head: number; points: THREE.Vector3[] }
  /** Past the units a run goes round the edge of the rail, through the 15 mm between it and the front post, and back into the vertical
   *  manager. Runs of one unit fan out in height there, two abreast, the way they are going to go. */
  function intoRings(rack: RackEntry, leg: Leg, z: number, minBend: number, n: number): Leg {
    if (z <= 0 || z > rack.d / 2 - EAR_FRONT) return leg; // no lane: a run along one channel
    const s = Math.sign(leg.lx - rack.x) || 1, slot = rack.x + s * ((0.245 + wider(rack) + Math.min(rack.w / 2 - 0.04, 0.2745 + wider(rack))) / 2 + (powerRun ? 0 : ((n % 2) - 0.5) * 0.002)), rail = rack.d / 2 - EAR_FRONT - 0.014, lean = s * (powerRun ? 0 : 0.0028); // outward all the way, never in and out again
    const before = leg.points.slice(0, -1);
    const R = bendR(minBend), dx = Math.abs(slot - leg.points[0]!.x);
    /** Round the rail at `run` in front of it, from height `start`, and into the manager. */
    const enter = (head: THREE.Vector3[], start: number, run: number, deep: number, fan: number, ease: number): Leg | null => {
      if (ease && run - rail < R * 1.1) return null; // so close to the rail the turn itself would begin over the units
      const back = Math.min(deep, Math.max(0, z - (rack.d / 2 - LANE_BACK - 0.066 + routeRadius))); // not past the back bar of the rings
      // it is on its way up or down from the moment it has passed the rail: never level to the back first and then round a corner
      const most = THREE.MathUtils.clamp((laneRoom - R * 2.4) / 2, 0, 0.075 + fan * 0.0062), from = start + laneDir * fan * 0.0062 * 0.4, part = ease ? (run - rail + 0.0085) / (run - z + back) : 1;
      let y = from + laneDir * (fan * 0.0062 * 0.6 + ease * Math.max(0, most - fan * 0.0062)) * part;
      const ring = RAIL_BASE_M + Math.round((y - RAIL_BASE_M) / (2 * U)) * 2 * U; // it slips in between two rings, never through one
      if (Math.abs(y - ring) < 0.015) y = ring + (ease && (ring - from) * laneDir > 0.016 ? -laneDir : laneDir) * 0.015; // at the front bar, 8.5 mm behind the rail
      const low = from + (y - from) / part; // one straight slope from the front to its place in the manager
      if (ease && (low - start) * laneDir > most + 0.004) return null;
      const pts = [...head, new THREE.Vector3(slot, ease ? from : start + (y - start) * 0.4, run), new THREE.Vector3(slot + lean, ease ? from + ((low - from) * (run - rail)) / (run - z + back) : y, rail), new THREE.Vector3(leg.lx, low, z - back)];
      return fits([...pts, new THREE.Vector3(leg.lx, low + laneDir * 0.2, z - back)], minBend) ? { ...leg, y: low, lz: z - back, points: pts } : null;
    };
    // a stiff cable takes the turn deeper in the manager, or from further in front
    for (const early of [false, true]) for (const back of [0, 0.025, 0.05, 0.075]) for (const slopes of [[1, 0.6], [0]]) for (const run of [leg.lz, rail + 0.055, rail + 0.08]) for (const fan of new Set([Math.floor((n % 48) / 2), Math.floor((n % 48) / 4), 0])) for (const ease of slopes) {
      // past the units before it leaves their channel, only a stiff one starts to turn over them
      const into = enter([...before, ...(early ? [] : [new THREE.Vector3(rack.x + s * (0.228 + wider(rack)), leg.y, run)])], leg.y, run, back, fan, ease);
      if (into) return into;
    }
    // a port right beside the rail has no room to turn twice: one open loop, slanting over the rail as it turns back
    const p = leg.points[0]!, rise = Math.sign(leg.y - p.y) || laneDir;
    if (dx < 0.075 && !isRearPort(rack, p) && !portBeside(rack, p, s, dx, leg.y)) for (const ease of [1, 0.6, 0]) for (const back of [0, 0.025, 0.05]) for (const out of [1.04, 1.3, 1.6]) {
      const run = p.z + routeRigid + R * out, start = p.y + rise * Math.max(Math.abs(leg.y - p.y), Math.sqrt(Math.max(0, (2.1 * R) ** 2 - dx * dx)));
      const into = enter([p.clone(), new THREE.Vector3(p.x, p.y, run)], start, run, back, 0, ease);
      if (into) return { ...into, head: 2 };
    }
    const y = leg.y;
    return { ...leg, lz: z, points: [...before, new THREE.Vector3(slot, y, leg.lz), new THREE.Vector3(slot, y, rail), new THREE.Vector3(leg.lx, y, z)] };
  }
  /** Which leads go through a horizontal manager, and where between its fingers each of them passes. */
  const piles = new Map<Span, { link: number; p: THREE.Vector3; x: number }[]>();
  const pileOf = (rack: RackEntry, duct: Span) => {
    let list = piles.get(duct);
    if (!list) {
      piles.set(duct, (list = []));
      for (const [link, l] of opts.links.entries()) for (const [dev, port] of [l.a, l.b]) {
        const p = registry.racks[registry.devices[dev]?.rackKey ?? ''] === rack ? worldPort(dev, port) : undefined, own = p && !isRearPort(rack, p) && deviceSpanAt(rack, p.y);
        if (!p || !own) continue;
        const up = portUp(rack, p), away = up ? duct.lo - own.hi : own.lo - duct.hi;
        if (away > -0.001 && away < U * 1.2) list.push({ link, p, x: p.x });
      }
      const gaps = new Map<string, typeof list>(), pitch = 0.0065, room = pitch / 2 + 0.0006;
      for (const q of list) { const id = `${gapAt(rack, duct, q.p.x)[0]}|${q.p.y > duct.hi}`; gaps.set(id, [...(gaps.get(id) ?? []), q]); }
      for (const row of gaps.values()) { // side by side in their gap, in the order of their ports
        const [g0, g1] = gapAt(rack, duct, row[0]!.p.x);
        row.sort((q, w) => q.p.x - w.p.x || q.p.y - w.p.y);
        row.forEach((q, k) => { q.x = Math.max(q.p.x, k ? row[k - 1]!.x + pitch : g0 + room); });
        for (let k = row.length - 1; k >= 0; k--) row[k]!.x = Math.min(row[k]!.x, k < row.length - 1 ? row[k + 1]!.x - pitch : g1 - room);
      }
    }
    return list;
  };
  /** How deep a lead cuts into the fingers or the back of a horizontal manager, metres. */
  const intoFingers = (rack: RackEntry, duct: Span, curve: THREE.Curve<THREE.Vector3>) => {
    const [first, pitch, n, half] = duct.fingers!, face = rack.d / 2 - EAR_FRONT, r = routeRadius;
    let deep = 0;
    for (const p of curve.getSpacedPoints(Math.ceil(curve.getLength() / 0.003))) {
      if (p.y < duct.lo - r || p.y > duct.hi + r || p.z < face - 0.002 || p.z > face + 0.076 || Math.abs(p.x - rack.x) > 0.24) continue;
      if (p.y > duct.lo && p.y < duct.hi) deep = Math.max(deep, face + r - p.z);
      const k = THREE.MathUtils.clamp(Math.round((p.x - rack.x - first) / pitch), 0, n - 1), dx = Math.max(0, Math.abs(p.x - rack.x - first - k * pitch) - half);
      for (const y of [duct.lo + 0.0015, duct.hi - 0.0015]) deep = Math.max(deep, r - Math.hypot(dx, Math.max(0, Math.abs(p.y - y) - 0.0013)));
    }
    return deep;
  };
  /** Out of the plug, between two fingers of the horizontal manager next to the unit, and along inside it to the side. The cables lie in it as
   *  they are laid by hand: the one that comes from furthest first, on the lower fingers at the back, the next beside it, then layer on layer.
   *  A 1U finger duct is 72-94 mm deep and takes 14 Cat6A at the recommended 30 % fill, 45 at most (FS CMH-SFD1U, StarTech CMDUCT1UX, Panduit WMPFSE). */
  function managerLeg(p: THREE.Vector3, rack: RackEntry, lx: number, minBend: number, duct: Span, zMin: number, toward: number): Leg | null {
    const id = [p.x, p.y, p.z, lx, zMin, toward, minBend, routeRadius, routeRigid].map((v) => v.toFixed(4)).join() + laneDir + runSide + laneRoom.toFixed(3), known = managerLegs.get(id);
    const leg = known !== undefined ? known : legThrough(p, rack, lx, minBend, duct, zMin, toward);
    if (leg) fingersUsed.set(duct, rack);
    managerLegs.set(id, leg);
    return leg && { ...leg, points: leg.points.map((q) => q.clone()) };
  }
  const fingersUsed = new Map<Span, RackEntry>(); // managers the route being tried goes through
  const managerLegs = new Map<string, Leg | null>(); // the side, the direction and three widths of turn are tried with the same lead
  function legThrough(p: THREE.Vector3, rack: RackEntry, lx: number, minBend: number, duct: Span, zMin: number, toward: number): Leg | null {
    const wish = comfort;
    comfort = 1; // it goes through the manager even when only the medium's own bend radius fits there
    try {
      const R = bendR(minBend), dir = Math.sign(toward - p.x) || 1, face = rack.d / 2 - EAR_FRONT, below = p.y < duct.lo;
      const pile = pileOf(rack, duct), mine = pile.find((q) => q.p.distanceTo(p) < 1e-4), far = (link: number) => Math.max(...pile.filter((q) => q.link === link).map((q) => Math.abs(q.p.x - lx)));
      const own = mine ? far(mine.link) : 0, rank = mine ? new Set(pile.filter((q) => q.link !== mine.link && sideOf.get(`${rack.x}:${q.link}`) === sideOf.get(`${rack.x}:${runLink}`) && (far(q.link) > own || (far(q.link) === own && q.link < mine.link))).map((q) => q.link)).size : 0;
      const cell = Math.max(0.0062, routeRadius * 2.06), floor = duct.lo + 0.0029 + routeRadius, y = Math.min(floor + Math.floor(rank / 5) * cell, duct.hi - 0.0029 - routeRadius), z = face + 0.0005 + routeRadius + (rank % 5) * cell;
      const x0 = mine?.x ?? p.x, stub = new THREE.Vector3(p.x, p.y, p.z + routeRigid + 0.002), endX = toward === lx ? rack.x + Math.sign(lx - rack.x) * (0.2525 + wider(rack)) : 0, row = below ? duct.lo : duct.hi;
      let best = null as Leg | null, least = 0.0004;
      // through its own gap, or slanting on through the next one on its way
      const ways = [x0, ...[0.004, 0.009, 0.014, 0.019, 0.024, 0.03, 0.036].map((v) => p.x + dir * v).filter((v) => { const [g0, g1] = gapAt(rack, duct, v); return v > g0 + routeRadius && v < g1 - routeRadius; })];
      /** Is this way between the fingers clear, and does the turn round the rail fit after it. */
      const take = (head: THREE.Vector3[], end: THREE.Vector3) => {
        if (!fits([...head, end], minBend)) return false;
        let deep = intoFingers(rack, duct, routedCurve([...head, end], minBend));
        if (deep >= least) return false;
        end.x = lx;
        const leg = intoRings(rack, { y: end.y, lx, lz: end.z, head: head.length, points: [...head, end] }, zMin, minBend, rank); // the lowest of the pile turns off first
        const whole = [...leg.points, new THREE.Vector3(lx, leg.y + laneDir * 0.2, leg.lz)], kink = endX && !fits(whole, minBend) ? 0.0003 : 0;
        if (endX) deep = Math.max(deep, intoFingers(rack, duct, routedCurve(whole, minBend)));
        if (deep + kink >= least) return false;
        least = deep + kink;
        best = leg;
        return least <= 0;
      };
      // up (or down) between two fingers while it still comes forward, then round to the side and down onto the pile
      search: for (const down of endX ? [0.11, 0.08, 0.06, 0.045, 0] : [0.06, 0]) for (const way of ways) for (const hump of below ? [0.018, 0.024, 0.03] : [0.02, 0.012]) for (const [lift, out] of [[0.35, 1.3], [0.5, 1.6], [0.2, 1.3], [0.5, 1.3]] as const) {
        const turn = p.z + routeRigid + R * out, from = new THREE.Vector3(p.x, p.y, p.z + routeRigid + 0.001 + R * lift), bend = new THREE.Vector3(way, Math.max(y, duct.lo + hump), turn), to = way + dir * down;
        if (turn > face + 0.071 - routeRadius || (down && endX && dir * (endX - to) < 0.02)) continue;
        if (take([p.clone(), from, bend, ...(down ? [new THREE.Vector3(to, y, z)] : [])], new THREE.Vector3(endX || to + dir * (R + routeRigid), down ? y : bend.y, down ? z : turn))) break search;
      }
      // or slanting on through a gap further along
      if (!best) slanted: for (const down of [0.06, 0.03, 0]) for (const hump of below ? [0.018, 0.022] : [0.02, 0.006]) for (const way of ways) for (const slant of [dir * (way - p.x), 0.012, 0.005]) for (const out of [1.02, 1.3, 1.6]) {
        const turn = p.z + routeRigid + R * out, high = Math.max(y, duct.lo + hump), part = (row - p.y) / (high - p.y), q = slant / part, x = way - dir * slant;
        if (slant < 0.004 || q > 0.09 || turn > face + 0.071 - routeRadius || (endX && dir * (endX - x) < q + down + 0.02)) continue;
        const head = [p.clone(), stub, new THREE.Vector3(x, p.y, turn), new THREE.Vector3(x + dir * q, high, turn), ...(down ? [new THREE.Vector3(x + dir * (q + down), y, z)] : [])], last = head[head.length - 1]!;
        if (take(head, new THREE.Vector3(endX || last.x + dir * (R + routeRigid), last.y, last.z))) break slanted;
      }
      // a port right beside the rail: round the first finger, into the open end of the manager
      if (!best && endX && dir * (endX - p.x) < 0.09) {
        beside: for (const hump of [0.03, 0.022, 0.015]) for (const x of [p.x, x0, ...ways]) for (const [lift, out] of [[0.35, 1.3], [0.5, 1.6], [0.35, 1.9], [0.6, 2.1]] as const) {
          const turn = p.z + routeRigid + R * out;
          if (turn < face + 0.071 - routeRadius && take([p.clone(), new THREE.Vector3(p.x, p.y, p.z + routeRigid + 0.001 + R * lift), new THREE.Vector3(x, p.y, turn)], new THREE.Vector3(endX, duct.lo + hump, turn))) break beside;
        }
      }
      return best;
    } finally { comfort = wish; }
  }

  /** Port -> connector lead -> y-z rise/drop to the channel -> channel run to the lane at `lx`. `yAt` forces the channel height. */
  function seamLeg(p: THREE.Vector3, rack: RackEntry, lx: number, n: number, minBend: number, up: boolean, zMin = -Infinity, yAt?: number, sweep = true, toward = lx) {
    const R = bendR(minBend);
    const span = yAt === undefined ? deviceSpanAt(rack, p.y) : undefined;
    let y = yAt ?? p.y, tight = false;
    if (span) {
      const s = up ? 1 : -1, edge = up ? span.hi : span.lo, next = deviceSpanAt(rack, edge + s * U * 0.5);
      const manager = next ?? deviceSpanAt(rack, edge + s * U * 1.5); // right beside it, or past one empty unit
      if (manager?.duct && !isRearPort(rack, p)) {
        const inside = managerLeg(p, rack, lx, minBend, manager, zMin, toward);
        if (inside) return inside;
      }
      if (next) { y = edge; tight = true; } // device seam: stack in depth, not height
      else y = edge + s * (routeRadius * 1.6 + 0.0015 + (n % 3) * routeRadius * 2.3); // free U: hug the device edge, stack in height
    }
    if (isRearPort(rack, p)) {
      // Server NIC: straight out the back, one bend, then a gentle fall/rise to the channel height on its way to the side
      // lane. The run passes either in front of the rear rail or in the gap between that rail and the zero-U PDU. When the
      // other end is at the front (`zMin`) it follows the side channel between rail and side panel to the front manager.
      const c = routeRadius + 0.002, back = -rack.d / 2, railFront = back + 0.17 + c, gapLo = back + 0.125 + c, gapHi = back + 0.15 - c;
      let zr = p.z - routeLead - R * 1.02 - (n % 3) * 0.003;
      if (zr < railFront) zr = Math.min(p.z - 0.02, THREE.MathUtils.clamp(zr, gapLo, gapHi));
      const zf = Math.max(zr, zMin);
      return {
        y, lx, lz: zf, head: 2,
        points: [p.clone(), new THREE.Vector3(p.x, p.y, zr), new THREE.Vector3(lx, y, zr), new THREE.Vector3(lx, y, zf)],
      };
    }
    // Seen from the front the cable only moves vertically over its own device: a y-z S-bend (two equal corners) lifts
    // it to the channel height, it runs straight on for one radius and only then turns 90 degrees into the channel.
    const z1 = p.z + routeLead, ady = Math.abs(y - p.y);
    let dz = 0, tl = 0;
    if (ady > 1e-4) {
      for (let deg = 89; deg >= 4; deg -= 1) {
        const phi = deg * Math.PI / 180, t = R * Math.tan(phi / 2);
        if (ady / Math.sin(phi) >= 2.04 * t && routeLead - routeRigid >= t * 1.02) { dz = ady / Math.tan(phi); tl = t; break; }
      }
    }
    // One sweep where there is room: straight out of the plug, down (or up) past its own socket while still coming forward, and round to
    // the side, as a hand-laid cord goes. With no other port on that side the two turns merge into one. The out-down-out-sideways
    // staircase below is left for ports right beside their post.
    if (sweep) {
      const back = tight ? (n % 3) * routeRadius * 2.3 : 0, floor = zMin > 0 ? zMin + back : 0, dir = Math.sign(toward - p.x) || 1;
      const room = Math.abs(toward - p.x) - (toward === lx ? R * 1.05 : 0), zf = p.z + routeRigid;
      const legs = (k: number, q: number, w: number, own: boolean) => {
        const zA = zf + R * k, zM = own ? zA + Math.max(ady * 0.6, R * q) : zA, zs = Math.max(zM + R * w, floor), qx = Math.min(room, Math.max(R * w * 1.25, Math.min(0.05, (zs - zM) * 0.9)));
        return [p.clone(), new THREE.Vector3(p.x, p.y, own ? zA : Math.max(zA, zs - qx * 1.6)), ...(own ? [new THREE.Vector3(p.x, y, zM)] : []), new THREE.Vector3(p.x + dir * qx, y, zs), new THREE.Vector3(toward === lx ? lx : p.x + dir * (qx + R), y, zs)];
      };
      const merged = ady < 1e-4 || !portBeside(rack, p, dir, 0.05, y);
      for (const k of [0.35, 0.5, 0.7]) {
        for (const q of merged ? [0] : [0.5, 0.75, 1, 1.3]) {
          for (const w of [0.7, 0.9, 1.15, 1.5]) {
            const pts = legs(merged ? k + 0.2 : k, q, w, !merged);
            if (!fits(pts, minBend)) continue;
            pts[pts.length - 1]!.x = lx;
            return intoRings(rack, { y, lx, lz: pts[pts.length - 1]!.z, head: pts.length - 1, points: pts }, zMin, minBend, n);
          }
        }
      }
    }
    const z3 = Math.max(z1 + dz + (tl + R) * 1.008 + (tight ? (n % 3) * routeRadius * 2.3 : 0), zMin);
    return intoRings(rack, {
      y, lx, lz: z3, head: 4, // points before the run turns into the side lane
      points: [
        p.clone(), new THREE.Vector3(p.x, p.y, z1), new THREE.Vector3(p.x, y, z1 + dz),
        new THREE.Vector3(p.x, y, z3), new THREE.Vector3(lx, y, z3),
      ],
    }, zMin, minBend, n);
  }

  /** The side manager (near one first) whose lane leaves room for both corners of the channel run. */
  function managerSides(rack: RackEntry, chan: number) {
    const near = bundleSide(rack) < 0 ? 2 * rack.x - chan : chan, far = 2 * rack.x - near; // the rack's bundle side first
    return runSide && !powerRun ? [near] : [near, far]; // a cable never goes up the other side on its own
  }

  /** Port -> channel -> front vertical-manager lane. */
  function channelLeg(
    p: THREE.Vector3, rack: RackEntry, managerX: number, n: number, minBend: number, up?: boolean, zMin = -Infinity, sweep = true, toward?: number,
  ) {
    // a rear port's lead squeezes past the rails first, only front runs lie in the round bundle
    const lane = isRearPort(rack, p) ? laneX(managerX, n) : managerX - Math.sign(managerX - rack.x) * 0.001 + bundleSpot(rack).x;
    return seamLeg(p, rack, lane, n, minBend, up ?? portUp(rack, p), zMin, undefined, sweep, toward);
  }

  /** A-side of a tray run: manager climb, grommet alignment, then a vertical
   *  rise through the real roof aperture. Non-top exits use their documented
   *  side/rear opening and join the tray outside the enclosure. */
  function exitLeg(
    p: THREE.Vector3, rack: RackEntry, managerX: number, n: number,
    exit: ExitRef, minBend: number, trayY: number,
  ) {
    const rad = Math.max(0.004, minBend);
    const zb = isRearPort(rack, p) ? -Infinity : bundleZ(rack);
    const wish = comfort;
    const sides = managerSides(rack, managerX);
    let side = sides[0]!; // a data cable climbs with the others of its rack, never up the other side on its own
    comfort = 1; // the side is chosen at the medium's own limit
    if (powerRun) for (side of sides) {
      laneDir = exit.kind === 'top' || exit.p.y > p.y ? 1 : -1;
      const at = channelLeg(p, rack, side, n, minBend, undefined, zb);
      if (fits([...at.points, new THREE.Vector3(at.lx, rack.h - 0.04, at.lz)], minBend)) break;
    }
    comfort = wish;
    const leg = channelLeg(p, rack, side, n, minBend, undefined, zb);
    const pts = [...leg.points];
    let landingX = exit.p.x;
    if (exit.kind === 'top' && !rack.spec.post) { // up through the roof opening on the side it climbed, never across the back of the rack in mid-air
      const s = Math.sign(leg.lx - rack.x) || 1, middle = rack.w / 2 - 0.16;
      landingX = rack.x + s * middle + (exit.p.x - rack.x - Math.sign(exit.p.x - rack.x) * middle);
      drops.set(`${rack.x}:${s}`, { x: rack.x + s * (rack.w / 2 - 0.16), back: rack.d / 2 - 0.2 });
    }
    if (rack.spec.post) { // an open frame has no roof: up its cable manager and on, to the rungs above
      const up = new THREE.Vector3(leg.lx, trayY - 0.04, leg.lz);
      return { points: [...leg.points, up], lx: leg.lx, lz: leg.lz, landing: up.clone() };
    }
    const transferFloor = exit.kind === 'top' ? rack.h - 0.18 : exit.p.y;
    const transferY = Math.min(
      rack.h - 0.04,
      Math.max(leg.y, transferFloor, leg.y + rad * 3),
    );
    // the turn toward the grommet must finish below the roof so the rise through it stays vertical
    const climbY = Math.max(leg.y, Math.min(transferY, rack.h - 0.04, rack.h - 0.008 - bendR(minBend)));
    if (exit.kind === 'top') {
      // from the opening in the roof straight to the side of the rack, down along the side panel and into the vertical manager
      const high = rack.h - 0.1 + bundleSpot(rack).z * 0.8;
      const low = Math.min(high - 0.16, rack.h - 0.3), start = low > leg.y + 0.03 ? low : leg.y;
      // it leaves the manager backwards: over or under the back bar of the ring there
      const bar = rack.d / 2 - LANE_BACK - 0.0725, out = start + ((Math.max(high, leg.y) - start) * (leg.lz - bar)) / (leg.lz - exit.p.z - 0.14), ring = RAIL_BASE_M + Math.round((out - RAIL_BASE_M) / (2 * U)) * 2 * U;
      if (isRearPort(rack, p) && leg.lz < exit.p.z + 0.2) pts.push(new THREE.Vector3(leg.lx, rack.h - 0.06, leg.lz), new THREE.Vector3(landingX, rack.h - 0.045, exit.p.z));
      else {
        if (start !== leg.y) pts.push(new THREE.Vector3(leg.lx, low, leg.lz));
        if (leg.lz > bar + 0.02 && Math.abs(out - ring) < 0.013) pts.push(new THREE.Vector3(leg.lx, ring + (out > ring - 0.008 ? 0.013 : -0.013), bar));
        pts.push(new THREE.Vector3(leg.lx, Math.max(high, leg.y), exit.p.z + 0.14), new THREE.Vector3(landingX, Math.max(rack.h - 0.045, leg.y), exit.p.z));
      }
      pts.push(new THREE.Vector3(landingX, trayY - 0.04, exit.p.z));
    } else {
      const out = Math.sign(exit.p.x - rack.x) || 1;
      const sideRunX = exit.kind === 'side'
        ? exit.p.x + out * Math.max(0.02, rad * 1.4)
        : exit.p.x;
      landingX = sideRunX;
      pts.push(new THREE.Vector3(leg.lx, climbY, leg.lz));
      pts.push(new THREE.Vector3(leg.lx, climbY, exit.p.z));
      pts.push(new THREE.Vector3(sideRunX, climbY, exit.p.z));
      pts.push(new THREE.Vector3(sideRunX, trayY - 0.04, exit.p.z));
    }
    return {
      points: pts, lx: leg.lx, lz: leg.lz,
      landing: new THREE.Vector3(landingX, trayY - 0.04, exit.p.z),
    };
  }

  /** Same-rack run: both ends drop/climb into their channels; one shared channel is a direct seam run, otherwise the
   *  run meets in the side vertical manager (bend-safe bridge loop for close channels). */
  function cableCurve(
    a: THREE.Vector3, b: THREE.Vector3, chanA: number, _chanB: number, _trayY: number,
    sameRack: boolean, laneA: number, laneB: number, exitA: ExitRef, exitB: ExitRef, runIx = 0,
    minBend = 0.02, _faceplateClearance = 0,
  ) {
    if (!sameRack) return crossRackCurve(a, b, chanA, _chanB, exitA, exitB, laneA, laneB, runIx, minBend, _trayY);
    // the path is chosen at the medium's own bend limit; wider turns then follow that same path where they fit
    const wish = comfort;
    comfort = 1;
    const tight = rackCandidates(a, b, chanA, laneA, laneB, exitA.rack, minBend);
    const pick = Math.max(0, tight.findIndex((pts) => fits(pts, minBend)));
    const exact = fingered.has(tight[pick]!) ? routedCurve(tight[pick]!, minBend) : undefined; // checked against the fingers as it is
    comfort = wish;
    if (exact) return exact;
    return routedCurve((wish === 1 ? tight : rackCandidates(a, b, chanA, laneA, laneB, exitA.rack, minBend))[pick] ?? tight[pick]!, minBend);
  }

  const fingered = new WeakSet<THREE.Vector3[]>();
  function rackCandidates(
    a: THREE.Vector3, b: THREE.Vector3, chanA: number, laneA: number, laneB: number, rack: RackEntry, minBend: number,
  ): THREE.Vector3[][] {
    const R = bendR(minBend);
    const pa = portUp(rack, a, b), pb = portUp(rack, b, a);
    const combos = [[pa, pb], [pa, !pb], [!pa, pb], [!pa, !pb]] as const;
    const candidates: THREE.Vector3[][] = [];
    const rearA = isRearPort(rack, a), rearB = isRearPort(rack, b);
    const dxAB = Math.abs(a.x - b.x), sideways = Math.sign(b.x - a.x) || 1;
    if (!rearA && !rearB && !viaPost && Math.abs(a.y - b.y) < 0.004 && dxAB < 0.09) { // a jumper to a port close by: one open loop in front of the unit
      for (const [wide, z] of [[0, 0.045], [0.008, 0.05], [0.012, 0.06], [0.018, 0.07], [0.022, 0.08]] as const) {
        const y = a.y + (pa ? 1 : -1) * 0.012, stub = routeRigid + 0.004;
        candidates.push([a.clone(), new THREE.Vector3(a.x, a.y, a.z + stub), new THREE.Vector3(a.x - sideways * wide, y, a.z + z), new THREE.Vector3(b.x + sideways * wide, y, b.z + z), new THREE.Vector3(b.x, b.y, b.z + stub), b.clone()]);
      }
    }
    const duct = rearA || rearB || viaPost ? null : managerBetween(rack, a, b);
    if (duct !== null) {
      // switch <-> patch panel across a horizontal manager: out of the port, down/up into the manager, along it, out again
      const zc = Math.max(a.z, b.z) + routeLead + R * 1.05 + (laneA % 3) * routeRadius * 2.3;
      if (ductSlack > 0) {
        const up = Math.sign(a.y - b.y) || 1, tries: { s: number; step: number; za: number; zb: number }[] = [];
        for (const s of (a.x + b.x) / 2 > rack.x ? [-1, 1] : [1, -1]) {
          for (const lift of [0.011, 0.004, -0.004]) {
            const near = zc - (lift < 0.011 ? R * 0.35 : 0), far = near + Math.sqrt(Math.max(0, (2.12 * R) ** 2 - 4 * lift * lift));
            tries.push({ s, step: lift * up, za: near, zb: far }, { s, step: lift * up, za: far, zb: near });
          }
        }
        for (const { s, step, za, zb } of tries) {
          const x1 = (s > 0 ? Math.max(a.x, b.x) : Math.min(a.x, b.x)) + (s * ductSlack) / 2;
          if (Math.abs(x1 - rack.x) > 0.215) continue;
          const along = [new THREE.Vector3(a.x, duct + step, za), new THREE.Vector3(x1, duct + step, za), new THREE.Vector3(x1, duct - step, zb), new THREE.Vector3(b.x, duct - step, zb)];
          const out = [a.clone(), new THREE.Vector3(a.x, a.y, a.z + routeLead)], home = [new THREE.Vector3(b.x, b.y, b.z + routeLead), b.clone()];
          const fold = [[...out, new THREE.Vector3(a.x, a.y, za), ...along, new THREE.Vector3(b.x, b.y, zb), ...home], [...out, ...along, ...home],
            [...out, new THREE.Vector3(a.x, a.y, za), ...along, ...home], [...out, ...along, new THREE.Vector3(b.x, b.y, zb), ...home]].find((p) => fits(p, minBend));
          if (fold) return [fold];
        }
      }
      const face = Math.max(a.z, b.z), out = routeRigid + R * 1.02, dx = b.x - a.x, dir = Math.sign(dx) || 1;
      for (const z of [0.044, 0.05, 0.038].map((v) => face + v - (laneA % 3) * routeRadius * 2.2)) { // through the fingers and along inside the manager
        const ends = [a.clone(), new THREE.Vector3(a.x, a.y, a.z + out)], home = [new THREE.Vector3(b.x, b.y, b.z + out), b.clone()];
        const through = deviceSpanAt(rack, duct)!, clear = (x: number) => { const [g0, g1] = gapAt(rack, through, x), room = routeRadius + 0.0006; return THREE.MathUtils.clamp(x, g0 + room, Math.max(g0 + room, g1 - room)); };
        for (const lift of Math.abs(dx) > 0.03 ? [1.12, 1, 0.7] : []) {
          const [sa, sb] = [a, b].map((p) => new THREE.Vector3(p.x, p.y, p.z + routeRigid + 0.001 + R * lift)) as [THREE.Vector3, THREE.Vector3];
          const at = [clear(a.x), clear(b.x)] as [number, number], way = () => [a.clone(), sa, new THREE.Vector3(at[0], duct, z), new THREE.Vector3(at[1], duct, z), sb, b.clone()];
          let deep = 1;
          // the turns are wide: the corner lies a little to the side of the gap the lead passes through
          for (const end of [0, 1, 0] as const) {
            const from = at[end];
            let best = from;
            for (const off of [0, 0.006, -0.006, 0.012, -0.012, 0.018, 0.024]) {
              at[end] = from + (end ? dir : -dir) * off;
              const now = fits(way(), minBend) ? intoFingers(rack, through, routedCurve(way(), minBend)) : 1;
              if (now < deep) { deep = now; best = at[end]; }
              if (deep < 0.0004) { const pts = way(); fingered.add(pts); return [pts]; }
            }
            at[end] = best;
          }
        }
        for (const q of Math.abs(dx) > 0.09 ? [0.035, 0.02] : []) {
          const pts = [...ends, new THREE.Vector3(a.x + dir * q, duct, z), new THREE.Vector3(b.x - dir * q, duct, z), ...home];
          if (fits(pts, minBend)) return [pts];
        }
      }
      const square = [a.clone(), new THREE.Vector3(a.x, a.y, a.z + routeLead), new THREE.Vector3(a.x, a.y, zc), new THREE.Vector3(a.x, duct, zc),
        new THREE.Vector3(b.x, duct, zc), new THREE.Vector3(b.x, b.y, zc), new THREE.Vector3(b.x, b.y, b.z + routeLead), b.clone()];
      // a port right next to the manager has no room for two square corners: the lead sweeps into it as one S-bend
      const sweep = [a.clone(), new THREE.Vector3(a.x, a.y, a.z + routeLead), new THREE.Vector3(a.x, duct, zc),
        new THREE.Vector3(b.x, duct, zc), new THREE.Vector3(b.x, b.y, b.z + routeLead), b.clone()];
      // ports almost above each other: one bend point in the manager
      const straight = [a.clone(), new THREE.Vector3(a.x, a.y, a.z + routeLead), new THREE.Vector3((a.x + b.x) / 2, duct, face + 0.046),
        new THREE.Vector3(b.x, b.y, b.z + routeLead), b.clone()];
      const pts = [square, sweep, straight].find((p) => fits(p, minBend));
      if (pts) return [pts];
    }
    for (const side of managerSides(rack, chanA)) {
      for (const [ua, ub, sweep] of combos.flatMap(([u, v]) => (rearA && rearB ? [[u, v, false]] : [[u, v, true], [u, v, false]]) as [boolean, boolean, boolean][])) {
        const aim = (to: 1 | -1) => { laneDir = to; }, down = Math.sign(b.y - a.y) || 1;
        aim(down as 1 | -1);
        let legA = channelLeg(a, rack, side, laneA, minBend, ua, undefined, sweep);
        let legB = channelLeg(b, rack, side, laneB, minBend, ub, undefined, sweep);
        const inChannel = !viaPost && rearA === rearB && Math.abs(legA.y - legB.y) < 1e-4;
        const z = inChannel || (rearA && rearB) ? Math.max(legA.lz, legB.lz) : bundleZ(rack);
        laneRoom = Math.min(ROOMY, Math.floor(Math.abs(legA.y - legB.y) * 50) / 50); // in steps, so known legs are found again
        legA = channelLeg(a, rack, side, laneA, minBend, ua, z, sweep);
        aim(-down as 1 | -1);
        legB = channelLeg(b, rack, side, laneB, minBend, ub, z, sweep);
        laneRoom = ROOMY;
        aim(1);
        if (!(viaPost && !rearA) && rearA === rearB && Math.abs(legA.y - legB.y) < 1e-4) {
          // same channel: run straight along it, never out to the manager and back
          const gap = Math.abs(a.x - b.x) / 2 - R * 0.5, faceA = channelLeg(a, rack, side, laneA, minBend, ua, z, true, a.x + Math.sign(b.x - a.x) * gap), faceB = channelLeg(b, rack, side, laneB, minBend, ub, z, true, b.x + Math.sign(a.x - b.x) * gap);
          if (sweep) candidates.push([...faceA.points.slice(0, faceA.head), ...faceB.points.slice(0, faceB.head).reverse()]);
          legA = channelLeg(a, rack, side, laneA, minBend, ua, z, false);
          legB = channelLeg(b, rack, side, laneB, minBend, ub, z, false);
          candidates.push([...legA.points.slice(0, legA.head), ...legB.points.slice(0, legB.head).reverse()]);
          if (rearA) continue;
          // ports too close for two corners: a flat loop in the channel, B's channel run one loop further forward
          const legB2 = channelLeg(b, rack, side, laneB, minBend, ub, z + R * 2.2, false);
          const s = Math.sign(side - a.x) || 1, ox = (s > 0 ? Math.max(a.x, b.x) : Math.min(a.x, b.x)) + s * R * 2.2;
          candidates.push([
            ...legA.points.slice(0, 4), new THREE.Vector3(ox, legA.y, z), new THREE.Vector3(ox, legA.y, legB2.lz),
            ...legB2.points.slice(0, 4).reverse(),
          ]);
          continue;
        }
        const dy = Math.abs(legA.y - legB.y);
        // rear legs meet the other end in the side lane
        if (dy >= R * 2.1 || rearA || rearB) {
          candidates.push([...legA.points, ...legB.points.slice().reverse()]);
          continue;
        }
        // close channels: bridge above/below behind the lane, or U-turn outward with the B end one loop further forward
        const above = Math.max(legA.y, legB.y) + R * 2.2, below = Math.min(legA.y, legB.y) - R * 2.2;
        const bridgeY = above < rack.h - 0.05 ? above : below;
        const innerZ = z - Math.max(0.045, R * 2.5);
        candidates.push([
          ...legA.points, new THREE.Vector3(legA.lx, bridgeY, z), new THREE.Vector3(legA.lx, bridgeY, innerZ),
          new THREE.Vector3(legB.lx, bridgeY, innerZ), new THREE.Vector3(legB.lx, legB.y, innerZ),
          ...legB.points.slice().reverse(),
        ]);
        const legB2 = channelLeg(b, rack, side, laneB, minBend, ub, z + R * 2.1, sweep);
        const ox = legA.lx + (Math.sign(legA.lx - rack.x) || 1) * R * 1.1;
        candidates.push([
          ...legA.points, new THREE.Vector3(ox, legA.y, z), new THREE.Vector3(ox, legB2.y, legB2.lz),
          ...legB2.points.slice().reverse(),
        ]);
      }
    }
    return candidates;
  }

  /** Cross-rack / tray run. Both ends rise through their own exit to tray
   *  height before the horizontal tray span, so no strand cuts the roof. */
  function crossRackCurve(
    a: THREE.Vector3, b: THREE.Vector3, chanA: number, chanB: number,
    exitA: ExitRef, exitB: ExitRef, laneA: number, laneB: number, runIx: number,
    minBend: number, trayY: number,
  ) {
    const legA = exitLeg(a, exitA.rack, chanA, laneA, exitA, minBend, trayY);
    const legB = exitLeg(b, exitB.rack, chanB, laneB, exitB, minBend, trayY);
    const la = legA.landing, lb = legB.landing;
    const tz = tzOf(runIx);
    const pts = [...legA.points.slice(0, -1), ...overRail(la.x, la.z, trayY, tz), ...overRail(lb.x, lb.z, trayY, tz).reverse(), ...legB.points.slice(0, -1).reverse()];
    return routedCurve(pts, minBend);
  }

  /** One-ended link: rise through the rack's exit and terminate as a capped
   *  continuation inside the overhead tray. */
  /** The level runs of `path` sag a little from one hook to the next. */
  function inHooks(path: THREE.CurvePath<THREE.Vector3>, hooks: readonly THREE.Vector3[]) {
    const out = new THREE.CurvePath<THREE.Vector3>();
    for (const c of path.curves as THREE.Curve<THREE.Vector3>[]) {
      const line = c instanceof THREE.LineCurve3 && Math.abs(c.v1.y - c.v2.y) < 1e-4 && hooks[0] && c.v1.y > hooks[0].y - 0.01 ? c : undefined, len = line?.getLength() ?? 0;
      if (!line || len < 0.3) { out.add(c); continue; }
      const along = line.v2.clone().sub(line.v1).divideScalar(len), held = hooks.flatMap((h) => {
        const q = h.clone().sub(line.v1).setY(0), t = q.dot(along);
        return t > 0.05 && t < len - 0.05 && q.addScaledVector(along, -t).length() < 0.06 ? [t] : [];
      }).sort((a, b) => a - b);
      [0, ...held, len].reduce((from, to) => {
        out.add(new SlackRun(line.v1.clone().addScaledVector(along, from), line.v1.clone().addScaledVector(along, to), new THREE.Vector3(0, -HOOK_SAG * ((to - from) / HOOK_SPAN) ** 2, 0)));
        return to;
      });
    }
    return out;
  }
  function externalCableCurve(
    a: THREE.Vector3, chanA: number, trayY: number, laneA: number, exitA: ExitRef, rackA: RackEntry, runIx = 0,
    minBend = 0.02, _faceplateClearance = 0, wall?: { x: number; z: number; up?: number; through?: boolean; way?: RoomWay },
  ) {
    const leg = exitLeg(a, rackA, chanA, laneA, exitA, minBend, trayY);
    const ea = leg.landing;
    const way = wall?.way, tz = way ? way.points[0]!.z : tzOf(runIx);
    const dir = ea.x > rackA.x ? -1 : 1;
    const pts = [...leg.points.slice(0, -1), ...overRail(ea.x, ea.z, trayY, tz)];
    if (way) {
      // along the tray, up the ladder beside the racks, and from hook to hook
      const climb = way.points[0]!.x - way.riser.out * way.low;
      // it comes in over those that lie there already, then sinks into its lane
      const over = pts[pts.length - 1]!, toLane = climb - over.x;
      for (const p of pts.slice(-2)) p.y += 0.02;
      if (Math.abs(toLane) > 0.3) pts.push(new THREE.Vector3(over.x + Math.sign(toLane) * 0.2, trayY + ON_RUNGS + way.low, tz));
      pts.push(new THREE.Vector3(climb, trayY + ON_RUNGS + way.low, tz), new THREE.Vector3(climb, way.high, tz));
      const rest = way.points.slice(1).map((p) => new THREE.Vector3(p.x, way.high, p.z)), last = rest.pop()!, before = rest[rest.length - 1] ?? pts[pts.length - 1]!;
      const along = last.clone().sub(before).normalize(), down = [way.end.clone().setY(way.high), way.end];
      if (way.loop === null) return inHooks(routedCurve([...pts, ...rest, last.clone().addScaledVector(along, -Math.min(0.3, last.distanceTo(before) / 2)), ...down], minBend), way.hooks);
      const loopAt = last.clone().addScaledVector(along, -0.25), route = inHooks(routedCurve([...pts, ...rest, loopAt], minBend), way.hooks), ok = routeOk;
      route.add(new SpareLoop(loopAt, along, way.loop, 0.04));
      for (const c of routedCurve([loopAt, ...down].map((p, i) => (i < 2 ? p.clone().setY(way.high - 0.04) : p)), minBend).curves) route.add(c);
      routeOk &&= ok;
      return route;
    }
    if (wall) { // along the row, over the branch to the wall, through the entry and down into the pipe outside
      const x = wall.x + (wall.up ? 0 : ((runIx % 5) - 2) * 0.012), high = trayY + ON_RUNGS + (wall.up ?? 0), out = wall.z + Math.sign(wall.z) * WALL_PIPE;
      pts.push(new THREE.Vector3(x, trayY + ON_RUNGS, tz));
      if (wall.up) pts.push(new THREE.Vector3(x, high, tz));
      if (wall.through === false) pts.push(new THREE.Vector3(x, high, wall.z)); // the other row's half comes to meet it
      else pts.push(new THREE.Vector3(x, high, out), new THREE.Vector3(x, high - 0.362, out));
    } else pts.push(new THREE.Vector3(ea.x + dir * Math.max(0.12, minBend * 4.2), trayY + ON_RUNGS, tz));
    return routedCurve(pts, minBend);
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
    // Housings stay dark like the real parts; the jacket-coloured strain
    // relief below carries the cable/media colour.
    if (vendor.includes('cisco')) return new THREE.Color(0x173b52);
    if (vendor === 'fs' || vendor.includes('fs.com')) return new THREE.Color(0x174c47);
    if (vendor.includes('coherent')) return new THREE.Color(0x4a3020);
    return base.clone().multiplyScalar(0.45);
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
    spare?: { curve: THREE.Curve<THREE.Vector3>; spec: CoilSpec }, loose = false, routeM = curve.getLength(),
  ) {
    const profile = selectedProfile ?? resolveCableProfile(mediaKey, endpointTypes, curve.getLength());
    const pair = mats.media[mediaKey]!;
    const zip = ZIP_CORD.has(mediaKey), legR = zip ? profile.radiusM / 2 : profile.radiusM;
    const endFam = (i: 0 | 1) => connectorFamilyForEndpoint(mediaKey, endpointTypes?.[i], endpoints?.[i]);
    const endOf = (i: 0 | 1): CableEnd | undefined => {
      if (i && stubEnd) return undefined;
      const fit = plugFit(endFam(i));
      return { free: fit.free, boot: { ...fit.boot, r0: fit.boot.r0 * legR, r1: fit.boot.r1 * legR }, spread: zip ? fit.spread : undefined, tint: tintOver(MEDIA[mediaKey]!.boot, MEDIA[mediaKey]!.jacket) };
    };
    let geo = cableGeometry(curve, legR, zip ? 2 : 1, [endOf(0), endOf(1)], (zip ? 8 : 12) + smoother);
    if (spare) { // one mesh with its cable: no extra draw call, and a click on the coil is a click on the cable
      const whole = mergeGeometries([geo, cableGeometry(spare.curve, legR, zip ? 2 : 1, undefined, 8)], false)!;
      geo.dispose();
      geo = whole;
    }
    const mesh = new THREE.Mesh(track(geo), pair.jk);
    mesh.userData.litMaterial = pair.jk;
    mesh.userData.dimMaterial = pair.jkDim;
    mesh.name = 'cable-' + mediaKey + '-' + meta.name;
    mesh.userData.link = meta;
    const routePoints = curve.getSpacedPoints(160);
    mesh.userData.routePoints = routePoints;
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
    if (stockLengthM && loopSpec && !spare && !loose) {
      let bestT = 0;
      let bestDelta = Infinity;
      for (let i = 1; i < 80; i++) {
        const t = i / 80;
        const p = curve.getPointAt(t);
        const delta = Math.abs(p.z) > 0.1 || [...drops.values()].some((d) => Math.abs(d.x - p.x) < 0.16) ? Infinity : Math.abs(p.y - (trayY - .018)); // on the rungs, clear of the cables that come over the rail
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
              anchor.y + profile.radiusM * 4 + .008 + turn * profile.radiusM * 2.2, // on top of what lies there
              centreZ + rr * Math.sin(theta),
            ));
          }
          const loopCurve = new THREE.CatmullRomCurve3(points, false, 'centripetal', .5);
          const loopGeo = track(cableGeometry(loopCurve, legR, zip ? 2 : 1, undefined, 8));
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
    if (stubEnd && !joinedEnd) {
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
    const inPlug = Math.min(0.004, 0.003 / Math.max(0.1, curve.getLength())); // the plug lies the way the cable runs inside it, however long the cable is
    for (const [endIndex, t] of [[0, inPlug], [1, 1 - inPlug]] as const) {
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
      const fam = endFam(endIndex);
      const bootGeo = fam ? getBootGeometry(fam) : undefined;
      if (fam && bootGeo) {
        const tip = curve.getPointAt(t < 0.5 ? 0 : 1).addScaledVector(inwardAxis, plugFit(fam).seat);
        const put = (f: BootFamily, inward: number, color: THREE.Color) => bootInstances[f].push({
          pos: tip.clone().addScaledVector(inwardAxis, inward), quat: q.clone(), color,
        });
        const white = new THREE.Color(0xffffff);
        // a module head keeps its own metal and plastic colours with a hint of the vendor's; the plug in it takes the cable's
        put(opticFor(fam, mediaKey), 0, fam === 'lc' ? pair.bt.color.clone() : fam === 'rj45' ? white
          : white.clone().lerp(connectorVariantColor(endpoints?.[endIndex]?.vendor, white), 0.35));
        if (fam === 'rj45') put('rj45-hood', 0, pair.bt.color.clone());
        if (fam === 'sfp-rj45') { put('rj45', -0.0102, white); put('rj45-hood', -0.0102, pair.bt.color.clone()); }
        if (fam === 'sfp-lc' || fam === 'qsfp-lc') put('lc', fam === 'sfp-lc' ? 0.003 : -0.0015, pair.bt.color.clone());
        if (fam.startsWith('qsfp-')) {
          bootInstances['qsfp-pull-loop'].push({
            pos: tip, quat: q.clone(),
            color: connectorVariantColor(endpoints?.[endIndex]?.vendor, pair.bt.color),
          });
        }
        if (fam === 'sfp-dac' || fam === 'sfp-lc' || fam === 'sfp-rj45') {
          connectorLatchInstances.push({
            pos: tip.clone().addScaledVector(inwardAxis, -0.0015),
            quat: q.clone(),
            color: new THREE.Color(0xb8bec7),
          });
        }
        continue;
      }
      const fallbackFam = fam ?? 'coax';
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
      } else if (fallbackFam === 'coax') {
        add(new THREE.Mesh(track(new THREE.CylinderGeometry(0.0062, 0.0062, 0.009, 6)), mats.plugClip), -0.0055).name = 'coax-nut';
        add(new THREE.Mesh(track(new THREE.CylinderGeometry(0.0046, 0.0046, 0.006, 14)), mats.handle), 0.001).name = 'coax-ferrule';
      } else {
        // LC duplex: two ferrule bodies under one uniboot clip
        for (const off of [-0.0033, 0.0033]) {
          const leg = box(0.0054, 0.024, 0.0054, mats.plugClip, 'lc-connector');
          add(leg, 0).position.x += off;
        }
        add(box(0.0128, 0.0075, 0.0062, mats.handle, 'lc-uniboot-clip'), -0.014);
      }
    }
    const length = routedLength;
    registry.cables.push({
      mesh, parts, serviceLoops, curve, routePoints, mediaKey, meta, length,
      profileKey: profile.key, radiusM: profile.radiusM,
      minBendM: profile.minBendM,
      minCoilDiameterM: profile.minCoilDiameterM,
      serviceLoopAllowed: profile.serviceLoopAllowed !== false,
      faceplateClearanceM: profile.faceplateClearanceM,
      stockLengthM,
      excessLengthM,
      loose, coil: spare?.spec, routeM,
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
    cvs.width = Math.max(512, Math.ceil(text.length * 23 + 36)); // monospace, 23 px a character
    cvs.height = 96;
    const ctx = cvs.getContext('2d')!;
    ctx.fillStyle = 'rgba(15,15,14,0.86)';
    ctx.beginPath();
    ctx.roundRect(2, 20, cvs.width - 4, 56, 12);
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
    sprite.scale.set((0.86 * cvs.width) / 512, 0.161, 1);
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
    const x = cursor + (s.outer ?? s.w) / 2000;
    cursor += (s.outer ?? s.w) / 1000 + gap;
    return x;
  });
  const rowWidth = lines ? Math.max(...lines.size.map((s) => s.w)) : cursor - gap;
  const rowOffset = rowWidth / 2;
  const xOf = new Map<string, number>();
  bays.forEach((b, i) => {
    const x = rawX[i]! - rowOffset;
    xOf.set(b.key, x);
    root.add(buildRack(b.key, b.enclosure, x, b.ruHeight, b.devices, b.powerDomain ?? 'ac', b.outletStandard));
  });
  for (const b of bays) {
    for (const def of b.devices) registry.racks[b.key]!.group.add(buildDevice(def, b.key));
  }

  root.updateMatrixWorld(true); // port anchors are read in world space below

  const trayY = part?.trayY ?? lines?.trayY ?? topOfRacks(bays);
  // Same 0.1m overhang past the row on both ends (mirrors the left edge
  // below) — used to derive from the decorative CPI cabinet's position, but
  // that prop never belonged in the scene (Slice G bug 1: it drew a second,
  // user-never-added rack next to whatever the user actually built).
  const meets = part?.crossX;
  const above = lines?.above ?? (opts.room && !part ? ceilingWays(input, opts.room, [{ half: rowOffset, z: 0, front: 1, sides: [-1, 1], has: (id) => !!registry.devices[id] }], trayY) : undefined);
  const climbs = part?.riserX ?? (lines ? 0 : above?.plan.risers[0]?.x ?? 0);
  if (bays.length) root.add(buildTray(Math.min(-rowOffset - 0.1, climbs, meets && meets < 0 ? meets - 0.33 : 0), Math.max(rowOffset + 0.1, climbs, meets && meets > 0 ? meets + 0.33 : 0), trayY));
  if (above?.plan.ways.size) hall.add(buildCeilingPath(above, trayY));

  // vertical manager channel per bay: between the 19" rail and the side panel
  const chanOf = new Map<string, number>();
  bays.forEach((b, i) => chanOf.set(b.key, xOf.get(b.key)! + specs[i]!.w / 2000 - SIDE_LANE));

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
  /** The route with the widest turns that still fit, down to the medium's own minimum bend. */
  const relaxed = (make: () => THREE.Curve<THREE.Vector3>) => {
    for (comfort of [1.6, 1.3, 1]) {
      routeOver = false;
      fingersUsed.clear();
      const curve = make();
      if (comfort !== 1 && [...fingersUsed].some(([duct, rack]) => intoFingers(rack, duct, curve) > 0.0004)) continue; // wider turns would cut through the manager
      if ((routeOk && !routeOver) || comfort === 1) { comfort = 1; return curve; }
    }
    return make();
  };
  /** A dressed run under its own weight: held by its plugs and by the ties of the vertical manager, it rests on the fingers of the
   *  horizontal manager it goes through. Without one it hangs, down to the next thing below it. */
  const hung = (curve: THREE.Curve<THREE.Vector3>, media: string, ends: readonly (string | undefined)[], order: number, profile: CableProfile, /** Longer than it is sold it cannot be. */ stock = Infinity, onSite = false): THREE.Curve<THREE.Vector3> => {
    if (opts.gravity === false || registry.instancer.large || stock - curve.getLength() < 0.015) return curve; // a cord used to its last centimetre has nothing to hang with
    const step = 0.012, all = curve.getSpacedPoints(Math.max(8, Math.ceil(curve.getLength() / step))), body = (onSite ? CABLE_BODIES[media + '_solid'] : undefined) ?? CABLE_BODIES[media] ?? CABLE_BODIES.cat6a!;
    const settle = (pts: THREE.Vector3[], key: string): THREE.Vector3[] => {
      const rack = registry.racks[key]!, front = rack.d / 2 - EAR_FRONT;
      if (pts[0]!.z < front - 0.03) return pts; // a port at the rear
      const lane = pts.findIndex((p) => Math.abs(p.x - rack.x) > 0.2475 + wider(rack)), last = lane < 0 ? pts.length - 1 : lane; // held where it goes round the rail
      if (last < 10 || (lane < 0 && pts.some((p) => p.z < front - 0.03))) return pts;
      const part = pts.slice(0, last + 1).map((p) => p.clone()), n = part.length - 1, face = rack.d / 2 - EAR_FRONT, reach = face + 0.076;
      deviceSpanAt(rack, 0);
      const spans = (spanCache.get(rack) ?? []).filter((s) => s.hi > Math.min(...part.map((p) => p.y)) - 0.25 && s.lo < Math.max(...part.map((p) => p.y)) + 0.05);
      const inside = spans.some((s) => s.duct && part.some((p) => Math.abs(p.x - rack.x) < 0.2415 && p.y > s.lo && p.y < s.hi && p.z < reach));
      if (inside) return pts; // it lies on the fingers all the way: nothing left to hang
      const obstacles = spans.map((s): Obstacle => ({ lo: [rack.x - 0.2415, s.lo, -rack.d / 2], hi: [rack.x + 0.2415, s.hi, s.duct ? reach : face + 0.002] }));
      obstacles.push({ lo: [rack.x - 0.3, 0, rack.d / 2 + 0.012], hi: [rack.x + 0.3, rack.h, rack.d / 2 + 0.3] }); // the door has to close
      for (const side of [-1, 1]) obstacles.push({ lo: [side < 0 ? rack.x - 0.246 - wider(rack) : rack.x + 0.22, 0, face - 0.03], hi: [side < 0 ? rack.x - 0.22 : rack.x + 0.246 + wider(rack), rack.h, face] }); // the rails
      const stiff = Math.round(0.022 / step), o = part[0]!, id = [media, onSite, order % 27, Number.isFinite(stock) ? Math.min(0.03, stock - curve.getLength()) : 1, ...[part[n >> 2]!, part[n >> 1]!, part[(3 * n) >> 2]!, part[n]!].flatMap((p) => [p.x - o.x, p.y - o.y, p.z - o.z]), ...obstacles.flatMap((q) => [...q.lo, ...q.hi].map((v, i) => v - [o.x, o.y, o.z][i % 3]!))].map((v) => (typeof v === 'number' ? v.toFixed(3) : v)).join();
      let rel = hungShapes.get(id);
      if (!rel) {
        const limit = profile.minBendM ?? 0.02, laid = part.map((p) => p.y);
        let least = limit * 0.8; // a soft cord hanging free gives a little rather than stand up as an arch
        search: for (const low of lane < 0 ? [0.06, 0.03, 0] : [0.045, 0.02, 0]) {
          // nothing carries it: it starts out hanging between the plug and the rail
          const a = laid[stiff + 1]!, b = laid[n - 1]!;
          for (let k = stiff + 2; k < n - 1; k++) { const t = (k - stiff - 1) / (n - stiff - 2); part[k]!.y = a + (b - a) * t - low * n * step * Math.sin(Math.PI * t); }
          const length = part.reduce((m, p, i) => (i ? m + p.distanceTo(part[i - 1]!) : 0), 0);
          for (const wish of [0.035, 0.015, 0.003]) {
            const slack = Math.min(wish, Math.max(0, (stock - 0.004 - curve.getLength()) / 2 / length));
            const rest = settleCable({ start: part, body, obstacles, nodes: n, lengthM: length * (1 + slack), held: (k, m) => k <= stiff || (lane < 0 ? k >= m - stiff : k >= m - 1) }, 90);
            // no corner where the hanging part meets the tied one
            const whole = [...rest, ...pts.slice(last + 1, last + 12).map((p) => p.clone())];
            even(whole, 3, Math.min(whole.length - 4, last + 5), 8);
            const bend = tightestBend(finely(whole).slice(4, -10));
            if (bend < limit * 1.02 && bend <= least) continue;
            rel = whole.slice(0, last + 1 + 5).map((p) => p.clone().sub(o));
            if (bend >= limit * 1.02) break search;
            least = bend;
          }
        }
        rel ??= pts.slice(0, last + 1 + 5).map((p) => p.clone().sub(o)); // no way to hang without a kink: it stays as it was laid
        if (hungShapes.size > 600) hungShapes.clear();
        hungShapes.set(id, rel);
      }
      return [...rel.map((p) => p.clone().add(o)), ...pts.slice(last + 1 + 5)];
    };
    let pts = all;
    if (ends[0]) pts = settle(pts, ends[0]);
    if (ends[1] && !(ends[0] === ends[1] && !pts.some((p) => { const r = registry.racks[ends[1]!]!; return Math.abs(p.x - r.x) > r.w / 2 - 0.068; }))) pts = settle([...pts].reverse(), ends[1]).reverse();
    pts = finely(pts);
    const near = Math.ceil(0.5 / 0.004); // the hanging ends must not bend much tighter than the line they were laid in
    if ([pts.slice(4, near), pts.slice(-near, -4)].some((q) => tightestBend(q) < (profile.minBendM ?? 0.02) * 0.78)) return curve;
    return new THREE.CatmullRomCurve3(pts, false, 'centripetal');
  };
  /** Where a cable comes to rest once nothing but its plugs, the roof grommet and the tray hold it: same cable, same length. */
  const fallen = (curve: THREE.Curve<THREE.Vector3>, media: string, keys: string[], order: number, stock: number | undefined, profile: CableProfile) => {
    const length = curve.getLength(), nodes = Math.min(140, Math.max(24, Math.ceil(length / 0.025))), stiff = Math.ceil(0.045 / (length / nodes));
    const obstacles: Obstacle[] = [];
    let roof = Infinity;
    for (const key of new Set(keys)) {
      const rack = registry.racks[key]!, half = rack.w / 2;
      roof = Math.min(roof, rack.h);
      for (const s of [-1, 1]) obstacles.push({ lo: [rack.x + s * (half - 0.015) - 0.02, 0, -rack.d / 2], hi: [rack.x + s * (half - 0.015) + 0.02, rack.h, rack.d / 2 - 0.03] });
      for (const d of Object.values(registry.devices)) {
        if (d.rackKey !== key) continue;
        const y = d.group.position.y, h = d.def.h * U / 2;
        // ponytail: cables do not feel each other, so each lies on its own thin layer in front of the faceplates
        obstacles.push({ lo: [rack.x - 0.24, y - h, -rack.d / 2], hi: [rack.x + 0.24, y + h, d.faceZ + 0.004 + (order % 7) * 0.0058] });
      }
    }
    const start = curve.getSpacedPoints(nodes), body = CABLE_BODIES[media] ?? CABLE_BODIES.cat6a!;
    const extra = Math.max(0, (stock ?? length) - length), spec = extra > 0.02 ? coilSpec(extra, profile.minBendM ?? 0.02, profile.radiusM, profile.minCoilDiameterM) : null;
    const free = start.flatMap((p, k) => (k > stiff && k < nodes - stiff && p.y <= roof - 0.03 ? [k] : []));
    const load = spec && free.length ? { node: free[free.length >> 1]!, kg: spec.usedM * body.massPerM } : undefined;
    const rest = settleCable({ start, body, obstacles, floorY: 0, nodes, load, lengthM: length + extra - (spec?.usedM ?? 0),
      held: (k, n, at) => k <= stiff || k >= n - stiff || at.y > roof - 0.03 }, 260);
    for (let k = 0; k < 6 && tightestBend(finely(rest).slice(4, -4)) < (profile.minBendM ?? 0.02) * 0.8; k++) even(rest, stiff, nodes - stiff, 1); // where it folded over an edge it lies a little rounder
    const at = new THREE.CatmullRomCurve3(rest, false, 'centripetal');
    if (!spec || !load) return { curve: at, spare: undefined };
    // the spare is still wound as it came out of the bag: it hangs from the cable, or lies on the floor when it reaches that far
    const p = rest[load.node]!, thick = coilThickness(spec, profile.radiusM), R = spec.radiusM, out = new THREE.Vector3(0, 0, 1);
    const lies = p.y < R;
    const centre = lies ? new THREE.Vector3(p.x, thick, p.z + R) : new THREE.Vector3(p.x, p.y - R, p.z + thick);
    return { curve: at, spare: { spec, curve: coilCurve(centre, lies ? new THREE.Vector3(0, 1, 0) : out, lies ? out.clone().negate() : new THREE.Vector3(0, 1, 0), spec, profile.radiusM) } };
  };
  const coilsAt: { x: number; y: number; z?: number; r: number; half?: number }[] = [];
  /** Hook-and-loop round a coil and its own cable, where the coil hangs from it. */
  const coilsBehind: { x: number; y: number; z: number; r: number; half: number; /** Flat against a power strip. */ side?: number }[] = [];
  const coilTies: { at: THREE.Vector3; size: THREE.Vector3; power: boolean; post: number; axis: 'x' }[] = [];
  const tieCoil = (top: THREE.Vector3, thick: number, r: number, power: boolean, post = top.x) =>
    coilTies.push({ at: top.clone(), size: new THREE.Vector3(0, 2 * thick + 2 * r, 2 * thick + 2 * r), power, post, axis: 'x' });
  /** The part of a dressed run that lies along a side post. */
  const postRun = (curve: THREE.Curve<THREE.Vector3>, margin: number) => curve.getSpacedPoints(120).flatMap((p) => {
    const rack = Object.values(registry.racks).find((q) => Math.abs(p.x - q.x) < q.w / 2);
    return rack && inLane(rack, p) && p.y > margin && p.y < rack.h - margin ? [{ p, rack }] : [];
  });
  /** The spare of a dressed run: strapped flat against the side post beside its bundle, on the tray, or hanging from its lowest point. */
  const woundUp = (curve: THREE.Curve<THREE.Vector3>, stock: number | undefined, profile: CableProfile) => {
    const spec = stock ? coilSpec(stock - curve.getLength() - 0.02, profile.minBendM ?? 0.02, profile.radiusM, profile.minCoilDiameterM) : null;
    if (!spec || profile.serviceLoopAllowed === false) return undefined;
    const pts = curve.getSpacedPoints(120), R = spec.radiusM, thick = coilThickness(spec, profile.radiusM), up = new THREE.Vector3(0, 1, 0);
    const clear = (x: number, y: number) => coilsAt.every((c) => Math.hypot(c.x - x, c.y - y) > c.r + R + 0.012);
    const place = (centre: THREE.Vector3, normal: THREE.Vector3, top: THREE.Vector3, x: number, y: number) => {
      coilsAt.push({ x, y, r: R });
      return { spec, curve: coilCurve(centre, normal, top, spec, profile.radiusM) };
    };
    const tray = pts.filter((p) => Math.abs(p.y - (trayY - 0.03)) < 0.03 && Math.abs(p.z) < 0.14);
    const atDrop = (x: number) => [...drops.values()].some((d) => Math.abs(d.x - x) < R + 0.07); // not on the cables that come over the rail there
    for (const p of tray.length > 8 && R < 0.12 ? tray.sort((a, b) => Math.abs(a.x - tray[0]!.x) - Math.abs(b.x - tray[0]!.x)) : []) {
      if (!atDrop(p.x) && clear(p.x, 100)) return place(new THREE.Vector3(p.x, p.y + thick + 0.004, 0), up, new THREE.Vector3(0, 0, 1), p.x, 100);
    }
    const posts = postRun(curve, 0);
    if (posts.length) {
      // anywhere along the post, nearest first: a coil away from the run is reached by a doubled strand, paid for with spare length
      const { p, rack } = posts[posts.length >> 1]!, spareM = 2 * Math.PI * R * spec.turns;
      const beside = rack.x + Math.sign(p.x - rack.x) * (rack.w / 2 - 0.032 + (rack.w < 0.56 ? 0.05 : 0)), layer = 2 * thick + 0.001;
      // the side of a rack is deep: behind the front coils there is room for a second and third column
      // and thin coils lie flat against each other, as many as the gap beside the units holds
      const layers = [0, 1, -1, 2, -2, 3, -3].filter((n) => Math.abs(n) * layer + thick < 0.022 || n === 0);
      const spots = Array.from({ length: 180 }, (_, k) => ({ dy: (k % 2 ? -1 : 1) * Math.ceil((k % 60) / 2) * 0.03, dz: Math.floor(k / 60) * (2 * R + 0.014) }))
        .sort((a, b) => Math.hypot(a.dy, a.dz) - Math.hypot(b.dy, b.dz)).flatMap((q) => layers.map((n) => ({ ...q, x: beside + n * layer })));
      for (const { dy, dz, x } of spots) {
        const y = p.y + dy, own = posts.reduce((m, q) => (Math.abs(q.p.y - y) < Math.abs(m.y - y) ? q.p : m), p);
        const reach = Math.hypot(own.y - y, dz), wound = reach < 0.02 ? spec : coilSpec(spareM - 2 * reach, profile.minBendM ?? 0.02, profile.radiusM, profile.minCoilDiameterM);
        if (!wound || y < wound.radiusM + 0.1 || y > rack.h - wound.radiusM - 0.1) continue;
        const z = own.z - wound.radiusM - dz;
        if (z < -rack.d / 2 + 0.2 || !coilsAt.every((c) => Math.abs(c.x - x) >= (c.half ?? 0.05) + thick || Math.hypot((c.z ?? z) - z, c.y - y) > c.r + wound.radiusM + 0.01)) continue;
        coilsAt.push({ x, y, z, r: wound.radiusM, half: thick });
        const ring = coilCurve(new THREE.Vector3(x, y, z), new THREE.Vector3(y > own.y ? -1 : 1, 0, 0), new THREE.Vector3(0, 0, 1), wound, profile.radiusM);
        if (reach < 0.02) return { spec: wound, curve: ring };
        const back = own.clone().add(new THREE.Vector3(0, 0, -profile.radiusM * 2));
        return { spec: { ...wound, usedM: wound.usedM + 2 * reach }, curve: new THREE.CatmullRomCurve3([own, own.clone().lerp(ring.points[0]!, 0.5), ...ring.points, back.clone().lerp(ring.points[0]!, 0.5), back], false, 'centripetal') };
      }
      // ponytail: every reachable spot is taken, so this coil is strapped in with its neighbours and may cut through one of them
      return { spec, curve: coilCurve(new THREE.Vector3(beside, Math.max(R + 0.1, Math.min(rack.h - R - 0.1, p.y)), p.z - R), new THREE.Vector3(1, 0, 0), new THREE.Vector3(0, 0, 1), spec, profile.radiusM) };
    }
    const low = pts.slice(20, 101).reduce((m, p) => (p.y < m.y ? p : m));
    return { ...place(new THREE.Vector3(low.x, Math.max(R + thick, low.y - R), low.z + thick), new THREE.Vector3(0, 0, 1), up, low.x, low.y - R), hangs: true };
  };
  /** Every run goes to the post that is nearest to its ports, as a rack is dressed by hand: the left half to the left, the right half to the right.
   *  Where a -48 V plant has its leads on one post, the data keeps to the other as long as it fits in one bundle. */
  const sideOf = new Map<string, 1 | -1>();
  for (const [key, rack] of Object.entries(registry.racks)) {
    const post = rack.w / 2 - 0.05;
    const runs = opts.links.flatMap((l, id) => {
      const xs = [l.a, l.b].flatMap(([d, port]) => (registry.devices[d]?.rackKey === key ? registry.devices[d]!.portRefs[port]?.x ?? [] : []));
      return xs.length && (l.cable?.dressing ?? 'auto') === 'auto' ? [{ id, left: xs.reduce((s, x) => s + Math.abs(x + post), 0), right: xs.reduce((s, x) => s + Math.abs(x - post), 0) }] : [];
    });
    // the leads of a -48 V plant count only where the data passes them
    const here = bays.find((q) => q.key === key)?.devices ?? [], dc = here.filter((d) => (d.chassisAsset && d.chassisAsset in DC_TERMINALS) || powerInletsForDevice(d).some((i) => i.domain === 'dc')), patched = here.filter((d) => opts.links.some((l) => l.a[0] === d.id || l.b[0] === d.id));
    const own = hasOwnPlant(here) && Math.min(...patched.map((d) => d.u)) < Math.max(...dc.map((d) => d.u + d.h));
    if (!own || runs.length > BUNDLE_MAX) for (const [id, side] of splitSides(runs, BUNDLE_MAX, own ? 1 : 0.2)) sideOf.set(`${rack.x}:${id}`, side);
  }
  /** Cables whose place is known but which have not been drawn yet: first they make room for each other. */
  interface Laid { media: string; /** Tied along a clear way: the others go round it. */ firm?: boolean; tied?: (p: THREE.Vector3) => boolean; curve: THREE.Curve<THREE.Vector3>; spare?: { curve: THREE.Curve<THREE.Vector3>; spec: CoilSpec; /** Hangs from its own cable, tied there. */ hangs?: boolean }; radiusM: number; minBendM?: number; holdM?: number; draw: (curve: THREE.Curve<THREE.Vector3>, spare: Laid['spare']) => void }
  /** Where a cable may be moved to when it makes way for another: never into a rail, a post, a finger or a unit. */
  const roomFor: Limit = (p, r) => {
    if (Math.abs(p.z) < 0.12 && Math.abs(p.y - trayY) < 0.05) return [-99, Math.min(p.y, trayY - 0.03 + ON_RUNGS), -99, 99, 99, 99]; // on the rungs of the tray
    const rack = Object.values(registry.racks).find((q) => Math.abs(p.x - q.x) < q.w / 2);
    if (!rack || p.y > rack.h || p.y < 0) return null;
    const dx = p.x - rack.x, s = Math.sign(dx) || 1, face = rack.d / 2 - EAR_FRONT, out = [-99, -99, -99, 99, 99, 99], side = Math.abs(dx);
    if (p.z < rack.d / 2 - LANE_BACK - 0.12 && side < rack.w / 2 - 0.06) return null;
    const across = (from: number, to: number) => { const e = [rack.x + s * (from + r), rack.x + s * (to - r)].sort((a, b) => a - b); if (e[1]! - e[0]! < 0.13) { out[0] = e[0]!; out[3] = e[1]!; } };
    const out0 = wider(rack);
    if (side > 0.2465 + out0) {
      if (p.z > face - 0.019) across(0.2455 + out0, Math.max(0.2595 + out0, rack.w / 2 - 0.0405));
      else {
        const ring = RAIL_BASE_M + Math.round((p.y - RAIL_BASE_M) / (2 * U)) * 2 * U, beside = Math.abs(p.y - ring);
        across(beside < 0.012 && p.z < rack.d / 2 - LANE_BACK ? 0.25 + out0 : 0.2475 + out0, rack.w / 2 - 0.0145); // clear of the inside bar of a ring
        out[5] = face - 0.018 - r;
        if (p.z < face - 0.024 - r * 0.7) { if (beside < 0.016) out[5] = face - 0.024 - r; } // behind the front of the ring
        else if (beside < 0.02) out[p.y > ring ? 1 : 4] = ring + Math.sign(p.y - ring) * Math.min(beside, 0.005 + r); // slipping in beside it
        const bar = rack.d / 2 - LANE_BACK - 0.0385; // coming in from the side: over or under the bar of the ring there
        if (beside < 0.03 && Math.abs(p.z - bar) < 0.037 + r && Math.abs(side - rack.w / 2 + SIDE_LANE + 0.0195) < 0.0015 + r) out[p.y > ring ? 1 : 4] = ring + Math.sign(p.y - ring) * (0.0035 + r);
      }
      return out;
    }
    if (p.z < face - 0.004) return null;
    out[2] = face + 0.003 + r;
    deviceSpanAt(rack, 0);
    const span = p.z < face + 0.076 ? (spanCache.get(rack) ?? []).find((q) => q.duct && p.y > q.lo - 0.006 && p.y < q.hi + 0.006) : undefined;
    if (!span) return out;
    out[5] = face + 0.072 - r;
    if (p.y > span.lo + 0.0027 + r * 0.7 && p.y < span.hi - 0.0027 - r * 0.7) { out[1] = span.lo + 0.0027 + r; out[4] = span.hi - 0.0027 - r; }
    else { const [g0, g1] = gapAt(rack, span, p.x); out[0] = g0 + r; out[3] = Math.max(g0 + r, g1 - r); }
    return out;
  };
  const solid: SolidCable[] = []; // everything already in its final place
  const makeRoom = (laid: readonly Laid[], depth?: (p: THREE.Vector3, r: number) => number) => {
    const bodies: SolidCable[] = laid.flatMap((c) => [{ curve: registry.instancer.large ? c.curve : lieRight({ curve: c.curve, mediaKey: c.media, minBendM: c.minBendM, tied: c.tied }, depth && ((p) => depth(p, c.radiusM))), radiusM: c.radiusM, minBendM: c.minBendM, holdM: c.holdM, fixed: c.firm, soft: !c.media.startsWith('pwr') }, ...(c.spare ? [{ curve: c.spare.curve, radiusM: c.radiusM, coil: true }] : [])]);
    const placed: THREE.Curve<THREE.Vector3>[] = registry.instancer.large ? bodies.map((c) => c.curve) : solidCables([...solid, ...bodies], undefined, roomFor).slice(solid.length);
    // making way may have bent one too tight: it is drawn out again as far as the others leave it room
    const taken = new Map<THREE.Curve<THREE.Vector3>, THREE.Vector3[]>(), along = (c: THREE.Curve<THREE.Vector3>) => { let p = taken.get(c); if (!p) taken.set(c, p = c.getSpacedPoints(Math.ceil(c.getLength() / 0.005))); return p; };
    let first = 0;
    for (const c of laid) {
      const at = first, body = { curve: placed[at]!, mediaKey: c.media, minBendM: c.minBendM, tied: c.tied };
      first += c.spare ? 2 : 1;
      if (!depth || registry.instancer.large || badness(body) <= 1) continue;
      const own = new THREE.Box3().setFromPoints(body.curve.getSpacedPoints(60)).expandByScalar(0.02);
      const others = [...solid, ...bodies.map((b, i) => ({ ...b, curve: placed[i]! }))].flatMap((b) => (b.curve === body.curve ? [] : along(b.curve).filter((p) => own.containsPoint(p)).map((p) => ({ p, r: b.radiusM }))));
      placed[at] = lieRight(body, (p) => others.reduce((m, o) => Math.max(m, c.radiusM + o.r - o.p.distanceTo(p)), depth(p, c.radiusM)));
    }
    let k = 0;
    for (const c of laid) {
      const curve = placed[k++]!, spare = c.spare && { ...c.spare, curve: placed[k++]! };
      solid.push({ curve, radiusM: c.radiusM, fixed: true });
      if (spare) solid.push({ curve: spare.curve, radiusM: c.radiusM, fixed: true, coil: true });
      c.draw(curve, spare);
    }
  };
  // the back wall, and where the lines to a provider go through it: behind the first rack that has one
  const rackDepth = Math.max(...bays.map((b) => registry.racks[b.key]!.d)), rowFront = rackDepth / 2 + 0.05;
  const wallZ = lines ? lines.wallZ : opts.room ? rowFront - Math.max(1, Math.round((opts.room.depth_m / 2 + rowFront) / 0.6)) * 0.6 : 0;
  const leaving = opts.room && opts.links.find((l) => l.outside && (registry.devices[l.a[0]] || registry.devices[l.b[0]]));
  const entry = lines ? (lines.leaves ? { x: lines.crossX, z: wallZ } : undefined) : leaving ? { x: registry.racks[rackOf(registry.devices[leaving.a[0]] ? leaving.a[0] : leaving.b[0])!]!.x, z: wallZ } : undefined;
  /** Height of the tray across the row ends, or of the branch to the wall. */
  const level = trayY + (lines ? CROSS_UP : 0);
  const over = lines ? lines.over : entry ? [wallZ, -0.14] as const : null;
  if (over) {
    const branch = buildTray(-(over[1] - over[0]) / 2, (over[1] - over[0]) / 2, 0);
    branch.name = lines ? 'cross-tray' : 'wall-branch-tray';
    branch.rotation.y = Math.PI / 2;
    branch.position.set(lines ? lines.crossX : entry!.x, level, (over[0] + over[1]) / 2);
    hall.add(branch);
  }
  if (entry) {
    const steel = track(mat('wall-entry', 0xb4b8bd, { roughness: 0.5, metalness: 0.3, vertexColors: true })), pipeTop = level - 0.28;
    for (const [family, y, z, tall] of [['wall-entry', level - 0.018, wallZ, 1], ['wall-conduit', OUTSIDE_Y, wallZ - WALL_PIPE, pipeTop - OUTSIDE_Y]] as const) {
      const geo = getBootGeometry(family);
      if (!geo) continue;
      const part = new THREE.Mesh(geo, steel);
      part.name = family;
      part.position.set(entry.x, y, z);
      part.scale.y = tall;
      part.raycast = () => {};
      hall.add(part);
    }
    const names = [...new Set(input.links.flatMap((l) => l.outside ?? []))];
    hall.add(makeLabel(`To ${names.slice(0, 2).join(', ')}${names.length > 2 ? ` +${names.length - 2}` : ''}`, new THREE.Vector3(entry.x, level + 0.2, wallZ + 0.1)));
  }
  const patches: Laid[] = [];
  for (const [i, l] of opts.links.entries()) {
    const free = l.cable?.dressing === 'loose';
    runSide = l.cable?.dressing === 'left' ? -1 : l.cable?.dressing === 'right' ? 1 : 0;
    runLink = i;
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
      const leadE = connectorLeadM(connectorFamilyForEndpoint(l.m, endpointType, endpoint));
      const route = (profile: CableProfile) => (routeOpen = true, routeRigid = plugFit(connectorFamilyForEndpoint(l.m, endpointType, endpoint)).free,
        routeLead = Math.max(leadE, profile.faceplateClearanceM ?? 0), routeRadius = profile.radiusM, relaxed(() => externalCableCurve(
        p, chanOf.get(key)!, trayY - 0.03, ln,
        exitPoint(registry.racks[key]!), registry.racks[key]!, routeIndex,
        profile.minBendM ?? 0.02, profile.faceplateClearanceM ?? 0, l.cross ?? (above?.ways.has(i) ? { x: 0, z: 0, way: above.ways.get(i) } : undefined) ?? (l.outside ? entry : undefined),
      )));
      let curve = route(cableProfile);
      const routedProfile = resolveCableProfile(l.m, selection, curve.getLength());
      if (routedProfile.key !== cableProfile.key) {
        cableProfile = routedProfile;
        curve = route(cableProfile);
      }
      // the far end lies outside this view, so its stock length says nothing about slack here
      if (free) curve = fallen(curve, l.m, [key], i, undefined, cableProfile).curve;
      else {
        joinBundle(registry.racks[key]!, curve);
        curve = hung(curve, l.m, [key], i, cableProfile);
      }
      patches.push({ media: l.m, curve, radiusM: cableProfile.radiusM, minBendM: cableProfile.minBendM, draw: (curve) => {
      const half = l.cross && !l.cross.through, before = l.cross?.before ?? 0, whole = half ? l.cable?.stockLengthM ?? lengthFor(l.m, before + curve.getLength()).m : l.cable?.stockLengthM;
      joinedEnd = !!half;
      const len = addCable(curve, l.m, {
        name: end[0] + ':' + end[1] + (l.outside ? ` to ${l.outside}` : ` to ${input.mounted?.find((m) => m.id === (aPresent ? l.b[0] : l.a[0]))?.name ?? 'another place'}`),
        devs: [end[0]], live: l.live, media: l.m,
        ends: aPresent ? [{ dev: l.a[0], port: l.a[1] }, null] : [null, { dev: l.b[0], port: l.b[1] }],
        stockLengthM: half && (!before || !whole) ? undefined : whole && Math.max(0, whole - before),
      }, true, [endpointType, undefined],
      [endpoint, undefined], cableProfile, undefined, free);
      joinedEnd = false;
      if (half && !before) return; // the other half carries the label
      const sprite = makeLabel(
        MEDIA[l.m]!.label.split(', ')[0] + '  ' + (whole ?? stockLength(before + len)) + ' m',
        curve.getPointAt(0.5).clone().add(new THREE.Vector3(0, 0.06, 0)),
      );
      sprite.userData.devs = [end[0]];
      sprite.userData.keyRun = true; // external runs are always worth naming
      } });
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
    const lnA = laneOrder.get(ka + ':' + i) ?? nextLane(ka);
    const lnB = same ? lnA : (laneOrder.get(kb + ':' + i) ?? nextLane(kb));
    const routeIndex = same ? 0 : crossIx++;
    const leadAB = Math.max(...[0, 1].map((e) => connectorLeadM(connectorFamilyForEndpoint(l.m, endpointTypes[e], l.endpoints?.[e]))));
    const route = (profile: CableProfile): THREE.Curve<THREE.Vector3> =>
      (routeOpen = false, routeRigid = Math.max(...[0, 1].map((e) => plugFit(connectorFamilyForEndpoint(l.m, endpointTypes[e], l.endpoints?.[e])).free)),
      routeLead = Math.max(leadAB, profile.faceplateClearanceM ?? 0), routeRadius = profile.radiusM, relaxed(() => cableCurve(a, b, cA, cB, trayY - 0.03, same, lnA, lnB,
        exitPoint(registry.racks[ka]!), exitPoint(registry.racks[kb]!), routeIndex,
        profile.minBendM ?? 0.02, profile.faceplateClearanceM ?? 0)));
    let curve = route(cableProfile);
    const routedProfile = resolveCableProfile(l.m, selection, curve.getLength());
    if (routedProfile.key !== cableProfile.key) {
      cableProfile = routedProfile;
      curve = route(cableProfile);
    }
    const routeM = curve.getLength(), { m: stock, onSite } = lengthFor(l.m, routeM, l.cable?.stockLengthM);
    let spare: ReturnType<typeof woundUp>;
    if (!free && same && stock && coilSpec(stock - routeM - 0.02, cableProfile.minBendM ?? 0.02, cableProfile.radiusM) && !postRun(curve, 0).length) {
      viaPost = true;
      const round = route(cableProfile);
      viaPost = false;
      if (round.getLength() * 1.01 <= stock && postRun(round, 0).length) curve = round;
      else {
        for (let f = 0.9; f > 0.2; f -= 0.04) { // the U-turn itself takes some length too
          ductSlack = (stock - routeM) * f;
          const folded = route(cableProfile);
          ductSlack = 0;
          if (folded.getLength() <= stock && folded.getLength() > curve.getLength() + 0.05) { curve = folded; break; }
        }
      }
    }
    if (free) ({ curve, spare } = fallen(curve, l.m, [ka, kb], i, stock, cableProfile));
    else {
      curve = hung(curve, l.m, [ka, kb], i, cableProfile, stock, onSite);
      if (!l.cable?.stockLengthM || same) spare = woundUp(curve, stock, cableProfile);
      joinBundle(registry.racks[ka]!, curve);
      if (!same) joinBundle(registry.racks[kb]!, curve);
    }
    patches.push({ media: l.m, curve, spare, radiusM: cableProfile.radiusM, minBendM: cableProfile.minBendM, draw: (curve, spare) => {
      if (spare?.hangs) tieCoil(spare.curve.getPoint(0), coilThickness(spare.spec, cableProfile.radiusM), cableProfile.radiusM, false);
    const len = addCable(curve, l.m, {
      name: l.a[0] + ':' + l.a[1] + '→' + l.b[0] + ':' + l.b[1],
      devs: [l.a[0], l.b[0]], live: l.live, media: l.m,
      ends: [{ dev: l.a[0], port: l.a[1] }, { dev: l.b[0], port: l.b[1] }],
      stockLengthM: stock, onSite,
    }, false, endpointTypes,
    l.endpoints, cableProfile, spare, free, routeM);
    const sprite = makeLabel(
      MEDIA[l.m]!.label.split(', ')[0] + '  ' + (stock ?? stockLength(len)) + (onSite ? ' m, crimped on site' : ' m'),
      curve.getPointAt(0.5).clone().add(new THREE.Vector3(0, 0.06, 0)),
    );
    sprite.userData.devs = [l.a[0], l.b[0]];
    sprite.userData.keyRun = !same; // cross-rack runs are the ones worth naming
    } });
  }
  makeRoom(patches);
  const plate = getBootGeometry('tray-dropout'); // a curved plate over the rail there, so no cable bends over an edge
  if (plate && !registry.instancer.large) {
    for (const { x, back } of drops.values()) {
      const part = new THREE.Mesh(plate, mats.tray);
      part.name = 'tray-dropout';
      part.position.set(x, trayY + 0.025, -0.14);
      part.scale.z = (back - 0.157) / 0.18;
      part.raycast = () => {};
      root.add(part);
    }
  }

  // Power cords are derived from the installed/default PSU inlets. AC cords
  // stay on the PSU's A/B side and end at the matching 0U PDU; DC PSUs get a
  // paired -48 V/return route to the breaker panel and ring lugs. Meshes are
  // merged per rack/media/connector and all plugs/lugs are instanced.
  const POWER_STOCK_M = [0.6, 1, 1.5, 2, 2.8, 4.3]; // C13-C14 jumpers (Lenovo LP2127; 0.6 m from others)
  const plugs: { cord?: string; pos: THREE.Vector3; quat: THREE.Quaternion; color: THREE.Color;
    kind: 'iec-c13' | 'iec-c19' | 'iec-c14' | 'iec-c20' }[] = [];
  /** Pieces of a supply's cord, so it can wait until the supply is seated. */
  const cordPart = (key: string, make: () => (hide: boolean) => void) => registry.cordParts.set(key, [...(registry.cordParts.get(key) ?? []), make()]);
  const instanceOf = (im: THREE.InstancedMesh, k: number) => () => {
    const keep = new THREE.Matrix4(), none = new THREE.Matrix4().makeScale(0, 0, 0);
    im.getMatrixAt(k, keep);
    return (hide: boolean) => { im.setMatrixAt(k, hide ? none : keep); im.instanceMatrix.needsUpdate = true; };
  };
  const feeders = part ? part.feeders : (opts.room || opts.floor) && !plan ? feedersOf(opts, opts.room ?? undefined) : [];
  /** Stretches where DC cables are tied to a rail or a lacing bar. */
  const tied: { media: 'dc'; in: (q: THREE.Vector3) => boolean; from: number; to: number; post: number; rear?: boolean }[] = [];
  const feederBrush: THREE.BufferGeometry[] = []; // where they go through the base of the rack and the floor
  const C19_R = 0.005, C19_BEND = 0.05; // SJT 12/3 ~10 mm OD, 5xOD (UNVERIFIED OD)
  for (const b of bays) {
    const rack = registry.racks[b.key]!;
    /** Points every 6 mm of the cables laid so far that pass behind this rack, in cells of 2 cm: a cord looks only at what is next to it. */
    const CELL = 0.02, cells = new Map<string, { p: THREE.Vector3; r: number }[]>(), entered = new Set<THREE.Curve<THREE.Vector3>>();
    const enter = (laid: readonly SolidCable[]) => { for (const o of laid) { if (entered.has(o.curve)) continue; entered.add(o.curve);
      for (const p of o.curve.getSpacedPoints(Math.ceil(o.curve.getLength() / 0.006))) { if (Math.abs(p.x - rack.x) >= 0.35) continue;
        const key = `${Math.floor(p.x / CELL)},${Math.floor(p.y / CELL)},${Math.floor(p.z / CELL)}`, at = cells.get(key); if (at) at.push({ p, r: o.radiusM }); else cells.set(key, [{ p, r: o.radiusM }]); } } };
    /** Nothing laid within `gap(radius)` of `q`, looking 0.3 m above and below `y`. */
    const freeAt = (q: THREE.Vector3, y: number, gap: number) => { const a = Math.floor(q.x / CELL), b = Math.floor(q.y / CELL), c = Math.floor(q.z / CELL);
      for (let i = a - 1; i <= a + 1; i++) for (let j = b - 1; j <= b + 1; j++) for (let k = c - 1; k <= c + 1; k++) for (const o of cells.get(`${i},${j},${k}`) ?? []) if (Math.abs(o.p.y - y) < 0.3 && o.p.distanceTo(q) <= o.r + gap) return false;
      return true; };
    // every cord gets an outlet of its own: the nearest free one, preferring its own type (a combination C13/C19 outlet takes both)
    const standard = b.outletStandard ?? 'iec', spec = OUTLET_STANDARDS[standard];
    const outlets = { A: pduOutlets(rack.h * 0.78, standard), B: pduOutlets(rack.h * 0.78, standard) };
    const takeOutlet = (side: 'A' | 'B', kind: 'c13' | 'c19', y: number, gap = 0, /** How much of the way to that height a deeper unit stands in. */ past: (y: number) => number = () => 0) => {
      const free = outlets[side], bottom = rack.h * 0.11;
      const off = (o: { y: number; kind: string }) => Math.abs(bottom + o.y - y) + (o.kind === kind || o.kind === 'mains' ? 0 : 0.05)
        + (Math.abs(bottom + o.y - y) < gap ? 1 : 0) + (gap && bottom + o.y > y ? 0.15 : 0) + 3 * past(bottom + o.y); // rather hang down than reach up
      const best = free.reduce((m, o, i) => (m < 0 || off(o) < off(free[m]!) ? i : m), -1);
      return best < 0 ? y : bottom + free.splice(best, 1)[0]!.y;
    };
    /** Cords of one side keep the order of their supplies, so none has to cross another. */
    const plugged = { A: [] as [number, number][], B: [] as [number, number][] };
    const crossed = (side: 'A' | 'B', from: number, to: number) => plugged[side].some(([y, oy]) => (from - y) * (to - oy) < 0) ? 0.2 : 0;
    /** World position of the next free outlet drawn on a rack-mounted UPS/ATS (its model's own `outlet_NN` sockets, rear only). */
    const taken = new Set<string>();
    const takeRackOutlet = (devId: string, c19: boolean): THREE.Vector3 | undefined => {
      const d = registry.devices[devId], asset = d?.def.chassisAsset;
      const model = asset && d!.rackKey === b.key ? getVisualChassis(asset, d!.def.rackMounted !== false) : undefined;
      if (!d || !model) return undefined;
      model.updateMatrixWorld(true);
      const free: THREE.Object3D[] = [];
      model.traverse((o) => { if (/^outlet_\d+$/.test(o.name) && !taken.has(`${devId}:${o.name}`)) free.push(o); });
      const pick = free.find((o) => String(o.userData.type ?? '').includes('c19') === c19) ?? free[0];
      if (!pick) return undefined;
      const p = pick.getWorldPosition(new THREE.Vector3()).add(d.group.getObjectByName('chassis')!.position);
      if (p.z > 0) return undefined; // cords run at the back
      taken.add(`${devId}:${pick.name}`);
      return new THREE.Vector3(rack.x + p.x, d.group.position.y + p.y, p.z);
    };
    const groups = new Map<string, { feed: string; connector: string;
      geoms: THREE.BufferGeometry[]; cords: Omit<CableEntry, 'mesh'>[] }>();
    // ── -48 V plant inside the rack ──────────────────────────────────────────────────────────────────────────────────
    type Spot = readonly [number, number];
    const plant = b.devices.flatMap((def) => {
      const t = def.chassisAsset ? DC_TERMINALS[def.chassisAsset] : undefined, d = registry.devices[def.id];
      return t && d ? [{ def, d, t, loads: [...t.loads], strings: [...(t.battery ?? [])] }] : [];
    });
    type Unit = (typeof plant)[number];
    /** Which circuit a breaker carries; what is not in here is a spare. */
    const wired = new Map<Spot, string>();
    const levers = (t: DcTerminals, name: string, dev: string | undefined, at: (s: Spot) => [THREE.Vector3, THREE.Vector3], circuit: (s: Spot) => string | undefined) => {
      const { dx = 0, dy, wide, long, area, flat = false, colour } = t.lever!;
      const all = [...t.loads, ...(t.battery ?? [])], order = [...all].sort((p, q) => p[0] - q[0] || q[1] - p[1]);
      all.forEach((s) => {
        const [pos, into] = at([s[0] + dx, s[1] + dy]), name_ = circuit(s) ?? `spare:${name}:${all.indexOf(s) + 1}`;
        registry.breakers.push({ circuit: name_, rack: b.key, dev, no: order.indexOf(s) + 1, on: breakerOn(name_), pos, rest: mainsQuat(into, new THREE.Vector3(0, 1, 0)), scale: new THREE.Vector3(wide / 6.4, long / 12, wide / 6.4), flat, colour, area, at: 0 });
      });
    };
    const onPanel = (u: Unit, [x, y]: Spot, dx = 0, out = 0) => new THREE.Vector3(rack.x + x / 1000 + dx, u.d.group.position.y + y / 1000, u.d.faceZ + out);
    /** One lead of the plant wiring, merged into the rack's mesh of its kind. */
    const cords: Laid[] = [];
    const lay = (media: string, curve: THREE.Curve<THREE.Vector3>, name: string, devs: string[], polarity: '-48V' | '+RTN' | undefined, r = MEDIA[media]!.r, inlet?: PowerInletDef, ends?: [CableEnd | undefined, CableEnd | undefined], tied?: (p: THREE.Vector3) => boolean) => {
      const least = r > 0.004 && media.startsWith('pwrDC') ? r * 8 : MEDIA[media]!.minBendM; // 4 x OD: H07RN-F (Nexans), H07V-K (LAPP, normal use)
      cords.push({ media, tied, curve, radiusM: r, minBendM: least, draw: (curve) => {
      const len = curve.getLength(), stock = POWER_STOCK_M.find((m) => m >= len) ?? Math.ceil(len), key = `${b.key}:${media}:plant`;
      const g = groups.get(key) ?? { feed: media, connector: 'plant', geoms: [], cords: [] };
      groups.set(key, g);
      g.geoms.push(cableGeometry(curve, r, 1, ends, 10 + smoother, media === 'pwrPE' ? tintOver(MEDIA.pwrPE!.boot, MEDIA.pwrPE!.jacket) : undefined));
      g.cords.push({
        parts: [], serviceLoops: [], curve, mediaKey: media, length: len, profileKey: media, radiusM: r, minBendM: least, tied,
        serviceLoopAllowed: false, stockLengthM: stock, excessLengthM: stock - len,
        meta: { name, devs, live: false, media, stockLengthM: stock,
          power: { domain: inlet?.domain ?? 'dc', side: inlet?.side ?? 'A', psuSlot: inlet?.slotId ?? '', connector: inlet?.inletType ?? 'dc-plant', sourceConnector: 'dc-breaker-load',
            circuitId: inlet?.circuitId, feedId: inlet?.feedId, polarity, inferred: inlet?.inferred ?? !inlet?.feedId, inlet: inlet?.inletType, unpublished: inlet?.unpublished } },
      });
      } });
    };
    /** Puts a cable end on its terminal and says where lead `k` leaves it. `into` the panel, `exit`: the way the cable leaves (a plug's: which way its latch looks). */
    const terminal = (family: TerminalFamily, pos: THREE.Vector3, into: THREE.Vector3, exit: THREE.Vector3, lead: string, cord?: string) => {
      const e = DC_END[family], right = new THREE.Vector3().crossVectors(into, exit.clone().negate());
      mainsInstances.push({ fam: family, pos, quat: mainsQuat(into, exit), cord });
      registry.terminals.push({ family, at: pos.clone(), lead });
      return (k = 0) => pos.clone().addScaledVector(exit, e.along).addScaledVector(into, -e.off).addScaledVector(right, (e.apart ?? 0) * (k ? 1 : -1));
    };
    const IN = new THREE.Vector3(0, 0, -1), OUT = new THREE.Vector3(0, 0, 1), DOWN = new THREE.Vector3(0, -1, 0), UP = new THREE.Vector3(0, 1, 0);
    /** The end a supply takes; a ring where its vendor does not say (`inferred`). `square`: the lead leaves straight away from the panel. */
    const supplyEnd = (inlet: PowerInletDef, square: boolean): TerminalFamily => (inlet.inletType === 'dc-plug' || inlet.inletType === 'dc-terminal-block' ? 'plug-dc-inline' : inlet.inletType === 'dc-dsub' ? 'plug-dc-dsub' : inlet.inletType === 'dc-fork-lug' ? 'lug-fork' : inlet.inletType === 'dc-two-hole-lug' ? 'lug-two-hole-90' : square ? 'lug-ring-90' : 'lug-ring-small');
    /** Both ends of a pair at a supply, on the rear or on the front of its unit. */
    const atSupply = (inlet: PowerInletDef, start: THREE.Vector3, square: boolean, sx: number, name: string, cord: string): { from: (k: number) => THREE.Vector3; dir: THREE.Vector3 } => {
      const family = supplyEnd(inlet, square || !!inlet.seat);
      const into = inlet.front ? IN : OUT, away = into.clone().negate();
      if (DC_END[family].apart) { const from = terminal(family, start.clone(), into, UP, name, cord); return { from, dir: away }; }
      const exit = square || family.endsWith('-90') ? UP : new THREE.Vector3(sx, 0, 0), dx = inlet.seat ? inlet.seat.pitch / 2 : 0.007, dy = inlet.seat ? 0 : 0.0055, ends = [0, 1].map((k) => terminal(family, start.clone().add(new THREE.Vector3(sx * (k ? -dx : dx), k ? dy : -dy, 0)), into, exit, name, cord));
      return { from: (k) => ends[k]!(0), dir: exit === UP ? away : exit };
    };
    /** Where a lead leaves through the foam strip in the back of the plant. */
    const slotAt = (u: Unit) => u.d.faceZ - u.t.inside!.rear / 1000;
    /** Lead `k` from its terminal inside the plant to where it leaves the unit at the rear. One breaker: wire-end ferrules in the box clamps of
     *  breaker and neutral bar. Several in parallel: ring lugs on the stud of their bridge and on the positive bar. */
    const insideLead = (u: Unit, spots: readonly Spot[], k: number, name: string): THREE.Vector3[] => {
      const { out, rear, clamp } = u.t.inside!, x = spots.reduce((m, q) => m + q[0], 0) / spots.length, y = spots[0]![1], side = k ? 1 : -1;
      const place = (px: number, py: number, depth: number) => onPanel(u, [px, py], 0, -depth / 1000);
      if (!clamp) { const p = place(x + side * 5 + (y < out - 12 ? 24 : 0), out, rear - 20); return [p, p.clone().setZ(slotAt(u))]; } // two rows of breakers: the lower one leaves beside the upper
      if (spots.length > 1) {
        if (!k) mainsInstances.push({ fam: 'mcb-bridge', pos: place(x, y, clamp.breaker), quat: mainsQuat(DOWN, OUT) });
        const p = terminal('lug-ring', place(x + side * 13, y + (k ? 0 : 3), k ? clamp.stud : clamp.breaker), DOWN, IN, name)(), q = p.clone().setY(u.d.group.position.y + (out + 2) / 1000).setZ(slotAt(u));
        return new THREE.CubicBezierCurve3(p, p.clone().setZ(p.z - 0.11), q.clone().setZ(q.z + 0.1), q).getSpacedPoints(12);
      }
      // up out of the clamp, over the bars in an arc and down to the strip
      const p = terminal('ferrule', place(x - (k ? 6.5 : 0), y, k ? clamp.neutral : clamp.breaker), DOWN, IN, name)(), top = u.d.group.position.y + u.t.inside!.room!.cover / 1000 - MEDIA.pwrDC!.r - 0.0006, r = top - p.y;
      const bend = [1, 2, 3, 4, 5].map((q) => new THREE.Vector3(p.x, p.y + r * Math.sin((q * Math.PI) / 10), p.z - r * (1 - Math.cos((q * Math.PI) / 10))));
      const a = bend[4]!, q = p.clone().setX(p.x + (k ? -0.0014 : 0.0014)).setY(u.d.group.position.y + out / 1000).setZ(slotAt(u));
      return [p, ...bend, ...new THREE.CubicBezierCurve3(a, a.clone().setZ(a.z - 0.09), q.clone().setZ(q.z + 0.12), q).getSpacedPoints(10).slice(1)];
    };
    /** The end on a breaker of the plant: where lead `k` starts its way through the rack, and what lies before that inside the unit. */
    const atBreaker = (u: Unit, spots: readonly Spot[], name: string): BreakerEnd => {
      if (!u.t.inside) return { from: terminal('plug-epc', onPanel(u, spots[0]!, 0, 0.002), IN, UP, name) };
      const inside = [0, 1].map((k) => insideLead(u, spots, k, name));
      return { from: (k) => inside[k]!.at(-1)!.clone(), inside: inside.map((p) => p.slice(0, -1)), slot: slotAt(u), unit: u.def.id };
    };
    interface BreakerEnd { from: (k: number) => THREE.Vector3; inside?: THREE.Vector3[][]; /** Depth of the foam strip it leaves through, and of which unit. */ slot?: number; unit?: string }
    /** The units of this rack as the leads behind them meet them, and the rear door. */
    const behind = (own: string, open?: string): Obstacle[] => [{ lo: [-99, -1, -rack.d / 2 - 1], hi: [99, 9, -rack.d / 2 + 0.004] }, ...b.devices.flatMap((o): Obstacle[] => {
      const e = registry.devices[o.id];
      if (!e || o.kind === 'duct' || o.kind === 'patch') return [];
      const y = e.group.position.y, half = (o.h * U) / 2, dp = Math.min(o.bodyDepthM ?? (o.kind === 'server' ? 0.72 : 0.42), rack.d - 0.18);
      const room = o.id === open ? DC_TERMINALS[o.chassisAsset!]?.inside?.room : undefined, wide = o.chassisAsset ? 0.226 : 0.2415, X = [rack.x - wide, rack.x + wide] as const; // the plain model has a rear plate as wide as its front
      if (room) return [ // the lead starts in it: bars and breakers below, the cover above, and its back below the foam strip
        { lo: [X[0], y - half, e.faceZ - room.to / 1000], hi: [X[1], y + room.bars / 1000, e.faceZ] },
        { lo: [X[0], y + room.cover / 1000, e.faceZ - dp], hi: [X[1], y + half, e.faceZ] },
        { lo: [X[0], y - half, e.faceZ - dp], hi: [X[1], y + room.bars / 1000, e.faceZ - dp + 0.004] }];
      if (o.id === open) return [];
      return [{ lo: [X[0], y - half, e.faceZ - dp + (o.id === own ? 0.004 : 0)], hi: [X[1], y + half, e.faceZ] }];
    })];
    /** What stands either side of the DC lane: the rear rails and the power strips. */
    const besideLane: Obstacle[] = [-1, 1].flatMap((s): Obstacle[] => {
      const box = (x0: number, x1: number, y0: number, y1: number, z0: number, z1: number): Obstacle => ({ lo: [rack.x + Math.min(s * x0, s * x1), y0, -rack.d / 2 + z0], hi: [rack.x + Math.max(s * x0, s * x1), y1, -rack.d / 2 + z1] });
      return [box(0.2125, 0.3, 0, rack.h, 0.1545, 0.2), box(rack.w / 2 - 0.0585, 0.3, 0, rack.h, 0.07, 0.118), ...((b.powerDomain ?? 'ac') === 'dc' ? [] : [box(rack.w / 2 - PDU_INSET - 0.0305, 0.3, rack.h * 0.1, rack.h * 0.9 + 0.01, 0.03, 0.13)])];
    });
    const depthIn = (boxes: readonly Obstacle[], p: THREE.Vector3, r: number) => boxes.reduce((m, o) => Math.max(m, Math.min(p.x - o.lo[0], o.hi[0] - p.x, p.y - o.lo[1], o.hi[1] - p.y, p.z - o.lo[2], o.hi[2] - p.z) + r), 0);
    /** A lead as it really lies: held where `tied` says so, elsewhere bent by its own copper, weight and coil set between terminal and tie. Tried
     *  with less slack and less set until it keeps its bend radius. `phase`: which way the set looks, the same for the two of a pair. */
    const dressed = (pts: THREE.Vector3[], bend: number, body: CableBody, tied: (p: THREE.Vector3) => boolean, obstacles: Obstacle[], slack = 0.008, straight = 0.034, phase = 0, /** A mains cord: its hook into the outlet keeps the shape it is drawn in. */ hook = 0) => {
      let laid = hook ? [...pts] : finely(pts);
      if (pts.length < 12) for (const f of [1.8, 1.4, 1, 0.8, 0.6, 0.45]) { const round = filletPolyline(pts, bend * f); if (round) { laid = finely(round); break; } }
      const asLaid = new THREE.CatmullRomCurve3(laid, false, 'centripetal');
      if (opts.gravity === false || registry.instancer.large) return asLaid;
      const length = asLaid.getLength(), nodes = Math.min(150, Math.max(20, Math.ceil(length / 0.014))), stiff = Math.ceil(straight / (length / nodes)), last = Math.max(stiff, Math.ceil(hook / (length / nodes)));
      const reach = new THREE.Box3().setFromPoints(laid).expandByScalar(0.06);
      obstacles = obstacles.filter((o) => o.lo[0] < reach.max.x && o.hi[0] > reach.min.x && o.lo[1] < reach.max.y && o.hi[1] > reach.min.y && o.lo[2] < reach.max.z && o.hi[2] > reach.min.z);
      // a rack is built anew for every change in the project: the same lead between the same things lies as it did
      const o = laid[0]!, key = [...laid.filter((_, i) => i % 9 === 0).flatMap((p) => [p.x - o.x, p.y - o.y, p.z - o.z]), ...obstacles.flatMap((q) => [...q.lo, ...q.hi].map((v, i) => v - [o.x, o.y, o.z][i % 3]!)), length, bend, body.ei, slack, straight, phase].map((v) => v.toFixed(4)).join();
      const known = cordShapes.get(key);
      if (known) return new THREE.CatmullRomCurve3(known.map((p) => p.clone().add(o)), false, 'centripetal');
      const keep = (c: readonly THREE.Vector3[]) => { if (cordShapes.size > 500) cordShapes.clear(); cordShapes.set(key, c.map((p) => p.clone().sub(o))); return new THREE.CatmullRomCurve3([...c], false, 'centripetal'); };
      const deepest = (c: readonly THREE.Vector3[]) => c.slice(8, -8).reduce((m, p) => Math.max(m, depthIn(obstacles, p, body.radiusM)), 0), most = deepest(laid) + Math.min(0.0015, body.radiusM * 0.3); // a cable that lies on something presses into it a little
      const wrong = (c: THREE.Vector3[]) => badness({ curve: new THREE.CatmullRomCurve3(c, false, 'centripetal'), mediaKey: hook ? 'pwrA' : 'pwrDC', minBendM: hook ? bend * 1.08 : bend, tied });
      let best = laid, least = wrong(laid);
      // the two of a pair lie against each other: the second goes where the first went
      const move = twin?.phase === phase ? twin.move : undefined;
      if (move) {
        const c = laid.map((p, i) => { const t = (i / (laid.length - 1)) * (move.length - 1), a = Math.min(move.length - 2, Math.floor(t)); return p.clone().add(move[a]!.clone().lerp(move[a + 1]!, t - a)); });
        if (deepest(c) <= most && wrong(c) <= 0.97) return keep(c);
      }
      const settled = (c: THREE.Vector3[]) => { twin = { phase, move: laid.map((p, i) => { const t = (i / (laid.length - 1)) * (c.length - 1), a = Math.min(c.length - 2, Math.floor(t)); return c[a]!.clone().lerp(c[a + 1]!, t - a).sub(p); }) }; return keep(c); };
      for (const [more, set] of [[1, 1], [0.5, 0.5], [0.3, 0]] as const) {
        const rest = moved(laid, settleCable({ start: laid, body, obstacles, nodes, lengthM: length * (1 + slack * more), phase, set, held: (k, n, p) => k <= stiff || k >= n - last || tied(p) }, 140));
        if (deepest(rest) > most) continue;
        const bad = wrong(rest);
        if (bad <= 0.97) return settled(rest);
        if (bad < least) { best = rest; least = bad; }
      }
      return settled(best);
    };
    let twin: { phase: number; move: THREE.Vector3[] } | undefined;
    const BIG = cableBody(0.0092, 190, 0.00041); // 25 mm² H07V-K
    let coil = 0;
    /** Golden angle: no two pairs of a rack look the same way, and the same rack always looks the same. */
    const nextPhase = () => (coil++ * 2.399963) % (2 * Math.PI);
    /** The front rails and the side panels. */
    const cage: Obstacle[] = [-1, 1].flatMap((e): Obstacle[] => [[0.22, 0.2462 + wider(rack), rack.d / 2 - 0.12, rack.d / 2 - EAR_FRONT], [rack.w / 2 - 0.0145, rack.w / 2, -rack.d / 2, rack.d / 2], [0.2585, 0.3815, rack.d / 2 - 0.1, rack.d / 2]].map(([x0, x1, z0, z1]) => (
      { lo: [rack.x + Math.min(e * x0!, e * x1!), 0, z0!], hi: [rack.x + Math.max(e * x0!, e * x1!), rack.h, z1!] })));
    // and the rings of the vertical managers, as they are drawn: a bar in front, one behind and one on the inside
    for (let uu = 2; uu < (b.ruHeight ?? 42) - 1; uu += 2) for (const e of [-1, 1]) {
      const y = 0.055 + uu * U, cx = rack.x + e * (rack.w / 2 - SIDE_LANE), cz = rack.d / 2 - LANE_BACK, bar = (x: number, z: number, w: number, d: number): Obstacle => ({ lo: [x - w / 2, y - 0.003, z - d / 2], hi: [x + w / 2, y + 0.003, z + d / 2] });
      cage.push(bar(cx, cz + 0.0265, 0.039, 0.0025), bar(cx, cz - 0.0725, 0.039, 0.0025), bar(cx - e * 0.0195, cz - 0.0385, 0.0025, 0.07));
    }
    const inSlot = (slot: number | undefined) => (p: THREE.Vector3) => slot !== undefined && Math.abs(p.z - slot) < 0.008;
    /** Takes the breakers for a thick cable: several small ones in parallel where the unit has a row of them. */
    const bigBreaker = (u: Unit, circuit: string): Spot[] => {
      const spots = u.loads.splice(-(u.t.loads.length > 4 ? FEEDER_POLES : 1));
      for (const s of spots) wired.set(s, circuit);
      return spots;
    };
    /** A -48 V / return pair between two places, dressed through the side channel like any other cable of the rack. */
    const pair = (from: (k: number) => THREE.Vector3, { from: to, inside, slot, unit }: BreakerEnd, media: readonly [string, string], name: string, devs: string[], inlet?: PowerInletDef) => {
      powerRun = true;
      const n = laneCount[b.key] ?? 0, radius = MEDIA[media[0]]!.r, exit = exitPoint(rack);
      laneCount[b.key] = n + 1;
      const mid = (at: (k: number) => THREE.Vector3) => at(0).add(at(1)).multiplyScalar(0.5);
      const p = mid(from), q = mid(to);
      routeOpen = false; routeRigid = 0.032; routeLead = 0.064; routeRadius = radius * 1.5; // a crimped lug stays straight behind its stud
      // plant units sit next to each other: the link hangs straight across in front, only a distant unit is reached by the side channel
      const near = !isRearPort(rack, p) && !isRearPort(rack, q) && Math.abs(p.y - q.y) < U * 4;
      const hang = Math.max(0.07, Math.min(0.11, p.distanceTo(q) * 0.45)), droop = new THREE.Vector3(0, -0.03, hang);
      const centre = near ? new THREE.CubicBezierCurve3(p, p.clone().add(droop), q.clone().add(droop), q) : cableCurve(p, q, chanOf.get(b.key)!, chanOf.get(b.key)!, trayY, true, n, n, exit, exit, 0, MEDIA[media[0]]!.minBendM! * 1.12);
      joinBundle(rack, centre);
      powerRun = false;
      // both leads follow one route side by side and part only for their own terminals
      const steps = Math.max(24, Math.ceil(centre.getLength() / 0.012)), line = centre.getSpacedPoints(steps), len = centre.getLength();
      const side = new THREE.Vector3(1, 0, 0), turn = new THREE.Quaternion(), dir = (i: number) => line[Math.min(steps, i + 1)]!.clone().sub(line[Math.max(0, i - 1)]!).normalize();
      const sides = line.map((_, i) => { if (i) side.applyQuaternion(turn.setFromUnitVectors(dir(i - 1), dir(i))); return side.clone(); });
      const ease = (x: number) => { const t = THREE.MathUtils.clamp(x / 0.06, 0, 1); return t * t * (3 - 2 * t); };
      // at the far end the pair may arrive mirrored: the leads then twist half a turn round each other on the way
      const flip = to(1).sub(to(0)).dot(sides[steps]!) < 0 ? Math.PI : 0;
      const phase = nextPhase();
      const lead: CableEnd = { free: 0, boot: { length: 0.014, r0: radius * 1.3, r1: radius * 1.08 }, tint: [0.35, 0.35, 0.35] };
      [0, 1].forEach((k) => {
        const sign = k ? 1 : -1, a0 = from(k).sub(p), b0 = to(k).sub(q);
        const pts = line.map((c, i) => {
          const s0 = (len * i) / steps, wa = 1 - ease(s0), wb = 1 - ease(len - s0), phi = flip * THREE.MathUtils.smoothstep(s0 / len, 0.2, 0.8), gap = sign * radius * 1.06 * (1 - wa) * (1 - wb);
          return c.clone().addScaledVector(sides[i]!, gap * Math.cos(phi)).addScaledVector(dir(i).cross(sides[i]!), gap * Math.sin(phi)).addScaledVector(a0, wa).addScaledVector(b0, wb);
        });
        const climb = pts.filter((q, i) => inLane(rack, q) && Math.abs(dir(i).y) > 0.97), post = (q: THREE.Vector3) => climb.some((o) => o.distanceToSquared(q) < 7e-5), foam = inSlot(slot), held = (q: THREE.Vector3) => post(q) || foam(q);
        lay(media[k]!, dressed([...pts, ...(inside?.[k] ?? []).slice().reverse()], MEDIA[media[0]]!.minBendM!, CABLE_BODIES.pwrDC!, held, [...behind(devs[0]!, unit), ...cage, { lo: [rack.x - 0.3, 0, rack.d / 2 - 0.008], hi: [rack.x + 0.3, rack.h, rack.d] }], 0.012, 0.03, phase),
          `${name}-${k ? 'rtn' : 'neg'}`, devs, k ? '+RTN' : '-48V', undefined, inlet, [lead, inside ? undefined : lead], held);
      });
    };
    const freeBreaker = (circuit: string, want?: string, side?: 'A' | 'B') => {
      const order = ['distribution', 'rectifier'];
      const list = plant.filter((u) => u.loads.length && order.includes(u.t.role)).sort((p, q) => order.indexOf(p.t.role) - order.indexOf(q.t.role));
      const u = list.find((x) => x.def.id === want) ?? list[0];
      if (!u) return null;
      powerRun = true;
      const right = u.t.inside ? side === 'B' && u.loads.length > 4 : bundleSide(rack) > 0; // A from one end of the row, B from the other; in front: the one nearest to the post they go to
      powerRun = false;
      const spot = right ? u.loads.pop()! : u.loads.shift()!;
      wired.set(spot, circuit);
      return { u, spot };
    };
    const plantLanes = { 1: [] as number[], [-1]: [] as number[] };
    /** A load on a breaker of the plant itself: from its supply over to the rear rail, up or down there tied to it, and through the foam strip. */
    const plantLead = (def: DeviceDef, inlet: PowerInletDef, start: THREE.Vector3, u: Unit, spot: Spot, name: string) => {
      const near = Math.abs(u.d.group.position.y - start.y) < 0.4; // the unit next to it: one open loop straight from back to back
      const sx = spot[0] > 0 ? 1 : -1, r = MEDIA.pwrDC!.r, supply = atSupply(inlet, start, near, sx, name, `${def.id}/${inlet.slotId}`), end = atBreaker(u, [spot], name), phase = nextPhase(), foam = inSlot(end.slot);
      const up = end.from(0).y > start.y ? 1 : -1, n = plantLanes[sx].length;
      if (!near) plantLanes[sx].push(start.y);
      for (const k of [0, 1]) {
        const media = k ? 'pwrDCrtn' : 'pwrDC', from = supply.from(k), e = end.from(k), z = -rack.d / 2 + DC_LANE.z + (k ? 1 : -1) * (r + 0.0004), x = rack.x + sx * (DC_LANE.x - r - n * (2 * r + 0.0012));
        const out = from.clone().addScaledVector(supply.dir, 0.02), back = Math.min(0.2, (e.z + rack.d / 2 - 0.05) * 0.5), arrive = e.clone().setZ(e.z - back);
        const a = new THREE.Vector3(x, from.y + up * 0.2, z), c = new THREE.Vector3(x, e.y - up * 0.24, z);
        const way = !near ? [...new THREE.CubicBezierCurve3(out, out.clone().addScaledVector(supply.dir, 0.075).setZ(out.z * 0.7 + z * 0.3), a.clone().setY(a.y - up * 0.1), a).getSpacedPoints(16), ...Array.from({ length: Math.ceil(Math.abs(c.y - a.y) / 0.05) - 1 }, (_, q, all = Math.ceil(Math.abs(c.y - a.y) / 0.05)) => a.clone().lerp(c, (q + 1) / all)),
          ...new THREE.CubicBezierCurve3(c, c.clone().setY(c.y + up * 0.14), arrive, e).getSpacedPoints(18)] : new THREE.CubicBezierCurve3(out, out.clone().addScaledVector(supply.dir, Math.max(0.12, Math.abs(e.y - out.y) * 0.8)), e.clone().setZ(Math.min(e.z, out.z) - Math.max(0.12, Math.abs(e.y - out.y) * 0.8)), e).getSpacedPoints(28);
        const held = (p: THREE.Vector3) => foam(p) || (!near && Math.abs(p.x - x) < 0.003 && Math.abs(p.z - z) < 0.003 && (p.y - a.y) * (p.y - c.y) < 0);
        lay(media, dressed([from, ...way, ...end.inside![k]!.slice().reverse()], MEDIA.pwrDC!.minBendM!, CABLE_BODIES.pwrDC!, held, [...behind(def.id, u.def.id), ...besideLane], 0.014, 0.02, phase), `${name}-${k ? 'rtn' : 'neg'}`, [def.id, u.def.id], k ? '+RTN' : '-48V', undefined, inlet, undefined, held);
      }
      if (!near) tied.push({ media: 'dc', in: (q) => Math.abs(q.x - (rack.x + sx * 0.205)) < 0.046 && Math.abs(q.z + rack.d / 2 - DC_LANE.z) < 0.014, from: Math.min(start.y, end.from(0).y) + 0.26, to: Math.max(start.y, end.from(0).y) - 0.26, post: rack.x + sx * 0.2, rear: true });
    };
    const feedFromPlant = (def: DeviceDef, inlet: PowerInletDef, start: THREE.Vector3): boolean => {
      const at = freeBreaker(`load:${def.id}:${inlet.slotId}`, inlet.sourceDev, inlet.side);
      if (!at) return false;
      const name = `power-${def.id}-${inlet.slotId}`;
      if (at.u.t.inside && start.z < 0.2) { plantLead(def, inlet, start, at.u, at.spot, name); return true; }
      const supply = atSupply(inlet, start, true, 1, name, `${def.id}/${inlet.slotId}`), breaker = atBreaker(at.u, [at.spot], name);
      pair(supply.from, breaker, ['pwrDC', 'pwrDCrtn'], name, [def.id, at.u.def.id], inlet);
      return true;
    };
    // Leads of a rack without a plant of its own: up the inside of the power strips, then across below the distribution unit to a
    // breaker each. The lowest device takes the outermost lane and the breaker nearest to it, so no lead crosses another.
    const rearLoads: { def: DeviceDef; inlet: PowerInletDef; start: THREE.Vector3 }[] = [];
    const laneUse = { 1: [] as number[], [-1]: [] as number[] };
    const dressRearLoads = (loads: typeof rearLoads) => {
      const units = rearDcUnits(b, { d: rack.d, h: rack.h, u: b.ruHeight ?? 42 }), t = DC_TERMINALS[REAR_DC]!, spots = t.loads.map(([x, y]) => [-x / 1000, y / 1000] as const), fed = new Map<string, string>();
      if (!units.length) return;
      const unitBoxes = units.map((u): Obstacle => ({ lo: [rack.x - 0.241, u.y - U / 2, u.z], hi: [rack.x + 0.241, u.y + U / 2, u.z + DCDU_DEPTH] }));
      const radius = MEDIA.pwrDC!.r, bend = MEDIA.pwrDC!.minBendM!, zc = -rack.d / 2 + DC_LANE.z;
      // Each lead climbs on the side its supply is on. Two supplies next to each other part, so that one accident does not cut both feeds.
      const across = (l: (typeof loads)[number]) => { const xs = loads.filter((o) => o.def === l.def).map((o) => o.start.x - rack.x); return Math.min(...xs) < -0.03 && Math.max(...xs) > 0.03; };
      const climbs = (l: (typeof loads)[number]): 1 | -1 => (l.inlet.front || across(l) ? (l.start.x < rack.x ? -1 : 1) : (l.inlet.side ?? 'A') === 'A' ? 1 : -1);
      const climbing = [...loads].sort((p, q) => p.start.y - q.start.y), used = new Map<string, number>();
      for (const l of loads) laneUse[climbs(l)].push(l.start.y);
      for (const side of ['A', 'B'] as const) {
        const list = climbing.filter((l) => (l.inlet.side ?? 'A') === side);
        const half = (to: number) => spots.filter(([x]) => x * to > 0).sort((p, q) => to * (q[0] - p[0])).slice(-DC_PER_SIDE);
        list.forEach((load, i) => {
          const { def, inlet, start } = load, sx = climbs(load), feeder = feeders.find((f) => f.to === b.key && f.side === (sx > 0 ? 'A' : 'B')), outer = DC_LANE.x - (feeder ? 2 * feeder.cable.odM + 0.003 : 0);
          const own = units.filter((q) => q.side === side), unit = own[Math.min(own.length - 1, Math.floor(i / DC_PER_SIDE))] ?? units[0]!, place = `${units.indexOf(unit)}:${sx}`, n = used.get(place) ?? 0, [bx, by] = half(sx)[n]!;
          used.set(place, n + 1);
          const rank = climbing.filter((o) => climbs(o) === sx).indexOf(load);
          const name = `power-${def.id}-${inlet.slotId}`, supply = atSupply(inlet, start, false, sx, name, `${def.id}/${inlet.slotId}`);
          fed.set(`${units.indexOf(unit)}:${spots.findIndex((q) => q[0] === bx)}`, `load:${def.id}:${inlet.slotId}`);
          const plug = terminal('plug-epc', new THREE.Vector3(rack.x + bx, unit.y + by, unit.z), OUT, UP, name);
          const phase = nextPhase();
          for (const k of [0, 1]) {
            // up the sheltered lane between the rear rail and the power strip, which no mains cord ever crosses; -48 V and return one behind the other
            const media = k ? 'pwrDCrtn' : 'pwrDC', z = zc + (k ? 1 : -1) * (radius + 0.0004), lane = rack.x + sx * (outer - radius - rank * (2 * radius + 0.0012));
            const from = supply.from(k), end = plug(k), top = unit.y - 0.2 - n * 0.012, lead = from.clone().addScaledVector(supply.dir, 0.04), front = registry.devices[def.id]!.faceZ;
            const corner = new THREE.Vector3(rack.x + sx * 0.262, from.y + 0.065, front - 0.03), out = inlet.front ? corner.clone().setZ(front - (def.bodyDepthM ?? 0.4) - 0.03) : lead, dir = inlet.front ? IN : supply.dir;
            const tie = Math.min(top - 0.1, out.y + (inlet.front ? 0.12 : 0.09) + Math.hypot(lane - out.x, Math.max(0, out.z - z)) * 0.3), door = new THREE.Vector3(rack.x + sx * Math.min(inlet.front ? 0.2 : 0.186, Math.abs(lane - rack.x)), tie - 0.07, z); // cut to length: right to the first tie, past the rail on its inner side
            const held = (p: THREE.Vector3) => Math.abs(p.x - lane) < 0.003 && Math.abs(p.z - z) < 0.003 && p.y > tie + 0.03 && p.y < top - 0.03;
            // one sweep from the supply past the rail on its inner side, one into the lane; at the top the same the other way round. `flat`: the
            // tie is level with the supply, so the lead comes in from the side and does not dip to rise again
            const base = new THREE.Vector3(lane, tie, z), crest = new THREE.Vector3(lane, top, z), over = new THREE.Vector3(rack.x + sx * Math.min(0.176, Math.abs(lane - rack.x)), top + 0.085, z), flat = !inlet.front && door.y < out.y + 0.04, slant = new THREE.Vector3(sx * (flat ? 0.045 : 0.02), flat ? 0.02 : 0.05, dir.z && !inlet.front ? -0.12 * Math.max(0, out.z - z) : 0), lean = new THREE.Vector3(-sx * 0.028, 0.042, 0);
            const sweep = (a: THREE.Vector3, u: THREE.Vector3, c: THREE.Vector3, v: THREE.Vector3, n: number) => new THREE.CubicBezierCurve3(a, a.clone().add(u), c.clone().sub(v), c).getSpacedPoints(n);
            const round = inlet.front ? [from, ...sweep(lead, new THREE.Vector3(0, 0.008, 0.074), corner, new THREE.Vector3(0, 0, -0.095), 16), ...[1, 2, 3, 4, 5].map((q) => corner.clone().lerp(out, q / 6).setY(corner.y - 0.016 * Math.sin((q * Math.PI) / 6)))] : [from];
            // Square, the way a fitter lays it: level to the side, up the lane, level again below the distribution unit
            // and up into its breaker. The lowest device climbs outermost and turns in highest, so no lead crosses another.
            const turn = unit.y - (feeder ? 0.112 : 0.075) - n * 0.0085, V = (x: number, y: number, at: number) => new THREE.Vector3(x, y, at), edge = rack.x + sx * (Math.min(0.2, Math.abs(lane - rack.x)) - k * (2 * radius + 0.0008)), zq = end.z - 0.045, aft = from.z - 0.075 + (k ? 1 : -1) * (radius + 0.0004);
            const passes = loads.some((o) => o.def === def && o.inlet !== inlet && (o.start.x - start.x) * sx > 0.02 && Math.abs(o.start.y - start.y) < 0.03), level = from.y - (passes ? 0.06 : 0), shallow = from.z - z > 0.3;
            const last = [...(Math.abs(bx) < 0.15 && Math.abs(lane - rack.x) > 0.225 ? [V(rack.x + sx * 0.185, turn, z)] : []), V(end.x, turn, zq), V(end.x, end.y, zq), end], beside = from.y > turn - 0.1;
            const flush = Math.min(z, from.z - 0.058 + (k ? 1 : -1) * (radius + 0.0004)); // a unit as deep as the lane: the lead goes level behind it
            const square = beside ? [from, V(from.x, from.y, zq), V(end.x, from.y, zq), ...last.slice(-2)]
              : inlet.front ? [from, V(from.x, from.y, from.z + 0.085), V(corner.x, corner.y + 0.012, from.z + 0.085), V(corner.x, corner.y + 0.012, out.z), V(edge, out.y + 0.015, -rack.d / 2 + 0.24), V(edge, out.y + 0.03, z), V(lane, out.y + 0.1, z), V(lane, turn, z), ...last]
              : shallow ? [from, V(from.x, from.y, aft), ...(passes ? [V(from.x, level, aft)] : []), ...(Math.abs(edge - from.x) > 0.06 ? [V(edge, level, aft)] : []), V(edge, level, z), V(lane, level + 0.07, z), V(lane, turn, z), ...last]
              : [from, V(from.x, from.y, flush), ...(Math.abs(lane - from.x) < 0.08 ? [V(lane, from.y + 0.14, z)] : [...(passes ? [V(from.x, level, flush)] : []), V(lane, level, flush), ...(flush < z ? [V(lane, level + 0.1, z)] : [])]), V(lane, turn, z), ...last];
            const tidy = square.filter((p, j) => j < 1 || j === square.length - 1 || p.distanceTo(square[j - 1]!) > 0.035); // no jog shorter than a bend
            const bent = [1.6, 1.3, 1.1].map((f) => filletPolyline(tidy, bend * f)).find((q) => q);
            if (bent) {
              // tied wherever it runs straight level or in the lane
              const runs = tidy.slice(1, -2).map((p, j) => new THREE.Line3(p, tidy[j + 2]!)).filter((l) => l.distance() > 0.1), near = new THREE.Vector3();
              const laced = (p: THREE.Vector3) => runs.some((l) => l.closestPointToPoint(p, true, near).distanceTo(p) < 0.0025 && near.distanceTo(l.start) > 0.045 && near.distanceTo(l.end) > 0.045);
              lay(media, dressed(bent, bend, CABLE_BODIES.pwrDC!, laced, [...behind(def.id), ...unitBoxes, ...besideLane], 0.006, 0.02, phase), `${name}-${k ? 'rtn' : 'neg'}`, [def.id], k ? '+RTN' : '-48V', undefined, inlet, [undefined, undefined], laced);
              continue;
            }
            const back = Math.min(0.1, end.z + rack.d / 2 - 0.03), curve = start.y > unit.y - 0.33 - Math.min(0.12, Math.max(0, out.z - z - 0.3)) // level with the unit: one open loop from back to back; from a shallow device a little further down too
              ? dressed([...round, ...sweep(out, dir.clone().multiplyScalar(0.08), new THREE.Vector3(end.x, end.y, end.z - 0.018), new THREE.Vector3(0, 0.02, back), 24), end], bend, CABLE_BODIES.pwrDC!, () => false, [...behind(def.id), ...unitBoxes, ...besideLane], (inlet.front ? 0.05 : 0.012) + Math.max(0, out.distanceTo(end) - 0.3) * 0.08, 0.02, phase)
              : dressed([...round, ...sweep(out, dir.clone().multiplyScalar(0.07).add(new THREE.Vector3(0, 0, Math.min(0, z - out.z) * (inlet.front ? 0.18 : dir.z ? 0.1 : 0.3))), door, slant.clone().multiplyScalar(Math.max(1, (door.y - out.y) / 0.12)), 16), ...sweep(door, inlet.front ? slant : slant.clone().setLength(0.054), base, new THREE.Vector3(0, 0.03, 0), 6).slice(1),
              ...Array.from({ length: Math.max(1, Math.ceil((top - tie) / 0.05)) }, (_, q, all = Math.max(1, Math.ceil((top - tie) / 0.05))) => base.clone().lerp(crest, (q + 1) / all)),
              ...sweep(crest, new THREE.Vector3(0, 0.04, 0), over, lean, 6).slice(1), ...sweep(over, lean.clone().add(new THREE.Vector3(0, 0, -0.01)), new THREE.Vector3(end.x, end.y, end.z - 0.018), new THREE.Vector3(0, 0.022, 0.052), 12).slice(1), end],
              bend, CABLE_BODIES.pwrDC!, held, [...behind(def.id), ...unitBoxes, ...besideLane], 0.012, 0.02, phase);
            lay(media, curve, `${name}-${k ? 'rtn' : 'neg'}`, [def.id], k ? '+RTN' : '-48V', undefined, inlet, [undefined, undefined], held);
          }
        });
      }
      units.forEach((u, n) => levers(t, `${b.key}-${u.side}${n >> 1 || ''}`, undefined,
        ([x, y]) => [new THREE.Vector3(rack.x - x / 1000, u.y + y / 1000, u.z - t.lever!.out / 1000), OUT], (s) => fed.get(`${n}:${t.loads.indexOf(s)}`)));
    };
    /** This rack's end of a -48 V feeder: from the studs of its distribution unit, or the breaker of its rectifier, down to the floor. */
    const feederLeg = (f: DcFeeder) => {
      const r = f.cable.odM / 2, bend = f.cable.bendM, pitch = f.cable.odM * 1.15 + 0.005, name = `feeder-${f.id}`, sleeve = (k: number): CableEnd => { const m = MEDIA[k ? 'pwrDCfeedrtn' : 'pwrDCfeed']!; return { free: 0, band: { at: 0.05, length: 0.06, tint: tintOver(m.boot, m.jacket) } }; };
      const mm2 = Number(f.cable.size.split('x').pop()), body = cableBody(f.cable.odM, Math.round(mm2 / 0.132), 0.00041); // class 5 copper, 0.41 mm strands
      const phase = nextPhase(), leg = (end: 'to' | 'from', k: number, pts: THREE.Vector3[], devs: string[], tied: (p: THREE.Vector3) => boolean, obstacles: Obstacle[], slack = 0.008) => {
        lay(k ? 'pwrDCfeedrtn' : 'pwrDCfeed', dressed(pts, bend, body, tied, obstacles, slack, 0.018, phase), `${name}-${end}-${k ? 'rtn' : 'neg'}`, devs, k ? '+RTN' : '-48V', r, undefined, [sleeve(k), undefined], tied);
        const hole = pts.at(-1)!;
        registry.floorEnds.set(`${f.id}:${end}:${k}`, hole.clone());
        for (const y of [0.001, 0.042]) feederBrush.push(boxGeo(r * 2 + 0.03, 0.004, r * 2 + 0.03, hole.x, y, hole.z));
      };
      /** Off the front of a unit: out, a sweep to the side, and down along the front rail, tied to it, into the floor. The outermost cable takes
       *  the outer place on the rail and each next one passes below it, so none crosses another. */
      const downTheRail = (end: 'to' | 'from', nth: number, family: TerminalFamily, stud: (k: number) => THREE.Vector3, devs: string[]) => {
        const s = stud(0).x + stud(1).x >= 2 * rack.x ? 1 : -1;
        for (const k of [0, 1]) {
          const p = terminal(family, stud(k), IN, DOWN, name)(), i = 2 * nth + ((p.x - stud(1 - k).x) * s > 0 ? 0 : 1), layer = i >> 1, fall = Math.min(1, (p.y - 0.12) / 0.5), y = p.y - (0.34 + i * pitch * 1.2) * fall;
          const x = rack.x + s * (0.256 - r - (i % 2) * pitch), z = rack.d / 2 - 0.09 + 0.018 + r + layer * pitch;
          // one long S from under the lug to the rail: a thick lead spreads its bend, it has no corners. It leaves the panel a little, clear of the units below
          const foot = new THREE.Vector3(x, y, z), reach = (p.y - y) * 0.5, sweep = new THREE.CubicBezierCurve3(p, p.clone().setY(p.y - reach).setZ(Math.max(p.z, z)), foot.clone().setY(y + reach), foot).getSpacedPoints(24);
          leg(end, k, [...sweep.slice(0, -1), ...Array.from({ length: Math.ceil(y / 0.05) + 1 }, (_, q, all = Math.ceil(y / 0.05)) => new THREE.Vector3(x, y * (1 - q / all), z))], devs, (q) => Math.abs(q.x - x) < 0.004 && q.y < y - 0.03,
            [{ lo: [rack.x - 0.3, 0, -rack.d / 2], hi: [rack.x + 0.3, rack.h, rack.d / 2 - 0.084] }, { lo: [rack.x - 0.3, 0, rack.d / 2 - 0.006], hi: [rack.x + 0.3, rack.h, rack.d] },
              ...[-1, 1].map((e): Obstacle => ({ lo: [rack.x + e * 0.32 - 0.0615, 0, rack.d / 2 - 0.1], hi: [rack.x + e * 0.32 + 0.0615, rack.h, rack.d / 2] }))]); // the units and rails behind it, the door in front
          tied.push({ media: 'dc', in: (q) => Math.abs(q.x - (rack.x + s * 0.235)) < 0.035 && q.z > rack.d / 2 - 0.085, from: 0.12, to: y - 0.02, post: rack.x + s * 0.241 });
        }
      };
      if (f.from === b.key) {
        // a breaker for a thick pair is as wide as several small ones
        // out of the rear of the plant, over to the side, and down in front of the rear rail into the floor, two abreast: the lead nearest to that side
        // takes the outer place, the next feeder goes down behind this one, so none crosses another
        const u = plant.find((q) => q.def.id === f.dev), spots = u ? bigBreaker(u, f.circuit) : [], all = feeders.filter((q) => q.from === b.key && q.dev === f.dev).length;
        if (u && spots.length) {
          const start = atBreaker(u, spots, name), s = start.from(0).x + start.from(1).x >= 2 * rack.x ? 1 : -1, z = -rack.d / 2 + 0.212 + r + (all - 1 - f.nth) * pitch;
          for (const k of [0, 1]) {
            const p = start.from(k), x = rack.x + s * (0.277 - ((p.x - start.from(1 - k).x) * s > 0 ? 0 : pitch));
            const a = new THREE.Vector3(x, p.y - 0.3, z), foam = inSlot(start.slot);
            leg('from', k, [...start.inside![k]!, ...new THREE.CubicBezierCurve3(p, p.clone().setZ(p.z - 0.17), a.clone().setY(a.y + 0.2), a).getSpacedPoints(22), ...Array.from({ length: Math.ceil(a.y / 0.05) }, (_, q, all = Math.ceil(a.y / 0.05)) => new THREE.Vector3(x, a.y * (1 - (q + 1) / all), z))], [u.def.id],
              (q) => foam(q) || (Math.abs(q.x - x) < 0.004 && q.y < a.y - 0.02), behind('', u.def.id));
          }
          tied.push({ media: 'dc', in: (q) => Math.abs(q.x - (rack.x + s * 0.264)) < 0.02 && q.z < -rack.d / 2 + 0.22 + all * pitch + r, from: 0.12, to: start.from(0).y - 0.31, post: rack.x + s * (rack.w / 2 - 0.0135), rear: true });
        }
      }
      if (f.to !== b.key) return;
      const own = plant.filter((u) => u.t.role === 'distribution')[f.unit];
      if (own) { downTheRail('to', f.unit, 'lug-ring', (k) => onPanel(own, own.t.input![k]!, 0, 0.004), [own.def.id]); return; }
      const at = rearDcUnits(b, { d: rack.d, h: rack.h, u: b.ruHeight ?? 42 })[f.unit];
      if (!at) return;
      // up the lane between rail and power strip on the side of its feed, then to the studs from below. Those of B are on the far side of the
      // upper unit: its pair leaves the lane last of all, above the strips, and crosses between the two units behind everything else
      const sx = f.side === 'A' ? 1 : -1, zc = -rack.d / 2 + DC_LANE.z;
      for (const k of [0, 1]) {
        const [ix, iy] = DC_TERMINALS[REAR_DC]!.input![k]!, exit = sx > 0 ? DOWN : new THREE.Vector3(-0.5, -0.866, 0), from = terminal('lug-ring', new THREE.Vector3(rack.x - ix / 1000, at.y + iy / 1000, at.z), OUT, exit, name)();
        const gap = f.cable.odM * 0.53, lane = rack.x + sx * (DC_LANE.x - r - (sx > 0 ? k : 1 - k) * (f.cable.odM + 0.0015)), foot = sx > 0 ? from.y - 0.24 : at.y - 0.32;
        const over = (x: number, y: number, z: number) => new THREE.Vector3(rack.x + x + (k ? -1 : 1) * gap * (x < -0.17 ? 1 : 0), at.y + y + (k ? 1 : -1) * gap * (x < -0.17 ? 0.5 : 1), -rack.d / 2 + z);
        const path = sx > 0 ? new THREE.CubicBezierCurve3(from, from.clone().setY(from.y - 0.12), new THREE.Vector3(lane, foot + 0.12, zc), new THREE.Vector3(lane, foot, zc)).getSpacedPoints(20)
          : new THREE.CatmullRomCurve3([from, from.clone().add(new THREE.Vector3(-0.014, -0.022, -0.02)), over(0.11, -0.078, 0.062), over(-0.02, -0.079, 0.056), over(-0.13, -0.072, 0.082), over(-0.194, -0.088, 0.118), new THREE.Vector3(lane, at.y - 0.172, zc), new THREE.Vector3(lane, foot, zc)], false, 'centripetal').getSpacedPoints(36);
        leg('to', k, [...path.slice(0, -1), ...Array.from({ length: 13 }, (_, q) => new THREE.Vector3(lane, foot * (1 - q / 12), zc))], [], (q) => (Math.abs(q.x - lane) < 0.003 && q.y < foot - 0.03) || (sx < 0 && q.y > at.y - 0.11 && Math.abs(q.x - rack.x + 0.07) < 0.012), [...behind(''), ...besideLane], sx < 0 ? 0.002 : undefined); // where it crosses behind the units it is tied once to their mounting
      }
    };
    const batteries = plant.filter((u) => u.t.role === 'battery').sort((p, q) => q.def.u - p.def.u), shelf = plant.find((u) => u.t.role === 'rectifier');
    /** A thick lead from the plant to a terminal in front: out of the rear, over the edge at side `s`, forward beside the units, through the gap between
     *  front rail and post midway between two rings, round the rail and into the terminal from above or below. One long sweep after the other: such a
     *  lead has no corners where nothing holds it. Of a pair, the lead that is the outer one at the side is the foremost in front, so the two never cross.
     *  `column`: how far out it runs beside the units; what leaves the plant nearer to that side takes the inner columns. */
    const sideLead = (from: Unit, inside: THREE.Vector3[], q: THREE.Vector3, up: 1 | -1, s: 1 | -1, outer: 0 | 1, column: number, bend: number, body: CableBody, phase: number) => {
      const p = inside.at(-1)!, gap = 2 * U, x = rack.x + s * (0.2496 + outer * 0.0096), xv = rack.x + s * (column + outer * 0.01), rear = p.z - (column > 0.26 ? 0.105 : 0.075);
      const least = (q.y + up * bend * 2.2 - RAIL_BASE_M) / gap - 0.5, y = RAIL_BASE_M + ((up > 0 ? Math.ceil(least) : Math.floor(least)) + 0.5) * gap, fall = THREE.MathUtils.clamp(Math.abs(p.y - y) * 0.45, 0.08, 0.17);
      const turn = new THREE.Vector3(xv, p.y - Math.sign(p.y - y) * fall, rear), slot = new THREE.Vector3(x, y, rack.d / 2 - EAR_FRONT - 0.026), clear = slot.clone().setZ(rack.d / 2 - EAR_FRONT + 0.003), along = Math.max(0.05, Math.abs(turn.y - y) * 0.55), fallTo = Math.sign(turn.y - y) || 1;
      const over = new THREE.CubicBezierCurve3(p, p.clone().setZ(rear - 0.025), turn.clone().setY(turn.y + Math.sign(p.y - y) * fall * 0.6), turn).getSpacedPoints(16), down = new THREE.CubicBezierCurve3(turn, turn.clone().setY(turn.y - fallTo * along), slot.clone().setX(xv).setZ(slot.z - 0.2), slot).getSpacedPoints(24);
      const reach = Math.abs(q.x - x), into = new THREE.CubicBezierCurve3(clear, clear.clone().setZ(clear.z + 0.095 + outer * 0.012), q.clone().add(new THREE.Vector3(s * reach * 0.12, up * Math.max(0.1, Math.abs(y - q.y) * 1.1), 0.012 + outer * 0.012)), q).getSpacedPoints(24);
      const foam = inSlot(slotAt(from)), held = (v: THREE.Vector3) => foam(v) || (v.z > slot.z - 0.004 && v.z < clear.z + 0.002 && Math.abs(v.x - x) < 0.004); // the strip, and the narrow gap between rail and post
      const door: Obstacle = { lo: [rack.x - 0.3, 0, rack.d / 2 - 0.008], hi: [rack.x + 0.3, rack.h, rack.d] };
      return { held, curve: dressed([...inside.slice(0, -1), ...over.slice(0, -1), ...down, slot.clone().lerp(clear, 0.5), ...into], bend, body, held, [...behind('', from.def.id), ...cage, door], 0.008, 0.02, phase) };
    };
    for (const u of plant) {
      if (u.t.role !== 'distribution' || !shelf?.loads.length) continue; // the distribution unit hangs on the plant's largest output
      const name = `plant-${u.def.id}`, up = shelf.def.u > u.def.u ? 1 : -1, spots = bigBreaker(shelf, `node:${u.def.id}`), phase = nextPhase(), r = 0.0046; // 25 mm² H07V-K, 9.2 mm
      for (const k of [0, 1] as const) { // its input studs are on the left, its outputs leave to the right
        const q = terminal('lug-ring-90', onPanel(u, u.t.input![k]!, 0, 0.004), IN, new THREE.Vector3(0, up, 0), name)();
        const { curve, held } = sideLead(shelf, insideLead(shelf, spots, k, name), q, up, -1, k ? 0 : 1, 0.269, r * 8, BIG, phase);
        lay(k ? 'pwrDCrtn' : 'pwrDC', curve, `${name}-${k ? 'rtn' : 'neg'}`, [shelf.def.id, u.def.id], k ? '+RTN' : '-48V', r, undefined, undefined, held);
      }
    }
    /** Right-angle battery plug on a terminal, turned so that its cable leaves along `out`; returns where the cable starts. */
    const batteryPlug = (u: Unit, spot: Spot, positive: boolean, out: THREE.Vector3) => {
      const pos = onPanel(u, spot, 0, 0.0055);
      mainsInstances.push({ fam: 'plug-battery', pos, quat: mainsQuat(new THREE.Vector3(0, 0, -1), out), color: MEDIA[positive ? 'pwrBatP' : 'pwrBatN']!.jacket });
      return pos.clone().addScaledVector(out, 0.036).setZ(pos.z + 0.0125);
    };
    const poleOf = (u: Unit, set: 0 | 1, positive: boolean) => u.t.poles![set]![positive ? 1 : 0]!;
    batteries.forEach((u, i) => {
      const above = batteries[i - 1];
      for (const positive of [false, true]) {
        const media = positive ? 'pwrBatP' : 'pwrBatN', sleeve: CableEnd = { free: 0, boot: { length: 0.012, r0: 0.0064, r1: 0.0048 } };
        if (above) { // parallel link: the plugs look to the right, 30 degrees off level so that each cable passes the plug beside it, and the cable goes round in one open loop
          const down = new THREE.Vector3(0.866, -0.5, 0), rise = new THREE.Vector3(0.866, 0.5, 0), p = batteryPlug(above, poleOf(above, 1, positive), positive, down), q = batteryPlug(u, poleOf(u, 0, positive), positive, rise);
          const arm = p.distanceTo(q) * 0.46, loop = new THREE.CubicBezierCurve3(p, p.clone().addScaledVector(down, arm), q.clone().addScaledVector(rise, arm), q);
          lay(media, dressed(loop.getSpacedPoints(16), MEDIA[media]!.minBendM!, CABLE_BODIES[media]!, () => false, [{ lo: [rack.x - 0.241, 0, -rack.d / 2], hi: [rack.x + 0.241, rack.h, u.d.faceZ + 0.002] }], 0.01, 0.008, i * 2.4),
            `battery-${u.def.id}-${positive ? 'pos' : 'neg'}`, [above.def.id, u.def.id], positive ? '+RTN' : '-48V', undefined, undefined, [sleeve, sleeve]);
        } else if (shelf) {
          const up = shelf.def.u > u.def.u ? 1 : -1, q = batteryPlug(u, poleOf(u, 0, positive), positive, new THREE.Vector3(0, up, 0));
          const spots = shelf.strings.length > 2 ? shelf.strings : shelf.strings.slice(0, 1), k = positive ? 1 : 0, name = `battery-${u.def.id}`;
          if (!spots.length || !shelf.t.inside) continue;
          for (const s of spots) wired.set(s, `battery:${shelf.def.id}`);
          const inside = insideLead(shelf, spots, k, name), side = inside.at(-1)!.x < rack.x ? -1 : 1, outer = (k ? 1 : -1) * side > 0 ? 1 : 0;
          const { curve, held } = sideLead(shelf, inside, q, up, side, outer, 0.2496, MEDIA[media]!.minBendM!, CABLE_BODIES[media]!, i * 2.4);
          lay(media, curve, `${name}-${positive ? 'pos' : 'neg'}`, [shelf.def.id, u.def.id], positive ? '+RTN' : '-48V', undefined, undefined, [undefined, sleeve], held);
        }
      }
    });
    for (const u of plant) { // protective earth to the front rail
      if (!u.t.earth) continue;
      const p = terminal('lug-ring-90', onPanel(u, u.t.earth, 0, 0.002), IN, UP, `earth-${u.def.id}`)(), rail = terminal('lug-ring-90', new THREE.Vector3(rack.x - MOUNT_W / 2, p.y - 0.05, u.d.faceZ + 0.002), IN, UP, `earth-${u.def.id}`)();
      lay('pwrPE', new THREE.CubicBezierCurve3(p, p.clone().add(new THREE.Vector3(0, 0, 0.042)), rail.clone().add(new THREE.Vector3(0.006, -0.008, 0.042)), rail), `earth-${u.def.id}`, [u.def.id], undefined);
    }
    const chassis = b.devices.flatMap((o) => {
      const e = registry.devices[o.id];
      if (!e || o.kind === 'duct' || o.kind === 'patch') return [];
      const y = e.group.position.y, half = (o.h * U) / 2, dp = o.bodyDepthM ?? (o.kind === 'server' ? Math.min(0.72, rack.d - 0.18) : 0.42);
      return [{ id: o.id, lo: y - half, hi: y + half, z: rack.d / 2 - 0.09 - Math.min(dp, rack.d - 0.18), x: rack.x }];
    });
    // a desk unit stands on a shelf that reaches further back than the unit: its plate and side lips are in the way of every cord
    const shelves = b.devices.flatMap((o) => {
      if (o.rackMounted !== false) return [];
      const [lo] = rackUnitYRange(o.u, o.h), z = rack.d / 2 - 0.088 - Math.min(0.35, rack.d - 0.25), lip = (MOUNT_W - 0.03) / 2;
      return [{ id: 'shelf', lo, hi: lo + 0.0045, z: z - 0.004, x: rack.x, half: lip + 0.002 }, ...[-1, 1].map((s) => ({ id: 'shelf', lo, hi: lo + 0.03, z: z + 0.02, x: rack.x + s * lip, half: 0.003 }))];
    });
    const others = (id: string) => [...chassis.filter((c) => c.id !== id), ...shelves];
    if (shelf && !opts.room && !part) { // no room, so nothing under a floor to feed it: the rectifier's own mains is one black three-core cable from the roof entry
      const d = shelf.d, dp = shelf.def.bodyDepthM ?? 0.42, n = laneCount[b.key] ?? 0;
      laneCount[b.key] = n + 1;
      routeOpen = true; routeRigid = 0.03; routeLead = shelf.t.inside ? 0.1 : 0.06; routeRadius = 0.0055; powerRun = true; // behind the DC leads of a unit cabled at the back
      const p = new THREE.Vector3(rack.x + (shelf.t.inside ? 0.06 : 0.15), d.group.position.y + (shelf.t.inside ? shelf.t.inside.out / 1000 - 0.008 : 0), rack.d / 2 - 0.09 - dp - 0.002);
      const inlet: PowerInletDef = { slotId: 'mains', domain: 'ac', inletType: 'iec-c14', inferred: true };
      lay('pwrA', externalCableCurve(p, chanOf.get(b.key)!, trayY - 0.03, n, exitPoint(rack), rack, crossIx++, 0.045), `mains-${shelf.def.id}`, [shelf.def.id], undefined, 0.0055, inlet,
        [{ free: 0, boot: { length: 0.024, r0: 0.0092, r1: 0.0062, ribbed: true } }, undefined]);
      powerRun = false;
    }
    // wall adapters first: they are wider than an outlet, so they need one with free neighbours
    const adapters = (def: DeviceDef) => Number(powerInletsForDevice(def).some((i) => i.adapter));
    [...b.devices].sort((p, q) => adapters(q) - adapters(p)).forEach((def) => {
      const d = registry.devices[def.id];
      if (!d) return;
      const heuristicDepth = def.kind === 'server' ? Math.min(0.72, rack.d - 0.18) : 0.42;
      const depth = def.bodyDepthM != null ? Math.min(def.bodyDepthM, Math.max(0.05, rack.d - 0.18)) : heuristicDepth;
      const rearZ = rack.d / 2 - 0.09 - depth;
      const rackMounted = def.rackMounted !== false;
      const panelW = rackMounted ? PANEL_W : def.bodyWidthM ?? CHASSIS_BODY_W;
      const h = def.h * U - 0.0015;
      // A model that draws its own sockets takes the cord there: the PSU bay of that slot, or the chassis inlet (a UPS has
      // one, so it gets one cord). Everything else keeps the generic A-right / B-left placement.
      const visual = def.chassisAsset ? getVisualChassis(def.chassisAsset, rackMounted) : undefined;
      visual?.updateMatrixWorld(true);
      const slots = powerInletSlots(def, panelW, h).flatMap((s, i) => {
        const own = ownInlet(visual, s.inlet, i);
        if (own === null) return [];
        // a supply that slides into a bay has its socket off the middle of that bay
        const bay = own ? undefined : visual?.getObjectByName(moduleAnchor(s.inlet.slotId) ?? ''), part = def.moduleMounts?.find((m) => m.slotId === s.inlet.slotId)?.part;
        const [mx, my] = bay && part && getModuleAsset(part) ? moduleSocket(part) : [0, 0];
        const p = own?.getWorldPosition(new THREE.Vector3()) ?? bay?.localToWorld(new THREE.Vector3(mx / 1000, my / 1000, 0));
        const hook = own?.userData as { pitch_mm?: number; recess_mm?: number } | undefined;
        if (p && (p.z < 0 || s.inlet.domain === 'dc')) return [{ own: !!own, inlet: { ...s.inlet, front: p.z > 0, ...(hook?.pitch_mm ? { seat: { pitch: hook.pitch_mm / 1000, depth: hook.recess_mm! / 1000 } } : {}) }, x: p.x, y: p.y, z: p.z + (d.group.getObjectByName('chassis')?.position.z ?? 0) }]; // mains cords run at the back
        return [{ own: false, inlet: s.inlet, x: s.x, y: s.y - (s.inlet.domain === 'ac' ? h * 0.1 : h * 0.08) }];
      });
      // an AC cord ends on the outlet's own centreline
      const sweepZ = -rack.d / 2 + 0.04; // behind every rail/channel hazard (NG-PH3D P4)
      const faceZ = -rack.d / 2 + 0.075, endZ = faceZ + 0.008; // PDU / distribution face
      const rackDomain = b.powerDomain ?? 'ac';
      const add = (inlet: PowerInletDef, media: string, connector: string, curve: THREE.Curve<THREE.Vector3>,
                   r: number, minBend: number, sourceConnector: string, polarity?: '-48V' | '+RTN', plugFree = 0.009, pduX?: number, tied?: (p: THREE.Vector3) => boolean) => {
        cords.push({ media, tied, firm: !!tied && !polarity, curve, spare: pduX === undefined ? undefined : spareCord(curve, sourceConnector, r, minBend, pduX), radiusM: r, minBendM: minBend, holdM: 0.085, draw: (curve, spare) => {
        const guard = { length: 0.026, r0: r * 1.5, r1: r * 1.12, ribbed: true };
        const spot = MEDIA[media]!, band = { length: 0.016, tint: tintOver(spot.boot, spot.jacket) };
        const len = curve.getLength();
        let geo = cableGeometry(curve, r, 1, polarity ? undefined : [{ free: 0.016, boot: guard, band: { ...band, at: 0.075 } }, { free: plugFree, boot: { ...guard, length: 0.022 }, band: { ...band, at: plugFree + 0.045 } }], 10 + smoother);
        if (spare) {
          const cord = geo, ring = cableGeometry(spare.curve, r, 1, undefined, 8);
          geo = mergeGeometries([cord, ring], false)!;
          cord.dispose(); ring.dispose();
          tieCoil(spare.curve.getPoint(0), coilThickness(spare.spec, r), r, true, pduX! + Math.sign(rack.x - pduX!) * 0.026);
        }
        const stock = stockOf(sourceConnector, len);
        const key = `${b.key}:${media}:${connector}`;
        const g = groups.get(key) ?? { feed: media, connector, geoms: [], cords: [] };
        groups.set(key, g);
        g.geoms.push(geo);
        const suffix = polarity ? `-${polarity === '-48V' ? 'neg' : 'rtn'}` : '';
        g.cords.push({
          parts: [], serviceLoops: [], curve, mediaKey: media, length: len, profileKey: media, radiusM: r,
          minBendM: minBend, tied, serviceLoopAllowed: false, stockLengthM: stock, excessLengthM: stock - len,
          meta: {
            name: `power-${def.id}-${inlet.slotId}${suffix}`, devs: [def.id], live: false, media, stockLengthM: stock,
            power: {
              domain: inlet.domain, side: inlet.side ?? 'A', psuSlot: inlet.slotId,
              connector, sourceConnector, circuitId: inlet.circuitId, feedId: inlet.feedId,
              polarity, inferred: inlet.inferred ?? !inlet.feedId, inlet: inlet.adapter ? undefined : inlet.inletType, unpublished: inlet.unpublished,
            },
          },
        });
        } });
      };
      const stockOf = (source: string, len: number) => (source in OUTLET_STANDARDS ? MAINS_STOCK_M : POWER_STOCK_M).find((m) => m >= len * 1.02) ?? Math.ceil(len);
      /** What a cord is longer than its way: wound up behind the plugs next to its outlet and tied to the PDU. */
      const spareCord = (curve: THREE.Curve<THREE.Vector3>, source: string, r: number, minBend: number, pduX: number): Laid['spare'] => {
        const len = curve.getLength(), wound = registry.instancer.large ? null : coilSpec(stockOf(source, len) - len - 0.02, minBend, r);
        if (!wound) return undefined;
        const thick = coilThickness(wound, r), R = wound.radiusM, inboard = Math.sign(rack.x - pduX) || 1;
        // flat against the inner side of the power strip, as a fitter ties it, wherever no unit reaches that far back
        const plug = curve.getPointAt(1), cx = pduX + inboard * (0.031 + thick), cz = -rack.d / 2 + 0.082 + R + r, units = behind('').slice(1);
        for (const dy of [0, -0.04, 0.04, -0.08, 0.08, -0.12, 0.12, -0.17, 0.17, -0.23, 0.23, -0.3, 0.3, -0.38, 0.38]) {
          const cy = plug.y - R - 0.02 + dy;
          if (cy - R < rack.h * 0.1 || cy + R > rack.h * 0.9) continue;
          if (units.some((o) => cx + thick > o.lo[0] && cx - thick < o.hi[0] && cy + R > o.lo[1] && cy - R < o.hi[1] && cz + R > o.lo[2])) continue;
          if (coilsBehind.some((c) => c.side && Math.abs(c.x - cx) < c.half + thick && Math.hypot(c.z - cz, c.y - cy) < c.r + R + 0.006)) continue;
          coilsBehind.push({ x: cx, y: cy, z: cz, r: R, half: thick, side: inboard });
          return { spec: wound, hangs: true, curve: coilCurve(new THREE.Vector3(cx, cy, cz), new THREE.Vector3(1, 0, 0), new THREE.Vector3(0, 1, 0), wound, r) };
        }
        for (const q of curve.getSpacedPoints(Math.ceil(len / 0.015)).reverse()) {
          if ((q.x - pduX) * inboard < R + thick + 0.034 || q.y - R < 0.12) continue; // clear of the outlets, off the floor
          const z = Math.max(-rack.d / 2 + 0.012 + thick, q.z - thick - r);
          if (coilsBehind.some((c) => !c.side && Math.abs(c.z - z) < c.half + thick + 0.002 && Math.hypot(c.x - q.x, c.y - (q.y - R)) < c.r + R + 0.012)) continue;
          coilsBehind.push({ x: q.x, y: q.y - R, z, r: R, half: thick });
          return { spec: wound, hangs: true, curve: coilCurve(new THREE.Vector3(q.x, q.y - R, z), new THREE.Vector3(0, 0, -1), new THREE.Vector3(0, 1, 0), wound, r) };
        }
        return undefined;
      };
      for (const { inlet, x, y, z, own } of slots as { inlet: PowerInletDef; x: number; y: number; z?: number; own: boolean }[]) {
        if (rackDomain !== 'mixed' && rackDomain !== inlet.domain) continue; // no silent cross-domain cord
        const side = inlet.side ?? 'A';
        const start = new THREE.Vector3(rack.x + x, d.group.position.y + y, (z ?? rearZ) + (inlet.seat?.depth ?? (own && inlet.domain === 'dc' ? 0 : -0.014)) * (inlet.front ? -1 : 1));
        if (inlet.adapter) {
          // the adapter sits on the power strip itself; only its thin DC cord goes to the unit's jack
          const jack = dcJack(def.chassisAsset), laneX = rack.x + (side === 'A' ? 1 : -1) * (rack.w / 2 - PDU_INSET);
          const at = new THREE.Vector3(rack.x + (jack?.x ?? x), d.group.position.y + (jack?.y ?? 0), rearZ), oy = takeOutlet(side, 'c13', at.y + 0.09);
          for (const o of [...outlets[side]]) if (Math.abs(rack.h * 0.11 + o.y - oy) < 0.066) outlets[side].splice(outlets[side].indexOf(o), 1);
          mainsInstances.push({ fam: 'adapter-wall', pos: new THREE.Vector3(laneX, oy, faceZ), quat: mainsQuat(new THREE.Vector3(0, 0, 1), new THREE.Vector3(0, -1, 0)) },
            { fam: 'plug-dc-barrel', pos: at, quat: mainsQuat(new THREE.Vector3(0, 0, 1), new THREE.Vector3(0, -1, 0)) });
          const curve = sideCordCurve(at.clone().setZ(at.z - 0.013), new THREE.Vector3(laneX, oy - 0.049, faceZ - 0.0175), new THREE.Vector3(side === 'A' ? -0.55 : 0.55, -0.75, -0.36), -rack.d / 2 + 0.01, 0.016, { x: laneX, z: faceZ }, others(def.id), !registry.instancer.large, 0.014);
          add(inlet, side === 'B' ? 'pwrB' : 'pwrA', 'dc-barrel', curve, 0.0022, 0.016, 'ac-adapter', undefined, 0);
          continue;
        }
        if (inlet.domain === 'ac') {
          const feed = side === 'B' ? 'pwrB' : 'pwrA';
          const c19 = takesC19(inlet.inletType);
          const connector = c19 ? 'c19' : 'c13';
          const sourceConnector = c19 ? 'c20' : 'c14';
          const laneX = rack.x + (side === 'A' ? 1 : -1) * (rack.w / 2 - PDU_INSET);
          const minBend = c19 ? C19_BEND : MEDIA[feed]!.minBendM!;
          // a cord that has to pass another supply on its way to its PDU runs below that supply's cord
          const crosses = slots.some((o) => o.inlet !== inlet && (o.inlet.side ?? 'A') !== side && Math.abs(o.y - y) < 0.02
            && (o.x - x) * (laneX - rack.x - x) > 0);
          const drop = Math.max(0, Math.min(crosses ? 0.035 : 0.008, y + h / 2 - 0.006));
          const r = c19 ? C19_R : MEDIA[feed]!.r;
          const upstream = inlet.sourceDev ? takeRackOutlet(inlet.sourceDev, c19) : undefined;
          let curve: THREE.CatmullRomCurve3;
          let sourcePlug: MainsFamily | null = null; // null: an IEC C14/C20 plug
          const past = (to: number) => chassis.reduce((m, c) => (c.id === def.id || c.z > start.z - 0.03 ? m : m + Math.max(0, Math.min(c.hi, Math.max(start.y, to)) - Math.max(c.lo, Math.min(start.y, to)))), 0);
          if (upstream) { // a saved feed names a UPS or ATS in this rack: the cord goes to that unit's own outlet
            curve = powerCordCurve(start, upstream.x, Math.min(sweepZ, upstream.z - 0.03), upstream.z - 0.008, minBend, drop, upstream.y, y + h / 2 - drop - 0.006);
          } else if (spec.exit === 'side') {
            const exit = cordExit(standard, side === 'A' ? 1 : -1), schuko = standard === 'cee7';
            // above the inlet: the cord leaves this plug downwards, so from an outlet lower down it would have to come round from below. Right beside it there is no room to turn
            const beside = Math.abs(laneX - start.x) < 0.17 && start.z - faceZ < 0.2, oy = takeOutlet(side, 'c13', start.y + (beside ? 0.16 : 0.06), 0, (to) => past(to) + (beside && Math.abs(to - start.y) < 0.11 ? 0.3 : 0) + Math.max(0, start.y - to) * 0.4 + crossed(side, start.y, to));
            plugged[side].push([start.y, oy]);
            sourcePlug = `plug-${standard}` as MainsFamily;
            mainsInstances.push({ cord: `${def.id}/${inlet.slotId}`, fam: sourcePlug, pos: new THREE.Vector3(laneX, oy, faceZ), quat: mainsQuat(new THREE.Vector3(0, 0, 1), exit) });
            const tail = new THREE.Vector3(laneX, oy, faceZ - (schuko ? 0.0064 : 0.0085)).addScaledVector(exit, schuko ? 0.0305 : 0.0285);
            curve = sideCordCurve(start, tail, exit, -rack.d / 2 + 0.01, minBend, { x: laneX, z: faceZ }, others(def.id), !registry.instancer.large);
          } else {
            const straight = standard === 'iec' ? 0 : 0.036; // in-line plug bodies stand this far off the face
            const turn = 2.3 * minBend; // a supply in line with its PDU hooks into an outlet at least one turn above or below it
            const oy = takeOutlet(side, c19 ? 'c19' : 'c13', start.y - drop, Math.abs(laneX - start.x) < turn ? turn : 0, past);
            // behind a unit that reaches almost to the door the cord turns as close to the door as it has to
            const sweep = Math.max(-rack.d / 2 + 0.014, Math.min(sweepZ, start.z - 0.024 - minBend * 1.14));
            if (straight) {
              sourcePlug = `plug-${standard}` as MainsFamily;
              mainsInstances.push({ cord: `${def.id}/${inlet.slotId}`, fam: sourcePlug, pos: new THREE.Vector3(laneX, oy, faceZ), quat: mainsQuat(new THREE.Vector3(0, 0, 1), new THREE.Vector3(0, 1, 0)) });
            }
            curve = powerCordCurve(start, laneX, sweep, straight ? faceZ - straight + 0.004 : endZ, straight ? 0.024 : minBend, drop, oy, y + h / 2 - drop - 0.006);
          }
          let lacedTo: ((p: THREE.Vector3) => boolean) | undefined;
          // hung by its own weight and set between its two plugs, off the units and the strip; in a hall nobody sees one cord
          if (!registry.instancer.large) {
          const things: Obstacle[] = [...behind(def.id), ...(upstream ? [] : [{ lo: [laneX - 0.03, -1, faceZ], hi: [laneX + 0.03, 9, faceZ + 0.055] } as Obstacle])], phase = nextPhase(), body = c19 ? CABLE_BODIES.pwrC19! : CABLE_BODIES[feed]!;
          const hang = (c: THREE.Curve<THREE.Vector3>) => dressed(c.getSpacedPoints(Math.ceil(c.getLength() / 0.004)), minBend, body, () => false, things, 0.03, 0.03, phase, 0.08);
          const rate = (c: THREE.Curve<THREE.Vector3>, tied?: (p: THREE.Vector3) => boolean) => badness({ curve: c, mediaKey: feed, minBendM: minBend, tied }) + 1000 * c.getSpacedPoints(120).slice(6, -9).reduce((m, p) => Math.max(m, depthIn(things, p, body.radiusM) - 0.0012), 0);
          // a cord that has to cross the rack goes level behind its unit and turns at the strip; hung from corner to corner it lies over everything
          const s = curve.getPointAt(0), e = curve.getPointAt(1), into = curve.getTangentAt(1).normalize(), way = Math.sign(e.x - s.x);
          const level = (): THREE.CatmullRomCurve3 | undefined => {
            if (upstream || Math.abs(e.x - s.x) < 0.26) return undefined;
            const passes = slots.some((o) => o.inlet !== inlet && (rack.x + o.x - s.x) * way > 0.02 && Math.abs(o.y - y) < 0.03), door = -rack.d / 2 + 0.024, V = (a: number, b: number, c: number) => new THREE.Vector3(a, b, c);
            // where a cord laid before it runs there is no room: pushed aside, a tied cord would kink
            enter(solid); enter(cords);
            const clear = (c: THREE.Curve<THREE.Vector3>) => c.getSpacedPoints(Math.ceil(c.getLength() / 0.006)).every((q) => freeAt(q, s.y, r + 0.0015));
            const across = V(way, 0, 0), rearward = V(0, 0, -1);
            const heights = [s.y, e.y - into.y * 0.09, e.y - into.y * 0.17, s.y - 0.06, e.y - into.y * 0.13, s.y - 0.09, s.y - 0.12].map((ly) => ly - (side === 'B' ? 0.024 : 0)).filter((ly) => ly < s.y + 0.02); // two feeds that cross pass one above the other
            for (const extra of passes ? [0.055, 0] : [0]) for (const ly of heights.filter((h) => !passes || extra || h < s.y - 0.045)) for (const c of [0.13, 0.11, 0.09, 0.15]) for (const off of [0.95, 0.75, 0.5, 0.3]) {
              // every corner is a bend that begins and ends gradually; between two corners it is tied and runs straight
              const back = Math.max(door, s.z - c * 0.95 - extra), strip = Math.max(door, Math.min(back, e.z - c * off)), pts: THREE.Vector3[] = [], runs: THREE.Line3[] = [];
              const corner = (a: THREE.Vector3, u: THREE.Vector3, b: THREE.Vector3, v: THREE.Vector3) => { const d = a.distanceTo(b) * (u.dot(v) < -0.5 ? 0.68 : u.dot(v) > 0.5 ? 0.36 : 0.5); pts.push(...new THREE.CubicBezierCurve3(a, a.clone().addScaledVector(u, d), b.clone().addScaledVector(v, -d), b).getSpacedPoints(24).slice(pts.length ? 1 : 0)); };
              const run = (b: THREE.Vector3) => { const a = pts.at(-1)!, n = Math.ceil(a.distanceTo(b) / 0.01); if (n > 1) { runs.push(new THREE.Line3(a, b)); for (let k = 1; k <= n; k++) pts.push(a.clone().lerp(b, k / n)); } };
              corner(s, rearward, V(s.x + way * c, ly, back), across);
              if (back - strip > 2 * c) { // a shallow unit: over to the side behind it, then back along the side
                const flank = e.x - way * c * (into.z > 0.5 ? 0.85 : 0.95);
                run(V(flank - way * c, ly, back)); corner(pts.at(-1)!, across, V(flank, ly, back - c), rearward);
                run(V(flank, ly, into.z > 0.5 ? e.z + 0.01 : e.z + c * off)); corner(pts.at(-1)!, rearward, e, into);
              } else { run(V(e.x - way * c * (into.z > 0.5 ? 1 : 2), ly, strip)); corner(pts.at(-1)!, across, e, into); }
              const near = new THREE.Vector3(), laced = (p: THREE.Vector3) => runs.some((l) => l.distance() > 0.06 && l.closestPointToPoint(p, true, near).distanceTo(p) < 0.003 && near.distanceTo(l.start) > 0.02 && near.distanceTo(l.end) > 0.02);
              if (rate(new THREE.CatmullRomCurve3(pts, false, 'centripetal'), laced) > 0.93) continue;
              const laid = dressed(pts, minBend, body, laced, things, 0.004, 0.03, phase, 0.03);
              if (rate(laid, laced) <= 0.88 && clear(laid)) { lacedTo = laced; return laid; }
            }
            return undefined;
          };
          const square = level(), usual = square ?? hang(curve), wrong = square ? 0 : rate(usual), wide = wrong > 0.97 ? wideCord(curve, minBend, rate) : undefined, other = wide && hang(wide);
          curve = (other && rate(other) < wrong ? other : usual) as THREE.CatmullRomCurve3;
          }
          add(inlet, feed, connector, curve, r, minBend, sourcePlug ? standard : sourceConnector, undefined, sourcePlug ? 0 : 0.009, upstream ? undefined : laneX, lacedTo);
          const color = new THREE.Color(MEDIA[feed]!.jacket);
          const startDir = curve.getTangentAt(0).normalize();
          const endDir = curve.getTangentAt(1).normalize().negate();
          plugs.push({
            cord: `${def.id}/${inlet.slotId}`, pos: curve.getPointAt(0), color, kind: c19 ? 'iec-c19' : 'iec-c13',
            quat: new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), startDir),
          });
          if (!sourcePlug) {
            plugs.push({
              cord: `${def.id}/${inlet.slotId}`, pos: curve.getPointAt(1), color, kind: c19 ? 'iec-c20' : 'iec-c14',
              quat: new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), endDir),
            });
          }
        } else if (!feedFromPlant(def, inlet, start)) {
          rearLoads.push({ def, inlet, start }); // else wired to a breaker of the plant in this rack
        }
      }
    });
    dressRearLoads(rearLoads);
    for (const f of feeders) feederLeg(f);
    for (const u of plant) if (u.t.lever) levers(u.t, u.def.id, u.def.id, (s) => [onPanel(u, s, 0, u.t.lever!.out / 1000), IN], (s) => wired.get(s));
    const rearDc = rearDcUnits(b, { d: rack.d, h: rack.h, u: b.ruHeight ?? 42 });
    if (rearDc.length) for (const s of [1, -1]) { // the DC leads on either side are tied to the rear rail
      const side = s === 1 ? 'A' : 'B', own = laneUse[s as 1 | -1], fed = feeders.some((f) => f.to === b.key && f.side === side);
      if (own.length || fed) tied.push({ media: 'dc', in: (q) => Math.abs(q.x - (rack.x + s * 0.205)) < 0.046 && Math.abs(q.z + rack.d / 2 - DC_LANE.z) < 0.014, from: fed ? 0.14 : Math.min(...own) + 0.2, to: Math.min(...rearDc.map((u) => u.y)) - 0.26, post: rack.x + s * 0.2, rear: true });
    }
    const around = [...behind(''), ...besideLane, ...cage];
    makeRoom(cords, (p, r) => depthIn(around, p, r));
    for (const g of groups.values()) {
      const pair = mats.media[g.feed]!;
      const mesh = new THREE.Mesh(track(mergeGeometries(g.geoms, false)!), pair.jk);
      g.geoms.reduce((from, x, i) => {
        const n = x.index?.count ?? 0, m = g.cords[i]!.meta, slot = m.power?.psuSlot;
        if (slot && mesh.geometry.index) cordPart(`${m.devs[0]}/${slot}`, () => { // its triangles collapse to nothing while it is out of the picture
          const ix = mesh.geometry.index!, keep = ix.array.slice(from, from + n);
          return (hide) => { if (hide) (ix.array as Uint32Array).fill(keep[0]!, from, from + n); else (ix.array as Uint32Array).set(keep, from); ix.needsUpdate = true; };
        });
        return from + n;
      }, 0);
      g.geoms.forEach((x) => x.dispose());
      mesh.name = 'power-cords-' + b.key + '-' + g.feed + '-' + g.connector;
      mesh.userData.litMaterial = pair.jk;
      mesh.userData.dimMaterial = pair.jkDim;
      mesh.userData.link = g.cords[0]!.meta;
      let last = 0;
      mesh.userData.cords = g.geoms.map((x, i) => ({ to: (last += x.index?.count ?? 0), meta: g.cords[i]!.meta })); // which cord a triangle of the merged mesh belongs to
      root.add(mesh);
      for (const c of g.cords) registry.cables.push({ ...c, mesh });
    }
  }
  // Straps round every bundle, spaced by its thickness (Huawei site practice: 150 mm under 10 mm, 200 mm to 30 mm, 300 mm above). Data cords
  // get soft hook-and-loop (BICSI: nylon ties deform the pairs), power leads narrow nylon ties; a stub holds each to the post.
  runSide = 0;
  runLink = -1;
  if (!registry.instancer.large) {
    const straps: { at: THREE.Vector3; size: THREE.Vector3; power: boolean; post: number; /** Round a run that goes from the front to the back of the rack. */ along?: boolean; axis?: 'x' }[] = lines ? [] : [...coilTies];
    for (const rack of lines ? [] : Object.values(registry.racks)) {
      const edge = rack.w / 2 - 0.06, runs: { power: boolean; pts: THREE.Vector3[]; r: number }[] = [];
      for (const c of registry.cables) {
        if (c.loose) continue;
        const pts = c.curve.getSpacedPoints(Math.min(400, Math.ceil(c.length / 0.02)));
        if (pts.some((q) => inLane(rack, q) || (!c.mediaKey.startsWith('pwr') && Math.abs(q.x - rack.x) > edge && Math.abs(q.x - rack.x) < rack.w / 2 && q.y < rack.h))) runs.push({ power: c.mediaKey.startsWith('pwr'), pts, r: c.radiusM });
      }
      for (const power of [false, true]) for (const side of [-1, 1]) {
        const here = runs.filter((run) => run.power === power).map((run) => ({ ...run, ties: [] as number[], tall: run.pts.filter((q, j) => { const o = run.pts[j + 1]; return o && inLane(rack, q) && side * (q.x - rack.x) > edge && Math.abs(o.y - q.y) > 3 * Math.hypot(o.x - q.x, o.z - q.z); }).map((q) => q.y) }));
        /** One tie round each lot of cables that lie together at this height; how thick the thickest is. `all`: also where they are still parting. */
        const tieAt = (y: number, all: boolean) => {
          const lots: { run: (typeof here)[number]; p: THREE.Vector3 }[][] = [];
          for (const run of here) {
            const k = run.pts.findIndex((q, j) => {
              const o = run.pts[j + 1];
              return o && (q.y - y) * (o.y - y) <= 0 && inLane(rack, q) && side * (q.x - rack.x) > edge && Math.abs(o.y - q.y) > 3 * Math.hypot(o.x - q.x, o.z - q.z);
            });
            if (k < 0) continue;
            const p = run.pts[k]!.clone().setY(y), mine = [{ run, p }];
            // touching, or one between the other and the post: they share the tie
            for (const lot of lots.filter((l) => l.some((o) => o.p.distanceTo(p) < o.run.r + run.r + 0.006 || Math.abs(o.p.z - p.z) < o.run.r + run.r + 0.004))) mine.push(...lots.splice(lots.indexOf(lot), 1)[0]!);
            lots.push(mine);
          }
          let most = 0;
          for (const lot of lots) {
            const box = new THREE.Box3(), area = lot.reduce((m, o) => m + o.run.r ** 2, 0);
            for (const { run, p } of lot) box.expandByPoint(p.clone().addScalar(run.r)).expandByPoint(p.clone().addScalar(-run.r));
            const size = box.getSize(new THREE.Vector3()).setY(0), thick = Math.max(size.x, size.z);
            if (lot.length < (power ? 2 : 1) || thick > 0.075 || (!all && thick > 0.012 + 3.2 * Math.sqrt(area))) continue;
            most = Math.max(most, thick);
            for (const o of lot) o.run.ties.push(y);
            straps.push({ at: box.getCenter(new THREE.Vector3()).setY(y), size, power, post: rack.x + side * (rack.w / 2 - 0.0135) });
          }
          return most;
        };
        for (let y = 0.15, step = 0.2; y < rack.h - 0.1; y += step) {
          const thick = tieAt(y, false);
          step = !thick ? 0.05 : thick < 0.01 ? 0.15 : thick < 0.03 ? 0.2 : 0.3;
        }
        // whatever came into the manager between two ties gets its own where it starts and ends its way along the post
        if (!power) for (const run of here) for (const end of [Math.min(...run.tall), Math.max(...run.tall)]) {
          const mid = (Math.min(...run.tall) + Math.max(...run.tall)) / 2, y = end + THREE.MathUtils.clamp(mid - end, -0.03, 0.03);
          if (run.tall.length > 1 && !run.ties.some((t) => Math.abs(t - y) < 0.1)) tieAt(y, true);
        }
        // what goes along the side panel, from the roof opening or to the back of a unit, is tied to it: one tie for each lot that lies together
        if (!power) for (let z = rack.d / 2 - LANE_BACK - 0.08; z > -rack.d / 2 + 0.26; z -= 0.2) {
          const lots: THREE.Box3[] = [];
          for (const run of here) {
            for (const [k, q] of run.pts.entries()) {
              const o = run.pts[k + 1];
              if (!o || (q.z - z) * (o.z - z) > 0 || q.y > rack.h || side * (q.x - rack.x) < edge || side * (q.x - rack.x) > rack.w / 2 || Math.abs(o.z - q.z) < 1.4 * Math.hypot(o.x - q.x, o.y - q.y)) continue;
              const box = new THREE.Box3().setFromCenterAndSize(q.clone().setZ(z), new THREE.Vector3().setScalar(2 * run.r)), near = box.clone().expandByScalar(0.008);
              for (const lot of lots.filter((l) => l.intersectsBox(near))) box.union(lots.splice(lots.indexOf(lot), 1)[0]!);
              lots.push(box);
            }
          }
          for (const box of lots) {
            const size = box.getSize(new THREE.Vector3());
            if (Math.max(size.x, size.y) < 0.075) straps.push({ at: box.getCenter(new THREE.Vector3()).setZ(z), size, power, post: rack.x + side * (rack.w / 2 - 0.0135), along: true });
          }
        }
      }
    }
    // DC leads: -48 V and return in one tie, at the same distances
    const dcRuns = tied.length ? registry.cables.filter((c) => /^pwrDC/.test(c.mediaKey)).map((c) => ({ r: c.radiusM, pts: c.curve.getSpacedPoints(Math.min(400, Math.ceil(c.length / 0.02))) })) : [];
    const seen = new Set<string>();
    for (const t of tied) {
      const key = `${t.post.toFixed(3)}:${t.rear ? 'rear' : 'front'}`;
      if (seen.has(key)) continue; // one row of ties for all the cables on that rail
      seen.add(key);
      const top = Math.max(...tied.filter((o) => `${o.post.toFixed(3)}:${o.rear ? 'rear' : 'front'}` === key).map((o) => o.to));
      for (let y = t.from, step = 0.2; y < top; y += step) {
        const box = new THREE.Box3();
        for (const run of dcRuns) {
          const k = run.pts.findIndex((q, j) => { const o = run.pts[j + 1]; return o && (q.y - y) * (o.y - y) <= 0 && t.in(q); });
          if (k >= 0) box.expandByPoint(run.pts[k]!.clone().setY(y).addScalar(run.r)).expandByPoint(run.pts[k]!.clone().setY(y).addScalar(-run.r));
        }
        if (box.isEmpty()) { step = 0.05; continue; }
        const size = box.getSize(new THREE.Vector3()), thick = Math.max(size.x, size.z);
        step = thick < 0.01 ? 0.15 : thick < 0.03 ? 0.2 : 0.3;
        straps.push({ at: box.getCenter(new THREE.Vector3()).setY(y), size, power: true, post: t.post });
      }
    }
    if (straps.length) {
      const strapMat = track(mat('cable-strap', 0x0e0e10, { roughness: 0.85, metalness: 0, side: THREE.DoubleSide }));
      const band = new THREE.InstancedMesh(track(new THREE.CylinderGeometry(1, 1, 1, 26, 1, true)), strapMat, straps.length);
      const stub = new THREE.InstancedMesh(track(new THREE.BoxGeometry(1, 1, 1)), strapMat, straps.length);
      const m4 = new THREE.Matrix4(), still = new THREE.Quaternion(), onSide = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), Math.PI / 2), across = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), Math.PI / 2);
      straps.forEach((t, k) => {
        const hx = (t.axis ? t.size.y : t.size.x) / 2 * 1.08 + 0.0012, hz = (t.along ? t.size.y : t.size.z) / 2 * 1.08 + 0.0012, tall = t.power ? 0.0048 : 0.012;
        band.setMatrixAt(k, m4.compose(t.at, t.axis ? across : t.along ? onSide : still, new THREE.Vector3(hx, tall, hz)));
        const from = t.at.x + Math.sign(t.post - t.at.x) * hx, len = Math.max(0.004, Math.abs(t.post - from));
        stub.setMatrixAt(k, m4.compose(new THREE.Vector3((from + t.post) / 2, t.at.y, t.at.z), still, t.along ? new THREE.Vector3(len, 0.005, tall * 0.8) : new THREE.Vector3(len, tall * 0.8, 0.005)));
      });
      band.name = 'cable-straps-instanced'; stub.name = 'cable-strap-stubs-instanced';
      band.raycast = stub.raycast = () => {};
      root.add(band, stub);
    }
  }
  const mainsMat = mainsInstances.length || registry.breakers.length ? track(mat('mains-hardware', 0xffffff, { roughness: 0.5, metalness: 0.08, vertexColors: true, side: THREE.DoubleSide })) : null;
  for (const fam of new Set(mainsInstances.map((m) => m.fam))) {
    const geo = getBootGeometry(fam);
    if (!geo) continue; // not loaded yet: the cord still ends at its outlet
    const list = mainsInstances.filter((m) => m.fam === fam);
    const im = new THREE.InstancedMesh(geo, mainsMat!, list.length);
    im.name = fam.startsWith('plug-') ? `power-plugs-${fam.slice(5)}` : `${fam}-instanced`;
    const m4 = new THREE.Matrix4(), one = new THREE.Vector3(1, 1, 1);
    const tint = new THREE.Color();
    list.forEach((m, k) => { im.setMatrixAt(k, m4.compose(m.pos, m.quat, one)); im.setColorAt(k, tint.setHex(m.color ?? 0xffffff)); if (m.cord) cordPart(m.cord, instanceOf(im, k)); });
    im.raycast = () => {};
    root.add(im); // stays visible from afar: a cord without its plug would end in the air
  }
  const leverGeo = registry.breakers.length && !lines ? getBootGeometry('mcb-lever') : undefined;
  if (leverGeo) {
    const list = registry.breakers, handle = new THREE.InstancedMesh(leverGeo, mainsMat!, list.length), tint = new THREE.Color();
    const hit = new THREE.InstancedMesh(track(new THREE.BoxGeometry(1, 1, 1)), track(new THREE.MeshBasicMaterial({ visible: false })), list.length), box = new THREE.Matrix4();
    list.forEach((k, i) => {
      k.mesh = handle; k.at = i;
      handle.setMatrixAt(i, leverMatrix(k));
      handle.setColorAt(i, tint.setHex(k.colour));
      hit.setMatrixAt(i, box.compose(k.pos, k.rest, new THREE.Vector3(k.area[0] / 1000, 0.014, k.area[1] / 1000)));
    });
    handle.name = 'mcb-lever-instanced'; handle.raycast = () => {};
    hit.name = 'breaker-hit-instanced'; hit.userData.breakers = list;
    root.add(handle, hit);
  }
  if (feederBrush.length) root.add(mergeParts('feeder-brush', track(mat('feeder-brush', 0x0d0e10, { roughness: 1, metalness: 0 })), feederBrush));
  const plugMat = plugs.length ? track(mat('power-plug', 0xffffff, { roughness: 0.85, metalness: 0, vertexColors: true })) : null;
  for (const kind of ['iec-c13', 'iec-c19', 'iec-c14', 'iec-c20'] as const) {
    const list = plugs.filter((p) => p.kind === kind);
    if (!list.length) continue;
    const c19 = kind === 'iec-c19' || kind === 'iec-c20';
    const source = kind === 'iec-c14' || kind === 'iec-c20';
    const model = getBootGeometry(c19 ? 'iec-c19' : 'iec-c13');
    const TURN = new THREE.Quaternion(1, 0, 0, 0); // the model's nose points along +y, `quat` turns +y to the cord
    const im = new THREE.InstancedMesh(model ?? track(c13PlugGeometry(
      c19 ? C19_R : MEDIA.pwrA!.r,
      c19 ? (source ? 1.25 : 1.4) : 1,
      c19 ? (source ? 1.05 : 1.3) : (source ? 0.78 : 1),
    )), plugMat!, list.length);
    im.name = `power-plugs-${kind.replace('iec-', '')}`;
    const m4 = new THREE.Matrix4();
    // the moulded plug sits in its socket; at the PDU, where the cord turns right behind it, it is the short-bodied type
    const scale = new THREE.Vector3(1, model && source ? 0.6 : 1, 1), inward = new THREE.Vector3(0, model ? (source ? 0.0155 : 0.026) : 0, 0);
    list.forEach((p, k) => { const q = model ? p.quat.clone().multiply(TURN) : p.quat; m4.compose(inward.clone().applyQuaternion(q).add(p.pos), q, scale); im.setMatrixAt(k, m4); im.setColorAt(k, p.color); if (p.cord) cordPart(p.cord, instanceOf(im, k)); });
    root.add(im);
  }

  // An installed optic is there whether or not something is plugged into it (it used to show only together with its cable).
  const cabledPorts = new Set(opts.links.flatMap((l) => [l.a, l.b].map(([dev, port]) => `${dev}:${port}`)));
  for (const def of opts.racks.flatMap((r) => r.devices)) for (const { port, part } of def.optics ?? []) {
    const family = opticFamily(part), at = worldPort(def.id, port);
    if (!family || !at || cabledPorts.has(`${def.id}:${port}`)) continue;
    const inward = new THREE.Vector3(0, 0, -1).applyQuaternion(registry.devices[def.id]!.group.getWorldQuaternion(new THREE.Quaternion()));
    const it = { pos: at, quat: new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), inward), color: new THREE.Color(0xffffff) };
    bootInstances[family].push(it);
    if (family.startsWith('qsfp-')) bootInstances['qsfp-pull-loop'].push(it);
  }

  // NG-PH3D 3a: flush the queued rj45/lc boot instances — one InstancedMesh
  // draw call per family instead of the several per-cable-end meshes the
  // procedural fallback above builds. White base + per-instance colour
  // reproduces the doc's housing-colour convention (SFF-8432 Note 13 /
  // TIA-598-C) without a material per media.
  const ONE = new THREE.Vector3(1, 1, 1);
  for (const fam of [
    'rj45', 'lc', 'mpo', 'sfp-lc', 'sfp-lc-mm', 'sfp-dac', 'sfp-rj45',
    'qsfp-dac', 'qsfp-lc', 'qsfp-mpo', 'qsfp-mpo-open', 'rj45-hood', 'qsfp-pull-loop',
  ] as BootFamily[]) {
    const list = bootInstances[fam];
    if (!list.length) continue;
    const geo = getBootGeometry(fam);
    if (!geo) continue;
    // COLOR_0 holds the part colours (white = takes the instance's tint)
    const bootMat = track(mat('boot-instanced-' + fam, 0xffffff, {
      roughness: fam === 'rj45' ? 0.28 : fam === 'rj45-hood' ? 0.58 : 0.42, metalness: /sfp/.test(fam) ? 0.4 : 0.02, vertexColors: !!geo.getAttribute('color'),
    }));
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
  if (connectorLatchInstances.length) {
    const latchMat = track(mat('data-connector-latch', 0xffffff, {
      roughness: 0.35, metalness: 0.72, vertexColors: true,
    }));
    const latch = new THREE.InstancedMesh(
      track(new THREE.BoxGeometry(0.009, 0.007, 0.0018)),
      latchMat,
      connectorLatchInstances.length,
    );
    latch.name = 'data-connector-latch-instanced';
    const m4 = new THREE.Matrix4();
    connectorLatchInstances.forEach((it, i) => {
      m4.compose(it.pos, it.quat, ONE);
      latch.setMatrixAt(i, m4);
      latch.setColorAt(i, it.color);
    });
    latch.instanceMatrix.needsUpdate = true;
    if (latch.instanceColor) latch.instanceColor.needsUpdate = true;
    root.add(latch);
    registry.fineDetail.push(latch);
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
  const cageMat = track(mat('cage-instanced', 0x45474b, { roughness: 0.62, metalness: 0.35 }));
  const jackMat = track(mat('jack-instanced', 0xffffff, { roughness: 0.5, metalness: 0.1, vertexColors: true }));
  for (const fam of ['cage-sfp', 'cage-qsfp', 'cage-rj11', 'jack-rj45', 'jack-lc'] as CageFamily[]) {
    const list = cageInstances[fam];
    if (!list.length) continue;
    const geo = getBootGeometry(fam)!;
    const im = new THREE.InstancedMesh(geo, fam.startsWith('jack-') ? jackMat : cageMat, list.length);
    im.name = fam + '-instanced';
    const m4 = new THREE.Matrix4();
    list.forEach((it, i) => {
      m4.compose(it.pos, it.rear ? CAGE_QUAT_REAR : CAGE_QUAT, it.scale ?? ONE);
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
  if (supplyParts.length) {
    const im = new THREE.InstancedMesh(UNIT_BOX, track(mat('supply-parts', 0xffffff, { roughness: 0.55, metalness: 0.35 })), supplyParts.length);
    im.name = 'supply-parts-instanced';
    im.raycast = () => {}; // a click lands on the chassis behind it
    const m4 = new THREE.Matrix4(), tint = new THREE.Color();
    supplyParts.forEach((it, i) => { im.setMatrixAt(i, m4.compose(it.pos, IDENTITY_QUAT, it.scale)); im.setColorAt(i, tint.setHex(it.color)); });
    root.add(im);
  }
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

  if (part) return { root, registry, trayY, rowWidthM: rowWidth, hall: root };

  if (opts.floor) {
    // 600 mm tiles on a 0.6 m grid; the row in front of the racks (cold aisle) is perforated so conditioned air reaches the intakes
    const tile = (perforated: boolean) => {
      const c = document.createElement('canvas');
      c.width = c.height = 256;
      const x = c.getContext('2d')!;
      x.fillStyle = '#6c7176'; x.fillRect(0, 0, 256, 256);
      for (let k = 0; k < 900; k++) { x.fillStyle = k % 2 ? 'rgba(255,255,255,.10)' : 'rgba(40,44,50,.08)'; x.fillRect((k * 97) % 256, (k * 57 + (k >> 3) * 31) % 256, 2, 2); }
      if (perforated) {
        x.fillStyle = '#23262a';
        // round holes, 25 % open; the high-flow panels are gratings with slots between bars
        const slot = { 'tate-grateaire': 7, 'tate-directaire': 8.6 }[opts.room?.floor_tile ?? ''];
        if (slot) for (let b = 0; b < 17; b++) for (const a of [20, 94, 168]) x.fillRect(a, 24 + b * 12.4, 68, slot);
        else for (let a = 0; a < 18; a++) for (let b = 0; b < 18; b++) { x.beginPath(); x.arc(26 + a * 12, 26 + b * 12, 3.6, 0, 7); x.fill(); }
      }
      x.strokeStyle = '#34373b'; x.lineWidth = 3; x.strokeRect(0, 0, 256, 256);
      const t = track(new THREE.CanvasTexture(c));
      t.colorSpace = THREE.SRGBColorSpace; t.wrapS = t.wrapT = THREE.RepeatWrapping; t.anisotropy = 8;
      const m = track(mat(perforated ? 'floor-perforated' : 'floor-tile', 0xffffff, { roughness: 0.72, metalness: 0, envMapIntensity: 0.6 }));
      m.map = t;
      return m;
    };
    const room = opts.room, nx = Math.ceil((room?.width_m ?? rowWidth + 1.2) / 0.6 - 1e-6), depth = rackDepth, front = rowFront;
    const slab = (z0: number, rows: number, m: THREE.MeshStandardMaterial, name: string, wide = nx, x = 0) => {
      const g = track(new THREE.BoxGeometry(wide * 0.6, 0.035, rows * 0.6)), uv = g.getAttribute('uv');
      for (let k = 0; k < uv.count; k++) uv.setXY(k, uv.getX(k) * wide, uv.getY(k) * (k >= 8 && k < 16 ? rows : 0.05));
      const mesh = new THREE.Mesh(g, m);
      mesh.name = name;
      mesh.position.set(x, -0.0185, z0 + rows * 0.3);
      mesh.receiveShadow = true;
      mesh.raycast = () => {};
      hall.add(mesh);
    };
    // air comes up in front of the racks only; tiles beside that stretch stay closed
    const coldFor = (w: number) => (room ? Math.min(nx, 2 * Math.round((w / 0.6 - nx) / 2) + nx) : nx), plain = tile(false), holes = tile(true);
    const back = room ? Math.max(1, Math.round((room.depth_m / 2 + front) / 0.6)) : Math.ceil((front + depth / 2 + 0.6) / 0.6);
    const ahead = room ? Math.max(1, Math.round((room.depth_m / 2 - front) / 0.6) - 1) : 1;
    const z0 = lines ? wallZ : front - back * 0.6, deep = lines ? Math.round(-wallZ / 0.3) : back + 1 + ahead, z1 = z0 + deep * 0.6;
    const strips = lines ? lines.size.filter((s) => s.d).map((s) => ({ k: s.turn ? Math.round((s.z - s.d / 2 - 0.05 - z0) / 0.6) - 1 : Math.round((s.z + s.d / 2 + 0.05 - z0) / 0.6), cold: coldFor(s.w) })) : [{ k: back, cold: coldFor(rowWidth) }];
    for (let k = 0, closed = 0; k <= deep; k++) {
      const cold = Math.max(0, ...strips.filter((s) => s.k === k).map((s) => s.cold)), sideTiles = (nx - cold) / 2;
      if (k < deep && !cold) { closed++; continue; }
      if (closed) slab(z0 + (k - closed) * 0.6, closed, plain, k === closed ? 'floor-tiles' : 'aisle-tiles');
      closed = 0;
      if (k === deep) break;
      slab(z0 + k * 0.6, 1, holes, 'cold-aisle-tiles', cold);
      if (sideTiles > 0) for (const s of [-1, 1]) slab(z0 + k * 0.6, 1, plain, 'aisle-tiles', sideTiles, (s * (cold + sideTiles) * 0.6) / 2);
    }
    if (room) {
      const hw = nx * 0.3, drop = 0.45;
      const legs = [...Array.from({ length: nx + 1 }, (_, k) => [-hw + k * 0.6, z1]), ...Array.from({ length: nx + 1 }, (_, k) => [-hw + k * 0.6, z0]),
        ...Array.from({ length: deep - 1 }, (_, k) => [-hw, z0 + (k + 1) * 0.6]), ...Array.from({ length: deep - 1 }, (_, k) => [hw, z0 + (k + 1) * 0.6])] as [number, number][];
      hall.add(mergeParts('floor-pedestals', mats.tray, legs.map(([x, z]) => boxGeo(0.03, drop, 0.03, x * 0.995, -0.036 - drop / 2, z * 0.995))));
      const slabMat = track(mat('subfloor', 0x3a3d41, { roughness: 0.95, metalness: 0 }));
      const sub = new THREE.Mesh(track(new THREE.BoxGeometry(nx * 0.6 + 0.2, 0.08, z1 - z0 + 0.2)), slabMat);
      sub.name = 'subfloor';
      sub.position.set(0, -0.036 - drop - 0.04, (z0 + z1) / 2);
      sub.raycast = () => {};
      hall.add(sub);
      if (room.walls) {
        // one-sided planes facing in: the walls between the viewer and the racks vanish by themselves
        const paint = track(mat('room-wall', 0x8e949b, { roughness: 0.92, metalness: 0 })), mid = (z0 + z1) / 2;
        for (const [w, x, z, ry] of [[nx * 0.6, 0, z0, 0], [nx * 0.6, 0, z1, Math.PI], [z1 - z0, -hw, mid, Math.PI / 2], [z1 - z0, hw, mid, -Math.PI / 2]] as const) {
          const wall = new THREE.Mesh(track(new THREE.PlaneGeometry(w, room.height_m)), paint);
          wall.name = 'room-wall';
          wall.position.set(x, room.height_m / 2, z);
          wall.rotation.y = ry;
          wall.raycast = () => {};
          wall.userData.noShadow = true; // it may be the invisible one: its shadow would fall from nowhere
          hall.add(wall);
        }
      }
      // rack PDUs to the UPS and on to the transfer switch, mains and generator, below the tiles
      const feeds = input.racks.flatMap((b): PduFeed[] => {
        const r = registry.racks[b.key], row = plan?.[r?.row ?? 0], s = row?.turn ? -1 : 1, up = row?.z ?? 0;
        if (!r || b.enclosure === 'outdoor-nema') return [];
        const at = (side: 'A' | 'B', x: number, y: number, rectifier?: string, reach?: number): PduFeed => ({ rack: b.key, side, rectifier, reach, x: s * (r.x + x), y, z: up - s * (r.d / 2 - 0.1), rear: s === 1 ? -1 : 1, rearZ: up - (s * r.d) / 2 });
        return [
          ...(['ac', 'mixed'].includes(b.powerDomain ?? 'ac') ? (['A', 'B'] as const).map((side) => at(side, (side === 'A' ? 1 : -1) * (r.w / 2 - PDU_INSET), r.h * 0.11 + 0.01)) : []),
          // up the rear of the rack to the height of the shelf; where its AC terminals sit is not in the datasheet
          ...b.devices.flatMap((def) => (def.chassisAsset && RECTIFIERS[def.chassisAsset] && registry.devices[def.id] ? [at('A', 0.13 - 0.04 * (def.u % 3), registry.devices[def.id]!.group.position.y, def.chassisAsset, Math.max(0, registry.devices[def.id]!.faceZ - (def.bodyDepthM ?? 0.42) + r.d / 2 - 0.1))] : [])),
        ];
      });
      const between = (part ? [] : lines ? feedersOf(input, room) : feeders).flatMap((f) => [0, 1].flatMap((k): DcRun[] => {
        const to = registry.floorEnds.get(`${f.id}:to:${k}`), from = registry.floorEnds.get(`${f.id}:from:${k}`), r = registry.racks[f.to], row = plan?.[r?.row ?? 0];
        return to && r && (from || !f.dev) ? [{ feeder: f, k, to: [to.x, to.z], from: from && [from.x, from.z], dir: row?.turn ? 1 : -1 }] : [];
      }));
      const under = powerRuns(room, feeds, z0, between), sheath: THREE.BufferGeometry[] = [], rings: Record<'A' | 'B', THREE.BufferGeometry[]> = { A: [], B: [] }, dcSheath: [THREE.BufferGeometry[], THREE.BufferGeometry[]] = [[], []], dcMarks: [THREE.BufferGeometry[], THREE.BufferGeometry[]] = [[], []], brush: THREE.BufferGeometry[] = [];
      for (const run of under.runs) {
        const pts = run.pts.map((p) => new THREE.Vector3(...p)), r = run.cable.odM / 2;
        if (run.shelf) pts.unshift(pts[0]!.clone().add(new THREE.Vector3(0, 0, -run.shelf.rear * run.shelf.reach))); // in at the back of the shelf
        const curve = filletPath(pts, run.cable.bendM) ?? filletPath(pts, run.cable.bendM / 2);
        if (!curve) continue;
        const len = curve.getLength();
        (run.dc ? dcSheath[run.dc.k]! : sheath).push(new THREE.TubeGeometry(curve, Math.min(400, Math.ceil(len / 0.04)), r, 8, false));
        const marks = run.dc ? dcMarks[run.dc.k]! : run.feed ? rings[run.feed] : null;
        if (marks) for (let at = 0.12; at < len; at += 1.5) { // the feed's or the polarity's colour, repeated along the way
          const u = Math.min(1, at / len), ring = new THREE.CylinderGeometry(r * 1.08, r * 1.08, 0.04, 10, 1, true);
          ring.applyQuaternion(new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), curve.getTangentAt(u))).translate(...curve.getPointAt(u).toArray());
          marks.push(ring);
        }
        if (!run.dc) for (const [x, z] of run.holes) brush.push(boxGeo(r * 2 + 0.05, 0.004, r * 2 + 0.05, x, 0.001, z));
      }
      const lay = (name: string, m: THREE.Material, geos: THREE.BufferGeometry[]) => {
        if (!geos.length) return;
        const mesh = new THREE.Mesh(track(mergeGeometries(geos, false)!), m);
        geos.forEach((g) => g.dispose());
        mesh.name = name;
        mesh.raycast = () => {};
        hall.add(mesh);
      };
      lay('floor-power-cables', track(mat('power-sheath', 0x17181a, { roughness: 0.8, metalness: 0 })), sheath);
      lay('floor-dc-neg', mats.media.pwrDCfeed!.jk, dcSheath[0]);
      lay('floor-dc-rtn', mats.media.pwrDCfeedrtn!.jk, dcSheath[1]);
      lay('floor-dc-marks-neg', mats.media.pwrDC!.jk, dcMarks[0]);
      lay('floor-dc-marks-rtn', mats.media.pwrDCrtn!.jk, dcMarks[1]);
      lay('floor-power-rings-a', mats.media.pwrA!.bt, rings.A);
      lay('floor-power-rings-b', mats.media.pwrB!.bt, rings.B);
      lay('floor-power-brush', track(mat('floor-brush', 0x0d0e10, { roughness: 1, metalness: 0 })), brush);
      const short = (n: string) => n.replace('Transfer switch', 'ATS').replace('Building mains', 'Mains').replace('Generator', 'Genset');
      const leads = under.runs.filter((r) => r.feed);
      const named = [...under.runs.filter((r) => r.dc?.k === 0).map((r) => { const f = r.dc!.feeder, m = runLength(r) + 5; return { r, text: `${f.dev ? 'Rectifier' : 'DC panel'}-${f.label} ${f.side} ${f.cable.size.replace('1x', '')} mm² ${Math.ceil(m)} m ${dcDrop(f.cable, m).toFixed(1)} V` }; }),
        ...under.runs.filter((r) => !r.feed && !r.dc).map((r) => ({ r, text: `${r.rack ? 'Rectifier' : short(r.from)}-${short(r.to)} ${r.cable.size} ${Math.ceil(runLength(r))}m` })),
        ...[...new Set(leads.map((r) => r.to))].map((to) => { const own = leads.filter((r) => r.to === to); return { r: own[own.length >> 1]!, text: `${own.length} PDU-${short(to)} ${own[0]!.cable.size}` }; })];
      for (const { r, text } of named) {
        // over the longest stretch of the run
        const span = (j: number) => r.pts[j]!.reduce((m, v, q) => m + Math.abs(v - r.pts[j - 1]![q]!), 0);
        const k = r.pts.slice(1).reduce((best, _, j) => (span(j + 1) > span(best) ? j + 1 : best), 1), a = r.pts[k - 1]!, b = r.pts[k]!;
        const tag = makeLabel(text, new THREE.Vector3((a[0] + b[0]) / 2, PLENUM.top, (a[2] + b[2]) / 2));
        tag.name = 'floor-power-label';
        registry.labels.pop(); // it follows the floor, not the cable labels
        hall.add(tag);
      }
      if (under.left.length) {
        const tag = makeLabel(`No room: ${under.left.length} cable${under.left.length > 1 ? 's' : ''}`, new THREE.Vector3(0, 0.3, 0));
        tag.name = 'floor-power-label';
        registry.labels.pop();
        hall.add(tag);
      }
      const finish = track(mat('room-equipment', 0xb4b8bd, { roughness: 0.5, metalness: 0.25, vertexColors: true }));
      for (const item of room.items) {
        const asset = itemModel(item).asset, geo = asset.startsWith('room-') ? getBootGeometry(asset as RoomFamily) : undefined;
        const model = geo ? undefined : getVisualChassis(asset as ChassisFamily)?.clone(true);
        if (!geo && !model) continue; // drawn once its model has loaded
        const unit = geo ? new THREE.Mesh(geo, finish) : new THREE.Group();
        if (model) { // catalog cabinets have their origin in the middle: stand them on the floor
          model.position.y = -new THREE.Box3().setFromObject(model).min.y;
          model.traverse((o) => { o.userData = { ...o.userData, roomItem: item.id }; });
          unit.add(model);
        }
        unit.name = 'room-item-' + item.id;
        unit.userData.roomItem = item.id;
        unit.position.set(item.x, baseY(item), item.z);
        if (item.kind === 'genset') { // its own concrete pad on the ground outside
          const m = itemModel(item), pad = new THREE.Mesh(track(new THREE.BoxGeometry(m.w + 0.5, 0.12, m.d + 0.5)), slabMat);
          pad.name = 'genset-pad';
          pad.userData.padFor = item.id;
          pad.position.set(item.x, OUTSIDE_Y - 0.06, item.z);
          pad.rotation.y = (item.turn * Math.PI) / 180;
          pad.raycast = () => {};
          hall.add(pad);
        }
        unit.rotation.y = (item.turn * Math.PI) / 180;
        hall.add(unit);
      }
      // access points, ONTs and the like, on the ceiling or on a wall
      const bars: THREE.BufferGeometry[] = [], panels: THREE.BufferGeometry[] = [];
      for (const m of room.mounts ?? []) {
        const device = input.mounted?.find((q) => q.id === m.id), model = device?.chassisAsset && getVisualChassis(device.chassisAsset, false)?.clone(true);
        if (!device || !model) continue;
        const pose = mountPose(room, m, mountSize(device)), unit = new THREE.Group();
        model.position.sub(new THREE.Box3().setFromObject(model).getCenter(new THREE.Vector3()));
        unit.add(model);
        unit.name = 'room-mount-' + m.id;
        unit.position.copy(pose.at);
        unit.quaternion.copy(pose.quat);
        unit.traverse((o) => { o.userData = { ...o.userData, roomMount: m.id, dev: m.id }; });
        hall.add(unit);
        // the ceiling round it, seen from below only, and from everywhere the frame of its own panel: T-bars on the 600 mm grid
        if (m.on === 'ceiling') {
          const x0 = Math.max(-room.width_m / 2, m.x - 0.9), x1 = Math.min(room.width_m / 2, m.x + 0.9), zA = Math.max(-room.depth_m / 2, m.z - 0.9), zB = Math.min(room.depth_m / 2, m.z + 0.9);
          panels.push(place(new THREE.PlaneGeometry(x1 - x0, zB - zA), (x0 + x1) / 2, room.height_m + 0.0035, (zA + zB) / 2, Math.PI / 2));
        }
        if (m.on === 'ceiling') for (const e of [-1, 1]) bars.push(boxGeo(0.024, 0.003, 0.624, m.x + e * 0.3, room.height_m + 0.0015, m.z), boxGeo(0.576, 0.003, 0.024, m.x, room.height_m + 0.0015, m.z + e * 0.3));
      }
      if (bars.length) { const grid = mergeParts('ceiling-grid', track(mat('ceiling-grid', 0xd9dbdd, { roughness: 0.7, metalness: 0.1 })), bars); grid.raycast = () => {}; hall.add(grid); }
      if (panels.length) {
        const ceiling = mergeParts('ceiling-panels', track(mat('ceiling-panels', 0xe9e8e3, { roughness: 0.95, metalness: 0 })), panels);
        ceiling.raycast = () => {};
        ceiling.userData.noShadow = true;
        hall.add(ceiling);
        const bounce = new THREE.DirectionalLight(0xf4f2ec, 1.1); // what the floor throws back up
        bounce.name = 'floor-bounce';
        bounce.position.set(0.4, -3, 0.8);
        hall.add(bounce, bounce.target);
      }
    }
  }

  // QA 2026-09-01: room ambient raised a touch so the near-black frame/rails
  // pick up some fill too — the faceplate-vs-rack imbalance wasn't just the
  // faceplate being too hot, the frame was also under-lit relative to it.
  // RC4 uplift: the panel's studio IBL now carries most of the fill, so the flat ambient terms are cut back.
  // A few racks get real contact shadows from the key light; the host redraws that map only when the scene changes, so a still or
  // merely orbiting view pays for no second pass. Large plants keep the flat fill.
  const shadows = input.racks.length <= 3 && !registry.instancer.large;
  // with shadows, the strengths that come closest to the averaged picture (stillRefine.ts), measured over four views
  const amb = new THREE.HemisphereLight(0xdce6ff, 0x1a1a18, shadows ? 2.5 : 0.6);
  amb.name = 'room-ambient';
  root.add(amb);
  // Slice G bug 2: HemisphereLight still scales with a surface normal's
  // vertical component — a side panel or a swung-open door (normal roughly
  // horizontal) sits far enough from every DirectionalLight below that it
  // read as flat black regardless of how much its own material was lifted.
  // A small orientation-independent AmbientLight is the one light every
  // face picks up no matter which way it's turned.
  const flat = new THREE.AmbientLight(0xd8d4cc, shadows ? 0.1 : 0.3);
  flat.name = 'omni-fill';
  root.add(flat);
  // was 2.1 — paired with the chassis lift() above, this alone was enough to
  // clip the faceplate toward white next to the frame's own near-black
  // albedo (which no amount of this light could brighten in kind).
  const fill = new THREE.DirectionalLight(0xfff6ec, shadows ? 0.3 : 1.35);
  fill.name = 'faceplate-fill';
  fill.position.set(-2.2, 2.0, 2.6);
  root.add(fill);
  const face = new THREE.DirectionalLight(0xffffff, 1.05);
  face.name = 'faceplate-key';
  face.position.set(-1.1, 1.3, 2.2);
  if (shadows) {
    const top = trayY + 0.1, halfW = Math.max(rowWidth, opts.room?.width_m ?? 0) / 2 + 0.15;
    face.intensity = 1.85;
    face.position.set(-0.9, top * 0.5 + 2.2, 2.6);
    face.target.position.set(0, top * 0.5, 0);
    root.add(face.target);
    face.castShadow = true;
    face.shadow.mapSize.set(2048, 4096);
    face.shadow.bias = -0.0004;
    face.shadow.normalBias = 0.0008;
    Object.assign(face.shadow.camera, { left: -halfW - 0.3, right: halfW + 0.3, top: top * 0.72 + (opts.room?.depth_m ?? 0) / 4, bottom: -top * 0.72 - (opts.room?.depth_m ?? 0) / 4, near: 0.4, far: 6 + (opts.room?.depth_m ?? 0) });
    if (opts.room) face.position.addScaledVector(face.position.clone().sub(face.target.position).normalize(), opts.room.depth_m / 2);
  }
  root.add(face);
  const rear = new THREE.DirectionalLight(0xe8f0ff, shadows ? 0.3 : 0.7);
  rear.name = 'rear-fill';
  rear.position.set(-0.6, 2.2, -3.4);
  root.add(rear);
  const rim = new THREE.PointLight(0xbfe9ff, 0.9, 4.2, 2);
  rim.name = 'aisle-rim';
  rim.position.set((bays[0] ? chanOf.get(bays[0].key)! : -rowWidth / 2) - 0.9, trayY - 0.7, 1.5);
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
    const m = new THREE.InstancedMesh(track(new THREE.BoxGeometry(1, 1, 1)), track(mat('rack-lod-far', 0x1c1c1a)), input.racks.length);
    m.name = 'rack-lod-far-instanced';
    m.frustumCulled = false;
    m.count = 0;
    root.add(m);
    registry.rackImpostor = m;
  }
  if (shadows) {
    root.traverse((o) => {
      const m = o as THREE.Mesh;
      if (!m.isMesh || Array.isArray(m.material)) return;
      const see = m.material.transparent || m.material.alphaTest > 0 || m.material.alphaToCoverage; // mesh doors and glass let the light through
      m.castShadow = !see && !m.userData.noShadow;
      m.receiveShadow = !see && m.name !== 'room-wall'; // the ceiling lights of a room wash its walls evenly
    });
  }
  if (!lines || !plan) return { root, registry, trayY, rowWidthM: rowWidth, hall };
  const now = new THREE.Matrix4();
  return {
    root, registry, trayY, rowWidthM: rowWidth, hall, rows: lines.size,
    stand: (i) => {
      const next = i === null || !plan[i] ? new THREE.Matrix4() : rowPlace(plan[i]).invert(), moved = next.clone().multiply(now.clone().invert());
      now.copy(next);
      next.decompose(hall.position, hall.quaternion, hall.scale);
      root.updateMatrixWorld(true);
      registry.instancer.refresh();
      return moved;
    },
  };
}

/* ─── Host-facing helpers ────────────────────────────────────────────────── */

/** Makes the raised floor see-through, with the name of every power run below it. */
export function applyUnderfloor(hall: THREE.Object3D, open: boolean) {
  hall.traverse((o) => {
    if (o.name === 'floor-power-label') { o.visible = open; return; }
    const m = (o as THREE.Mesh).material as THREE.MeshStandardMaterial | undefined;
    if (m?.name !== 'floor-tile' && m?.name !== 'floor-perforated') return;
    if (m.transparent !== open) m.needsUpdate = true;
    m.transparent = open; m.opacity = open ? 0.14 : 1; m.depthWrite = !open;
  });
}

/** doors: closed = swung open past the cable plane (default), so no lead ever
 *  crosses the slab; the toggle shuts them flush for the enclosure look. */
/** Angle the plant is looked at from, right of straight ahead. */
export const VIEW_AZ = (7 * Math.PI) / 180;
/** An open leaf stands edge-on to that view, so it hides neither its own units nor those of the rack beside it. `rear`: the leaf's side. */
const openAngle = (rear?: number) => (rear ? rear * (Math.PI / 2 + rear * VIEW_AZ) : VIEW_AZ - Math.PI / 2);

export function applyDoors(registry: Registry, closed: boolean) {
  for (const hinge of registry.doors) {
    const rear = hinge.userData.rear as number | undefined;
    if (hinge.userData.lid) hinge.rotation.x = closed ? 0 : hinge.userData.lid; // front cover of a unit, let down
    else hinge.rotation.y = closed ? 0 : openAngle(rear); // a split pair at the rear, one leaf in front
  }
}

/** The GLB door pivot (`door_front`, `door_rear_l/r`) under a raycast hit, if any. */
export function doorPivotOf(obj: THREE.Object3D): THREE.Object3D | undefined {
  for (let o: THREE.Object3D | null = obj; o; o = o.parent) if (o.userData.doorPivot) return o;
  return undefined;
}

/** Click-to-open: flip one door between shut and its open angle (applyDoors() sets them all again). */
export function toggleDoor(pivot: THREE.Object3D, registry?: Registry) {
  if (pivot.userData.lid) { pivot.rotation.x = pivot.rotation.x ? 0 : pivot.userData.lid; return; }
  const rear = pivot.userData.rear as number | undefined;
  // a cover that is let down stands in the way of the front door
  if (!rear && pivot.rotation.y) for (const lid of registry?.doors ?? []) if (lid.userData.lid) for (let o: THREE.Object3D | null = pivot; o; o = o.parent) if (o === registry!.racks[lid.userData.rack as string]?.group) lid.rotation.x = 0;
  pivot.rotation.y = pivot.rotation.y === 0 ? openAngle(rear) : 0;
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
  // a rack's power cords share one mesh per feed: it stays lit when any of its cords belongs to the selected device
  const lit = new Set(registry.cables.filter((c) => !sel || c.meta.devs?.includes(sel)).map((c) => c.mesh));
  for (const c of registry.cables) {
    const on = lit.has(c.mesh);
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
  const at = (r: RackEntry) => (r.row === undefined ? r.x : r.group.getWorldPosition(new THREE.Vector3()).x);
  const inView = Object.values(registry.racks).filter((r) =>
    !rect || (Math.abs(at(r) - view!.cx!) <= view!.halfW! + r.w / 2 && view!.cy! - view!.halfH! <= r.h));
  const full = new Set(far ? [] : [...inView].sort((a, b) => Math.abs(at(a) - (view?.cx ?? 0)) - Math.abs(at(b) - (view?.cx ?? 0))).slice(0, RACK_FULL_MAX));
  for (const r of Object.values(registry.racks)) r.group.visible = full.has(r);
  let k = 0;
  for (const r of inView) {
    if (full.has(r) || !imp || k >= imp.instanceMatrix.count) continue;
    m4.compose(new THREE.Vector3(r.x, r.h / 2, -r.d / 2 + 0.01), new THREE.Quaternion(), new THREE.Vector3(r.w, r.h, 0.02));
    if (r.row !== undefined) m4.premultiply(r.group.parent!.matrixWorld); // the slabs themselves stand in the world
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
/** Length to buy for a run estimated at `m`; pass the media to stay within what that cable is sold in. */
export function stockLength(m: number, media?: string) {
  return (media ? stockFor(media, m * 1.12) : STOCK_M.find((s) => s >= m * 1.12)) ?? Math.ceil(m / 5) * 5;
}

/** World-space position of an already-built device's port. For callers
 *  outside buildScene's own closure (NG-PH3D P2: estimating a new patch's
 *  length before it's saved) — same transform buildScene uses internally
 *  for cable routing, just addressed by the public Registry it returns. */
export function devicePortWorld(registry: Registry, devId: string, index: number): THREE.Vector3 | null {
  const d = registry.devices[devId];
  if (!d) return null;
  const local = d.portRefs[index] ?? d.portRefs[0] ?? new THREE.Vector3(0, 0, d.faceZ + 0.001);
  return d.group.localToWorld(local.clone());
}

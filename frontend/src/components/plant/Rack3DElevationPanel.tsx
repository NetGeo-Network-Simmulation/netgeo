/**
 * Rack3DElevationPanel — the physical-plant view (Desain Rackmount 2.5). The
 * only physical-plant renderer now (the old 2D elevation panel is deleted;
 * this owns rack/site creation too, moved over from that panel).
 *
 * Owns one WebGL renderer and one orthographic camera. The POV stays
 * orthographic at az 7° / elev 4°; users can zoom toward the cursor and pan
 * around the rack without changing that fixed elevation. The scene
 * graph itself lives in lib/three/rack3d; the translation from the
 * project's real topology into that scene graph's input lives in
 * lib/three/plantAdapter (NG-PH3D P1).
 *
 * ponytail: plain three.js, no react-three-fiber. The scene is imperative and
 * rebuilt wholesale on a rack/link change; wrapping it in a reconciler would
 * add a dependency and buy nothing — React owns the chrome, three owns the
 * canvas.
 *
 * rack3d.ts lays out however many real bays it's given, left to right
 * (NG-PH3D P41 — was a fixed A/B pair, see report). Which bays those are is
 * driven entirely by the site selector below: this panel shows *every* rack
 * belonging to the selected site, nothing else — zero racks in that site
 * draws zero enclosures (WorkspaceEmptyState instead), and switching site
 * swaps the whole row for that site's racks. No manual per-rack picking.
 */
import { HotSwapAnimator, diffMounts } from '@/lib/three/hotSwapAnim';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, BookOpen, Boxes, Building2, Cable, DoorClosed, Eye, House, Link2, Loader2, MousePointer2, Move, Plus, RotateCcw, Server, SlidersHorizontal, Tag, Trash2, Undo2, X, Zap } from 'lucide-react';
import * as THREE from 'three';
import type { Cable as CableModel, CableUpdate, Interface, NodeKind, NodeModel, Rack, Site, Topology } from '@/api/types';
import { autoRackApi, deviceTypesApi, linksApi, modulesApi, nodesApi, physicalApi, powerFeedsApi, projectsApi, type ApiError, type AutoRackPreview, type DeviceType, type SiteCooling } from '@/api/client';
import { useUiStore } from '@/store/uiStore';
import { useTopologyStore } from '@/store/topologyStore';
import { WorkspaceEmptyState } from '@/components/shell/WorkspaceEmptyState';
import { FlyoutItem, PlantToolbar, RackBackIcon, RackFrontIcon } from './PlantToolbar';
import { devicePlacement } from '@/components/library/DeviceLibraryBrowser';
import { RoomPanel } from './RoomPanel';
import { STOCK_BY_MEDIA, lengthFor } from '@/lib/three/cableTidy';
import type { ChassisFamily } from '@/lib/three/bootAssets';
import { antennaHeightM } from '@/lib/antenna';
import { draggedTo, itemModel, itemProblem, mountProblem, onSurface, rowName, rowsOf, wideEnough, type RoomItem, type RoomMount, type RowSize, type SiteRoom } from '@/lib/three/roomPlan';
import { itemPose, mountView, roomScreens, roomShapeKey, type RoomScreens } from '@/lib/three/roomLive';
import { StillRefiner } from '@/lib/three/stillRefine';
import { studioEnvironment } from '@/lib/three/surfaceDetail';
import { cn } from '@/lib/cn';
import { autoName } from '@/lib/mapDeploy';
import { overLengthCables, unplacedNodes, wattsToBtu } from '@/lib/plant';
import { applyRePort, planRePort, rePortErrorMessage, useRePortUndo, type AppliedRePort } from '@/lib/cableSync';
import { portCompatibility } from '@/lib/cablePorts';
import { layoutRackInstalledNode } from '@/lib/rackTopologySync';
import { confirmAutoRack as confirmAutoRackPlan } from '@/lib/autoRack';
import { DEFAULT_OUTLET_STANDARD, OUTLET_STANDARDS, type OutletStandard } from '@/lib/three/rackHardware';
import { instancedDev } from '@/lib/three/deviceInstancing';
import { startPanelFeed } from '@/lib/three/panelFeed';
import { createPanelSource, type PanelButton } from '@/api/panelState';
import { ConfirmDialog } from '@/components/shell/ConfirmDialog';
import { loadAssetFamilies, loadBrandAssets } from '@/lib/three/bootAssets';
import { loadRackAssets } from '@/lib/three/rackAssets';
import { emptyModuleFor, loadModuleAssets } from '@/lib/three/moduleAssets';
import { createRackRenderScheduler, rackPixelRatio } from '@/lib/three/rackRenderScheduler';
import { clampPose, panCameraByPixels, zoomCameraAtCursor, type RackCameraPose } from '@/lib/three/rackCamera';
import { beginInteraction, endInteraction } from '@/hooks/useInteractionQuality';
import '@/lib/three/fastPick';
import { plantToolbarLayout } from '@/lib/dockLayout';
import { mountElevationM, structureSpecFor } from '@/lib/three/outdoorPlacement';
import { RackDevicePicker } from './RackDevicePicker';
import { UnrackedDevicesPanel } from './UnrackedDevicesPanel';
import { HARDWARE_PANEL_WIDTH, ModuleHardwarePanel, slotLabel, type HardwareTarget } from './ModuleHardwarePanel';
import { BayMarkers, bayAt, baysOf, type Bay } from '@/lib/three/bayMarkers';
import { AutoRackPreviewDialog } from './AutoRackPreviewDialog';
import { nodeTypeLabel } from '@/components/icons/NetworkDeviceIcon';
import { fidelityBadge, plantZoomFactor } from './plantControls';
import { cableText } from './plantLabels';
import { Select } from '@/components/ui/Select';
import { CollapseToggle, DockToggle, FloatingWindow, useDock } from '@/components/ui/FloatingWindow';
import {
  adaptTopology,
  cableLengthUpdatesForNode,
  sameEnds,
  cableMediaForVisual,
  canPlaceDevice,
  canRackMount,
  DEFAULT_ENCLOSURE,
  dropDecision,
  effectiveRackPowerDomain,
  ENCLOSURE_GROUPS,
  enclosureName,
  enclosureSize,
  frameCenterY,
  frustumSpan,
  placementVerdict,
  RACK_RAIL_BASE_Y,
  racksForSite,
  resolveDropTarget,
  deviceLabel,
} from '@/lib/three/plantAdapter';
import {
  beginConnectorDrag,
  cancelConnectorDrag,
  connectorTargetVerdict,
  finishConnectorDrag,
  missingConnectorVerdict,
  moveConnectorDrag,
  updateConnectorTarget,
  type CableEndSource,
  type ConnectorDragState,
  type ConnectorTarget,
} from '@/lib/three/rackCableDrag';
import {
  applyDoors,
  applyLabels,
  applyUnderfloor,
  applyLod,
  lodViewFor,
  applySelection,
  assetFamiliesForScene,
  doorPivotOf,
  VIEW_AZ,
  toggleDoor,
  applyBreakers,
  type BreakerHandle,
  buildScene,
  devicePortWorld,
  disposeScene,
  type DeviceDef,
  mediaFor,
  stockLength,
  tick,
  MEDIA,
  U,
  type BuiltScene,
  type CableEntry,
  type LinkDef,
  type RackBay,
  type CableMeta,
  hasOwnPlant,
  REAR_DC,
} from '@/lib/three/rack3d';

/** Feature-detect before ever touching THREE.WebGLRenderer — a browser with
 *  WebGL disabled (flag, policy, headless-no-GPU) throws from the renderer
 *  constructor itself, which would otherwise leave a blank canvas div and no
 *  clue why (NG-PH3D P4). */
function webglAvailable(): boolean {
  try {
    const canvas = document.createElement('canvas');
    return !!(canvas.getContext('webgl2') || canvas.getContext('webgl'));
  } catch {
    return false;
  }
}

// Fixed POV (permintaan Surya): azimuth 7°, elevation 4°. Zoom and pan change
// the look-at point and orthographic span, not the viewing angle. `dist` is the camera's fixed physical
// distance from the rack; `span` (the frustum half-height input to
// spanFor()) is what "scale" means here. 1.05 (was 1.4): frustumSpan()
// already returns the exact-fit half-height for the rack itself (2026-09-04
// QA — Surya: rack rendered far too small, ~350px in a 1920px window,
// window resize barely changed it); 1.4 was 40% headroom on top of an
// already-safe fit. 1.05 keeps a small buffer, not zero — bumped up if a
// future enclosure profile turns out to need more.
/** Tooltip text for the GLB `btn_<action>` hit boxes. */
const BUTTON_LABEL: Record<string, string> = { power: 'Power button', reset: 'Reset button', uid: 'UID button', mode: 'Mode button: port lights', up: 'Previous page of the display', down: 'Next page of the display', ok: 'Enter key', esc: 'Back to the first page', pnp: 'PNP button: not simulated', unknown: 'Button: function not confirmed' };
/** With the room open the view is the usual isometric one of a floor plan. */
const ROOM_POV = { az: (38 * Math.PI) / 180, elev: (30 * Math.PI) / 180 };
/** Arrow and page keys move the view by this share of the picture. */
const PAN_KEYS: Record<string, [number, number]> = { ArrowLeft: [0.12, 0], ArrowRight: [-0.12, 0], ArrowUp: [0, 0.12], ArrowDown: [0, -0.12], PageUp: [0, 0.8], PageDown: [0, -0.8] };
const POV = { az: VIEW_AZ, elev: (4 * Math.PI) / 180, span: 1.05, dist: 14 };
const EMPTY_BAYS: RackBay[] = [];
const EMPTY_LINKS: LinkDef[] = [];

/** Selectable rack heights (10U–48U) — moved here from the deleted 2D panel,
 *  the only place rack creation lives now. */
const RACK_SIZES = [10, 12, 18, 24, 36, 42, 44, 45, 48];

type Mode = 'cable' | 'adddev' | null;
type Face = 'front' | 'back';
type CameraPose = RackCameraPose;
type HoverTip = { x: number; y: number; text: string; tone?: 'neutral' | 'ok' | 'danger' };

/** Null means "follow the viewed site"; an empty string is an intentional
 *  choice of the no-site bucket. Keeping those states distinct prevents a
 *  new rack from silently switching a populated Site A scene to no-site. */
export function rackSiteForView(viewSiteId: string, explicitSite: string | null): string {
  return explicitSite ?? viewSiteId;
}

/** DeviceType.icon -> NodeKind (Q1: the Add Device picker, below). Icon is
 *  supposed to double as the kind string (device_types.py `icon=kind`), but
 *  one builtin entry drifted — `builtin-fw`'s icon is "fw", NodeKind only
 *  has "firewall" — and a few catalog icons (tower/onu) never had a matching
 *  NodeKind at all. Rather than guess, only device types whose icon resolves
 *  through this table are offered here — every create this picker sends is
 *  guaranteed a real, valid `kind`.
 *  ponytail: fixing "fw" at the data source is a backend edit, out of scope
 *  for this UI slice — this table is the smallest correct workaround. */
const KIND_BY_ICON: Record<string, NodeKind> = {
  router: 'router', switch: 'switch', host: 'host', ap: 'ap', cpe: 'cpe',
  olt: 'olt', firewall: 'firewall', fw: 'firewall', server: 'server', cloud: 'cloud',
  // NodeKind has no passive values. Catalog identity/device_class drive rack
  // rendering; `switch` is only the persisted topology container.
  patch: 'switch', odf: 'switch', duct: 'switch', pdu: 'switch',
  'rectifier-plant': 'switch', rectifier: 'switch', inverter: 'switch',
};

export function Rack3DElevationPanel() {
  const projectId = useUiStore((s) => s.projectId);
  const anim = useUiStore((s) => s.plantAnimate);
  const setPlantAnimate = useUiStore((s) => s.setPlantAnimate);
  const queryClient = useQueryClient();
  const hostRef = useRef<HTMLDivElement>(null);
  const builtRef = useRef<BuiltScene | null>(null);
  /** Scenes that have been replaced and are let go once the new one has been drawn. */
  const outgoingRef = useRef<BuiltScene[]>([]);
  const swapRef = useRef<HotSwapAnimator | null>(null);
  const prevDevicesRef = useRef<DeviceDef[] | undefined>(undefined);
  const camRef = useRef<THREE.OrthographicCamera | null>(null);
  const rendererRef = useRef<THREE.WebGLRenderer | null>(null);
  const cameraPoseRef = useRef<CameraPose | null>(null);
  const cameraTweenRef = useRef(0);
  const requestRenderRef = useRef<() => void>(() => {});
  const prepareRef = useRef<() => void>(() => {});
  const requestRender = useCallback(() => requestRenderRef.current(), []);
  /** Pointer highlights, a loose cable end and the ghost of a dragged unit: drawn over the picture, so they never disturb it. */
  const overlayRef = useRef(new THREE.Scene());
  const lightRenderRef = useRef<(kind: 'overlay' | 'hold' | 'view') => void>(() => {});
  const requestOverlay = useCallback(() => lightRenderRef.current('overlay'), []);
  /** For what changes without the view moving (lamps, screens, a selection): the picture stays and the change fades in. */
  const requestHold = useCallback(() => lightRenderRef.current('hold'), []);
  /** The camera has moved and nothing else has: the finished picture moves along. */
  const requestView = useCallback(() => lightRenderRef.current('view'), []);
  // mutable view state the render loop reads every frame — deliberately not
  // React state: a 60 fps camera must not re-render the component tree.
  const view = useRef({ bay: null as CameraPose | null, elev: POV.elev, room: null as SiteRoom | null, item: null as RoomItem | RoomMount | null, az: POV.az, anim: false, doors: false, labels: false, sel: null as string | null, zoomed: false, focusRack: '', focusY: null as number | null, row: '' });
  // Real per-bay rack height in metres, keyed by rack id, from the backend's
  // `ru_height` — NOT the enclosure mesh's height (RACK_SPECS is a fixed
  // 42U shell regardless of the real rack). Camera framing (spanFor/
  // placeCamera) reads this so devices near the bottom of a real short rack
  // aren't centred as if the rack were always 42U tall. Kept in a ref
  // (mirrors the render-loop-facing refs below) so spanFor/placeCamera stay
  // referentially stable across however many bays are shown (NG-PH3D P41).
  const rackHeightRef = useRef<Record<string, number>>({});
  // Computed once — WebGL support doesn't change mid-session. Also re-checked
  // defensively at renderer construction (below) in case detection passes
  // but the real context still fails to init.
  // Lazy initializer (`() => ...`, not a bare call): a bare `!webglAvailable()`
  // argument is re-evaluated by React on every render even though useState
  // only consumes it once, and webglAvailable() itself creates a throwaway
  // WebGL context that's never disposed — every keystroke/dropdown/rack-add
  // re-render leaked one more context until Chromium's per-page context cap
  // evicted the real renderer's own context, killing the scene to a silent
  // black canvas with no error (QA 2026-08-31's "blank frame", root-caused
  // and closed here — the POV lock alone did not fix it, this did).
  const [webglError, setWebglError] = useState(() => !webglAvailable());
  const [viewportWidth, setViewportWidth] = useState(() => window.innerWidth);
  const toolbarLayout = plantToolbarLayout(viewportWidth);
  useEffect(() => {
    const onResize = () => setViewportWidth(window.innerWidth);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);
  // Asset families load lazily for the current scene; toggling this state
  // rebuilds once the requested connector/cage/chassis packages are cached.
  const [assetsLoaded, setAssetsLoaded] = useState(false);

  // Same query keys the old 2D panel used, kept on purpose: when this
  // panel mutates and invalidates ['topology', projectId] /
  // ['plant', projectId], this panel's cache entries are the same entries,
  // so it refetches too without any cross-panel event wiring.
  const topoQ = useQuery({
    queryKey: ['topology', projectId],
    queryFn: () => projectsApi.topology(projectId!),
    enabled: !!projectId,
  });
  // NG-PH3D P3: over-length cable warnings, same query the 2D panel already
  // fetches (same key ⇒ same cache entry ⇒ both panels agree on the verdict).
  const plantQ = useQuery({
    queryKey: ['plant', projectId],
    queryFn: () => physicalApi.plant(projectId!),
    enabled: !!projectId,
  });
  // Static catalog, one fetch, used for per-device wattage lookup (NG-PH3D P3).
  const deviceTypesQ = useQuery({
    queryKey: ['device-types'],
    queryFn: () => deviceTypesApi.list(),
    staleTime: Infinity,
  });
  // N4: id -> catalog entry, for resolving each node's device_type_id to real
  // pack port data (rack faceplate rendering, not a second /device-types fetch).
  const deviceTypesById = useMemo(
    () => new Map((deviceTypesQ.data ?? []).map((dt) => [dt.id, dt])),
    [deviceTypesQ.data],
  );
  const modulesQ = useQuery({
    queryKey: ['module-types'],
    queryFn: () => modulesApi.list(),
    staleTime: Infinity,
  });
  const modulesById = useMemo(
    () => new Map((modulesQ.data ?? []).map((module) => [module.part, module])),
    [modulesQ.data],
  );
  const powerFeedsQ = useQuery({
    queryKey: ['power-feeds', projectId],
    queryFn: () => powerFeedsApi.list(projectId!),
    enabled: !!projectId,
  });
  // Q1: catalog entries the Add Device picker may offer — real rack-mount
  // candidates only (same canRackMount gate the drag-in-from-tray flow
  // already enforces) with a resolvable NodeKind (KIND_BY_ICON above),
  // alphabetical so search has a stable order to filter.
  const pickableTypes = useMemo(
    () =>
      (deviceTypesQ.data ?? [])
        .filter((dt) => dt.icon != null && KIND_BY_ICON[dt.icon] && canRackMount(dt.physical?.form_factor))
        .sort((a, b) => a.name.localeCompare(b.name)),
    [deviceTypesQ.data],
  );

  const racks = topoQ.data?.racks ?? [];
  const sites = topoQ.data?.sites ?? [];

  // Which site's racks fill the scene — every rack belonging to it, in
  // topology order, no manual per-rack picking (permintaan Surya: the
  // display is exactly "the racks that exist in this site", nothing more).
  // '' is the "(no site)" bucket, matching the create-rack dropdown below.
  const [viewSiteId, setViewSiteId] = useState('');
  useEffect(() => {
    setViewSiteId((cur) => (sites.some((s) => s.id === cur) ? cur : (sites[0]?.id ?? '')));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, sites.map((s) => s.id).join(',')]);

  const viewRackIds = useMemo(
    () => racksForSite(racks, viewSiteId || null),
    [racks, viewSiteId],
  );
  const viewRacks = useMemo(
    () => viewRackIds.map((id) => racks.find((r) => r.id === id)).filter((r): r is Rack => !!r),
    [viewRackIds, racks],
  );
  // Rack-name disambiguation for the move-device dropdown below (QA 2026-08-31
  // defect: two racks named e.g. "QA-Rack-1" were indistinguishable in that
  // list). Only racks whose name collides with another rack's get the
  // site-name suffix — an unambiguous name stays plain.
  const siteNameById = useMemo(() => new Map(sites.map((s) => [s.id, s.name])), [sites]);
  // Outdoor placement, Slice 6: the viewed site's own tower/mast (or
  // nothing — no structure_type recorded, or a disguised rooftop install)
  // plus its unracked nodes as simple markers. Both null/[] when the site
  // has none, so buildScene's options stay a plain no-op for every site
  // that predates this field.
  const structureSpec = useMemo(() => {
    const site = sites.find((s) => s.id === viewSiteId);
    return site ? structureSpecFor(site) : null;
  }, [sites, viewSiteId]);
  const roomSite = sites.find((s) => s.id === viewSiteId) ?? null;
  const siteRoom = (!structureSpec && roomSite?.room) || null;
  const roomKey = siteRoom ? `${siteRoom.width_m}:${siteRoom.depth_m}:${siteRoom.height_m}` : '';
  const [roomOpen, setRoomOpen] = useState(false);
  const [roomFocus, setRoomFocus] = useState<string | null>(null); // the cabinet whose controls are open, and in front of the camera
  // the scene is rebuilt for a new shape only; switches and setpoints go straight to the displays
  const roomShape = useMemo(() => siteRoom, [roomShapeKey(siteRoom)]); // eslint-disable-line react-hooks/exhaustive-deps
  const screensRef = useRef<RoomScreens | null>(null);
  const outdoorNodeMarkers = useMemo(
    () =>
      (plantQ.data?.unracked_nodes[viewSiteId] ?? []).map((n) => ({
        id: n.id,
        name: n.name,
        y: mountElevationM(antennaHeightM({ mount: n.mount, radio: topoQ.data?.nodes.find((q) => q.id === n.id)?.radio })),
      })),
    [plantQ.data, topoQ.data, viewSiteId],
  );
  const rackLabel = useCallback((r: Rack) => {
    const dupe = racks.filter((x) => x.name === r.name).length > 1;
    if (!dupe) return r.name;
    const siteName = r.site_id ? siteNameById.get(r.site_id) : undefined;
    return `${r.name}, ${siteName ?? r.id.slice(0, 6)}`;
  }, [racks, siteNameById]);
  // A topology change that does not touch what the racks show (a node dragged on the canvas, an edited config) keeps the
  // previous object, so the scene is not torn down and rebuilt for it.
  const shownRef = useRef<{ key: string; value: ReturnType<typeof adaptTopology> }>({ key: '', value: null });
  const adapted = useMemo(() => {
    const value = topoQ.data ? adaptTopology(topoQ.data, viewRackIds, deviceTypesById, modulesById, powerFeedsQ.data ?? []) : null;
    const key = JSON.stringify(value, (_, v: unknown) => (v instanceof Map ? [...v] : v));
    if (key !== shownRef.current.key) shownRef.current = { key, value };
    return shownRef.current.value;
  }, [topoQ.data, viewRackIds, deviceTypesById, modulesById, powerFeedsQ.data]);
  const loadedAssets = useRef(new Set<string>());
  const [loadingModels, setLoadingModels] = useState(false);
  /** Models are on their way: the scene is built once, when they are here, not first with stand-ins. */
  const awaitingModels = useRef(false);
  useEffect(() => {
    if (!adapted) return;
    const families = [...(roomShape?.items ?? []).flatMap((i) => { const a = itemModel(i).asset; return a.startsWith('chassis-') ? [a as ChassisFamily] : []; }), ...(adapted.mounted ?? []).flatMap((m) => m.chassisAsset ?? []), ...adapted.racks.flatMap((rack) =>
      rack.devices.flatMap((device) => device.chassisAsset ? [device.chassisAsset] : [])),
      ...(adapted.racks.some((rack) => (rack.powerDomain ?? 'ac') !== 'ac' && !hasOwnPlant(rack.devices)) ? [REAR_DC] : [])];
    const rackmountAccessories = new Set(adapted.racks.flatMap((rack) =>
      rack.devices.flatMap((device) => device.rackMounted && device.chassisAsset === 'chassis-mikrotik-rb5009-k79'
        ? [device.chassisAsset] : [])));
    const moduleParts = adapted.racks.flatMap((rack) =>
      rack.devices.flatMap((device) => device.moduleMounts?.flatMap((mount) => {
        const filler = emptyModuleFor(device.chassisAsset, mount.slotId); // shown when the board's own GLB is not installed
        return filler ? [mount.part, filler] : [mount.part];
      }) ?? []));
    const roomScene = { ...adapted, room: roomShape };
    const wanted = [...assetFamiliesForScene(roomScene), ...families, ...[...rackmountAccessories].map((f) => 'ears:' + f), ...moduleParts,
      ...adapted.racks.map((rack) => rack.enclosure)];
    awaitingModels.current = !wanted.every((name) => loadedAssets.current.has(name));
    if (awaitingModels.current) setLoadingModels(true); // until the picture with them is drawn
    else return; // nothing new to fetch: the first build is already complete
    let live = true;
    const arrived = () => {
      if (!live) return;
      awaitingModels.current = false;
      setAssetsLoaded((loaded) => !loaded);
    };
    Promise.all([
      loadAssetFamilies(assetFamiliesForScene(roomScene)),
      loadBrandAssets(families, undefined, rackmountAccessories),
      loadModuleAssets(moduleParts),
      loadRackAssets(adapted.racks.map((rack) => rack.enclosure)),
    ])
      .then(() => { if (live) wanted.forEach((name) => loadedAssets.current.add(name)); })
      .catch(() => {})
      .finally(arrived);
    return () => { live = false; };
  }, [adapted, roomShape]);

  // Cable Mode / Add-device / move all write straight to the backend (P2) —
  // the scene shows exactly `adapted`, nothing session-only layered on top.
  const bays = adapted?.racks ?? EMPTY_BAYS;
  /** Rows with racks in them, and their place in the list of rows. */
  const rowIds = useMemo(() => {
    const rows = rowsOf(roomShape), used = new Set(bays.map((b) => Math.max(0, rows.findIndex((r) => r.id === b.row))));
    return rows.flatMap((r, i) => (used.has(i) ? [{ id: r.id, i }] : []));
  }, [roomShape, bays]);
  const links = adapted?.links ?? EMPTY_LINKS;

  // NG-PH3D P3: shared helpers with the old 2D panel's rollups (deleted;
  // these numbers used to need to agree between the two views).
  const unplaced = useMemo(() => unplacedNodes(topoQ.data?.nodes ?? []).filter((n) => !topoQ.data?.sites?.some((s) => s.room?.mounts?.some((m) => m.id === n.id)) && n.kind !== 'cloud' && !(n.kind === 'ap' && n.lat != null) && !(n.rack_id && deviceTypesById?.get(n.device_type_id ?? '')?.physical?.ru === 0)), [topoQ.data, deviceTypesById]); // a cloud is a line through the wall, an antenna on the map stands outside: neither is a box to place. A zero-U PDU takes no units: in its rack it is placed
  const overLength = useMemo(
    () => overLengthCables(topoQ.data?.cables ?? [], plantQ.data?.links),
    [topoQ.data, plantQ.data],
  );
  // Power/heat for exactly the devices in the bays actually on screen — the
  // 2D panel rolls this up per site; comparing the same racks' watts in both
  // views is the apples-to-apples check (see QA doc).
  // Same figure as the hardware panel's "Maximum" (backend rack power), so a pulled PSU shows here too.
  const rackPowerQs = useQueries({
    queries: viewRackIds.map((id) => ({ queryKey: ['rack-power', id], queryFn: () => modulesApi.rackPower(id) })),
  });
  const sharedPower = rackPowerQs.flatMap((q, i) => (q.data?.warnings ?? []).filter((w) => w.code === 'power_shares_rack').map((w) => ({ rackId: viewRackIds[i]!, message: w.message ?? '' })));
  /** null until the backend has answered for every rack on screen. */
  const shownWatts = rackPowerQs.length > 0 && rackPowerQs.every((q) => q.data)
    ? Math.round(rackPowerQs.reduce((sum, q) => sum + (q.data?.totals.max_w ?? 0), 0)) : null;
  const atLeast = rackPowerQs.some((q) => q.data?.lower_bound?.max_w);
  const unweighed = rackPowerQs.reduce((sum, q) => sum + (q.data?.mass_unpublished ?? 0), 0);
  const cooling = useMemo(() => {
    const need = rackPowerQs.flatMap((q) => q.data?.cooling?.max ?? []), hold = need.flatMap((n) => (n.hold_min ? [n.hold_min] : []));
    if (!hold.length) return null;
    const a = rackPowerQs.find((q) => q.data?.cooling)!.data!.cooling!.assumptions;
    const worst = hold.reduce((m, h) => (h[1] < m[1] ? h : m));
    return {
      text: `${Math.round(need.reduce((s, n) => s + n.airflow_m3h, 0))} m³/h air, ${need.reduce((s, n) => s + n.tiles, 0)} perforated tiles`,
      hint: `At full load. Without cooling the busiest rack's air reaches ${a.limit_c} °C in about ${[...new Set(worst)].join(' to ')} min. Assumes ${a.supply_c} °C supply, ${a.delta_t_k} K rise, ${a.underfloor_pa} Pa under the floor, tiles ${Math.round((a.tile_open_ratio ?? 0) * 100)} % open, ${a.room_m3_per_rack} m³ of room per rack.${unweighed ? ` The steel of ${unweighed} devices is left out: their weight is not published.` : ''}`,
    };
  }, [rackPowerQs]);

  // Create-rack controls — moved here from the deleted 2D elevation panel,
  // the only place a rack could be created before this (see slice notes).
  const [newRackName, setNewRackName] = useState('');
  const [newRackSiteOverride, setNewRackSiteOverride] = useState<string | null>(null);
  const newRackSite = rackSiteForView(viewSiteId, newRackSiteOverride);
  const [newRackU, setNewRackU] = useState(42);
  const [newRackKind, setNewRackKind] = useState(DEFAULT_ENCLOSURE);
  const newRackNameRef = useRef<HTMLInputElement>(null);
  useEffect(() => setNewRackSiteOverride(null), [projectId]);

  const [face, setFace] = useState<Face>('front');
  const [rowId, setRowId] = useState(''); // the row in front of the viewer, when the room has several
  const [mode, setMode] = useState<Mode>(null);
  const [doors, setDoors] = useState(false);
  const [labels, setLabels] = useState(false);
  const [underfloor, setUnderfloor] = useState(false);
  const [selCable, setSelCable] = useState<string | null>(null);
  const [enclosuresOpen, setEnclosuresOpen] = useState(false);
  const [hardwareOpen, setHardwareOpen] = useState(false);
  /** The module bay or cage chosen in the hardware panel or by a click on it: outlined, and in front of the camera. */
  const [bay, setBay] = useState<HardwareTarget | null>(null);
  const hardwareRef = useRef<{ open: boolean; bays: Bay[]; chosen: string | null; side: 1 | -1 }>({ open: false, bays: [], chosen: null, side: 1 });
  const markersRef = useRef(new BayMarkers());
  const bayTagRef = useRef<HTMLDivElement>(null);
  const [sel, setSel] = useState<string | null>(null);
  const selNode = useMemo(
    () => (sel ? (topoQ.data?.nodes ?? []).find((n) => n.id === sel) ?? null : null),
    [sel, topoQ.data],
  );
  const [keyboardRackId, setKeyboardRackId] = useState('');
  const [keyboardRu, setKeyboardRu] = useState('');
  const selFidelity = fidelityBadge(
    selNode?.device_type_id ? deviceTypesById.get(selNode.device_type_id)?.fidelity : undefined,
  );
  useEffect(() => {
    if (!selNode) return;
    setKeyboardRackId(selNode.rack_id ?? viewRacks[0]?.id ?? '');
    setKeyboardRu(selNode.ru_start == null ? '' : String(selNode.ru_start));
  }, [selNode?.id, selNode?.rack_id, selNode?.ru_start, viewRacks]);
  const adaptedRef = useRef(adapted);
  adaptedRef.current = adapted;
  const [pick, setPick] = useState<{ devId: string; portIx: number } | null>(null);
  const [status, setStatus] = useState('Click a device in the scene');
  const [error, setError] = useState<string | null>(null);
  const lastRePort = useRePortUndo((s) => s.last);
  const rememberRePort = useRePortUndo((s) => s.remember);
  const clearRePort = useRePortUndo((s) => s.clear);
  const [autoRackPreview, setAutoRackPreview] = useState<AutoRackPreview | null>(null);
  const [hoverTip, setHoverTip] = useState<HoverTip | null>(null);
  const [dragHint, setDragHint] = useState<HoverTip | null>(null);
  const [pendingPanel, setPendingPanel] = useState<{ dev: string; button: PanelButton } | null>(null);
  const panelSourceRef = useRef<ReturnType<typeof createPanelSource> | null>(null);
  const topoDataRef = useRef(topoQ.data);
  topoDataRef.current = topoQ.data;
  const nodeName = (id: string) => topoDataRef.current?.nodes.find((n) => n.id === id)?.name ?? 'device';
  const postPanelAction = async (dev: string, button: PanelButton) => {
    try {
      const src = panelSourceRef.current;
      await src?.action(dev, button);
      // lights and display answer the press at once
      const snap = await src?.snapshot([dev]);
      if (snap) { builtRef.current?.registry.instancer.applyStates(snap.nodes); requestHold(); }
      setStatus(`${nodeName(dev)}: ${BUTTON_LABEL[button]}`);
    } catch {
      setError(`${nodeName(dev)} did not take the press: ${BUTTON_LABEL[button]}.`);
    }
  };  /** Power/reset interrupt a live device, so they ask first; UID/mode are harmless and go straight through. */
  const requestPanelAction = useCallback((dev: string, button: PanelButton) => {
    if (['unknown', 'pnp'].includes(button)) { setStatus(BUTTON_LABEL[button]!); return; }
    if (button === 'power' || button === 'reset') { setPendingPanel({ dev, button }); return; }
    void postPanelAction(dev, button);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const [pendingBreaker, setPendingBreaker] = useState<BreakerHandle | null>(null);
  /** Racks where somebody wants the power equipment to stay beside the network equipment. */
  const [keptTogether, setKeptTogether] = useState<ReadonlySet<string>>(() => { try { return new Set(JSON.parse(localStorage.getItem('netgeo.powerWithNetwork') ?? '[]') as string[]); } catch { return new Set(); } });
  /** What a -48 V breaker feeds, in words. */
  const circuitName = (circuit: string) => {
    const [kind, id = '', slot] = circuit.split(':');
    if (kind === 'load') return `${nodeName(id)}, supply ${slot?.replace(/\D+/, '') || 1}`;
    if (kind === 'node') return nodeName(id);
    if (kind === 'rack') return `${topoDataRef.current?.racks?.find((k) => k.id === id)?.name ?? 'rack'}, side ${slot}`;
    return kind === 'battery' ? 'the batteries' : 'nothing yet, it is a spare';
  };
  const breakerText = (b: BreakerHandle) => `Breaker ${b.no}, ${b.on ? 'on' : 'off'}: feeds ${circuitName(b.circuit)}`;
  /** Every handle as the project has it, `also` = one that was thrown just now. */
  const showBreakers = (also?: { rack: string; circuit: string; on: boolean }) => {
    const built = builtRef.current;
    if (built && applyBreakers(built.registry, (id) => {
      const saved = topoDataRef.current?.racks?.find((k) => k.id === id)?.breakers;
      return also?.rack === id ? { ...saved, [also.circuit]: also.on } : saved;
    })) requestRender();
  };
  const throwBreaker = async (b: BreakerHandle, on: boolean) => {
    const { rack, circuit, no } = b;
    showBreakers({ rack, circuit, on });
    try {
      await physicalApi.throwBreaker(rack, circuit, on);
      setStatus(`Breaker ${no} ${on ? 'on' : 'off'}: feeds ${circuitName(circuit)}`);
      invalidate();
    } catch {
      showBreakers();
      setError(`Breaker ${no} could not be switched ${on ? 'on' : 'off'}`);
    }
  };
  const requestBreaker = useCallback((b: BreakerHandle) => {
    if (b.on && !b.circuit.startsWith('spare:')) setPendingBreaker(b); // it takes something down
    else void throwBreaker(b, !b.on);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const [autoRackBusy, setAutoRackBusy] = useState(false);
  const [autoRackNotice, setAutoRackNotice] = useState<string | null>(null);

  // Same invalidate-both idiom used throughout this panel's mutations —
  // both query keys refresh together so nothing goes stale.
  const invalidate = useCallback(() => {
    queryClient.invalidateQueries({ queryKey: ['topology', projectId] });
    queryClient.invalidateQueries({ queryKey: ['plant', projectId] });
    queryClient.invalidateQueries({ queryKey: ['rack-power'] });
  }, [queryClient, projectId]);

  const createRack = useMutation({
    mutationFn: (v: { name: string; siteId: string | null; ruHeight: number; kind: string }) =>
      physicalApi.createRack({ project_id: projectId!, name: v.name, site_id: v.siteId, ru_height: v.ruHeight, enclosure_profile: v.kind }),
    onSuccess: (_data, v) => {
      setNewRackName('');
      setNewRackSiteOverride(null);
      setError(null);
      // Show whichever site the new rack landed in — permintaan Surya: a
      // rack created for a different site than the one on screen resets the
      // view to that (now one-rack) site instead of leaving the new rack
      // invisible off in another site's row.
      setViewSiteId(v.siteId ?? '');
      if (v.siteId && v.siteId === viewSiteId) fitRoom(rowsOf(siteRoom)[0]!.id);
      invalidate();
    },
    onError: (e) => setError((e as unknown as ApiError).message || 'Failed to create rack.'),
  });

  const separatePower = useMutation({
    mutationFn: (rackId: string) => physicalApi.separatePower(rackId),
    onSuccess: (rack) => { setStatus(`Moved to ${rack.name}. The feeders run below the floor to what they supply`); invalidate(); },
    onError: () => setError('Could not move the power equipment to a rack of its own.'),
  });
  const updateEnclosure = useMutation({
    mutationFn: (v: { rackId: string; profile: string }) =>
      physicalApi.updateRack(v.rackId, { enclosure_profile: v.profile }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['topology', projectId] }),
    onError: () => setError('Could not save the enclosure profile.'),
  });
  const changeRack = useMutation({
    mutationFn: (v: { rackId: string; patch: { name?: string; ru_height?: number } }) => physicalApi.updateRack(v.rackId, v.patch),
    onSuccess: () => { setError(null); invalidate(); },
    onError: (e) => setError((e as unknown as ApiError).message || 'Could not change the rack.'),
  });
  const [rackToRemove, setRackToRemove] = useState<Rack | null>(null);
  const removeRack = useMutation({
    mutationFn: (rack: Rack) => physicalApi.deleteRack(rack.id),
    onSuccess: (out, rack) => { invalidate(); setStatus(out.unracked ? `${rack.name} removed. Its ${out.unracked} device${out.unracked === 1 ? ' waits' : 's wait'} for another rack` : `${rack.name} removed`); },
    onError: () => setError('Could not remove the rack.'),
  });
  const moveRackToRow = useMutation({
    mutationFn: (v: { rackId: string; row: string }) => physicalApi.updateRack(v.rackId, { row_id: v.row }),
    onSuccess: () => invalidate(),
    onError: () => setError('Could not move the rack to that row.'),
  });
  const updatePowerDomain = useMutation({
    mutationFn: (v: { rackId: string; domain: 'ac' | 'dc' | 'mixed' }) =>
      physicalApi.updateRack(v.rackId, { power_domain: v.domain }),
    onSuccess: () => invalidate(),
    onError: () => setError('Could not save the rack power domain.'),
  });
  const saveRoom = useMutation({
    mutationFn: (v: { siteId: string; room: SiteRoom | null }) => physicalApi.updateSite(v.siteId, { room: v.room }),
    onSuccess: (site, v) => {
      const down = site.room?.dark?.length ?? 0, was = siteRoom?.dark?.length ?? 0;
      if (down !== was) setStatus(down ? `Out of power: ${down} device${down === 1 ? '' : 's'} went down` : 'Power is back: the devices it took down are running again');
      // the next change is based on this save, also before the topology is read again
      queryClient.setQueryData<Topology>(['topology', projectId], (t) => t && { ...t, sites: t.sites?.map((s) => (s.id === site.id ? site : s)) });
      void queryClient.invalidateQueries({ queryKey: ['site-cooling', v.siteId] }); invalidate(); },
    onError: (e) => {
      const taken = (e as unknown as ApiError).status === 409;
      if (taken) invalidate();
      setError(taken ? 'Someone else changed this room just now. It shows their version: make your change again.' : 'Could not save the room of this site.');
    },
  });
  const siteCoolingQ = useQuery({ queryKey: ['site-cooling', viewSiteId], queryFn: () => physicalApi.siteCooling(viewSiteId!), enabled: (roomOpen || !!siteRoom) && !!viewSiteId });
  const roomStatesRef = useRef<SiteCooling['items']>([]);
  roomStatesRef.current = siteCoolingQ.data?.items ?? [];
  useEffect(() => { if (screensRef.current?.show(siteCoolingQ.data?.items ?? [])) lightRenderRef.current('hold'); }, [siteCoolingQ.data]);
  const tilesQ = useQuery({ queryKey: ['floor-tiles'], queryFn: physicalApi.floorTiles, enabled: roomOpen, staleTime: Infinity });
  const productsQ = useQuery({ queryKey: ['room-equipment'], queryFn: physicalApi.roomEquipment, enabled: roomOpen, staleTime: Infinity });
  const updateOutlets = useMutation({
    mutationFn: (v: { siteId: string; standard: OutletStandard }) => physicalApi.updateSite(v.siteId, { outlet_standard: v.standard }),
    onSuccess: () => invalidate(),
    onError: () => setError('Could not save the outlet type of this site.'),
  });
  const rackDomains = useMemo(
    () => new Map(viewRacks.map((rack) =>
      [rack.id, effectiveRackPowerDomain(rack, topoQ.data?.nodes ?? [], deviceTypesById)] as const)),
    [viewRacks, topoQ.data?.nodes, deviceTypesById],
  );

  // Cable Mode (NG-PH3D P2): a patched port pair becomes a real logical link
  // plus the physical cable that realizes it — same POST /links + POST
  // /cables pair a 2D panel's cable tooling would have used, just driven
  // from a 3D port pick.
  const pickedNodeId = useRef<string | null>(null); // its cables get their real length once the new one is drawn
  const createPatch = useMutation({
    mutationFn: async (v: { aIface: Interface; bIface: Interface; media: string; lengthM: number }) => {
      const compatibility = portCompatibility(v.aIface, v.bIface, cableMediaForVisual(v.media));
      if (!compatibility.ok) throw new Error(compatibility.reason);
      const link = await linksApi.create({
        project_id: projectId!, a_iface: v.aIface.id, b_iface: v.bIface.id, type: compatibility.linkType,
      });
      try {
        await physicalApi.createCable({
          project_id: projectId!, link_id: link.id,
          media: cableMediaForVisual(v.media), length_m: v.lengthM, label: 'estimate',
          dressing: 'loose', // a new cable is just plugged in; tidying it is the next job
        });
      } catch (cause) {
        await linksApi.remove(link.id).catch(() => undefined);
        throw cause;
      }
      return link;
    },
    // QA-visual #3: push the confirmed link into the shared topology store
    // right away — this panel reads its own react-query cache (`topoQ`), so
    // without this the 2D canvas/map link only appeared once `invalidate()`'s
    // refetch came back, a full extra round-trip after the backend accepted it.
    onSuccess: (link) => { setError(null); justMovedNodeId.current = pickedNodeId.current; setStatus('Cable saved, not tidied yet. Pick two more ports, or press Esc to leave Cable Mode'); useTopologyStore.getState().upsertLink(link); invalidate(); },
    onError: (e) => { setStatus('Cable Mode: pick two ports'); setError((e as unknown as ApiError).message || 'Could not save the cable.'); },
  });

  const cacheRePort = useCallback((project: string, applied: AppliedRePort) => {
    // the cached topology may be older than the canvas: patching it would bring the old picture back
    useTopologyStore.getState().upsertLink(applied.link);
    void queryClient.cancelQueries({ queryKey: ['topology', project] }).then(() => queryClient.invalidateQueries({ queryKey: ['topology', project] }));
    void queryClient.invalidateQueries({ queryKey: ['plant', project] });
  }, [queryClient]);

  const rePortPhysicalCable = useCallback(async (startIfaceId: string, targetIfaceId: string, lengthM: number) => {
    const topology = topoQ.data;
    if (!topology) return;
    const link = topology.links.find((item) => item.a_iface === startIfaceId || item.b_iface === startIfaceId);
    if (!link) {
      setError('Start dragging from a port that already has a cable.');
      return;
    }
    const ifaceById = new Map(topology.nodes.flatMap((node) => node.interfaces.map((iface) => [iface.id, iface] as const)));
    const movedEnd = link.a_iface === startIfaceId ? 'a' : 'b';
    const fixedIfaceId = movedEnd === 'a' ? link.b_iface : link.a_iface;
    const fixedPort = ifaceById.get(fixedIfaceId);
    const targetPort = ifaceById.get(targetIfaceId);
    if (!fixedPort || !targetPort) {
      setError('The cable interface changed. Reload the topology and try again.');
      return;
    }
    if (
      (targetPort.peer_link_id != null && targetPort.peer_link_id !== link.id)
      || topology.links.some((item) =>
        item.id !== link.id && (item.a_iface === targetIfaceId || item.b_iface === targetIfaceId))
    ) {
      setError('The target port is already used by another link.');
      return;
    }
    if (targetIfaceId === fixedIfaceId) {
      setError('The other end of this cable is already plugged there.');
      return;
    }
    const cable = (topology.cables ?? []).find((item) => item.link_id === link.id) ?? null;
    const compatibility = portCompatibility(fixedPort, targetPort, cable?.media ?? 'auto');
    if (!compatibility.ok) {
      setError(compatibility.reason);
      return;
    }
    const plan = planRePort(
      link, movedEnd, fixedPort, targetPort, cable, lengthM, true, ifaceById.get(startIfaceId),
    );
    try {
      const applied = await applyRePort(plan, 'after');
      cacheRePort(plan.projectId, applied);
      rememberRePort(applied.undoPlan);
      setError(null);
      setStatus(`Cable moved to ${targetPort.name}, ${lengthM} m (estimate)`);
    } catch (error) {
      invalidate();
      setError(rePortErrorMessage(error));
    }
  }, [topoQ.data, cacheRePort, rememberRePort, invalidate]);

  const undoRePort = useCallback(() => {
    if (!lastRePort || lastRePort.projectId !== projectId) return;
    void applyRePort(lastRePort, 'before')
      .then((applied) => {
        cacheRePort(lastRePort.projectId, applied);
        clearRePort();
        setError(null);
        setStatus('Re-port dibatalkan.');
      })
      .catch((error) => {
        invalidate();
        setError(`Undo failed. ${rePortErrorMessage(error)}`);
      });
  }, [lastRePort, projectId, cacheRePort, clearRePort, invalidate]);

  // Auto-rack is planned and applied by the server (dry-run preview, then a confirm that carries the
  // preview's revision); this panel only shows the plan and relays the verdict.
  const autoRackRackIds = useMemo(() => viewRacks.map((rack) => rack.id), [viewRacks]);
  const openAutoRackPreview = useCallback(() => {
    if (!projectId || autoRackRackIds.length === 0) return;
    setAutoRackBusy(true);
    setError(null);
    setAutoRackNotice(null);
    void autoRackApi.preview(projectId, { rack_ids: autoRackRackIds })
      .then(setAutoRackPreview)
      .catch((e) => setError((e as ApiError).message || 'Could not load the auto-rack preview.'))
      .finally(() => setAutoRackBusy(false));
  }, [projectId, autoRackRackIds]);

  const confirmAutoRack = useCallback(() => {
    if (!projectId || !autoRackPreview) return;
    setAutoRackBusy(true);
    void confirmAutoRackPlan(projectId, autoRackPreview, autoRackRackIds)
      .then((outcome) => {
        if (outcome.status === 'refused') {
          setAutoRackPreview(outcome.preview);
          setAutoRackNotice(outcome.message);
          return;
        }
        const graph = useTopologyStore.getState();
        for (const placed of outcome.applied) {
          const node = graph.nodes.get(placed.node_id);
          if (node) graph.upsertNode({ ...node, rack_id: placed.rack_id, ru_start: placed.ru_start, ru_span: placed.ru_span, site_id: placed.site_id });
        }
        invalidate();
        setStatus(`${outcome.applied.length} devices placed from the auto-rack preview.`);
        setAutoRackPreview(null);
        setAutoRackNotice(null);
      })
      .catch((e) => {
        setAutoRackPreview(null);
        setError((e as ApiError).message || 'Auto-rack failed; no devices were moved.');
      })
      .finally(() => setAutoRackBusy(false));
  }, [projectId, autoRackPreview, autoRackRackIds, invalidate]);

  // Tambah perangkat (NG-PH3D P2, Q1): create → place, mirroring the
  // create → PATCH RU pattern used throughout this panel. `deviceType` is
  // whatever the user picked in RackDevicePicker — carries its own kind
  // (via KIND_BY_ICON) and ru_span (its catalog `physical.ru`, else 1),
  // instead of the old hardcoded switch/1U/`NG-N` name.
  const [devicePicker, setDevicePicker] = useState<{ rackId: string; ruStart: number; px: { x: number; y: number } } | null>(null);
  const addDevice = useMutation({
    mutationFn: async (v: { rackId: string; ruStart: number; deviceType: DeviceType }) => {
      const kind = KIND_BY_ICON[v.deviceType.icon!]!;
      const name = autoName(topoQ.data?.nodes ?? [], kind);
      const created = await nodesApi.create({
        project_id: projectId!, name, kind, x: 0, y: 0, device_type_id: v.deviceType.id,
      });
      const ruSpan = v.deviceType.physical?.ru ?? 1;
      return nodesApi.update(created.id, { rack_id: v.rackId, ru_start: v.ruStart, ru_span: ruSpan })
        .catch(async (e: unknown) => { await nodesApi.remove(created.id); throw e; }); // refused: leave nothing behind
    },
    onSuccess: (installed) => {
      setError(null);
      setDevicePicker(null);
      const graph = useTopologyStore.getState();
      const laidOut = layoutRackInstalledNode(graph.nodes.values(), graph.links.values(), installed);
      for (const node of laidOut) graph.upsertNode(node);
      void Promise.allSettled(laidOut.map((node) => nodesApi.move(node.id, node.x, node.y))).then(invalidate);
    },
    onError: (e) => setError((e as unknown as ApiError).message || 'Could not add the device.'),
  });

  // Pindah perangkat antar-rack (permintaan Surya, P2): backend is the one
  // source of truth for "same site only" — see update_node in memory.py.
  // This mutation just relays whatever it says; it never enforces the rule
  // itself. Also covers placing a previously-unplaced node from the tray
  // (NG-PH3D P3) — same write, same validation, it just had no rack before.
  const justMovedNodeId = useRef<string | null>(null);
  const moveDevice = useMutation({
    mutationFn: (v: { nodeId: string; rackId: string; ruStart: number; ruSpan: number }) =>
      nodesApi.update(v.nodeId, { rack_id: v.rackId, ru_start: v.ruStart, ru_span: v.ruSpan }),
    onSuccess: (_data, v) => {
      setError(null);
      justMovedNodeId.current = v.nodeId; // NG-PH3D P3 §5: recompute its cables' length_m next rebuild
      invalidate();
      setStatus('Device moved.');
    },
    onError: (e) => setError((e as unknown as ApiError).message || 'Could not move the device.'),
  });

  // ─── cable dressing: pick a cable in the scene, choose its length and side; or let the algorithm tidy the loose ones
  const cablesShown = useMemo(() => {
    const byId = new Map((topoQ.data?.cables ?? []).map((c) => [c.id, c]));
    return (adapted?.cableIds ?? []).flatMap((id) => byId.get(id) ?? []);
  }, [adapted, topoQ.data?.cables]);
  const looseCables = cablesShown.filter((c) => c.dressing === 'loose');
  const dressCables = useMutation({
    mutationFn: (v: { cables: CableModel[]; patch: CableUpdate }) => Promise.all(v.cables.map((c) => physicalApi.updateCable(c.id, v.patch))),
    onSuccess: (done, v) => {
      setError(null);
      if (v.patch.stock_length_m === null || v.patch.dressing) justMovedNodeId.current = adapted?.links[adapted.cableIds.indexOf(done[0]!.id)]?.a[0] ?? null;
      if (v.patch.dressing) setStatus(`${done.length} cable${done.length === 1 ? '' : 's'} ${v.patch.dressing === 'loose' ? 'loosened' : 'tidied'}`);
      invalidate();
    },
    onError: (e) => setError((e as unknown as ApiError).message || 'Could not update the cable.'),
  });
  const pickedCable = cablesShown.find((c) => c.id === selCable) ?? null;

  const keyboardMoveSpan = selNode?.device_type_id
    ? deviceTypesById.get(selNode.device_type_id)?.physical?.ru ?? selNode.ru_span ?? 1
    : selNode?.ru_span ?? 1;
  const keyboardMoveTarget = viewRacks.find((rack) => rack.id === keyboardRackId);
  const keyboardMoveRu = Number.parseInt(keyboardRu, 10);
  const keyboardMoveVerdict = selNode && keyboardMoveTarget && Number.isFinite(keyboardMoveRu)
    ? placementVerdict(
        bays,
        keyboardMoveTarget.id,
        keyboardMoveRu,
        keyboardMoveSpan,
        keyboardMoveTarget.ru_height ?? 42,
        selNode.id,
        selNode.device_type_id
          ? deviceTypesById.get(selNode.device_type_id)?.physical?.form_factor
          : undefined,
        selNode.device_type_id ? deviceTypesById.get(selNode.device_type_id)?.physical?.weight_kg ?? undefined : undefined,
      )
    : null;
  const commitKeyboardMove = useCallback(() => {
    if (!selNode || !keyboardMoveTarget || !keyboardMoveVerdict?.valid) return;
    if (selNode.rack_id === keyboardMoveTarget.id && selNode.ru_start === keyboardMoveRu) {
      setStatus('That device is already at that rack U.');
      return;
    }
    setStatus(`Moving ${selNode.name} to U${keyboardMoveRu}…`);
    moveDevice.mutate({
      nodeId: selNode.id,
      rackId: keyboardMoveTarget.id,
      ruStart: keyboardMoveRu,
      ruSpan: keyboardMoveSpan,
    });
  }, [selNode, keyboardMoveTarget, keyboardMoveVerdict, keyboardMoveRu, keyboardMoveSpan, moveDevice]);

  // "Latest" ref (permintaan Surya, slice C: drag straight in the 3D view,
  // no more 2D elevation mode) — the pointer handlers below are attached
  // once and read this every event instead of being re-subscribed whenever
  // `bays`/`viewRacks` change, so a background refetch mid-drag can never
  // tear down the listener between pointerdown and pointerup.
  const roomRow = (): RowSize[] => {
    const built = builtRef.current, whole = { w: built?.rowWidthM ?? 0.6 * viewRacks.length, d: Math.max(1, ...Object.values(built?.registry.racks ?? {}).map((r) => r.d)) };
    return rowsOf(siteRoom).map((r, i) => { const s = built?.rows ? built.rows.find((q) => q.id === r.id) : i ? undefined : whole; return { z: r.z, turn: r.turn, w: s?.w ?? 0, d: s?.d ?? 0 }; });
  };
  /** Widens the room when a rack that joins a row makes it too long to walk round. */
  const fitRoom = (row: string, joins?: string) => {
    if (!siteRoom || !roomSite) return;
    const rows = rowsOf(siteRoom), all = builtRef.current?.registry.racks ?? {};
    const rowOf = (r: Rack) => rows.find((q) => q.id === r.row_id)?.id ?? rows[0]!.id;
    const others = viewRacks.filter((r) => r.id !== joins && rowOf(r) === row);
    const room = wideEnough(siteRoom, others.reduce((m, r) => m + (all[r.id]?.w ?? 0.6) + 0.1, (joins && all[joins]?.w) || 0.6));
    if (room !== siteRoom) saveRoom.mutate({ siteId: roomSite.id, room });
  };
  /** Devices of the topology that are made for a ceiling, a wall or a desk, and hang in no other room yet. */
  const mountable = useMemo(() => {
    const taken = new Set((topoQ.data?.sites ?? []).filter((q) => q.id !== roomSite?.id).flatMap((q) => q.room?.mounts ?? []).map((m) => m.id));
    return (topoQ.data?.nodes ?? []).flatMap((n) => {
      const type = n.device_type_id ? deviceTypesById.get(n.device_type_id) : undefined, form = type?.physical?.form_factor ?? '';
      return !type || n.rack_id || taken.has(n.id) || devicePlacement(type) === 'outdoor' || !/ceiling|wall|desktop/.test(form) ? [] : [{ id: n.id, name: n.name, model: type.name, ceiling: /ceiling/.test(form) }];
    });
  }, [topoQ.data, roomSite?.id, deviceTypesById]);
  const roomMove = { room: roomOpen ? siteRoom : null, focus: roomFocus, siteId: roomSite?.id, saveRoom, roomRow };
  const dragCtxRef = useRef({ bays, viewRacks, moveDevice, rackLabel, deviceTypesById, roomMove });
  dragCtxRef.current = { bays, viewRacks, moveDevice, rackLabel, deviceTypesById, roomMove };
  const currentSelNode = useRef(selNode);
  currentSelNode.current = selNode;
  const trayDragStarterRef = useRef<((node: NodeModel, event: PointerEvent) => void) | null>(null);

  /** In-flight drag gesture (pointerdown on a placed device through
   *  pointerup/Escape) — a ref, not state: it's read every pointermove and
   *  must never trigger a re-render. `ghost` is the translucent preview box
   *  showing the candidate slot; null until the pointer has actually moved
   *  past the click threshold (so a plain click never grows one). */
  const dragRef = useRef<{
    source: 'scene' | 'tray';
    devId: string;
    span: number;
    origin: { rackKey: string; ru: number } | null;
    formFactor?: string;
    weightKg?: number;
    startX: number;
    startY: number;
    moved: boolean;
    ghost: THREE.Mesh | null;
    target: { rackKey: string; ru: number } | null;
  } | null>(null);
  const cableDragRef = useRef<ConnectorDragState>({ phase: 'idle' });
  // a ref like the others: the picking effect is set up again on renders, also in the middle of a drag
  const roomDragRef = useRef<{ item: RoomItem | RoomMount; room: SiteRoom; startX: number; startY: number; moved: boolean; at: { x: number; z: number; up?: number }; problem: string | null } | null>(null);
  const cameraDragRef = useRef<{
    pointerId: number;
    startX: number;
    startY: number;
    startPose: CameraPose;
    /** Pressed with the plain left button and not moved yet: still a click. */
    click?: boolean;
  } | null>(null);

  /** Frustum half-height the shot needs — the exact-fit arithmetic lives in
   *  plantAdapter's frustumSpan() (pure, unit-tested); this just supplies
   *  the ref-derived inputs and applies the outer zoom factor. `scale`
   *  (POV.span, 1.40 — permintaan Surya) is headroom on top of the exact
   *  fit, not a divisor: it widens the frustum, it never shrinks it below
   *  what frustumSpan() says is needed to avoid cropping the rack (Slice F
   *  bug 1 — the old `/scale` shrank the shot ~29% and always clipped the
   *  top). Zoomed work-mode still deliberately closes in (0.42). */
  /** Share of the viewport height the floating bottom bar covers: the frustum grows by it and the look-at drops, so a 42U rack's base clears the bar (RC7 M10). */
  const bottomReserve = () => Math.min(0.3, 56 / (hostRef.current?.clientHeight || 900));
  const spanFor = useCallback((scale: number, zoomed: boolean) => {
    const heights = Object.values(rackHeightRef.current);
    const railTopM = heights.length ? Math.max(...heights) : 42 * U;
    const host = hostRef.current;
    const aspect = host ? (host.clientWidth || 1) / (host.clientHeight || 1) : 16 / 9;
    const room = view.current.room;
    if (room && !zoomed) { // the whole room seen from a corner
      const beyond = Math.max(0, ...room.items.map((i) => Math.abs(i.x) + 0.7 - room.width_m / 2)); // a generator outside is in the picture too
      const diagonal = beyond * 0.8 + (room.width_m * Math.cos(ROOM_POV.az) + room.depth_m * Math.sin(ROOM_POV.az)) / 2 + 0.3;
      const rise = (room.width_m * Math.sin(ROOM_POV.az) + room.depth_m * Math.cos(ROOM_POV.az)) / 2;
      return Math.max(diagonal / aspect, rise * Math.sin(ROOM_POV.elev) + (room.height_m / 2 + 0.4) * Math.cos(ROOM_POV.elev)) / (1 - bottomReserve());
    }
    const rowWidthM = builtRef.current?.rowWidthM ?? 0;
    const span = frustumSpan({ railTopM, rowWidthM, aspect, zoomed });
    return (zoomed ? span * 0.42 : span * Math.max(1, scale)) / (1 - bottomReserve());
  }, []);

  /** Index of the row being worked on, or null while the whole room is in view or there is only one row. */
  const rowInView = () => {
    const rows = builtRef.current?.rows;
    if (!rows || (view.current.room && !view.current.zoomed)) return null;
    const i = rows.findIndex((r) => r.id === view.current.row && r.d > 0);
    return i >= 0 ? i : rows.findIndex((r) => r.d > 0);
  };
  /** Racks the pointer and the camera deal with: x is measured along the row in front of the viewer. */
  const racksInRow = () => {
    const i = rowInView();
    return Object.entries(builtRef.current?.registry.racks ?? {}).filter(([, r]) => i === null || r.row === i).map(([key, r]) => ({ key, x: r.x }));
  };
  const standingRef = useRef<number | null>(null);
  /** Brings the row being worked on to where a single row stands, facing the viewer, so everything done to racks is the same for each row.
   *  What stands across the aisle is cut away. The camera is carried along, so nothing jumps. */
  const enterRow = () => {
    const built = builtRef.current, renderer = rendererRef.current, i = rowInView();
    if (!built?.stand || !renderer) { if (renderer?.clippingPlanes.length) renderer.clippingPlanes = []; standingRef.current = null; return; }
    const row = i === null ? null : built.rows![i]!, back = Math.cos(view.current.az) < 0;
    renderer.clippingPlanes = row ? [new THREE.Plane(new THREE.Vector3(0, 0, back ? 1 : -1), row.d / 2 + (back ? 0.55 : 0.9))] : [];
    if (standingRef.current === i) return;
    standingRef.current = i;
    const moved = built.stand(i), pose = cameraPoseRef.current;
    renderer.shadowMap.needsUpdate = true;
    if (!pose) return;
    const at = new THREE.Vector3(pose.cx, pose.cy, pose.cz ?? 0).applyMatrix4(moved), turned = new THREE.Vector3(Math.sin(pose.az), 0, Math.cos(pose.az)).transformDirection(moved);
    cameraPoseRef.current = { ...pose, cx: at.x, cz: at.z, az: Math.atan2(turned.x, turned.z) };
  };

  const fitCamera = useCallback(() => {
    const host = hostRef.current, cam = camRef.current;
    if (!host || !cam) return;
    const w = host.clientWidth || 1, h = host.clientHeight || 1;
    const span = spanFor(POV.span, view.current.zoomed);
    const aspect = w / h;
    cam.left = -span * aspect;
    cam.right = span * aspect;
    cam.top = span;
    cam.bottom = -span;
    cam.updateProjectionMatrix();
    // NG-PH3D 3b LOD: this ortho camera sits at a fixed physical distance
    // (POV.dist) — "zoom" only changes the frustum half-height (`span`), so
    // that's the signal to drive fine-detail visibility from, not
    // distance-to-camera (see applyLod()'s own comment).
    const pose = cameraPoseRef.current;
    if (builtRef.current) applyLod(builtRef.current.registry, span, pose ? lodViewFor(span, aspect, pose.cx, pose.cy, pose.az) : undefined);
    requestRender();
  }, [requestRender, spanFor]);

  /** Resolve the complete camera target for the fixed 2.5D POV. Works for
   *  any number of real bays (NG-PH3D P41) — the old fixed
   *  A/B version required *both* named bays to exist and silently left the
   *  camera stuck wherever it last was otherwise (Surya's QA: picking the
   *  same rack into both slots, or leaving one empty, froze the camera with
   *  no error). Framing a real row of any size instead of two named slots
   *  makes that state unrepresentable. */
  const cameraTarget = useCallback((az = view.current.az): CameraPose | null => {
    const cam = camRef.current, built = builtRef.current;
    if (!cam || !built) return null;
    enterRow();
    const keys = racksInRow().map((r) => r.key);
    if (keys.length === 0) return null;
    if (view.current.bay) return view.current.bay;
    if (view.current.item && !view.current.zoomed) {
      const host = hostRef.current;
      const aspect = (host?.clientWidth || 1) / (host?.clientHeight || 1);
      return 'up' in view.current.item ? mountView(view.current.room!, view.current.item, aspect) : itemPose(view.current.item, aspect);
    }
    if (view.current.room && !view.current.zoomed) return { az, elev: view.current.elev, span: spanFor(1, false), cx: 0, cy: view.current.room.height_m / 2 - 0.35 };
    const entries = keys.map((k) => built.registry.racks[k]!);
    const focusKey = view.current.zoomed && built.registry.racks[view.current.focusRack] ? view.current.focusRack : null;
    const focus = focusKey ? built.registry.racks[focusKey]! : null;
    const minX = Math.min(...entries.map((r) => r.x));
    const maxX = Math.max(...entries.map((r) => r.x));
    const cx = (focus ? focus.x : (minX + maxX) / 2) + 0.12;
    // Look-at height comes from the real backend ru_height per bay (P41,
    // see rackHeightRef), not focus.h — that's the enclosure mesh's fixed
    // 42U height regardless of the rack's actual size, which used to pin
    // the look-at near the top of a 42U shell no matter how short the real
    // rack was, burying low-RU devices off-frame.
    const heights = Object.values(rackHeightRef.current);
    const height = focusKey ? (rackHeightRef.current[focusKey] ?? 42 * U) : (heights.length ? Math.max(...heights) : 42 * U);
    const span = spanFor(POV.span, view.current.zoomed);
    const halfView = span;
    const cy = focusKey && view.current.focusY != null
      ? Math.max(Math.min(height - halfView * 0.75, view.current.focusY), halfView * 0.75)
      : frameCenterY(height) - span * bottomReserve();
    return { az, elev: view.current.elev, span, cx, cy };
  }, [spanFor]);

  /** Bay outlines keep their thickness on screen, and the name of the chosen one stays above it. */
  const drawBays = () => {
    const { bays: shown, chosen, side } = hardwareRef.current, cam = camRef.current, host = hostRef.current, tag = bayTagRef.current, pose = cameraPoseRef.current;
    const looks = pose && Math.cos(pose.az) < 0 ? -1 : 1;
    if (!cam || !host || !pose || !shown.length) { markersRef.current.clear(); if (tag) tag.style.display = 'none'; return; }
    const accent = getComputedStyle(host).getPropertyValue('--ng-accent-rgb').trim().split(/\s+/).map(Number);
    markersRef.current.show(shown, chosen, looks, pose.span, new THREE.Color().setRGB((accent[0] ?? 210) / 255, (accent[1] ?? 122) / 255, (accent[2] ?? 88) / 255, THREE.SRGBColorSpace).getHex());
    const b = side === looks ? shown.find((q) => q.slotId === chosen) : undefined;
    if (!tag) return;
    if (!b) { tag.style.display = 'none'; return; }
    cam.updateMatrixWorld();
    const p = b.at.clone().add(new THREE.Vector3(0, b.h / 2 + pose.span * 0.03, 0)).project(cam);
    tag.style.display = '';
    tag.style.transform = `translate(${((p.x + 1) / 2) * host.clientWidth}px, ${((1 - p.y) / 2) * host.clientHeight}px) translate(-50%, -100%)`;
  };

  const framedRef = useRef('');
  const applyCameraPose = useCallback((pose: CameraPose) => {
    const cam = camRef.current, host = hostRef.current;
    if (!cam || !host) return;
    const aspect = (host.clientWidth || 1) / (host.clientHeight || 1);
    cam.left = -pose.span * aspect;
    cam.right = pose.span * aspect;
    cam.top = pose.span;
    cam.bottom = -pose.span;
    cam.updateProjectionMatrix();
    if (builtRef.current) applyLod(builtRef.current.registry, pose.span, lodViewFor(pose.span, aspect, pose.cx, pose.cy, pose.az));
    const d = POV.dist, el = pose.elev ?? view.current.elev, cz = pose.cz ?? 0;
    cam.near = pose.clear === undefined ? 0.01 : Math.max(0.01, d - pose.clear);
    cam.updateProjectionMatrix();
    cam.position.set(
      pose.cx + Math.sin(pose.az) * Math.cos(el) * d,
      pose.cy + Math.sin(el) * d,
      cz + Math.cos(pose.az) * Math.cos(el) * d,
    );
    cam.up.set(0, 1, 0);
    cam.lookAt(new THREE.Vector3(pose.cx, pose.cy, cz));
    cameraPoseRef.current = pose;
    drawBays();
    requestView();
  }, [requestView]);

  const placeCamera = useCallback(() => {
    const target = cameraTarget();
    if (target) {
      cancelAnimationFrame(cameraTweenRef.current);
      applyCameraPose(target);
    }
  }, [applyCameraPose, cameraTarget]);

  /** One tween owns focus, zoom and the 180-degree front/back turn so a
   *  second device click can redirect the in-flight motion without jumping. */
  const tweenCamera = useCallback(() => {
    const target = cameraTarget();
    if (!target) return;
    cancelAnimationFrame(cameraTweenRef.current);
    const from = cameraPoseRef.current ?? target;
    const turn = Math.atan2(Math.sin(target.az - from.az), Math.cos(target.az - from.az)); // the short way round
    const elev = [from.elev ?? view.current.elev, target.elev ?? view.current.elev] as const, clear = [from.clear ?? POV.dist, target.clear ?? POV.dist] as const;
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
    if (reduced) {
      applyCameraPose(target);
      return;
    }
    const started = performance.now();
    const step = (now: number) => {
      const k = Math.min(1, (now - started) / (Math.abs(turn) > 0.3 || target.cz !== from.cz ? 700 : 360));
      if (k === 1) { applyCameraPose(target); return; }
      const e = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
      applyCameraPose({
        az: from.az + turn * e,
        elev: elev[0] + (elev[1] - elev[0]) * e,
        cz: (from.cz ?? 0) + ((target.cz ?? 0) - (from.cz ?? 0)) * e,
        clear: clear[0] + (clear[1] - clear[0]) * e,
        span: from.span + (target.span - from.span) * e,
        cx: from.cx + (target.cx - from.cx) * e,
        cy: from.cy + (target.cy - from.cy) * e,
      });
      cameraTweenRef.current = requestAnimationFrame(step);
    };
    cameraTweenRef.current = requestAnimationFrame(step);
  }, [applyCameraPose, cameraTarget]);

  /** The view may wander, but never so far that the racks leave the picture. */
  const panTo = useCallback((pose: CameraPose) => {
    const heights = Object.values(rackHeightRef.current), top = heights.length ? Math.max(...heights) : 42 * U;
    const side = (builtRef.current?.rowWidthM ?? 1) / 2 + (view.current.room ? Math.max(view.current.room.width_m, view.current.room.depth_m) / 2 : 0.4);
    applyCameraPose(clampPose(pose, side, top + 0.5));
  }, [applyCameraPose]);

  const zoomCameraAt = useCallback((ndc: { x: number; y: number }, factor: number) => {
    const pose = cameraPoseRef.current, host = hostRef.current;
    if (!pose || !host) return;
    cancelAnimationFrame(cameraTweenRef.current);
    const aspect = (host.clientWidth || 1) / (host.clientHeight || 1);
    const maxSpan = spanFor(POV.span, false);
    applyCameraPose(zoomCameraAtCursor(pose, ndc, factor, aspect, view.current.elev, 0.08, maxSpan));
  }, [applyCameraPose, spanFor]);

  const resetCamera = useCallback(() => {
    view.current.az = view.current.room ? ROOM_POV.az : POV.az;
    view.current.zoomed = false;
    view.current.focusRack = '';
    view.current.focusY = null;
    setFace('front');
    setMode(null);
    setSel(null);
    setPick(null);
    setRoomFocus(null);
    view.current.item = null;
    view.current.bay = null;
    setBay(null);
    tweenCamera();
    requestRender();
    setStatus('View reset');
  }, [requestRender, tweenCamera]);

  /* ─── renderer lifecycle: one canvas for the panel's whole life ────────── */
  useEffect(() => {
    const host = hostRef.current;
    if (!host || webglError) return;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: false, alpha: true }); // edges are smoothed in the target every picture is drawn to
    } catch {
      setWebglError(true);
      return;
    }
    renderer.setPixelRatio(rackPixelRatio(window.devicePixelRatio));
    renderer.setSize(host.clientWidth || 1, host.clientHeight || 1);
    // Slice G bug 2: no tone mapping meant any light hit above 1.0 (a device
    // top catching three overhead-ish lights at once, easily) clipped hard
    // to solid white instead of rolling off — the "glowing faceplate" was
    // really an overexposed highlight, not a wrong material. Reinhard rolls
    // that off instead of clipping it, without re-tuning every light's
    // intensity per surface angle. ACESFilmic was tried first and reverted —
    // its contrast S-curve deepened the already-dark frame/panels further,
    // fighting the AmbientLight fix right below this effect for bug 2's
    // other half; Reinhard compresses highlights without crushing shadows.
    // RC4 3D uplift: Neutral keeps vendor colours (no ACES hue shift) and rolls highlights off like Reinhard did;
    // with the studio IBL below, painted steel gets real reflections instead of flat ambient grey.
    renderer.debug.checkShaderErrors = import.meta.env.DEV; // asking for the log stops everything until the driver has linked
    renderer.toneMapping = THREE.NeutralToneMapping;
    renderer.toneMappingExposure = 1.0;
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.autoUpdate = false; // redrawn on a rebuild or a door swing, never per frame
    host.appendChild(renderer.domElement);
    rendererRef.current = renderer;

    // NG-PH3D P4: dev-only escape hatch to read renderer.info (draw calls,
    // geometry/texture counts) from outside React for perf/leak verification.
    // Dead in production — `import.meta.env.DEV` is statically false there,
    // so esbuild/Vite strip this whole block from the shipped bundle.
    if (import.meta.env.DEV) {
      (window as unknown as { __ngRack3dDebug?: unknown }).__ngRack3dDebug = {
        renderer: () => rendererRef.current,
        built: () => builtRef.current,
        camera: () => camRef.current,
      };
    }

    const scene = new THREE.Scene();
    scene.environment = studioEnvironment(renderer);
    scene.environmentIntensity = 0.85;
    const cam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.01, 60);
    cam.name = 'iso-camera';
    camRef.current = cam;

    // A slow GPU gets fewer pixels while the view is moving (shading is what costs time) and the full picture as soon as it rests.
    const sharp = rackPixelRatio(window.devicePixelRatio);
    let pace = 16, settle: ReturnType<typeof setTimeout> | undefined;
    const adaptPixels = (gap: number) => {
      if (gap < 120) pace += (gap - pace) * 0.25;
      if (pace > 30 && sharp > 1 && renderer.getPixelRatio() === sharp) renderer.setPixelRatio(Math.max(1, sharp * 0.66));
      clearTimeout(settle);
      settle = setTimeout(() => {
        pace = 16;
        if (renderer.getPixelRatio() === sharp) return;
        renderer.setPixelRatio(sharp);
        scheduler.invalidate();
      }, 220);
    };
    // once the view rests, soft shadows, ambient occlusion and clean edges build up over a few seconds; any change starts over
    const refiner = new StillRefiner(renderer, scene, cam), overlay = overlayRef.current, outgoing = outgoingRef.current;
    let refineFrame = 0, refineWait: ReturnType<typeof setTimeout> | undefined;
    const drawOverlay = () => {
      if (!overlay.children.some((o) => o.visible)) return;
      renderer.autoClear = false;
      renderer.render(overlay, cam);
      renderer.autoClear = true;
    };
    const refine = () => {
      if (document.documentElement.hasAttribute('data-window-moving')) { refineWait = setTimeout(refine, 200); return; }
      const root = builtRef.current?.root;
      const more = !!root && !document.hidden && refiner.step(root);
      if (refiner.showing) drawOverlay();
      refineFrame = more ? requestAnimationFrame(refine) : 0;
    };
    const restartRefine = () => {
      cancelAnimationFrame(refineFrame);
      clearTimeout(refineWait);
      refiner.reset();
      if (!view.current.anim) refineWait = setTimeout(refine, 320);
    };
    let asked: 'overlay' | 'hold' | 'view' | null = null; // the lightest redraw that will do; null = everything
    let last = performance.now(), compiling = 0;
    prepareRef.current = () => {
      const turn = ++compiling, open = () => { if (compiling === turn) { compiling = 0; requestRenderRef.current(); } };
      refiner.compile().then(open, open);
    };
    const scheduler = createRackRenderScheduler((now) => {
      if (compiling) return; // the picture on screen stays until the new scene can be drawn without a pause
      const kind = asked;
      asked = null;
      if (kind && kind !== 'view' && !view.current.anim && !swapRef.current?.active) {
        if (refiner.showing) {
          if (kind === 'hold') {
            builtRef.current?.registry.instancer.setTime(now / 1000, now); // new text on a display, before the picture is built up again
            refiner.restart();
            cancelAnimationFrame(refineFrame);
            refineFrame = requestAnimationFrame(refine);
          } else { refiner.present(); drawOverlay(); }
          return;
        }
        if (kind === 'overlay') { if (!refiner.carry()) refiner.plain(); drawOverlay(); return; }
      }
      const dt = Math.min(0.25, Math.max(0, (now - last) / 1000));
      adaptPixels(now - last);
      last = now;
      const built = builtRef.current;
      const hole = swapRef.current?.active ? swapRef.current.onScreen(cam) : undefined, corded = !!hole && swapRef.current!.corded; // where a module is on the move, up to and including its last frame
      swapRef.current?.update(dt);
      if (built) tick(built.registry, dt, view.current.anim);
      built?.registry.instancer.setTime(now / 1000, now); // one uniform drives every LED blink; screens redraw at <= 2 Hz
      if (!kind && !hole) refiner.forget();
      if (!refiner.carry(hole, corded ? hole!.w : undefined)) refiner.plain();
      drawOverlay();
      outgoing.splice(0).forEach(disposeScene); // only now: the new scene has taken over its shader programs
      if (built && !awaitingModels.current) setLoadingModels(false);
      restartRefine();
    }, () => {
      if (swapRef.current?.active) return 'full';
      const built = builtRef.current;
      if (!built) return 'none';
      if (view.current.anim && (built.registry.fans.length > 0 || built.registry.packets.length > 0)) return 'full';
      return view.current.anim && built.registry.instancer.hasBlinkingLeds() ? 'slow' : 'none';
    });
    let full = false; // a full redraw is waiting: a lighter request must not replace it
    requestRenderRef.current = () => { full = true; asked = null; scheduler.invalidate(); requestAnimationFrame(() => { full = false; }); };
    lightRenderRef.current = (kind) => { if (full) return; const order = { overlay: 0, hold: 1, view: 2 }; if (!asked || order[kind] > order[asked]) asked = kind; scheduler.invalidate(); };

    const ro = new ResizeObserver(() => {
      const w = host.clientWidth || 1, h = host.clientHeight || 1;
      renderer.setSize(w, h);
      fitCamera();
      placeCamera();
      scheduler.invalidate();
    });
    ro.observe(host);

    // stash the scene so the build effect can swap roots into it
    (renderer as unknown as { _sceneRef?: THREE.Scene })._sceneRef = scene;

    return () => {
      clearTimeout(settle);
      clearTimeout(refineWait);
      cancelAnimationFrame(refineFrame);
      refiner.dispose();
      prepareRef.current = () => {};
      requestRenderRef.current = () => {};
      lightRenderRef.current = () => {};
      scheduler.dispose();
      cancelAnimationFrame(cameraTweenRef.current);
      ro.disconnect();
      outgoing.splice(0).forEach(disposeScene);
      if (builtRef.current) disposeScene(builtRef.current);
      builtRef.current = null;
      scene.environment?.dispose();
      // Free the WebGL context now: dispose() alone leaves it (and its GPU buffers) to a later GC, so every visit to
      // the Plant workspace stacked another context in the renderer and GPU process (F-11).
      renderer.forceContextLoss();
      renderer.dispose();
      renderer.domElement.remove();
      rendererRef.current = null;
      camRef.current = null;
      if (import.meta.env.DEV) {
        delete (window as unknown as { __ngRack3dDebug?: unknown }).__ngRack3dDebug;
      }
    };
  }, [fitCamera, placeCamera, webglError]);

  /* ─── (re)build the scene whenever its inputs change ───────────────────── */
  useEffect(() => {
    const renderer = rendererRef.current;
    const scene = (renderer as unknown as { _sceneRef?: THREE.Scene } | null)?._sceneRef;
    if (!scene || awaitingModels.current) return;
    if (builtRef.current) {
      builtRef.current.root.removeFromParent();
      outgoingRef.current.push(builtRef.current);
    }
    builtRef.current = null;
    // adapted === null means zero real racks resolved for the current site
    // (NG-PH3D P41: 0 racks -> 0 enclosures, no scene at all — not the old
    // fixed-2-bay build that always drew a DEFAULT_ENCLOSURE ghost).
    if (adapted && adapted.racks.length > 0) {
      const built = buildScene({
        racks: adapted.racks,
        links,
        structure: structureSpec,
        outdoorNodes: outdoorNodeMarkers,
        floor: !structureSpec,
        room: roomShape,
        mounted: adapted.mounted,
      });
      scene.add(built.root);
      builtRef.current = built;
      standingRef.current = null;
      // with shadows the plain picture leans on the sky light, as the averaged one does, so the two look alike
      scene.environmentIntensity = (built.root.getObjectByName('faceplate-key') as THREE.DirectionalLight | undefined)?.castShadow ? 0.45 : 0.85;
      screensRef.current?.dispose();
      screensRef.current = roomShape && !structureSpec ? roomScreens(roomShape.items) : null;
      if (screensRef.current) {
        screensRef.current.show(roomStatesRef.current);
        built.hall.add(screensRef.current.mesh);
      }
      applyDoors(built.registry, view.current.doors);
      showBreakers();
      if (rendererRef.current) rendererRef.current.shadowMap.needsUpdate = true;
      applyLabels(built.registry, view.current.labels, view.current.sel);
      applySelection(built.registry, view.current.sel);

      // hot-swap: LEDs follow the power verdict; a changed slot plays a slide (skipped under reduced motion)
      const devices = adapted.racks.flatMap((rack) => rack.devices);
      const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
      const carried = swapRef.current?.pending() ?? [];
      const swap = new HotSwapAnimator(built.root, built.registry.instancer, reduced, built.registry.cordParts);
      swap.addLeds(devices);
      swap.play(diffMounts(prevDevicesRef.current, devices), carried);
      swapRef.current = swap;
      prevDevicesRef.current = devices;

      // NG-PH3D P3 §5: a device just placed/moved from this panel — its
      // cables' stored length_m predates the new geometry. Recompute only
      // the ones this rebuild can actually see (both ends in the shown
      // bays); the rest is the documented shown-bays-only gap, not a new bug.
      const movedId = justMovedNodeId.current;
      justMovedNodeId.current = null;
      if (movedId) {
        const updates = cableLengthUpdatesForNode(built.registry, adapted, topoQ.data?.cables ?? [], movedId);
        if (updates.length > 0) {
          void Promise.all(
            updates.map((u) => physicalApi.updateCable(u.cableId, { length_m: u.lengthM })),
          ).then(invalidate);
        }
      }
    }
    // a cable or device change keeps the view the user is working in; only another set of racks is framed anew
    const frame = `${adapted?.racks.map((rack) => `${rack.key}/${rack.row ?? ''}`).join() ?? ''}|${JSON.stringify(roomShape?.rows ?? [])}`;
    if (frame === framedRef.current && cameraPoseRef.current) {
      const pose = cameraPoseRef.current; // it was taken in this row already
      enterRow();
      applyCameraPose(pose);
    }
    else {
      fitCamera();
      placeCamera();
    }
    framedRef.current = frame;
    prepareRef.current();
    if (!swapRef.current?.active) requestRender(); // a module on the move is shown in the picture as it stands
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [adapted, links, fitCamera, placeCamera, assetsLoaded, structureSpec, roomShape, outdoorNodeMarkers, requestRender]);

  useEffect(() => {
    if (builtRef.current) applyUnderfloor(builtRef.current.hall, underfloor);
    requestRender();
  }, [underfloor, adapted, links, assetsLoaded, structureSpec, roomShape, outdoorNodeMarkers, requestRender]);

  /* ─── toggles: mirror React state into the scene ───────────────────────── */
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => showBreakers(), [topoQ.data?.racks]);

  useEffect(() => {
    view.current.doors = doors;
    if (builtRef.current) applyDoors(builtRef.current.registry, doors);
    if (rendererRef.current) rendererRef.current.shadowMap.needsUpdate = true;
    requestRender();
  }, [doors, requestRender]);

  useEffect(() => {
    // A tray-selected node (NG-PH3D P3) may not exist in the scene yet — an
    // unplaced node has no mesh to highlight. Dim nothing rather than
    // dimming every cable in the scene for a "selection" nothing touches.
    const sceneSel = sel && builtRef.current?.registry.devices[sel] ? sel : null;
    view.current.labels = labels;
    view.current.sel = sceneSel;
    if (builtRef.current) {
      applyLabels(builtRef.current.registry, labels, sceneSel);
      applySelection(builtRef.current.registry, sceneSel);
      const link = selCable ? adapted?.links[adapted.cableIds.indexOf(selCable)] : undefined;
      if (link) for (const c of builtRef.current.registry.cables) c.mesh.material = c.mesh.userData[sameEnds(c.meta.ends, link) ? 'litMaterial' : 'dimMaterial'] as THREE.Material;
    }
    requestHold();
  }, [labels, sel, selCable, adapted, requestHold]);

  useEffect(() => {
    view.current.anim = anim;
    requestRender();
  }, [anim, requestRender]);

  /* ─── real rack heights: keep the camera-framing ref in sync ───────────── */
  useEffect(() => {
    const map: Record<string, number> = {};
    for (const r of viewRacks) map[r.id] = (r.ru_height || 42) * U;
    rackHeightRef.current = map;
    fitCamera();
    placeCamera();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [viewRacks.map((r) => `${r.id}:${r.ru_height}`).join(','), fitCamera, placeCamera]);

  /* ─── one smooth transition for face, work zoom and device focus ───────── */
  useEffect(() => {
    // A selected device stays framed while Cable Mode is active.
    const selectedFocus = (mode === 'cable' || hardwareOpen) && sel != null && builtRef.current?.registry.devices[sel] != null;
    const on = mode === 'adddev' || selectedFocus;
    view.current.room = roomOpen ? siteRoom : null;
    view.current.item = (roomOpen && (siteRoom?.items.find((i) => i.id === roomFocus) ?? siteRoom?.mounts?.find((m) => m.id === roomFocus))) || null;
    const front = view.current.room && !on ? ROOM_POV : POV;
    view.current.elev = front.elev;
    view.current.az = face === 'back' ? front.az + Math.PI : front.az;
    view.current.zoomed = on;
    view.current.row = rowId;
    const here = racksInRow().map((r) => r.key);
    if (!here.includes(view.current.focusRack)) {
      const own = sel && builtRef.current?.registry.devices[sel]?.rackKey;
      view.current.focusRack = (own && here.includes(own) ? own : here[0]) || bays[0]?.key || '';
    }
    if (!on) view.current.focusY = null;
    tweenCamera();
  }, [mode, face, sel, bays[0]?.key, roomOpen, roomKey, roomFocus, roomShape, rowId, hardwareOpen, tweenCamera]);

  /* ─── module bays: outline them, and stand in front of the chosen one ──── */
  const bayModules = useQuery({
    queryKey: ['node-modules', selNode?.id],
    queryFn: () => modulesApi.state(selNode!.id),
    enabled: hardwareOpen && !!selNode?.device_type_id,
  });
  useEffect(() => { setBay(null); }, [sel, hardwareOpen]);
  useEffect(() => {
    const built = builtRef.current, dev = hardwareOpen && sel ? built?.registry.devices[sel] : undefined, host = hostRef.current;
    const state = hardwareRef.current;
    state.open = hardwareOpen;
    state.bays = dev && built ? baysOf(built.registry.instancer, dev.def.id, dev.def.chassisAsset, bayModules.data?.slots ?? []) : [];
    if (dev && built && bay?.kind === 'cage') {
      const port = dev.def.portNames?.indexOf(bay.id) ?? -1, at = port >= 0 ? devicePortWorld(built.registry, dev.def.id, port) : null, size = dev.portSizes?.[port];
      if (at) state.bays.push({ slotId: bay.id, at, w: size?.x ?? 0.015, h: size?.y ?? 0.012, outward: (dev.portRefs[port]?.z ?? 1) < dev.faceZ - 0.05 ? -1 : 1 });
    }
    state.chosen = bay?.id ?? null;
    const b = state.bays.find((q) => q.slotId === bay?.id);
    // nothing to see on this side: turn to where the bays are
    const side = b?.outward ?? (state.bays.length && !state.bays.some((q) => q.outward === (face === 'back' ? -1 : 1)) ? state.bays[0]!.outward : null);
    if (side) state.side = side;
    const before = view.current.bay;
    if (b && host) {
      const aspect = (host.clientWidth || 1) / (host.clientHeight || 1), covered = Math.min(0.5, (HARDWARE_PANEL_WIDTH + 12) / (host.clientWidth || 1));
      const span = Math.max(b.h * 2.6, (b.w * 1.1) / (aspect * (1 - covered)), 0.11), yaw = b.outward;
      view.current.bay = { az: yaw < 0 ? Math.PI : 0, elev: 0.16, span, cx: b.at.x + yaw * covered * span * aspect, cy: b.at.y, cz: b.at.z, clear: 0.24 };
    } else view.current.bay = null;
    if (side && side !== (face === 'back' ? -1 : 1)) setFace(side < 0 ? 'back' : 'front'); // its own effect moves the camera
    else if (view.current.bay || before) tweenCamera();
    drawBays();
    requestOverlay();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hardwareOpen, sel, bay, bayModules.data, adapted, assetsLoaded, tweenCamera, requestOverlay]);

  /* ─── picking ──────────────────────────────────────────────────────────── */
  const selectDevice = useCallback((id: string | null) => {
    setSel(id);
    if (!id) {
      setStatus('Click a device in the scene');
      return;
    }
    const built = builtRef.current;
    const d = built?.registry.devices[id];
    if (!d) return;
    const cables = built!.registry.cables.filter((c) => c.meta.devs.includes(id));
    const media = [...new Set(cables.map((c) => MEDIA[c.mediaKey]!.label.split(', ')[0]))];
    const { viewRacks: vr, rackLabel: rl } = dragCtxRef.current;
    const rackObj = vr.find((r) => r.id === d.rackKey);
    setStatus(`${deviceLabel(d.def.brand, d.def.model)}, U${d.def.u}, ${d.def.h}U, rack ${rackObj ? rl(rackObj) : d.rackKey}, ${cables.length} cable${cables.length === 1 ? '' : 's'}${media.length ? ', ' + media.join(', ') : ''}`);
  }, []);

  /** Tray click (NG-PH3D P3): select an unplaced node — it has no mesh yet,
   *  so just arm the "Pindahkan" bar below with it instead of routing
   *  through `selectDevice`'s scene-registry lookup. */
  const selectFromTray = useCallback((id: string, name: string) => {
    setSel(id);
    setStatus(`Pick a rack + RU for ${name}`);
  }, []);

  /** Cable Mode: first click arms a port, second click patches the pair and
   *  saves it (NG-PH3D P2: POST /links + POST /cables). */
  const pickedPort = useMemo(() => {
    const id = pick && adapted?.ifaceByDevPort.get(`${pick.devId}:${pick.portIx}`);
    if (!pick) return null;
    const node = topoQ.data?.nodes.find((n) => n.id === pick.devId);
    const iface = node?.interfaces.find((i) => i.id === id);
    return `${node?.name ?? 'device'} ${iface?.name ?? pick.portIx}`;
  }, [pick, adapted, topoQ.data]);

  const handlePortPick = useCallback((devId: string, portIx: number) => {
    const built = builtRef.current;
    if (!built) return;
    if (!pick) {
      setPick({ devId, portIx });
      setStatus('Pick port B');
      return;
    }
    const a = pick;
    setPick(null);
    if (a.devId === devId && a.portIx === portIx) {
      setStatus('Cable Mode: pick two ports');
      return;
    }
    const aIfaceId = adapted?.ifaceByDevPort.get(`${a.devId}:${a.portIx}`);
    const bIfaceId = adapted?.ifaceByDevPort.get(`${devId}:${portIx}`);
    const ifaceById = new Map((topoQ.data?.nodes ?? []).flatMap((node) => node.interfaces.map((iface) => [iface.id, iface] as const)));
    const aIface = aIfaceId ? ifaceById.get(aIfaceId) : undefined;
    const bIface = bIfaceId ? ifaceById.get(bIfaceId) : undefined;
    if (!aIface || !bIface) {
      setStatus('This port has no real interface to cable');
      return;
    }
    const m = mediaFor(built.registry.devices[a.devId]!.def, built.registry.devices[devId]!.def);
    // ponytail: real routed-curve length needs buildScene's own lane state,
    // which is private to that closure; the straight-line port-to-port
    // distance is a reasonable stand-in, then rounded to a stock length the
    // same way the display already does — upgrade to the true curve length
    // if the estimate turns out to matter for over-length verdicts.
    const pa = devicePortWorld(built.registry, a.devId, a.portIx);
    const pb = devicePortWorld(built.registry, devId, portIx);
    const lengthM = stockLength(pa && pb ? pa.distanceTo(pb) : 1, m);
    pickedNodeId.current = devId;
    setStatus(`Saving ${MEDIA[m]!.label.split(', ')[0]}, ${lengthM} m (estimate) cable…`);
    createPatch.mutate({ aIface, bIface, media: m, lengthM });
  }, [pick, adapted, topoQ.data, createPatch]);

  /** Add device: click a free U on a rack, then pick which real catalog
   *  device goes there (Q1 — was a hardcoded 1U switch: NG-PH3D P2 originally,
   *  POST /nodes + PATCH placement, now via RackDevicePicker). `rackKey` is
   *  the real backend rack id — every shown bay is a real rack now, so
   *  unlike the old A/B slots there's no "empty bay" case left to guard
   *  against. `px` anchors the picker popover at the click point. */
  const handleAddDevice = useCallback((rackKey: string, y: number, px: { x: number; y: number }) => {
    const built = builtRef.current;
    const rack = built?.registry.racks[rackKey];
    const bay = bays.find((b) => b.key === rackKey);
    if (!rack || !bay) return;
    const u = Math.floor((y - 0.055) / U) + 1;
    if (u < 1 || u > rack.spec.u) {
      setStatus('Outside the rails, pick an empty U');
      return;
    }
    if (bay.devices.some((d) => u >= d.u && u < d.u + d.h)) {
      setStatus(`U${u} is taken, pick an empty U`);
      return;
    }
    setStatus(`Pick a device for U${u}…`);
    setDevicePicker({ rackId: rackKey, ruStart: u, px });
  }, [bays]);

  /** RackDevicePicker's onPick: re-validate with the device's real ru_span
   *  (the free-U check above only proved the single clicked U is free —
   *  a multi-U chassis can still collide with a neighbor or run off the
   *  rail) before sending the request, same "reject before it's sent" rule
   *  canPlaceDevice already enforces for drag-move elsewhere in this file. */
  const pickDeviceType = useCallback((dt: DeviceType) => {
    if (!devicePicker) return;
    const { rackId, ruStart } = devicePicker;
    const ruSpan = dt.physical?.ru ?? 1;
    const rackObj = viewRacks.find((r) => r.id === rackId);
    if (!rackObj || !canPlaceDevice(bays, rackId, ruStart, ruSpan, rackObj.ru_height ?? 42, undefined, dt.physical?.form_factor)) {
      setStatus(`${dt.name} (${ruSpan}U) does not fit at U${ruStart} — pick another device or slot`);
      return;
    }
    setStatus(`Adding ${dt.name} at U${ruStart}…`);
    addDevice.mutate({ rackId, ruStart, deviceType: dt });
  }, [devicePicker, viewRacks, bays, addDevice]);

  useEffect(() => {
    const renderer = rendererRef.current;
    const scene = (renderer as unknown as { _sceneRef?: THREE.Scene } | null)?._sceneRef;
    const canvas = renderer?.domElement;
    const cam = camRef.current;
    if (!canvas || !cam || !scene) return;
    const ray = new THREE.Raycaster();
    // NG-PH3D 3b: an instanced SFP/QSFP cage carries no per-port mesh (one
    // InstancedMesh for every cage in the scene) — its dev/port map rides
    // on the InstancedMesh itself, indexed by the raycast hit's
    // `instanceId`, the same information a per-part mesh would have carried
    // directly in `userData`.
    const hitPort = (h: THREE.Intersection): { dev: string; port: number } | null => {
      const o = h.object;
      if (o.userData?.port !== undefined) return { dev: o.userData.dev as string, port: o.userData.port as number };
      if (o instanceof THREE.InstancedMesh && h.instanceId != null) {
        const map = o.userData.portMap as { dev: string; port: number }[] | undefined;
        return map?.[h.instanceId] ?? null;
      }
      return null;
    };
    const hitDevice = (hits: THREE.Intersection[]) => {
      const hit = hits.find((h) => h.object.userData?.dev !== undefined || hitPort(h) != null || instancedDev(h) != null);
      return hit ? ((hit.object.userData?.dev as string | undefined) ?? hitPort(hit)?.dev ?? instancedDev(hit) ?? null) : null;
    };
    /** Depth of the first device surface under the pointer; anything well behind it is on the hidden face of the rack. */
    const surfaceDepth = (hits: THREE.Intersection[]) => (hits.find((h) => hitDevice([h]) != null)?.distance ?? Infinity) + 0.06;
    const portAt = (hits: THREE.Intersection[]) => {
      const reach = surfaceDepth(hits);
      return hits.filter((h) => h.distance < reach).map(hitPort).find((p) => p != null) ?? null;
    };
    const portText = (dev: string, port: number) => {
      const id = adaptedRef.current?.ifaceByDevPort.get(`${dev}:${port}`), node = topoDataRef.current?.nodes.find((n) => n.id === dev);
      return `${node?.name ?? 'device'} ${node?.interfaces.find((i) => i.id === id)?.name ?? `port ${port + 1}`}`;
    };
    /** The cable under the pointer, if nothing of a device is nearer. */
    const hitCable = (hits: THREE.Intersection[]): CableMeta | null => {
      const jacket = hits.find((h) => h.object.userData?.link !== undefined);
      if (!jacket || jacket.distance >= surfaceDepth(hits) - 0.06) return null;
      const cords = jacket.object.userData.cords as { to: number; meta: CableMeta }[] | undefined;
      return cords?.find((c) => (jacket.faceIndex ?? 0) * 3 < c.to)?.meta ?? (jacket.object.userData.link as CableMeta);
    };
    /** What is under the pointer, in words. */
    const describe = (e: PointerEvent, hits = raycastFromEvent(e)): string | null => {
      if (mode === 'adddev') {
        const slot = unitAt(e);
        return slot && `U${slot.u}: ${slot.taken ? `taken by ${nodeName(slot.taken)}` : 'free, click to add a device here'}`;
      }
      const cable = hitCable(hits), port = cable ? null : portAt(hits), dev = cable || port ? null : hitDevice(hits), def = dev ? builtRef.current?.registry.devices[dev]?.def : undefined;
      if (cable) return cableText(cable, nodeName, portText);
      if (port) {
        const link = adaptedRef.current?.links.find((l) => [l.a, l.b].some(([d, p]) => d === port.dev && p === port.port)), far = link && (link.a[0] === port.dev && link.a[1] === port.port ? link.b : link.a);
        return `${portText(port.dev, port.port)}${far ? `, patched to ${portText(far[0], far[1])}` : ', free'}`;
      }
      if (def) return `${nodeName(dev!)}: ${deviceLabel(def.brand, def.model)}, U${def.u}`;
      const door = hits[0] && doorPivotOf(hits[0].object);
      return door ? 'Click to open or close' : null;
    };
    /** Front-panel button under the pointer (instanced invisible hit box), if it is the nearest thing hit. */
    const hitButton = (hits: THREE.Intersection[]): { dev: string; action: PanelButton } | null => {
      const first = hits.find((h) => h.object.name === 'button-hit-instanced' || hitPort(h) != null
        || h.object.userData?.dev !== undefined || instancedDev(h) != null);
      if (!first || first.object.name !== 'button-hit-instanced' || first.instanceId == null) return null;
      const map = first.object.userData.btnMap as { dev: string; action: PanelButton }[] | undefined;
      return map?.[first.instanceId] ?? null;
    };
    /** -48 V breaker under the pointer, if no cover, cable or other unit is in front of it. */
    const hitBreaker = (hits: THREE.Intersection[]): BreakerHandle | null => {
      const first = hits.find((h) => h.object.name === 'breaker-hit-instanced' || h.object.name === 'button-hit-instanced' || h.object.userData?.link !== undefined
        || doorPivotOf(h.object)?.userData.lid || hitPort(h) != null || h.object.userData?.dev !== undefined || instancedDev(h) != null);
      return first?.object.name === 'breaker-hit-instanced' && first.instanceId != null ? (first.object.userData.breakers as BreakerHandle[])[first.instanceId] ?? null : null;
    };
    const raycastFromEvent = (e: PointerEvent) => {
      const r = canvas.getBoundingClientRect();
      const ndc = new THREE.Vector2(
        ((e.clientX - r.left) / r.width) * 2 - 1,
        -((e.clientY - r.top) / r.height) * 2 + 1,
      );
      ray.setFromCamera(ndc, cam);
      ray.near = cam.near; // what the view cuts away cannot be clicked either
      return ray.intersectObjects([builtRef.current!.root], true).filter((h) => renderer.clippingPlanes.every((p) => p.distanceToPoint(h.point) >= 0));
    };

    const pointerNdc = (e: PointerEvent) => {
      const r = canvas.getBoundingClientRect();
      return new THREE.Vector2(
        ((e.clientX - r.left) / r.width) * 2 - 1,
        -((e.clientY - r.top) / r.height) * 2 + 1,
      );
    };
    const pointerOnPortPlane = (e: PointerEvent, z: number): THREE.Vector3 | null => {
      ray.setFromCamera(pointerNdc(e), cam);
      const plane = new THREE.Plane(new THREE.Vector3(0, 0, 1), -z);
      return ray.ray.intersectPlane(plane, new THREE.Vector3());
    };

    const ifaceById = new Map(
      (topoQ.data?.nodes ?? []).flatMap((node) =>
        node.interfaces.map((iface) => [iface.id, iface] as const)),
    );
    const cableById = new Map<string, CableModel>(
      (topoQ.data?.cables ?? []).map((cable): [string, CableModel] => [cable.id, cable]),
    );
    const linkById = new Map((topoQ.data?.links ?? []).map((link) => [link.id, link]));

    /** The connector is at the same world point as its port. Screen-space
     *  proximity picks it reliably even when the small GLB plug is behind a
     *  cage lip; cable endpoints have no extra picks-only meshes. */
    const cableEndAtPointer = (e: PointerEvent): { source: CableEndSource; point: THREE.Vector3 } | null => {
      const built = builtRef.current;
      if (!built || !adapted) return null;
      const r = canvas.getBoundingClientRect();
      const hits = raycastFromEvent(e);
      const under = portAt(hits), reach = surfaceDepth(hits); // a free port next to a patched one is itself, not the neighbour's plug
      let best: { source: CableEndSource; point: THREE.Vector3; distance: number } | null = null;
      for (const [cableIndex, entry] of built.registry.cables.entries()) {
        const cableId = adapted.cableIds[cableIndex];
        if (!cableId || !entry.meta.ends) continue;
        const linkDef = adapted.links[cableIndex];
        const cable = cableById.get(cableId);
        const link = cable ? linkById.get(cable.link_id) : undefined;
        if (!linkDef || !cable || !link) continue;
        for (const [endIndex, end] of entry.meta.ends.entries()) {
          if (!end) continue;
          if (under && (under.dev !== end.dev || under.port !== end.port)) continue;
          const point = devicePortWorld(built.registry, end.dev, end.port);
          if (!point || point.clone().sub(ray.ray.origin).dot(ray.ray.direction) > reach) continue;
          const projected = point.clone().project(cam);
          const sx = ((projected.x + 1) / 2) * r.width + r.left;
          const sy = ((1 - projected.y) / 2) * r.height + r.top;
          const distance = Math.hypot(e.clientX - sx, e.clientY - sy);
          if (distance > 13 || (best && distance >= best.distance)) continue;
          const sourceEnd = endIndex as 0 | 1;
          const fixed = sourceEnd === 0 ? linkDef.b : linkDef.a;
          const ifaceId = sourceEnd === 0 ? link.a_iface : link.b_iface;
          const fixedIfaceId = sourceEnd === 0 ? link.b_iface : link.a_iface;
          best = {
            point,
            distance,
            source: {
              cableId,
              linkId: link.id,
              end: sourceEnd,
              devId: end.dev,
              port: end.port,
              fixedDevId: fixed[0],
              fixedPort: fixed[1],
              ifaceId,
              fixedIfaceId,
              media: cable.media,
            },
          };
        }
      }
      return best ? { source: best.source, point: best.point } : null;
    };

    const targetAtPointer = (e: PointerEvent, source: CableEndSource): {
      target: ConnectorTarget;
      verdict: ReturnType<typeof connectorTargetVerdict>;
      point: THREE.Vector3;
    } | null => {
      const built = builtRef.current;
      if (!built) return null;
      const hit = portAt(raycastFromEvent(e));
      if (!hit) return null;
      const ifaceId = adapted?.ifaceByDevPort.get(`${hit.dev}:${hit.port}`);
      if (!ifaceId) {
        const point = devicePortWorld(built.registry, hit.dev, hit.port);
        if (!point) return null;
        return {
          target: { devId: hit.dev, port: hit.port, ifaceId: '' },
          verdict: missingConnectorVerdict('This connector has no cabled interface'),
          point,
        };
      }
      const targetPort = ifaceById.get(ifaceId);
      const fixedPort = ifaceById.get(source.fixedIfaceId);
      const point = devicePortWorld(built.registry, hit.dev, hit.port);
      if (!targetPort || !point) return null;
      const occupiedByOtherLink = (
        targetPort.peer_link_id != null && targetPort.peer_link_id !== source.linkId
      ) || (topoQ.data?.links ?? []).some((link) =>
        link.id !== source.linkId && (link.a_iface === ifaceId || link.b_iface === ifaceId));
      return {
        target: { devId: hit.dev, port: hit.port, ifaceId },
        verdict: connectorTargetVerdict({ source, target: targetPort, fixedPort, occupiedByOtherLink }),
        point,
      };
    };

    const connectorRing = new THREE.Mesh(
      new THREE.TorusGeometry(0.017, 0.0026, 8, 24),
      new THREE.MeshBasicMaterial({
        color: 0x67e8f9, transparent: true, opacity: 0.95,
        depthTest: false, depthWrite: false,
      }),
    );
    connectorRing.name = 'cable-connector-highlight';
    connectorRing.renderOrder = 1001;
    connectorRing.visible = false;
    const overlay = overlayRef.current;
    overlay.add(connectorRing, markersRef.current.group);
    const connectorMat = connectorRing.material as THREE.MeshBasicMaterial;
    const cameraZSign = Math.sign(cam.position.z) || 1;
    const showConnector = (point: THREE.Vector3, color: number) => {
      connectorRing.position.copy(point);
      connectorRing.position.z += cameraZSign * 0.006;
      connectorMat.color.setHex(color);
      connectorRing.visible = true;
      requestOverlay();
    };
    const hideConnector = () => {
      if (!connectorRing.visible) return;
      connectorRing.visible = false;
      requestOverlay();
    };

    let hiddenCable: CableEntry | null = null;
    let looseCable: THREE.Mesh | null = null;
    const looseMaterial = new THREE.MeshBasicMaterial({
      color: 0x67e8f9, transparent: true, opacity: 0.92,
      depthTest: false, depthWrite: false,
    });
    const hideOriginalCable = (entry: CableEntry) => {
      if (hiddenCable) restoreOriginalCable();
      hiddenCable = entry;
      for (const object of [entry.mesh, ...entry.parts, ...entry.serviceLoops]) object.visible = false;
      requestHold();
    };
    const restoreOriginalCable = () => {
      if (!hiddenCable) return;
      for (const object of [hiddenCable.mesh, ...hiddenCable.parts, ...hiddenCable.serviceLoops]) object.visible = true;
      hiddenCable = null;
      requestHold();
    };
    const clearLooseCable = () => {
      if (!looseCable) return;
      overlay.remove(looseCable);
      looseCable.geometry.dispose();
      looseCable = null;
    };
    const showLooseCable = (source: CableEndSource, fixed: THREE.Vector3, pointer: THREE.Vector3) => {
      const entry = builtRef.current?.registry.cables.find((_cable, index) =>
        adapted?.cableIds[index] === source.cableId);
      if (!entry) return;
      if (!hiddenCable) {
        hideOriginalCable(entry);
        looseMaterial.color.setHex(MEDIA[entry.mediaKey]?.jacket ?? 0x67e8f9);
      }
      clearLooseCable();
      const mid = fixed.clone().lerp(pointer, 0.5);
      mid.z += cameraZSign * Math.max(0.035, fixed.distanceTo(pointer) * 0.12);
      const curve = new THREE.CatmullRomCurve3([fixed, mid, pointer], false, 'centripetal');
      looseCable = new THREE.Mesh(
        new THREE.TubeGeometry(curve, 32, Math.max(0.0025, entry.radiusM), 6, false),
        looseMaterial,
      );
      looseCable.name = 'cable-loose-end-preview';
      looseCable.renderOrder = 1000;
      overlay.add(looseCable);
      requestOverlay();
    };
    /** Pointer position in the rack plane: the first mesh hit, or (empty rack interior has no mesh to hit) the mid-depth
     *  plane. Without the fallback a drop between the rails read as "Drop on a rack" / cancelled (RC18 F-04). */
    const dropPoint = (e: PointerEvent): THREE.Vector3 | null =>
      raycastFromEvent(e)[0]?.point ?? pointerOnPortPlane(e, 0);
    /** The rack unit under the pointer when a device is being added. */
    const unitAt = (e: PointerEvent): { u: number; taken?: string } | null => {
      const at = dropPoint(e), rack = at && racksInRow().sort((p, q) => Math.abs(at.x - p.x) - Math.abs(at.x - q.x))[0], u = at ? Math.floor((at.y - 0.055) / U) + 1 : 0;
      const bay = rack && dragCtxRef.current.bays.find((b) => b.key === rack.key);
      if (!at || !rack || !bay || Math.abs(at.x - rack.x) >= 0.45 || u < 1 || u > (builtRef.current?.registry.racks[rack.key]?.spec.u ?? 0)) return null;
      return { u, taken: bay.devices.find((d) => u >= d.u && u < d.u + d.h)?.id };
    };
    const resetCableVisual = () => {
      clearLooseCable();
      restoreOriginalCable();
      hideConnector();
    };

    /** Drop the ghost preview mesh, if the current gesture ever grew one
     *  (a plain click never does — see the `moved` threshold below). */
    const clearGhost = () => {
      const g = dragRef.current?.ghost;
      if (!g) return;
      overlay.remove(g);
      requestOverlay();
      g.geometry.dispose();
      (g.material as THREE.Material).dispose();
      dragRef.current!.ghost = null;
    };

    const ensureGhost = () => {
      const cand = dragRef.current;
      if (!cand || cand.ghost) return cand?.ghost ?? null;
      const ghost = new THREE.Mesh(
        new THREE.BoxGeometry(0.46, cand.span * U - 0.0015, 0.02),
        new THREE.MeshBasicMaterial({ color: 0x22c55e, transparent: true, opacity: 0.5, depthTest: false }),
      );
      ghost.name = 'device-move-ghost';
      ghost.visible = false;
      ghost.renderOrder = 999;
      overlay.add(ghost);
      cand.ghost = ghost;
      return ghost;
    };

    const updateDeviceAtPointer = (e: PointerEvent) => {
      const cand = dragRef.current;
      const built = builtRef.current;
      if (!cand || !built) return;
      if (!cand.moved && Math.hypot(e.clientX - cand.startX, e.clientY - cand.startY) < 4) return;
      if (!cand.moved) beginInteraction('rack');
      cand.moved = true;
      const ghost = ensureGhost();
      if (!ghost) return;
      const pt = dropPoint(e);
      const rackXs = racksInRow();
      const target = pt ? resolveDropTarget(rackXs, { x: pt.x, y: pt.y }) : null;
      cand.target = target;
      if (!target) {
        ghost.visible = false;
        const r = canvas.getBoundingClientRect();
        setDragHint({ x: e.clientX - r.left, y: e.clientY - r.top, text: 'Drop on a rack · Esc cancels', tone: 'neutral' });
        setStatus('Release inside a rack to move, Esc to cancel');
        requestOverlay();
        return;
      }
      const { bays: curBays, viewRacks: curRacks, rackLabel: curLabel } = dragCtxRef.current;
      const rackObj = curRacks.find((rack) => rack.id === target.rackKey);
      const ruHeight = rackObj?.ru_height ?? 42;
      const verdict = placementVerdict(
        curBays,
        target.rackKey,
        target.ru,
        cand.span,
        ruHeight,
        cand.source === 'scene' ? cand.devId : undefined,
        cand.formFactor,
        cand.weightKg,
      );
      const rackEntry = built.registry.racks[target.rackKey]!;
      ghost.position.set(
        rackEntry.x,
        RACK_RAIL_BASE_Y + (target.ru - 1) * U + (cand.span * U) / 2,
        rackEntry.d / 2 - 0.088 + 0.012,
      );
      (ghost.material as THREE.MeshBasicMaterial).color.setHex(!verdict.valid ? 0xef4444 : verdict.reason === 'Free' ? 0x22c55e : 0xf59e0b);
      ghost.visible = true;
      const range = `U${verdict.ruStart}${verdict.ruEnd > verdict.ruStart ? `–U${verdict.ruEnd}` : ''}`;
      const text = `${range} · ${verdict.valid && verdict.reason === 'Free' ? 'Free — release to move' : verdict.reason}`;
      const r = canvas.getBoundingClientRect();
      setDragHint({
        x: e.clientX - r.left,
        y: e.clientY - r.top,
        text,
        tone: verdict.valid ? 'ok' : 'danger',
      });
      setStatus(`${verdict.valid ? 'Release' : 'Blocked'}: ${rackObj ? curLabel(rackObj) : target.rackKey} ${range} — ${verdict.reason}`);
      requestOverlay();
    };

    const cableFixedPoint = (source: CableEndSource) => {
      const built = builtRef.current;
      return built ? devicePortWorld(built.registry, source.fixedDevId, source.fixedPort) : null;
    };

    const updateCableAtPointer = (e: PointerEvent, allowArm = true) => {
      const state = cableDragRef.current;
      if (state.phase === 'idle') return;
      const targetInfo = targetAtPointer(e, state.source);
      let next: ConnectorDragState = state;
      if (state.phase === 'armed' && allowArm) {
        next = moveConnectorDrag(state, { x: e.clientX, y: e.clientY }, targetInfo?.target ?? null, targetInfo?.verdict ?? null);
        if (next.phase === 'loose') {
          beginInteraction('rack');
          setStatus('Cable unplugged — drop on a compatible free port, or Esc to cancel');
        }
      } else if (state.phase === 'loose') {
        next = updateConnectorTarget(state, targetInfo?.target ?? null, targetInfo?.verdict ?? null);
      }
      cableDragRef.current = next;
      if (next.phase !== 'loose') return;
      const fixed = cableFixedPoint(next.source);
      if (!fixed) return;
      const pointer = targetInfo?.point
        ?? pointerOnPortPlane(e, fixed.z)
        ?? fixed.clone().add(new THREE.Vector3(0.08, 0.04, 0.04));
      showLooseCable(next.source, fixed, pointer);
      const r = canvas.getBoundingClientRect();
      if (targetInfo) {
        showConnector(
          targetInfo.point,
          next.verdict?.status === 'compatible' ? 0x22c55e : next.verdict?.status === 'original' ? 0x94a3b8 : 0xef4444,
        );
        setHoverTip({
          x: e.clientX - r.left,
          y: e.clientY - r.top,
          text: next.verdict?.reason ?? missingConnectorVerdict().reason,
          tone: next.verdict?.color === 'green' ? 'ok' : next.verdict?.color === 'red' ? 'danger' : 'neutral',
        });
      } else {
        hideConnector();
        setHoverTip({
          x: e.clientX - r.left,
          y: e.clientY - r.top,
          text: 'Loose end — drop on a port or release to cancel',
          tone: 'neutral',
        });
      }
      requestOverlay();
    };

    const vertexEvent = (e: PointerEvent) => {
      const r = canvas.getBoundingClientRect();
      return {
        inside: e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom,
        x: e.clientX - r.left,
        y: e.clientY - r.top,
        width: r.width,
        height: r.height,
      };
    };

    let autoPanFrame = 0;
    let lastPointer: PointerEvent | null = null;
    const stopAutoPan = () => {
      cancelAnimationFrame(autoPanFrame);
      autoPanFrame = 0;
      lastPointer = null;
    };
    const autoPanStep = () => {
      autoPanFrame = 0;
      const e = lastPointer;
      const pose = cameraPoseRef.current;
      if (!e || !pose || (!dragRef.current?.moved && cableDragRef.current.phase !== 'loose')) return;
      const p = vertexEvent(e);
      const edge = Math.min(54, Math.max(28, Math.min(p.width, p.height) * 0.1));
      let dx = 0, dy = 0;
      if (p.x < edge) dx = (edge - p.x) / edge * 8;
      else if (p.x > p.width - edge) dx = -(p.x - (p.width - edge)) / edge * 8;
      if (p.y < edge) dy = -(edge - p.y) / edge * 8;
      else if (p.y > p.height - edge) dy = (p.y - (p.height - edge)) / edge * 8;
      if (Math.abs(dx) + Math.abs(dy) < 0.2) return;
      const aspect = (p.width || 1) / (p.height || 1);
      applyCameraPose(panCameraByPixels(pose, dx, dy, p.width || 1, p.height || 1, aspect, view.current.elev));
      if (cableDragRef.current.phase !== 'idle') updateCableAtPointer(e, false);
      else updateDeviceAtPointer(e);
      requestRender();
      autoPanFrame = requestAnimationFrame(autoPanStep);
    };
    const scheduleAutoPan = () => {
      if (autoPanFrame || (!dragRef.current?.moved && cableDragRef.current.phase !== 'loose')) return;
      autoPanFrame = requestAnimationFrame(autoPanStep);
    };

    // The selected room unit is dragged over the floor. Only its meshes move; the saved room rebuilds the scene.
    const placeRoomItem = (item: RoomItem | RoomMount, at: { x: number; z: number; up?: number }) => {
      const hall = builtRef.current?.hall;
      if (!hall) return;
      for (const o of hall.children) {
        if (o.name === 'room-mount-' + item.id) { // it keeps its distance to the surface it hangs on
          const home = (o.userData.home ??= o.position.clone()) as THREE.Vector3;
          o.position.x = home.x + at.x - item.x; o.position.z = home.z + at.z - item.z;
          if ('up' in item && at.up !== undefined) o.position.y = home.y + at.up - item.up;
        } else if (o.name === 'room-item-' + item.id || o.userData.padFor === item.id) { o.position.x = at.x; o.position.z = at.z; }
      }
      screensRef.current?.shift(item.id, at.x - item.x, at.z - item.z);
      if (rendererRef.current) rendererRef.current.shadowMap.needsUpdate = true;
      requestRender();
    };
    const moveRoomDrag = (e: PointerEvent) => {
      const d = roomDragRef.current;
      if (!d || (!d.moved && Math.hypot(e.clientX - d.startX, e.clientY - d.startY) < 4)) return;
      d.moved = true;
      // Screen pixels to metres over the floor. In front of a unit the view is almost level, where a true floor
      // projection jumps metres for a few pixels: depth is never stretched more than twice.
      const look = cam.getWorldDirection(new THREE.Vector3()), mpp = (cam.top - cam.bottom) / cam.zoom / canvas.getBoundingClientRect().height;
      const right = new THREE.Vector3().crossVectors(look, cam.up).setY(0).normalize(), ahead = look.clone().setY(0).normalize();
      const by = right.multiplyScalar((e.clientX - d.startX) * mpp).addScaledVector(ahead, ((d.startY - e.clientY) * mpp) / (look.y > 0 ? -Math.max(0.5, look.y) : Math.max(0.5, -look.y))); // from below, up on the screen is towards the viewer
      if ('up' in d.item) {
        const wall = d.item.on === 'wall', side = ((e.clientX - d.startX) * mpp) / Math.max(0.3, Math.abs(Math.cos(Math.atan2(-look.x, -look.z) - (d.item.turn * Math.PI) / 180)));
        const along = wall ? new THREE.Vector3(Math.cos((d.item.turn * Math.PI) / 180), 0, -Math.sin((d.item.turn * Math.PI) / 180)).multiplyScalar(side) : by; // on a wall: along it, and up or down
        const to = onSurface(d.room, { ...d.item, x: d.item.x + along.x, z: d.item.z + along.z, up: wall ? d.item.up + (d.startY - e.clientY) * mpp : d.item.up });
        d.at = { x: to.x, z: to.z, up: to.up };
        d.problem = mountProblem(d.room, to);
      } else {
        d.at = draggedTo(d.item, by.x, by.z);
        d.problem = itemProblem(d.room, { ...d.item, ...d.at }, dragCtxRef.current.roomMove.roomRow());
      }
      placeRoomItem(d.item, d.at);
      const r = canvas.getBoundingClientRect();
      setDragHint({ x: e.clientX - r.left, y: e.clientY - r.top, text: d.problem ? `It ${d.problem}` : 'Drop to place · Esc cancels', tone: d.problem ? 'danger' : 'ok' });
      canvas.style.cursor = 'grabbing';
    };
    const cancelRoomDrag = () => {
      const d = roomDragRef.current;
      if (!d) return;
      if (d.moved) { placeRoomItem(d.item, d.item); setStatus('Cancelled — nothing was sent'); }
      roomDragRef.current = null;
      setDragHint(null);
      canvas.style.cursor = '';
    };

    /** Press on a device (including its ports) arms a move. Cable ends take
     *  precedence because they sit on top of a device port. */
    const onDown = (e: PointerEvent) => {
      if (dragCtxRef.current.moveDevice.isPending) return;
      const built = builtRef.current;
      if (!built) return;
      if ((e.button === 1 || e.button === 2 || (e.button === 0 && e.shiftKey)) && cameraPoseRef.current) {
        e.preventDefault();
        cancelAnimationFrame(cameraTweenRef.current);
        cameraDragRef.current = {
          pointerId: e.pointerId,
          startX: e.clientX,
          startY: e.clientY,
          startPose: { ...cameraPoseRef.current },
        };
        beginInteraction('rack');
        canvas.setPointerCapture?.(e.pointerId);
        canvas.style.cursor = 'grabbing';
        return;
      }
      if (e.button !== 0) return;
      const { room, focus, saveRoom: saving } = dragCtxRef.current.roomMove;
      const held = mode !== 'adddev' && !saving.isPending && focus ? raycastFromEvent(e)[0]?.object.userData : undefined;
      const item = room && (held?.roomItem === focus ? room.items.find((i) => i.id === focus) : held?.roomMount === focus ? room.mounts?.find((m) => m.id === focus) : undefined);
      if (room && item) {
        roomDragRef.current = { item, room, startX: e.clientX, startY: e.clientY, moved: false, at: item, problem: null };
        canvas.setPointerCapture?.(e.pointerId);
        return;
      }
      if (mode !== 'adddev') {
        const cableEnd = cableEndAtPointer(e);
        if (cableEnd) {
          e.preventDefault();
          cableDragRef.current = beginConnectorDrag(cableEnd.source, { x: e.clientX, y: e.clientY });
          canvas.setPointerCapture?.(e.pointerId);
          canvas.style.cursor = 'grabbing';
          setHoverTip(null);
          return;
        }
      }
      // a press beside the devices takes hold of the view: it moves when the pointer does, and stays a click otherwise
      const holdView = () => {
        if (!cameraPoseRef.current) return;
        cameraDragRef.current = { pointerId: e.pointerId, startX: e.clientX, startY: e.clientY, startPose: { ...cameraPoseRef.current }, click: true };
        canvas.setPointerCapture?.(e.pointerId);
      };
      if (mode === 'adddev') { holdView(); return; }
      const hits = raycastFromEvent(e);
      if (hitButton(hits) || hitBreaker(hits)) return;
      if (mode === 'cable' && portAt(hits)) return; // a port patches, the chassis still drags
      const devId = hitDevice(hits);
      if (!devId) { holdView(); return; }
      const entry = built.registry.devices[devId];
      if (!entry) return;
      dragRef.current = {
        source: 'scene', devId, span: entry.def.h,
        origin: { rackKey: entry.rackKey, ru: entry.def.u },
        startX: e.clientX, startY: e.clientY, moved: false, ghost: null, target: null,
      };
      canvas.setPointerCapture?.(e.pointerId);
    };

    trayDragStarterRef.current = (node, event) => {
      const built = builtRef.current;
      if (!built || event.button !== 0) return;
      const pack = node.device_type_id
        ? dragCtxRef.current.deviceTypesById.get(node.device_type_id)
        : undefined;
      const formFactor = pack?.physical?.form_factor;
      if (!canRackMount(formFactor)) {
        setError(`${node.name} is not rackmount hardware (${formFactor}).`);
        return;
      }
      setMode(null);
      setPick(null);
      dragRef.current = {
        source: 'tray',
        devId: node.id,
        span: pack?.physical?.ru ?? node.ru_span ?? 1,
        origin: null,
        formFactor,
        weightKg: pack?.physical?.weight_kg ?? undefined,
        startX: event.clientX,
        startY: event.clientY,
        moved: false,
        ghost: null,
        target: null,
      };
      beginInteraction('rack');
      canvas.setPointerCapture?.(event.pointerId);
      setStatus(`Drag ${node.name} onto a rack U`);
    };

    let describing = 0;
    const onMove = (e: PointerEvent) => {
      window.clearTimeout(describing);
      const cameraDrag = cameraDragRef.current;
      if (cameraDrag && e.buttons === 0) { // the button was let go outside the window
        cameraDragRef.current = null;
        endInteraction('rack');
        canvas.style.cursor = '';
        return;
      }
      if (cameraDrag) {
        e.preventDefault();
        const host = hostRef.current;
        if (!host || (cameraDrag.click && Math.hypot(e.clientX - cameraDrag.startX, e.clientY - cameraDrag.startY) < 5)) return;
        if (cameraDrag.click) {
          cameraDrag.click = false;
          beginInteraction('rack');
          cancelAnimationFrame(cameraTweenRef.current);
          canvas.style.cursor = 'grabbing';
        }
        const aspect = (host.clientWidth || 1) / (host.clientHeight || 1);
        panTo(panCameraByPixels(
          cameraDrag.startPose,
          e.clientX - cameraDrag.startX,
          e.clientY - cameraDrag.startY,
          host.clientWidth || 1,
          host.clientHeight || 1,
          aspect,
          view.current.elev,
        ));
        return;
      }
      if (roomDragRef.current) { moveRoomDrag(e); return; }
      const active = dragRef.current || cableDragRef.current.phase !== 'idle';
      if (!active && e.target !== canvas) { setHoverTip(null); return; }
      lastPointer = e;
      if (cableDragRef.current.phase !== 'idle') {
        updateCableAtPointer(e);
        scheduleAutoPan();
        return;
      }
      if (dragRef.current) {
        updateDeviceAtPointer(e);
        scheduleAutoPan();
        return;
      }
      const built = builtRef.current;
      if (!built) return;
      if (mode !== 'adddev') {
        const cableEnd = cableEndAtPointer(e);
        if (cableEnd) {
          showConnector(cableEnd.point, 0x67e8f9);
          canvas.style.cursor = 'grab';
          const r = canvas.getBoundingClientRect();
          setHoverTip({
            x: e.clientX - r.left,
            y: e.clientY - r.top,
            text: 'Drag this connector to unplug it',
            tone: 'neutral',
          });
          return;
        }
      }
      hideConnector();
      const hover = mode === null ? raycastFromEvent(e) : [];
      const btn = mode === null ? hitButton(hover) : null, breaker = mode === null && !btn ? hitBreaker(hover) : null, focus = dragCtxRef.current.roomMove.focus;
      canvas.style.cursor = btn || breaker ? 'pointer' : focus && (hover[0]?.object.userData.roomItem ?? hover[0]?.object.userData.roomMount) === focus ? 'grab' : '';
      const r = canvas.getBoundingClientRect();
      const tip = (text: string | null) => setHoverTip(text ? { x: e.clientX - r.left, y: e.clientY - r.top, text } : null);
      if (btn || breaker) tip(btn ? BUTTON_LABEL[btn.action] ?? btn.action : breakerText(breaker!));
      else describing = window.setTimeout(() => tip(describe(e, mode === null ? hover : undefined)), 120); // once the pointer rests: naming a thing costs a search through the topology
    };

    /** Cancel an in-flight drag with zero requests sent — used for Escape
     *  and a pointercancel (e.g. a touch gesture interrupted mid-drag). */
    const cancelDrag = () => {
      cancelRoomDrag();
      const hadDrag = !!dragRef.current;
      clearGhost();
      dragRef.current = null;
      setDragHint(null);
      if (hadDrag) setStatus('Cancelled — nothing was sent');
    };

    /** The row a rack stands in becomes the one in front of the viewer. */
    const showRowOf = (rackKey: string) => {
      const built = builtRef.current, row = built?.rows?.[built.registry.racks[rackKey]?.row ?? 0]?.id;
      if (!row) return;
      view.current.row = row;
      setRowId(row);
    };
    const focusDevice = (devId: string) => {
      const device = builtRef.current?.registry.devices[devId];
      if (!device) return;
      if (hardwareRef.current.open) { // the panel works on devices, not on their ports
        view.current.focusRack = device.rackKey;
        showRowOf(device.rackKey);
        view.current.focusY = 0.055 + (device.def.u - 1 + device.def.h / 2) * U;
        selectDevice(devId);
        return;
      }
      view.current.focusRack = device.rackKey;
      showRowOf(device.rackKey);
      view.current.focusY = 0.055 + (device.def.u - 1 + device.def.h / 2) * U;
      view.current.zoomed = true;
      selectDevice(devId);
      // Server NICs are on the rear I/O panel: turn the rack so the ports to cable are the ones on screen. Who looks at the back of a unit
      // with its ports in front wants to see that back, though: the view stays.
      const port = device.portRefs[0];
      const portFace = port && port.z < device.faceZ - 0.05 ? 'back' : 'front';
      const atBack = face === 'back' && portFace === 'front';
      if (!atBack) setMode('cable');
      if (port && portFace !== face && !atBack) {
        setFace(portFace);
        setStatus(`${deviceLabel(device.def.brand, device.def.model)}: ports are on the ${portFace}, view turned`);
      }
      tweenCamera();
    };

    const onUp = (e: PointerEvent) => {
      const ownsPointer = !!cameraDragRef.current
        || cableDragRef.current.phase !== 'idle'
        || dragRef.current != null
        || roomDragRef.current != null
        || e.target === canvas;
      if (!ownsPointer) return;
      stopAutoPan();
      const held = cameraDragRef.current;
      cameraDragRef.current = null;
      if (held && !held.click) {
        endInteraction('rack');
        if (canvas.hasPointerCapture?.(e.pointerId)) canvas.releasePointerCapture(e.pointerId);
        canvas.style.cursor = '';
        return;
      }
      endInteraction('rack');
      const d = roomDragRef.current;
      if (d) {
        moveRoomDrag(e);
        roomDragRef.current = null;
        if (canvas.hasPointerCapture?.(e.pointerId)) canvas.releasePointerCapture(e.pointerId);
        if (d.moved) {
          setDragHint(null);
          canvas.style.cursor = '';
          const back = () => placeRoomItem(d.item, d.item);
          const { siteId, saveRoom: save } = dragCtxRef.current.roomMove;
          if (d.problem || !siteId) { back(); setStatus(`It ${d.problem}: back where it was`); }
          else if (d.at.x !== d.item.x || d.at.z !== d.item.z || ('up' in d.item && d.at.up !== d.item.up)) {
            save.mutate({ siteId, room: 'up' in d.item ? { ...d.room, mounts: d.room.mounts!.map((m) => (m.id === d.item.id ? { ...m, ...d.at } : m)) }
              : { ...d.room, items: d.room.items.map((i) => (i.id === d.item.id ? { ...i, ...d.at } : i)) } }, { onError: back });
            setStatus('up' in d.item && d.item.on === 'wall' ? `Moved, now ${d.at.up} m up the wall` : `Moved to ${d.at.x} m left/right, ${d.at.z} m back/front`);
          } else back();
          return;
        }
        // not moved: a plain click, handled below like any other
      }
      const cableStateBeforeDrop = cableDragRef.current;
      if (cableStateBeforeDrop.phase !== 'idle') {
        let cableState: ConnectorDragState = cableStateBeforeDrop;
        if (cableState.phase === 'armed') {
          const targetInfo = targetAtPointer(e, cableState.source);
          cableState = moveConnectorDrag(
            cableState,
            { x: e.clientX, y: e.clientY },
            targetInfo?.target ?? null,
            targetInfo?.verdict ?? null,
          );
        } else {
          const targetInfo = targetAtPointer(e, cableState.source);
          cableState = updateConnectorTarget(cableState, targetInfo?.target ?? null, targetInfo?.verdict ?? null);
        }
        const action = finishConnectorDrag(cableState);
        cableDragRef.current = cancelConnectorDrag();
        resetCableVisual();
        setHoverTip(null);
        setDragHint(null);
        canvas.style.cursor = '';
        if (canvas.hasPointerCapture?.(e.pointerId)) canvas.releasePointerCapture(e.pointerId);
        if (action.action === 'plug') {
          const built = builtRef.current;
          const fixedPoint = devicePortWorld(built!.registry, action.source.fixedDevId, action.source.fixedPort);
          const targetPoint = built ? devicePortWorld(built.registry, action.target.devId, action.target.port) : null;
          const lengthM = stockLength(fixedPoint && targetPoint ? fixedPoint.distanceTo(targetPoint) : 1);
          void rePortPhysicalCable(action.source.ifaceId, action.target.ifaceId, lengthM);
        } else if (cableState.phase === 'loose') {
          setStatus('Cable move cancelled — snapped back, nothing was sent');
        } else {
          setStatus('Cable end picked up and released — nothing was sent');
        }
        return;
      }
      const cand = dragRef.current;
      if (cand && !cand.moved && cand.source === 'tray') {
        dragRef.current = null;
        setDragHint(null);
        canvas.style.cursor = '';
        if (canvas.hasPointerCapture?.(e.pointerId)) canvas.releasePointerCapture(e.pointerId);
        return;
      }
      if (cand?.moved) {
        updateDeviceAtPointer(e);
        clearGhost();
        dragRef.current = null;
        setDragHint(null);
        canvas.style.cursor = '';
        if (canvas.hasPointerCapture?.(e.pointerId)) canvas.releasePointerCapture(e.pointerId);
        const { bays: curBays, viewRacks: curRacks, moveDevice: curMove } = dragCtxRef.current;
        const ruHeightByRack = Object.fromEntries(curRacks.map((r) => [r.id, r.ru_height || 42]));
        if (cand.source === 'scene' && cand.origin) {
          const decision = dropDecision(cand.target, cand.span, ruHeightByRack, curBays, cand.origin, cand.devId);
          if (decision.commit) {
            curMove.mutate({ nodeId: cand.devId, rackId: decision.rackId, ruStart: decision.ruStart, ruSpan: cand.span });
          } else {
            setStatus('Cancelled — nothing was sent');
          }
        } else {
          const rackObj = cand.target ? curRacks.find((rack) => rack.id === cand.target!.rackKey) : undefined;
          const verdict = cand.target && rackObj
            ? placementVerdict(curBays, cand.target.rackKey, cand.target.ru, cand.span, rackObj.ru_height || 42, undefined, cand.formFactor, cand.weightKg)
            : null;
          if (cand.target && verdict?.valid) {
            curMove.mutate({ nodeId: cand.devId, rackId: cand.target.rackKey, ruStart: cand.target.ru, ruSpan: cand.span });
          } else {
            setStatus(verdict?.reason ?? 'Drop cancelled — nothing was sent');
          }
        }
        return;
      }
      dragRef.current = null;

      const built = builtRef.current;
      if (!built) return;
      const hits = raycastFromEvent(e);
      if (mode === 'cable') {
        const port = portAt(hits);
        if (port) {
          handlePortPick(port.dev, port.port);
          return;
        }
        const device = hitDevice(hits);
        if (device) {
          focusDevice(device);
          return;
        }
        setStatus('Cable Mode: click a port, not the chassis');
        return;
      }
      if (mode === 'adddev') {
        const any = dropPoint(e);
        if (!any) return;
        let best: string | null = null, bd = Infinity;
        for (const rk of racksInRow()) {
          const dx = Math.abs(any.x - rk.x);
          if (dx < bd) { bd = dx; best = rk.key; }
        }
        if (best && bd < 0.45) {
          const r = canvas.getBoundingClientRect();
          handleAddDevice(best, any.y, { x: e.clientX - r.left, y: e.clientY - r.top });
        }
        return;
      }
      const button = hitButton(hits);
      if (button) { requestPanelAction(button.dev, button.action); return; }
      const breaker = hitBreaker(hits);
      if (breaker) { setHoverTip(null); requestBreaker(breaker); return; }
      const devId = hitDevice(hits);
      // a cable lies in front of the units: the click is meant for it when nothing of a device is nearer
      const jacket = hits.find((h) => (h.object.userData?.link as CableMeta | undefined)?.ends);
      const cur = adaptedRef.current;
      const cableAt = jacket && jacket.distance < surfaceDepth(hits) - 0.06 && cur ? cur.links.findIndex((l) => sameEnds((jacket.object.userData.link as CableMeta).ends, l)) : -1;
      if (cableAt >= 0) {
        selectDevice(null);
        setSelCable(cur!.cableIds[cableAt]!);
        return;
      }
      setSelCable(null);
      const lead = hitCable(hits);
      if (lead?.power) { selectDevice(null); setStatus(cableText(lead, nodeName, portText)); return; }
      const hanging = hits[0]?.object.userData.roomMount as string | undefined;
      if (hanging) { // on the ceiling or a wall: its place is in the room panel
        selectDevice(null);
        setRoomOpen(true);
        setEnclosuresOpen(false);
        setHardwareOpen(false);
        setRoomFocus(hanging);
        return;
      }
      const cabinet = hits.find((h) => h.object.userData?.roomItem !== undefined);
      const enclosure = hits.find((h) => doorPivotOf(h.object) != null || h.object.name.startsWith('rack-') || h.object.parent?.name.startsWith('rack-'));
      if (cabinet && cabinet.distance < Math.min(surfaceDepth(hits) - 0.06, enclosure?.distance ?? Infinity)) {
        selectDevice(null);
        setRoomOpen(true);
        setEnclosuresOpen(false);
        setHardwareOpen(false);
        setRoomFocus(cabinet.object.userData.roomItem as string);
        return;
      }
      if (view.current.room && enclosure && enclosure.distance < surfaceDepth(hits) - 0.06) {
        const inDevice = hitDevice([enclosure]);
        const key = inDevice ? built.registry.devices[inDevice]?.rackKey : Object.entries(built.registry.racks).find(([, r]) => { for (let o: THREE.Object3D | null = enclosure.object; o; o = o.parent) if (o === r.group) return true; return false; })?.[0];
        if (key) showRowOf(key);
        setRoomFocus(null);
        setRoomOpen(false); // from the floor plan to the front of the racks
        setStatus('Front of the racks. Open Room again for the floor plan');
        return;
      }
      const lid = hits[0] && doorPivotOf(hits[0].object);
      if (lid?.userData.lid) { // front cover of a unit: up or down
        toggleDoor(lid);
        if (rendererRef.current) rendererRef.current.shadowMap.needsUpdate = true;
        requestRender();
        return;
      }
      if (devId) {
        const at = hardwareRef.current.open && devId === currentSelNode.current?.id ? hits.find((h) => hitDevice([h]) === devId)?.point : undefined;
        const picked = at && bayAt(hardwareRef.current.bays, at, Math.cos(view.current.az) < 0 ? -1 : 1);
        if (picked) { setBay({ kind: 'slot', id: picked.slotId }); return; }
        focusDevice(devId);
        return;
      }
      // Blender rack shells: a click on a door (no device behind the hit) opens / shuts that door.
      const doorHit = hits.map((h) => doorPivotOf(h.object)).find((p) => p != null);
      if (doorHit) {
        toggleDoor(doorHit, built.registry);
        if (rendererRef.current) rendererRef.current.shadowMap.needsUpdate = true;
        requestRender();
        return;
      }

      // No device under the click — an unplaced tray selection (no mesh of
      // its own to drag) places on a plain click instead (NG-PH3D P3 flow,
      // now click-to-place since the rack/RU dropdown it used is gone).
      const clickPt = dropPoint(e);
      if (currentSelNode.current && currentSelNode.current.rack_id == null && clickPt) {
        const rackXs = racksInRow();
        const target = resolveDropTarget(rackXs, { x: clickPt.x, y: clickPt.y });
        const { bays: curBays, viewRacks: curRacks, moveDevice: curMove, deviceTypesById: curTypes } = dragCtxRef.current;
        const rackObj = target ? curRacks.find((r) => r.id === target.rackKey) : undefined;
        const span = currentSelNode.current.ru_span ?? 1;
        const dt = currentSelNode.current.device_type_id
          ? curTypes.get(currentSelNode.current.device_type_id)
          : undefined;
        const formFactor = dt?.physical?.form_factor;
        // Reject early, with a message naming *why* (QA: a silent no-op drop
        // reads as a bug, not a rule) — a pole/wall/strand/ceiling device
        // must never "succeed" into a 19" rack slot.
        if (!canRackMount(formFactor)) {
          setStatus(`${currentSelNode.current.name} is not a rackmount device (${formFactor}) — it cannot be racked`);
          return;
        }
        if (target && rackObj && canPlaceDevice(curBays, target.rackKey, target.ru, span, rackObj.ru_height ?? 42)) {
          setStatus(`Placing ${currentSelNode.current.name} at U${target.ru}…`);
          curMove.mutate({ nodeId: currentSelNode.current.id, rackId: target.rackKey, ruStart: target.ru, ruSpan: span });
          return;
        }
        setStatus(target ? 'This U is taken or outside the rack, pick another U' : 'Click inside a rack to place it');
        return;
      }
      selectDevice(null);
    };

    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const editing = target?.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target?.tagName ?? '');
      const zoomFactor = editing ? null : plantZoomFactor(e);
      if (!e.ctrlKey && !e.metaKey && !e.altKey && zoomFactor != null) {
        e.preventDefault();
        zoomCameraAt({ x: 0, y: 0 }, zoomFactor);
        return;
      }
      const step = editing || e.ctrlKey || e.metaKey || e.altKey || !canvas.isConnected || (target && target !== document.body && target !== canvas) ? undefined : PAN_KEYS[e.key];
      if (step && cameraPoseRef.current) {
        e.preventDefault();
        cancelAnimationFrame(cameraTweenRef.current);
        const r = canvas.getBoundingClientRect();
        panTo(panCameraByPixels(cameraPoseRef.current, step[0] * r.width, step[1] * r.height, r.width, r.height, r.width / Math.max(1, r.height), view.current.elev));
        return;
      }
      if (e.key === 'Escape') {
        const idle = mode !== 'adddev' && !pick && !dragRef.current && !roomDragRef.current && cableDragRef.current.phase === 'idle';
        if (idle && view.current.zoomed) { // a step back from the device to the whole row, on the side it was seen from
          view.current.zoomed = false;
          view.current.focusRack = '';
          view.current.focusY = null;
          selectDevice(null);
          tweenCamera();
        }
        stopAutoPan();
        endInteraction('rack');
        cableDragRef.current = cancelConnectorDrag();
        resetCableVisual();
        cancelDrag();
        setHoverTip(null);
        setMode(null);
        setPick(null);
        setRoomFocus(null);
      }
    };
    const onCancel = () => {
      stopAutoPan();
      cameraDragRef.current = null;
      canvas.style.cursor = '';
      endInteraction('rack');
      cableDragRef.current = cancelConnectorDrag();
      resetCableVisual();
      cancelDrag();
      setHoverTip(null);
      requestRender();
    };
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      window.clearTimeout(describing);
      setHoverTip(null);
      const r = canvas.getBoundingClientRect();
      zoomCameraAt({
        x: ((e.clientX - r.left) / Math.max(1, r.width)) * 2 - 1,
        y: -((e.clientY - r.top) / Math.max(1, r.height)) * 2 + 1,
      }, e.deltaY > 0 ? 1.1 : 0.9);
    };
    const onContextMenu = (e: MouseEvent) => e.preventDefault();

    canvas.addEventListener('pointerdown', onDown);
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onCancel);
    canvas.addEventListener('wheel', onWheel, { passive: false });
    canvas.addEventListener('contextmenu', onContextMenu);
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.clearTimeout(describing);
      stopAutoPan();
      canvas.removeEventListener('pointerdown', onDown);
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onCancel);
      canvas.removeEventListener('wheel', onWheel);
      canvas.removeEventListener('contextmenu', onContextMenu);
      window.removeEventListener('keydown', onKeyDown);
      trayDragStarterRef.current = null;
      endInteraction('rack');
      clearGhost();
      resetCableVisual();
      overlay.remove(connectorRing);
      connectorRing.geometry.dispose();
      connectorMat.dispose();
      looseMaterial.dispose();
    };
  }, [mode, pick, face, handlePortPick, handleAddDevice, selectDevice, adapted, rePortPhysicalCable, requestPanelAction, requestRender, requestOverlay, requestHold, applyCameraPose, panTo, zoomCameraAt, tweenCamera]);

  /* ─── live front-panel state (LEDs / screens): subscribe to the devices drawn in detail ─────────────────────── */
  useEffect(() => {
    const built = builtRef.current;
    if (!built || !projectId) return;
    const src = createPanelSource(projectId, (id) => built.registry.instancer.ifnamesOf(id));
    panelSourceRef.current = src;
    const stop = startPanelFeed(built.registry.instancer, src, requestHold);
    return () => { stop(); panelSourceRef.current = null; };
  }, [adapted, links, assetsLoaded, projectId, requestHold]);

  const toggleMode = (id: Exclude<Mode, null>) => {
    setPick(null);
    setMode((prev) => {
      const on = prev !== id;
      setStatus(on
        ? id === 'cable' ? 'Cable Mode: pick two ports' : 'Add device: pick an empty U'
        : 'Click a device in the scene');
      return on ? id : null;
    });
  };

  const deviceCount = bays.reduce((n, b) => n + b.devices.length, 0);
  // NG-PH3D P4: no WebGL, no scene — a black/blank canvas here would look
  // like a crash. Say so plainly (there is no 2D fallback panel anymore).
  if (webglError) {
    return (
      <div className="absolute inset-0 flex flex-col">
        <div className="relative min-h-0 flex-1">
          <WorkspaceEmptyState
            icon={AlertTriangle}
            title="3D view unavailable"
            hint="This browser doesn't support WebGL, which the physical plant view requires. Try a different browser or enable hardware acceleration."
          />
        </div>
      </div>
    );
  }

  return (
    <div className="absolute inset-0 overflow-hidden bg-surface">
      {/* Canvas first, matching Topology and Maps. Controls float above it
          instead of consuming four full-width rows and shrinking the scene. */}
      <div ref={hostRef} className="absolute inset-0" />

      {topoQ.isSuccess && viewRackIds.length === 0 && (
        // Centre in the space right of the left toolbar column (136 + 300 + 12 px), not behind it (RC12 UI-06).
        <div className="absolute inset-y-0 left-[448px] right-0">
          <WorkspaceEmptyState
            icon={Server}
            title="No racks yet"
            hint={racks.length > 0
              ? 'This site has no racks yet — create one with the toolbar on the left, or switch Site to see another one’s racks.'
              : 'Create a rack using the toolbar on the left — placed devices render as RU-accurate 3D blocks.'}
          />
        </div>
      )}

      {(topoQ.isPending || (loadingModels && bays.length > 0)) && (
        <div role="status" className="glass pointer-events-none absolute left-1/2 top-1/2 z-10 flex -translate-x-1/2 -translate-y-1/2 items-center gap-2 rounded-xl px-4 py-2.5 text-xs text-fg shadow-glass">
          <Loader2 className="size-4 animate-spin" /> Loading the 3D view
        </div>
      )}

      <PlantToolbar
        style={{ left: toolbarLayout.left }}
        groups={[
          [
            { id: 'select', icon: MousePointer2, label: 'Select', hint: 'Click a device or cable; drag a device to move it', active: mode === null, onClick: () => { if (mode) toggleMode(mode); } },
            { id: 'add', icon: Plus, label: 'Add device', hint: 'Pick an empty U in a rack', active: mode === 'adddev', onClick: () => toggleMode('adddev') },
            { id: 'cable', icon: Cable, label: 'Cable Mode', hint: 'Pick two ports to patch them', active: mode === 'cable', onClick: () => toggleMode('cable') },
          ],
          [
            { id: 'racks', icon: Server, label: 'Racks', hint: 'New rack, new site, auto-rack', badge: unplaced.length || undefined, flyout: (
              <>
                <input
                  ref={newRackNameRef}
                  value={newRackName}
                  onChange={(e) => setNewRackName(e.target.value)}
                  placeholder="New rack name"
                  aria-label="New rack name"
                  className="w-full rounded-md border border-fg/15 bg-panel px-2 py-1.5 text-xs text-fg outline-none placeholder:text-fg/55 focus:border-fg/40"
                />
                <Select aria-label="Kind of rack" value={newRackKind} onChange={setNewRackKind} className="w-full"
                  options={ENCLOSURE_GROUPS.flatMap((g) => g.keys.map((key) => ({ value: key, label: `${g.label.split(/[ ,]/)[0]}: ${enclosureName(key)}` })))} />
                <p className="text-[11px] leading-snug text-fg/50">{ENCLOSURE_GROUPS.find((g) => g.keys.includes(newRackKind))?.hint}. {enclosureSize(newRackKind)}.</p>
                <div className="flex items-center gap-1.5">
                  <Select aria-label="Rack height" value={String(newRackU)} onChange={(v) => setNewRackU(Number(v))} className="min-w-0 flex-1"
                    options={RACK_SIZES.map((u) => ({ value: String(u), label: `${u}U` }))} />
                  <button type="button" disabled={createRack.isPending}
                    onClick={() => {
                      const name = newRackName.trim();
                      if (!name) {
                        setError('Enter a rack name to create a rack.');
                        newRackNameRef.current?.focus();
                        return;
                      }
                      createRack.mutate({ name, siteId: newRackSite || null, ruHeight: newRackU, kind: newRackKind });
                    }}
                    className="rounded-md border border-fg/15 px-2.5 py-1.5 text-xs text-fg hover:bg-fg/10 disabled:cursor-not-allowed disabled:opacity-40">
                    Add rack
                  </button>
                </div>
                <div className="grid gap-0.5 border-t border-fg/10 pt-1.5">
                  <FlyoutItem icon={Boxes} label={autoRackBusy && !autoRackPreview ? 'Loading…' : `Auto-rack${unplaced.length ? ` (${unplaced.length} waiting)` : ''}`}
                    disabled={autoRackBusy || viewRacks.length === 0 || unplaced.length === 0} onClick={openAutoRackPreview}
                    title={unplaced.length === 0 ? 'Every device is already racked' : "Preview the server's placement by role, RU and power/heat headroom"} />
                  <FlyoutItem icon={BookOpen} label="Look up a device" title="Device library: 3D view, size, ports and power of every device"
                    onClick={() => useUiStore.getState().openModal('deviceLibrary')} />
                  <FlyoutItem icon={Building2} label="New site on the map" title="Opens the map: click a point to place and name the new site"
                    onClick={() => {
                      useUiStore.getState().setViewMode('map');
                      // Dynamic: mapStore only otherwise loads inside the async map/rf chunks. A static import here would pull it
                      // (and its MapLibre neighbours) into the entry bundle just for this one call.
                      void import('@/store/mapStore').then(({ useMapStore }) => useMapStore.getState().setTool('site'));
                    }} />
                </div>
              </>
            ) },
            { id: 'room', icon: House, label: 'Room', hint: roomSite ? 'Walls, coolers and UPS round these racks' : 'Give these racks a site first', active: roomOpen, controls: 'plant-room-panel',
              disabled: !roomSite || !!structureSpec || viewRacks.length === 0, onClick: () => { setRoomOpen((open) => !open); setEnclosuresOpen(false); setHardwareOpen(false); } },
            { id: 'enclosure', icon: SlidersHorizontal, label: 'Enclosure', hint: 'Name, height and kind of each rack, its power and outlets; remove a rack', active: enclosuresOpen, controls: 'rack-enclosure-panel',
              disabled: viewRacks.length === 0, onClick: () => { setEnclosuresOpen((open) => !open); setHardwareOpen(false); setRoomOpen(false); } },
            { id: 'modules', icon: Boxes, label: 'Modules & power', hint: selNode ? `Modules of ${selNode.name}` : 'Select a device to manage its modules', active: hardwareOpen, controls: 'rack-hardware-panel',
              onClick: () => { setHardwareOpen((open) => !open); setEnclosuresOpen(false); setRoomOpen(false); } },
            { id: 'tidy', icon: Link2, label: looseCables.length ? `Tidy cables (${looseCables.length})` : 'Loosen cables', badge: looseCables.length || undefined,
              hint: looseCables.length ? 'Strap every loose cable: shortest side, one bundle per post, spare length coiled. Cables you placed yourself stay where they are'
                : 'Take the straps off: cables fall under their own weight until something carries them',
              disabled: dressCables.isPending || cablesShown.length === 0,
              onClick: () => dressCables.mutate(looseCables.length ? { cables: looseCables, patch: { dressing: 'auto' } }
                : { cables: cablesShown.filter((c) => (c.dressing ?? 'auto') === 'auto'), patch: { dressing: 'loose' } }) },
          ],
          [
            { id: 'front', icon: RackFrontIcon, label: 'Front', hint: 'Look at the front of the racks', active: face === 'front', onClick: () => { setBay(null); setFace('front'); } },
            { id: 'back', icon: RackBackIcon, label: 'Back', hint: 'Look at the rear: power supplies and server network ports', active: face === 'back', onClick: () => { setBay(null); setFace('back'); } },
            { id: 'view', icon: Eye, label: 'View', hint: 'Doors, labels, animation', flyout: (
              <>
                {rowIds.length > 1 && (
                  <div className="grid grid-cols-3 gap-0.5 rounded-md border border-fg/15 p-0.5" role="group" aria-label="Row of racks">
                    {rowIds.map(({ id, i }, n) => {
                      const on = rowId === id || (n === 0 && !rowIds.some((r) => r.id === rowId));
                      return (
                        <button key={id} type="button" aria-pressed={on} onClick={() => { setRowId(id); setRoomOpen(false); setRoomFocus(null); }} title={`Stand in front of row ${rowName(i).slice(4)}`}
                          className={cn('rounded px-2 py-1 text-xs', on ? 'bg-fg/15 text-fg' : 'text-fg/60 hover:text-fg')}>{rowName(i)}</button>
                      );
                    })}
                  </div>
                )}
                <div className="grid gap-0.5">
                  <FlyoutItem icon={DoorClosed} label="Doors" active={doors} onClick={() => setDoors((v) => !v)} title="Close the front mesh doors" />
                  <FlyoutItem icon={Tag} label="Label" active={labels} onClick={() => setLabels((v) => !v)} title="Show device names" />
                  {roomShape && !structureSpec && <FlyoutItem icon={Cable} label="Under floor" active={underfloor} onClick={() => setUnderfloor((v) => !v)} title="See the power cables below the raised floor: racks to UPS, transfer switch, mains and generator" />}
                  <FlyoutItem icon={Zap} label="Animate" active={anim} onClick={() => setPlantAnimate(!anim)} title="Animate fans and packets at 30 fps" />
                </div>
              </>
            ) },
            { id: 'reset', icon: RotateCcw, label: 'Reset view', hint: 'Wheel or + and - zoom. Drag beside a device, or use the arrow keys, to move the view. Esc steps back from a device', onClick: resetCamera },
          ],
        ]}
      />
      <div
        className="ng-scroll pointer-events-none absolute left-3 top-3 z-10 flex flex-wrap content-start items-start gap-2 overflow-y-auto overflow-x-hidden pr-1"
        /* the navigation rail (470 px, centred in its band) starts at half the height less 204 px: cards stay above it, side by side */
        style={{ width: 'min(calc(100% - 24px), 760px)', maxHeight: 'calc(max(136px, 50% - 204px) - 24px)' }}
      >
        {/* Site being viewed: every rack in it renders, no manual per-rack picking (permintaan Surya). */}
        <div className="glass-strong pointer-events-auto flex max-w-full items-center gap-1.5 rounded-xl border border-fg/15 py-1 pl-2.5 pr-1 text-xs text-fg/70 shadow-glass">
          <Building2 className="size-3.5 shrink-0" aria-hidden /> Site
          <Select
            aria-label="Site shown"
            value={viewSiteId}
            onChange={(id) => { setViewSiteId(id); setNewRackSiteOverride(null); }}
            className="w-36 min-w-0"
            options={[{ value: '', label: '(no site)' }, ...sites.map((s) => ({ value: s.id, label: s.name }))]}
          />
        </div>
        {lastRePort?.projectId === projectId && (
          <button type="button" onClick={undoRePort}
            className="glass-strong pointer-events-auto flex items-center gap-1.5 rounded-xl border border-fg/15 px-2.5 py-2 text-xs text-fg shadow-glass hover:bg-fg/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fg/60">
            <Undo2 className="size-3.5" aria-hidden /> Undo re-port
          </button>
        )}

      {error && (
        <div className="pointer-events-auto flex items-center gap-1.5 rounded-xl border border-danger/25 bg-panel px-3 py-2 text-xs text-danger shadow-glass">
          <AlertTriangle size={13} /> {error}
        </div>
      )}
      {topoQ.isError && (
        <div className="pointer-events-auto flex items-center gap-1.5 rounded-xl border border-danger/25 bg-panel px-3 py-2 text-xs text-danger shadow-glass">
          <AlertTriangle size={13} /> Could not load the project topology.
        </div>
      )}

      {rackPowerQs.some((q) => (q.data?.power_domain_mismatches?.length ?? 0) > 0) && (
        <div role="status" className="pointer-events-auto max-w-xl rounded-xl border border-warning/30 bg-panel px-3 py-2 text-xs text-fg/80 shadow-glass">
          <div className="flex items-center gap-1 font-medium text-[var(--ng-warning)]">
            <AlertTriangle size={13} /> Power domain mismatch (PSU vs rack): no power cord was drawn
          </div>
          <ul className="mt-1 space-y-0.5 pl-5">
            {rackPowerQs.flatMap((q) => q.data?.power_domain_mismatches ?? []).map((m) => (
              <li key={`${m.node_id}-${m.psu_slot}`} className="list-disc text-fg/70">{m.message}</li>
            ))}
          </ul>
        </div>
      )}

      {/* rectifiers and batteries stand apart from the network racks (TIA-942, NFPA 76 power areas); allowed, but said */}
      {sharedPower.filter((s) => !keptTogether.has(s.rackId)).map((s) => (
        <div key={s.rackId} role="status" className="pointer-events-auto max-w-xl rounded-xl border border-fg/15 bg-panel px-3 py-2 text-xs text-fg/80 shadow-glass">
          <p>{s.message}. In a room they usually stand in a rack of their own.</p>
          <div className="mt-1.5 flex gap-1.5">
            <button type="button" disabled={separatePower.isPending} onClick={() => separatePower.mutate(s.rackId)} className="rounded-md bg-fg/10 px-2 py-1 font-medium text-fg hover:bg-fg/15 disabled:opacity-50">Move to its own rack</button>
            <button type="button" onClick={() => { const next = new Set(keptTogether).add(s.rackId); setKeptTogether(next); try { localStorage.setItem('netgeo.powerWithNetwork', JSON.stringify([...next])); } catch { /* asked again next time */ } }} className="rounded-md px-2 py-1 text-fg/60 hover:text-fg">Keep it here</button>
          </div>
        </div>
      ))}

      {/* NG-PH3D P3: over-length banner (GET /plant, over_length flag). */}
      {overLength.length > 0 && (
        <div className="pointer-events-auto max-w-xl rounded-xl border border-warning/30 bg-panel px-3 py-2 text-xs text-fg/80 shadow-glass">
          <div className="flex items-center gap-1 font-medium text-[var(--ng-warning)]">
            <AlertTriangle size={13} /> Cable exceeds maximum length (link errored)
          </div>
          <ul className="mt-1 space-y-0.5 pl-5">
            {overLength.map(({ cable, media }) => (
              <li key={cable.id} className="list-disc text-fg/70">
                {cable.label === 'estimate' ? cable.id.slice(0, 6) : cable.label || cable.id.slice(0, 6)} — {media} @ {cable.length_m} m{cable.label === 'estimate' ? ' (estimate)' : ''}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Unplaced tray (NG-PH3D P3): a node with no rack, or a rack but no RU
          start, has nothing to click on in the scene — list it here instead
          of losing it silently. Buttons are keyboard-focusable and are also
          pointer-drag sources for the same snapped rack ghost as scene moves. */}
      {unplaced.length > 0 && (
        <div className="glass pointer-events-auto flex max-w-full flex-wrap items-center gap-1.5 rounded-xl px-3 py-2 text-xs shadow-glass">
          <span className="text-fg-muted">Unracked ({unplaced.length})</span>
          {unplaced.map((n) => (
            <button
              key={n.id}
              type="button"
              onClick={() => selectFromTray(n.id, n.name)}
              onFocus={() => selectFromTray(n.id, n.name)}
              onPointerDown={(e) => {
                selectFromTray(n.id, n.name);
                const node = (topoQ.data?.nodes ?? []).find((candidate) => candidate.id === n.id);
                if (node) trayDragStarterRef.current?.(node, e.nativeEvent);
              }}
              aria-pressed={sel === n.id}
              aria-label={`${n.name}. Press Enter to select, or drag into a rack.`}
              title="Drag into a rack, or press Enter to select for keyboard placement"
              className={cn(
                'rounded px-2 py-0.5 text-[11px] transition focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg/70',
                sel === n.id
                  ? 'bg-fg/10 text-fg ring-1 ring-fg/40'
                  : 'bg-fg/10 text-fg/70 hover:bg-fg/20',
              )}
            >
              {n.name}
            </button>
          ))}
        </div>
      )}

      {/* Outdoor placement, Slice 3: nodes with this site but no rack —
          nowhere in the 2.5D elevation to click on, so list + edit their
          mount here instead of losing them silently. */}
      {projectId && (
        <div className="glass pointer-events-auto w-96 max-w-full overflow-hidden empty:hidden rounded-xl shadow-glass">
          <UnrackedDevicesPanel
            projectId={projectId}
            nodes={plantQ.data?.unracked_nodes[viewSiteId] ?? []}
          />
        </div>
      )}

      {/* Pointer users move in the scene; this compact rack/U form is the
          keyboard fallback once a device is selected from the focusable tray
          or the scene. Invalid targets remain disabled with their reason. */}
      {pickedCable && !selNode && (
        <CableDressingBar
          cable={pickedCable}
          entry={builtRef.current?.registry.cables.find((c) => { const l = adapted?.links[adapted.cableIds.indexOf(pickedCable.id)]; return !!l && sameEnds(c.meta.ends, l); })}
          busy={dressCables.isPending}
          onPatch={(patch) => dressCables.mutate({ cables: [pickedCable], patch })}
          onClose={() => setSelCable(null)}
        />
      )}
      {selNode && (
        <div className="glass pointer-events-auto flex max-w-full flex-wrap items-center gap-2 rounded-xl px-3 py-2 text-xs shadow-glass">
          <Move className="size-3.5 text-fg-muted" />
          <span className="text-fg">{selNode.name}</span>
          {selFidelity && (
            <span
              className="rounded-full border border-fg/15 bg-fg/5 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-fg/65"
              title={`3D fidelity: ${selFidelity}`}
            >
              {selFidelity}
            </span>
          )}
          <span className="text-fg-muted">
            {selNode.rack_id
              ? 'Drag the device in the scene to move it'
              : 'Click an empty U in a rack to place it'}
          </span>
          {viewRacks.length > 0 && (
            <div className="flex min-w-0 basis-full items-center gap-1.5" aria-label={`Keyboard placement for ${selNode.name}`}>
              <Select
                aria-label={`Destination rack for ${selNode.name}`}
                value={keyboardRackId}
                onChange={setKeyboardRackId}
                className="w-28"
                options={viewRacks.map((rack) => ({ value: rack.id, label: rackLabel(rack) }))}
              />
              <input
                type="number"
                min={1}
                max={keyboardMoveTarget?.ru_height ?? 48}
                value={keyboardRu}
                onChange={(event) => setKeyboardRu(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter') {
                    event.preventDefault();
                    commitKeyboardMove();
                  }
                }}
                aria-label={`Target rack unit for ${selNode.name}`}
                placeholder="U"
                className="w-16 rounded-md border border-fg/15 bg-panel px-2 py-1.5 text-xs text-fg outline-none focus-visible:border-fg/50 focus-visible:ring-2 focus-visible:ring-fg/40"
              />
              <button
                type="button"
                onClick={commitKeyboardMove}
                disabled={!keyboardMoveVerdict?.valid || moveDevice.isPending}
                title={keyboardMoveVerdict?.reason}
                className="rounded-md border border-fg/15 px-2 py-1.5 text-xs text-fg hover:bg-fg/10 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg/70 disabled:cursor-not-allowed disabled:opacity-40"
              >
                Move
              </button>
              {keyboardMoveVerdict && keyboardMoveVerdict.reason !== 'Free' && (
                <span role="status" className={cn('min-w-0 truncate', keyboardMoveVerdict.valid ? 'text-[var(--ng-warning)]' : 'text-danger')} title={keyboardMoveVerdict.reason}>
                  {keyboardMoveVerdict.reason}
                </span>
              )}
            </div>
          )}
        </div>
      )}
      </div>

      {/* Enclosure choices live in an on-demand tool panel, not a row of
          dropdowns inserted between warnings and the scene. Direct buttons
          avoid listbox popovers covering the warning/unplaced stack. */}
      {roomOpen && roomSite && viewRacks.length > 0 && (
        <RoomPanel
          siteName={roomSite.name}
          room={siteRoom}
          row={roomRow()}
          racks={viewRacks.map((r) => ({ id: r.id, name: rackLabel(r), row: r.row_id ?? null }))}
          onRackRow={(rackId, row) => {
            moveRackToRow.mutate({ rackId, row });
            fitRoom(row, rackId);
          }}
          cooling={siteCoolingQ.data}
          focus={roomFocus}
          onFocus={setRoomFocus}
          products={productsQ.data ?? []}
          tiles={tilesQ.data ?? []}
          mountable={mountable}
          busy={saveRoom.isPending || moveRackToRow.isPending}
          onChange={(room) => saveRoom.mutate({ siteId: roomSite.id, room })}
          onClose={() => { setRoomOpen(false); setRoomFocus(null); }}
        />
      )}
      {enclosuresOpen && viewRacks.length > 0 && (
        <RackEnclosurePanel
          racks={viewRacks}
          domains={rackDomains}
          sites={(topoQ.data?.sites ?? []).filter((site) => viewRacks.some((rack) => rack.site_id === site.id))}
          busy={updateEnclosure.isPending || updatePowerDomain.isPending || updateOutlets.isPending || changeRack.isPending || removeRack.isPending}
          onChange={(rackId, patch) => changeRack.mutate({ rackId, patch })}
          onRemove={setRackToRemove}
          onOutletsUpdate={(siteId, standard) => updateOutlets.mutate({ siteId, standard })}
          onUpdate={(rackId, profile) => updateEnclosure.mutate({ rackId, profile })}
          onDomainUpdate={(rackId, domain) => updatePowerDomain.mutate({ rackId, domain })}
          onClose={() => setEnclosuresOpen(false)}
        />
      )}

      {hardwareOpen && projectId && (
        <div id="rack-hardware-panel">
          <ModuleHardwarePanel
            node={selNode}
            deviceType={selNode?.device_type_id ? deviceTypesById.get(selNode.device_type_id) : undefined}
            racks={viewRacks}
            projectId={projectId}
            target={bay}
            onTarget={setBay}
            onClose={() => setHardwareOpen(false)}
          />
        </div>
      )}
      <div ref={bayTagRef} style={{ display: 'none' }} className="pointer-events-none absolute left-0 top-0 z-10 whitespace-nowrap rounded-md bg-accent px-2 py-1 text-[11px] font-medium text-accent-fg shadow-glass">
        {bay && `${bay.kind === 'slot' ? slotLabel(bay.id) : bay.id}${bayModules.data ? `, ${(bay.kind === 'slot' ? bayModules.data.slots.find((s) => s.id === bay.id)?.part : bayModules.data.cages.find((c) => c.port === bay.id)?.part) ?? 'empty'}` : ''}`}
      </div>

      {devicePicker && (
        <RackDevicePicker
          px={devicePicker.px}
          rackLabel={(() => {
            const r = viewRacks.find((x) => x.id === devicePicker.rackId);
            return r ? rackLabel(r) : devicePicker.rackId;
          })()}
          ruStart={devicePicker.ruStart}
          types={pickableTypes}
          busy={addDevice.isPending}
          onPick={pickDeviceType}
          onClose={() => { setDevicePicker(null); setStatus('Cancelled — nothing was sent'); }}
        />
      )}

      {hoverTip && (
        <div
          role="tooltip"
          className={cn(
            'glass pointer-events-none absolute z-20 max-w-64 rounded-md px-2 py-1 text-[11px] shadow-glass',
            hoverTip.tone === 'danger' ? 'border border-danger/40 text-danger'
              : hoverTip.tone === 'ok' ? 'border border-success/40 text-[var(--ng-success)]'
                : 'text-fg',
          )}
          style={{ left: hoverTip.x + 12, top: hoverTip.y + 12 }}
        >
          {hoverTip.text}
        </div>
      )}

      {dragHint && (
        <div
          role="status"
          data-testid="rack-drag-hint"
          className={cn(
            'glass pointer-events-none absolute z-30 rounded-md border px-2 py-1 text-[11px] font-medium shadow-glass',
            dragHint.tone === 'danger' ? 'border-danger/50 text-danger'
              : dragHint.tone === 'ok' ? 'border-success/50 text-[var(--ng-success)]'
                : 'border-fg/25 text-fg',
          )}
          style={{ left: dragHint.x + 14, top: dragHint.y + 14 }}
        >
          {dragHint.text}
        </div>
      )}

      {rackToRemove && (
        <ConfirmDialog
          title={`Remove ${rackToRemove.name}?`}
          message={((inside) => (inside ? `Its ${inside} device${inside === 1 ? '' : 's'} and their links stay in the topology and wait for another rack.` : 'The rack is empty.'))((topoQ.data?.nodes ?? []).filter((n) => n.rack_id === rackToRemove.id).length)}
          confirmLabel="Remove rack"
          danger
          onConfirm={() => { removeRack.mutate(rackToRemove); setRackToRemove(null); }}
          onCancel={() => setRackToRemove(null)}
        />
      )}
      {pendingPanel && (
        <ConfirmDialog
          title={`${BUTTON_LABEL[pendingPanel.button]} — ${nodeName(pendingPanel.dev)}`}
          message={pendingPanel.button === 'power'
            ? `Pressing the power button changes the power state of ${nodeName(pendingPanel.dev)}. Continue?`
            : `Reset restarts ${nodeName(pendingPanel.dev)} and briefly interrupts its service. Continue?`}
          confirmLabel="Press button"
          cancelLabel="Cancel"
          danger
          onConfirm={() => { const p = pendingPanel; setPendingPanel(null); void postPanelAction(p.dev, p.button); }}
          onCancel={() => setPendingPanel(null)}
        />
      )}

      {pendingBreaker && (
        <ConfirmDialog
          title={`Breaker ${pendingBreaker.no}: ${circuitName(pendingBreaker.circuit)}`}
          message={pendingBreaker.circuit.startsWith('battery:')
            ? 'Switched off, this rack has no batteries to run on when the mains fails. Switch it off?'
            : `Switched off, it no longer feeds ${circuitName(pendingBreaker.circuit)}. What has no other supply goes down. Switch it off?`}
          confirmLabel="Switch off"
          cancelLabel="Cancel"
          danger
          onConfirm={() => { const b = pendingBreaker; setPendingBreaker(null); void throwBreaker(b, false); }}
          onCancel={() => setPendingBreaker(null)}
        />
      )}

      {autoRackPreview && (
        <AutoRackPreviewDialog
          preview={autoRackPreview}
          notice={autoRackNotice}
          busy={autoRackBusy}
          typeOf={(id) => { const n = topoQ.data?.nodes.find((x) => x.id === id); return n && nodeTypeLabel(n, deviceTypesById.get(n.device_type_id ?? '')); }}
          onConfirm={confirmAutoRack}
          onClose={() => { if (!autoRackBusy) { setAutoRackPreview(null); setAutoRackNotice(null); } }}
        />
      )}

      {/* status bar + legend */}
      <div className="glass pointer-events-auto absolute inset-x-3 bottom-3 z-10 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl px-3 py-2 text-[11px] text-fg-muted shadow-glass">
        {pickedPort && ( // stays while the view turns or another device is brought into focus
          <span className="flex items-center gap-1.5 rounded-md bg-fg/10 py-0.5 pl-1.5 pr-0.5 font-medium text-fg">
            Port A: {pickedPort}
            <button type="button" className="rounded px-1.5 py-0.5 text-fg-muted hover:bg-fg/10 hover:text-fg" title="Cancel this cable (Esc)"
              onClick={() => { setPick(null); setStatus('Cable Mode: pick two ports'); }}>Cancel</button>
          </span>
        )}
        <span className="text-fg" role="status" aria-live="polite">{status}</span>
        <span className="flex items-center gap-1 text-[var(--ng-warning)]">
          <Zap size={12} /> {shownWatts === null ? '-- W' : shownWatts > 0
            ? `${atLeast ? 'At least ' : ''}${shownWatts} W, ${wattsToBtu(shownWatts)} BTU/hr`
            : 'Power not published; unknown load excluded'}
        </span>
        {cooling && <span title={cooling.hint}>{cooling.text}</span>}
        <span className="ml-auto">{deviceCount} devices, {links.length} cables</span>
        <div className="flex flex-wrap items-center gap-2">
          {[...new Set(links.map((l) => l.m))].map((k) => (
            <span key={k} className="flex items-center gap-1" title={MEDIA[k]?.label}>
              <span
                className="inline-block size-2 rounded-full"
                style={{ background: '#' + (MEDIA[k]?.jacket ?? 0).toString(16).padStart(6, '0') }}
              />
              {MEDIA[k]?.label.split(', ')[0]}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}

/** Length and place of one cable, the job a technician does by hand after plugging it in. */
function CableDressingBar({ cable, entry, busy, onPatch, onClose }: {
  cable: CableModel;
  entry: CableEntry | undefined;
  busy: boolean;
  onPatch: (patch: CableUpdate) => void;
  onClose: () => void;
}) {
  const media = entry?.mediaKey ?? 'cat6a', route = entry?.routeM ?? cable.length_m, stock = entry?.stockLengthM;
  const reach = (STOCK_BY_MEDIA[media] ?? []).filter((m) => m >= route * 1.01).slice(0, 8);
  const own = cable.stock_length_m;
  const lengths = [...new Set([...reach, ...(own ? [own] : [])])].sort((a, b) => a - b);
  const spare = Math.max(0, (stock ?? route) - route);
  return (
    <div className="glass pointer-events-auto flex max-w-full flex-wrap items-center gap-2 rounded-xl px-3 py-2 text-xs shadow-glass" role="group" aria-label="Cable dressing">
      <Cable className="size-3.5 text-fg-muted" />
      <span className="text-fg">{MEDIA[media]?.label.split(', ')[0] ?? 'Cable'}</span>
      <span className="text-fg-muted">
        route {route.toFixed(2)} m{spare > 0.02 ? `, ${spare.toFixed(2)} m spare${entry?.coil ? ` in ${entry.coil.turns} turn${entry.coil.turns === 1 ? '' : 's'}` : ''}` : ''}
      </span>
      {stock != null && entry && <span className="text-fg-muted">{lengthFor(media, route, own ?? undefined).onSite ? 'Cut and crimped on site' : 'Factory cord'}</span>}
      {own != null && own < route && <span className="text-danger">{own} m is too short for this route</span>}
      <Select
        aria-label="Cable length"
        value={own == null ? 'auto' : String(own)}
        onChange={(v) => onPatch(v === 'auto' ? { stock_length_m: null } : { stock_length_m: Number(v), length_m: Number(v) })}
        className="w-36"
        options={[{ value: 'auto', label: own == null && stock ? `Shortest (${stock} m)` : 'Shortest' }, ...lengths.map((m) => ({ value: String(m), label: `${m} m` }))]}
      />
      {([['auto', 'Tidy', 'Let the algorithm choose the post'], ['left', 'Left post', 'Strap it to the left post'], ['right', 'Right post', 'Strap it to the right post'],
        ['loose', 'Loose', 'Take its straps off']] as const).map(([value, label, title]) => (
        <button key={value} type="button" disabled={busy} title={title} aria-pressed={(cable.dressing ?? 'auto') === value}
          onClick={() => onPatch({ dressing: value })}
          className={cn('rounded-md border px-2 py-1.5 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg/70 disabled:opacity-40',
            (cable.dressing ?? 'auto') === value ? 'border-fg/40 bg-fg/10 text-fg' : 'border-fg/15 text-fg-muted hover:bg-fg/5 hover:text-fg')}>
          {label}
        </button>
      ))}
      <button type="button" aria-label="Close cable dressing" onClick={onClose} className="rounded-md p-1 text-fg-muted hover:bg-fg/10 hover:text-fg"><X className="size-3.5" /></button>
    </div>
  );
}

function RackEnclosurePanel({
  racks,
  sites,
  domains,
  busy,
  onOutletsUpdate,
  onUpdate,
  onDomainUpdate,
  onChange,
  onRemove,
  onClose,
}: {
  racks: Rack[];
  sites: Site[];
  domains: Map<string, 'ac' | 'dc' | 'mixed'>;
  busy: boolean;
  onOutletsUpdate: (siteId: string, standard: OutletStandard) => void;
  onUpdate: (rackId: string, profile: string) => void;
  onDomainUpdate: (rackId: string, domain: 'ac' | 'dc' | 'mixed') => void;
  onChange: (rackId: string, patch: { name?: string; ru_height?: number }) => void;
  onRemove: (rack: Rack) => void;
  onClose: () => void;
}) {
  const dock = useDock('plant-enclosures', {
    mode: 'docked',
    rect: { x: window.innerWidth - 352, y: 72, w: 340, h: Math.max(240, Math.min(640, window.innerHeight - 160)) },
  });
  const body = (
    <>
      <div data-dock-drag className="flex items-center justify-between border-b border-fg/10 px-3 py-2">
        <h2 className="flex items-center gap-2 text-xs font-medium text-fg/70"><SlidersHorizontal className="h-4 w-4 text-fg" aria-hidden /> Enclosure</h2>
        <div className="flex items-center gap-1">
          {dock.mode === 'floating' && <CollapseToggle collapsed={dock.collapsed} onChange={dock.setCollapsed} />}
          <DockToggle mode={dock.mode} onChange={dock.setMode} edge="right" />
          <button
            type="button"
            onClick={onClose}
            aria-label="Close enclosure panel"
            className="grid h-6 w-6 place-items-center rounded text-fg/50 hover:bg-fg/10 hover:text-fg"
          >
            <X className="h-3.5 w-3.5" aria-hidden />
          </button>
        </div>
      </div>
      <div className="ng-scroll min-h-0 flex-1 space-y-3 overflow-y-auto p-3">
        {sites.map((site) => (
          <fieldset key={site.id} className="rounded-lg border border-fg/10 bg-surface/70 p-2.5">
            <legend className="max-w-full truncate px-1 text-xs font-medium text-fg" title={site.name}>Power outlets at {site.name}</legend>
            <div className="mt-1 grid gap-1" role="group" aria-label={`Outlet type at ${site.name}`}>
              {(Object.keys(OUTLET_STANDARDS) as OutletStandard[]).map((key) => {
                const active = key === (site.outlet_standard ?? DEFAULT_OUTLET_STANDARD);
                return (
                  <button
                    key={key}
                    type="button"
                    aria-pressed={active}
                    disabled={busy}
                    onClick={() => onOutletsUpdate(site.id, key)}
                    className={cn(
                      'rounded-md border px-2 py-1.5 text-left text-[11px] transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-fg/60 disabled:opacity-40',
                      active ? 'border-fg/40 bg-fg/10 text-fg' : 'border-fg/10 text-fg/60 hover:bg-fg/8 hover:text-fg',
                    )}
                  >
                    {OUTLET_STANDARDS[key].label}
                    <span className="block text-[10px] text-fg/50">{OUTLET_STANDARDS[key].where}</span>
                  </button>
                );
              })}
            </div>
          </fieldset>
        ))}
        {racks.map((rack) => {
          const value = rack.enclosure_profile ?? DEFAULT_ENCLOSURE;
          return (
            <fieldset key={rack.id} className="min-w-0 rounded-lg border border-fg/10 bg-surface/70 p-2.5">
              <legend className="max-w-full truncate px-1 text-xs font-medium text-fg" title={rack.name}>
                {rack.name}
              </legend>
              <div className="mt-1 flex items-center gap-1">
                <input key={rack.name} defaultValue={rack.name} aria-label={`Name of ${rack.name}`} maxLength={64} disabled={busy}
                  onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); if (e.key === 'Escape') { e.currentTarget.value = rack.name; e.currentTarget.blur(); } }}
                  onBlur={(e) => { const name = e.currentTarget.value.trim(); if (!name) e.currentTarget.value = rack.name; else if (name !== rack.name) onChange(rack.id, { name }); }}
                  className="min-w-0 flex-1 rounded-md border border-fg/15 bg-panel px-2 py-1 text-xs text-fg outline-none focus:border-fg/40" />
                <Select aria-label={`Height of ${rack.name}`} value={String(rack.ru_height)} disabled={busy} onChange={(v) => onChange(rack.id, { ru_height: Number(v) })} className="w-[4.5rem] shrink-0"
                  options={[...new Set([...RACK_SIZES, rack.ru_height])].sort((a, b) => a - b).map((u) => ({ value: String(u), label: `${u}U` }))} />
                <button type="button" disabled={busy} onClick={() => onRemove(rack)} aria-label={`Remove ${rack.name}`} title="Remove this rack"
                  className="grid size-7 shrink-0 place-items-center rounded-md text-fg/50 hover:bg-danger/10 hover:text-danger disabled:opacity-40"><Trash2 className="size-3.5" aria-hidden /></button>
              </div>
              {ENCLOSURE_GROUPS.map((group) => (
              <div key={group.label} className="mt-1.5">
              <p className="text-[11px] text-fg/70">{group.label}</p>
              <p className="text-[10px] leading-snug text-fg/45">{group.hint}</p>
              <div className="mt-1 grid gap-1" role="group" aria-label={`${group.label} for ${rack.name}`}>
                {group.keys.map((key) => {
                  const active = key === value;
                  return (
                    <button
                      key={key}
                      type="button"
                      aria-pressed={active}
                      title={`${enclosureName(key)}, ${enclosureSize(key)}`}
                      disabled={busy}
                      onClick={() => onUpdate(rack.id, key)}
                      className={cn(
                        'flex min-w-0 items-baseline justify-between gap-2 rounded-md border px-2 py-1.5 text-left text-[11px] transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-fg/60 disabled:opacity-40',
                        active
                          ? 'border-fg/40 bg-fg/10 text-fg'
                          : 'border-fg/10 text-fg/60 hover:bg-fg/8 hover:text-fg',
                      )}
                    >
                      <span className="min-w-0 truncate">{enclosureName(key)}</span>
                      <span className="shrink-0 text-[10px] text-fg/45">{enclosureSize(key).replace(' mm', '')}</span>
                    </button>
                  );
                })}
              </div>
              </div>
              ))}
              <div className="mt-2 flex items-center gap-1" role="group" aria-label={`Power domain for ${rack.name}`}>
                <span className="mr-auto text-[10px] text-fg/45">Power</span>
                {(['ac', 'dc', 'mixed'] as const).map((domain) => (
                  <button
                    key={domain}
                    type="button"
                    aria-pressed={(domains.get(rack.id) ?? 'ac') === domain}
                    disabled={busy}
                    onClick={() => onDomainUpdate(rack.id, domain)}
                    className={cn(
                      'rounded-md border px-2 py-1 text-[10px] uppercase tracking-wide transition-colors disabled:opacity-40',
                      (domains.get(rack.id) ?? 'ac') === domain
                        ? 'border-fg/40 bg-fg/10 text-fg'
                        : 'border-fg/10 text-fg/55 hover:bg-fg/8 hover:text-fg',
                    )}
                  >
                    {domain}
                  </button>
                ))}
              </div>
            </fieldset>
          );
        })}
      </div>
    </>
  );

  if (dock.mode === 'floating') {
    return (
      <FloatingWindow
        label="Rack enclosures"
        rect={dock.rect}
        onRect={dock.setRect}
        collapsed={dock.collapsed}
        onClose={onClose}
        panel="plant-enclosures"
      >
        {body}
      </FloatingWindow>
    );
  }
  return (
    <section
      id="rack-enclosure-panel"
      aria-label="Rack enclosure profiles"
      data-occupant
      data-docked="right"
      className="glass-strong absolute right-3 top-3 z-20 flex max-h-[calc(100%-96px)] w-72 flex-col overflow-hidden rounded-xl border border-fg/15 shadow-glass-lg"
    >
      {body}
    </section>
  );
}

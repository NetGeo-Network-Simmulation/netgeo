/**
 * MapView — network design view (UISP Design Center style), on a MapLibre GL
 * globe basemap (docs/design/21-GLOBE-MAP-MIGRATION.md, Stage 1–3).
 *
 * Stage 1 swapped the render engine for the basemap + GIS raster overlays.
 * Stage 2 brought the vector overlays back — device markers + coverage rings,
 * link polylines, topology node/link markers, device/tower popups, OSM
 * towers/buildings, geocode fly-to — as MapLibre GeoJSON sources + style
 * layers per the migration doc's explicit rejection of a drop-in Leaflet shim.
 * Stage 3 (this pass) finishes the pixel/canvas-anchored features the doc
 * flags as the real precision risk (§5): click-to-place (device/measure/
 * profile/deploy, `e.point`/`unproject` instead of Leaflet's
 * `e.containerPoint`/`e.latlng`), the RF coverage raster (`image` source
 * instead of `L.imageOverlay`), and the RF PtP beam (GeoJSON, ported back
 * from the deleted RfBeamLayer.tsx).
 *
 * Still deferred to Stage 4 (see the debt block at the bottom of this file):
 * muting tile saturation per basemap/theme — cosmetic, not required for
 * feature parity.
 */
import { createContext, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { beginInteraction, endInteraction } from '@/hooks/useInteractionQuality';
import 'maplibre-gl/dist/maplibre-gl.css';
import {
  MapLibreMap,
  NavigationControl,
  AttributionControl,
  Marker as MglMarker,
  Popup,
  setWorkerUrl,
  type GeoJSONSource,
  type ImageSource,
  type MapLayerMouseEvent,
  type MapMouseEvent,
  type LngLat,
} from 'maplibre-gl';
// OFFLINE-MAP-4: maplibre-gl resolves its worker script relative to its OWN
// bundled import.meta.url at runtime (`new URL('./maplibre-gl-worker.mjs',
// import.meta.url)`) — once Vite/Rollup bundles this file's code into a
// different chunk (dev pre-bundle or prod MapView-*.js), that URL points
// nowhere and the worker fails silently: no thrown error, no console.error,
// vector sources add fine but never fetch a single tile (raster tiles never
// hit this, since image tiles decode without a worker — this was invisible
// until this slice needed vector parsing). The `?url` import below makes
// Vite treat the real worker file as a static asset it actually emits/serves
// under its own correct URL in both dev and the production build, and
// `setWorkerUrl` (maplibre-gl's own public API for exactly this bundler
// mismatch) points the library at it before any Map is constructed.
import maplibreWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url';
setWorkerUrl(maplibreWorkerUrl);
import {
  useMapStore,
  rainRateLabel,
  linkColor,
  haversineM,
  rssiRampCss,
  coverageGrid,
  type GisLayerState,
  type MapDevice,
  type MapLink,
  type MapDeviceKind,
} from '@/store/mapStore';
import { useTopologyStore } from '@/store/topologyStore';
import { useRfStore } from '@/store/rfStore';
import { marginStatus, STATUS_COLOR, fmtKm } from '@/components/rf/rfLogic';
import type { NodeModel, LinkModel, Site, Topology } from '@/api/types';
import { rfApi, projectsApi, physicalApi, mapsApi, type CoverageSite, type ApiError, type MapsStatus } from '@/api/client';
import { getToken } from '@/api/token';
import {
  fetchOsmTowers,
  towerLabel,
  towerKind,
  fetchOsmBuildings,
  densityColors,
  type OsmTower,
  type OsmBuilding,
} from '@/services/osmService';
import {
  MAP_TILES,
  resolveBaseTile,
  vectorBaseLayers,
  MAPS_API_PREFIX,
  OFFLINE_GLYPHS_URL,
  type TileLayerConfig,
  type MapTileKey,
} from '@/config/mapTiles';
import { GIS_LAYERS } from '@/config/gisLayers';
import { MapToolbar } from './MapToolbar';
import { MapDevicePanel } from './MapDevicePanel';
import { MapOnboardingModal } from './MapOnboardingModal';
import { MapLayerSwitcher } from './MapLayerSwitcher';
import { MapCounterChips } from './MapCounterChips';
import { GisLayerPanel } from './GisLayerPanel';
import { LinkPlannerPanel, capacities } from './LinkPlannerPanel';
import { verdictOf } from './ProfileChart';
import { endFromNode, endFromSite, freeEnd, savedLink, useLinkStore, type LinkEnd } from '@/store/linkStore';
import { MapDeployMenu } from './MapDeployMenu';
import { MapContextMenu } from './MapContextMenu';
import { SiteCreateMenu } from './SiteCreateMenu';
import { SitePopup } from './SitePopup';
import { DeviceLibraryModal } from './DeviceLibraryModal';
import { Layers as LayersIcon, AlertTriangle, ChevronDown } from 'lucide-react';
import { useUiStore } from '@/store/uiStore';
import { placeMapDevice } from '@/lib/mapDeploy';
import { cn } from '@/lib/cn';
import { zc } from '@/theme/z';
import { CHROME_INSET } from '@/theme/shell';
import { kindLabel } from '@/components/icons/NetworkDeviceIcon';

/* -------------------------------------------------------------------------- */
/* Map instance context — lets the vector-layer components below reach the    */
/* single MapLibre instance GlobeBasemap owns, without a Leaflet-style        */
/* per-marker React tree (design doc §4: no drop-in shim).                    */
/* -------------------------------------------------------------------------- */
const MapCtx = createContext<MapLibreMap | null>(null);
function useGlobeMap(): MapLibreMap | null {
  return useContext(MapCtx);
}

/* -------------------------------------------------------------------------- */
/* Basemap — MapLibre GL globe projection, layer-aware raster sources          */
/* Replaces the old MapContainer/BaseTiles/GisOverlayTiles/ZoomControl/        */
/* MapResizeWatcher stack. Full raster-layer rebuild on every basemap/GIS      */
/* toggle change: at most ~5 layers, so this is simpler and cheap enough to    */
/* beat hand-rolled diffing (ponytail).                                       */
/* -------------------------------------------------------------------------- */
const BASE_SOURCE_ID = 'ng-base';
const BASE_OVERLAY_SOURCE_ID = 'ng-base-overlay';
const GIS_SOURCE_PREFIX = 'ng-gis-';
// OFFLINE-MAP-4: vector basemap (format=pbf offline MBTiles) uses one
// MapLibre 'vector' source with several style layers (config/mapTiles.ts
// `vectorBaseLayers`) instead of BASE_SOURCE_ID's single raster layer.
const BASE_VECTOR_SOURCE_ID = 'ng-base-vector';
const BASE_VECTOR_LAYER_PREFIX = 'ng-base-vector-';

/** True for any layer/source id this sync function owns (raster base+overlay,
 *  vector base, or a GIS raster layer) — used both to tear them down before a
 *  resync and to exclude them from `firstVectorLayerId`'s "floor of the real
 *  vector overlay stack" search below. */
function isBaseOrGisId(id: string): boolean {
  return (
    id === BASE_SOURCE_ID ||
    id === BASE_OVERLAY_SOURCE_ID ||
    id === BASE_VECTOR_SOURCE_ID ||
    id.startsWith(GIS_SOURCE_PREFIX) ||
    id.startsWith(BASE_VECTOR_LAYER_PREFIX)
  );
}

/** Expand a Leaflet-style `{s}` subdomain placeholder into concrete tile URLs
 *  — MapLibre's raster source takes a flat URL array instead of a template. */
function tileUrls(url: string, subdomains?: string): string[] {
  if (!subdomains) return [url];
  return subdomains.split('').map((s) => url.replace('{s}', s));
}

function rasterSource(cfg: {
  url: string;
  subdomains?: string;
  maxZoom?: number;
  attribution?: string;
}) {
  return {
    type: 'raster' as const,
    tiles: tileUrls(cfg.url, cfg.subdomains),
    tileSize: 256,
    maxzoom: cfg.maxZoom ?? 19,
    // Compliance (gate #3): MapLibre's built-in AttributionControl reads this
    // field off every currently-used source and merges the strings — Esri/OSM/
    // CARTO/OpenTopo credit was silently dropped since Stage 1 because this
    // field was never forwarded. GlobeBasemap mounts that control explicitly
    // at bottom-left (QA-visual #2 — the default bottom-right spot stacked it
    // behind the zoom control and, before #3's move, the signal legend), so
    // it just needed sources to read from.
    attribution: safeAttribution(cfg),
  };
}

/** First non-raster (vector) layer currently in the style, if any. Used as the
 *  `beforeId` anchor so conditionally-mounted vector layers (OSM towers/
 *  buildings) always re-insert at the floor of the vector stack no matter
 *  when they're toggled on, instead of landing on top of whatever else has
 *  been added since their last mount. */
function firstVectorLayerId(map: MapLibreMap): string | undefined {
  for (const layer of map.getStyle().layers ?? []) {
    if (isBaseOrGisId(layer.id)) continue;
    return layer.id;
  }
  return undefined;
}

/** SEC-2: MapLibre's AttributionControl writes this string with innerHTML. The
 *  online providers' strings are static and ours; the offline one comes from
 *  an operator-installed MBTiles file. The server already sanitizes it, but
 *  re-reduce it here (defense in depth) to text + https links before it can
 *  reach that sink. */
function safeAttribution(cfg: { attribution?: string; offline?: boolean }): string | undefined {
  if (!cfg.offline || !cfg.attribution) return cfg.attribution;
  const doc = new DOMParser().parseFromString(cfg.attribution, 'text/html');
  const esc = (t: string) => t.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const walk = (node: Node): string => Array.from(node.childNodes).map((n) => {
    if (n.nodeType === Node.TEXT_NODE) return esc(n.textContent ?? '');
    if (!(n instanceof Element)) return '';
    const tag = n.tagName.toLowerCase();
    if (tag === 'a') {
      const href = n.getAttribute('href') ?? '';
      return /^https:\/\/[^\s"'<>]+$/i.test(href)
        ? `<a href="${href}" target="_blank" rel="noopener noreferrer">${esc(n.textContent ?? '')}</a>`
        : esc(n.textContent ?? '');
    }
    return ['script', 'style', 'iframe', 'object', 'embed', 'template', 'svg', 'math'].includes(tag) ? '' : walk(n);
  }).join('');
  return walk(doc.body);
}

function syncRasterLayers(
  map: MapLibreMap,
  mapLayer: MapTileKey,
  gisLayers: Record<string, GisLayerState>,
  offline: MapsStatus | null | undefined,
  theme: 'light' | 'dark',
) {
  const style = map.getStyle();
  for (const layer of style.layers ?? []) {
    if (isBaseOrGisId(layer.id)) map.removeLayer(layer.id);
  }
  for (const id of Object.keys(style.sources ?? {})) {
    if (isBaseOrGisId(id)) map.removeSource(id);
  }

  // Re-inserted raster layers must land below any surviving vector overlay
  // (device/link/topology/OSM layers) so a basemap/GIS toggle never paints
  // over them. Computed once, after the old raster layers are gone, so this
  // is genuinely "the current vector floor" — undefined until Stage 2's
  // layers exist, matching the original append-on-top behavior.
  const beforeId = map.getStyle().layers?.[0]?.id;

  // OFFLINE-MAP-2/4: local MBTiles file (when installed) backs the basemap
  // regardless of the Satellite/Street selection — a device carries one
  // region file, not two, so there's nothing for the switcher to pick
  // between while offline (config/mapTiles.ts `resolveBaseTile`). Falls
  // through to today's online `cfg` unchanged when no local file exists.
  const cfg = resolveBaseTile(mapLayer, offline);

  if (cfg.vector) {
    // OFFLINE-MAP-4: format=pbf offline MBTiles — one vector source, several
    // OpenMapTiles-schema style layers (config/mapTiles.ts `vectorBaseLayers`)
    // instead of a single raster layer. No overlay/GIS raster compositing
    // below applies to this branch; the vector tiles are the whole basemap.
    map.addSource(BASE_VECTOR_SOURCE_ID, {
      type: 'vector',
      tiles: [cfg.url],
      maxzoom: cfg.maxZoom ?? 14,
      attribution: safeAttribution(cfg),
    });
    for (const layer of vectorBaseLayers(theme)) {
      map.addLayer(
        {
          id: BASE_VECTOR_LAYER_PREFIX + layer.id,
          type: layer.type,
          source: BASE_VECTOR_SOURCE_ID,
          'source-layer': layer.sourceLayer,
          paint: layer.paint,
          ...(layer.layout ? { layout: layer.layout } : {}),
          ...(layer.filter ? { filter: layer.filter } : {}),
          ...(layer.minzoom ? { minzoom: layer.minzoom } : {}),
        } as Parameters<MapLibreMap['addLayer']>[0],
        beforeId,
      );
    }
    return;
  }

  map.addSource(BASE_SOURCE_ID, rasterSource(cfg));
  map.addLayer({ id: BASE_SOURCE_ID, type: 'raster', source: BASE_SOURCE_ID }, beforeId);

  // Overlay compositing (labels/roads over imagery) only applies to the
  // online providers above — the offline MBTiles file is a single flat
  // raster layer with no second tile set to stack.
  const onlineCfg: TileLayerConfig = MAP_TILES[mapLayer];
  const onlineOverlay: TileLayerConfig['overlay'] = cfg.offline ? undefined : onlineCfg.overlay;
  if (onlineOverlay) {
    map.addSource(
      BASE_OVERLAY_SOURCE_ID,
      rasterSource({ url: onlineOverlay.url, maxZoom: cfg.maxZoom, attribution: onlineOverlay.attribution }),
    );
    map.addLayer(
      {
        id: BASE_OVERLAY_SOURCE_ID,
        type: 'raster',
        source: BASE_OVERLAY_SOURCE_ID,
        paint: { 'raster-opacity': onlineOverlay.opacity ?? 1 },
      },
      beforeId,
    );
  }

  for (const layer of GIS_LAYERS) {
    if (layer.kind !== 'tile' || !layer.tileUrl) continue;
    const state = gisLayers[layer.id];
    if (!state?.visible) continue;
    const id = GIS_SOURCE_PREFIX + layer.id;
    map.addSource(
      id,
      rasterSource({ url: layer.tileUrl, subdomains: layer.subdomains, maxZoom: layer.maxZoom, attribution: layer.attribution }),
    );
    map.addLayer({ id, type: 'raster', source: id, paint: { 'raster-opacity': state.opacity } }, beforeId);
  }
}

function GlobeBasemap({
  onMapChange,
  offline,
}: {
  onMapChange: (map: MapLibreMap | null) => void;
  /** OFFLINE-MAP-2: undefined while /api/maps/status is still loading (treated
   *  as "no local map yet" — same online fallback as `available: false`). */
  offline: MapsStatus | undefined;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  // Mirrored into a ref because the mount effect below only runs once (on
  // container mount) but /api/maps/status can resolve after that — the ref
  // lets its one-time `load` handler read whatever the latest value is.
  const offlineRef = useRef(offline);
  offlineRef.current = offline;
  // OFFLINE-MAP-4: vector basemap paint colors are theme-matched (config/
  // mapTiles.ts `vectorBaseLayers`) — mirrored into a ref for the same
  // one-time-mount-effect reason as offlineRef above.
  const theme = useUiStore((s) => s.theme);
  const themeRef = useRef(theme);
  themeRef.current = theme;
  // Sticky "initial style setup done" flag — NOT map.isStyleLoaded(). That
  // API reflects whether every current tile manager is finished loading
  // (style.loaded() walks style.tileManagers), which flickers back to false
  // continuously on a live map (tiles streaming in as the user pans/zooms,
  // markers updating). Gating basemap resync on it meant syncRasterLayers
  // ran once on mount and then silently never again — clicking a basemap
  // button updated the store/button highlight but never touched the map
  // (bug: switcher looked connected, tiles never followed). This flag only
  // asks "has the style finished its one-time initial load", which is what
  // re-adding raster sources safely requires.
  const readyRef = useRef(false);
  const mapLayer = useMapStore((s) => s.mapLayer);
  const gisLayers = useMapStore((s) => s.gisLayers);

  // Mount once — initial center/zoom only; the geocode search fly-to
  // (SearchResultLayer below) is the only thing that recenters after mount.
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const { mapCenter, mapZoom } = useMapStore.getState();
    const map = new MapLibreMap({
      container: el,
      style: { version: 8, sources: {}, layers: [] },
      center: [mapCenter[1], mapCenter[0]],
      zoom: mapZoom,
      // Default attribution control mounts bottom-right, the same corner as
      // the zoom control below and (pre QA-visual #3) the signal legend —
      // added back explicitly at bottom-left instead (QA-visual #2), the one
      // corner nothing else in this view claims.
      attributionControl: false,
      // OFFLINE-MAP-2/5: MapLibre's own tile/glyph fetches never carry our
      // axios instance's Authorization header. Every other tile provider
      // here is a public, key-less external host — only our own /api/maps/*
      // routes (offline tiles + OFFLINE-MAP-5 glyphs) sit behind the app's
      // normal bearer-token auth (same as every other API route, see
      // backend/app/api/__init__.py), so only they need one.
      transformRequest: (url) => {
        if (!url.startsWith(MAPS_API_PREFIX)) return undefined;
        const token = getToken();
        return token ? { url, headers: { Authorization: `Bearer ${token}` } } : undefined;
      },
    });
    const onMoveStart = () => beginInteraction('map');
    const onMoveEnd = () => endInteraction('map');
    map.on('movestart', onMoveStart);
    map.on('moveend', onMoveEnd);
    map.addControl(new NavigationControl({ showCompass: false }), 'bottom-right');
    map.addControl(new AttributionControl({ compact: true }), 'bottom-left');
    map.once('load', () => {
      // OFFLINE-MAP-5: glyph source for `symbol`/text layers (config/
      // mapTiles.ts `vectorBaseLayers`). Must wait for 'load' — MapLibre's
      // setGlyphs throws "Style is not done loading" if called on the empty
      // initial style synchronously after construction. Harmless to set
      // unconditionally otherwise: a style with no symbol layers (raster
      // basemap mode) never requests it.
      map.setGlyphs(OFFLINE_GLYPHS_URL);
      map.setProjection({ type: 'globe' });
      const s = useMapStore.getState();
      syncRasterLayers(map, s.mapLayer, s.gisLayers, offlineRef.current, themeRef.current);
      readyRef.current = true;
      onMapChange(map);
    });
    mapRef.current = map;

    // Fix tile blank-on-layout-shift by resizing on container size change
    // (mirrors the removed Leaflet invalidateSize watcher, same 150ms debounce
    // — drawer animation is ~180ms, so this fires after settle).
    let timer: ReturnType<typeof setTimeout> | null = null;
    const ro = new ResizeObserver(() => {
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => map.resize(), 150);
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      if (timer) clearTimeout(timer);
      map.off('movestart', onMoveStart);
      map.off('moveend', onMoveEnd);
      endInteraction('map');
      readyRef.current = false;
      onMapChange(null);
      map.remove();
      mapRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    // Also re-runs once /api/maps/status resolves after mount, switching a
    // just-opened map from online to local tiles with no user action
    // (Surya: "otomatis berpindah") — and back, if the file goes away.
    if (map && readyRef.current) syncRasterLayers(map, mapLayer, gisLayers, offline, theme);
  }, [mapLayer, gisLayers, offline, theme]);

  return (
    <div
      ref={containerRef}
      className="isolate h-full w-full"
      style={{ background: 'var(--ng-surface, #0d1117)' }}
    />
  );
}

/* -------------------------------------------------------------------------- */
/* Shared vector-layer plumbing — every Stage 2 overlay below is one GeoJSON  */
/* source + a handful of style layers, added/removed through this tiny        */
/* helper set instead of Leaflet-shaped per-marker React components.          */
/* -------------------------------------------------------------------------- */
const EMPTY_FC: GeoJSON.FeatureCollection = { type: 'FeatureCollection', features: [] };

interface LayerDef {
  id: string;
  type: 'fill' | 'line' | 'circle';
  source: string;
  paint: Record<string, unknown>;
  layout?: Record<string, unknown>;
  filter?: unknown[];
}

function ensureSource(map: MapLibreMap, id: string) {
  if (!map.getSource(id)) map.addSource(id, { type: 'geojson', data: EMPTY_FC });
}

// ponytail: MapLibre's style-spec types brand paint expressions very strictly
// (exact tuple literals); a runtime-valid `['get', 'color']` expression often
// doesn't structurally satisfy them without fighting generics. One localized
// cast here beats `as unknown as AddLayerObject` repeated at every call site.
function ensureLayer(map: MapLibreMap, layer: LayerDef, beforeId?: string) {
  if (!map.getLayer(layer.id)) {
    map.addLayer(
      {
        id: layer.id,
        type: layer.type,
        source: layer.source,
        paint: layer.paint,
        ...(layer.layout ? { layout: layer.layout } : {}),
        ...(layer.filter ? { filter: layer.filter } : {}),
      } as Parameters<MapLibreMap['addLayer']>[0],
      beforeId,
    );
  }
}

function teardown(map: MapLibreMap, sourceId: string, layerIds: string[]) {
  for (const id of layerIds) if (map.getLayer(id)) map.removeLayer(id);
  if (map.getSource(sourceId)) map.removeSource(sourceId);
}

function setSourceData(map: MapLibreMap, sourceId: string, fc: GeoJSON.FeatureCollection) {
  (map.getSource(sourceId) as GeoJSONSource | undefined)?.setData(fc);
}

function setCursor(map: MapLibreMap, cursor: string) {
  map.getCanvas().style.cursor = cursor;
}

function openPopup(map: MapLibreMap, lngLat: LngLat, html: string) {
  new Popup({ closeButton: true, maxWidth: '260px' }).setLngLat(lngLat).setHTML(html).addTo(map);
}

function escapeHtml(s: string): string {
  const map: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  return s.replace(/[&<>"']/g, (c) => map[c]!);
}

/** Geodesic destination point (spherical, same R as mapStore's haversineM so
 *  ring geometry and distance math agree). */
function destPoint(lat: number, lng: number, bearingDeg: number, distM: number): [number, number] {
  const R = 6_378_137;
  const brng = (bearingDeg * Math.PI) / 180;
  const lat1 = (lat * Math.PI) / 180;
  const lng1 = (lng * Math.PI) / 180;
  const dR = distM / R;
  const lat2 = Math.asin(Math.sin(lat1) * Math.cos(dR) + Math.cos(lat1) * Math.sin(dR) * Math.cos(brng));
  const lng2 =
    lng1 +
    Math.atan2(Math.sin(brng) * Math.sin(dR) * Math.cos(lat1), Math.cos(dR) - Math.sin(lat1) * Math.sin(lat2));
  return [(lat2 * 180) / Math.PI, (((lng2 * 180) / Math.PI + 540) % 360) - 180];
}

/** Polygon ring approximating a geodesic circle of `radiusM` around
 *  (lat,lng), in GeoJSON [lng, lat] coordinate order. */
function circleRingCoords(lat: number, lng: number, radiusM: number, steps = 48): [number, number][] {
  const ring: [number, number][] = [];
  for (let i = 0; i <= steps; i++) {
    const [plat, plng] = destPoint(lat, lng, (360 * i) / steps, radiusM);
    ring.push([plng, plat]);
  }
  return ring;
}

interface LabelItem {
  id: string;
  lat: number;
  lng: number;
  text: string;
  color: string;
}

/** DOM-marker label pool shared by every "permanent tooltip" in this file.
 *  ponytail: MapLibre GL symbol layers need a self-hosted glyph/PBF server to
 *  render text — none exists here, and standing one up would be new
 *  self-hosted infra, out of Stage 2 scope, and works against the migration
 *  doc's own "no API key / self-hostable / air-gap friendly" criterion (§2).
 *  Leaflet's "permanent tooltip" was already a DOM element, not canvas text —
 *  this is the same technique, pooled/imperative instead of one React
 *  component per marker. */
function useLabelMarkers(map: MapLibreMap | null, items: LabelItem[]) {
  const poolRef = useRef<Map<string, MglMarker>>(new Map());

  useEffect(() => {
    if (!map) return;
    const pool = poolRef.current;
    const seen = new Set<string>();
    for (const item of items) {
      seen.add(item.id);
      let marker = pool.get(item.id);
      if (!marker) {
        const el = document.createElement('div');
        el.className = 'ng-map-label';
        el.style.pointerEvents = 'none';
        el.style.fontWeight = '700';
        el.style.fontSize = '10px';
        marker = new MglMarker({ element: el, anchor: 'bottom', offset: [0, -14] })
          .setLngLat([item.lng, item.lat])
          .addTo(map);
        pool.set(item.id, marker);
      } else {
        marker.setLngLat([item.lng, item.lat]);
      }
      const el = marker.getElement();
      if (el.textContent !== item.text) el.textContent = item.text;
      el.style.color = item.color;
    }
    for (const [id, marker] of pool) {
      if (!seen.has(id)) {
        marker.remove();
        pool.delete(id);
      }
    }
  }, [map, items]);

  // Cleanup only on true unmount — deliberately separate from the sync effect
  // above so a `map` identity check never nukes and rebuilds the whole pool.
  useEffect(
    () => () => {
      for (const marker of poolRef.current.values()) marker.remove();
      poolRef.current.clear();
    },
    [],
  );
}

/* -------------------------------------------------------------------------- */
/* Legacy mapStore devices — coverage rings + dots + labels + popup            */
/* -------------------------------------------------------------------------- */
const COVERAGE_RINGS = [
  { pct: 0.25, color: '#34C759', opacity: 0.2 }, // strong core
  { pct: 0.5, color: '#A3E635', opacity: 0.13 },
  { pct: 0.75, color: '#FFCC00', opacity: 0.09 },
  { pct: 1.0, color: '#FF453A', opacity: 0.05 }, // weak edge
] as const;

const KIND_COLOR: Record<MapDeviceKind, string> = {
  ap: '#5856D6',
  cpe: '#007AFF',
  tower: '#FF9F0A',
};

const DEV_RING_SRC = 'ng-dev-rings';
const DEV_RING_FILL = 'ng-dev-rings-fill';
const DEV_RING_LINE = 'ng-dev-rings-line';
const DEV_POINT_SRC = 'ng-dev-points';
const DEV_POINT_LAYER = 'ng-dev-points-circle';

function devicesRingsFC(devices: MapDevice[]): GeoJSON.FeatureCollection {
  const features: GeoJSON.Feature[] = [];
  for (const d of devices) {
    if (d.kind === 'cpe') continue;
    for (const ring of COVERAGE_RINGS) {
      features.push({
        type: 'Feature',
        geometry: { type: 'Polygon', coordinates: [circleRingCoords(d.lat, d.lng, d.range * ring.pct)] },
        properties: { color: ring.color, opacity: ring.opacity },
      });
    }
  }
  return { type: 'FeatureCollection', features };
}

function devicesPointsFC(devices: MapDevice[], selectedId: string | null): GeoJSON.FeatureCollection {
  return {
    type: 'FeatureCollection',
    features: devices.map((d) => ({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [d.lng, d.lat] },
      properties: {
        id: d.id,
        selected: d.id === selectedId,
        color: KIND_COLOR[d.kind],
        name: d.name,
        kind: d.kind,
        txPower: d.txPower,
        frequency: d.frequency,
        antennaHeight: d.antennaHeight,
        range: d.range,
        ip: d.ip,
        lat: d.lat,
        lng: d.lng,
      },
    })),
  };
}

function deviceInfoHtml(p: Record<string, unknown>): string {
  const color = String(p.color);
  const ip = p.ip ? `<p class="ng-popup-ip">${escapeHtml(String(p.ip))}</p>` : '';
  return `<div class="ng-popup-body">
    <p class="ng-popup-title" style="color:${color}">${escapeHtml(String(p.name))}</p>
    <p class="ng-popup-sub">${escapeHtml(String(p.kind)).toUpperCase()} &middot; ${p.frequency} GHz &middot; ${p.txPower} dBm TX</p>
    <p class="ng-popup-sub2">Antenna: ${p.antennaHeight} m AGL &middot; Range: ${p.range} m</p>
    <p class="ng-popup-coord">${Number(p.lat).toFixed(6)}, ${Number(p.lng).toFixed(6)}</p>
    ${ip}
  </div>`;
}

function DeviceLayer() {
  const map = useGlobeMap();
  const devices = useMapStore((s) => s.deviceList());
  const selectedId = useMapStore((s) => s.selectedDeviceId);
  const selectDevice = useMapStore((s) => s.selectDevice);

  useEffect(() => {
    if (!map) return;
    ensureSource(map, DEV_RING_SRC);
    ensureLayer(map, {
      id: DEV_RING_FILL,
      type: 'fill',
      source: DEV_RING_SRC,
      paint: { 'fill-color': ['get', 'color'], 'fill-opacity': ['get', 'opacity'] },
    });
    ensureLayer(map, {
      id: DEV_RING_LINE,
      type: 'line',
      source: DEV_RING_SRC,
      paint: { 'line-color': ['get', 'color'], 'line-opacity': ['get', 'opacity'] },
    });
    ensureSource(map, DEV_POINT_SRC);
    ensureLayer(map, {
      id: DEV_POINT_LAYER,
      type: 'circle',
      source: DEV_POINT_SRC,
      paint: {
        'circle-radius': ['case', ['get', 'selected'], 14, 10],
        'circle-color': ['get', 'color'],
        'circle-opacity': 0.92,
        'circle-stroke-color': ['case', ['get', 'selected'], '#ffffff', ['get', 'color']],
        'circle-stroke-width': ['case', ['get', 'selected'], 3, 2],
      },
    });

    const onClick = (e: MapLayerMouseEvent) => {
      if (useMapStore.getState().tool === 'measure') return; // the click picks a link end
      const f = e.features?.[0];
      if (!f?.properties) return;
      selectDevice(String(f.properties.id));
      openPopup(map, e.lngLat, deviceInfoHtml(f.properties));
    };
    const enter = () => setCursor(map, 'pointer');
    const leave = () => setCursor(map, '');
    map.on('click', DEV_POINT_LAYER, onClick);
    map.on('mouseenter', DEV_POINT_LAYER, enter);
    map.on('mouseleave', DEV_POINT_LAYER, leave);

    return () => {
      map.off('click', DEV_POINT_LAYER, onClick);
      map.off('mouseenter', DEV_POINT_LAYER, enter);
      map.off('mouseleave', DEV_POINT_LAYER, leave);
      teardown(map, DEV_RING_SRC, [DEV_RING_FILL, DEV_RING_LINE]);
      teardown(map, DEV_POINT_SRC, [DEV_POINT_LAYER]);
    };
  }, [map, selectDevice]);

  useEffect(() => {
    if (!map) return;
    setSourceData(map, DEV_RING_SRC, devicesRingsFC(devices));
    setSourceData(map, DEV_POINT_SRC, devicesPointsFC(devices, selectedId));
  }, [map, devices, selectedId]);

  const labels = useMemo<LabelItem[]>(
    () => devices.map((d) => ({ id: d.id, lat: d.lat, lng: d.lng, text: d.name, color: KIND_COLOR[d.kind] })),
    [devices],
  );
  useLabelMarkers(map, labels);

  return null;
}

/* -------------------------------------------------------------------------- */
/* Legacy mapStore links — LOS-aware polylines + popup                         */
/* -------------------------------------------------------------------------- */
const LINK_SRC = 'ng-links';
const LINK_SOLID = 'ng-links-solid';
const LINK_BLOCKED = 'ng-links-blocked';
const LINK_PARTIAL = 'ng-links-partial';
const LINK_LAYER_IDS = [LINK_SOLID, LINK_BLOCKED, LINK_PARTIAL];

function legacyLinksFC(links: MapLink[], devById: Map<string, MapDevice>): GeoJSON.FeatureCollection {
  const features: GeoJSON.Feature[] = [];
  for (const link of links) {
    const from = devById.get(link.fromId);
    const to = devById.get(link.toId);
    if (!from || !to) continue;
    const dash = link.los === 'blocked' ? 'blocked' : link.los === 'partial' ? 'partial' : 'solid';
    const losLabel =
      link.los === 'clear'
        ? 'Line of sight: Clear'
        : link.los === 'partial'
          ? 'Partial Fresnel obstruction'
          : link.los === 'blocked'
            ? 'LOS blocked'
            : 'LOS unknown (checking…)';
    const losColor =
      link.los === 'clear' ? '#34C759' : link.los === 'partial' ? '#FFCC00' : link.los === 'blocked' ? '#FF453A' : '#8E8E93';
    features.push({
      type: 'Feature',
      geometry: {
        type: 'LineString',
        coordinates: [
          [from.lng, from.lat],
          [to.lng, to.lat],
        ],
      },
      properties: {
        color: linkColor(link),
        dash,
        width: link.los === 'blocked' ? 2 : 2.5,
        opacity: link.los === 'blocked' ? 0.7 : 0.9,
        effectiveRssi: link.rssi - link.obstructionDb,
        distance: link.distance,
        rssi: link.rssi,
        rainDb: link.rainDb,
        obstructionDb: link.obstructionDb,
        fresnelM: link.fresnelM,
        losLabel,
        losColor,
        fromName: from.name,
        toName: to.name,
      },
    });
  }
  return { type: 'FeatureCollection', features };
}

function linkInfoHtml(p: Record<string, unknown>): string {
  const rain = Number(p.rainDb) > 0 ? `<p>Rain fade: &minus;${Number(p.rainDb).toFixed(1)} dB</p>` : '';
  const obstr =
    Number(p.obstructionDb) > 0 ? `<p>Terrain loss: &minus;${Number(p.obstructionDb).toFixed(1)} dB</p>` : '';
  return `<div class="ng-popup-body">
    <p class="ng-popup-title" style="color:${p.color}">RSSI: ${Number(p.effectiveRssi).toFixed(1)} dBm</p>
    <div class="ng-popup-sub">
      <p>Distance: ${Number(p.distance).toLocaleString()} m</p>
      <p>FSPL RSSI: ${Number(p.rssi).toFixed(1)} dBm</p>
      ${rain}${obstr}
      <p>Fresnel r&#8321;: ${p.fresnelM} m</p>
    </div>
    <p class="ng-popup-los" style="color:${p.losColor}">${escapeHtml(String(p.losLabel))}</p>
    <p class="ng-popup-coord">${escapeHtml(String(p.fromName))} &rarr; ${escapeHtml(String(p.toName))}</p>
  </div>`;
}

function LinkLayer() {
  const map = useGlobeMap();
  const links = useMapStore((s) => s.linkList());
  const devById = useMapStore((s) => s.devices);

  useEffect(() => {
    if (!map) return;
    ensureSource(map, LINK_SRC);
    const basePaint = {
      'line-color': ['get', 'color'],
      'line-width': ['get', 'width'],
      'line-opacity': ['get', 'opacity'],
    };
    ensureLayer(map, { id: LINK_SOLID, type: 'line', source: LINK_SRC, paint: basePaint, filter: ['==', ['get', 'dash'], 'solid'] });
    ensureLayer(map, {
      id: LINK_BLOCKED,
      type: 'line',
      source: LINK_SRC,
      paint: { ...basePaint, 'line-dasharray': [1.4, 1] },
      filter: ['==', ['get', 'dash'], 'blocked'],
    });
    ensureLayer(map, {
      id: LINK_PARTIAL,
      type: 'line',
      source: LINK_SRC,
      paint: { ...basePaint, 'line-dasharray': [2.4, 0.8] },
      filter: ['==', ['get', 'dash'], 'partial'],
    });

    const onClick = (e: MapLayerMouseEvent) => {
      if (useMapStore.getState().tool === 'measure') return; // the click picks a link end
      const f = e.features?.[0];
      if (!f?.properties) return;
      openPopup(map, e.lngLat, linkInfoHtml(f.properties));
    };
    const enter = () => setCursor(map, 'pointer');
    const leave = () => setCursor(map, '');
    for (const id of LINK_LAYER_IDS) {
      map.on('click', id, onClick);
      map.on('mouseenter', id, enter);
      map.on('mouseleave', id, leave);
    }

    return () => {
      for (const id of LINK_LAYER_IDS) {
        map.off('click', id, onClick);
        map.off('mouseenter', id, enter);
        map.off('mouseleave', id, leave);
      }
      teardown(map, LINK_SRC, LINK_LAYER_IDS);
    };
  }, [map]);

  useEffect(() => {
    if (!map) return;
    setSourceData(map, LINK_SRC, legacyLinksFC(links, devById));
  }, [map, links, devById]);

  return null;
}

/* -------------------------------------------------------------------------- */
/* Topology nodes/links — real backend graph with lat/lon                      */
/* -------------------------------------------------------------------------- */
const NODE_KIND_COLOR: Record<string, string> = {
  router: '#2F6BFF',
  switch: '#27C28B',
  host: '#8A93A6',
  ap: '#7C5CFC',
  cpe: '#007AFF',
  olt: '#F5A623',
  firewall: '#FF4D4F',
  server: '#27B5C2',
  cloud: '#6B7280',
};

const NODE_KIND_LABEL: Record<string, string> = {
  router: 'RTR', switch: 'SW', host: 'HOST',
  ap: 'AP', cpe: 'CPE', olt: 'OLT',
  firewall: 'FW', server: 'SRV', cloud: 'CLD',
};

function nodeForEndpoint(ref: string, nodeById: Map<string, NodeModel>): NodeModel | undefined {
  const direct = nodeById.get(ref);
  if (direct) return direct;
  for (const n of nodeById.values()) {
    if (n.interfaces.some((i) => i.id === ref)) return n;
  }
  return undefined;
}

function topoNodesFC(nodes: NodeModel[], selectedId: string | null): GeoJSON.FeatureCollection {
  return {
    type: 'FeatureCollection',
    features: nodes.map((n) => ({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [n.lon as number, n.lat as number] },
      properties: {
        id: n.id,
        selected: n.id === selectedId,
        color: NODE_KIND_COLOR[n.kind] ?? '#8A93A6',
        name: n.name,
        kind: kindLabel(n),
        status: n.status,
        lat: n.lat,
        lon: n.lon,
      },
    })),
  };
}

function topoNodeInfoHtml(p: Record<string, unknown>): string {
  return `<div class="ng-popup-body">
    <p class="ng-popup-title" style="color:${p.color}">${escapeHtml(String(p.name))}</p>
    <p class="ng-popup-sub">${escapeHtml(String(p.kind)).toUpperCase()} &middot; ${escapeHtml(String(p.status))}</p>
    <p class="ng-popup-coord">${Number(p.lat).toFixed(6)}, ${Number(p.lon).toFixed(6)}</p>
  </div>`;
}

function topoLinksFC(links: LinkModel[], nodeById: Map<string, NodeModel>): GeoJSON.FeatureCollection {
  const features: GeoJSON.Feature[] = [];
  for (const link of links) {
    const a = nodeForEndpoint(link.a_iface, nodeById);
    const b = nodeForEndpoint(link.b_iface, nodeById);
    if (!a || !b || a.lat == null || a.lon == null || b.lat == null || b.lon == null) continue;
    const wireless = link.type === 'wireless';
    features.push({
      type: 'Feature',
      geometry: {
        type: 'LineString',
        coordinates: [
          [a.lon, a.lat],
          [b.lon, b.lat],
        ],
      },
      properties: {
        id: link.id,
        wireless,
        color: wireless ? '#7C5CFC' : '#27B5C2',
        midLng: (a.lon + b.lon) / 2,
        midLat: (a.lat + b.lat) / 2,
        label: `${a.name} ↔ ${b.name}, ${link.type}`,
      },
    });
  }
  return { type: 'FeatureCollection', features };
}

const TNODE_SRC = 'ng-topo-nodes';
const TNODE_LAYER = 'ng-topo-nodes-circle';

function TopologyNodeLayer() {
  const map = useGlobeMap();
  const nodes = useTopologyStore((s) => s.nodeList());
  const selectedId = useTopologyStore((s) => s.selectedNodeId);
  const select = useTopologyStore((s) => s.select);
  const geoNodes = useMemo(() => nodes.filter((n) => n.lat != null && n.lon != null), [nodes]);

  useEffect(() => {
    if (!map) return;
    ensureSource(map, TNODE_SRC);
    ensureLayer(map, {
      id: TNODE_LAYER,
      type: 'circle',
      source: TNODE_SRC,
      paint: {
        'circle-radius': ['case', ['get', 'selected'], 12, 8],
        'circle-color': ['get', 'color'],
        'circle-opacity': 0.9,
        'circle-stroke-color': ['case', ['get', 'selected'], '#ffffff', ['get', 'color']],
        'circle-stroke-width': ['case', ['get', 'selected'], 3, 2],
      },
    });

    const onClick = (e: MapLayerMouseEvent) => {
      if (useMapStore.getState().tool === 'measure') return; // the click picks a link end
      const f = e.features?.[0];
      if (!f?.properties) return;
      select({ nodeId: String(f.properties.id) });
      openPopup(map, e.lngLat, topoNodeInfoHtml(f.properties));
    };
    const enter = () => setCursor(map, 'pointer');
    const leave = () => setCursor(map, '');
    map.on('click', TNODE_LAYER, onClick);
    map.on('mouseenter', TNODE_LAYER, enter);
    map.on('mouseleave', TNODE_LAYER, leave);

    return () => {
      map.off('click', TNODE_LAYER, onClick);
      map.off('mouseenter', TNODE_LAYER, enter);
      map.off('mouseleave', TNODE_LAYER, leave);
      teardown(map, TNODE_SRC, [TNODE_LAYER]);
    };
  }, [map, select]);

  useEffect(() => {
    if (!map) return;
    setSourceData(map, TNODE_SRC, topoNodesFC(geoNodes, selectedId));
  }, [map, geoNodes, selectedId]);

  const labels = useMemo<LabelItem[]>(
    () =>
      geoNodes.map((n) => ({
        id: n.id,
        lat: n.lat as number,
        lng: n.lon as number,
        text: `[${n.intent?.map_role === 'tower' ? 'TWR' : NODE_KIND_LABEL[n.kind] ?? n.kind.toUpperCase()}] ${n.name}`,
        color: NODE_KIND_COLOR[n.kind] ?? '#8A93A6',
      })),
    [geoNodes],
  );
  useLabelMarkers(map, labels);

  return null;
}

const TLINK_SRC = 'ng-topo-links';
const TLINK_CABLED = 'ng-topo-links-cabled';
const TLINK_WIRELESS = 'ng-topo-links-wireless';

function TopologyLinkLayer() {
  const map = useGlobeMap();
  const links = useTopologyStore((s) => s.linkList());
  const nodeById = useTopologyStore((s) => s.nodes);

  useEffect(() => {
    if (!map) return;
    ensureSource(map, TLINK_SRC);
    ensureLayer(map, {
      id: TLINK_CABLED,
      type: 'line',
      source: TLINK_SRC,
      paint: { 'line-color': ['get', 'color'], 'line-width': 2, 'line-opacity': 0.85 },
      filter: ['==', ['get', 'wireless'], false],
    });
    ensureLayer(map, {
      id: TLINK_WIRELESS,
      type: 'line',
      source: TLINK_SRC,
      paint: { 'line-color': ['get', 'color'], 'line-width': 2, 'line-opacity': 0.85, 'line-dasharray': [1.5, 1] },
      filter: ['==', ['get', 'wireless'], true],
    });
    return () => teardown(map, TLINK_SRC, [TLINK_CABLED, TLINK_WIRELESS]);
  }, [map]);

  const fc = useMemo(() => topoLinksFC(links, nodeById), [links, nodeById]);
  useEffect(() => {
    if (map) setSourceData(map, TLINK_SRC, fc);
  }, [map, fc]);

  const labels = useMemo<LabelItem[]>(
    () =>
      fc.features.map((f) => {
        const p = f.properties as { id: string; midLat: number; midLng: number; label: string };
        return { id: `tlink-${p.id}`, lat: p.midLat, lng: p.midLng, text: p.label, color: 'var(--ng-fg)' };
      }),
    [fc],
  );
  useLabelMarkers(map, labels);

  return null;
}

/* -------------------------------------------------------------------------- */
/* Sites (NG-PH-01, UISP-parity P2) — geo-located sites, clickable → popup.    */
/* Sites have no WS events (physical plant isn't broadcast); this shares the   */
/* same `['topology', projectId]` react-query cache App.tsx already primes,   */
/* so no extra request, and `invalidateQueries` after create/delete refreshes  */
/* it same as RackElevationPanel does for racks/cables.                       */
/* -------------------------------------------------------------------------- */
function useTopologyQuery() {
  const projectId = useUiStore((s) => s.projectId);
  return useQuery({
    queryKey: ['topology', projectId],
    queryFn: () => projectsApi.topology(projectId!),
    enabled: !!projectId,
  });
}

export function useSites(): Site[] {
  return useTopologyQuery().data?.sites ?? [];
}

const SITE_SRC = 'ng-sites';
const SITE_LAYER = 'ng-sites-circle';
// ponytail-debt: raw hex, not a theme token — matches NODE_KIND_COLOR/
// OSM_KIND_COLOR above, the existing (and only) convention for MapLibre
// `paint` colors in this file. MapLibre GL JS paint properties take literal
// hex/rgba/expressions, not CSS custom properties, so there is no live
// token-feed bridge to plug into today; grepped for one before adding this
// (`getComputedStyle`/`--ng-` reads only exist for one DOM inline style at
// GlobeBasemap, not for any `paint:` object). Upgrade path if this needs to
// react to theme swaps: read `getComputedStyle(document.documentElement)
// .getPropertyValue('--ng-success')` once and feed it into `ensureLayer`.
const SITE_COLOR = '#27C28B'; // == theme `success` token's light value

function sitesFC(sites: Site[]): GeoJSON.FeatureCollection {
  return {
    type: 'FeatureCollection',
    features: sites
      .filter((s) => s.lat != null && s.lon != null)
      .map((s) => ({
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [s.lon as number, s.lat as number] },
        properties: { id: s.id, name: s.name },
      })),
  };
}

function TopologySiteLayer({ onSiteClick }: { onSiteClick: (site: Site, px: { x: number; y: number }) => void }) {
  const map = useGlobeMap();
  const sites = useSites();
  const geoSites = useMemo(() => sites.filter((s) => s.lat != null && s.lon != null), [sites]);
  // ponytail: the click handler below is bound once per map instance; a ref
  // keeps it reading the latest site list without re-binding the listener.
  const geoSitesRef = useRef(geoSites);
  geoSitesRef.current = geoSites;
  // Same for the callback: it is a new function on every MapView render, and as a dependency it rebuilt the layer
  // empty each time, so the site dots vanished and could not be clicked.
  const onSiteClickRef = useRef(onSiteClick);
  onSiteClickRef.current = onSiteClick;

  useEffect(() => {
    if (!map) return;
    ensureSource(map, SITE_SRC);
    ensureLayer(map, {
      id: SITE_LAYER,
      type: 'circle',
      source: SITE_SRC,
      paint: {
        'circle-radius': 10,
        'circle-color': SITE_COLOR,
        'circle-opacity': 0.25,
        'circle-stroke-color': SITE_COLOR,
        'circle-stroke-width': 2,
      },
    });

    const onClick = (e: MapLayerMouseEvent) => {
      if (useMapStore.getState().tool === 'measure') return; // the click picks a link end
      const f = e.features?.[0];
      if (!f?.properties) return;
      const site = geoSitesRef.current.find((s) => s.id === f.properties!.id);
      if (site) onSiteClickRef.current(site, { x: e.point.x, y: e.point.y });
    };
    const enter = () => setCursor(map, 'pointer');
    const leave = () => setCursor(map, '');
    map.on('click', SITE_LAYER, onClick);
    map.on('mouseenter', SITE_LAYER, enter);
    map.on('mouseleave', SITE_LAYER, leave);

    return () => {
      map.off('click', SITE_LAYER, onClick);
      map.off('mouseenter', SITE_LAYER, enter);
      map.off('mouseleave', SITE_LAYER, leave);
      teardown(map, SITE_SRC, [SITE_LAYER]);
    };
  }, [map]);

  useEffect(() => {
    if (map) setSourceData(map, SITE_SRC, sitesFC(geoSites));
  }, [map, geoSites]);

  const labels = useMemo<LabelItem[]>(
    () => geoSites.map((s) => ({ id: `site-${s.id}`, lat: s.lat as number, lng: s.lon as number, text: s.name, color: 'var(--ng-success)' })),
    [geoSites],
  );
  useLabelMarkers(map, labels);

  return null;
}

/* -------------------------------------------------------------------------- */
/* OSM towers/buildings — reference-only overlays fed by Overpass              */
/* -------------------------------------------------------------------------- */
const OSM_KIND_COLOR: Record<string, string> = {
  bts: '#FF6B00',
  mast: '#E040FB',
  microwave: '#00E5FF',
  broadcast: '#FFD600',
};

const OSM_KIND_LABEL: Record<string, string> = {
  bts: 'BTS',
  mast: 'MAST',
  microwave: 'MW',
  broadcast: 'TX',
};

const TOWER_SRC = 'ng-osm-towers';
const TOWER_LAYER = 'ng-osm-towers-circle';

function towersFC(towers: OsmTower[]): GeoJSON.FeatureCollection {
  return {
    type: 'FeatureCollection',
    features: towers.map((t) => {
      const kind = towerKind(t);
      return {
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [t.lng, t.lat] },
        properties: {
          id: t.id,
          color: OSM_KIND_COLOR[kind] ?? '#FF6B00',
          label: OSM_KIND_LABEL[kind] ?? 'BTS',
          name: towerLabel(t),
          operator: t.tags.operator ?? '',
          height: t.tags.height ?? '',
          lat: t.lat,
          lng: t.lng,
        },
      };
    }),
  };
}

function osmTowerInfoHtml(p: Record<string, unknown>): string {
  const operator = p.operator ? `<p class="ng-popup-sub2">Operator: ${escapeHtml(String(p.operator))}</p>` : '';
  const height = p.height ? `<p class="ng-popup-sub2">Height: ${escapeHtml(String(p.height))} m</p>` : '';
  return `<div class="ng-popup-body">
    <p class="ng-popup-title" style="color:${p.color}">${escapeHtml(String(p.name))}</p>
    <p class="ng-popup-sub">OSM ID: ${p.id} &middot; Type: ${escapeHtml(String(p.label))}</p>
    ${operator}${height}
    <p class="ng-popup-coord">${Number(p.lat).toFixed(6)}, ${Number(p.lng).toFixed(6)}</p>
    <p class="ng-popup-attrib">Source: OpenStreetMap contributors</p>
  </div>`;
}

function OsmTowerLayer() {
  const map = useGlobeMap();
  const [towers, setTowers] = useState<OsmTower[]>([]);
  const [loading, setLoading] = useState(false);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const safetyRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const reqSeqRef = useRef(0);

  useEffect(() => {
    if (!map) return;
    ensureSource(map, TOWER_SRC);
    ensureLayer(
      map,
      {
        id: TOWER_LAYER,
        type: 'circle',
        source: TOWER_SRC,
        paint: {
          'circle-radius': 6,
          'circle-opacity': 0,
          'circle-stroke-color': ['get', 'color'],
          'circle-stroke-width': 1.5,
          'circle-stroke-opacity': 0.55,
        },
      },
      firstVectorLayerId(map),
    );
    const onClick = (e: MapLayerMouseEvent) => {
      if (useMapStore.getState().tool === 'measure') return; // the click picks a link end
      const f = e.features?.[0];
      if (!f?.properties) return;
      openPopup(map, e.lngLat, osmTowerInfoHtml(f.properties));
    };
    const enter = () => setCursor(map, 'pointer');
    const leave = () => setCursor(map, '');
    map.on('click', TOWER_LAYER, onClick);
    map.on('mouseenter', TOWER_LAYER, enter);
    map.on('mouseleave', TOWER_LAYER, leave);

    return () => {
      map.off('click', TOWER_LAYER, onClick);
      map.off('mouseenter', TOWER_LAYER, enter);
      map.off('mouseleave', TOWER_LAYER, leave);
      teardown(map, TOWER_SRC, [TOWER_LAYER]);
    };
  }, [map]);

  useEffect(() => {
    if (!map) return;
    let mounted = true;
    const clearSafety = () => {
      if (safetyRef.current) {
        clearTimeout(safetyRef.current);
        safetyRef.current = null;
      }
    };
    const load = () => {
      if (map.getZoom() < 12) {
        setTowers([]);
        setLoading(false);
        clearSafety();
        return;
      }
      if (debounceRef.current) clearTimeout(debounceRef.current);
      debounceRef.current = setTimeout(() => {
        const b = map.getBounds();
        const seq = ++reqSeqRef.current;
        setLoading(true);
        clearSafety();
        safetyRef.current = setTimeout(() => {
          if (mounted) setLoading(false);
        }, 27_000);

        fetchOsmTowers(b.getSouth(), b.getWest(), b.getNorth(), b.getEast())
          .then((result) => {
            if (!mounted || seq !== reqSeqRef.current) return;
            setTowers(result);
          })
          .catch(() => {
            if (!mounted || seq !== reqSeqRef.current) return;
            setTowers([]);
          })
          .finally(() => {
            if (!mounted || seq !== reqSeqRef.current) return;
            clearSafety();
            setLoading(false);
          });
      }, 600);
    };

    map.on('moveend', load);
    map.on('zoomend', load);
    load();

    return () => {
      mounted = false;
      map.off('moveend', load);
      map.off('zoomend', load);
      if (debounceRef.current) clearTimeout(debounceRef.current);
      clearSafety();
    };
  }, [map]);

  useEffect(() => {
    if (!map) return;
    setSourceData(map, TOWER_SRC, towersFC(towers));
  }, [map, towers]);

  const labels = useMemo<LabelItem[]>(
    () =>
      towers.map((t) => {
        const kind = towerKind(t);
        return {
          id: String(t.id),
          lat: t.lat,
          lng: t.lng,
          text: `[${OSM_KIND_LABEL[kind] ?? 'BTS'}] ${towerLabel(t)}`,
          color: OSM_KIND_COLOR[kind] ?? '#FF6B00',
        };
      }),
    [towers],
  );
  useLabelMarkers(map, labels);

  return loading ? (
    // left-[180px]: the pre-bleed `left-[60px]` re-based onto x=0 (was x=120
    // inside the old rail-inset container) — same CHROME_INSET math as
    // the toolbar/search box, just a different original offset.
    <div
      className={cn('pointer-events-none absolute left-[180px] top-2 rounded-md px-2 py-0.5 text-[10px]', zc.workspace)}
      style={{ background: 'rgba(0,0,0,0.65)', color: '#FF6B00' }}
    >
      Loading OSM towers…
    </div>
  ) : null;
}

const BLDG_SRC = 'ng-osm-buildings';
const BLDG_LAYER = 'ng-osm-buildings-fill';

function OsmBuildingsLayer({ densityMode }: { densityMode: boolean }) {
  const map = useGlobeMap();
  const [buildings, setBuildings] = useState<OsmBuilding[]>([]);
  const [loading, setLoading] = useState(false);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const safetyRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const reqSeqRef = useRef(0);

  useEffect(() => {
    if (!map) return;
    ensureSource(map, BLDG_SRC);
    ensureLayer(
      map,
      {
        id: BLDG_LAYER,
        type: 'fill',
        source: BLDG_SRC,
        paint: { 'fill-color': ['get', 'color'], 'fill-opacity': ['get', 'fillOpacity'] },
      },
      firstVectorLayerId(map),
    );
    return () => teardown(map, BLDG_SRC, [BLDG_LAYER]);
  }, [map]);

  useEffect(() => {
    if (!map) return;
    let mounted = true;
    const clearSafety = () => {
      if (safetyRef.current) {
        clearTimeout(safetyRef.current);
        safetyRef.current = null;
      }
    };
    const load = () => {
      if (map.getZoom() < 16) {
        setBuildings([]);
        setLoading(false);
        clearSafety();
        return;
      }
      if (debounceRef.current) clearTimeout(debounceRef.current);
      debounceRef.current = setTimeout(() => {
        const b = map.getBounds();
        const seq = ++reqSeqRef.current;
        setLoading(true);
        clearSafety();
        safetyRef.current = setTimeout(() => {
          if (mounted) setLoading(false);
        }, 27_000);

        fetchOsmBuildings(b.getSouth(), b.getWest(), b.getNorth(), b.getEast())
          .then((result) => {
            if (!mounted || seq !== reqSeqRef.current) return;
            setBuildings(result);
          })
          .catch(() => {
            if (!mounted || seq !== reqSeqRef.current) return;
            setBuildings([]);
          })
          .finally(() => {
            if (!mounted || seq !== reqSeqRef.current) return;
            clearSafety();
            setLoading(false);
          });
      }, 600);
    };

    map.on('moveend', load);
    map.on('zoomend', load);
    load();

    return () => {
      mounted = false;
      map.off('moveend', load);
      map.off('zoomend', load);
      if (debounceRef.current) clearTimeout(debounceRef.current);
      clearSafety();
    };
  }, [map]);

  useEffect(() => {
    if (!map) return;
    const colors = densityMode ? densityColors(buildings.map((b) => b.center)) : null;
    const fc: GeoJSON.FeatureCollection = {
      type: 'FeatureCollection',
      features: buildings.map((b, i) => ({
        type: 'Feature',
        geometry: { type: 'Polygon', coordinates: [b.ring.map(([lat, lng]) => [lng, lat])] },
        properties: {
          color: (colors ? colors[i] : null) ?? '#4C9AFF',
          fillOpacity: densityMode ? 0.55 : 0.2,
        },
      })),
    };
    setSourceData(map, BLDG_SRC, fc);
  }, [map, buildings, densityMode]);

  return loading ? (
    <div
      className={cn('pointer-events-none absolute left-[180px] top-2 rounded-md px-2 py-0.5 text-[10px]', zc.workspace)}
      style={{ background: 'rgba(0,0,0,0.65)', color: '#4C9AFF' }}
    >
      {densityMode ? 'Loading density…' : 'Loading buildings…'}
    </div>
  ) : null;
}

/* -------------------------------------------------------------------------- */
/* Geocoding search result — flyTo + temporary marker                          */
/* -------------------------------------------------------------------------- */
const SEARCH_SRC = 'ng-search-result';
const SEARCH_LAYER = 'ng-search-result-circle';

function SearchResultLayer() {
  const map = useGlobeMap();
  const result = useMapStore((s) => s.searchResult);

  useEffect(() => {
    if (!map) return;
    ensureSource(map, SEARCH_SRC);
    ensureLayer(map, {
      id: SEARCH_LAYER,
      type: 'circle',
      source: SEARCH_SRC,
      paint: {
        'circle-radius': 9,
        'circle-color': '#FF9F0A',
        'circle-opacity': 0.35,
        'circle-stroke-color': '#FF9F0A',
        'circle-stroke-width': 3,
      },
    });
    return () => teardown(map, SEARCH_SRC, [SEARCH_LAYER]);
  }, [map]);

  useEffect(() => {
    if (!map) return;
    const fc: GeoJSON.FeatureCollection = result
      ? {
          type: 'FeatureCollection',
          features: [
            {
              type: 'Feature',
              geometry: { type: 'Point', coordinates: [result.lng, result.lat] },
              properties: {},
            },
          ],
        }
      : EMPTY_FC;
    setSourceData(map, SEARCH_SRC, fc);
    if (result) map.flyTo({ center: [result.lng, result.lat], zoom: 16, duration: 1200 });
  }, [map, result]);

  const labels = useMemo<LabelItem[]>(
    () => (result ? [{ id: 'search-result', lat: result.lat, lng: result.lng, text: result.label, color: '#FF9F0A' }] : []),
    [result],
  );
  useLabelMarkers(map, labels);

  return null;
}

/* -------------------------------------------------------------------------- */
/* RF coverage raster — Stage 3, best-server RSSI overlay (design doc §4)      */
/* Ports the removed `L.imageOverlay` + custom `rfCoverage` pane straight to a */
/* MapLibre `image` source + `raster` layer — same canvas painting, same       */
/* debounce/stale-guard/safety-timeout as the OSM layers above, same beforeId  */
/* anchor (firstVectorLayerId) as OSM towers/buildings so the raster always    */
/* re-inserts above the basemap but below every vector overlay, matching the   */
/* old pane's z-index=350 (tilePane=200 < 350 < overlayPane=400).              */
/* -------------------------------------------------------------------------- */
const COVERAGE_SRC = 'ng-rf-coverage';
const COVERAGE_LAYER = 'ng-rf-coverage-raster';

function RfCoverageLayer() {
  const map = useGlobeMap();
  // N3.2: geo-placed real Node/Radio, not the client-only MapDevice.
  const nodeMap = useTopologyStore((s) => s.nodes);
  const opacity = useMapStore((s) => s.gisLayers['rf-coverage']?.opacity ?? 0.55);
  const [status, setStatus] = useState<'idle' | 'loading' | 'ok' | 'empty' | 'error'>('idle');
  const [siteCount, setSiteCount] = useState(0);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const safetyRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const reqSeqRef = useRef(0);

  const sites = useMemo<CoverageSite[]>(
    () =>
      Array.from(nodeMap.values())
        .filter((n) => n.kind === 'ap' && n.lat != null && n.lon != null)
        .map((n) => ({
          lat: n.lat!,
          lon: n.lon!,
          height_m: n.radio?.height_agl_m ?? 6,
          tx_power_dbm: n.radio?.tx_power_dbm ?? 20,
          tx_gain_dbi: n.radio?.antenna_gain_dbi ?? 14,
          freq_mhz: (n.radio?.frequency_ghz ?? 5.8) * 1000, // GHz → MHz
        })),
    [nodeMap],
  );

  useEffect(() => {
    if (!map) return;
    let mounted = true;
    const clearSafety = () => {
      if (safetyRef.current) {
        clearTimeout(safetyRef.current);
        safetyRef.current = null;
      }
    };
    const removeOverlay = () => {
      if (map.getLayer(COVERAGE_LAYER)) map.removeLayer(COVERAGE_LAYER);
      if (map.getSource(COVERAGE_SRC)) map.removeSource(COVERAGE_SRC);
    };

    const load = () => {
      setSiteCount(sites.length);
      if (sites.length === 0) {
        removeOverlay();
        setStatus('empty');
        clearSafety();
        return;
      }
      if (debounceRef.current) clearTimeout(debounceRef.current);
      debounceRef.current = setTimeout(() => {
        const b = map.getBounds();
        const south = b.getSouth();
        const west = b.getWest();
        const north = b.getNorth();
        const east = b.getEast();
        const midLat = (south + north) / 2;
        const midLon = (west + east) / 2;
        const widthM = haversineM(midLat, west, midLat, east);
        const heightM = haversineM(south, midLon, north, midLon);
        const { rows, cols } = coverageGrid(widthM / Math.max(heightM, 1e-6));

        const seq = ++reqSeqRef.current;
        setStatus('loading');
        clearSafety();
        safetyRef.current = setTimeout(() => {
          if (mounted && seq === reqSeqRef.current) setStatus('error');
        }, 12_000);

        rfApi
          .coverage({
            sites,
            technology: 'wifi_5ghz',
            model_id: 'fspl',
            rows,
            cols,
            min_lat: south,
            min_lon: west,
            max_lat: north,
            max_lon: east,
            rx_height_m: 1.5,
          })
          .then((res) => {
            if (!mounted || seq !== reqSeqRef.current) return;
            // Paint one pixel per cell; flip vertically (backend row 0 = south,
            // canvas y=0 = north) so the image aligns to its bounds below.
            const canvas = document.createElement('canvas');
            canvas.width = res.cols;
            canvas.height = res.rows;
            const ctx = canvas.getContext('2d');
            if (!ctx) return;
            for (let y = 0; y < res.rows; y++) {
              const srcRow = res.values[res.rows - 1 - y];
              for (let x = 0; x < res.cols; x++) {
                const dbm = srcRow?.[x] ?? -120;
                if (dbm < -95) continue;
                ctx.fillStyle = rssiRampCss(dbm);
                ctx.fillRect(x, y, 1, 1);
              }
            }
            const url = canvas.toDataURL();
            // MapLibre image-source coordinates: TL, TR, BR, BL, clockwise,
            // [lng, lat] each — confirmed against maplibre-gl.d.ts's own
            // documented example. North=top of the flipped canvas above.
            const coords: [[number, number], [number, number], [number, number], [number, number]] = [
              [res.bounds.min_lon, res.bounds.max_lat],
              [res.bounds.max_lon, res.bounds.max_lat],
              [res.bounds.max_lon, res.bounds.min_lat],
              [res.bounds.min_lon, res.bounds.min_lat],
            ];
            const existing = map.getSource(COVERAGE_SRC) as ImageSource | undefined;
            if (existing) {
              existing.updateImage({ url, coordinates: coords });
            } else {
              map.addSource(COVERAGE_SRC, { type: 'image', url, coordinates: coords });
              map.addLayer(
                { id: COVERAGE_LAYER, type: 'raster', source: COVERAGE_SRC, paint: { 'raster-opacity': opacity } },
                firstVectorLayerId(map),
              );
            }
            setStatus('ok');
          })
          .catch(() => {
            if (!mounted || seq !== reqSeqRef.current) return;
            removeOverlay();
            setStatus('error');
          })
          .finally(() => {
            if (!mounted || seq !== reqSeqRef.current) return;
            clearSafety();
          });
      }, 600);
    };

    map.on('moveend', load);
    map.on('zoomend', load);
    load();

    return () => {
      mounted = false;
      map.off('moveend', load);
      map.off('zoomend', load);
      if (debounceRef.current) clearTimeout(debounceRef.current);
      clearSafety();
      removeOverlay();
    };
    // opacity intentionally excluded — handled by the setPaintProperty effect below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, sites]);

  // Opacity is a cheap live update — never trigger a recompute for it.
  useEffect(() => {
    if (map?.getLayer(COVERAGE_LAYER)) map.setPaintProperty(COVERAGE_LAYER, 'raster-opacity', opacity);
  }, [map, opacity]);

  return (
    <div className={cn('pointer-events-none absolute bottom-10', CHROME_INSET, zc.workspace)}>
      <div className="rounded-xl border border-fg/15 bg-recess/60 px-3 py-2 shadow-glass backdrop-blur">
        <p className="mb-1.5 flex items-center gap-1.5 text-[9px] font-medium text-fg/40">
          RF Coverage
          {status === 'loading' && (
            <span className="inline-block h-2 w-2 animate-spin rounded-full border-2 border-fg/25 border-t-fg/70" />
          )}
        </p>

        {status === 'empty' ? (
          <p className="max-w-[150px] text-[10px] leading-snug text-fg/45">
            Place an AP or Tower to compute best-server coverage.
          </p>
        ) : status === 'error' ? (
          <p className="max-w-[150px] text-[10px] leading-snug text-danger/80">
            Coverage compute failed — pan or retry.
          </p>
        ) : (
          <>
            <div className="flex items-center gap-2">
              <span className="text-[10px] text-fg/60">−95</span>
              <span
                className="h-2.5 w-24 rounded-full"
                style={{
                  background: 'linear-gradient(90deg, #FF453A 0%, #FFCC00 40%, #A3E635 70%, #34C759 100%)',
                }}
              />
              <span className="text-[10px] text-fg/60">−55</span>
            </div>
            <p className="mt-1 text-[9px] text-fg/35">
              dBm, best-server, {siteCount} site{siteCount === 1 ? '' : 's'}
            </p>
          </>
        )}
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* RF PtP beam — the beam line between the two chosen RF-workspace endpoints. */
/* RfBeamLayer.tsx was deleted with the Leaflet render layer (Stage 1); this   */
/* ports it back as a GeoJSON source pair instead of reviving the file, since  */
/* it needs the same MapCtx this file already owns. Two line layers (solid/   */
/* dashed) reuse the LinkLayer convention above — MapLibre's line-dasharray    */
/* paint property isn't data-driven, so a boolean `dashed` property is a      */
/* `filter`, not a paint expression, exactly like LINK_SOLID/LINK_BLOCKED.     */
/* -------------------------------------------------------------------------- */
const BEAM_LINE_SRC = 'ng-rf-beam-line';
const BEAM_LINE_SOLID = 'ng-rf-beam-line-solid';
const BEAM_LINE_DASHED = 'ng-rf-beam-line-dashed';
const BEAM_LINE_IDS = [BEAM_LINE_SOLID, BEAM_LINE_DASHED];
const BEAM_RING_SRC = 'ng-rf-beam-rings';
const BEAM_RING_LAYER = 'ng-rf-beam-rings-circle';

function RfBeamLayer() {
  const map = useGlobeMap();
  const aId = useRfStore((s) => s.aId);
  const bId = useRfStore((s) => s.bId);
  const result = useRfStore((s) => s.result);
  const freqGhz = useRfStore((s) => s.freqGhz);
  const devices = useMapStore((s) => s.devices);
  const a = aId ? devices.get(aId) : undefined;
  const b = bId ? devices.get(bId) : undefined;
  const color = result ? STATUS_COLOR[marginStatus(result.fade_margin_db)] : '#5C8AFF';

  useEffect(() => {
    if (!map) return;
    ensureSource(map, BEAM_LINE_SRC);
    const basePaint = { 'line-color': ['get', 'color'], 'line-width': 3, 'line-opacity': 0.95 };
    ensureLayer(map, {
      id: BEAM_LINE_SOLID,
      type: 'line',
      source: BEAM_LINE_SRC,
      paint: basePaint,
      filter: ['==', ['get', 'dashed'], false],
    });
    ensureLayer(map, {
      id: BEAM_LINE_DASHED,
      type: 'line',
      source: BEAM_LINE_SRC,
      paint: { ...basePaint, 'line-dasharray': [1.2, 1.6] },
      filter: ['==', ['get', 'dashed'], true],
    });
    ensureSource(map, BEAM_RING_SRC);
    ensureLayer(map, {
      id: BEAM_RING_LAYER,
      type: 'circle',
      source: BEAM_RING_SRC,
      paint: {
        'circle-radius': 12,
        'circle-color': ['get', 'color'],
        'circle-opacity': 0.12,
        'circle-stroke-color': ['get', 'color'],
        'circle-stroke-width': 2.5,
      },
    });
    return () => {
      teardown(map, BEAM_LINE_SRC, BEAM_LINE_IDS);
      teardown(map, BEAM_RING_SRC, [BEAM_RING_LAYER]);
    };
  }, [map]);

  useEffect(() => {
    if (!map) return;
    const rings: GeoJSON.Feature[] = [];
    if (a && b) {
      rings.push(
        { type: 'Feature', geometry: { type: 'Point', coordinates: [a.lng, a.lat] }, properties: { color } },
        { type: 'Feature', geometry: { type: 'Point', coordinates: [b.lng, b.lat] }, properties: { color } },
      );
    } else {
      const one = a ?? b;
      if (one) {
        rings.push({
          type: 'Feature',
          geometry: { type: 'Point', coordinates: [one.lng, one.lat] },
          properties: { color: '#5C8AFF' },
        });
      }
    }
    setSourceData(map, BEAM_RING_SRC, { type: 'FeatureCollection', features: rings });

    const lineFc: GeoJSON.FeatureCollection =
      a && b
        ? {
            type: 'FeatureCollection',
            features: [
              {
                type: 'Feature',
                geometry: {
                  type: 'LineString',
                  coordinates: [
                    [a.lng, a.lat],
                    [b.lng, b.lat],
                  ],
                },
                properties: { color, dashed: !result },
              },
            ],
          }
        : EMPTY_FC;
    setSourceData(map, BEAM_LINE_SRC, lineFc);
  }, [map, a, b, color, result]);

  const distM = a && b ? (result?.distance_m ?? haversineM(a.lat, a.lng, b.lat, b.lng)) : 0;
  const labels = useMemo<LabelItem[]>(() => {
    if (!a || !b) return [];
    return [
      {
        id: 'rf-beam-chip',
        lat: (a.lat + b.lat) / 2,
        lng: (a.lng + b.lng) / 2,
        text: `${freqGhz} GHz, ${fmtKm(distM)}`,
        color,
      },
    ];
  }, [a, b, freqGhz, distM, color]);
  useLabelMarkers(map, labels);

  return null;
}

/** Where each project's map was left this session; a project opened for the first time frames what is placed in it. */
const lastViews = new Map<string, { center: [number, number]; zoom: number }>();

function ProjectView() {
  const map = useGlobeMap();
  const projectId = useUiStore((s) => s.projectId);
  const loaded = useTopologyQuery();
  const ready = loaded.isSuccess;
  useEffect(() => {
    if (!map || !projectId || !ready) return;
    const last = lastViews.get(projectId);
    const { sites, nodes } = loaded.data;
    const spots = [...(sites ?? []), ...(nodes ?? [])].filter((x) => x.lat != null && x.lon != null);
    if (last) map.jumpTo(last);
    else if (spots.length > 0) {
      const lats = spots.map((x) => x.lat!), lons = spots.map((x) => x.lon!);
      map.fitBounds([Math.min(...lons), Math.min(...lats), Math.max(...lons), Math.max(...lats)], { padding: 120, maxZoom: 14, duration: 0 });
    }
    const keep = () => {
      const c = map.getCenter();
      lastViews.set(projectId, { center: [c.lng, c.lat], zoom: map.getZoom() });
    };
    map.on('moveend', keep);
    return () => void map.off('moveend', keep);
    // Once per project: later topology changes must not move the map under the user.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, projectId, ready]);
  return null;
}

/* -------------------------------------------------------------------------- */
/* Link planner (store/linkStore): the link being planned plus the saved ones. */
/* Its ends are draggable pins unless they sit on a site or device; a click on */
/* a saved line, or on a topology link between two placed nodes, opens it.     */
/* -------------------------------------------------------------------------- */
const PLAN_SRC = 'ng-link-plan';
const PLAN_HALO = 'ng-link-plan-halo';
const PLAN_LAYER = 'ng-link-plan-line';

const verdictColor = (r: { los_clear?: boolean; fresnel_clear?: boolean; fade_margin_db?: number } | null) =>
  verdictOf({ losClear: r?.los_clear ?? true, fresnelClear: r?.fresnel_clear ?? true, marginDb: r?.fade_margin_db }).color;

function LinkPlannerLayer() {
  const map = useGlobeMap();
  const ends = useLinkStore((s) => s.ends);
  const result = useLinkStore((s) => s.result);
  const savedId = useLinkStore((s) => s.savedId);
  const studies = useRfStore((s) => s.studies);
  const projectId = useUiStore((s) => s.projectId);

  useEffect(() => {
    if (projectId) void useRfStore.getState().loadStudies();
    useLinkStore.getState().clear();
  }, [projectId]);

  useEffect(() => {
    if (!map) return;
    ensureSource(map, PLAN_SRC);
    ensureLayer(map, { id: PLAN_HALO, type: 'line', source: PLAN_SRC, layout: { 'line-cap': 'round' }, paint: { 'line-color': '#FFFFFF', 'line-width': ['get', 'halo'], 'line-opacity': 0.9 } });
    ensureLayer(map, { id: PLAN_LAYER, type: 'line', source: PLAN_SRC, layout: { 'line-cap': 'round' }, paint: { 'line-color': ['get', 'color'], 'line-width': ['get', 'width'] } });
    const openSaved = (e: MapLayerMouseEvent) => {
      if (useMapStore.getState().tool !== 'select') return;
      const study = useRfStore.getState().studies.find((x) => x.id === e.features?.[0]?.properties?.id);
      if (study) useLinkStore.getState().openSaved(study);
    };
    const openTopo = (e: MapLayerMouseEvent) => {
      if (useMapStore.getState().tool !== 'select') return;
      const { nodes, links } = useTopologyStore.getState();
      const link = links.get(String(e.features?.[0]?.properties?.id));
      const [a, b] = [link && nodeForEndpoint(link.a_iface, nodes), link && nodeForEndpoint(link.b_iface, nodes)];
      if (a?.lat != null && a.lon != null && b?.lat != null && b.lon != null) useLinkStore.getState().open(endFromNode(a), endFromNode(b), a.radio?.frequency_ghz);
    };
    const enter = () => setCursor(map, 'pointer');
    const leave = () => setCursor(map, '');
    const bound = [[PLAN_HALO, openSaved], [TLINK_WIRELESS, openTopo]] as const;
    for (const [id, fn] of bound) {
      map.on('click', id, fn);
      map.on('mouseenter', id, enter);
      map.on('mouseleave', id, leave);
    }
    return () => {
      for (const [id, fn] of bound) {
        map.off('click', id, fn);
        map.off('mouseenter', id, enter);
        map.off('mouseleave', id, leave);
      }
      teardown(map, PLAN_SRC, [PLAN_LAYER, PLAN_HALO]);
    };
  }, [map]);

  const saved = useMemo(() => studies.flatMap((st) => {
    const link = savedLink(st);
    return link && st.id !== savedId ? [{ id: st.id, ends: link.ends, color: verdictColor(st.result) }] : [];
  }), [studies, savedId]);

  useEffect(() => {
    if (!map) return;
    const line = (id: string, two: readonly LinkEnd[], color: string, width: number): GeoJSON.Feature => ({
      type: 'Feature',
      geometry: { type: 'LineString', coordinates: two.map((e) => [e.lng, e.lat]) },
      properties: { id, color, width, halo: width + 3 },
    });
    setSourceData(map, PLAN_SRC, {
      type: 'FeatureCollection',
      features: [...saved.map((l) => line(l.id, l.ends, l.color, 2)), ...(ends.length === 2 ? [line('', ends, verdictColor(result), 3.5)] : [])],
    });
  }, [map, ends, result, saved]);

  // Pins for both ends. Free points drag; an end on a site or device follows that object instead.
  const pins = useRef<MglMarker[]>([]);
  const kind = ends.map((e) => (e.ref ? 'x' : 'o')).join('');
  useEffect(() => {
    if (!map) return;
    pins.current = [...kind].map((k, i) => {
      const el = document.createElement('div');
      el.className = 'grid h-6 w-6 place-items-center rounded-full border-2 border-white bg-accent text-[11px] font-bold text-accent-fg shadow-lg';
      el.textContent = i === 0 ? 'A' : 'B';
      if (k === 'o') el.style.cursor = 'grab';
      const end = useLinkStore.getState().ends[i]!;
      const pin = new MglMarker({ element: el, draggable: k === 'o' }).setLngLat([end.lng, end.lat]).addTo(map);
      pin.on('drag', () => {
        const at = pin.getLngLat();
        useLinkStore.getState().patchEnd(i, { lat: at.lat, lng: at.lng });
      });
      return pin;
    });
    return () => pins.current.forEach((m) => m.remove());
  }, [map, kind]);
  useEffect(() => ends.forEach((e, i) => pins.current[i]?.setLngLat([e.lng, e.lat])), [ends]);

  // The panel covers the lower half: bring a newly opened link into the part of the map that stays visible.
  const opened = ends.length === 2 ? ends.map((e) => e.ref ?? '').join() + (savedId ?? '') : null;
  useEffect(() => {
    if (!map || opened === null) return;
    const raf = requestAnimationFrame(() => {
      const [a, b] = useLinkStore.getState().ends;
      const area = map.getContainer().getBoundingClientRect();
      const panel = document.querySelector('[data-link-planner]')?.getBoundingClientRect();
      if (!a || !b || !panel) return;
      const bottom = Math.min(area.bottom - panel.top + 40, area.height - 200);
      map.fitBounds([Math.min(a.lng, b.lng), Math.min(a.lat, b.lat), Math.max(a.lng, b.lng), Math.max(a.lat, b.lat)], { padding: { top: 100, bottom, left: 230, right: 120 }, maxZoom: 16, duration: 500 });
    });
    return () => cancelAnimationFrame(raf);
  }, [map, opened]);

  const labels = useMemo<LabelItem[]>(() => {
    const mid = (id: string, two: readonly LinkEnd[], text: string): LabelItem => ({ id, lat: (two[0]!.lat + two[1]!.lat) / 2, lng: (two[0]!.lng + two[1]!.lng) / 2, text, color: 'var(--ng-fg)' });
    const out = saved.map((l) => mid(`plan-${l.id}`, l.ends, fmtKm(haversineM(l.ends[0].lat, l.ends[0].lng, l.ends[1].lat, l.ends[1].lng))));
    if (ends.length === 2) {
      const [down, up] = capacities(result, ends);
      const km = fmtKm(haversineM(ends[0]!.lat, ends[0]!.lng, ends[1]!.lat, ends[1]!.lng));
      out.push(mid('plan', ends, down == null || up == null ? km : `${km}, ${Math.min(down, up)} Mbps`));
    }
    return out;
  }, [ends, result, saved]);
  useLabelMarkers(map, labels);

  return null;
}

/** The site or placed node under (or within 16 px of) a click, as a link end. */
function linkEndAt(map: MapLibreMap, e: MapMouseEvent, sites: Site[]): LinkEnd {
  const nodes = useTopologyStore.getState().nodeList();
  const gap = (lat: number, lon: number) => {
    const p = map.project([lon, lat]);
    return Math.hypot(p.x - e.point.x, p.y - e.point.y);
  };
  const near = [
    ...sites.filter((x) => x.lat != null && x.lon != null).map((x) => ({ d: gap(x.lat!, x.lon!), end: () => endFromSite(x, nodes) })),
    ...nodes.filter((x) => x.lat != null && x.lon != null).map((x) => ({ d: gap(x.lat!, x.lon!), end: () => endFromNode(x) })),
  ].sort((a, b) => a.d - b.d)[0];
  if (near && near.d <= 16) return near.end();
  return freeEnd(e.lngLat.lat, e.lngLat.lng, useLinkStore.getState().ends.length === 1 ? 'Point B' : 'Point A');
}

/* -------------------------------------------------------------------------- */
/* Click-to-place: device placement, measure tool, deploy anchor, and the      */
/* "any click dismisses the search pin" behavior. Rewritten from the removed  */
/* MapEventHandler (Leaflet's useMapEvents hook) per the design doc's Stage 3 */
/* precision-risk callout: `e.latlng` → `e.lngLat`, `e.containerPoint` →      */
/* `e.point`. Both are read by name (`.lat`/`.lng`, `.x`/`.y`) everywhere      */
/* below, never as a positional tuple, so there's no [lat,lng] vs [lng,lat]   */
/* swap risk in this file — mapStore's haversineM/addDevice/addProfilePoint   */
/* signatures (lat, lng) are unchanged and called the same way as before.     */
/*                                                                            */
/* Old Leaflet markers only stopped click propagation to the container for   */
/* three layers — device dots, topology nodes, the search-result pin (see    */
/* main:MapView.tsx DeviceMarker/TopologyNodeMarker/SearchResultLayer). Links */
/* and OSM towers never did, so a click on either still fell through to the   */
/* place/deselect/dismiss logic below — preserved here via an explicit       */
/* queryRenderedFeatures guard instead of relying on MapLibre listener        */
/* registration order (which, unlike DOM bubbling, has no stopPropagation).   */
/* -------------------------------------------------------------------------- */

function stoppedPropagationLayerIds(map: MapLibreMap): string[] {
  return [DEV_POINT_LAYER, TNODE_LAYER, SEARCH_LAYER, SITE_LAYER].filter((id) => map.getLayer(id));
}

export interface DeployAnchor {
  px: { x: number; y: number };
  lat: number;
  lon: number;
}

/** Same pixel/lat/lon anchor as deploy, plus the proposed `Site-N` default
 *  name so SiteCreateMenu doesn't need its own topology-count lookup. */
export interface SiteCreateAnchor extends DeployAnchor {
  defaultName: string;
}

function MapClickHandler({
  onDeployClick,
  onPlaceSiteClick,
  onContextMenu,
}: {
  onDeployClick: (anchor: DeployAnchor) => void;
  onPlaceSiteClick: (anchor: SiteCreateAnchor) => void;
  onContextMenu: (anchor: DeployAnchor) => void;
}) {
  const map = useGlobeMap();
  const tool = useMapStore((s) => s.tool);
  const projectId = useUiStore((s) => s.projectId);
  const queryClient = useQueryClient();
  const sites = useSites();
  const sitesRef = useRef(sites);
  sitesRef.current = sites;

  // Leaving the measure tool after one click drops that lone end; a finished link keeps its panel.
  useEffect(() => {
    if (tool !== 'measure' && useLinkStore.getState().ends.length === 1) useLinkStore.getState().clear();
  }, [tool]);

  // "Move" (SitePopup) arms this tool with the site id already in the store —
  // the click just supplies the new lat/lon. Escape backs out with zero
  // request (any other tool just returns to Select).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      const m = useMapStore.getState();
      if (m.tool === 'site-move') m.setMovingSiteId(null);
      else if (m.tool !== 'select') m.setTool('select'); // RC9 R04: Esc leaves any placement/measure tool, like Select
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const moveSite = useMutation({
    mutationFn: (v: { id: string; lat: number; lon: number }) =>
      physicalApi.updateSite(v.id, { lat: v.lat, lon: v.lon }),
    onSuccess: () => {
      if (projectId) void queryClient.invalidateQueries({ queryKey: ['topology', projectId] });
      useMapStore.getState().setMovingSiteId(null);
    },
    onError: (e) => {
      useMapStore.getState().flashNotice((e as unknown as ApiError).message || 'Failed to move site.');
      useMapStore.getState().setMovingSiteId(null);
    },
  });

  useEffect(() => {
    if (!map) return;

    const onClick = (e: MapMouseEvent) => {
      if (useMapStore.getState().tool === 'measure') {
        const link = useLinkStore.getState();
        const done = link.ends.length === 1;
        link.pick(linkEndAt(map, e, sitesRef.current));
        if (done) useMapStore.getState().setTool('select');
        return;
      }
      const hitIds = stoppedPropagationLayerIds(map);
      if (hitIds.length > 0 && map.queryRenderedFeatures(e.point, { layers: hitIds }).length > 0) return;

      const lat = e.lngLat.lat;
      const lng = e.lngLat.lng;
      const s = useMapStore.getState();

      if (s.searchResult) s.setSearchResult(null);

      if (s.tool === 'select') {
        s.selectDevice(null);
        return;
      }

      if (s.tool === 'deploy') {
        onDeployClick({ px: { x: e.point.x, y: e.point.y }, lat, lon: lng });
        return;
      }

      // Site-move tool: armed by SitePopup's "Move" button with the site id
      // already in mapStore — this click is the new location, PATCHed
      // straight through (no naming popover, unlike site creation).
      if (s.tool === 'site-move') {
        if (s.movingSiteId) moveSite.mutate({ id: s.movingSiteId, lat, lon: lng });
        return;
      }

      // Site tool: drop the pin, then let SiteCreateMenu capture the name —
      // a site's location and its name are chosen in the same gesture,
      // instead of the old dead ghost-input on the Plant toolbar (v1.2.55).
      if (s.tool === 'site') {
        if (!projectId) return;
        const existing = queryClient.getQueryData<Topology>(['topology', projectId])?.sites?.length ?? 0;
        onPlaceSiteClick({
          px: { x: e.point.x, y: e.point.y },
          lat,
          lon: lng,
          defaultName: `Site-${existing + 1}`,
        });
        return;
      }

      const kind = s.tool as MapDeviceKind;
      const pid = useUiStore.getState().projectId;
      if (!pid) return;

      // Reject stacking a device on top of an existing one (< 5 m): coincident
      // AP/tower/CPE markers hide each other and skew coverage/link math.
      const tooClose = Array.from(useTopologyStore.getState().nodes.values()).find(
        (n) => n.lat != null && n.lon != null && haversineM(n.lat, n.lon, lat, lng) < 5,
      );
      if (tooClose) {
        s.flashNotice(`Too close to ${tooClose.name} (< 5 m) — zoom in or pick another spot.`);
        return;
      }

      // Persisted through the node API (RC7 M01): the marker is the topology node, not frontend-only state.
      placeMapDevice(pid, kind, lat, lng).catch(() => s.flashNotice('Could not save the placement — check the backend and retry.'));
      // Multi-point flow (UISP-style): after an AP goes down, the natural next
      // step is placing its CPE clients — switch so the hint guides the user.
      if (kind === 'ap') s.setTool('cpe');
    };

    map.on('click', onClick);
    return () => {
      map.off('click', onClick);
    };
  }, [map, onDeployClick, onPlaceSiteClick, moveSite]);

  // Right-click: open the two-step device-placement menu at that point,
  // independent of whatever left-click tool is currently armed — and
  // suppress the browser's native context menu (product decision, v1.2.59).
  useEffect(() => {
    if (!map) return;
    const onCtx = (e: MapMouseEvent) => {
      e.originalEvent.preventDefault();
      onContextMenu({ px: { x: e.point.x, y: e.point.y }, lat: e.lngLat.lat, lon: e.lngLat.lng });
    };
    map.on('contextmenu', onCtx);
    return () => {
      map.off('contextmenu', onCtx);
    };
  }, [map, onContextMenu]);

  return null;
}

/* -------------------------------------------------------------------------- */
/* Signal legend                                                               */
/* -------------------------------------------------------------------------- */
function SignalLegend() {
  const gisOpen = useMapStore((s) => s.gisPanelOpen);
  const [chosen, setChosen] = useState<boolean | null>(null);
  const expanded = chosen ?? !gisOpen; // makes room for the layer list unless the user opened it

  const rainRate = useMapStore((s) => s.rainRate);
  const checkingLos = useMapStore((s) => s.checkingLos);
  const triggerLosCheck = useMapStore((s) => s.triggerLosCheck);

  // Last item of MapView's right column, so the layer list above can shrink but never slide under it.
  return (
    <div data-signal-legend className="pointer-events-auto mt-auto w-64 shrink-0 space-y-2">
      {/* LOS check button */}
      <button
        onClick={() => void triggerLosCheck()}
        disabled={checkingLos}
        className="panel flex w-full items-center justify-center gap-1.5 rounded-lg border border-fg/30 px-3 py-1.5 text-xs font-medium text-fg shadow-glass transition-colors hover:border-fg/40 hover:text-fg disabled:cursor-not-allowed disabled:opacity-50"
      >
        {checkingLos ? (
          <>
            <span className="inline-block h-2.5 w-2.5 animate-spin rounded-full border-2 border-fg/30 border-t-fg/80" />
            Checking LOS…
          </>
        ) : (
          'Check Line of Sight'
        )}
      </button>

      {/* Signal legend */}
      <div className="glass-strong rounded-xl border border-fg/15 px-3 py-2 shadow-glass">
        <button
          type="button"
          onClick={() => setChosen(!expanded)}
          aria-expanded={expanded}
          className="flex w-full items-center justify-between text-[11px] font-medium text-fg/80 hover:text-fg"
        >
          Signal and line-of-sight legend
          <ChevronDown className={cn('h-3.5 w-3.5 transition-transform', expanded && 'rotate-180')} />
        </button>
        {expanded && (<>
        <p className="mb-1 mt-1.5 text-[10px] font-medium text-fg/60">
          Signal Quality
        </p>
        <div className="flex flex-col gap-0.5">
          {[
            { label: 'Strong', color: '#34C759', range: '> −55 dBm' },
            { label: 'Good',   color: '#A3E635', range: '−55 to −70' },
            { label: 'Fair',   color: '#FFCC00', range: '−70 to −80' },
            { label: 'Weak',   color: '#FF453A', range: '< −80 dBm' },
          ].map(({ label, color, range }) => (
            <div key={label} className="flex items-center gap-2">
              <span className="h-2 w-5 rounded-sm" style={{ background: color }} />
              <span className="text-[10px] text-fg/80">{label}</span>
              <span className="ml-auto text-[10px] text-fg/60">{range}</span>
            </div>
          ))}
        </div>

        <div className="my-1.5 border-t border-fg/10" />

        <p className="mb-1 text-[10px] font-medium text-fg/60">
          LOS Status
        </p>
        <div className="flex flex-col gap-0.5">
          {[
            { label: 'Clear', dash: 'solid', color: '#34C759' },
            { label: 'Partial', dash: 'dashed', color: '#FFCC00' },
            { label: 'Blocked', dash: 'dotted', color: '#FF453A' },
          ].map(({ label, dash, color }) => (
            <div key={label} className="flex items-center gap-2">
              <span
                className="h-0.5 w-5"
                style={{
                  background: color,
                  borderTop: `2px ${dash} ${color}`,
                  height: 0,
                  display: 'block',
                }}
              />
              <span className="text-[10px] text-fg/80">{label}</span>
            </div>
          ))}
        </div>

        </>)}

        {/* Weather indicator */}
        {rainRate > 0 && (
          <>
            <div className="my-1.5 border-t border-fg/10" />
            <div className="flex items-center gap-1.5">
              <span className="text-xs">🌧</span>
              <span className="text-[10px] text-info">
                {rainRateLabel(rainRate)} ({rainRate} mm/hr)
              </span>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Cursor hint strip (bottom center)                                           */
/* -------------------------------------------------------------------------- */
const TOOL_HINTS: Record<string, string> = {
  select: 'Click a device to select it • Delete key removes selected device',
  deploy: 'Click the map to deploy a real device — choose wireless or cabled',
  site: 'Click the map to drop a Site — name it right after',
  'site-move': 'Click the map to move this site — Escape to cancel',
  ap: 'Click the map to place an Access Point',
  cpe: 'Click the map to place a CPE client',
  tower: 'Click the map to place a Tower',
  measure: 'Click two sites, devices or points: distance, terrain and the radio link between them',
};

function ToolHint() {
  const tool = useMapStore((s) => s.tool);
  return (
    <div className={cn('pointer-events-none absolute bottom-10 left-1/2 -translate-x-1/2', zc.workspace)}>
      <div className="glass-strong rounded-full border border-fg/15 px-4 py-1.5 text-xs text-fg/80 shadow-glass">
        {TOOL_HINTS[tool] ?? ''}
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Transient notice (top-center) — non-blocking placement warnings etc.        */
/* -------------------------------------------------------------------------- */
function MapNotice() {
  const notice = useMapStore((s) => s.mapNotice);
  if (!notice) return null;
  return (
    <div className={cn('pointer-events-none absolute left-1/2 top-16 -translate-x-1/2', zc.toast)}>
      <div className="flex items-center gap-2 glass-strong rounded-full border border-warning/40 px-4 py-1.5 text-xs text-fg shadow-glass animate-fade-in">
        <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-warning" />
        {notice}
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Weather bar (top-center, only when rain > 0)                               */
/* -------------------------------------------------------------------------- */
function WeatherBar() {
  const rainRate = useMapStore((s) => s.rainRate);
  if (rainRate === 0) return null;
  return (
    <div className={cn('pointer-events-none absolute left-1/2 top-4 -translate-x-1/2', zc.workspace)}>
      <div className="flex items-center gap-2 glass-strong rounded-full border border-info/30 px-4 py-1.5 text-xs text-info">
        <span>🌧</span>
        <span>
          {rainRateLabel(rainRate)} — {rainRate} mm/hr, Rain fade active
        </span>
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* GIS layer panel toggle (top-right, above the gradient legend)               */
/* -------------------------------------------------------------------------- */
function GisLayerToggle() {
  const open = useMapStore((s) => s.gisPanelOpen);
  const togglePanel = useMapStore((s) => s.toggleGisPanel);
  return (
    <button
      onClick={() => togglePanel()}
      aria-label="Toggle GIS layers"
      aria-pressed={open}
      title="GIS layers"
      className={cn(
        'glass-strong pointer-events-auto grid h-9 w-9 shrink-0 place-items-center rounded-lg border border-fg/15 shadow-glass transition-colors',
        open ? 'text-fg ring-1 ring-inset ring-fg/30' : 'text-fg/70 hover:text-fg',
      )}
    >
      <LayersIcon className="h-4 w-4" />
    </button>
  );
}

/* -------------------------------------------------------------------------- */
/* UISP-style Weak↔Strong gradient legend (top-right)                          */
/* -------------------------------------------------------------------------- */
function GradientLegend() {
  return (
    <div className={cn('pointer-events-none absolute right-4 top-28', zc.workspace)}>
      <div className="glass-strong rounded-xl border border-fg/15 px-3 py-2 shadow-glass">
        <p className="mb-1.5 text-[9px] font-medium text-fg/60">
          Signal Strength
        </p>
        <div className="flex items-center gap-2">
          <span className="text-[10px] text-fg/60">Weak</span>
          <span
            className="h-2.5 w-28 rounded-full"
            style={{
              background:
                'linear-gradient(90deg, #FF453A 0%, #FFCC00 40%, #A3E635 70%, #34C759 100%)',
            }}
          />
          <span className="text-[10px] text-fg/60">Strong</span>
        </div>
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Main MapView                                                                */
/* -------------------------------------------------------------------------- */
export function MapView({ rfMode = false }: { rfMode?: boolean } = {}) {
  const [glMap, setGlMap] = useState<MapLibreMap | null>(null);
  const mapLayer = useMapStore((s) => s.mapLayer);
  // OFFLINE-MAP-2: ask once whether a local MBTiles region is installed.
  // staleTime Infinity — it only changes when an operator swaps the file on
  // disk, which needs an app restart to pick up anyway (NETGEO_OFFLINE_MAP_PATH
  // is read at request time server-side, but there's no push notification
  // for "the file just changed" — a reload re-fetches like any other query).
  const { data: offlineStatus } = useQuery({
    queryKey: ['maps-status'],
    queryFn: mapsApi.status,
    staleTime: Infinity,
    retry: false,
  });
  // Basemap tile status (QA screencast bug: switching styles could look like
  // silent failure — a slow/rate-limited provider paints in over several
  // seconds with nothing telling the user it's still loading vs. broken).
  // Tracked here, not inside GlobeBasemap, so it's plain state fed to
  // MapLayerSwitcher as a prop — no new context, no circular import back
  // into this file.
  const [tileStatus, setTileStatus] = useState<'loading' | 'ready' | 'error'>('ready');
  useEffect(() => setTileStatus('loading'), [mapLayer]);
  useEffect(() => {
    if (!glMap) return;
    const onData = (e: unknown) => {
      // ponytail: MapSourceDataEvent types sourceId/isSourceLoaded, but the
      // public `.on('data', ...)` overload for the generic 'data' event
      // doesn't narrow to it — one localized cast beats duplicating the
      // event union here (mirrors the ensureLayer cast above).
      const ev = e as { dataType?: string; sourceId?: string; isSourceLoaded?: boolean };
      // OFFLINE-MAP-4: the vector basemap lands on BASE_VECTOR_SOURCE_ID, not
      // BASE_SOURCE_ID (raster) — this badge was only ever listening for the
      // raster id, so it never saw the vector source's ready event and got
      // stuck on "Loading tiles…" forever once vector mode shipped.
      if (ev.dataType !== 'source' || (ev.sourceId !== BASE_SOURCE_ID && ev.sourceId !== BASE_VECTOR_SOURCE_ID)) return;
      setTileStatus(ev.isSourceLoaded ? 'ready' : 'loading');
    };
    const onError = (e: unknown) => {
      const ev = e as { sourceId?: string };
      if (ev.sourceId === BASE_SOURCE_ID || ev.sourceId === BASE_VECTOR_SOURCE_ID) setTileStatus('error');
    };
    glMap.on('data', onData);
    glMap.on('error', onError);
    return () => {
      glMap.off('data', onData);
      glMap.off('error', onError);
    };
  }, [glMap]);
  const [deployAnchor, setDeployAnchor] = useState<DeployAnchor | null>(null);
  // Site popup (P2) — mirrors deployAnchor exactly: local state, pixel-anchored,
  // never touches uiStore.activeModal (see MapDeployMenu/mapStore boundary
  // note). Only one map popover lives at a time.
  const [siteAnchor, setSiteAnchor] = useState<{ site: Site; px: { x: number; y: number } } | null>(null);
  // Site *creation* naming popover (v1.2.55) — a third, mutually-exclusive
  // popover anchor alongside deploy/site-popup, opened by the 'site' tool's
  // click instead of auto-creating "Site-N" with no name confirmation.
  const [siteCreateAnchor, setSiteCreateAnchor] = useState<SiteCreateAnchor | null>(null);
  // Right-click device-placement menu (v1.2.59) — a fourth, mutually-exclusive
  // popover anchor alongside deploy/site-popup/site-create.
  const [contextMenuAnchor, setContextMenuAnchor] = useState<DeployAnchor | null>(null);
  const plannerOpen = useLinkStore((s) => s.ends.length === 2 && !s.collapsed) && !rfMode;
  const showOnboarding = useMapStore((s) => s.showOnboarding);
  const activeModal = useUiStore((s) => s.activeModal);
  const openModal = useUiStore((s) => s.openModal);
  const coverageVisible = useMapStore((s) => s.gisLayers['rf-coverage']?.visible ?? false);
  const towersVisible = useMapStore((s) => s.gisLayers['util-tower']?.visible ?? false);
  const buildingsVisible = useMapStore((s) => s.gisLayers['pop-buildings']?.visible ?? false);
  const densityVisible = useMapStore((s) => s.gisLayers['pop-density']?.visible ?? false);

  // First visit to the standalone map claims the shared modal slot for the
  // quickstart (never in RF, which owns its own chrome). Exclusive by construction.
  // Only an empty project (no sites, no nodes) gets it, and only once the topology has loaded (RC8 N10).
  const topoQ = useTopologyQuery();
  const nodeCount = useTopologyStore((s) => s.nodes.size);
  const hasContent = (topoQ.data?.sites?.length ?? 0) > 0 || nodeCount > 0;
  useEffect(() => {
    if (rfMode || !showOnboarding || !topoQ.isSuccess || hasContent) return;
    if (useUiStore.getState().activeModal === null) openModal('mapOnboarding');
  }, [rfMode, showOnboarding, topoQ.isSuccess, hasContent, openModal]);

  return (
    <div className="relative h-full w-full overflow-hidden">
      <MapCtx.Provider value={glMap}>
        <GlobeBasemap onMapChange={setGlMap} offline={offlineStatus} />

        {/* Vector overlays — GeoJSON sources + style layers (Stage 2). Mount
            order sets z-order: OSM reference layers anchor to the vector floor
            (firstVectorLayerId) so they always stay below real project data,
            regardless of toggle timing; everything else stacks bottom-to-top
            in this order, matching the pre-migration Leaflet z-order. */}
        {towersVisible && <OsmTowerLayer />}
        {(buildingsVisible || densityVisible) && <OsmBuildingsLayer densityMode={densityVisible} />}
        {coverageVisible && <RfCoverageLayer />}
        <SearchResultLayer />
        <ProjectView />
        <LinkPlannerLayer />
        <TopologyLinkLayer />
        <TopologyNodeLayer />
        <TopologySiteLayer
          onSiteClick={(site, px) => {
            setDeployAnchor(null);
            setSiteCreateAnchor(null);
            setContextMenuAnchor(null);
            setSiteAnchor({ site, px });
          }}
        />
        <LinkLayer />
        <DeviceLayer />
        {/* RF workspace: the PtP beam between the two chosen endpoints — always
            on top, matching the old JSX order (rendered last in MapContainer). */}
        {rfMode && <RfBeamLayer />}

        {/* Stage 3: click-to-place (device/measure/profile/deploy) + search-pin
            dismiss. Owns no visible chrome of its own besides the measure line. */}
        <MapClickHandler
          onDeployClick={(a) => {
            setSiteAnchor(null);
            setSiteCreateAnchor(null);
            setContextMenuAnchor(null);
            setDeployAnchor(a);
          }}
          onPlaceSiteClick={(a) => {
            setSiteAnchor(null);
            setDeployAnchor(null);
            setContextMenuAnchor(null);
            setSiteCreateAnchor(a);
          }}
          onContextMenu={(a) => {
            setSiteAnchor(null);
            setDeployAnchor(null);
            setSiteCreateAnchor(null);
            setContextMenuAnchor(a);
          }}
        />

        {/* Overlay UI */}
        <MapToolbar />
        {/* RF mode owns the right dock + bottom bar, so the generic map chrome
            that would collide (device panel, signal legend, tool hint,
            center-bottom elevation panel) is suppressed below via `!rfMode`.
            Signal-strength gradient only describes the RF coverage raster —
            show it only when that layer is on, so it doesn't float over the
            top bar/popovers. */}
        {coverageVisible && <GradientLegend />}
        {/* One right column from under the chips/basemap rows to above the zoom buttons: toggle, layer list, device
            panel, legend. Flexbox shares the height, so nothing here can cover its neighbour (Surya QA 19 Dec 2026;
            the old version measured the legend once and went stale when it grew). */}
        <div className={cn('pointer-events-none absolute right-4 top-24 flex flex-col items-end gap-2', plannerOpen ? 'bottom-[21rem]' : 'bottom-20', zc.workspace)}>
          <GisLayerToggle />
          <GisLayerPanel />
          {!rfMode && <MapDevicePanel />}
          {!rfMode && !plannerOpen && <SignalLegend />}
        </div>
        {!rfMode && !plannerOpen && <ToolHint />}
        <MapNotice />
        <WeatherBar />
        {/* Top-right stack (QA D8/P3) — each item reserves a fixed slot whether
            or not it's currently visible, so nothing shifts when a conditional
            neighbor toggles: top-3 chips, top-11 basemap switcher, top-28
            gradient legend, top-24 the toggle/GIS-panel/device-panel column.
            The signal legend is NOT part of this stack (see its own doc
            comment) — it's pinned bottom-right independently. */}
        <MapCounterChips />
        <MapLayerSwitcher
          tileStatus={tileStatus}
          offline={offlineStatus?.available ? { region: offlineStatus.region } : null}
        />
        {!rfMode && <LinkPlannerPanel />}

        {/* Deploy popover — positioned in absolute px coords over the map. */}
        {deployAnchor && (
          <MapDeployMenu
            px={deployAnchor.px}
            lat={deployAnchor.lat}
            lon={deployAnchor.lon}
            onClose={() => setDeployAnchor(null)}
          />
        )}

        {/* Site popup (P2) — link table + add-device entry point. */}
        {siteAnchor && (
          <SitePopup
            site={siteAnchor.site}
            px={siteAnchor.px}
            onClose={() => setSiteAnchor(null)}
          />
        )}

        {/* Site naming popover (v1.2.55) — appears right after the 'site' tool
            drops a pin; the point and the name are chosen in the same gesture. */}
        {siteCreateAnchor && (
          <SiteCreateMenu
            px={siteCreateAnchor.px}
            lat={siteCreateAnchor.lat}
            lon={siteCreateAnchor.lon}
            defaultName={siteCreateAnchor.defaultName}
            onClose={() => setSiteCreateAnchor(null)}
          />
        )}

        {/* Right-click context menu (v1.2.59) — two-step category → catalog
            product picker; picking a product auto-creates a site here and
            deploys the product into it (see MapContextMenu.tsx doc comment). */}
        {contextMenuAnchor && (
          <MapContextMenu
            px={contextMenuAnchor.px}
            lat={contextMenuAnchor.lat}
            lon={contextMenuAnchor.lon}
            onClose={() => setContextMenuAnchor(null)}
          />
        )}

        {/* First-run + device library — share the single exclusive modal slot. */}
        {activeModal === 'mapOnboarding' && <MapOnboardingModal />}
        {activeModal === 'deviceLibrary' && <DeviceLibraryModal />}
      </MapCtx.Provider>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Stage 4 debt — deliberately not in this Stage 3 pass (design doc §4):       */
/*  - Mute tile saturation per basemap/theme (old per-tile CSS filter on the   */
/*    removed DOM tile layer → MapLibre `raster-saturation` paint). Cosmetic,  */
/*    explicitly deferred to Stage 4 polish; the migration doc never scoped   */
/*    it into Stage 3.                                                        */
/* Everything else from the original debt list is now live: device markers +  */
/* coverage rings, link polylines, topology node/link markers, device/OSM     */
/* popups, OSM towers/buildings, geocode fly-to, click-to-place (device/       */
/* measure/profile/deploy) + search-pin dismiss, RF coverage raster (image    */
/* source), RF PtP beam (GeoJSON, ported back from the deleted RfBeamLayer).  */
/* -------------------------------------------------------------------------- */

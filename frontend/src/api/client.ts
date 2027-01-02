/**
 * REST client for the NetGeo FastAPI backend (see NetGeo/09_API_STANDARD.md).
 * Thin axios wrapper: single base instance, JSON, error normalization, and
 * typed resource functions. The dev server proxies `/api` to the backend, so
 * we use a same-origin relative baseURL by default.
 */
import axios, { AxiosError, type AxiosRequestConfig } from 'axios';
import type {
  Activity,
  ActivityCreate,
  Cable,
  CableCreate,
  CableUpdate,
  ConfigArtifact,
  ConfigApplyResult,
  GradeReport,
  GradeResult,
  GradeSubmit,
  HostInterface,
  InternetStatus,
  InstalledModule,
  LinkModel,
  NodeModel,
  PlantReport,
  PowerFeed,
  Project,
  Rack,
  RackCreate,
  RackUpdate,
  ReachabilityResult,
  TelemetryOverlay,
  WhatIfRun,
  WhatIfScenario,
  Scenario,
  SimulateRequest,
  Site,
  SiteCreate,
  SiteUpdate,
  Annotation,
  Topology,
  VmConfig,
} from './types';
import {
  isEnvelope,
  type ApiErrorBody,
  type Page,
  type PageMeta,
  type PageParams,
} from './envelope';
import { getToken, notifyUnauthorized, renewSession } from './token';
import { runtimeApiBase } from '@/config/runtimeProfile';
import { ENGINE_UNREACHABLE, useSaveStatus } from '@/store/saveStatusStore';

export const API_BASE = runtimeApiBase();

export const http = axios.create({
  baseURL: API_BASE,
  headers: { 'Content-Type': 'application/json' },
  timeout: 20_000,
});

/** Normalized error shape surfaced to UI (error states must be first-class). */
export interface ApiError {
  status: number;
  message: string;
  /** Machine-readable code from the envelope `error.code`, when present. */
  code?: string | number;
  detail?: unknown;
}

/**
 * Module-augment AxiosResponse so the unwrapping interceptor can stash the
 * envelope `meta` block (pagination) without a separate request. Read it via
 * {@link fetchPage} rather than reaching for `res.meta` directly.
 */
declare module 'axios' {
  // Type parameters must mirror axios's own `AxiosResponse<T = any, D = any>`
  // declaration verbatim, otherwise TS2428 ("identical type parameters").
  // eslint-disable-next-line @typescript-eslint/no-unused-vars, @typescript-eslint/no-explicit-any
  interface AxiosResponse<T = any, D = any> {
    /** Envelope meta (NetGeo/09 §Response Format). Undefined for bare bodies. */
    meta?: PageMeta;
  }
}

/**
 * Request interceptor: attach the bearer token (AUTH_CONTRACT §3) to every
 * outgoing request. `/auth/login` runs before a token exists, so the header is
 * simply omitted then.
 */
http.interceptors.request.use((config) => {
  const t = getToken();
  if (t) {
    config.headers = config.headers ?? {};
    (config.headers as Record<string, string>).Authorization = `Bearer ${t}`;
  }
  return config;
});

/**
 * Success interceptor: transparently unwrap the NetGeo envelope.
 *  - `{ success:false, error }` → reject with a normalized {@link ApiError}
 *    even on HTTP 200 (defensive: some gateways wrap errors with a 200).
 *  - `{ success:true, data, meta }` → replace `res.data` with `data`, stash
 *    `meta` on the response so existing `.then(r => r.data)` callers are
 *    untouched.
 *  - bare payloads → passed through verbatim (tolerant migration).
 */
const isWrite = (method?: string) => Boolean(method) && !['get', 'head', 'options'].includes(method!.toLowerCase());
// High-rate edits (drags, renames) are written ~1 s after their answer, so ask /health once the burst has settled.
let saveCheck: ReturnType<typeof setTimeout> | undefined;
function checkSaveSoon() {
  clearTimeout(saveCheck);
  saveCheck = setTimeout(() => {
    void http.get<{ store?: { last_save_ok: boolean; error: string | null } }>('/health').then((r) => {
      const st = r.data?.store, status = useSaveStatus.getState();
      if (st && !st.last_save_ok) status.setError(st.error ?? 'unknown error');
      else if (st) {
        if (status.error !== ENGINE_UNREACHABLE) status.setError(null);
        useSaveStatus.setState((s) => ({ confirmed: s.confirmed + 1 }));
      }
    }).catch(() => undefined);
  }, 1500);
}

http.interceptors.response.use(
  (res) => {
    // T-08: every write answer says whether the state reached disk (header present = it did not).
    if (isWrite(res.config?.method)) {
      useSaveStatus.getState().setError((res.headers?.['x-netgeo-save-error'] as string | undefined) || null);
      checkSaveSoon();
    }
    if (isEnvelope(res.data)) {
      const env = res.data;
      if (env.success === false) {
        const body = (env.error ?? {}) as ApiErrorBody;
        const apiError: ApiError = {
          status: res.status,
          message: body.message ?? 'Request failed',
          code: body.code,
          detail: body.detail ?? body,
        };
        return Promise.reject(apiError);
      }
      res.meta = env.meta;
      res.data = env.data;
    }
    return res;
  },
  async (err: AxiosError<{ detail?: unknown; error?: ApiErrorBody; message?: string }>) => {
    const data = err.response?.data;
    const envError = data?.error;
    if (isWrite(err.config?.method)) {
      if (err.response) useSaveStatus.getState().setError((err.response.headers?.['x-netgeo-save-error'] as string | undefined) || null);
      else if (err.code !== 'ECONNABORTED' && err.code !== 'ERR_CANCELED') useSaveStatus.getState().setError(ENGINE_UNREACHABLE);
    }
    // A 401 on an authenticated request means the session is dead (expired or
    // revoked) — tear it down so the app falls back to the login screen. We
    // only fire when a token was actually attached, so a failed login attempt
    // (no token yet) keeps its inline error instead of bouncing the UI.
    // /auth/change-password also 401s on a wrong *current password* — that is
    // an inline form error, not a dead session, so it must not log the user out.
    const url = err.config?.url ?? '';
    if (
      err.response?.status === 401 &&
      getToken() &&
      !url.includes('/auth/login') &&
      !url.includes('/auth/change-password')
    ) {
      // Native-offline can re-claim its local session: retry once with it.
      const cfg = err.config as (typeof err.config & { _renewed?: boolean }) | undefined;
      if (cfg && !cfg._renewed && !url.includes('/auth/') && (await renewSession())) {
        cfg._renewed = true;
        return http.request(cfg);
      }
      notifyUnauthorized();
    }
    const apiError: ApiError = {
      status: err.response?.status ?? 0,
      message:
        envError?.message ||
        (typeof data?.detail === 'string' ? data.detail : undefined) ||
        data?.message ||
        err.message ||
        'Network error',
      code: envError?.code,
      detail: envError?.detail ?? data?.detail ?? data,
    };
    if (apiError.code === 'BYOI_IMAGE_REQUIRED' || apiError.code === 'BYOI_ACK_REQUIRED') {
      window.dispatchEvent(new CustomEvent('netgeo:byoi-required', { detail: apiError.code }));
    }
    return Promise.reject(apiError);
  },
);

/**
 * Fetch a paginated resource, returning both the rows and the envelope `meta`
 * (total/limit/offset/cursor). Use this for list views that render pagination;
 * plain list helpers below still return just the rows for convenience.
 */
export async function fetchPage<T>(
  url: string,
  params?: PageParams,
  config?: AxiosRequestConfig,
): Promise<Page<T>> {
  const res = await http.get<T>(url, { ...config, params });
  return { data: res.data, meta: res.meta ?? {} };
}

/* ------------------------------- Auth ------------------------------------ */
/** Login/identity endpoints — see docs/security/AUTH_CONTRACT.md. */
export interface LoginResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
}
export interface CurrentUser {
  username: string;
  role: string;
}
export const authApi = {
  login: (username: string, password: string) =>
    http.post<LoginResponse>('/auth/login', { username, password }).then((r) => r.data),
  /** Packaged native-offline only: exchange the launcher's HttpOnly claim for a local session. */
  nativeSession: () =>
    http.post<LoginResponse>('/auth/native-session').then((r) => r.data),
  me: () => http.get<CurrentUser>('/auth/me').then((r) => r.data),
  /** First-run setup: is there no account yet? (public) */
  setupStatus: () =>
    http.get<{ setup_required: boolean }>('/auth/setup').then((r) => r.data),
  /** First-run setup: create the admin account; returns a token (auto-login). */
  setup: (username: string, password: string) =>
    http.post<LoginResponse>('/auth/setup', { username, password }).then((r) => r.data),
  /** Change own password; requires the current password (re-auth). */
  changePassword: (currentPassword: string, newPassword: string) =>
    http
      .post('/auth/change-password', {
        current_password: currentPassword,
        new_password: newPassword,
      })
      .then((r) => r.data),
};

/* ----------------------------- Projects ---------------------------------- */
export const projectsApi = {
  list: (params?: PageParams) =>
    http.get<Project[]>('/projects', { params }).then((r) => r.data),
  /** Paginated variant — returns rows + envelope meta for list views. */
  listPage: (params?: PageParams) => fetchPage<Project[]>('/projects', params),
  get: (id: string) => http.get<Project>(`/projects/${id}`).then((r) => r.data),
  create: (body: Partial<Project>) => http.post<Project>('/projects', body).then((r) => r.data),
  importArchive: (archive: unknown) => http.post<Project>('/projects/import', archive).then((r) => r.data),
  remove: (id: string) => http.delete(`/projects/${id}`).then(() => undefined),
  topology: (id: string) =>
    http.get<Topology>(`/projects/${id}/topology`).then((r) => r.data),
  updateAnnotations: (id: string, annotations: Annotation[]) =>
    http
      .put<Annotation[]>(`/projects/${id}/annotations`, { annotations })
      .then((r) => r.data),
  /** Export the project as an NG-WS-03 archive envelope (used to capture an
   *  activity's initial/answer network in the Education author flow). */
  archive: (id: string) =>
    http.get<Record<string, unknown>>(`/projects/${id}/archive`).then((r) => r.data),
};

/* -------------------------------- Maps ------------------------------------ */
/** GET /api/maps/status shape (backend/app/services/offline_maps.py) —
 *  OFFLINE-MAP-2 uses this to decide local vs. online basemap tiles. */
export interface MapsStatus {
  available: boolean;
  path: string | null;
  region: string | null;
  attribution: string | null;
  min_zoom?: number | null;
  max_zoom?: number | null;
  /** "pbf" = vector MBTiles (OFFLINE-MAP-4); anything else/absent = raster. */
  format?: string | null;
  vector_layers?: unknown[] | null;
}

export const mapsApi = {
  status: () => http.get<MapsStatus>('/maps/status').then((r) => r.data),
  /** Install a user-supplied .mbtiles file as the offline basemap
   *  (OFFLINE-MAP-3 — first-run setup + Settings, no CLI/installer needed). */
  uploadOfflineMap: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return http
      .post<MapsStatus>('/maps/offline-map/upload', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 0, // region files can be hundreds of MB
      })
      .then((r) => r.data);
  },
  /** Download a .mbtiles file from a URL server-side and install it. */
  installOfflineMapFromUrl: (url: string) =>
    http
      .post<MapsStatus>('/maps/offline-map/download', { url }, { timeout: 0 })
      .then((r) => r.data),
  /** Remove the installed file, reverting to the online basemap. */
  removeOfflineMap: () => http.delete<MapsStatus>('/maps/offline-map').then((r) => r.data),
};

/* ------------------------------- Nodes ----------------------------------- */
export const nodesApi = {
  create: (body: Partial<NodeModel> & { seed_ports?: boolean }) => http.post<NodeModel>('/nodes', body).then((r) => r.data),
  update: (id: string, patch: Partial<NodeModel>) =>
    http.patch<NodeModel>(`/nodes/${id}`, patch).then((r) => r.data),
  remove: (id: string) => http.delete(`/nodes/${id}`).then(() => undefined),
  /** Move is sent debounced from the canvas to avoid request floods. */
  move: (id: string, x: number, y: number) =>
    http.patch<NodeModel>(`/nodes/${id}`, { x, y }).then((r) => r.data),
};

/* ------------------------------- Links ----------------------------------- */
export const linksApi = {
  /** The link as it is stored: the topology folds power and cable physics into status and delay. */
  get: (id: string) => http.get<LinkModel>(`/links/${id}`).then((r) => r.data),
  create: (body: Partial<LinkModel>) => http.post<LinkModel>('/links', body).then((r) => r.data),
  update: (id: string, patch: Partial<LinkModel>) =>
    http.patch<LinkModel>(`/links/${id}`, patch).then((r) => r.data),
  remove: (id: string) => http.delete(`/links/${id}`).then(() => undefined),
};

/* ----------------------------- Scenarios --------------------------------- */
export const scenariosApi = {
  list: (projectId: string) =>
    http.get<Scenario[]>('/scenarios', { params: { project_id: projectId } }).then((r) => r.data),
};

/* --------------------------- Physical plant ------------------------------ */
/**
 * Sites, racks, and cables (NG-PH-01/02/03). Devices are placed into racks via
 * the existing `nodesApi.update` (rack_id / ru_start / ru_span) — there is no
 * separate placement endpoint. `plant` returns per-link physical verdicts
 * (total length, added propagation delay, over-length errors).
 */
export const physicalApi = {
  createSite: (body: SiteCreate) => http.post<Site>('/sites', body).then((r) => r.data),
  listSites: (projectId: string) =>
    http.get<Site[]>('/sites', { params: { project_id: projectId } }).then((r) => r.data),
  getSite: (id: string) => http.get<Site>(`/sites/${id}`).then((r) => r.data),
  updateSite: (id: string, patch: SiteUpdate) =>
    http.patch<Site>(`/sites/${id}`, patch).then((r) => r.data),
  removeSite: (id: string) => http.delete(`/sites/${id}`).then(() => undefined),
  createRack: (body: RackCreate) => http.post<Rack>('/racks', body).then((r) => r.data),
  updateRack: (id: string, patch: RackUpdate) =>
    http.patch<Rack>(`/racks/${id}`, patch).then((r) => r.data),
  deleteRack: (id: string) => http.delete<{ deleted: string; unracked: number }>(`/racks/${encodeURIComponent(id)}`).then((r) => r.data),
  separatePower: (id: string) => http.post<Rack>(`/racks/${encodeURIComponent(id)}/separate-power`).then((r) => r.data),
  throwBreaker: (id: string, circuit: string, on: boolean) =>
    http.post<Rack>(`/racks/${encodeURIComponent(id)}/breakers`, { circuit, on }).then((r) => r.data),
  createCable: (body: CableCreate) => http.post<Cable>('/cables', body).then((r) => r.data),
  getCable: (id: string) => http.get<Cable>(`/cables/${id}`).then((r) => r.data),
  roomEquipment: () => http.get<RoomProduct[]>('/room-equipment').then((r) => r.data),
  floorTiles: () => http.get<FloorTile[]>('/floor-tiles').then((r) => r.data),
  siteCooling: (id: string) => http.get<SiteCooling>(`/sites/${encodeURIComponent(id)}/cooling`).then((r) => r.data),
  updateCable: (id: string, patch: CableUpdate) =>
    http.patch<Cable>(`/cables/${id}`, patch).then((r) => r.data),
  removeCable: (id: string) => http.delete(`/cables/${id}`).then(() => undefined),
  plant: (projectId: string) =>
    http.get<PlantReport>(`/projects/${projectId}/plant`).then((r) => r.data),
};

/* ------------------------------- Auto-rack -------------------------------- */
/** `backend/app/api/auto_rack.py`: a dry-run plan, then an atomic confirm guarded by its `revision`. */
export interface AutoRackPlacement {
  node_id: string;
  name: string;
  kind: string;
  rack_id: string;
  rack: string;
  ru_start: number;
  ru_span: number;
  /** Verified watts counted toward the rack totals. */
  watts: number;
  /** Best pack figure for display, even when provenance keeps it out of totals. */
  power_w?: number | null;
  power_status?: 'verified' | 'unverified' | 'not-published' | 'unknown';
}
export interface AutoRackRejection {
  node_id: string;
  name: string;
  kind: string;
  /** not_rackmountable | no_rack | no_free_ru | power_capacity | heat_capacity */
  reason: string;
  message: string;
}
export interface AutoRackViolation {
  rack_id: string;
  rack: string;
  kind: 'power' | 'heat';
  capacity_w: number;
  projected_w: number;
  /** Absent when the rack was already over its ceiling before any placement. */
  node_id?: string;
}
export interface AutoRackRack {
  rack_id: string;
  name: string;
  ru_height: number;
  ru_used: number;
  power_w: number;
  power_capacity_w: number | null;
  heat_w: number;
  heat_capacity_w: number | null;
}
export interface AutoRackPreview {
  project_id: string;
  revision: string;
  order: string[];
  placements: AutoRackPlacement[];
  rejected: AutoRackRejection[];
  capacity_violations: AutoRackViolation[];
  racks: AutoRackRack[];
  /** Placed nodes whose wattage is unknown or unverified, so it was not counted. */
  unknown_power: string[];
}
export interface AutoRackApplied {
  node_id: string;
  rack_id: string;
  ru_start: number;
  ru_span: number;
  site_id: string | null;
}

export const autoRackApi = {
  preview: (projectId: string, body: { node_ids?: string[]; rack_ids?: string[] } = {}) =>
    http.post<AutoRackPreview>(`/projects/${projectId}/auto-rack/preview`, body).then((r) => r.data),
  confirm: (projectId: string, preview: Pick<AutoRackPreview, 'revision' | 'placements'>) =>
    http
      .post<{ revision: string; applied: AutoRackApplied[] }>(`/projects/${projectId}/auto-rack/confirm`, {
        revision: preview.revision,
        placements: preview.placements.map(({ node_id, rack_id, ru_start, ru_span }) => ({ node_id, rack_id, ru_start, ru_span })),
      })
      .then((r) => r.data),
};

/* ------------------------------ Education -------------------------------- */
/**
 * Education activities + auto-grading (NG-EDU-01/02/03). An activity bundles
 * instructions with a starting network, a model answer, and weighted grading
 * checks; `grade` returns a live completion report, `submit` persists an
 * attempt. Import/export move activities as `.netgeo-lab` envelopes.
 */
export const educationApi = {
  list: () => http.get<Activity[]>('/activities').then((r) => r.data),
  get: (id: string) => http.get<Activity>(`/activities/${id}`).then((r) => r.data),
  create: (body: ActivityCreate) =>
    http.post<Activity>('/activities', body).then((r) => r.data),
  update: (id: string, body: Partial<ActivityCreate>) =>
    http.patch<Activity>(`/activities/${id}`, body).then((r) => r.data),
  remove: (id: string) => http.delete(`/activities/${id}`).then(() => undefined),
  /** Per-activity class overview (#22): attempts, students, mean/best score, on-time share. */
  summary: () => http.get<ActivitySummary[]>('/activities/summary').then((r) => r.data),
  /** Graded attempts, newest first (#22 results table). */
  results: (id: string) => http.get<GradeResult[]>(`/activities/${id}/results`).then((r) => r.data),
  /** Live, side-effect-free grade of a student's project against this activity. */
  grade: (activityId: string, projectId: string) =>
    http
      .post<GradeReport>(`/activities/${activityId}/grade`, { project_id: projectId })
      .then((r) => r.data),
  /** Grade **and persist** the attempt (records student + elapsed time). */
  submit: (activityId: string, body: GradeSubmit) =>
    http
      .post<GradeResult>(`/activities/${activityId}/submit`, body)
      .then((r) => r.data),
  /** Export an activity as a sharable `.netgeo-lab` envelope. */
  export: (activityId: string) =>
    http
      .get<Record<string, unknown>>(`/activities/${activityId}/export`)
      .then((r) => r.data),
  /** Create a fresh activity from a `.netgeo-lab` envelope. */
  import: (envelope: Record<string, unknown>) =>
    http.post<Activity>('/activities/import', envelope).then((r) => r.data),
  /** Import the activity's starting network as a fresh project for a student. */
  instantiate: (activityId: string) =>
    http
      .post<Project>(`/activities/${activityId}/instantiate`)
      .then((r) => r.data),
  /** Download all graded attempts for this activity as a CSV file. */
  downloadResultsCsv: async (activityId: string) => {
    const resp = await http.get<Blob>(`/activities/${activityId}/results.csv`, {
      responseType: 'blob',
    });
    const url = URL.createObjectURL(resp.data as unknown as Blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `activity-${activityId}-results.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 60_000); // native Qt fetches the blob after click()
  },
};

/* ----------------------------- Digital twin ------------------------------ */
/**
 * Digital twin (NG-TW-01/02, backend `app/api/twin.py`). Import a device config
 * into a real node; infer links across imported nodes (bulk, idempotent);
 * answer "can src reach dst?" over the twin with path + RIB evidence.
 * Per-proposal Accept/Reject is done client-side (see `twin/twinLogic.ts`) —
 * there is no dry-run endpoint; accepting a proposal calls `linksApi.create`.
 */
export type ConfigVendor = 'ios' | 'routeros';
export const twinApi = {
  importConfig: (projectId: string, vendor: ConfigVendor, text: string) =>
    http
      .post<NodeModel>(`/projects/${projectId}/import-config`, { vendor, text })
      .then((r) => r.data),
  inferLinks: (projectId: string) =>
    http.post<LinkModel[]>(`/projects/${projectId}/infer-links`).then((r) => r.data),
  reachability: (projectId: string, src: string, dst: string, count?: number) =>
    http
      .post<ReachabilityResult>(`/projects/${projectId}/reachability`, { src, dst, count })
      .then((r) => r.data),
  /** Pre-run OSPF lint (#24): rows already in the Problem Center's shape. */
  lintOspf: (projectId: string) =>
    http.get<LintFinding[]>(`/projects/${projectId}/lint/ospf`).then((r) => r.data),
  listWhatIf: (projectId: string) =>
    http.get<WhatIfScenario[]>(`/projects/${projectId}/whatif`).then((r) => r.data),
  createWhatIf: (projectId: string, body: Pick<WhatIfScenario, 'name' | 'mutations' | 'probes'>) =>
    http.post<WhatIfScenario>(`/projects/${projectId}/whatif`, body).then((r) => r.data),
  deleteWhatIf: (projectId: string, id: string) =>
    http.delete(`/projects/${projectId}/whatif/${id}`).then(() => undefined),
  runWhatIf: (projectId: string, id: string) =>
    http.post<WhatIfRun>(`/projects/${projectId}/whatif/${id}/run`).then((r) => r.data),
  telemetry: (projectId: string) =>
    http.get<TelemetryOverlay>(`/projects/${projectId}/telemetry`).then((r) => r.data),
};

export interface LintFinding {
  id: string;
  severity: 'critical' | 'warning' | 'info';
  title: string;
  node: string;
  nodeId?: string;
  detail: string;
  evidence: string[];
  actions: string[];
}

/* ----------------------------- Simulation -------------------------------- */
export const simApi = {
  start: (body: SimulateRequest) => {
    const { project_id, realtime = true } = body;
    // Ignore seed and horizon as per instructions
    if (realtime) {
      // Set mode to realtime first, then start simulation
      return http.post(`/lab/${project_id}/mode`, { mode: 'realtime' })
        .then(() => http.post(`/lab/${project_id}/run`))
        .then(r => r.data);
    } else {
      // For simulation mode, just start (could also set mode to simulation if needed)
      return http.post(`/lab/${project_id}/run`).then(r => r.data);
    }
  },
  pause: (projectId: string) => http.post(`/lab/${projectId}/run/pause`).then(r => r.data),
  resume: (projectId: string) => http.post(`/lab/${projectId}/run/resume`).then(r => r.data),
  step: (projectId: string) => http.post(`/lab/${projectId}/run/step`).then(r => r.data),
  stop: (projectId: string) => http.post(`/lab/${projectId}/run/stop`).then(r => r.data),
  status: (projectId: string) => http.get(`/lab/${projectId}/run/status`).then(r => r.data),
};

/* ------------------------------ Live lab ---------------------------------- */
/**
 * Packet-level diagnostics against the project's living lab (backend
 * `app/api/lab.py`). Ping/traceroute run through the discrete-event engine;
 * captures/tables expose the live per-link frames and per-device state.
 */
export interface PingResult {
  src: string;
  dst: string;
  sent: number;
  received: number;
  loss_pct: number;
  rtts_ms: number[];
  min_ms: number | null;
  avg_ms: number | null;
  max_ms: number | null;
  errors: string[];
  /** Session id + completion flag — in simulation mode results arrive as you step. */
  ident?: number;
  done?: boolean;
  mode?: LabMode;
}

export type LabMode = 'realtime' | 'simulation';

/** One dispatched engine event (NG-SIM-01). PACKET_TX/RX rows carry frame context. */
export interface LedgerRecord {
  seq: number;
  t: number;
  type: string;
  node: string;
  info?: string;
  link?: string;
  iface?: string;
  frame_id?: number;
  size?: number;
}

export interface LedgerResponse {
  hash: string;
  total: number;
  mode: LabMode;
  sim_time: number;
  pending_events: number;
  records: LedgerRecord[];
}

export interface StepResponse {
  project_id: string;
  dispatched: number;
  seq: number;
  sim_time: number;
  pending_events: number;
  records: LedgerRecord[];
}

export interface SeekResponse {
  project_id: string;
  mode: LabMode;
  seq: number;
  hash: string;
  sim_time: number;
  pending_events: number;
}

export interface TracerouteHop {
  hop: number;
  address: string | null;
  rtt_ms: number | null;
}
export interface TracerouteResult {
  src: string;
  dst: string;
  reached: boolean;
  hops: TracerouteHop[];
}

export interface CaptureRecord {
  t: number;
  link_id: string;
  iface: string;
  dir: 'tx' | 'rx' | 'drop';
  frame_id: number;
  size: number;
  info: string;
  layers: Record<string, Record<string, unknown>>;
}

export interface CliResult {
  node: string;
  output: string;
  prompt: string;
}

/** One IPv4 subnet row in the addressing-wizard preview (server-summarized). */
export interface AddressV4Row {
  segment: string;
  subnet: string;
  gateway: string;
  hosts: number;
}
/** One IPv6 (ULA) /64 row in the addressing-wizard preview. */
export interface AddressV6Row {
  segment: string;
  prefix: string;
  gateway: string;
}
export interface AddressPlanSummary {
  interfaces: number;
  lan_domains: number;
  p2p_links: number;
  ipv4: AddressV4Row[];
  ipv6: AddressV6Row[];
}
/** Result of POST /lab/{id}/auto-address (dry_run or apply). */
export interface AutoAddressResult {
  project_id: string;
  dry_run: boolean;
  nodes_updated: number;
  summary: AddressPlanSummary;
}

export const labApi = {
  ping: (projectId: string, src: string, dst: string, count = 4) =>
    http
      .post<PingResult>(`/lab/${projectId}/ping`, { src, dst, count })
      .then((r) => r.data),
  traceroute: (projectId: string, src: string, dst: string) =>
    http
      .post<TracerouteResult>(`/lab/${projectId}/traceroute`, { src, dst })
      .then((r) => r.data),
  cli: (projectId: string, node: string, command: string) =>
    http
      .post<CliResult>(`/lab/${projectId}/cli`, { node, command })
      .then((r) => r.data),
  captures: (projectId: string, linkId?: string, limit = 200, filter?: string) =>
    http
      .get<{ records: CaptureRecord[] }>(`/lab/${projectId}/captures`, {
        params: { link_id: linkId, limit, filter: filter || undefined },
      })
      .then((r) => r.data.records),
  /** Download the capture as a real .pcapng (opens in Wireshark). */
  downloadPcapng: async (projectId: string, linkId?: string) => {
    const resp = await http.get<Blob>(`/lab/${projectId}/pcapng`, {
      params: { link_id: linkId },
      responseType: 'blob',
    });
    const url = URL.createObjectURL(resp.data as unknown as Blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `netgeo-${projectId.slice(0, 8)}.pcapng`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 60_000); // native Qt fetches the blob after click()
  },
  tables: (projectId: string, nodeRef: string) =>
    http
      .get<Record<string, unknown>>(`/lab/${projectId}/tables/${nodeRef}`)
      .then((r) => r.data),
  autoAddress: (projectId: string, opts?: { dryRun?: boolean }) =>
    http
      .post<AutoAddressResult>(`/lab/${projectId}/auto-address`, undefined, {
        params: { dry_run: opts?.dryRun ? true : undefined },
      })
      .then((r) => r.data),
  /* --- Simulation mode (NG-SIM-01) --- */
  mode: (projectId: string, mode: LabMode) =>
    http
      .post<{ mode: LabMode; seq: number }>(`/lab/${projectId}/mode`, { mode })
      .then((r) => r.data),
  step: (projectId: string, body: { events?: number; duration?: number }) =>
    http.post<StepResponse>(`/lab/${projectId}/step`, body).then((r) => r.data),
  seek: (projectId: string, seq: number) =>
    http.post<SeekResponse>(`/lab/${projectId}/seek`, { seq }).then((r) => r.data),
  /** `fromSeq` -1: the newest `limit` records (a live view), else the records after `fromSeq`. */
  ledger: (projectId: string, fromSeq = 0, limit = 300) =>
    http
      .get<LedgerResponse>(`/lab/${projectId}/ledger`, {
        params: { from_seq: fromSeq, limit },
      })
      .then((r) => r.data),
};

/* ------------------------------ Wireless / RF ---------------------------- */
/**
 * Terrain LoS/Fresnel check (backend `app/api/wireless.py`). When no `profile`
 * is supplied the server tries to fetch a real DEM elevation profile from its
 * pinned, SSRF-safe provider and returns it alongside the verdict — the map
 * elevation-profile tool consumes exactly this. If the provider is offline,
 * `/wireless/elevation` (the raw proxy) returns 503, but `/los-check` and
 * `/rf/ptp` degrade gracefully to a flat-terrain profile instead (so RF
 * planning still works on air-gapped installs) — check `terrain_source`
 * (F67) before trusting the numbers: `"flat_fallback"` means every elevation
 * in `points` is 0 m, not measured.
 */
export interface ElevationSample {
  lat: number;
  lon: number;
  elevation_m: number;
  distance_m: number;
}
export interface ElevationProfile {
  samples: number;
  total_distance_m: number;
  points: ElevationSample[];
  terrain_source: 'dem' | 'flat_fallback';
}
export interface LosCheckResult {
  los_clear: boolean;
  fresnel_clear: boolean;
  worst_obstruction_m: number;
  min_clearance_ratio: number;
  distance_m: number;
  profile: ElevationProfile | null;
}
export const wirelessApi = {
  losCheck: (body: {
    a_lat: number;
    a_lon: number;
    b_lat: number;
    b_lon: number;
    frequency_ghz?: number;
    tx_height_m?: number;
    rx_height_m?: number;
    samples?: number;
  }) => http.post<LosCheckResult>('/wireless/los-check', body).then((r) => r.data),
};

/* ------------------------------ RF planning ------------------------------ */
/**
 * RF coverage raster (NG-RF-02, backend `app/api/rf.py`). One transmitter site
 * per placed AP/tower; the server returns a best-server RSSI grid (dBm per cell)
 * over the requested bbox. Deterministic — identical request → identical raster.
 * 422 on cell-cap overflow / bad geometry / unknown technology or model.
 */
export interface CoverageSite {
  lat: number;
  lon: number;
  height_m: number;
  tx_power_dbm?: number;
  freq_mhz?: number;
  tx_gain_dbi?: number;
  /** Sector antenna; without a bearing it radiates all round. */
  azimuth_deg?: number | null;
  beamwidth_deg?: number;
  beamwidth_v_deg?: number;
  downtilt_deg?: number;
}
export interface CoverageRasterRequest {
  sites: CoverageSite[];
  technology?: string;
  model_id?: string;
  rows: number;
  cols: number;
  min_lat: number;
  min_lon: number;
  max_lat: number;
  max_lon: number;
  rx_height_m?: number;
  rx_gain_dbi?: number;
  misc_loss_db?: number;
  /** Let hills between transmitter and cell cost signal. */
  terrain?: boolean;
}
export interface CoverageRasterResult {
  model_id: string;
  technology: string;
  rows: number;
  cols: number;
  bounds: { min_lat: number; min_lon: number; max_lat: number; max_lon: number };
  values: number[][]; // best-server dBm, row-major (rows × cols); row 0 = south
  legend: { label: string; min_dbm: number }[];
  study_key: string;
  site_count: number;
  terrain_source?: 'dem' | 'flat_fallback' | null;
}
/**
 * PtP link planning (NG-RF-03). `models` lists the propagation registry; `ptp`
 * runs a full link budget + terrain LoS/Fresnel verdict for one link. When
 * `profile` is omitted the server fetches a DEM profile and returns it, so the
 * RF workspace gets the elevation chart from the same call — but if the DEM
 * provider is offline it degrades to flat terrain rather than failing (F67:
 * check `result.profile.terrain_source`, see `ElevationProfile` above). 422 on
 * an unknown model / out-of-range frequency.
 */
export interface PropagationParam {
  name: string;
  default: unknown;
  description?: string;
  options?: string[];
}
export interface PropagationModelInfo {
  id: string;
  name: string;
  freq_min_mhz: number;
  freq_max_mhz: number;
  dist_min_m: number;
  dist_max_m: number;
  params: PropagationParam[];
  note?: string;
}
export interface PtpRequest {
  a_lat: number;
  a_lon: number;
  b_lat: number;
  b_lon: number;
  freq_mhz: number;
  tx_power_dbm?: number;
  tx_gain_dbi?: number;
  rx_gain_dbi?: number;
  misc_loss_db?: number;
  rx_sensitivity_dbm?: number;
  tx_height_m?: number;
  rx_height_m?: number;
  model_id?: string;
  params?: Record<string, unknown>;
  samples?: number;
  profile?: ElevationSample[] | null;
  rain_rate_mm_hr?: number;
  radio_a?: PtpRadio;
  radio_b?: PtpRadio;
}
/** One side's radio of a two-way budget. */
export interface PtpRadio {
  tx_power_dbm?: number;
  gain_dbi?: number;
  bandwidth_mhz?: number;
  sensitivity_dbm?: number;
}
export interface PtpDirection {
  tx_power_dbm: number;
  eirp_dbm: number;
  rssi_dbm: number;
  snr_db: number;
  mcs: number | null;
  modulation: string | null;
  throughput_mbps: number;
  fade_margin_db: number;
}
export interface PtpResult {
  model_id: string;
  distance_m: number;
  eirp_dbm: number;
  path_loss_db: number;
  rssi_dbm: number;
  fade_margin_db: number; // rssi − rx sensitivity
  los_clear: boolean;
  fresnel_clear: boolean;
  worst_obstruction_m: number;
  min_clearance_ratio: number;
  verdict: string; // "clear" | "obstructed"
  link_ok: boolean;
  profile: ElevationProfile | null;
  rain_fade_db?: number;
  terrain_loss_db?: number;
  a_to_b?: PtpDirection | null;
  b_to_a?: PtpDirection | null;
  bearing_a_to_b?: number | null;
  bearing_b_to_a?: number | null;
  /** What the radio rules of the country say about this link; empty or absent = nothing to report. */
  rule_warnings?: string[];
}
/**
 * PtMP sector planning (NG-RF-04) and auto product-select (NG-RF-05) — both
 * stateless POSTs over the same propagation registry as PtP. `RfStudy` is the
 * save-on-demand persistence record shared by all RF study kinds (NG-RF cross-
 * cutting): the client snapshots request + already-computed result, and reopening
 * returns that result verbatim (no recompute).
 */
export interface PtmpCpe {
  id: string;
  lat?: number | null;
  lon?: number | null;
  distance_m?: number | null;
  bearing_deg?: number | null;
  height_m?: number;
  rx_gain_dbi?: number;
  misc_loss_db?: number;
}
export interface PtmpRequest {
  lat: number;
  lon: number;
  height_m?: number;
  azimuth_deg: number;
  beamwidth_deg: number;
  downtilt_deg?: number;
  freq_mhz: number;
  bandwidth_mhz?: number;
  tx_power_dbm?: number;
  tx_gain_dbi?: number;
  rx_sensitivity_dbm?: number;
  model_id?: string;
  params?: Record<string, unknown>;
  cpes: PtmpCpe[];
}
export interface PtmpCpeResult {
  cpe_id: string;
  distance_m: number;
  bearing_deg: number;
  in_beam: boolean;
  path_loss_db: number;
  rssi_dbm: number;
  mcs: number | null;
  modulation: string | null;
  throughput_mbps: number;
  served: boolean;
}
export interface PtmpResult {
  model_id: string;
  azimuth_deg: number;
  beamwidth_deg: number;
  freq_mhz: number;
  bandwidth_mhz: number;
  cpes: PtmpCpeResult[];
  served_count: number;
  rule_warnings?: string[];
  sum_phy_mbps: number;
  airtime_fair_mbps: number;
}
export interface RadioCandidate {
  name: string;
  tx_power_dbm: number;
  antenna_gain_dbi: number;
  rx_sensitivity_dbm: number;
  cost: number;
  bandwidth_mhz?: number;
}
export interface ProductSelectRequest {
  distance_m: number;
  freq_mhz: number;
  target_throughput_mbps: number;
  model_id?: string;
  params?: Record<string, unknown>;
  tx_height_m?: number;
  rx_height_m?: number;
  misc_loss_db?: number;
  /** Where the link stands, for the radio rules of that country. */
  lat?: number;
  lon?: number;
  candidates: RadioCandidate[];
}
export interface ProductSelectItem {
  name: string;
  rssi_dbm: number;
  margin_db: number;
  predicted_throughput_mbps: number;
  cost: number;
  margin_per_cost: number;
  link_closes: boolean;
  meets_target: boolean;
  rule_warnings?: string[];
}
export interface ProductSelectResult {
  distance_m: number;
  freq_mhz: number;
  target_throughput_mbps: number;
  ranked: ProductSelectItem[];
}
export type RfStudyKind = 'coverage' | 'ptp' | 'ptmp' | 'product_select';
export interface RfStudy {
  id: string;
  project_id: string;
  kind: RfStudyKind;
  name: string;
  request: Record<string, unknown>;
  result: Record<string, unknown>;
  created_at: string;
}
export interface RfStudyCreate {
  project_id: string;
  kind: RfStudyKind;
  name?: string;
  request: Record<string, unknown>;
  result: Record<string, unknown>;
}
/** Static ISP radio catalog (23 devices, real datasheet specs) served by
 * `GET /api/rf/radios` — used to prefill Auto-Select/PtMP candidate fields.
 * No cost/bandwidth here: those stay user-supplied (see `RadioCandidate`). */
export interface RadioCatalogEntry {
  id: string;
  name: string;
  vendor: string;
  model: string;
  type: string;
  frequency_ghz: number;
  tx_power_dbm: number;
  antenna_gain_dbi: number;
  rx_sensitivity_dbm: number;
  max_range_km: number;
  max_throughput_mbps: number;
  standard: string;
  notes: string;
  /** True when the vendor's own product page marks this SKU discontinued. */
  eol?: boolean;
}
export const rfApi = {
  coverage: (body: CoverageRasterRequest) =>
    http.post<CoverageRasterResult>('/rf/coverage', body).then((r) => r.data),
  models: () => http.get<PropagationModelInfo[]>('/rf/models').then((r) => r.data),
  radios: () => http.get<RadioCatalogEntry[]>('/rf/radios').then((r) => r.data),
  ptp: (body: PtpRequest) => http.post<PtpResult>('/rf/ptp', body).then((r) => r.data),
  ptmp: (body: PtmpRequest) => http.post<PtmpResult>('/rf/ptmp', body).then((r) => r.data),
  productSelect: (body: ProductSelectRequest) =>
    http.post<ProductSelectResult>('/rf/product-select', body).then((r) => r.data),
  studies: {
    list: (projectId: string) =>
      http.get<RfStudy[]>('/rf/studies', { params: { project_id: projectId } }).then((r) => r.data),
    create: (body: RfStudyCreate) => http.post<RfStudy>('/rf/studies', body).then((r) => r.data),
    get: (id: string) => http.get<RfStudy>(`/rf/studies/${id}`).then((r) => r.data),
    remove: (id: string) => http.delete<{ deleted: string }>(`/rf/studies/${id}`).then((r) => r.data),
  },
};

/* ------------------------------ Fiber / FTTH ----------------------------- */
/**
 * Fiber plant / FTTH (NG-FI-01/02/03, backend `app/api/fiber.py`). A `FiberPath`
 * is a single ordered OLT→ONU chain of passive `FiberElement`s; `/budget` runs
 * the loss budget + GPON checks server-side (`services/fiber.py` is authoritative
 * — the client never recomputes loss). `bom`/`report` cover NG-FI-04 / NG-CFG-02.
 */
export type FiberKind = 'fiber' | 'splitter' | 'splice' | 'connector';
export type GponClass = 'b_plus' | 'c_plus' | 'c2';

export interface FiberElement {
  kind: FiberKind;
  length_m?: number; // fiber only
  atten_db_km?: number; // fiber only; omitted = G.652.D worst case 0.40 dB/km (backend)
  split_ratio?: number; // splitter only (the N in 1:N)
  loss_db?: number | null; // explicit override for any element
  label?: string;
}
export interface FiberPath {
  id: string;
  project_id: string;
  name: string;
  gpon_class: GponClass;
  elements: FiberElement[];
}
export interface FiberPathCreate {
  project_id: string;
  name: string;
  gpon_class?: GponClass;
  elements?: FiberElement[];
}
export interface FiberPathUpdate {
  name?: string;
  gpon_class?: GponClass;
  elements?: FiberElement[];
}
export interface FiberCheck {
  ok: boolean;
  reason: string;
}
export interface LossBudget {
  total_loss_db: number;
  budget_db: number;
  margin_db: number;
  passed: boolean;
  total_length_m: number;
  total_split: number;
  checks: FiberCheck[];
}
export interface BomItem {
  category: string;
  item: string;
  qty: number;
  unit: string;
  notes: string;
}
export const fiberApi = {
  list: (projectId: string) =>
    http.get<FiberPath[]>('/fiber-paths', { params: { project_id: projectId } }).then((r) => r.data),
  create: (body: FiberPathCreate) => http.post<FiberPath>('/fiber-paths', body).then((r) => r.data),
  update: (id: string, patch: FiberPathUpdate) =>
    http.patch<FiberPath>(`/fiber-paths/${id}`, patch).then((r) => r.data),
  remove: (id: string) => http.delete(`/fiber-paths/${id}`).then((r) => r.data),
  budget: (id: string) => http.get<LossBudget>(`/fiber-paths/${id}/budget`).then((r) => r.data),
  bom: (projectId: string) =>
    http.get<BomItem[]>(`/projects/${projectId}/bom`).then((r) => r.data),
  // HTML report is auth-gated (Bearer header), so it must go through this client
  // and be opened as a blob — a bare window.open would 401.
  report: (projectId: string) =>
    http.get<string>(`/projects/${projectId}/report`, { responseType: 'text' }).then((r) => r.data),
};

/* ----------------------------- Config-gen -------------------------------- */
/** Unified diff of a node's stored config vs a freshly regenerated one (NG-CFG-03). */
export interface ConfigDiff {
  node_id: string;
  vendor: string;
  had_stored: boolean;
  changed: boolean;
  /** Empty string when there is no change. `+`/`-`-prefixed unified-diff text. */
  diff: string;
}
/** Whole-project vendor export (NG-CFG-01): device name → rendered config text. */
export interface ProjectConfigExport {
  project_id: string;
  vendor: string;
  configs: Record<string, string>;
}

function attachmentName(disposition: string | undefined, fallback: string): string {
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(disposition ?? '')?.[1];
  if (encoded) {
    try {
      return decodeURIComponent(encoded);
    } catch {
      /* fall through to the plain filename */
    }
  }
  return /filename="?([^";]+)"?/i.exec(disposition ?? '')?.[1] || fallback;
}

function saveDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000); // native Qt fetches the blob after click()
}

export const configsApi = {
  apply: (projectId: string, nodeId: string, artifactId: string) =>
    http.post<ConfigApplyResult>(`/projects/${encodeURIComponent(projectId)}/nodes/${encodeURIComponent(nodeId)}/configs/${encodeURIComponent(artifactId)}/apply`).then((r) => r.data),
  generate: (nodeId: string, vendor?: string) =>
    http
      .post<ConfigArtifact>('/configs/generate', { node_id: nodeId, vendor })
      .then((r) => r.data),
  forNode: (nodeId: string) =>
    http.get<ConfigArtifact[]>('/configs', { params: { node_id: nodeId } }).then((r) => r.data),
  /** Live config first, then stored history: the shared source for Config Center and the dock Config tab. */
  liveHistory: async (nodeId: string) => {
    const live = await configsApi.generate(nodeId);
    const stored = await configsApi.forNode(nodeId).catch(() => []);
    return [live, ...stored.filter((artifact) => artifact.id !== live.id).reverse()];
  },
  /** Preview diff for one node; `vendor` omitted → the node's native NOS. */
  diff: (nodeId: string, vendor?: string) =>
    http
      .get<ConfigDiff>(`/nodes/${nodeId}/config/diff`, { params: { vendor: vendor || undefined } })
      .then((r) => r.data),
  /** Render every device's config for the project (native, or one target vendor). */
  exportProject: (projectId: string, vendor?: string) =>
    http
      .get<ProjectConfigExport>(`/projects/${projectId}/configs/export`, {
        params: { vendor: vendor || undefined },
      })
      .then((r) => r.data),
  /** Download one device under the backend's vendor-specific filename. */
  downloadNodeConfig: async (nodeId: string, vendor?: string) => {
    const res = await http.get<Blob>(`/nodes/${encodeURIComponent(nodeId)}/config/download`, {
      params: { vendor: vendor || undefined },
      responseType: 'blob',
    });
    saveDownload(res.data, attachmentName(res.headers['content-disposition'], 'device-config.cfg'));
  },
  /** Download a project as a ZIP of per-device, vendor-specific config files. */
  downloadProjectConfigs: async (projectId: string, vendor?: string) => {
    const res = await http.get<Blob>(`/projects/${encodeURIComponent(projectId)}/configs/download`, {
      params: { vendor: vendor || undefined },
      responseType: 'blob',
    });
    saveDownload(res.data, attachmentName(res.headers['content-disposition'], 'project-configs.zip'));
  },
};

/* --------------------------- Device types -------------------------------- */
/**
 * Device-type registry (MASTER_SPEC §4 / backend `device_types.py`).
 * Powers the map-mode Device Library: built-in catalog + operator-added
 * custom types (manual entry, Docker image, or uploaded appliance image).
 */
export interface DeviceType {
  id: string;
  name: string;
  category: string;
  icon?: string | null;
  description: string;
  builtin: boolean;
  /** Rack power datasheet (C-4/Rack#3) — optional, older entries omit these. */
  power_watts_idle?: number | null;
  power_watts_max?: number | null;
  /** Device console PoE budget — distinct from idle/max chassis draw above.
   *  null when the pack's datasheet never published one (non-PoE device). */
  poe_budget_w?: number | null;
  snmp_oids?: Record<string, string> | null;
  /** Rack faceplate identity (N4) — verbatim from the pack JSON, only present
   *  for device-library-pack entries. None for _BUILTIN/custom entries. */
  vendor?: string | null;
  /** Exact vendor orderable code when the pack has SKU-level evidence. */
  sku?: string | null;
  ports?:
    | { pattern?: string; count: number; type: string; speed_mbps?: number; role?: string; poe?: boolean }[]
    | null;
  physical?: {
    /** null or absent: the maker publishes none. */
    weight_kg?: number | null;
    /** Heaviest build, where only that is published. */
    weight_max_kg?: number | null;
    screen?: boolean;
    ru?: number;
    form_factor?: string;
    width_mm?: number | null;
    height_mm?: number | null;
    depth_mm?: number | null;
  } | null;
  /** The size is not from the maker, kept only to draw the model. */
  size_estimated?: boolean;
  /** Vendor-neutral stand-in, not a product. */
  generic?: boolean;
  device_class?: 'patch-panel-copper' | 'patch-panel-fiber' | 'pdu' | 'cable-manager' | string | null;
  chassis_asset?: string | null;
  /** Physical expansion bays. null means the device is fixed-configuration. */
  slots?: DeviceSlot[] | null;
  power_provenance?: Record<string, string> | null;
  /** Pack power-source block for UPS/PDU/rectifier plant/inverter nodes. */
  power_source?: {
    kind?: string;
    rated_w?: number | null;
    outlets?: { type: string; count?: number; bank?: string }[] | null;
    inlets?: { type: string; count?: number }[] | null;
  } | null;
  /** Fixed/non-modular supply metadata. */
  power_supply?: { kind?: string; count?: number; input?: 'ac' | 'dc' | 'hvdc' | 'ac-hvdc'; rated_w?: number | null; inlet_type?: InletType | null } | null;
  /** Server-derived (UX-BE). Absent on an older backend; the library then shows neutral defaults. */
  evidence_tier?: 'V' | 'Mixed' | 'Unverified' | 'Core';
  lifecycle_status?: 'current' | 'eos' | 'unknown';
  /** verified = measured SKU; spec-verified = SKU inventory with a measured same-family template; preview = no claim. */
  fidelity?: 'preview' | 'verified' | 'spec-verified';
  /** How a verified layout was confirmed; the UI badge is 'verified' for both. Default vendor. */
  verification_tier?: 'vendor' | 'third-party';
  placement?: 'indoor' | 'outdoor';
}

export interface DeviceSlot {
  id: string;
  slot_type: string;
  width?: 'half' | 'full' | 'double';
  position?: 'front' | 'rear' | 'top' | 'side' | 'internal';
  accepts: string[];
  form_factor?: string | null;
  lanes?: number | null;
  name_prefix?: string | null;
  group?: string | null;
  default_module?: string | null;
  must_be_filled?: boolean;
  blank_part?: string | null;
}

/** What a power supply takes at its cable end. */
export type InletType = 'iec-c14' | 'iec-c16' | 'iec-c20' | 'iec-c22' | 'dc-ring-lug' | 'dc-fork-lug' | 'dc-two-hole-lug' | 'dc-terminal-block' | 'dc-plug' | 'dc-dsub' | 'anderson';

export interface ModuleType {
  part: string;
  display_name: string;
  vendor: string;
  category: string;
  form_factor?: string | null;
  width: string;
  consumes: number;
  lanes?: number | null;
  speed_mbps?: number | null;
  airflow?: string | null;
  input?: 'ac' | 'dc' | 'hvdc' | 'ac-hvdc' | null;
  inlet_type?: InletType | null;
  input_voltage?: { nominal_v?: number | null; min_v?: number | null; max_v?: number | null } | null;
  ports: { pattern?: string; count?: number; type?: string; speed_mbps?: number; cage?: string }[];
  power?: { typical_w?: number | null; max_w?: number | null; rated_w?: number | null } | null;
  field_provenance: Record<string, { status?: string; source?: string; note?: string }>;
  pack_id?: string | null;
  compatible_hosts?: string[];
  pmd?: string | null;
  reach_m?: number | Record<string, number> | null;
  connector?: string | null;
}

export interface ModuleStateSlot extends DeviceSlot {
  state: 'empty' | 'installed' | 'consumed';
  part?: string | null;
  consumed_by?: string | null;
}

export interface ModuleStateCage {
  port: string;
  cage: string;
  speed_mbps: number;
  max_speed_mbps: number;
  part?: string | null;
}

export interface NodeModuleState {
  slots: ModuleStateSlot[];
  cages: ModuleStateCage[];
  installed_modules: InstalledModule[];
  warnings: string[];
  power?: { psu_bays: number; psu_installed: number; psu_state: 'n/a' | 'no_power' | 'not_redundant' | 'ok';
    fans_installed: number; fans_required: number | null; powered: boolean; thermal_warning: boolean; warnings: string[] };
}

export interface CompatibleModule {
  module: ModuleType;
  ok: boolean;
  code?: string;
  reason?: string;
}

export interface RoomProduct {
  id: string;
  kind: string;
  vendor: string;
  model: string;
  notes: string;
  /** Figures NetGeo worked out for its own design, as opposed to printed by a vendor. */
  computed: string[];
  derived: { floor_load_kg_m2?: number; loss_full_load_w?: number; runtime_min?: Record<string, number>; fuel_min?: Record<string, number> };
  sources: { title: string; url: string }[];
  [figure: string]: unknown;
}

/** Perforated floor panel, as its maker measured it at 25 Pa under the floor. */
export interface FloorTile { id: string; vendor: string; model: string; open_ratio: number; airflow_m3h: number; load_kn: number; source: { title: string; url: string } }

export interface SiteCooling {
  /** Cold air through the floor to the racks; null without a running room cooler or with in-row coolers. */
  air: { tile: string; tile_m3h: number; need_m3h: number; coolers_m3h: number | null; underfloor_pa: number; rise_k: number } | null;
  load_w: number;
  capacity_w: number;
  units: number;
  units_without_capacity: number;
  status: 'none' | 'off' | 'unknown' | 'insufficient' | 'N' | 'N+1';
  hold_min: [number, number] | null;
  /** Racked devices whose maker publishes no weight: their steel is not in `hold_min`. */
  mass_unpublished?: number;
  /** Some draw is not published: the heat is the least it can be. */
  lower_bound?: boolean;
  assumptions: { supply_c: number; limit_c: number };
  it_load_w: number;
  ups_loss_w: number;
  lights_w: number;
  mains: boolean;
  /** Temperature the coolers hold, null while they cannot. */
  room_c: number | null;
  power: { status: 'none' | 'off' | 'unknown' | 'overload' | 'N' | 'N+1'; source: 'mains' | 'genset' | 'battery' | 'none'; rated_w: number; runtime_min: number | null; left_min: number | null; batteries: number; fuel_min: number | null; fuel_left_min: number | null; dead_since_min: number | null };
  warnings: string[];
  not_included: string[];
  /** Racked devices without power because of the room. */
  down: number;
  /** Racks with a UPS, batteries or a rectifier of their own, which the room's power cut leaves running. */
  backed_up: number;
  items: { id: string; state: 'on' | 'off' | 'setup' | 'overload' | 'battery' | 'no-power' | 'standby' | 'not-connected' | 'genset' | 'no-fuel'; setpoint_c?: number; load_w?: number | null; load_pct?: number | null; rated_w?: number | null; energy_wh?: number | null; runtime_min?: number | null }[];
}

export interface RackPowerReport {
  /** Air its heat needs; `hold_min` = minutes to 32 C without cooling [air only, half the steel warming along]. */
  cooling?: Record<'typical' | 'max', { airflow_m3h: number; airflow_cfm: number; tiles: number; hold_min: [number, number] | null }> & {
    assumptions: Record<string, number>;
  };
  rack_id: string;
  rack: string;
  node_count: number;
  totals: { typical_w: number; max_w: number; typical_btu_h: number; max_btu_h: number; psu_capacity_w: number };
  redundancy: Record<'redundant' | 'non-redundant' | 'insufficient' | 'unknown' | 'unmodeled', number> & { off?: number };
  nodes: { node_id: string; name: string; typical_w: number; max_w: number; psu: { status: string; capacity_w: number | null; load_w: number | null; n_plus_1: boolean | null; two_n: boolean | null } }[];
  unknown: { node_id?: string; node?: string; item?: string; field: string; reason: string; claimed_w?: number }[];
  unknown_count: number;
  /** A published figure is missing for some device: the total is the least it can be. */
  lower_bound?: { typical_w: boolean; max_w: boolean };
  /** Devices whose maker publishes no weight; they are not in the mass the cooling figures use. */
  mass_unpublished?: number;
  /** Where the rack's -48 V comes from, per side; either side carries the whole load when the other is lost (ETSI EN 300 132-2). */
  dc_supply?: { side: 'A' | 'B'; source_id: string | null; source: string; rack_id: string | null; rack: string | null; load_w: number; load_a: number; worst_a: number; protection_min_a: number; lower_bound: boolean }[];
  power_domain?: 'ac' | 'dc' | 'mixed';
  power_domain_source?: string;
  power_domain_mismatches?: {
    node_id: string; node: string; psu_slot: string; part?: string | null;
    psu_domain: 'ac' | 'dc'; rack_domain: 'ac' | 'dc'; message: string;
  }[];
  warnings?: { code: string; message?: string; node?: string; node_ids?: string[] }[];
}

export const powerFeedsApi = {
  list: (projectId: string) =>
    http.get<PowerFeed[]>('/power-feeds', { params: { project_id: projectId } }).then((r) => r.data),
  create: (body: Omit<PowerFeed, 'id'>) => http.post<PowerFeed>('/power-feeds', body).then((r) => r.data),
};

export interface DeviceTypeCreate {
  name: string;
  category?: string;
  icon?: string | null;
  description?: string;
}

export const deviceTypesApi = {
  list: () => http.get<DeviceType[]>('/device-types').then((r) => r.data),
  create: (body: DeviceTypeCreate) =>
    http.post<DeviceType>('/device-types', body).then((r) => r.data),
  remove: (id: string) => http.delete(`/device-types/${id}`).then(() => undefined),
  /** Modules that fit a slot (or a cage `port`) of a bare device type; no node needed. */
  compatibleModules: (id: string, target: { slot_id?: string; port?: string }) =>
    http.get<CompatibleModule[]>(`/device-types/${encodeURIComponent(id)}/compatible-modules`, { params: target }).then((r) => r.data),

  /** Register a custom type backed by a Docker image. */
  fromDocker: (image: string, name?: string) =>
    http
      .post<DeviceType>('/device-types', {
        name: name?.trim() || image,
        category: 'docker',
        icon: 'docker',
        description: `Docker image: ${image}`,
      } satisfies DeviceTypeCreate)
      .then((r) => r.data),

  /**
   * Upload an appliance image (ISO/qcow2/img) to register a custom device type.
   * Sent as multipart/form-data to `/device-types/upload`.
   * NOTE: this depends on the backend `/device-types/upload` endpoint.
   */
  uploadImage: (
    file: File,
    opts?: { name?: string; onProgress?: (pct: number) => void },
  ) => {
    const form = new FormData();
    form.append('file', file);
    if (opts?.name) form.append('name', opts.name);
    return http
      .post<DeviceType>('/device-types/upload', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 0, // large uploads: no client timeout
        onUploadProgress: (e) => {
          if (opts?.onProgress && e.total) {
            opts.onProgress(Math.round((e.loaded / e.total) * 100));
          }
        },
      })
      .then((r) => r.data);
  },
};

export const modulesApi = {
  list: (params?: { category?: string; pack?: string }) =>
    http.get<ModuleType[]>('/module-types', { params }).then((r) => r.data),
  state: (nodeId: string) =>
    http.get<NodeModuleState>(`/nodes/${encodeURIComponent(nodeId)}/modules`).then((r) => r.data),
  compatible: (nodeId: string, target: { slot_id?: string; port?: string }, includeIncompatible = true) =>
    http.get<CompatibleModule[]>(`/nodes/${encodeURIComponent(nodeId)}/modules/compatible`, {
      params: { ...target, include_incompatible: includeIncompatible ? 1 : 0, replacing: 1 },
    }).then((r) => r.data),
  install: (nodeId: string, body: { part: string; slot_id?: string; port?: string; licenses?: string[]; /** Take out what is in there first. */ replace?: boolean }) =>
    http.post<{ node: NodeModel; modules: NodeModuleState }>(`/nodes/${encodeURIComponent(nodeId)}/modules`, body).then((r) => r.data),
  remove: (nodeId: string, target: { slot_id?: string; port?: string }) =>
    http.delete<{ node: NodeModel; modules: NodeModuleState }>(`/nodes/${encodeURIComponent(nodeId)}/modules`, { params: target }).then((r) => r.data),
  rackPower: (rackId: string) =>
    http.get<RackPowerReport>(`/racks/${encodeURIComponent(rackId)}/power`).then((r) => r.data),
};

/* --------------------------- Device library packs ------------------------ */
/**
 * Device library packs (NG-DL-02 / docs/design/15-DEVICE-LIBRARY-PACKS.md).
 * A pack is a drop-in folder of brand devices that merges into
 * `deviceTypesApi.list()` when enabled — see `backend/app/api/device_types.py`.
 */
export interface DevicePack {
  id: string;
  name: string;
  version: string;
  categories: string[];
  device_count: number;
  module_count?: number;
  enabled_by_default: boolean;
  source_note: string;
  summary?: string;
  rights_note?: string;
  enabled: boolean;
  type?: 'core' | 'vendor' | 'accessory' | 'nos';
  provenance?: { source: string; note?: string }[];
  licenses?: { name: string; scope?: string }[];
  assets?: Record<string, { body: string; rackmountAccessory?: string; trademark_pending?: boolean }>;
  removable?: boolean;
}

export const devicePacksApi = {
  list: () => http.get<DevicePack[]>('/device-packs').then((r) => r.data),
  /** part number -> GLB URL (rooted at `/api`) for the module GLBs of installed, enabled packs. */
  moduleAssets: () => http.get<Record<string, string>>('/device-packs/module-assets').then((r) => r.data),
  enable: (id: string) =>
    http.post<DevicePack>(`/device-packs/${id}/enable`).then((r) => r.data),
  disable: (id: string) =>
    http.post<DevicePack>(`/device-packs/${id}/disable`).then((r) => r.data),
  install: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return http.post<DevicePack>('/device-packs/install', form, { headers: { 'Content-Type': 'multipart/form-data' } }).then((r) => r.data);
  },
  uninstall: (id: string) =>
    http.delete(`/device-packs/${id}`).then((r) => r.data),
};

/* ---------------------- Bring-your-own NOS images ----------------------- */
export interface EulaAcknowledgement {
  user: string;
  time: string;
  text_hash: string;
  url: string;
}

export interface EmulationImage {
  id: string;
  owner: string;
  image_ref: string;
  image_id: string;
  digest: string;
  kind: string;
  license_class: string;
  registered: string;
  eula_ack: EulaAcknowledgement | null;
}

export const emulationImagesApi = {
  list: () => http.get<EmulationImage[]>('/emulation/images').then((r) => r.data),
  register: (image_ref: string, kind: string) =>
    http.post<EmulationImage>('/emulation/images', { image_ref, kind }).then((r) => r.data),
  acknowledge: (id: string, text: string, url: string) =>
    http
      .post<EmulationImage>(`/emulation/images/${encodeURIComponent(id)}/ack`, {
        accepted: true,
        text,
        url,
      })
      .then((r) => r.data),
  forget: (id: string) => http.delete(`/emulation/images/${encodeURIComponent(id)}`).then(() => undefined),
};

/* --------------------------- Virtual machines ---------------------------- */
export interface VmKind {
  key: string;
  label: string;
  engine: 'qemu' | 'dynamips' | 'virtualbox';
  nos: string;
  ram_mb: number;
  vcpus: number;
  nic_model: VmConfig['nic_model'];
  nics: number;
  disk_bus: VmConfig['disk_bus'];
  vendor_url: string;
  doc: string;
  verified: boolean;
  note: string;
  chassis?: { name: string; slots: number; slot0: string | null }[];
  default_chassis?: string;
  modules?: string[];
  wics?: string[];
}

export interface VmHost {
  enabled: boolean;
  reason: string | null;
  kinds: VmKind[];
  /** `reason`: why the user's VirtualBox machines cannot be used here, or null. */
  virtualbox?: { reason: string | null };
  qemu?: boolean;
  kvm?: 'ok' | 'denied' | 'missing';
  dynamips?: boolean;
  sandbox?: boolean;
  free_ram_mb?: number | null;
  limits?: { vms: number; ram_mb: number; vcpus: number; disk_mb: number; host_ram_mb: number };
  usage?: { vms: number; ram_mb: number; vcpus: number; disk_mb: number };
  disks?: { node_id: string; mb: number; running: boolean }[];
}

export interface VmStatus {
  node_id: string;
  state: 'stopped' | 'running' | 'failed';
  error: string | null;
  boot: number | null;
  disk_mb: number;
  rss_mb: number | null;
  mine: boolean;
  ports: {
    nic: number;
    name: string;
    interface_id: string | null;
    interface: string | null;
    peer: string | null;
    connected: boolean;
    why: string | null;
    rx: number;
    tx: number;
    drops: number;
  }[];
}

/** A machine of the user's own VirtualBox. */
export interface VirtualBoxMachine {
  uuid: string;
  name: string;
  ram_mb: number;
  cpus: number;
  adapters: number;
  state: string;
  os: string;
}

export const vmApi = {
  virtualbox: () =>
    http.get<{ reason: string | null; machines: VirtualBoxMachine[] }>('/emulation/virtualbox', { timeout: 200_000 }).then((r) => r.data),
  host: () => http.get<VmHost>('/emulation/vms').then((r) => r.data),
  status: (nodeId: string) => http.get<VmStatus>(`/nodes/${nodeId}/vm`).then((r) => r.data),
  action: (nodeId: string, action: 'start' | 'stop' | 'reload') =>
    // A guest may take 10 s to shut down cleanly before it is stopped. The first router of an IOS image on a Windows
    // drive unpacks it through WSL: 41 s measured for 131 MB.
    http.post<VmStatus>(`/nodes/${nodeId}/vm/${action}`, undefined, { timeout: 200_000 }).then((r) => r.data),
  idlePc: (nodeId: string) =>
    http
      .post<{ candidates: { value: string; count: number; applied?: boolean }[] }>(`/nodes/${nodeId}/vm/idle-pc`, undefined, { timeout: 60_000 })
      .then((r) => r.data.candidates),
  eraseDisk: (nodeId: string) => http.delete(`/emulation/vms/${nodeId}/disk`).then(() => undefined),
};

/* --------------------------- Engine in WSL (Windows app) -------------------------- */
export interface WslStatus {
  name: string;
  os: string;
  user: string;
  python: string;
  ready: boolean;
  /** The engine's own files and Python packages are in place. */
  prepared: boolean;
  problem: string | null;
  kvm: 'ok' | 'denied' | 'missing';
  qemu: boolean;
  dynamips: boolean;
  sandbox: boolean;
  manager: string;
  packages: string[];
}
export interface WslHost {
  supported: boolean;
  /** The Linux this engine runs in, when it does. */
  active: string | null;
  distros: { name: string; default: boolean }[];
  job: { distro: string | null; state: 'idle' | 'running' | 'done' | 'failed'; log: string[] };
  error: string | null;
}
export const wslApi = {
  host: () => http.get<WslHost>('/system/wsl', { timeout: 30_000 }).then((r) => r.data),
  // A stopped Linux starts first.
  status: (distro: string) => http.get<WslStatus>(`/system/wsl/${distro}`, { timeout: 70_000 }).then((r) => r.data),
  install: (distro: string) => http.post<WslHost['job']>(`/system/wsl/${distro}/install`, undefined, { timeout: 70_000 }).then((r) => r.data),
};

/* --------------------------- Host system / NICs -------------------------- */
export const systemApi = {
  interfaces: () =>
    http.get<{ interfaces: HostInterface[] }>('/system/interfaces').then((r) => r.data.interfaces),
  internet: () => http.get<InternetStatus>('/system/internet').then((r) => r.data),
};

/* ------------------------------ UI preferences --------------------------- */
export const prefsApi = {
  get: () => http.get<{ prefs: Record<string, string> }>('/ui-prefs').then((r) => r.data.prefs),
  put: (prefs: Record<string, string | null>) => http.put('/ui-prefs', { prefs }).then(() => undefined),
};

export interface BackendHealth { version: string; channel?: string }
export const healthApi = {
  get: () => http.get<BackendHealth>('/health').then((r) => r.data),
  /** Retry the state write now (T-08 banner). */
  retrySave: () => http.post<{ last_save_ok: boolean; error: string | null }>('/system/save').then((r) => r.data),
};

/* ----------------------------- Self-update ------------------------------- */
export interface UpdateCheck {
  current: string;
  latest: string | null;
  update_available: boolean;
  notes?: string;
  url?: string;
  published_at?: string;
  checked_at: number;
  /** False on the desktop app and bare containers: offer `url` instead of apply(). */
  can_apply?: boolean;
  /** True when the backend has UPDATE_TOKEN configured — apply() must then
   *  send the matching X-Update-Token header on top of the admin session. */
  token_required?: boolean;
  error?: string;
}
export interface UpdateStatus {
  state:
    | 'idle'
    | 'queued'
    | 'updating'
    | 'rebuilding'
    | 'restarting'
    | 'done'
    | 'up-to-date'
    | 'error';
  message?: string;
  at?: number;
}
export const updateApi = {
  /** Opt-in for automatic checks (default off). Reading/writing it never contacts GitHub. */
  settings: () => http.get<{ auto_check: boolean; asked?: boolean }>('/update/settings').then((r) => r.data),
  setSettings: (auto_check: boolean) =>
    http.put<{ auto_check: boolean; asked?: boolean }>('/update/settings', { auto_check }).then((r) => r.data),
  check: () => http.get<UpdateCheck>('/update/check').then((r) => r.data),
  status: () => http.get<UpdateStatus>('/update/status').then((r) => r.data),
  apply: (token?: string) =>
    http
      .post<UpdateStatus>('/update/apply', null, {
        headers: token ? { 'X-Update-Token': token } : undefined,
      })
      .then((r) => r.data),
};

export interface ActivitySummary {
  activity_id: string;
  submissions: number;
  students: number;
  avg_score: number | null;
  best_score: number | null;
  on_time_pct: number | null;
  last_submitted: string | null;
}

/**
 * linkStore — the map's link planner: two endpoints (free points, sites or placed radios), their radios and
 * heights, and the backend's point-to-point answer (budget per direction, terrain, Fresnel). It replaces the separate
 * "measure distance" and "elevation profile" tools (Surya, 19 Dec 2026). No RF maths here: `/api/rf/ptp` does it all.
 */
import { create } from 'zustand';
import { rfApi, type PtpResult, type RadioCatalogEntry, type RfStudy } from '@/api/client';
import { antennaHeightM } from '@/lib/antenna';
import type { NodeModel, Site } from '@/api/types';
import { useMapStore } from '@/store/mapStore';
import { useRfStore } from '@/store/rfStore';

export interface LinkEnd {
  name: string;
  lat: number;
  lng: number;
  /** Set when the end is a placed device/site: it then moves with that object, not by dragging. */
  ref: string | null;
  heightM: number;
  radioId: string; // '' = custom values
  txPowerDbm: number;
  gainDbi: number;
  sensitivityDbm: number;
  /** Datasheet ceiling of the chosen radio, so a strong signal never shows more than the box can carry. */
  maxMbps: number | null;
}

const DEFAULT_END = { heightM: 15, radioId: '', txPowerDbm: 23, gainDbi: 23, sensitivityDbm: -85, maxMbps: null };

export const freeEnd = (lat: number, lng: number, name: string): LinkEnd => ({ ...DEFAULT_END, name, lat, lng, ref: null });

export function endFromNode(n: NodeModel): LinkEnd {
  const r = n.radio;
  return {
    ...freeEnd(n.lat!, n.lon!, n.name),
    ref: n.id,
    ...(r && {
      heightM: antennaHeightM(n) || DEFAULT_END.heightM,
      txPowerDbm: r.tx_power_dbm,
      gainDbi: r.antenna_gain_dbi,
      sensitivityDbm: r.rx_sensitivity_dbm,
    }),
  };
}

/** A site is its mast: the first radio on it supplies the link values, the structure height the antenna height. */
export function endFromSite(s: Site, nodes: NodeModel[]): LinkEnd {
  const radio = nodes.find((n) => n.site_id === s.id && n.radio);
  const base = radio ? endFromNode({ ...radio, lat: s.lat, lon: s.lon }) : freeEnd(s.lat!, s.lon!, s.name);
  return { ...base, name: s.name, ref: s.id, heightM: s.height_agl_m || base.heightM };
}

interface SavedLink { ends: [LinkEnd, LinkEnd]; freqGhz: number; bwMhz: number; modelId: string }

/** A stored PtP study this planner can draw and reopen; null for studies saved by anything else. */
export function savedLink(study: RfStudy): SavedLink | null {
  const r = study.request as Partial<SavedLink>;
  return study.kind === 'ptp' && Array.isArray(r.ends) && r.ends.length === 2 && r.ends.every((e) => Number.isFinite(e?.lat) && Number.isFinite(e?.lng))
    ? (r as SavedLink)
    : null;
}

interface LinkState {
  ends: LinkEnd[]; // 0..2
  freqGhz: number;
  bwMhz: number;
  modelId: string;
  result: PtpResult | null;
  loading: boolean;
  error: string | null;
  savedId: string | null;
  collapsed: boolean;
  setCollapsed: (v: boolean) => void;
  pick: (end: LinkEnd) => void;
  open: (a: LinkEnd, b: LinkEnd, freqGhz?: number) => void;
  openSaved: (study: RfStudy) => void;
  patchEnd: (i: number, patch: Partial<LinkEnd>) => void;
  setRadio: (i: number, radio: RadioCatalogEntry | null) => void;
  setParams: (patch: { freqGhz?: number; bwMhz?: number; modelId?: string }) => void;
  swap: () => void;
  clear: () => void;
  run: () => Promise<void>;
  save: () => Promise<void>;
  removeSaved: () => Promise<void>;
}

let asked = 0;
let timer: ReturnType<typeof setTimeout> | undefined;

export const useLinkStore = create<LinkState>((set, get) => {
  // Typing and dragging change values many times a second: one request after they settle.
  const later = () => {
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => void get().run(), 250);
  };
  return {
    ends: [],
    freqGhz: 5.8,
    bwMhz: 40,
    modelId: 'fspl',
    result: null,
    loading: false,
    error: null,
    savedId: null,
    collapsed: false,
    setCollapsed: (collapsed) => set({ collapsed }),

    pick: (end) => {
      const { ends } = get();
      if (ends.length === 1) return get().open(ends[0]!, end);
      set({ ends: [end], freqGhz: 5.8, bwMhz: 40, result: null, error: null, savedId: null });
    },
    open: (a, b, freqGhz) => {
      set({ ends: [a, b], ...(freqGhz && { freqGhz }), result: null, error: null, savedId: null, collapsed: false });
      void get().run();
    },
    openSaved: (study) => {
      const link = savedLink(study);
      if (!link) return;
      set({ ...link, result: study.result as unknown as PtpResult, error: null, savedId: study.id, collapsed: false });
    },
    patchEnd: (i, patch) => {
      set((s) => ({ ends: s.ends.map((e, k) => (k === i ? { ...e, ...patch } : e)) }));
      if (Object.keys(patch).some((k) => k !== 'name')) later();
    },
    setRadio: (i, radio) => {
      if (!radio) return get().patchEnd(i, { radioId: '', maxMbps: null });
      set({ freqGhz: radio.frequency_ghz });
      get().patchEnd(i, {
        radioId: radio.id,
        txPowerDbm: radio.tx_power_dbm,
        gainDbi: radio.antenna_gain_dbi,
        sensitivityDbm: radio.rx_sensitivity_dbm,
        maxMbps: radio.max_throughput_mbps || null,
      });
    },
    setParams: (patch) => {
      set(patch);
      later();
    },
    swap: () => {
      set((s) => ({ ends: [...s.ends].reverse() }));
      void get().run();
    },
    clear: () => {
      asked++;
      if (timer) clearTimeout(timer);
      set({ ends: [], result: null, loading: false, error: null, savedId: null });
    },

    run: async () => {
      const { ends, freqGhz, bwMhz, modelId } = get();
      const [a, b] = ends;
      if (!a || !b) return;
      const me = ++asked;
      set({ loading: true, error: null });
      const radio = (e: LinkEnd) => ({ tx_power_dbm: e.txPowerDbm, gain_dbi: e.gainDbi, bandwidth_mhz: bwMhz, sensitivity_dbm: e.sensitivityDbm });
      try {
        const result = await rfApi.ptp({
          a_lat: a.lat, a_lon: a.lng, b_lat: b.lat, b_lon: b.lng,
          freq_mhz: freqGhz * 1000,
          tx_power_dbm: a.txPowerDbm, tx_gain_dbi: a.gainDbi, rx_gain_dbi: b.gainDbi, rx_sensitivity_dbm: b.sensitivityDbm,
          tx_height_m: Math.max(a.heightM, 0.1), rx_height_m: Math.max(b.heightM, 0.1),
          radio_a: radio(a), radio_b: radio(b),
          rain_rate_mm_hr: useMapStore.getState().rainRate,
          model_id: modelId,
          samples: 200,
        });
        if (me === asked) set({ result, loading: false });
      } catch (err) {
        if (me === asked) set({ loading: false, result: null, error: (err as { message?: string })?.message ?? 'Link calculation failed.' });
      }
    },

    save: async () => {
      const { ends, freqGhz, bwMhz, modelId, result, savedId } = get();
      if (ends.length !== 2 || !result) return;
      const rf = useRfStore.getState();
      const name = `${ends[0]!.name} - ${ends[1]!.name}`.slice(0, 120);
      await rf.saveStudy('ptp', name, { ends, freqGhz, bwMhz, modelId }, result as unknown as Record<string, unknown>);
      const { studyError, studies } = useRfStore.getState();
      if (studyError) return set({ error: studyError });
      set({ savedId: studies[0]?.id ?? null });
      if (savedId) await rf.deleteStudy(savedId); // studies are immutable: an edited link replaces its old copy
    },
    removeSaved: async () => {
      const { savedId } = get();
      if (savedId) await useRfStore.getState().deleteStudy(savedId);
      get().clear();
    },
  };
});

/**
 * Front-panel live state (LED / screen / buttons) contract, coded against the backend `panel-state` worker:
 *   GET  /api/projects/{pid}/panel-state?nodes=a,b  -> PanelSnapshot
 *   WS   -> {"type":"panel-sub","nodes":[...]}   <-  {"type":"panel", t, d:{id:{ports:{iface:tuple}}}}  (changed ports only)
 *   POST /api/projects/{pid}/nodes/{nid}/panel-action {"button":"power|reset|uid|mode|up|down|ok|esc"}
 * Source of truth: backend/README.md section 5.1. `mockPanelSource` only exists in DEV builds (404/501 fallback, or
 * VITE_PANEL_MOCK=1 under the dev server); a production build never selects it.
 */
import { http } from '@/api/client';
import { topologyChannel } from '@/api/ws';

/** [link 0|1, activity level 0-3 (act0..act3), speed code 0-7 (see SPEED_LABEL), duplex 1=full 0=half] */
export type PanelPortState = [number, number, number, number];
export interface PanelNodeState {
  power: 'on' | 'off' | 'booting';
  ports: Record<string, PanelPortState>;
  /** chassis LEDs by name (sys, psuN, fan, uid): 'green' | 'amber' | 'off' | 'blink' per the contract, see ledPanel.sysLedValue */
  leds: Record<string, unknown>;
  screen: null | { lines: string[] };
}
export interface PanelSnapshot { t: number; nodes: Record<string, PanelNodeState> }
/** `up` to `esc` are the keys beside a display. */
export type PanelButton = 'power' | 'reset' | 'uid' | 'mode' | 'up' | 'down' | 'ok' | 'esc';
/** backend/README.md section 5.1 speed_code: 0 down, 1 10M, 2 100M, 3 1G, 4 10G, 5 25G, 6 40G, 7 >=100G. */
export const SPEED_LABEL = ['down', '10M', '100M', '1G', '10G', '25G', '40G', '100G+'] as const;
/** Port-only WS frame: `{"type":"panel","t","d":{node:{ports:{iface:tuple}}}}` (first frame after panel-sub = full port baseline). */
export interface PanelDeltaFrame { type: 'panel'; t: number; d: Record<string, { ports: Record<string, PanelPortState> }> }

/** Fold a port-only delta into the last full per-node state; nodes without a baseline are skipped. */
export function mergePanelDelta(last: Record<string, PanelNodeState>, f: PanelDeltaFrame): PanelSnapshot {
  const nodes: Record<string, PanelNodeState> = {};
  for (const [id, { ports }] of Object.entries(f.d ?? {})) {
    const base = last[id];
    if (!base) continue;
    nodes[id] = last[id] = { ...base, ports: { ...base.ports, ...ports } };
  }
  return { t: f.t, nodes };
}

export interface PanelSource {
  snapshot(nodes: string[]): Promise<PanelSnapshot>;
  /** Replace the subscription; deltas arrive through `onDelta`. Returns an unsubscribe. */
  subscribe(nodes: string[], onDelta: (d: PanelSnapshot) => void): () => void;
  action(node: string, button: PanelButton): Promise<void>;
}

export function realPanelSource(projectId: string): PanelSource {
  const base = `/projects/${encodeURIComponent(projectId)}`;
  const last: Record<string, PanelNodeState> = {}; // WS frames carry ports only: leds/power/screen come from the snapshot
  return {
    snapshot: async (nodes) => {
      const snap = (await http.get<PanelSnapshot>(`${base}/panel-state`, { params: { nodes: nodes.join(',') } })).data;
      Object.assign(last, snap.nodes);
      return snap;
    },
    subscribe(nodes, onDelta) {
      const ch = topologyChannel(projectId);
      const off = ch.onMessage((m) => {
        const msg = m as unknown as { type?: string } & PanelDeltaFrame;
        if (msg.type === 'panel') onDelta(mergePanelDelta(last, msg));
      });
      ch.onState((s) => { if (s === 'open') ch.send({ type: 'panel-sub', nodes }); });
      ch.connect();
      return () => { off(); ch.send({ type: 'panel-sub', nodes: [] }); ch.close(); };
    },
    action: async (node, button) => { await http.post(`${base}/nodes/${encodeURIComponent(node)}/panel-action`, { button }); },
  };
}

/** Deterministic fake: every port of a node cycles through link/act/speed from a hash of ids, so tests are stable. */
export function mockPanelSource(ifnames: (node: string) => string[] = () => []): PanelSource {
  const hash = (s: string) => { let h = 2166136261; for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619); return h >>> 0; };
  const make = (node: string, tick: number): PanelNodeState => {
    const ports: Record<string, PanelPortState> = {};
    ifnames(node).forEach((n, i) => {
      const h = hash(node + n);
      const up = h % 4 !== 0 ? 1 : 0;
      ports[n] = [up, up ? (h >> 3) % 4 : 0, up ? 2 + ((h >> 5) % 4) : 0, 1]; // speed 2..5 = 100M..25G
      if (up && tick % 7 === i % 7) ports[n][1] = (ports[n][1] + 1) % 4;
    });
    return { power: 'on', ports, leds: { sys: 'green', uid: hash(node) % 9 === 0 ? 'blink' : 'off' }, screen: { lines: [node, `up ${tick}s`, `${Object.values(ports).filter((p) => p[0]).length} ports up`] } };
  };
  return {
    snapshot: async (nodes) => ({ t: Date.now() / 1000, nodes: Object.fromEntries(nodes.map((n) => [n, make(n, 0)])) }),
    subscribe(nodes, onDelta) {
      let tick = 0;
      const id = setInterval(() => { tick++; onDelta({ t: Date.now() / 1000, nodes: Object.fromEntries(nodes.map((n) => [n, make(n, tick)])) }); }, 1000);
      return () => clearInterval(id);
    },
    action: async () => undefined,
  };
}

export function createPanelSource(projectId: string, ifnames?: (node: string) => string[]): PanelSource {
  const real = realPanelSource(projectId);
  if (!import.meta.env.DEV) return real; // production: never the mock, not even with VITE_PANEL_MOCK
  if (import.meta.env.VITE_PANEL_MOCK === '1') return mockPanelSource(ifnames);
  // dev only: fall back to the mock while the backend endpoint is not deployed (404/501), never in production
  let mock: PanelSource | null = null;
  return {
    snapshot: async (nodes) => {
      if (mock) return mock.snapshot(nodes);
      try { return await real.snapshot(nodes); } catch (e) {
        const status = (e as { response?: { status?: number } }).response?.status;
        if (status === 404 || status === 501) { mock = mockPanelSource(ifnames); return mock.snapshot(nodes); }
        throw e;
      }
    },
    subscribe: (nodes, cb) => (mock ?? real).subscribe(nodes, cb),
    action: (node, b) => (mock ?? real).action(node, b),
  };
}

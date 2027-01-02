import type { DcFeeder } from './dcFeeders';
import { itemModel, modelId, type RoomItem, type SiteRoom } from './roomPlan';

/** H07RN-F flexible cable, Nexans TRIFLEX datasheet: size mm², largest outer diameter mm, current in free air at 30 °C laid fixed / moved, A.
 *  Diameters up to 16 mm² are the same in Goldwing's H07RN-F sheet. */
const CORE3 = [[2.5, 14, 32, 25], [4, 16.2, 43, 29], [6, 18, 56, 36], [10, 24.2, 77, 51], [16, 27.6, 102, 67], [25, 33, 136, 89], [35, 37.1, 168, 110]] as const;
const CORE5 = [[2.5, 17, 29, 20], [4, 19.9, 38, 30], [6, 22.2, 50, 38], [10, 29.1, 68, 54], [16, 33.3, 92, 71], [25, 40.4, 122, 94], [35, 45.1, 150, 114], [50, 53, 182, 143], [70, 60, 232, 178], [95, 67, 281, 210]] as const;
/** Same datasheet: no tighter than 4 diameters once laid. */
const BEND = 4;
/** Single-phase circuit of a rack PDU: an IEC 60309 32 A plug. */
export const PDU_CIRCUIT_A = 32;
/** What the equipment draws or gives at full rating (network/devices/room_equipment.json; powerRuns.test.ts keeps them equal). */
export const RATED: Record<string, { w?: number; efficiency?: number; a?: number }> = {
  'delta-modulon-dph-80k': { w: 80000, efficiency: 0.962 }, 'huawei-ups5000-e-120k': { w: 120000, efficiency: 0.96 },
  'fgwilson-p33-3': { w: 26400 }, 'fgwilson-p50-3': { w: 40000 }, 'fgwilson-p900-1': { w: 713600 }, 'netgeo-ng-ats100': { a: 100 }, 'netgeo-ng-ats630': { a: 630 },
};

/** Rectifier shelves by model asset: modules at full rating, the part whose datasheet is used (packs/power/modules/power-modules.json). */
export const RECTIFIERS: Record<string, { modules: number; part: string; w: number; efficiency: number }> = {
  'chassis-vertiv-netsure-7100-17k5': { modules: 5, part: 'R48-3500e3', w: 3500, efficiency: 0.963 },
  'chassis-delta-dps-2900b-48-3': { modules: 3, part: 'DPR-2900B-48', w: 2900, efficiency: 0.964 },
};
/** Current of the fullest phase: the modules are single-phase and spread over the three. */
export const rectifierAmps = (r: { modules: number; w: number; efficiency: number }) => (Math.ceil(r.modules / 3) * r.w) / r.efficiency / 230;

export interface PowerCable { size: string; odM: number; bendM: number; amps: number }
/** The thinnest cable that carries `amps`: a rack lead by its lower, moved rating, the others laid fixed. One cable alone: grouping and voltage drop are not counted. */
export function cableFor(amps: number, cores: 3 | 5): PowerCable | null {
  const row = (cores === 3 ? CORE3 : CORE5).find((r) => r[cores === 3 ? 3 : 2] >= amps);
  return row ? { size: `${cores}G${row[0]}`, odM: row[1] / 1000, bendM: (row[1] * BEND) / 1000, amps } : null;
}
/** Line current at 400 V three-phase. */
export const lineAmps = (w: number, pf = 1) => w / (Math.sqrt(3) * 400 * pf);

type P3 = [number, number, number];
export interface PduFeed { rack: string; side: 'A' | 'B'; /** This is the AC supply of a rectifier shelf (its model asset), not a PDU. */ rectifier?: string; /** From there forward to the back of that shelf. */ reach?: number; /** Underside of the PDU. */ x: number; y: number; z: number; /** Which way the rear of the rack looks. */ rear: 1 | -1; /** Rear face of the rack. */ rearZ: number }
/** One conductor of a -48 V feeder below the floor, between the holes its ends come through; without `from` it goes to the building's DC panel on the back wall. `dir` is towards the rear of the rack it feeds. */
export interface DcRun { feeder: DcFeeder; k: number; to: readonly [number, number]; from?: readonly [number, number]; dir: 1 | -1 }
export interface PowerRun { dc?: DcRun; from: string; to: string; cable: PowerCable; pts: P3[]; feed?: 'A' | 'B'; rack?: string; shelf?: { rear: 1 | -1; reach: number }; /** Where it passes the floor. */ holes: [number, number][] }

/** Underside of the tiles and top of the slab below them. */
export const PLENUM = { top: -0.036, slab: -0.486 };
const HIGH = -0.31;
const NAMES = { ups: 'UPS', ats: 'Transfer switch', genset: 'Generator' } as const;

const dot = (a: P3, b: P3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const clamp = (v: number) => Math.min(1, Math.max(0, v));
/** Shortest distance between the straight pieces ab and cd. */
export function apart(a: P3, b: P3, c: P3, d: P3): number {
  const u = b.map((v, i) => v - a[i]!) as P3, v = d.map((w, i) => w - c[i]!) as P3, w = a.map((q, i) => q - c[i]!) as P3;
  const uu = dot(u, u), vv = dot(v, v), uv = dot(u, v), uw = dot(u, w), vw = dot(v, w), den = uu * vv - uv * uv;
  let s = den > 1e-12 * uu * vv ? clamp((uv * vw - vv * uw) / den) : 0;
  const t = clamp(vv ? (uv * s + vw) / vv : 0);
  s = clamp(uu ? (uv * t - uw) / uu : 0);
  return Math.hypot(...w.map((q, i) => q + s * u[i]! - t * v[i]!));
}

interface End { name: string; x: number; z: number; /** Where it ends above the floor; undefined = it stays below (wall, generator outside). */ y?: number; /** Half the room for cables side by side. */ half: number; alongZ?: boolean }

/** Power cables below the raised floor: rack PDUs to the UPS, rectifiers to the transfer switch (they have batteries of their own), UPS to the transfer switch, that to the mains and the generator.
 *  Runs along x lie on the slab, runs along z above them, and each takes the first lane that is free. */
export function powerRuns(room: SiteRoom, feeds: readonly PduFeed[], wallZ: number, dc: readonly DcRun[] = []): { runs: PowerRun[]; /** Cables that found no free lane. */ left: string[] } {
  const of = (kind: RoomItem['kind']) => room.items.filter((i) => i.kind === kind);
  const label = (i: RoomItem) => { const same = of(i.kind); return NAMES[i.kind as keyof typeof NAMES] + (same.length > 1 ? ` ${same.indexOf(i) + 1}` : ''); };
  const rated = (i: RoomItem) => RATED[modelId(i)] ?? {};
  const end = (i: RoomItem): End => {
    const m = itemModel(i);
    return { name: label(i), x: i.x, z: i.z, y: i.kind === 'genset' ? undefined : m.up ?? 0.1, half: m.w / 2 - 0.08, alongZ: i.turn % 180 !== 0 };
  };
  const ups = of('ups'), ats = of('ats')[0];
  const mains: End = { name: 'Building mains', x: ats ? ats.x : 0, z: wallZ + 0.02, half: room.width_m / 2 - 0.3 };
  const board = ats ? end(ats) : mains;

  const laid: { a: P3; b: P3; r: number; pair?: string }[] = [];
  /** The two conductors of one feeder lie against each other; anything else keeps its distance. */
  const free = (pts: P3[], r: number, pair?: string) => pts.every((a, k) => {
    const b = pts[k + 1];
    return !b || laid.every((o) => {
      const gap = pair && o.pair === pair ? (r + o.r) * 1.01 : (r + o.r) * 1.15 + 0.004;
      for (let q = 0; q < 3; q++) if (Math.max(a[q]!, b[q]!) + gap < Math.min(o.a[q]!, o.b[q]!) || Math.min(a[q]!, b[q]!) - gap > Math.max(o.a[q]!, o.b[q]!)) return true;
      return apart(a, b, o.a, o.b) >= gap;
    });
  });
  const out = (n: number, step: number) => (n % 2 ? 1 : -1) * Math.ceil(n / 2) * step;

  const runs: PowerRun[] = [], left: string[] = [], used = new Set<string>(); // places at an end that a cable has already
  const inside = Math.abs(wallZ) - 0.1;
  const lay = (from: Omit<PowerRun, 'cable' | 'pts' | 'to' | 'holes'>, start: End, to: End, cable: PowerCable | null, lanes: { z: number; dir: 1 | -1 }, fixed = false) => {
    if (!cable) { left.push(`${from.from} to ${to.name}`); return; }
    const r = cable.odM / 2, rise = Math.max(0.03, cable.odM * 1.4), step = cable.odM * 1.3 + 0.004, bend = cable.bendM;
    const at = (e: End, off: number): [number, number] => (e.alongZ ? [e.x, e.z + off] : [e.x + off, e.z]);
    const slots = (e: End, one: boolean) => (one ? [0] : Array.from({ length: 1 + 2 * Math.floor(e.half / step) }, (_, n) => out(n, step)));
    // lanes run away from the start first, then back under it; the nearest rack goes to the far side of the cabinet, so the next cables never cut across it
    const ends = slots(to, false);
    if (fixed && !to.alongZ) ends.sort((p, q) => (q - p) * (Math.sign(to.x - start.x) || 1));
    for (let lane = 0; lane < 120; lane++) for (const a of slots(start, fixed)) for (let up = 0; up < (cable.odM < 0.02 ? 4 : 3); up++) for (const b of ends) {
      // cables lie up to three or four deep; a higher one comes up just before the one below it
      const [x0, z0] = at(start, a), [x1, zE] = at(to, b), zT = lanes.z + lanes.dir * (lane < 60 ? lane : -(lane - 60)) * 0.03, z1 = to.half ? zE + Math.sign(zT - zE) * up * (rise + 0.01) : zE, high = HIGH + up * rise, low = PLENUM.slab + r + 0.002 + up * rise, dx = Math.abs(x1 - x0), s = Math.sign(x1 - x0);
      const place = `${to.name}/${b.toFixed(3)}/${up}`;
      if (used.has(place) || Math.abs(zT) > inside) continue;
      // two places almost opposite each other: no room for a sideways stretch, so the cable goes there at a slight angle
      const straight = dx < 1e-6 || (!to.half && dx < 2.1 * bend && Math.abs(z1 - z0) > 6 * bend), ramp = Math.max(0.3, bend * 1.6);
      if (!straight && (dx < 2.1 * bend || Math.abs(zT - z0) < 2.1 * bend || Math.abs(zT - z1) < 2.1 * bend)) continue;
      const pts: P3[] = [];
      if (start.y !== undefined) pts.push([x0, start.y, z0]);
      pts.push([x0, high, z0]);
      if (!straight) {
        pts.push([x0, high, zT]);
        if (dx > 2 * ramp + 0.2) pts.push([x0 + s * ramp, low, zT], [x1 - s * ramp, low, zT]);
        pts.push([x1, high, zT]);
      }
      pts.push([x1, high, z1]);
      if (to.y !== undefined) pts.push([x1, to.y, z1]);
      if (!free(pts, r, from.dc?.feeder.id)) continue;
      for (let k = 1; k < pts.length; k++) laid.push({ a: pts[k - 1]!, b: pts[k]!, r, pair: from.dc?.feeder.id });
      used.add(place);
      runs.push({ ...from, to: to.name, cable, pts, holes: [...(start.y !== undefined ? [[x0, z0] as [number, number]] : []), ...(to.y !== undefined ? [[x1, z1] as [number, number]] : [])] });
      return;
    }
    left.push(`${from.from} to ${to.name}`);
  };

  // the thick ones first: they need the widest turns
  const between = (a: End, b: End): { z: number; dir: 1 | -1 } => { const z = (a.z + b.z) / 2; return { z, dir: z > 0 ? -1 : 1 }; };
  for (const u of ups) { const { w = 0, efficiency = 1 } = rated(u), e = end(u); lay({ from: e.name }, e, board, cableFor(lineAmps(w / efficiency), 5), between(e, board)); }
  if (ats) {
    const e = end(ats), amps = rated(ats).a ?? 0;
    lay({ from: e.name }, e, mains, cableFor(amps, 5), between(e, mains));
    for (const g of of('genset')) { const s = end(g); lay({ from: s.name }, s, e, cableFor(lineAmps(rated(g).w ?? 0, 0.8), 5), between(s, e)); }
  }
  const lead = cableFor(PDU_CIRCUIT_A, 3)!;
  const target = (f: PduFeed) => { if (f.rectifier) return board; const u = f.side === 'B' ? ups[1] ?? ups[0] : ups[0]; return u ? end(u) : board; };
  for (const f of [...feeds].sort((a, b) => Math.abs(a.x - target(a).x) - Math.abs(b.x - target(b).x))) {
    const shelf = f.rectifier ? RECTIFIERS[f.rectifier] : undefined;
    if (f.rectifier && !shelf) continue;
    lay({ from: shelf ? `${f.rack} rectifier` : `${f.rack} PDU ${f.side}`, feed: shelf ? undefined : f.side, rack: f.rack, shelf: shelf && { rear: f.rear, reach: f.reach ?? 0 } }, { name: f.rack, x: f.x, z: f.z, y: f.y, half: 0 }, target(f), shelf ? cableFor(rectifierAmps(shelf), 5) : lead, { z: f.rearZ + f.rear * 0.12, dir: f.rear }, true);
  }
  const panel: End = { name: 'DC panel', x: -room.width_m / 4, z: wallZ + 0.02, half: 0.6 };
  for (const run of dc) {
    const { cable } = run.feeder, [x, z] = run.to;
    lay({ from: run.feeder.label, rack: run.feeder.to, dc: run }, { name: run.feeder.id, x, z, y: 0, half: 0 }, run.from ? { name: `${run.feeder.id}:${run.k}`, x: run.from[0], z: run.from[1], y: 0, half: 0 } : panel,
      { ...cable, size: cable.size }, { z: z + run.dir * 0.2, dir: run.dir }, true);
  }
  return { runs, left };
}
export const runLength = (r: Pick<PowerRun, 'pts'>) => r.pts.slice(1).reduce((m, p, k) => m + Math.hypot(...p.map((v, q) => v - r.pts[k]![q]!)), 0);

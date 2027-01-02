/** Room around the racks, metres, x = z = 0 in its middle. One row stands there facing +z unless `rows` says otherwise; an item's x/z is the middle of its footprint. */
export type RoomKind = 'cooler' | 'inrow' | 'ups' | 'battery' | 'genset' | 'ats';
export interface RoomItem { id: string; kind: RoomKind; x: number; z: number; turn: 0 | 90 | 180 | 270;
/** Id in network/devices/room_equipment.json; absent = the default of its kind. */ model?: string | null;
  capacity_w?: number | null; on?: boolean; setpoint_c?: number }
/** A device of the topology on the ceiling or on a wall. `turn`: the way that wall faces; `up`: height on it. */
export interface RoomMount { id: string; on: 'ceiling' | 'wall'; x: number; z: number; turn: 0 | 90 | 180 | 270; up: number }
export interface SiteRoom { width_m: number; depth_m: number; height_m: number; walls: boolean; mains?: boolean; /** Minutes into the power cut being played out. */ outage_min?: number; dark?: string[]; mounts?: RoomMount[]; items: RoomItem[]; rows?: RoomRow[]; /** Id of the perforated tile in front of the racks. */ floor_tile?: string | null; /** Counts saves: the server refuses one that is based on an older room. */ rev?: number | null }
/** Racks side by side, their middle at `z`; turn 0 faces +z, 180 faces -z. */
export interface RoomRow { id: string; z: number; turn: 0 | 180 }
/** Footprint of a row; without z it is the one in the middle. d = 0: nothing stands in it yet. */
export interface RowSize { w: number; d: number; z?: number; turn?: 0 | 180 }

export const ROOM_KINDS: Record<RoomKind, { label: string; cools: boolean }> = {
  cooler: { label: 'Room cooler', cools: true }, inrow: { label: 'In-row cooler', cools: true }, ups: { label: 'UPS', cools: false }, battery: { label: 'Batteries', cools: false }, genset: { label: 'Generator', cools: false }, ats: { label: 'Transfer switch', cools: false },
};
export interface RoomModel { kind: RoomKind; label: string; /** Metres. */ w: number; d: number; h: number; asset: string; /** Hangs on a wall: height of its underside. */ up?: number }
/** What can stand in a room: products with a datasheet (network/devices/room_equipment.json; roomPlan.test.ts keeps the sizes equal). */
export const ROOM_MODELS: Record<string, RoomModel> = {
  'vertiv-pdx-px011': { kind: 'cooler', label: 'Vertiv Liebert PDX PX011', w: 0.876, d: 0.879, h: 1.97, asset: 'room-cooler' },
  'vertiv-pdx-px029': { kind: 'cooler', label: 'Vertiv Liebert PDX PX029', w: 0.876, d: 0.879, h: 1.97, asset: 'room-cooler' },
  'apc-inrow-rc-acrc301s': { kind: 'inrow', label: 'Schneider InRow RC ACRC301S', w: 0.3, d: 1.095, h: 1.991, asset: 'room-inrow' },
  'delta-modulon-dph-80k': { kind: 'ups', label: 'Delta Modulon DPH 80K', w: 0.6, d: 0.85, h: 1.445, asset: 'chassis-delta-modulon-dph-80k' },
  'huawei-ups5000-e-120k': { kind: 'ups', label: 'Huawei UPS5000-E-120K', w: 0.6, d: 0.85, h: 2, asset: 'chassis-huawei-ups5000-e-120k-fm' },
  'vertiv-hpl-p1': { kind: 'battery', label: 'Vertiv HPL P1 lithium', w: 0.6, d: 1.1, h: 2, asset: 'room-cabinet' },
  'fgwilson-p33-3': { kind: 'genset', label: 'FG Wilson P33-3 generator', w: 0.76, d: 1.57, h: 1.229, asset: 'room-genset-33' },
  'fgwilson-p50-3': { kind: 'genset', label: 'FG Wilson P50-3 generator', w: 0.76, d: 1.68, h: 1.336, asset: 'room-genset-50' },
  'fgwilson-p900-1': { kind: 'genset', label: 'FG Wilson P900-1 generator', w: 1.731, d: 4.28, h: 2.379, asset: 'room-genset-900' },
  'netgeo-ng-ats100': { kind: 'ats', label: 'NetGeo NG-ATS100 transfer switch', w: 0.5, d: 0.2, h: 0.7, asset: 'room-ats', up: 1.1 },
  'netgeo-ng-ats630': { kind: 'ats', label: 'NetGeo NG-ATS630 transfer switch', w: 0.8, d: 0.3, h: 1.2, asset: 'room-ats-630', up: 0.9 },
  'netgeo-ng-bs32': { kind: 'battery', label: 'NetGeo NG-BS32 stand', w: 1, d: 0.7, h: 1.8, asset: 'room-battery' },
};
const FIRST: Record<RoomKind, string> = { cooler: 'vertiv-pdx-px011', inrow: 'apc-inrow-rc-acrc301s', ups: 'delta-modulon-dph-80k', battery: 'vertiv-hpl-p1', genset: 'fgwilson-p33-3', ats: 'netgeo-ng-ats100' };
export const modelId = (i: Pick<RoomItem, 'kind' | 'model'>) => (i.model && ROOM_MODELS[i.model]?.kind === i.kind ? i.model : FIRST[i.kind]);
export const itemModel = (i: Pick<RoomItem, 'kind' | 'model'>): RoomModel => ROOM_MODELS[modelId(i)]!;
/** Ground outside, below the raised floor. */
export const OUTSIDE_Y = -0.45;
/** Height an item stands or hangs at. */
export const baseY = (i: Pick<RoomItem, 'kind' | 'model'>) => (i.kind === 'genset' ? OUTSIDE_Y : itemModel(i).up ?? 0);
const TILE = 0.6;
/** Clear floor in front of the racks: two tiles, enough to slide out a deep server (ANSI/TIA-942: 1.2 m preferred). */
export const FRONT_AISLE_M = 1.2;
/** Clear floor behind the racks to work at the rear (ANSI/TIA-942: at least 0.6 m, 1 m preferred). */
export const REAR_AISLE_M = 0.6;
const REAR_GOOD_M = 1;
/** Rows move by whole floor tiles, so perforated tiles stay in front of the racks. */
export const ROW_STEP_M = TILE;

const tiles = (m: number) => Math.ceil(m / TILE - 1e-6) * TILE;
export const defaultRoom = (row: RowSize): SiteRoom => ({ width_m: +tiles(row.w + 3).toFixed(1), depth_m: +tiles(row.d + 3.6).toFixed(1), height_m: 2.7, walls: true, items: [] });

export const footprint = (i: Pick<RoomItem, 'kind' | 'model' | 'x' | 'z' | 'turn'>) => {
  const s = itemModel(i), w = i.turn % 180 ? s.d : s.w, d = i.turn % 180 ? s.w : s.d;
  return { x0: i.x - w / 2, x1: i.x + w / 2, z0: i.z - d / 2, z1: i.z + d / 2 };
};
type Box = ReturnType<typeof footprint>;
const snap = (m: number) => +(Math.round(m / 0.05) * 0.05).toFixed(2);
/** Where an item lands after being dragged by ``dx``, ``dz`` metres: on the 0.05 m grid. */
export const draggedTo = (item: Pick<RoomItem, 'x' | 'z'>, dx: number, dz: number) => ({ x: snap(item.x + dx), z: snap(item.z + dz) });
const meet = (a: Box, b: Box) => a.x0 < b.x1 - 1e-3 && b.x0 < a.x1 - 1e-3 && a.z0 < b.z1 - 1e-3 && b.z0 < a.z1 - 1e-3;
type Rows = RowSize | readonly RowSize[];
const standing = (rows: Rows) => (Array.isArray(rows) ? rows as readonly RowSize[] : [rows as RowSize]).filter((r) => r.d > 0);
const rowBox = (r: RowSize): Box => ({ x0: -r.w / 2, x1: r.w / 2, z0: (r.z ?? 0) - r.d / 2, z1: (r.z ?? 0) + r.d / 2 });
/** Strip of `m` metres in front of a row, or behind it. */
const aisle = (r: RowSize, m = FRONT_AISLE_M, behind = false): Box => {
  const b = rowBox(r);
  return !!r.turn === behind ? { ...b, z0: b.z1, z1: b.z1 + m } : { ...b, z0: b.z0 - m, z1: b.z0 };
};

/** Rows of a room as saved, or the single one in the middle. */
export const rowsOf = (room: SiteRoom | null): RoomRow[] => (room?.rows?.length ? room.rows : [{ id: 'first', z: 0, turn: 0 }]);
export const rowName = (i: number) => `Row ${String.fromCharCode(65 + i)}`;

/** What is wrong with where row `i` stands, or null. */
export function rowProblem(room: SiteRoom, rows: readonly RowSize[], i: number): string | null {
  const r = rows[i]!, b = rowBox(r), half = room.depth_m / 2 + 1e-3;
  if (!r.d) return null;
  if (b.z0 < -half || b.z1 > half || r.w > room.width_m + 1e-3) return 'sticks out of the room';
  const others = rows.flatMap((o, k) => (k !== i && o.d ? [rowBox(o)] : []));
  if (others.some((o) => meet(b, o))) return 'overlaps another row';
  const front = aisle(r), rear = aisle(r, REAR_AISLE_M, true), tight = (a: Box) => a.z0 < -half || a.z1 > half || others.some((o) => meet(a, o));
  if (tight(front)) return `has less than ${FRONT_AISLE_M} m of floor in front of it`;
  return tight(rear) ? `has less than ${REAR_AISLE_M} m of floor behind it` : null;
}

/** The room with one more row, facing the last one over a cold aisle or back to back with it. The room grows when there is no space. */
export function withRow(room: SiteRoom, sizes: readonly RowSize[], id: string): SiteRoom {
  const rows = rowsOf(room), deep = Math.max(1, ...sizes.map((s) => s.d)), last = rows.reduce((m, r) => (r.z > m.z ? r : m));
  const pitch = tiles(deep + (last.turn ? REAR_GOOD_M : FRONT_AISLE_M)), turn: 0 | 180 = last.turn ? 0 : 180;
  const z = +(last.z + pitch).toFixed(2), need = z + deep / 2 + (turn ? REAR_GOOD_M : FRONT_AISLE_M) - room.depth_m / 2;
  const grow = need > 0 ? Math.ceil(need / (2 * TILE) - 1e-6) * TILE : 0; // both walls move out, and everything back by the same: the new space is all in front
  const shift = (v: number, by: number) => +(v + by).toFixed(2), edge = last.z + deep / 2;
  return { ...room, depth_m: shift(room.depth_m, 2 * grow), items: room.items.map((i) => ({ ...i, z: shift(i.z, i.z > edge && i.kind !== 'genset' ? grow : -grow) })),
    rows: [...rows, { id, z, turn }].map((r) => ({ ...r, z: shift(r.z, -grow) })) };
}

/** The room wide enough to walk round a row of `row_m`; what stands at a side wall, or outside it, moves along with that wall. */
export function wideEnough(room: SiteRoom, row_m: number): SiteRoom {
  const need = tiles(row_m + 2 * FRONT_AISLE_M), grow = (need - room.width_m) / 2;
  if (grow <= 1e-3) return room;
  const wall = room.width_m / 2;
  return { ...room, width_m: +need.toFixed(2), items: room.items.map((i) => {
    const f = footprint(i), side = f.x1 > wall - 0.3 ? 1 : f.x0 < -wall + 0.3 ? -1 : 0;
    return side ? { ...i, x: +(i.x + side * grow).toFixed(2) } : i;
  }) };
}

/** What is wrong with where one item stands, or null. */
export function itemProblem(room: SiteRoom, item: RoomItem, row: Rows): string | null {
  const f = footprint(item), hall: Box = { x0: -room.width_m / 2, x1: room.width_m / 2, z0: -room.depth_m / 2, z1: room.depth_m / 2 };
  if (item.kind === 'genset') { // exhaust, noise and its own cooling air: never in the equipment room
    if (meet(f, { x0: hall.x0 - 1, x1: hall.x1 + 1, z0: hall.z0 - 1, z1: hall.z1 + 1 })) return 'must stand outside, at least 1 m from the wall';
    return room.items.some((o) => o.id !== item.id && meet(f, footprint(o))) ? 'overlaps another unit' : null;
  }
  if (f.x0 < -room.width_m / 2 - 1e-3 || f.x1 > room.width_m / 2 + 1e-3 || f.z0 < -room.depth_m / 2 - 1e-3 || f.z1 > room.depth_m / 2 + 1e-3) return 'sticks out of the room';
  const toWall = { 0: f.z0 - hall.z0, 90: f.x0 - hall.x0, 180: hall.z1 - f.z1, 270: hall.x1 - f.x1 }[item.turn];
  if (itemModel(item).up && toWall > 0.1) return 'must hang on a wall, its back against it';
  if (standing(row).some((r) => meet(f, rowBox(r)))) return 'stands inside a rack';
  const other = room.items.find((o) => o.id !== item.id && meet(f, footprint(o)));
  if (other) return `overlaps ${ROOM_KINDS[other.kind].label.toLowerCase()}`;
  if (standing(row).some((r) => meet(f, aisle(r)))) return `blocks the ${FRONT_AISLE_M} m aisle in front of the racks`;
  return null;
}

/** First free place: in-row coolers beside the racks, everything else against the walls, facing in. */
export function freeSpot(room: SiteRoom, kind: RoomKind, row: Rows): Pick<RoomItem, 'x' | 'z' | 'turn'> | null {
  const s = itemModel({ kind }), tries: Pick<RoomItem, 'x' | 'z' | 'turn'>[] = [];
  if (kind === 'genset') for (let k = 0; k < 8; k++) tries.push({ x: room.width_m / 2 + 1.05 + s.w / 2, z: -room.depth_m / 2 + s.d / 2 + 0.3 + k * (s.d + 0.6), turn: 0 });
  if (kind === 'inrow') for (let k = 0; k < 6; k++) for (const e of [1, -1]) for (const r of standing(row)) tries.push({ x: e * (r.w / 2 + s.w / 2 + 0.01 + k * (s.w + 0.01)), z: (r.z ?? 0) + (r.turn ? -1 : 1) * (r.d / 2 - s.d / 2), turn: r.turn ?? 0 });
  const gap = s.up ? 0 : 0.05;
  const side = (e: 1 | -1) => {
    for (let z = -room.depth_m / 2 + s.w / 2 + 0.05; z <= room.depth_m / 2 - s.w / 2; z += 0.1) tries.push({ x: e * (room.width_m / 2 - s.d / 2 - gap), z, turn: e > 0 ? 270 : 90 });
  };
  side(-1); // the left and back walls first: from the usual corner they hide nothing
  for (let x = -room.width_m / 2 + s.w / 2 + 0.05; x <= room.width_m / 2 - s.w / 2; x += 0.1) tries.push({ x, z: -room.depth_m / 2 + s.d / 2 + gap, turn: 0 });
  side(1);
  const spot = tries.find((t) => !itemProblem(room, { id: '', kind, ...t }, row));
  return spot ? { x: +spot.x.toFixed(2), z: +spot.z.toFixed(2), turn: spot.turn } : null;
}

/* ─── Devices on the ceiling and the walls ───────────────────────────── */
/** Least distance between two devices on the same surface, metres: wider than any access point in the catalogue. */
const MOUNT_GAP = 0.4;
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
const near = (v: number, most: number) => +clamp(Math.round(v / 0.05) * 0.05, -most, most).toFixed(2);
/** The same mount held to its surface: on a wall it slides along that wall only. */
export function onSurface(room: SiteRoom, m: RoomMount): RoomMount {
  const w = room.width_m / 2, d = room.depth_m / 2;
  if (m.on === 'ceiling') return { ...m, x: near(m.x, w - 0.3), z: near(m.z, d - 0.3) };
  const up = +clamp(m.up, 0.3, room.height_m - 0.3).toFixed(2);
  return m.turn % 180 ? { ...m, up, x: +(m.turn === 90 ? -w : w).toFixed(2), z: near(m.z, d - 0.3) } : { ...m, up, z: +(m.turn === 0 ? -d : d).toFixed(2), x: near(m.x, w - 0.3) };
}
const apart = (a: RoomMount, b: RoomMount) => Math.hypot(a.x - b.x, a.z - b.z, a.on === 'wall' && b.on === 'wall' ? a.up - b.up : 0);
export function mountProblem(room: SiteRoom, m: RoomMount): string | null {
  if (m.on === 'wall' && room.items.some((i) => itemModel(i).up && Math.hypot(i.x - m.x, i.z - m.z) < itemModel(i).w / 2 + 0.15)) return 'hangs in front of the transfer switch';
  const other = (room.mounts ?? []).find((o) => o.id !== m.id && o.on === m.on && (m.on === 'ceiling' || o.turn === m.turn) && apart(o, m) < MOUNT_GAP);
  return other ? 'is too close to another device there' : null;
}
/** Where the next device goes: on the ceiling as far as possible from the others and from the walls, so several spread evenly; on a wall the first free place. */
export function freeMount(room: SiteRoom, id: string, on: RoomMount['on']): RoomMount | null {
  const w = room.width_m / 2, d = room.depth_m / 2, mounts = (room.mounts ?? []).filter((m) => m.id !== id), tries: { m: RoomMount; score: number }[] = [];
  if (on === 'ceiling') {
    for (let x = -w + 0.3; x <= w - 0.3 + 1e-6; x += 0.3) for (let z = -d + 0.3; z <= d - 0.3 + 1e-6; z += 0.3) {
      const m = onSurface(room, { id, on, x, z, turn: 0, up: room.height_m });
      // a wall counts as half a neighbour: one device lands in the middle, two at the quarters
      tries.push({ m, score: Math.min(2 * (w - Math.abs(x)), 2 * (d - Math.abs(z)), ...mounts.filter((o) => o.on === on).map((o) => apart(o, m))) - Math.hypot(x, z) * 1e-3 });
    }
  } else for (const turn of [90, 270, 0, 180] as const) for (let k = -(turn % 180 ? d : w) + 0.5; k <= (turn % 180 ? d : w) - 0.5; k += 0.5) {
    tries.push({ m: onSurface(room, { id, on, x: k, z: k, turn, up: 1.5 }), score: -tries.length });
  }
  return tries.filter((t) => !mountProblem(room, t.m)).sort((a, b) => b.score - a.score)[0]?.m ?? null;
}

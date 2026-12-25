/** Room around a rack row, metres. The row stands on x = z = 0 facing +z; an item's x/z is the middle of its footprint. */
export type RoomKind = 'cooler' | 'inrow' | 'ups' | 'battery' | 'genset';
export interface RoomItem { id: string; kind: RoomKind; x: number; z: number; turn: 0 | 90 | 180 | 270;
/** Id in network/devices/room_equipment.json; absent = the default of its kind. */ model?: string | null;
  capacity_w?: number | null; on?: boolean; setpoint_c?: number }
export interface SiteRoom { width_m: number; depth_m: number; height_m: number; walls: boolean; mains?: boolean; /** Minutes into the power cut being played out. */ outage_min?: number; dark?: string[]; items: RoomItem[] }
export interface RowSize { w: number; d: number }

export const ROOM_KINDS: Record<RoomKind, { label: string; cools: boolean }> = {
  cooler: { label: 'Room cooler', cools: true }, inrow: { label: 'In-row cooler', cools: true }, ups: { label: 'UPS', cools: false }, battery: { label: 'Batteries', cools: false }, genset: { label: 'Generator', cools: false },
};
export interface RoomModel { kind: RoomKind; label: string; /** Metres. */ w: number; d: number; h: number; asset: string }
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
  'netgeo-ng-bs32': { kind: 'battery', label: 'NetGeo NG-BS32 stand', w: 1, d: 0.7, h: 1.8, asset: 'room-battery' },
};
const FIRST: Record<RoomKind, string> = { cooler: 'vertiv-pdx-px011', inrow: 'apc-inrow-rc-acrc301s', ups: 'delta-modulon-dph-80k', battery: 'vertiv-hpl-p1', genset: 'fgwilson-p33-3' };
export const modelId = (i: Pick<RoomItem, 'kind' | 'model'>) => (i.model && ROOM_MODELS[i.model]?.kind === i.kind ? i.model : FIRST[i.kind]);
export const itemModel = (i: Pick<RoomItem, 'kind' | 'model'>): RoomModel => ROOM_MODELS[modelId(i)]!;
/** Ground outside, below the raised floor. */
export const OUTSIDE_Y = -0.45;
const TILE = 0.6;
/** Clear floor in front of the racks: two tiles, enough to slide out a deep server. */
export const FRONT_AISLE_M = 1.2;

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
const rowBox = (r: RowSize): Box => ({ x0: -r.w / 2, x1: r.w / 2, z0: -r.d / 2, z1: r.d / 2 });
const aisle = (r: RowSize): Box => ({ x0: -r.w / 2, x1: r.w / 2, z0: r.d / 2, z1: r.d / 2 + FRONT_AISLE_M });

/** What is wrong with where one item stands, or null. */
export function itemProblem(room: SiteRoom, item: RoomItem, row: RowSize): string | null {
  const f = footprint(item), hall: Box = { x0: -room.width_m / 2, x1: room.width_m / 2, z0: -room.depth_m / 2, z1: room.depth_m / 2 };
  if (item.kind === 'genset') { // exhaust, noise and its own cooling air: never in the equipment room
    if (meet(f, { x0: hall.x0 - 1, x1: hall.x1 + 1, z0: hall.z0 - 1, z1: hall.z1 + 1 })) return 'must stand outside, at least 1 m from the wall';
    return room.items.some((o) => o.id !== item.id && meet(f, footprint(o))) ? 'overlaps another unit' : null;
  }
  if (f.x0 < -room.width_m / 2 - 1e-3 || f.x1 > room.width_m / 2 + 1e-3 || f.z0 < -room.depth_m / 2 - 1e-3 || f.z1 > room.depth_m / 2 + 1e-3) return 'sticks out of the room';
  if (meet(f, rowBox(row))) return 'stands inside a rack';
  const other = room.items.find((o) => o.id !== item.id && meet(f, footprint(o)));
  if (other) return `overlaps ${ROOM_KINDS[other.kind].label.toLowerCase()}`;
  if (meet(f, aisle(row))) return `blocks the ${FRONT_AISLE_M} m aisle in front of the racks`;
  return null;
}

/** First free place: in-row coolers beside the racks, everything else against the walls, facing in. */
export function freeSpot(room: SiteRoom, kind: RoomKind, row: RowSize): Pick<RoomItem, 'x' | 'z' | 'turn'> | null {
  const s = itemModel({ kind }), tries: Pick<RoomItem, 'x' | 'z' | 'turn'>[] = [];
  if (kind === 'genset') for (let k = 0; k < 8; k++) tries.push({ x: room.width_m / 2 + 1.05 + s.w / 2, z: -room.depth_m / 2 + s.d / 2 + 0.3 + k * (s.d + 0.6), turn: 0 });
  if (kind === 'inrow') for (let k = 0; k < 6; k++) for (const e of [1, -1]) tries.push({ x: e * (row.w / 2 + s.w / 2 + 0.01 + k * (s.w + 0.01)), z: row.d / 2 - s.d / 2, turn: 0 });
  const side = (e: 1 | -1) => {
    for (let z = -room.depth_m / 2 + s.w / 2 + 0.05; z <= room.depth_m / 2 - s.w / 2; z += 0.1) tries.push({ x: e * (room.width_m / 2 - s.d / 2 - 0.05), z, turn: e > 0 ? 270 : 90 });
  };
  side(-1); // the left and back walls first: from the usual corner they hide nothing
  for (let x = -room.width_m / 2 + s.w / 2 + 0.05; x <= room.width_m / 2 - s.w / 2; x += 0.1) tries.push({ x, z: -room.depth_m / 2 + s.d / 2 + 0.05, turn: 0 });
  side(1);
  const spot = tries.find((t) => !itemProblem(room, { id: '', kind, ...t }, row));
  return spot ? { x: +spot.x.toFixed(2), z: +spot.z.toFixed(2), turn: spot.turn } : null;
}

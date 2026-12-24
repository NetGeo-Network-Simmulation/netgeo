/** Room around a rack row, metres. The row stands on x = z = 0 facing +z; an item's x/z is the middle of its footprint. */
export type RoomKind = 'cooler' | 'inrow' | 'ups' | 'battery';
export interface RoomItem { id: string; kind: RoomKind; x: number; z: number; turn: 0 | 90 | 180 | 270;
  capacity_w?: number | null; on?: boolean; setpoint_c?: number; rated_w?: number | null; energy_wh?: number | null; chemistry?: 'vrla' | 'lfp'; device_type_id?: string | null }
export interface SiteRoom { width_m: number; depth_m: number; height_m: number; walls: boolean; mains?: boolean; items: RoomItem[] }
export interface RowSize { w: number; d: number }

/** Generic cabinets with everyday proportions (width, depth, height), not a vendor's product. */
export const ROOM_KINDS: Record<RoomKind, { label: string; w: number; d: number; h: number; cools: boolean }> = {
  cooler: { label: 'Room cooler', w: 1.2, d: 0.9, h: 1.95, cools: true },
  inrow: { label: 'In-row cooler', w: 0.3, d: 1.07, h: 1.99, cools: true },
  ups: { label: 'UPS cabinet', w: 0.6, d: 0.85, h: 1.9, cools: false },
  battery: { label: 'Battery stand', w: 1.0, d: 0.7, h: 1.8, cools: false },
};
const TILE = 0.6;
/** Clear floor in front of the racks: two tiles, enough to slide out a deep server. */
export const FRONT_AISLE_M = 1.2;

const tiles = (m: number) => Math.ceil(m / TILE - 1e-6) * TILE;
export const defaultRoom = (row: RowSize): SiteRoom => ({ width_m: +tiles(row.w + 3).toFixed(1), depth_m: +tiles(row.d + 3.6).toFixed(1), height_m: 2.7, walls: true, items: [] });

export const footprint = (i: Pick<RoomItem, 'kind' | 'x' | 'z' | 'turn'>) => {
  const s = ROOM_KINDS[i.kind], w = i.turn % 180 ? s.d : s.w, d = i.turn % 180 ? s.w : s.d;
  return { x0: i.x - w / 2, x1: i.x + w / 2, z0: i.z - d / 2, z1: i.z + d / 2 };
};
type Box = ReturnType<typeof footprint>;
const meet = (a: Box, b: Box) => a.x0 < b.x1 - 1e-3 && b.x0 < a.x1 - 1e-3 && a.z0 < b.z1 - 1e-3 && b.z0 < a.z1 - 1e-3;
const rowBox = (r: RowSize): Box => ({ x0: -r.w / 2, x1: r.w / 2, z0: -r.d / 2, z1: r.d / 2 });
const aisle = (r: RowSize): Box => ({ x0: -r.w / 2, x1: r.w / 2, z0: r.d / 2, z1: r.d / 2 + FRONT_AISLE_M });

/** What is wrong with where one item stands, or null. */
export function itemProblem(room: SiteRoom, item: RoomItem, row: RowSize): string | null {
  const f = footprint(item);
  if (f.x0 < -room.width_m / 2 - 1e-3 || f.x1 > room.width_m / 2 + 1e-3 || f.z0 < -room.depth_m / 2 - 1e-3 || f.z1 > room.depth_m / 2 + 1e-3) return 'sticks out of the room';
  if (meet(f, rowBox(row))) return 'stands inside a rack';
  const other = room.items.find((o) => o.id !== item.id && meet(f, footprint(o)));
  if (other) return `overlaps ${ROOM_KINDS[other.kind].label.toLowerCase()}`;
  if (meet(f, aisle(row))) return `blocks the ${FRONT_AISLE_M} m aisle in front of the racks`;
  return null;
}

/** First free place: in-row coolers beside the racks, everything else against the walls, facing in. */
export function freeSpot(room: SiteRoom, kind: RoomKind, row: RowSize): Pick<RoomItem, 'x' | 'z' | 'turn'> | null {
  const s = ROOM_KINDS[kind], tries: Pick<RoomItem, 'x' | 'z' | 'turn'>[] = [];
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

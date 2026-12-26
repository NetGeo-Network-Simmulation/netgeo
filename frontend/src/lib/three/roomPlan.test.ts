import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { ROOM_MODELS, defaultRoom, draggedTo, footprint, freeSpot, itemProblem, type RoomItem, type RoomKind, type SiteRoom } from './roomPlan';

const row = { w: 1.2, d: 1.07 };
const fill = (kinds: RoomKind[]): SiteRoom => kinds.reduce((room, kind, k) => {
  const spot = freeSpot(room, kind, row);
  return spot ? { ...room, items: [...room.items, { id: String(k), kind, ...spot }] } : room;
}, defaultRoom(row));

describe('room plan', () => {
  it('draws every product at the size its datasheet gives', () => {
    const list = JSON.parse(readFileSync(path.resolve(__dirname, '../../../../network/devices/room_equipment.json'), 'utf8')).products as { id: string; kind: string; width_mm: number; depth_mm: number; height_mm: number }[];
    expect(Object.keys(ROOM_MODELS).sort()).toEqual(list.map((p) => p.id).sort());
    for (const p of list) expect(ROOM_MODELS[p.id]).toMatchObject({ kind: p.kind, w: p.width_mm / 1000, d: p.depth_mm / 1000, h: p.height_mm / 1000 });
  });
  it('is a whole number of 600 mm tiles with room to walk round the row', () => {
    const r = defaultRoom(row);
    for (const m of [r.width_m, r.depth_m]) expect(Math.abs(m / 0.6 - Math.round(m / 0.6))).toBeLessThan(1e-6);
    expect(r.depth_m - row.d).toBeGreaterThan(2.4);
  });
  it('places each new item where it is free, never in the aisle, a rack or another item', () => {
    const room = fill(['cooler', 'cooler', 'ups', 'battery', 'inrow', 'inrow']);
    expect(room.items).toHaveLength(6);
    for (const i of room.items) expect(itemProblem(room, i, row)).toBeNull();
    const pod = room.items.find((i) => i.kind === 'inrow')!;
    expect(Math.abs(Math.abs(pod.x) - (0.6 + 0.16))).toBeLessThan(0.02); // right beside the racks
  });
  it('puts a generator outside, clear of the wall', () => {
    const room = fill(['genset', 'genset']);
    for (const g of room.items) { expect(itemProblem(room, g, row)).toBeNull(); expect(footprint(g).x0).toBeGreaterThan(room.width_m / 2 + 0.99); }
    expect(itemProblem(room, { id: 'g', kind: 'genset', x: 1.8, z: 1.5, turn: 0 }, row)).toMatch(/outside/);
  });
  it('hangs a transfer switch on a wall and nowhere else', () => {
    const room = fill(['ats']), a = room.items[0]!;
    expect(itemProblem(room, a, row)).toBeNull();
    expect(footprint(a).x0).toBeCloseTo(-room.width_m / 2);
    expect(itemProblem(room, { ...a, x: a.x + 0.5 }, row)).toMatch(/wall/);
    expect(itemProblem(room, { ...a, turn: 270 }, row)).toMatch(/wall/);
  });
  it('names what is wrong', () => {
    const room = defaultRoom(row), at = (x: number, z: number, turn: RoomItem['turn'] = 0) => itemProblem(room, { id: 'a', kind: 'ups', x, z, turn }, row);
    expect(at(0, 0)).toMatch(/inside a rack/);
    expect(at(0, 1.2)).toMatch(/aisle/);
    expect(at(9, 0)).toMatch(/out of the room/);
    const f = footprint({ kind: 'cooler', x: 0, z: 0, turn: 90 });
    expect(f.z1 - f.z0).toBeCloseTo(0.876);
  });
  it('drags on the 0.05 m grid', () => {
    expect(draggedTo({ x: 1.456, z: -0.5 }, 0, 0.12)).toEqual({ x: 1.45, z: -0.4 });
  });
});

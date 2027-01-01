import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { ROOM_MODELS, defaultRoom, draggedTo, footprint, freeSpot, itemProblem, type RoomItem, type RoomKind, type SiteRoom, freeMount, mountProblem, onSurface, type RoomMount } from './roomPlan';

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

describe('devices on the ceiling and the walls', () => {
  const room = { ...defaultRoom({ w: 0.6, d: 1.07 }), width_m: 6, depth_m: 4.8 };
  it('spreads them over the ceiling: one in the middle, the next ones away from it', () => {
    const mounts: RoomMount[] = [];
    for (const id of ['a', 'b', 'c', 'd']) mounts.push(freeMount({ ...room, mounts }, id, 'ceiling')!);
    expect([mounts[0]!.x, mounts[0]!.z].every((v) => Math.abs(v) < 0.31)).toBe(true);
    for (const [i, m] of mounts.entries()) for (const o of mounts.slice(i + 1)) expect(Math.hypot(m.x - o.x, m.z - o.z)).toBeGreaterThan(1.4);
    expect(mounts.every((m) => mountProblem({ ...room, mounts }, m) === null)).toBe(true);
  });
  it('keeps a device on its wall, whichever way it is dragged', () => {
    const m = onSurface(room, { id: 'a', on: 'wall', x: 9, z: 1.23, turn: 270, up: 9 });
    expect(m).toMatchObject({ x: 3, z: 1.25, up: 2.4 });
    expect(onSurface(room, { ...m, on: 'ceiling', x: -9 }).x).toBe(-2.7);
  });
  it('says when two hang on top of each other', () => {
    const a: RoomMount = { id: 'a', on: 'ceiling', x: 0, z: 0, turn: 0, up: 2.7 }, b = { ...a, id: 'b', x: 0.2 };
    expect(mountProblem({ ...room, mounts: [a, b] }, a)).toContain('too close');
    expect(mountProblem({ ...room, mounts: [a, { ...b, on: 'wall' as const }] }, a)).toBeNull();
  });
});

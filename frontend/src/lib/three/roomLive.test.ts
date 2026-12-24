import { describe, expect, it } from 'vitest';
import { itemPose, roomShapeKey, screenText } from './roomLive';
import { defaultRoom, type RoomItem, type SiteRoom } from './roomPlan';

const item: RoomItem = { id: 'a', kind: 'cooler', x: -1.9, z: 0.5, turn: 90 };
const room: SiteRoom = { ...defaultRoom({ w: 1.2, d: 1.07 }), items: [item] };

describe('live room', () => {
  it('a switch or a setpoint does not rebuild the scene, a move does', () => {
    const key = roomShapeKey(room), change = (p: Partial<RoomItem>) => roomShapeKey({ ...room, items: [{ ...item, ...p }] });
    expect([change({ on: false }), change({ setpoint_c: 25 }), change({ capacity_w: 5000 }), roomShapeKey({ ...room, mains: false })]).toEqual([key, key, key, key]);
    expect(change({ x: 1 })).not.toBe(key);
  });
  it('the displays say what the unit is doing', () => {
    expect(screenText('cooler', { id: 'a', state: 'on', setpoint_c: 22, load_pct: 44.6 })).toEqual({ big: '22.0 °C', small: 'cooling 45 %', tone: 'ok' });
    expect(screenText('ups', { id: 'a', state: 'battery', load_pct: 60, runtime_min: 31 })).toEqual({ big: '60 %', small: 'battery, 31 min', tone: 'warn' });
    expect(screenText('cooler', { id: 'a', state: 'no-power' }).tone).toBe('bad');
    expect(screenText('inrow', { id: 'a', state: 'setup' }).small).toMatch(/capacity/);
  });
  it('the camera stands in front of the unit, whichever way it faces', () => {
    const p = itemPose(item, 1.8);
    expect([p.cx, p.cz]).toEqual([-1.9, 0.5]);
    expect(Math.sin(p.az)).toBeGreaterThan(0.95); // it faces +x, so the camera is on that side
    expect(p.clear).toBeLessThan(1); // the racks across the aisle are cut away
  });
});

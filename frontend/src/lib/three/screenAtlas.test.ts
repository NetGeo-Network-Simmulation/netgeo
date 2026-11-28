import { describe, expect, it } from 'vitest';
import { MAX_LIVE, REDRAW_MS, ScreenAtlas, slotUv } from './screenAtlas';

describe('ScreenAtlas', () => {
  it('slotUv tiles the 2048 atlas without overlap', () => {
    const seen = new Set<string>();
    for (let s = 0; s < 128; s++) { const [u, v, du, dv] = slotUv(s); expect(u + du).toBeLessThanOrEqual(1.0000001); expect(v).toBeGreaterThanOrEqual(0); expect(dv).toBe(1 / 16); seen.add(`${u}/${v}`); }
    expect(seen.size).toBe(128);
  });

  it('gives only the nearest MAX_LIVE devices a slot (1..MAX_LIVE); slots are sticky', () => {
    const a = new ScreenAtlas();
    const devs = Array.from({ length: MAX_LIVE + 10 }, (_, i) => `d${i}`);
    const slots = a.assign(devs);
    expect(slots.size).toBe(MAX_LIVE);
    expect(slots.get('d0')).toBe(1);
    expect(slots.has(`d${MAX_LIVE}`)).toBe(false);
    expect(new Set(slots.values()).size).toBe(MAX_LIVE);
    const again = a.assign(['d5', 'd0', 'new']);
    expect(again.get('d5')).toBe(slots.get('d5')); // kept its tile
    expect(again.get('d0')).toBe(slots.get('d0'));
    expect(again.get('new')).not.toBe(again.get('d5'));
  });

  it('redraws at most once per REDRAW_MS and only changed tiles', () => {
    const a = new ScreenAtlas();
    a.assign(['x', 'y']);
    a.setLines('x', ['hello']); a.setLines('y', ['world']);
    expect(a.update(1000)).toBe(2);
    expect(a.update(1000 + REDRAW_MS - 1)).toBe(0); // throttled
    a.setLines('x', ['hello2']);
    expect(a.update(1000 + REDRAW_MS)).toBe(1); // y unchanged
    expect(a.update(1000 + 2 * REDRAW_MS)).toBe(0);
  });

  it('draws a live panel snapshot immediately after an empty on-demand render', () => {
    const a = new ScreenAtlas();
    a.assign(['ups']);
    expect(a.update(1000)).toBe(0);
    a.setLines('ups', ['UPS-A', 'LOAD 12%', 'INPUT MAINS'], 'lcm');
    expect(a.update(1001)).toBe(1);
  });

  it('a device without a slot (far / over the cap) is never drawn', () => {
    const a = new ScreenAtlas();
    a.assign(['x']);
    a.setLines('ghost', ['nope']);
    expect(a.update(5000)).toBe(0);
  });

  it('draws a static idle LCD (not a blank tile) once per slot while a device has no live lines (RC19 R19-02)', () => {
    const a = new ScreenAtlas();
    const v0 = a.texture.version;
    a.ensureIdle('udm', 1, 'lcd');
    expect(a.texture.version).toBeGreaterThan(v0);
    const v1 = a.texture.version;
    a.ensureIdle('udm', 1, 'lcd');
    expect(a.texture.version).toBe(v1); // same slot: nothing to redraw
    a.setLines('udm', ['live']);
    a.ensureIdle('udm', 1, 'lcd');
    expect(a.texture.version).toBe(v1); // live lines own the tile
  });
});

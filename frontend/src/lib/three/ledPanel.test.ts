import { describe, expect, it } from 'vitest';
import { ACT_HZ, LED_COLOR, LED_W, LedPanel, ifnameResolver, parseLedNode, speedColor, sysLedValue } from './ledPanel';

describe('LED semantics', () => {
  it('lights the port at the same position when the model and the node number their ports from another base', () => {
    const baked = new Map([[1, 'eth1'], [2, 'eth2'], [3, 'eth3']]);
    expect([1, 2, 3].map(ifnameResolver(baked, ['eth0', 'eth1', 'eth2']))).toEqual(['eth0', 'eth1', 'eth2']);
    expect([1, 2, 3].map(ifnameResolver(baked, ['eth3', 'eth1', 'eth2', 'nm1']))).toEqual(['eth1', 'eth2', 'eth3']);
    expect(ifnameResolver(new Map([[1, 'bmc'], [2, 'usb1']]), ['bmc', 'ocp0'])(1)).toBe('bmc');
  });

  it('parses GLB LED node names', () => {
    expect(parseLedNode('led_p012_act', { led_index: 24 })).toEqual({ index: 24, kind: 'act', port: 12 });
    expect(parseLedNode('led_p003_link', { led_index: 5 })).toEqual({ index: 5, kind: 'link', port: 3 });
    expect(parseLedNode('led_sys_uid', { led_index: 0, palette: 'led-blue' })).toEqual({ index: 0, kind: 'sys', sys: 'uid', palette: 'led-blue' });
    expect(parseLedNode('led_p001_link', {})).toBeNull();
    expect(parseLedNode('led_p001_link', { led_index: LED_W })).toBeNull();
    expect(parseLedNode('port_001', { led_index: 1 })).toBeNull();
  });

  it('speed colour: documented vendor defaults with a generic fallback', () => {
    expect(speedColor('Dell', 3)).toBe('amber'); // 1G amber
    expect(speedColor('Dell', 4)).toBe('green'); // 10G green (contract: 4 = 10G)
    expect(speedColor('Ubiquiti', 3)).toBe('white'); // 1G
    expect(speedColor('Ubiquiti', 4)).toBe('blue'); // 10G
    expect(speedColor('MikroTik', 2)).toBe('amber');
    expect(speedColor('SomeUnknownVendor', 3)).toBe('green');
    expect(speedColor('SomeUnknownVendor', 0)).toBe('off');
    expect(speedColor('x', 99)).toBe(speedColor('x', 7)); // clamped
  });

  it('chassis LED values: booleans, colour words, blink, unknown -> off', () => {
    expect(sysLedValue(true, 'led-blue')).toEqual([1, LED_COLOR.blue, 0]);
    expect(sysLedValue('amber')).toEqual([1, LED_COLOR.amber, 0]);
    expect(sysLedValue('red-blink')).toEqual([2, LED_COLOR.red, 16]);
    expect(sysLedValue('fault')[1]).toBe(LED_COLOR.red);
    expect(sysLedValue(false)).toEqual([0, 0, 0]);
    expect(sysLedValue('???')).toEqual([0, 0, 0]);
    expect(sysLedValue(undefined)).toEqual([0, 0, 0]);
    // contract words: green | amber | off | blink
    expect(sysLedValue('green')).toEqual([1, LED_COLOR.green, 0]);
    expect(sysLedValue('off')).toEqual([0, 0, 0]);
    expect(sysLedValue('blink')).toEqual([2, LED_COLOR.green, 16]);
    expect(sysLedValue('blink', 'led-blue')).toEqual([2, LED_COLOR.blue, 16]);
  });

  it('the MODE button makes the port lights show speed, duplex or nothing', () => {
    const p = new LedPanel(1);
    const slots = [{ index: 0, kind: 'link' as const, port: 1 }, { index: 1, kind: 'act' as const, port: 1 }];
    const show = (mode: string, speed: number, full: number) => {
      p.applyNode(0, slots, { power: 'on', ports: { e: [1, 2, speed, full] }, leds: { mode }, screen: null }, 'x', () => 'e');
      return [p.data[0], p.data[4]];
    };
    expect(show('speed', 1, 1)).toEqual([0, 0]);
    expect(show('speed', 2, 1)).toEqual([1, 0]);
    expect(show('speed', 3, 1)).toEqual([2, 0]);
    expect(show('duplex', 3, 1)).toEqual([1, 0]);
    expect(show('duplex', 3, 0)).toEqual([0, 0]);
    expect(show('dark', 3, 1)).toEqual([0, 0]);
  });

  it('activity level maps to a blink rate; a link LED without an act LED blinks itself', () => {
    const p = new LedPanel(1);
    const slots = [{ index: 0, kind: 'link' as const, port: 1 }];
    const st = (act: number) => ({ power: 'on' as const, ports: { e: [1, act, 3, 1] as [number, number, number, number] }, leds: {}, screen: null });
    p.applyNode(0, slots, st(3), 'x', () => 'e');
    expect([...p.data.slice(0, 3)]).toEqual([2, LED_COLOR.green, ACT_HZ[3]! * 8]);
    p.applyNode(0, slots, st(0), 'x', () => 'e');
    expect([...p.data.slice(0, 3)]).toEqual([1, LED_COLOR.green, 0]);
  });

  it('phase is per LED, so blinkers are not in lock-step', () => {
    const p = new LedPanel(2);
    p.set(0, 1, [2, 1, 8]); p.set(1, 1, [2, 1, 8]); p.set(0, 2, [2, 1, 8]);
    const a = (r: number, i: number) => p.data[(r * LED_W + i) * 4 + 3];
    expect(new Set([a(0, 1), a(1, 1), a(0, 2)]).size).toBeGreaterThan(1);
  });
});

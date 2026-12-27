/**
 * Front-panel LEDs without per-LED JS: one RGBA8 data texture (row = device, column = the GLB `led_index`), read by the
 * `leds` mesh's vertex shader through the baked `_ledidx` attribute and an instanced `ledRow` attribute. Blinking is
 * computed in the fragment shader from the single `uTime` uniform; JS only writes texels when panel state changes.
 *
 * texel: R state (0 off, 1 solid, 2 blink), G colour (LED_COLOR), B blink Hz * 8, A phase (0-255 of one cycle).
 */
import * as THREE from 'three';
import type { PanelNodeState } from '@/api/panelState';

export const LED_W = 256;
export const LED_COLOR = { off: 0, green: 1, amber: 2, red: 3, blue: 4, white: 5, cyan: 6 } as const;
type ColorName = keyof typeof LED_COLOR;
/** Hz for activity level 0-3 (0 = off). */
export const ACT_HZ = [0, 1.5, 4, 10] as const;

/** Link LED colour by speed code (see SPEED_LABEL). UNVERIFIED convention defaults per vendor; `generic` is the fallback. */
const SPEED_TABLE: Record<string, ColorName[]> = {
  //            down   10M     100M    1G       10G      25G      40G      100G+
  generic:   ['off', 'amber', 'amber', 'green', 'green', 'green', 'green', 'green'],
  mikrotik:  ['off', 'amber', 'amber', 'green', 'green', 'green', 'green', 'green'], // RouterOS: orange = 10/100, green = 1G
  ubiquiti:  ['off', 'amber', 'amber', 'white', 'blue', 'blue', 'blue', 'blue'],     // UniFi: amber = FE, white = GbE, blue = 10G+
  dell:      ['off', 'amber', 'amber', 'amber', 'green', 'green', 'green', 'green'], // amber = 1G, green = 10G+
  juniper:   ['off', 'amber', 'amber', 'amber', 'green', 'green', 'green', 'green'],
  hpe:       ['off', 'amber', 'amber', 'green', 'green', 'green', 'green', 'green'],
  cisco:     ['off', 'amber', 'amber', 'green', 'green', 'green', 'green', 'green'],
};
export function speedColor(vendor: string, code: number): ColorName {
  const v = vendor.toLowerCase();
  const key = Object.keys(SPEED_TABLE).find((k) => k !== 'generic' && v.includes(k)) ?? 'generic';
  return SPEED_TABLE[key]![Math.max(0, Math.min(7, code | 0))]!;
}

export interface LedSlot { index: number; kind: 'link' | 'act' | 'sys'; port?: number; sys?: string; palette?: string }
const PALETTE_COLOR: Record<string, ColorName> = { 'led-green': 'green', 'led-amber': 'amber', 'led-red': 'red', 'led-blue': 'blue', 'led-white': 'white' };

/** Parse GLB hook node names `led_pNNN_link|act` / `led_sys_<name>`; null for anything else. */
export function parseLedNode(name: string, extras: { led_index?: number; palette?: string }): LedSlot | null {
  const idx = extras.led_index;
  if (typeof idx !== 'number' || idx < 0 || idx >= LED_W) return null;
  const p = /^led_p(\d+)_(link|act)$/.exec(name);
  if (p) return { index: idx, kind: p[2] as 'link' | 'act', port: Number(p[1]) };
  const s = /^led_sys_(.+)$/.exec(name);
  return s ? { index: idx, kind: 'sys', sys: s[1], palette: extras.palette } : null;
}

type Texel = [state: number, color: number, hz8: number];
const OFF: Texel = [0, 0, 0];
const SOLID = (c: ColorName): Texel => [1, LED_COLOR[c], 0];
const BLINK = (c: ColorName, hz: number): Texel => [2, LED_COLOR[c], Math.round(hz * 8)];

/** Contract `power` is 'on' | 'off' | 'booting'; booting still shows the blinking sys LED and the BOOTING screen. */
export const isPowered = (st: Pick<PanelNodeState, 'power'>) => st.power === 'on' || st.power === 'booting';

/** Backend chassis-LED value -> texel. true/'on'/'ok' = the LED's own palette colour (green if none); words pick colour/blink. */
export function sysLedValue(v: unknown, palette?: string): Texel {
  const def = PALETTE_COLOR[palette ?? ''] ?? 'green';
  if (v === true || v === 1 || v === 'on' || v === 'ok') return SOLID(def);
  if (typeof v !== 'string') return OFF;
  const [color, mode] = v.toLowerCase().split('-');
  const c: ColorName | null = color === 'green' ? 'green' : color === 'amber' || color === 'orange' || color === 'warn' ? 'amber'
    : color === 'red' || color === 'fault' || color === 'err' || color === 'error' || color === 'alarm' ? 'red'
      : color === 'blue' || color === 'uid' ? 'blue' : color === 'white' ? 'white' : color === 'blink' ? def : null;
  if (!c) return OFF;
  return mode === 'blink' || color === 'blink' ? BLINK(c, 2) : SOLID(c);
}

const hash = (a: number, b: number) => ((Math.imul(a + 1, 2654435761) ^ Math.imul(b + 7, 40503)) >>> 0) & 255;

/**
 * GLB `port_NNN` -> backend interface. The names baked into the model win, unless they number the ports from another base than the
 * node does (model eth1..48, node eth0..47): both sides then hold names the other lacks, and position decides.
 */
export function ifnameResolver(baked: ReadonlyMap<number, string>, names: readonly string[]): (ordinal: number) => string | undefined {
  const known = new Set(names), inModel = new Set(baked.values());
  const shifted = [...inModel].some((n) => !known.has(n) && !/^(usb|console)/.test(n)) && names.some((n) => !inModel.has(n));
  return (o) => (shifted ? names[o - 1] : baked.get(o) ?? names[o - 1]);
}

export class LedPanel {
  readonly texture: THREE.DataTexture;
  readonly data: Uint8Array;
  readonly uTime = { value: 0 };
  constructor(readonly rows: number) {
    this.data = new Uint8Array(LED_W * Math.max(1, rows) * 4);
    this.texture = new THREE.DataTexture(this.data, LED_W, Math.max(1, rows), THREE.RGBAFormat, THREE.UnsignedByteType);
    this.texture.minFilter = this.texture.magFilter = THREE.NearestFilter;
    this.texture.generateMipmaps = false;
    this.texture.needsUpdate = true;
  }
  set(row: number, index: number, t: Texel) {
    const o = (row * LED_W + index) * 4;
    this.data[o] = t[0]; this.data[o + 1] = t[1]; this.data[o + 2] = t[2]; this.data[o + 3] = hash(row, index);
  }
  /** Re-upload the small RGBA table. A multi-row update range becomes one oversized WebGL sub-image in QtWebEngine. */
  markRows(first: number, last: number) {
    if (first < 0 || last < first || last >= this.rows) return;
    this.texture.clearUpdateRanges();
    this.texture.needsUpdate = true;
  }

  /**
   * Write one device's LEDs from backend state. `ifnameOf(ordinal)` resolves a GLB `port_NNN` to the backend interface key.
   * A port without its own `act` LED (sfp-1led) blinks its link LED instead.
   */
  applyNode(row: number, slots: readonly LedSlot[], st: PanelNodeState, vendor: string, ifnameOf: (ordinal: number) => string | undefined) {
    const on = isPowered(st);
    const hasAct = new Set(slots.filter((s) => s.kind === 'act').map((s) => s.port));
    for (const s of slots) {
      if (!on) { this.set(row, s.index, OFF); continue; }
      if (s.kind === 'sys') {
        const v = st.leds[s.sys!];
        this.set(row, s.index, v === undefined ? (s.sys === 'uid' || /alm|fault|err/.test(s.sys!) ? OFF : SOLID(PALETTE_COLOR[s.palette ?? ''] ?? 'green')) : sysLedValue(v, s.palette));
        continue;
      }
      const ifn = ifnameOf(s.port!);
      const p = ifn ? st.ports[ifn] : undefined;
      if (!p || !p[0]) { this.set(row, s.index, OFF); continue; }
      const [, act, speed, full] = p;
      const col = speedColor(vendor, speed);
      const mode = st.leds.mode; // what the MODE button chose: the lights then say something else than link and activity
      if (mode === 'dark') { this.set(row, s.index, OFF); continue; }
      if (mode === 'speed' || mode === 'duplex') {
        this.set(row, s.index, s.kind === 'act' ? OFF : mode === 'duplex' ? (full ? SOLID('green') : OFF)
          : speed <= 1 ? OFF : speed === 2 ? SOLID('green') : BLINK('green', 2));
        continue;
      }
      if (s.kind === 'act') this.set(row, s.index, act > 0 ? BLINK('green', ACT_HZ[Math.min(3, act)]!) : OFF);
      else this.set(row, s.index, !hasAct.has(s.port) && act > 0 ? BLINK(col, ACT_HZ[Math.min(3, act)]!) : SOLID(col));
    }
  }
}

/**
 * Clone `base` and add LED emission: per-vertex `_ledidx` + per-instance `ledRow` pick a texel; colour/blink from uTime.
 * Off LEDs keep the baked dim swatch, so a device with no panel state looks exactly like before.
 */
export function ledMaterial(base: THREE.Material, panel: LedPanel): THREE.Material {
  const m = base.clone();
  m.name = base.name + '-led';
  m.onBeforeCompile = (sh) => {
    sh.uniforms.uTime = panel.uTime;
    sh.uniforms.uLed = { value: panel.texture };
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', '#include <common>\nattribute float _ledidx;\nattribute float ledRow;\nuniform sampler2D uLed;\nvarying vec4 vLed;')
      .replace('#include <begin_vertex>', '#include <begin_vertex>\nvLed = texelFetch(uLed, ivec2(int(_ledidx + 0.5), int(ledRow + 0.5)), 0);');
    sh.fragmentShader = sh.fragmentShader
      .replace('#include <common>', '#include <common>\nuniform float uTime;\nvarying vec4 vLed;')
      .replace('#include <emissivemap_fragment>', `#include <emissivemap_fragment>
{
  float st = floor(vLed.r * 255.0 + 0.5);
  float ci = floor(vLed.g * 255.0 + 0.5);
  float hz = vLed.b * 255.0 / 8.0;
  float lit = st > 1.5 ? step(0.5, fract(uTime * hz + vLed.a)) : (st > 0.5 ? 1.0 : 0.0);
  vec3 c = ci < 1.5 ? vec3(0.15, 1.0, 0.25) : ci < 2.5 ? vec3(1.0, 0.6, 0.05) : ci < 3.5 ? vec3(1.0, 0.1, 0.08)
         : ci < 4.5 ? vec3(0.2, 0.5, 1.0) : ci < 5.5 ? vec3(1.0, 1.0, 1.0) : vec3(0.1, 0.9, 0.9);
  totalEmissiveRadiance += c * lit * 2.2;
  diffuseColor.rgb = mix(diffuseColor.rgb, c, lit);
}`);
  };
  m.customProgramCacheKey = () => 'ng-led';
  return m;
}

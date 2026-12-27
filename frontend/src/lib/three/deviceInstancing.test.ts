import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { DeviceInstancer, LARGE_SCENE, NEAR_MAX, instancedDev } from './deviceInstancing';
import { LED_COLOR, LED_W } from './ledPanel';
import type { PanelNodeState } from '@/api/panelState';

/** A tiny SKU with every hook kind: shell + `leds` mesh, 2 LEDs for port 1, a sys LED, a power button and a screen. */
function fakeSku(): THREE.Group {
  const g = new THREE.Group();
  const shell = new THREE.Mesh(new THREE.BoxGeometry(0.44, 0.04, 0.4), new THREE.MeshStandardMaterial());
  shell.name = 'shell';
  const quad = new THREE.PlaneGeometry(0.002, 0.001);
  quad.setAttribute('_ledidx', new THREE.BufferAttribute(new Float32Array(4).fill(1), 1));
  const leds = new THREE.Mesh(quad, new THREE.MeshStandardMaterial());
  leds.name = 'leds';
  const node = (name: string, extras: Record<string, unknown>, x = 0) => {
    const o = new THREE.Object3D();
    o.name = name; o.userData = extras; o.position.set(x, 0, 0.2);
    return o;
  };
  g.add(shell, leds,
    node('led_p001_link', { led_index: 1, port: 'port_001' }, -0.1),
    node('led_p001_act', { led_index: 2, port: 'port_001' }, -0.09),
    node('led_sys_pwr', { led_index: 0, palette: 'led-green' }, 0.1),
    node('port_001', { ordinal: 1, ifname: 'eth0' }, -0.1),
    node('btn_power', { action: 'power' }, 0.18),
    node('scr_main', { kind: 'lcd', px: [128, 64] }, 0.05));
  return g;
}

function plant(n: number, source = fakeSku()) {
  const root = new THREE.Group();
  const inst = new DeviceInstancer();
  for (let i = 0; i < n; i++) {
    const node = new THREE.Group();
    node.position.set((i % 50) * 0.7, Math.floor(i / 50) * 0.05, 0);
    root.add(node);
    inst.addGlb({
      dev: `d${i}`, skuKey: 'fake', source, node, dims: new THREE.Vector3(0.44, 0.04, 0.4), vendor: 'Dell',
      impKey: 'fake', impMat: () => new THREE.MeshBasicMaterial(), modules: [],
    });
  }
  root.updateMatrixWorld(true);
  inst.flush(root, (x) => x);
  return { root, inst };
}
const by = (root: THREE.Object3D, prefix: string) => {
  const out: THREE.InstancedMesh[] = [];
  root.traverse((o) => { if (o.name.startsWith(prefix)) out.push(o as THREE.InstancedMesh); });
  return out;
};
const texel = (inst: DeviceInstancer, row: number, i: number) => Array.from(inst.led!.data.slice((row * LED_W + i) * 4, (row * LED_W + i) * 4 + 4));

describe('DeviceInstancer', () => {
  it('draws 1 device as near: chassis, LED mesh, button hit box and a screen tile', () => {
    const { root, inst } = plant(1);
    expect(inst.levelOf('d0')).toBe('near');
    expect(by(root, 'chassis-instanced:')[0]!.count).toBe(1);
    expect(by(root, 'led-instanced:')[0]!.count).toBe(1);
    const btn = by(root, 'button-hit-instanced')[0]!;
    expect(btn.count).toBe(2); // a display without keys turns its page at a tap on the glass
    expect(btn.userData.btnMap).toEqual([{ dev: 'd0', action: 'power' }, { dev: 'd0', action: 'down' }]);
    expect(by(root, 'screen-instanced')[0]!.count).toBe(1);
  });

  it('small plant: zooming out keeps the same chassis meshes and materials, never the impostor (RC4 F13)', () => {
    const { root, inst } = plant(3);
    const mats = by(root, 'chassis-instanced:').map((m) => m.material);
    inst.applyView({ far: true });
    expect(inst.levelOf('d0')).toBe('near');
    expect(by(root, 'chassis-instanced:')[0]!.count).toBe(3);
    expect(by(root, 'chassis-instanced:').map((m) => m.material)).toEqual(mats);
    expect(by(root, 'chassis-lod-far-instanced:')[0]!.count).toBe(0);
    inst.applyView({ far: false });
    expect(by(root, 'chassis-instanced:').map((m) => m.material)).toEqual(mats);
  });

  it('large plant far: impostor only - no chassis, LEDs, buttons or screens', () => {
    const { root, inst } = plant(LARGE_SCENE + 1);
    inst.applyView({ far: true });
    expect(inst.levelOf('d0')).toBe('far');
    expect(by(root, 'chassis-instanced:')[0]!.count).toBe(0);
    expect(by(root, 'chassis-lod-far-instanced:')[0]!.count).toBe(LARGE_SCENE + 1);
    expect(by(root, 'led-instanced:')[0]!.count).toBe(0);
    expect(by(root, 'button-hit-instanced')[0]!.count).toBe(0);
    expect(by(root, 'screen-instanced')[0]!.count).toBe(0);
  });

  it('picking resolves instanceId -> device id through a real raycast', () => {
    const { root } = plant(3);
    const ray = new THREE.Raycaster(new THREE.Vector3(0.7, 0, 5), new THREE.Vector3(0, 0, -1)); // straight at d1
    const hit = ray.intersectObject(root, true).find((h) => instancedDev(h));
    expect(instancedDev(hit!)).toBe('d1');
  });

  it('panel state becomes texels: link colour by vendor speed, activity blink rate, sys LED, power-off clears', () => {
    const { inst } = plant(2);
    const on: PanelNodeState = { power: 'on', ports: { eth0: [1, 2, 4, 1] }, leds: {}, screen: { lines: ['x'] } };
    inst.applyStates({ d1: on });
    expect(texel(inst, 1, 1).slice(0, 3)).toEqual([1, LED_COLOR.green, 0]); // Dell: 10G (code 4) = green, solid
    expect(texel(inst, 1, 2).slice(0, 3)).toEqual([2, LED_COLOR.green, 32]); // act level 2 = 4 Hz => 4*8
    expect(texel(inst, 1, 0).slice(0, 2)).toEqual([1, LED_COLOR.green]); // pwr sys LED defaults on
    expect(texel(inst, 0, 1)[0]).toBe(0); // d0 untouched
    inst.applyStates({ d1: { ...on, ports: { eth0: [1, 0, 3, 1] } } });
    expect(texel(inst, 1, 1).slice(0, 2)).toEqual([1, LED_COLOR.amber]); // Dell 1G = amber
    expect(texel(inst, 1, 2)[0]).toBe(0);
    inst.applyStates({ d1: { ...on, power: 'off' } });
    expect([0, 1, 2].map((i) => texel(inst, 1, i)[0])).toEqual([0, 0, 0]);
  });

  it('large plant: nearest NEAR_MAX are near, the rest in view are mid, outside the view are culled', () => {
    const { inst } = plant(LARGE_SCENE + 100);
    inst.applyView({ far: false, cx: 0, cy: 0, halfW: 5, halfH: 100 });
    const levels = inst.entries.map((e) => e.level);
    expect(levels.filter((l) => l === 'near')).toHaveLength(NEAR_MAX);
    expect(levels.filter((l) => l === 'mid').length).toBeGreaterThan(0);
    expect(levels.filter((l) => l === 'cull').length).toBeGreaterThan(0);
    for (const e of inst.entries) if (e.level === 'near') expect(Math.abs(e.x)).toBeLessThanOrEqual(5);
    expect(inst.entries.filter((e) => e.level === 'near').every((e) => e.dist <= inst.entries.filter((x) => x.level === 'mid').reduce((m, x) => Math.min(m, x.dist), Infinity))).toBe(true);
  });

  it('only the nearest devices own a live screen slot', () => {
    const { root, inst } = plant(LARGE_SCENE + 50);
    inst.applyView({ far: false, cx: 0, cy: 0, halfW: 1e6, halfH: 1e6 });
    const screens = by(root, 'screen-instanced')[0]!;
    expect(screens.count).toBeLessThanOrEqual(NEAR_MAX);
    expect(inst.atlas).toBeDefined();
  });

  it('refresh() follows a moved device', () => {
    const { root, inst } = plant(1);
    root.children[0]!.position.x = 3;
    root.updateMatrixWorld(true);
    inst.refresh();
    const m = new THREE.Matrix4();
    by(root, 'chassis-instanced:')[0]!.getMatrixAt(0, m);
    expect(m.elements[12]).toBeCloseTo(3, 5);
  });
});

import { beforeAll, describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { applyLod, buildScene, disposeScene, type DeviceDef } from './rack3d';
import { loadPerfAssets } from './perfFixture';
import { LED_COLOR, LED_W } from './ledPanel';

beforeAll(loadPerfAssets, 120_000);

// Real committed GLB with hooks: Dell R760 (btn_power, 6 ports, 14 LEDs).
const r760: DeviceDef = {
  id: 'r760', u: 1, h: 2, kind: 'server', brand: 'Dell', model: 'PowerEdge R760', accent: 0x2f7fb8, ports: 6,
  chassisAsset: 'chassis-dell-r760', portGroups: [{ type: 'rj45', count: 2 }, { type: 'sfp28', count: 2 }, { type: 'qsfp28', count: 2 }],
};

describe('hooked Blender GLB in a real scene', () => {
  it('near: instanced LEDs, button hit box with its action, ports still pickable', () => {
    const built = buildScene({ racks: [{ key: 'r', enclosure: 'apc', devices: [r760] }], links: [] });
    try {
      const led = built.root.getObjectByName('led-instanced:chassis-dell-r760|true') as THREE.InstancedMesh;
      expect(led.count).toBe(1);
      expect(led.geometry.getAttribute('ledRow')).toBeDefined();
      expect(led.geometry.getAttribute('_ledidx')).toBeDefined();
      const btn = built.root.getObjectByName('button-hit-instanced') as THREE.InstancedMesh;
      expect(btn.userData.btnMap).toEqual([{ dev: 'r760', action: 'power' }]);
      expect((built.root.getObjectByName('port-hit-instanced') as THREE.InstancedMesh).count).toBe(6);
      // hit boxes are never rendered
      expect((btn.material as THREE.Material).visible).toBe(false);
    } finally { disposeScene(built); }
  });

  it('a real raycast at the power button reports the button, not the chassis', () => {
    const built = buildScene({ racks: [{ key: 'r', enclosure: 'apc', devices: [r760] }], links: [] });
    try {
      const m = new THREE.Matrix4();
      const btn = built.root.getObjectByName('button-hit-instanced') as THREE.InstancedMesh;
      btn.getMatrixAt(0, m);
      const p = new THREE.Vector3().setFromMatrixPosition(m);
      const hits = new THREE.Raycaster(new THREE.Vector3(p.x, p.y, p.z + 0.03), new THREE.Vector3(0, 0, -1)).intersectObject(built.root, true);
      expect(hits[0]!.object.name).toBe('button-hit-instanced');
    } finally { disposeScene(built); }
  });

  it('a small plant at the far span keeps the same chassis, LEDs and buttons (RC4 F13); backend state lights the LED texture', () => {
    const built = buildScene({ racks: [{ key: 'r', enclosure: 'apc', devices: [r760] }], links: [] });
    try {
      const inst = built.registry.instancer;
      inst.applyStates({ r760: { power: 'on', ports: { eno1: [1, 1, 3, 1] }, leds: { uid: 'blink' }, screen: null } });
      // GLB port_001 ifname = eno1, LED indices from the GLB: link 1, act 2, sys_uid 0
      const t = (i: number) => Array.from(inst.led!.data.slice(i * 4, i * 4 + 4)).slice(0, 2);
      expect(t(1)).toEqual([1, LED_COLOR.amber]); // Dell 1G
      expect(t(2)).toEqual([2, LED_COLOR.green]); // activity blink
      expect(t(0)).toEqual([2, LED_COLOR.blue]); // uid 'blink', palette led-blue
      expect(inst.led!.data.length).toBe(LED_W * 4);
      applyLod(built.registry, 1.6);
      expect((built.root.getObjectByName('button-hit-instanced') as THREE.InstancedMesh).count).toBeGreaterThan(0);
      expect((built.root.getObjectByName('led-instanced:chassis-dell-r760|true') as THREE.InstancedMesh).count).toBe(1);
      let impostors = 0;
      built.root.traverse((o) => { if (o.name.startsWith('chassis-lod-far-instanced:')) impostors += (o as THREE.InstancedMesh).count; });
      expect(impostors).toBe(0);
      expect((built.root.getObjectByName('port-hit-instanced') as THREE.InstancedMesh).count).toBe(6); // cable mode still works at rack zoom
    } finally { disposeScene(built); }
  });
});

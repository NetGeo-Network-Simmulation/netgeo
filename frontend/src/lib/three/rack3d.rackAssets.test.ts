/**
 * RACK-1: Blender-authored enclosure GLBs. Envelope vs vendor (V) dimensions, named nodes, budget, and the invariant that
 * swapping the procedural shell for the GLB does not move a single device (same EIA rail planes).
 */
import { describe, expect, it } from 'vitest';
import { readFile } from 'node:fs/promises';
import * as THREE from 'three';
import { glbFile } from './testGlbPath';
import { RACK_SPECS, applyDoors, buildScene, disposeScene, doorPivotOf, toggleDoor, U, type DeviceDef } from './rack3d';
import { getRackAsset, loadRackAssets, RACK_ASSET_URLS } from './rackAssets';

async function nodeFetch(url: string): Promise<ArrayBuffer> {
  const buf = await readFile(glbFile(url));
  return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
}

const dev = (id: string, u: number, h: number, kind: DeviceDef['kind'], ports = 0): DeviceDef =>
  ({ id, u, h, kind, brand: 'Test', model: 'TST-1', accent: 0x847e75, chassis: 0x1c1c1a, ports });

const scene = () => ({
  racks: [{ key: 'A', enclosure: 'apc', devices: [dev('sw', 2, 1, 'switch', 24), dev('srv', 20, 2, 'server', 4)] }],
  links: [],
});

// Vendor outer envelopes (mm): APC AR3100 1991x600x1070; Rittal TS IT 5508.110 H1 1998.5 / 597 / T1 1024 (ledger research/rack-real-models-2026-10-31.md)
const V = {
  apc: [600, 1991, 1070], rittal: [597, 1998.5, 1024], 'apc-wide': [750, 1991, 1070], vertiv: [600, 2000, 1100], 'vertiv-wide': [800, 2000, 1200],
  cpi: [600, 2017, 1000], eaton: [600, 2000, 1000], hpe: [600, 2015, 1075], dell: [600, 2010, 1200],
} as const;

describe('rack GLB shells', () => {
  it('device placement is identical with and without the GLB shell', async () => {
    const procedural = buildScene(scene());
    expect(procedural.root.getObjectByName('rack-shell-apc')).toBeUndefined();
    const before = Object.fromEntries(Object.entries(procedural.registry.devices).map(([k, v]) => [k, v.group.getWorldPosition(new THREE.Vector3()).toArray()]));
    disposeScene(procedural);

    await loadRackAssets(Object.keys(RACK_ASSET_URLS), nodeFetch);
    const built = buildScene(scene());
    expect(built.root.getObjectByName('rack-shell-apc')).toBeDefined();
    expect(built.root.getObjectByName('rack-frame-merged')).toBeUndefined();
    const after = Object.fromEntries(Object.entries(built.registry.devices).map(([k, v]) => [k, v.group.getWorldPosition(new THREE.Vector3()).toArray()]));
    expect(after).toEqual(before);
    disposeScene(built);
  });

  for (const key of Object.keys(V) as (keyof typeof V)[]) {
    describe(key, () => {
      it('body envelope matches the vendor dimensions within 1 mm', async () => {
        await loadRackAssets([key], nodeFetch);
        const root = getRackAsset(key)!;
        root.updateMatrixWorld(true);
        const box = new THREE.Box3();
        root.traverse((o) => {
          if (o instanceof THREE.Mesh && !/^(casters|feet)__/.test(o.name)) box.expandByObject(o);
        });
        const size = box.getSize(new THREE.Vector3()).multiplyScalar(1000).toArray();
        const [w, h, d] = V[key];
        expect(Math.abs(size[0]! - w)).toBeLessThanOrEqual(1);
        expect(Math.abs(size[1]! - h)).toBeLessThanOrEqual(1);
        expect(Math.abs(size[2]! - d)).toBeLessThanOrEqual(1);
        expect(Math.abs(box.min.y)).toBeLessThanOrEqual(0.001);
        expect([RACK_SPECS[key]!.outer ?? RACK_SPECS[key]!.w, RACK_SPECS[key]!.h, RACK_SPECS[key]!.d]).toEqual([w, h, d]);
      });

      it('exposes the named interaction nodes, rails on the runtime EIA planes', async () => {
        await loadRackAssets([key], nodeFetch);
        const root = getRackAsset(key)!;
        const s = RACK_SPECS[key]!;
        for (const n of ['door_front', 'door_rear_l', 'door_rear_r', 'pdu_mount_l', 'pdu_mount_r']) expect(root.getObjectByName(n), n).toBeDefined();
        expect(root.children.some((c) => c.name.startsWith('roof_entry_'))).toBe(true);
        for (const [n, z] of [['rail_fl', s.d / 2 - 93.2], ['rail_fr', s.d / 2 - 93.2], ['rail_rl', -s.d / 2 + 160], ['rail_rr', -s.d / 2 + 160]] as const) {
          const r = root.getObjectByName(n)!;
          expect(Math.abs(r.position.z * 1000 - z), n).toBeLessThan(0.01);
          expect(Math.abs(Math.abs(r.position.x) - 0.23255)).toBeLessThan(1e-6);
          expect(Math.abs(r.position.y - 0.055)).toBeLessThan(1e-6);
          expect(r.userData.ru_count).toBe(42);
          const c = r.userData.ru_centers_mm as number[];
          expect(c).toHaveLength(42);
          expect(Math.abs(c[1]! - c[0]! - U * 1000)).toBeLessThan(0.01);
        }
      });

      it('stays inside the triangle / material / draw-call budget', async () => {
        await loadRackAssets([key], nodeFetch);
        let tris = 0, draws = 0;
        const mats = new Set<THREE.Material>();
        getRackAsset(key)!.traverse((o) => {
          if (!(o instanceof THREE.Mesh)) return;
          draws++;
          mats.add(o.material as THREE.Material);
          tris += (o.geometry.index?.count ?? o.geometry.attributes.position!.count) / 3;
        });
        expect(tris).toBeLessThanOrEqual(15000);
        expect(mats.size).toBeLessThanOrEqual(4);
        expect(draws).toBeLessThanOrEqual(20);
      });
    });
  }

  it('perforated doors use alpha-to-coverage, so they read the same open mesh at every zoom (RC4 F13)', async () => {
    await loadRackAssets(Object.keys(RACK_ASSET_URLS), nodeFetch);
    for (const key of Object.keys(V)) {
      const doors: THREE.MeshStandardMaterial[] = [];
      getRackAsset(key)!.traverse((o) => {
        const m = (o as THREE.Mesh).material as THREE.MeshStandardMaterial | undefined;
        if (m?.name.endsWith('-door')) doors.push(m);
      });
      expect(doors.length, key).toBeGreaterThan(0);
      for (const m of doors) expect([m.alphaToCoverage, m.alphaTest, m.transparent]).toEqual([true, 0, false]);
    }
  });

  it('APC has usable brush openings at both rear roof corners', async () => {
    await loadRackAssets(['apc'], nodeFetch);
    const entries = getRackAsset('apc')!.children.filter((o) => o.name.startsWith('roof_entry_'));
    expect(entries.length).toBeGreaterThanOrEqual(2);
    const right = entries.find((o) => o.name === 'roof_entry_0')!;
    const left = entries.find((o) => o.name === 'roof_entry_1')!;
    expect(right.position.x).toBeGreaterThan(0);
    expect(left.position.x).toBeLessThan(0);
    expect(Math.abs(right.position.x + left.position.x)).toBeLessThan(1e-6);
    for (const entry of [right, left]) {
      expect(entry.position.z).toBeLessThan(0);
      expect(Number(entry.userData.w_mm)).toBeGreaterThanOrEqual(240);
      expect(Number(entry.userData.d_mm)).toBeGreaterThanOrEqual(130);
    }
  });

  it('doors register as pivots, open outward, and toggle on click', async () => {
    await loadRackAssets(['apc'], nodeFetch);
    const built = buildScene(scene());
    expect(built.registry.doors.map((d) => d.name).sort()).toEqual(['door_front', 'door_rear_l', 'door_rear_r']);
    applyDoors(built.registry, false);
    built.root.updateMatrixWorld(true);
    const front = built.registry.doors.find((d) => d.name === 'door_front')!;
    const leaf = front.children[0]!;
    // open: the leaf swung to the front (+z) side; rear leaves to the rear (-z) side
    expect(new THREE.Box3().setFromObject(leaf).getCenter(new THREE.Vector3()).z).toBeGreaterThan(0.535);
    for (const r of built.registry.doors.filter((d) => d.name !== 'door_front')) {
      expect(new THREE.Box3().setFromObject(r.children[0]!).getCenter(new THREE.Vector3()).z).toBeLessThan(-0.535);
    }
    applyDoors(built.registry, true);
    expect(front.rotation.y).toBe(0);
    expect(doorPivotOf(leaf)).toBe(front);
    toggleDoor(front);
    expect(front.rotation.y).not.toBe(0);
    toggleDoor(front);
    expect(front.rotation.y).toBe(0);
    disposeScene(built);
  });

  it.each([['apc', 12], ['apc', 24], ['apc', 48], ['rittal', 24], ['apc-open4', 20]] as const)('a %s rack of %i units is the same model cut to length', async (key, ru) => {
    await loadRackAssets([key], nodeFetch);
    const own = getRackAsset(key)!, cut = getRackAsset(key, ru)!, grow = (ru - RACK_SPECS[key]!.u) * U;
    const boxOf = (g: THREE.Object3D, name?: RegExp) => { const b = new THREE.Box3(); g.updateMatrixWorld(true); g.traverse((o) => { if (o instanceof THREE.Mesh && !/^(casters|feet)__/.test(o.name) && (!name || name.test(o.name))) b.expandByObject(o); }); return b; };
    const a = boxOf(own), b = boxOf(cut);
    expect(Math.abs(b.max.y - a.max.y - grow)).toBeLessThan(0.0015); // the boxes of the packed model are a millimetre loose
    for (const axis of ['x', 'z'] as const) { expect(Math.abs(b.max[axis] - a.max[axis])).toBeLessThan(0.0015); expect(Math.abs(b.min[axis] - a.min[axis])).toBeLessThan(0.0015); }
    expect(cut.getObjectByName('rail_fl')!.userData.ru_centers_mm).toHaveLength(ru);
    // the numbers on the rail stay with their units: the texture runs on at the same pace
    const pace = (g: THREE.Object3D) => { let top = 0, v = 1; g.traverse((o) => { if (!(o instanceof THREE.Mesh) || !/__rail$/.test(o.name)) return; const uv = o.geometry.getAttribute('uv'); for (let i = 0; i < uv.count; i++) if (Math.abs(uv.getY(i) - 0.5) > 1e-3) v = Math.min(v, uv.getY(i)); /* 0.5: plain sides */ top = new THREE.Box3().setFromObject(o).max.y; }); return (1 - v) / (top - 0.055); };
    expect(pace(cut)).toBeCloseTo(pace(own), 2);
    if (key !== 'apc-open4') { // every door fits its own frame
      const door = boxOf(cut, /^door_front__/), was = boxOf(own, /^door_front__/);
      expect(Math.abs(door.min.y - was.min.y)).toBeLessThan(0.0015);
      expect(Math.abs(door.max.y - was.max.y - grow)).toBeLessThan(0.0015);
    }
  });

  it('wide cabinets stand as far apart as they are wide', async () => {
    const built = buildScene({ racks: [{ key: 'A', enclosure: 'apc-wide', devices: [] }, { key: 'B', enclosure: 'vertiv-wide', devices: [] }], links: [] });
    expect(built.registry.racks.B!.x - built.registry.racks.A!.x).toBeCloseTo(0.375 + 0.1 + 0.4, 5);
    disposeScene(built);
  });
});

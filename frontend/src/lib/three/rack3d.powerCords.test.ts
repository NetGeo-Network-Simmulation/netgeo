import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { pduOutlets } from './rackHardware';
import { placementVerdict } from './plantAdapter';
import { MEDIA, PDU_INSET, buildScene, disposeScene, type BuildOptions, type DeviceDef } from './rack3d';

function dev(id: string, u: number, h: number, kind: DeviceDef['kind']): DeviceDef {
  return { id, u, h, kind, brand: 'Test', model: 'TST-1', accent: 0x847e75, chassis: 0x1c1c1a, ports: 0 };
}
const fixture = (): BuildOptions => ({
  racks: [{ key: 'A', enclosure: 'apc', devices: [
    dev('srv1', 1, 2, 'server'), dev('srv2', 4, 1, 'server'), dev('sw1', 6, 1, 'switch'), dev('sw2', 8, 1, 'switch'),
  ] }],
  links: [],
});
// srv1/srv2 = 2 PSU each, sw1/sw2 = 1 PSU each
const EXPECTED = { srv1: 2, srv2: 2, sw1: 1, sw2: 1 } as Record<string, number>;

function radiusAt(c: THREE.Curve<THREE.Vector3>, t: number, dt = 0.004): number {
  const A = c.getPointAt(Math.max(0, t - dt)), B = c.getPointAt(t), C = c.getPointAt(Math.min(1, t + dt));
  const area = new THREE.Vector3().subVectors(B, A).cross(new THREE.Vector3().subVectors(C, A)).length() / 2;
  return area < 1e-9 ? Infinity : (A.distanceTo(B) * B.distanceTo(C) * C.distanceTo(A)) / (4 * area);
}

describe('rack power cords', () => {
  it('builds one cord per PSU inlet, coloured by feed', () => {
    const built = buildScene(fixture());
    try {
      const cords = built.registry.cables.filter((c) => c.mediaKey.startsWith('pwr'));
      for (const [id, n] of Object.entries(EXPECTED)) expect(cords.filter((c) => c.meta.devs[0] === id), id).toHaveLength(n);
      for (const id of ['srv1', 'srv2']) {
        expect(cords.filter((c) => c.meta.devs[0] === id).map((c) => c.mediaKey).sort()).toEqual(['pwrA', 'pwrB']);
      }
      expect(MEDIA.pwrA!.jacket).toBe(MEDIA.pwrB!.jacket); // one black three-core cord either way...
      expect(MEDIA.pwrA!.boot).not.toBe(MEDIA.pwrB!.boot); // ...told apart by its feed sleeve
      for (const c of cords) expect((c.mesh.material as THREE.MeshStandardMaterial).color.getHex()).toBe(MEDIA[c.mediaKey]!.jacket);
    } finally { disposeScene(built); }
  });

  it('never bends tighter than minBendM = 0.038 m', () => {
    const built = buildScene(fixture());
    try {
      for (const c of built.registry.cables.filter((x) => x.mediaKey.startsWith('pwr'))) {
        expect(c.minBendM).toBe(0.038);
        for (let i = 1; i < 120; i++) {
          const t = i / 120;
          if (t < 0.03 || t > 0.97) continue;
          expect(radiusAt(c.curve, t), `${c.meta.name} @${t.toFixed(2)}`).toBeGreaterThanOrEqual(0.038);
        }
      }
    } finally { disposeScene(built); }
  });

  it('keeps cords out of every chassis and leaves the inlet straight', () => {
    const built = buildScene(fixture());
    built.root.updateMatrixWorld(true);
    try {
      const boxes = Object.values(built.registry.devices).map((d) => {
        const chassis = d.group.getObjectByName('chassis')!;
        return new THREE.Box3().setFromObject(chassis).expandByScalar(-0.001);
      });
      for (const c of built.registry.cables.filter((x) => x.mediaKey.startsWith('pwr'))) {
        for (let i = 1; i <= 200; i++) {
          const p = c.curve.getPointAt(i / 200);
          if (i / 200 > 0.02) expect(boxes.some((b) => b.containsPoint(p)), `${c.meta.name} @${i}`).toBe(false);
        }
        const a = c.curve.getPointAt(0), b = c.curve.getPointAt(0.02);
        expect(b.clone().sub(a).normalize().z).toBeLessThan(-0.99); // pig-tail leaves along -z
      }
    } finally { disposeScene(built); }
  });

  it('merges cords per rack and feed and instances the plugs', () => {
    const built = buildScene(fixture());
    try {
      const meshes = new Set(built.registry.cables.filter((c) => c.mediaKey.startsWith('pwr')).map((c) => c.mesh));
      expect(meshes.size).toBe(2);
      const equipmentPlugs = built.root.getObjectByName('power-plugs-c13') as THREE.InstancedMesh;
      const pduPlugs = built.root.getObjectByName('power-plugs-c14') as THREE.InstancedMesh;
      expect(equipmentPlugs.count).toBe(6);
      expect(pduPlugs.count).toBe(6);
    } finally { disposeScene(built); }
  });

  it('routes feed A to the +x rear PDU, feed B to the -x one', () => {
    const built = buildScene(fixture());
    try {
      const rackX = built.registry.racks.A!.x;
      for (const c of built.registry.cables.filter((x) => x.mediaKey.startsWith('pwr'))) {
        const end = c.curve.getPointAt(1).x - rackX;
        expect(Math.sign(end), c.meta.name).toBe(c.mediaKey === 'pwrA' ? 1 : -1);
      }
      const pdu = built.root.getObjectByName('pdu-vertical') as THREE.Mesh;
      expect((pdu.userData.partBoxes as THREE.Box3[]).map((b) => Math.sign(b.getCenter(new THREE.Vector3()).x)).sort()).toEqual([-1, 1]);
    } finally { disposeScene(built); }
  });

  it('plugs every cord into an outlet of its own', () => {
    const f = fixture();
    f.racks[0]!.devices.push(...[20, 21, 22, 23, 24, 25, 40, 41, 42].map((u) => dev('d' + u, u, 1, 'switch')));
    const built = buildScene(f);
    try {
      const rack = built.registry.racks.A!, bottom = rack.h * 0.11;
      const ends = built.registry.cables.filter((x) => x.mediaKey.startsWith('pwr')).map((c) => c.curve.getPointAt(1));
      const ys = pduOutlets(rack.h * 0.78).map((o) => bottom + o.y);
      for (const e of ends) {
        expect(Math.min(...ys.map((y) => Math.abs(y - e.y)))).toBeLessThan(1e-6);
        expect(Math.abs(e.x - rack.x)).toBeCloseTo(rack.w / 2 - PDU_INSET, 6);
      }
      expect(new Set(ends.map((e) => `${Math.sign(e.x)}:${e.y.toFixed(4)}`)).size).toBe(ends.length);
    } finally { disposeScene(built); }
  });

  it('PDU body is light enough to read on the dark rack interior and carries A/B caps (RC18 F-03)', () => {
    const built = buildScene(fixture());
    try {
      const pdu = built.root.getObjectByName('pdu-vertical') as THREE.Mesh;
      const { r, g, b } = (pdu.material as THREE.MeshStandardMaterial).color;
      expect(0.2126 * r + 0.7152 * g + 0.0722 * b).toBeGreaterThan(0.15);
      expect(built.root.getObjectByName('pdu-feed-cap-a')).toBeTruthy();
      expect(built.root.getObjectByName('pdu-feed-cap-b')).toBeTruthy();
    } finally { disposeScene(built); }
  });

  it('a C20-inlet device gets a C19 cord: fatter, 5xOD bend, own plug instances, wider inlet', () => {
    const f = fixture();
    f.racks[0]!.devices.push({ ...dev('big', 12, 2, 'server'), powerInlet: 'c20' });
    const built = buildScene(f);
    try {
      const cords = built.registry.cables.filter((c) => c.meta.devs[0] === 'big');
      expect(cords).toHaveLength(2);
      for (const c of cords) { expect(c.radiusM).toBe(0.005); expect(c.minBendM).toBe(0.05); }
      expect((built.root.getObjectByName('power-plugs-c19') as THREE.InstancedMesh).count).toBe(2);
      expect((built.root.getObjectByName('power-plugs-c20') as THREE.InstancedMesh).count).toBe(2);
      expect(built.root.getObjectByName('power-plugs-c13')).toBeTruthy();
      expect(built.root.getObjectByName('power-plugs-c14')).toBeTruthy();
      expect(built.registry.devices.big!.group.getObjectByName('iec-c20-inlet-psu1')).toBeTruthy();
      expect(cords.every((c) => c.meta.power?.connector === 'c19' && c.meta.power.sourceConnector === 'c20')).toBe(true);
    } finally { disposeScene(built); }
  });

  it('uses the installed inlet count instead of chassis height', () => {
    const f = fixture();
    f.racks[0]!.devices.push({ ...dev('one', 14, 2, 'server'), powerInlets: [{
      slotId: 'psu1', domain: 'ac', inletType: 'iec-c14', side: 'A', inferred: false,
    }] });
    const built = buildScene(f);
    try {
      expect(built.registry.cables.filter((c) => c.meta.devs[0] === 'one')).toHaveLength(1);
      expect(built.registry.cables.find((c) => c.meta.devs[0] === 'one')!.meta.power?.psuSlot).toBe('psu1');
    } finally { disposeScene(built); }
  });

  it('draws a paired DC route with ring lugs and no IEC hardware or AC PDU', () => {
    const f = fixture();
    f.racks[0] = {
      ...f.racks[0]!,
      powerDomain: 'dc',
      devices: [{
        ...dev('dc-sw', 2, 1, 'switch'),
        powerInlets: [
          { slotId: 'psu1', domain: 'dc', inletType: 'dc-ring-lug', side: 'A', circuitId: 'DC-1', inferred: false },
          { slotId: 'psu2', domain: 'dc', inletType: 'dc-ring-lug', side: 'B', circuitId: 'DC-2', inferred: false },
        ],
      }],
    };
    const built = buildScene(f);
    built.root.updateMatrixWorld(true);
    try {
      const cords = built.registry.cables.filter((c) => c.meta.devs[0] === 'dc-sw');
      expect(cords).toHaveLength(4);
      expect(cords.map((c) => c.meta.power?.polarity).sort()).toEqual(['+RTN', '+RTN', '-48V', '-48V']);
      expect(new Set(cords.map((c) => c.mediaKey))).toEqual(new Set(['pwrDC', 'pwrDCrtn']));
      // a ring on each stud of the device, and one two-pole plug per pair in the distribution unit
      const ends = built.registry.terminals.map((e) => e.family).sort();
      expect(ends).toEqual(['lug-ring-small', 'lug-ring-small', 'lug-ring-small', 'lug-ring-small', 'plug-epc', 'plug-epc']);
      // IEC 60445:2021, 6.2.4: white for the negative line conductor, red for the positive one
      expect([MEDIA.pwrDC!.jacket >> 16 > 200 && (MEDIA.pwrDC!.jacket & 255) > 200, MEDIA.pwrDCrtn!.jacket >> 16 > 150 && (MEDIA.pwrDCrtn!.jacket & 255) < 60]).toEqual([true, true]);
      expect(built.root.getObjectByName('pdu-vertical')).toBeUndefined();
      // a real 1U distribution unit on the rear rails above everything else, not a panel floating behind the devices
      const unit = built.root.getObjectByName('dc-distribution-unit')!, rack = built.registry.racks.A!;
      expect(unit.position.y).toBeGreaterThan(rack.h * 0.89);
      expect(unit.position.z).toBeCloseTo(-rack.d / 2 + 0.165, 5);
      for (const name of ['power-plugs-c13', 'power-plugs-c14', 'power-plugs-c19', 'power-plugs-c20']) {
        expect(built.root.getObjectByName(name)).toBeUndefined();
      }
      const boxes = Object.values(built.registry.devices).map((d) => {
        const chassis = d.group.getObjectByName('chassis')!;
        return new THREE.Box3().setFromObject(chassis).expandByScalar(-0.001);
      });
      for (const c of cords) {
        for (let i = 1; i <= 200; i++) {
          expect(boxes.some((box) => box.containsPoint(c.curve.getPointAt(i / 200))), `${c.meta.name} @${i}`).toBe(false);
        }
      }
    } finally { disposeScene(built); }
  });

  it('shows rectifier hardware in a DC rack', () => {
    const built = buildScene({
      racks: [{
        key: 'dc', enclosure: 'apc', powerDomain: 'dc',
        devices: [dev('plant', 1, 2, 'rectifier')],
      }],
      links: [],
    });
    try {
      expect(built.registry.devices.plant!.group.getObjectByName('rectifier-modules-merged-plant')).toBeTruthy();
      expect(built.registry.devices.plant!.group.getObjectByName('dc-rectifier-busbar')).toBeTruthy();
      expect(built.registry.racks.dc!.group.getObjectByName('dc-distribution-unit')).toBeTruthy();
    } finally { disposeScene(built); }
  });
});

describe('mains plugs by country', () => {
  it.each(['cee7', 'bs1363', 'nema5', 'as3112'] as const)('%s: every cord ends at its own outlet, outside the PDU, within its bend radius', (standard) => {
    const f = fixture();
    f.racks[0]!.outletStandard = standard;
    const built = buildScene(f);
    try {
      const rack = built.registry.racks.A!, face = -rack.d / 2 + 0.075;
      const cords = built.registry.cables.filter((c) => c.mediaKey.startsWith('pwr'));
      expect(cords).toHaveLength(6);
      const ends = cords.map((c) => c.curve.getPointAt(1));
      expect(new Set(ends.map((e) => e.toArray().map((v) => v.toFixed(3)).join())).size).toBe(6);
      for (const [i, c] of cords.entries()) {
        expect(c.meta.power!.sourceConnector).toBe(standard);
        expect(ends[i]!.z).toBeLessThanOrEqual(face + 1e-6);
        expect(Math.sign(ends[i]!.x - rack.x)).toBe(c.mediaKey === 'pwrA' ? 1 : -1);
        const floor = standard === 'cee7' || standard === 'bs1363' ? 0.03 : 0.022;
        for (let k = 5; k < 116; k++) expect(radiusAt(c.curve, k / 120), `${c.meta.name} @${k}`).toBeGreaterThan(floor);
      }
    } finally { disposeScene(built); }
  });
});

it('a shallow unit\'s cord never hangs into the deeper unit below it', () => {
  const f = fixture();
  f.racks[0]!.outletStandard = 'cee7';
  f.racks[0]!.devices = [{ ...dev('deep', 20, 2, 'server'), powerInlets: [] }, { ...dev('shallow', 22, 1, 'switch'), bodyDepthM: 0.2 }, { ...dev('mid', 23, 1, 'switch'), bodyDepthM: 0.3 }];
  const built = buildScene(f);
  try {
    const box = new THREE.Box3().setFromObject(built.registry.devices.deep!.group.getObjectByName('chassis')!);
    for (const c of built.registry.cables) expect(c.curve.getSpacedPoints(120).some((p) => box.containsPoint(p)), c.meta.name).toBe(false);
  } finally { disposeScene(built); }
});

describe('-48 V plant in the rack', () => {
  const unit = (id: string, u: number, h: number, chassisAsset: DeviceDef['chassisAsset'], kind: DeviceDef['kind'] = 'switch'): DeviceDef => ({ ...dev(id, u, h, kind), chassisAsset, powerInlets: [] });
  const load = (id: string, u: number): DeviceDef => ({ ...dev(id, u, 1, 'switch'), powerInlets: ['A', 'B'].map((side, i) => ({ slotId: `psu${i + 1}`, domain: 'dc' as const, inletType: 'dc-ring-lug' as const, side: side as 'A' | 'B' })) });
  const wired = (devices: DeviceDef[]) => {
    const built = buildScene({ racks: [{ key: 'dc', enclosure: 'apc', powerDomain: 'dc', devices }], links: [] });
    const links = built.registry.cables.map((c) => ({ media: c.mediaKey, devs: c.meta.devs.join('>'), polarity: c.meta.power!.polarity }));
    const panel = !!built.root.getObjectByName('dc-distribution-unit');
    disposeScene(built);
    return { links, panel };
  };
  it('feeds loads from the distribution unit, the unit from the rectifier, and chains the batteries', () => {
    const { links, panel } = wired([
      unit('rect', 36, 2, 'chassis-delta-dps-2900b-48-3', 'rectifier'), unit('dcdu', 34, 1, 'chassis-huawei-dcdu-12b'), load('sw', 32),
      unit('bat1', 26, 2, 'chassis-pylontech-us2000c'), unit('bat2', 24, 2, 'chassis-pylontech-us2000c'),
    ]);
    expect(panel).toBe(false); // the plant's own breakers replace the unit on the rear rails
    const of = (media: string) => links.filter((l) => l.media === media).map((l) => l.devs).sort();
    expect(of('pwrDC')).toEqual(['rect>dcdu', 'sw>dcdu', 'sw>dcdu']);
    expect(of('pwrDCrtn')).toEqual(of('pwrDC')); // always as a pair
    expect(of('pwrBatP')).toEqual(['bat1>bat2', 'rect>bat1']);
    expect(of('pwrBatN')).toEqual(of('pwrBatP'));
    expect(of('pwrPE')).toEqual(['bat1', 'bat2']);
  });
  it('without a distribution unit the loads go straight to the rectifier; without either, to the unit on the rear rails', () => {
    expect(wired([unit('rect', 36, 2, 'chassis-delta-dps-2900b-48-3', 'rectifier'), load('sw', 32)]).links.map((l) => l.devs)).toEqual(['rect', 'sw>rect', 'sw>rect', 'sw>rect', 'sw>rect']); // 'rect' alone: its own mains
    const bare = wired([load('sw', 32)]);
    expect(bare.panel).toBe(true);
    expect(bare.links.map((l) => l.devs)).toEqual(['sw', 'sw', 'sw', 'sw']);
  });
});

it('makes off -48 V cables on a NetSure 7100 the way its manual says: ferrules in the breakers, ring lugs on the 200 A bridge and the positive bar', () => {
  const plain = (id: string, u: number, h: number, chassisAsset: DeviceDef['chassisAsset']): DeviceDef => ({ ...dev(id, u, h, 'switch'), chassisAsset, powerInlets: [] });
  const load: DeviceDef = { ...dev('sw', 32, 1, 'switch'), powerInlets: [{ slotId: 'psu1', domain: 'dc', inletType: 'dc-ring-lug', side: 'A', inferred: true }] };
  const ends = (more: DeviceDef[]) => {
    const built = buildScene({ racks: [{ key: 'dc', enclosure: 'apc', powerDomain: 'dc', devices: [plain('rect', 20, 5, 'chassis-vertiv-netsure-7100-17k5'), load, ...more] }], links: [] });
    const rect = built.registry.devices.rect!, at = built.registry.terminals.filter((t) => Math.abs(t.at.y - rect.group.position.y) < 0.11).map((t) => ({ family: t.family, up: Math.round((t.at.y - rect.group.position.y) * 1000), depth: Math.round((rect.faceZ - t.at.z) * 1000) }));
    disposeScene(built);
    return at;
  };
  expect(ends([])).toEqual([{ family: 'ferrule', up: 74, depth: 52 }, { family: 'ferrule', up: 74, depth: 100 }]);
  expect(ends([plain('dcdu', 18, 1, 'chassis-huawei-dcdu-12b')])).toEqual([{ family: 'lug-ring', up: 77, depth: 52 }, { family: 'lug-ring', up: 74, depth: 138 }]);
});

describe('heavy units', () => {
  const bat: DeviceDef = { ...dev('bat', 30, 2, 'switch'), weightKg: 22.5, powerInlets: [] };
  it('stand on support rails between the front and rear posts; light ones do not', () => {
    const built = buildScene({ racks: [{ key: 'A', enclosure: 'apc', devices: [bat, { ...dev('sw', 20, 1, 'switch'), weightKg: 6 }] }], links: [] });
    try {
      const rails = built.registry.devices.bat!.group.getObjectByName('support-rails')!;
      expect(new THREE.Box3().setFromObject(rails).getSize(new THREE.Vector3()).z).toBeGreaterThan(0.7);
      expect(built.registry.devices.sw!.group.getObjectByName('support-rails')).toBeUndefined();
    } finally { disposeScene(built); }
  });
  it('placing one high in the rack is allowed but says where it belongs', () => {
    const bays = [{ key: 'A', enclosure: 'apc', devices: [bat] }];
    expect(placementVerdict(bays, 'A', 34, 2, 42, 'bat')).toMatchObject({ valid: true, reason: 'Free, but 22.5 kg is safer low in the rack (U1-14)' });
    expect(placementVerdict(bays, 'A', 3, 2, 42, 'bat').reason).toBe('Free');
  });
});

describe('spare length of a power cord', () => {
  it('is wound up beside its outlet and tied, instead of hanging in a long loop', () => {
    const built = buildScene({ ...fixture(), racks: [{ ...fixture().racks[0]!, outletStandard: 'bs1363' }] });
    const cords = built.registry.cables.filter((c) => c.mediaKey.startsWith('pwr') && (c.excessLengthM ?? 0) > 0.3);
    expect(cords.length).toBeGreaterThan(0);
    for (const c of cords) {
      const ends = [c.curve.getPointAt(0), c.curve.getPointAt(1)];
      expect(c.length - ends[0]!.distanceTo(ends[1]!)).toBeLessThan(0.45);
    }
    expect((built.root.getObjectByName('cable-straps-instanced') as THREE.InstancedMesh).count).toBeGreaterThanOrEqual(cords.length - 1); // one may find no free place beside its outlet
    disposeScene(built);
  });

  it('a rectifier in a room gets its mains from below the floor only', () => {
    const shelf = { ...dev('dc', 10, 3, 'server'), chassisAsset: 'chassis-delta-dps-2900b-48-3' } as DeviceDef;
    const scene = (room: BuildOptions['room']) => {
      const built = buildScene({ racks: [{ key: 'A', enclosure: 'apc', powerDomain: 'dc', devices: [shelf] }], links: [], floor: true, room });
      const n = built.registry.cables.filter((c) => c.meta.name === 'mains-dc').length, below = !!built.hall.getObjectByName('floor-power-cables');
      disposeScene(built);
      return [n, below];
    };
    expect(scene(null)).toEqual([1, false]);
    expect(scene({ width_m: 6, depth_m: 6, height_m: 2.7, walls: true, items: [] })).toEqual([0, true]);
  });
});

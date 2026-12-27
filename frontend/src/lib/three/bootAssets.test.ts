/**
 * NG-PH3D 3a — proves the headless Blender pipeline is reproducible and
 * dimensionally correct: reads the committed .glb bytes straight off disk
 * (no network, no Blender needed to run this) and checks the parsed
 * bounding box against the verified numbers in
 * docs/design/24-DEVICE-PHYSICAL-SPEC.md §2.a/§2.c.
 */
import { describe, expect, it, vi } from 'vitest';
import { expectLogo, glbFile, HAS_LOGOS } from './testGlbPath';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';
import { chassisFamilyForDeviceSlug, invalidatePackAssetRegistry, loadAssetFamilies, loadBootAssets, loadBrandAssets, getBootGeometry, getVisualChassis, type ChassisFamily } from './bootAssets';
import { devicePacksApi } from '@/api/client';

/** Vertices of `mesh` within 1 mm of its own front (`max`) or rear (`min`) z extreme. */
function verticesWithin(mesh: THREE.Mesh, side: 'max' | 'min'): number {
  const z = mesh.geometry.getAttribute('position');
  let ext = side === 'max' ? -Infinity : Infinity;
  for (let i = 0; i < z.count; i++) ext = side === 'max' ? Math.max(ext, z.getZ(i)) : Math.min(ext, z.getZ(i));
  let n = 0;
  for (let i = 0; i < z.count; i++) if (Math.abs(z.getZ(i) - ext) < 0.001) n++;
  return n;
}

async function nodeFetch(url: string): Promise<ArrayBuffer> {
  const file = glbFile(url);
  const buf = await readFile(file);
  return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
}

describe('bootAssets (NG-PH3D 3a pipeline reproducibility)', () => {
  it('loads only explicitly requested scene families', async () => {
    const requested: string[] = [];
    await loadAssetFamilies(['rj45', 'cage-sfp'], async (url) => {
      requested.push(url);
      return nodeFetch(url);
    });
    expect(requested.sort()).toEqual(['/3d/boot-rj45.glb', '/3d/cage-sfp.glb']);
  });

  it('loads the connector GLBs and their bounding boxes match the verified spec numbers', async () => {
    await loadBootAssets(nodeFetch);

    const rj45 = getBootGeometry('rj45')!;
    expect(rj45).toBeDefined();
    rj45.computeBoundingBox();
    const rBox = rj45.boundingBox!;
    const rSize = new THREE.Vector3();
    rBox.getSize(rSize);
    // clear plug body at its 11.68 mm mating width; the jacket-coloured hood behind it is a part of its own
    expect(rSize.x).toBeCloseTo(0.01168, 4);
    expect(rSize.y).toBeCloseTo(0.02, 3);
    const hood = getBootGeometry('rj45-hood')!;
    hood.computeBoundingBox();
    expect(-hood.boundingBox!.min.y).toBeCloseTo(0.0232, 3);
    expect(hood.boundingBox!.max.x - hood.boundingBox!.min.x).toBeLessThan(0.0138); // Molex overmould body
    expect(rj45.getAttribute('color')).toBeDefined(); // own colours: clear body, gold contacts
    expect(rBox.max.y).toBeCloseTo(0, 3); // tip at the local origin

    const lc = getBootGeometry('lc')!;
    expect(lc).toBeDefined();
    lc.computeBoundingBox();
    const lBox = lc.boundingBox!;
    const lSize = new THREE.Vector3();
    lBox.getSize(lSize);
    // SENKO duplex: 12 mm wide, at most 11 mm high; 54 mm overall = this rigid part + the boots swept along the cable
    expect(lSize.x).toBeCloseTo(0.012, 3);
    expect(lSize.y).toBeCloseTo(0.0305, 3);
    expect(lSize.z).toBeGreaterThan(0.009);
    expect(lSize.z).toBeLessThan(0.0115);
    expect(lBox.max.y).toBeCloseTo(0, 3);

    const sfpLc = getBootGeometry('sfp-lc')!;
    sfpLc.computeBoundingBox();
    const sfpLcSize = sfpLc.boundingBox!.getSize(new THREE.Vector3());
    expect(sfpLcSize.x).toBeCloseTo(0.01355, 3);
    // SFP optical: 47.5mm behind the positive stop + 9mm front and its bail; the LC plug is an instance of its own
    expect(sfpLcSize.y).toBeCloseTo(0.0584, 3);

    const sfpDac = getBootGeometry('sfp-dac')!;
    sfpDac.computeBoundingBox();
    const sfpDacSize = sfpDac.boundingBox!.getSize(new THREE.Vector3());
    expect(sfpDacSize.x).toBeCloseTo(0.01355, 3);
    expect(sfpDacSize.y).toBeCloseTo(0.0575, 4);
    expect(sfpDac.boundingBox!.min.y).toBeCloseTo(-0.010, 4);
    expect(sfpDac.boundingBox!.max.y).toBeCloseTo(0.0475, 4);

    const copperSfp = getBootGeometry('sfp-rj45')!;
    copperSfp.computeBoundingBox();
    const copperSize = copperSfp.boundingBox!.getSize(new THREE.Vector3());
    expect(copperSize.x).toBeCloseTo(0.0148, 4);
    expect(copperSize.y).toBeCloseTo(0.0702, 4);

    const qsfpDac = getBootGeometry('qsfp-dac')!;
    qsfpDac.computeBoundingBox();
    const qsfpSize = qsfpDac.boundingBox!.getSize(new THREE.Vector3());
    expect(qsfpSize.x).toBeCloseTo(0.0184, 3);
    expect(qsfpSize.y).toBeCloseTo(0.0724, 3);
    expect(qsfpSize.z).toBeCloseTo(0.0135, 3);

    for (const family of ['qsfp-lc', 'qsfp-mpo'] as const) {
      const geometry = getBootGeometry(family)!;
      geometry.computeBoundingBox();
      const size = geometry.boundingBox!.getSize(new THREE.Vector3());
      expect(size.x).toBeCloseTo(0.0184, 3);
      expect(size.y).toBeCloseTo(family === 'qsfp-mpo' ? 0.0924 : 0.0724, 3); // the MPO plug is modelled seated, 20 mm of it in front
      expect(size.z).toBeCloseTo(0.0135, 3);
    }
  });

  // 3a.2 also builds the SFP and QSFP cage shells (dimension-verified,
  // SFF-8432/SFF-8663) — wired into the live scene as of 3b (see
  // rack3d.cageInstancing.test.ts for the instancing behaviour). This test
  // only proves the raw pipeline output's own dimensions.
  it('cage shells parse and match their verified footprint', async () => {
    const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
    const sfpBuf = await nodeFetch('/3d/cage-sfp.glb');
    const sfpGltf = await loader.parseAsync(sfpBuf, '');
    const sfpBox = new THREE.Box3().setFromObject(sfpGltf.scene);
    const sfpSize = new THREE.Vector3();
    sfpBox.getSize(sfpSize);
    // Blender authors length along local Z; the exporter's Y-up conversion
    // (same as the boot assets above) rotates that into glTF/three.js Y, and
    // Blender's Y (cross-section) lands on glTF Z.
    expect(sfpSize.x).toBeCloseTo(0.015, 2); // 14.00mm opening + 2x0.5mm wall
    expect(sfpSize.y).toBeCloseTo(0.0475, 2); // Dim T, cage depth
    expect(sfpSize.z).toBeCloseTo(0.00995, 2); // 8.95mm opening + 2x0.5mm wall

    const qsfpBuf = await nodeFetch('/3d/cage-qsfp.glb');
    const qsfpGltf = await loader.parseAsync(qsfpBuf, '');
    const qsfpBox = new THREE.Box3().setFromObject(qsfpGltf.scene);
    const qsfpSize = new THREE.Vector3();
    qsfpBox.getSize(qsfpSize);
    expect(qsfpSize.x).toBeCloseTo(0.02315, 2); // 22.15mm footprint width + wall
    expect(qsfpSize.y).toBeCloseTo(0.037, 2); // Datum L/K-to-PCB
    expect(qsfpSize.z).toBeCloseTo(0.01602, 2); // 15.02mm component-free height + wall
  });

  it('loads the verified CRS317 case envelope and maps only its real SKU', async () => {
    await loadBrandAssets(['chassis-mikrotik-crs317'], nodeFetch);
    const family = chassisFamilyForDeviceSlug('mikrotik-crs317-1g-16splus-rm');
    expect(family).toBe('chassis-mikrotik-crs317');
    expect(chassisFamilyForDeviceSlug('generic-switch')).toBeUndefined();

    const geometry = getBootGeometry(family!)!;
    geometry.computeBoundingBox();
    const size = new THREE.Vector3();
    geometry.boundingBox!.getSize(size);
    // Official MikroTik product page + hardware manual: 443 x 224 x 44 mm.
    expect(size.x).toBeCloseTo(0.443, 3);
    expect(size.y).toBeCloseTo(0.044, 3);
    expect(size.z).toBeCloseTo(0.224, 3);
  });

  it('loads and maps the verified CCR2004 chassis used by the QA plant', async () => {
    await loadBrandAssets(['chassis-mikrotik-ccr2004'], nodeFetch);
    const family = chassisFamilyForDeviceSlug('mikrotik-ccr2004-1g-12s-2xs');
    expect(family).toBe('chassis-mikrotik-ccr2004');
    const scene = getVisualChassis(family!)!;
    const size = new THREE.Box3().setFromObject(scene).getSize(new THREE.Vector3());
    // Official product page + brochure: 443 mm body in a 482.6 mm rack-ear envelope.
    expect(size.x).toBeCloseTo(0.4826, 3);
    expect(size.y).toBeCloseTo(0.044, 3);
    expect(size.z).toBeCloseTo(0.224, 3);
    expect(scene.getObjectByName('ccr2004-detail')).toBeDefined();
    expectLogo(scene, expect);
  });

  it('loads the verified CRS328 case envelope with its deeper 300 mm body', async () => {
    await loadBrandAssets(['chassis-mikrotik-crs328'], nodeFetch);
    const family = chassisFamilyForDeviceSlug('mikrotik-crs328-24p-4splus-rm');
    expect(family).toBe('chassis-mikrotik-crs328');
    const geometry = getBootGeometry(family!)!;
    geometry.computeBoundingBox();
    const size = new THREE.Vector3();
    geometry.boundingBox!.getSize(size);
    expect(size.x).toBeCloseTo(0.443, 3);
    expect(size.y).toBeCloseTo(0.044, 3);
    expect(size.z).toBeCloseTo(0.300, 3);
  });

  it('loads the C9300-48P bare chassis with data-driven PSU and fan anchors', async () => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/switches/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets(['chassis-cisco-c9300-48p-nm8x'], nodeFetch);
    list.mockRestore();
    expect(chassisFamilyForDeviceSlug('cisco-c9300-48p')).toBe('chassis-cisco-c9300-48p-nm8x');
    expect(chassisFamilyForDeviceSlug('cisco-c9300-48p-access')).toBe('chassis-cisco-c9300-48p-nm8x');
    const scene = getVisualChassis('chassis-cisco-c9300-48p-nm8x')!;
    const body = scene.getObjectByName('c9300-48p-chassis')!;
    const bodyBox = new THREE.Box3().setFromObject(body);
    const bodySize = bodyBox.getSize(new THREE.Vector3());
    expect(bodySize.x).toBeCloseTo(0.445, 3);
    expect(bodySize.y).toBeCloseTo(0.044, 3);
    expect(bodySize.z).toBeCloseTo(0.405, 3);
    let panels: THREE.Object3D | undefined;
    scene.traverse((obj) => {
      const material = (obj as THREE.Mesh).material;
      const materials = Array.isArray(material) ? material : [material];
      if (materials.some((entry) => entry?.name === 'c9300-face')) panels = obj;
    });
    const panelBox = new THREE.Box3().setFromObject(panels!);
    expect(panelBox.min.z).toBeCloseTo(bodyBox.min.z - 0.002, 4);
    expect(panelBox.max.z).toBeCloseTo(bodyBox.max.z + 0.002, 4);
    const chassisSize = bodyBox.clone().union(panelBox).getSize(new THREE.Vector3());
    expect(chassisSize.z).toBeCloseTo(0.409, 4);
    const fullBox = new THREE.Box3().setFromObject(scene);
    const fullSize = fullBox.getSize(new THREE.Vector3());
    expect(fullSize.x).toBeCloseTo(0.4826, 3);
    expect(fullSize.z).toBeCloseTo(0.409, 3);
    for (const anchor of ['psu_bay_1', 'psu_bay_2', 'fan_bay_1', 'fan_bay_2', 'fan_bay_3']) {
      expect(scene.getObjectByName(anchor), anchor).toBeDefined();
    }
    expect(scene.getObjectByName('rear-psu-1-pwr-c1-715wac-p')).toBeUndefined();
    expectLogo(scene, expect);
  });

  it('loads the MA5800-X2 verified body and IEC-ear envelope without buried blades', async () => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/olt/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets(['chassis-huawei-ma5800-x2'], nodeFetch);
    list.mockRestore();
    expect(chassisFamilyForDeviceSlug('huawei-ma5800-x2')).toBe('chassis-huawei-ma5800-x2');
    const scene = getVisualChassis('chassis-huawei-ma5800-x2')!;
    const box = new THREE.Box3().setFromObject(scene);
    const size = box.getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(0.4826, 3);
    expect(size.y).toBeCloseTo(0.0881, 4);
    expect(size.z).toBeCloseTo(0.2687, 4);
    // Fidelity GLBs merge every small part (card blades, handles, screws) into
    // one palette-textured `-detail` mesh: it must stand on the front plane,
    // not sit buried inside the shell.
    const detail = scene.getObjectByName('huawei-ma5800-x2-detail') as THREE.Mesh;
    expect(detail).toBeDefined();
    // 4 service blades, a front-plane quad each.
    expect(verticesWithin(detail, 'max')).toBeGreaterThanOrEqual(4 * 4);
    expect(new THREE.Box3().setFromObject(detail).max.z).toBeCloseTo(box.max.z, 4);
  });

  it('loads the S5735-L48T4S-A-V2 exact envelope with ports and rear cues on the outer planes', async () => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/switches/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets(['chassis-huawei-s5735-l48t4s-a-v2'], nodeFetch);
    list.mockRestore();
    expect(chassisFamilyForDeviceSlug('huawei-s5735-l48t4s-a-v2')).toBe('chassis-huawei-s5735-l48t4s-a-v2');
    const scene = getVisualChassis('chassis-huawei-s5735-l48t4s-a-v2')!;
    const box = new THREE.Box3().setFromObject(scene);
    const size = box.getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(0.4826, 3);
    expect(size.y).toBeCloseTo(0.0436, 4);
    expect(size.z).toBeCloseTo(0.220, 4);
    // Nothing is buried in the shell: the merged detail mesh (48 RJ45 + 4 SFP +
    // console bezels on the front, AC inlet on the back) stands within 1mm of
    // both outer planes.
    const detail = scene.getObjectByName('huawei-s5735-detail') as THREE.Mesh;
    expect(detail).toBeDefined();
    // 53 front bezels (48 RJ45 + 4 SFP + console), a front-plane quad each; AC inlet on the back.
    expect(verticesWithin(detail, 'max')).toBeGreaterThanOrEqual(53 * 4);
    expect(verticesWithin(detail, 'min')).toBeGreaterThanOrEqual(4);
    const detailBox = new THREE.Box3().setFromObject(detail);
    expect(detailBox.max.z).toBeGreaterThan(box.max.z - 0.001);
    expect(detailBox.min.z).toBeLessThan(box.min.z + 0.001);
    expect(scene.getObjectByName('rear-psu-1-pwr-c1-715wac-p')).toBeUndefined();
  });

  it('loads the CCR2116 exact envelope with visible front and rear hardware', async () => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/routers/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets(['chassis-mikrotik-ccr2116-12g-4splus'], nodeFetch);
    list.mockRestore();
    const scene = getVisualChassis('chassis-mikrotik-ccr2116-12g-4splus')!;
    const box = new THREE.Box3().setFromObject(scene);
    const size = box.getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(0.4826, 3);
    expect(size.y).toBeCloseTo(0.044, 4);
    expect(size.z).toBeCloseTo(0.19912, 4); // 199 mm chassis + 0.12 mm proud LED quads (led_quad out(.12), flagship hooks)
    const detail = scene.getObjectByName('ccr2116-detail')!;
    const detailBox = new THREE.Box3().setFromObject(detail);
    expect(detailBox.max.z).toBeGreaterThan(box.max.z - 0.001);
    expect(detailBox.min.z).toBeLessThan(box.min.z + 0.001);
    expect(scene.getObjectByName('psu_bay_1')).toBeDefined(); // rebuilt from the official rear photo: PSU anchors replace the old rear-psu-N names (evidence mikrotik-ccr2116-12g-4splus.md)
    expect(scene.getObjectByName('psu_bay_2')).toBeDefined();
    expect(scene.getObjectByName('m2-access-panel')).toBeDefined();
    expectLogo(scene, expect);
  });

  it('loads the hEX exact desktop envelope with visible cable-facing hardware', async () => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/routers/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets(['chassis-mikrotik-hex-rb750gr3'], nodeFetch);
    list.mockRestore();
    const scene = getVisualChassis('chassis-mikrotik-hex-rb750gr3')!;
    const box = new THREE.Box3().setFromObject(scene);
    const size = box.getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(0.113, 4);
    expect(size.y).toBeCloseTo(0.028, 4);
    expect(size.z).toBeCloseTo(0.089, 4);
    const detail = scene.getObjectByName('hex-rb750gr3-detail')!;
    expect(detail).toBeDefined();
    expect(new THREE.Box3().setFromObject(detail).max.z)
      .toBeGreaterThan(box.max.z - 0.001);
    expectLogo(scene, expect);
  });

  // R4a fidelity rollout (TP-Link, Netgear, D-Link, Zyxel, RUCKUS, H3C, Allied Telesis, FS.com, Moxa): exact pack envelopes,
  // a separate logo mesh and data-driven bay anchors.
  const R4A: { slug: string; family: string; pack: string; w: number; h: number; l: number; bays: string[] }[] = [
    { slug: 'tplink-omada-er8411', family: 'chassis-tplink-omada-er8411', pack: 'routers', w: 0.4826, h: 0.044, l: 0.22, bays: [] },
    { slug: 'tplink-omada-sg3428x', family: 'chassis-tplink-omada-sg3428x', pack: 'switches', w: 0.4826, h: 0.044, l: 0.18, bays: [] },
    { slug: 'netgear-m4300-52g-poe-plus', family: 'chassis-netgear-m4300-52g-poe-plus', pack: 'switches', w: 0.4826, h: 0.044, l: 0.388, bays: ['psu_bay_1', 'psu_bay_2'] },
    { slug: 'dlink-dgs-3630-52pc', family: 'chassis-dlink-dgs-3630-52pc', pack: 'switches', w: 0.4826, h: 0.044, l: 0.38, bays: [] },
    { slug: 'zyxel-xgs4600-52f', family: 'chassis-zyxel-xgs4600-52f', pack: 'switches', w: 0.4826, h: 0.044, l: 0.36, bays: [] },
    { slug: 'ruckus-icx8200-48p', family: 'chassis-ruckus-icx8200-48p', pack: 'switches', w: 0.4826, h: 0.044, l: 0.37, bays: [] },
    { slug: 'ruckus-icx7850-32q', family: 'chassis-ruckus-icx7850-32q', pack: 'switches', w: 0.4826, h: 0.0437, l: 0.4445, bays: ['psu_bay_1', 'psu_bay_2', 'fan_bay_1', 'fan_bay_2', 'fan_bay_3', 'fan_bay_4', 'fan_bay_5', 'fan_bay_6'] },
    { slug: 'ruckus-r770', family: 'chassis-ruckus-r770', pack: 'wireless-ap', w: 0.233, h: 0.059, l: 0.233, bays: [] },
    { slug: 'h3c-s6530x-48y8c', family: 'chassis-h3c-s6530x-48y8c', pack: 'switches', w: 0.4826, h: 0.044, l: 0.4, bays: ['psu_bay_1', 'psu_bay_2', 'fan_bay_1', 'fan_bay_2', 'fan_bay_3', 'fan_bay_4', 'fan_bay_5'] },
    { slug: 'alliedtelesis-x230-28gp', family: 'chassis-alliedtelesis-x230-28gp', pack: 'switches', w: 0.4826, h: 0.044, l: 0.29, bays: [] },
    { slug: 'fs-s5860-48sc', family: 'chassis-fs-s5860-48sc', pack: 'switches', w: 0.4826, h: 0.044, l: 0.387, bays: ['psu_bay_1', 'psu_bay_2', 'fan_bay_1', 'fan_bay_2', 'fan_bay_3', 'fan_bay_4'] },
    { slug: 'moxa-mds-g4028-l3-4xgs', family: 'chassis-moxa-mds-g4028-l3-4xgs', pack: 'switches', w: 0.296, h: 0.115, l: 0.16325, bays: ['psu_bay_1', 'psu_bay_2'] },
    { slug: 'moxa-edr-g9010-vpn-2mgsfp', family: 'chassis-moxa-edr-g9010', pack: 'firewalls', w: 0.058, h: 0.135, l: 0.105, bays: [] },
  ];
  it.each(R4A)('loads the $slug R4a fidelity chassis with its exact envelope, logo mesh and bay anchors', async (c) => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, `../../../../network/devices/packs/${c.pack}/manifest.json`), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets([c.family as ChassisFamily], nodeFetch);
    list.mockRestore();
    expect(chassisFamilyForDeviceSlug(c.slug)).toBe(c.family);
    expect(manifest.assets[c.family].trademark_pending).toBe(true);
    const scene = getVisualChassis(c.family as ChassisFamily)!;
    const size = new THREE.Box3().setFromObject(scene).getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(c.w, 3);
    expect(size.y).toBeCloseTo(c.h, 3);
    expect(size.z).toBeCloseTo(c.l, 3);
    expectLogo(scene, expect);
    for (const bay of c.bays) expect(scene.getObjectByName(bay), bay).toBeDefined();
    let meshes = 0;
    scene.traverse((obj) => { if ((obj as THREE.Mesh).isMesh) meshes += 1; });
    const ledMesh = scene.getObjectByName('leds') ? 1 : 0; // hooked SKUs: one merged LED-quad mesh (FIDELITY.md)
    expect(meshes).toBe((HAS_LOGOS ? 4 : 3) + ledMesh); // face atlas, shell, merged detail, (logo), (leds)
  });

  const R5B: { slug: string; family: string; pack: string; w: number; h: number; l: number }[] = [
    { slug: 'onu:fiberhome-sfu-onu', family: 'chassis-fiberhome-sfu-onu', pack: 'onu', w: 0.112, h: 0.0275, l: 0.112 },
    { slug: 'skyworth-gn630v', family: 'chassis-skyworth-gn630v', pack: 'onu', w: 0.210, h: 0.035, l: 0.150 },
    { slug: 'glcom-gl-x822u-mtk', family: 'chassis-glcom-gl-x822u-mtk', pack: 'onu', w: 0.205, h: 0.030, l: 0.155 },
    { slug: 'comtrend-grg-4361', family: 'chassis-comtrend-grg-4361', pack: 'onu', w: 0.148, h: 0.046, l: 0.098 },
    { slug: 'hitron-nova2208', family: 'chassis-hitron-nova2208', pack: 'onu', w: 0.250, h: 0.0445, l: 0.300 },
    { slug: 'actiontec-xg-99m', family: 'chassis-actiontec-xg-99m', pack: 'onu', w: 0.208, h: 0.035, l: 0.150 },
    { slug: 'vantiva-fxa530z', family: 'chassis-vantiva-fxa530z', pack: 'onu', w: 0.148, h: 0.04075, l: 0.105 },
    { slug: 'humax-bgw320-500', family: 'chassis-humax-bgw320-500', pack: 'onu', w: 0.200, h: 0.188, l: 0.100 },
    { slug: 'ericsson-baseband-6648-gnb', family: 'chassis-ericsson-baseband-6648', pack: 'cell-site', w: 0.483, h: 0.044, l: 0.383 },
    { slug: 'benetel-ran650', family: 'chassis-benetel-ran650', pack: 'cell-site', w: 0.310, h: 0.108, l: 0.310 },
    { slug: 'solid-alliance-nbiu', family: 'chassis-solid-alliance-nbiu', pack: 'cell-site', w: 0.4826, h: 0.1325, l: 0.455 },
    { slug: 'airspan-airstrand-2200', family: 'chassis-airspan-airstrand-2200', pack: 'cell-site', w: 0.180, h: 0.203, l: 0.500 },
    { slug: 'samsung-mmu-mt6402-48a', family: 'chassis-samsung-mmu-mt6402-48a', pack: 'cell-site', w: 0.410, h: 0.866, l: 0.1029 },
    { slug: 'mavenir-b12-4t4r-mr44ea', family: 'chassis-mavenir-b12-4t4r-mr44ea', pack: 'cell-site', w: 0.400, h: 0.144, l: 0.295 },
    { slug: 'comba-cws-4240-71', family: 'chassis-comba-cws-4240-71', pack: 'cell-site', w: 0.300, h: 0.400, l: 0.126 },
    { slug: 'grandstream-gwn7660', family: 'chassis-grandstream-gwn7660', pack: 'wireless-ap', w: 0.1804, h: 0.0408, l: 0.1804 },
    { slug: 'engenius-ecw230', family: 'chassis-engenius-ecw230', pack: 'wireless-ap', w: 0.205, h: 0.0332, l: 0.205 },
    { slug: 'araknis-an-520-ap-i', family: 'chassis-araknis-an-520-ap-i', pack: 'wireless-ap', w: 0.1861, h: 0.0395, l: 0.1861 },
    { slug: 'hikvision-ds-3wap622e-si', family: 'chassis-hikvision-ds-3wap622e-si', pack: 'wireless-ap', w: 0.220, h: 0.039, l: 0.220 },
    { slug: 'peplink-ap-one-ax', family: 'chassis-peplink-ap-one-ax', pack: 'wireless-ap', w: 0.205, h: 0.032, l: 0.205 },
    { slug: 'tenda-i27', family: 'chassis-tenda-i27', pack: 'wireless-ap', w: 0.176, h: 0.0435, l: 0.176 },
  ];
  it.each(R5B)('loads the $slug R5b fidelity chassis with its exact envelope and logo mesh', async (c) => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, `../../../../network/devices/packs/${c.pack}/manifest.json`), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets([c.family as ChassisFamily], nodeFetch);
    list.mockRestore();
    expect(chassisFamilyForDeviceSlug(c.slug)).toBe(c.family);
    expect(manifest.assets[c.family].trademark_pending).toBe(true);
    const scene = getVisualChassis(c.family as ChassisFamily)!;
    const size = new THREE.Box3().setFromObject(scene).getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(c.w, 3);
    expect(size.y).toBeCloseTo(c.h, 3);
    expect(size.z).toBeCloseTo(c.l, 3);
    expectLogo(scene, expect);
  });

  // IND1 indoor closure batch: pack-verified depth/height, 19-inch ears in the width, a separate logo mesh and the FRU bay anchors.
  const IND1: { slug: string; family: string; pack: string; h: number; l: number; bays: string[] }[] = [
    { slug: 'fortinet-fortigate-700g-ngfw', family: 'chassis-fortinet-fg700g', pack: 'firewalls', h: 0.04445, l: 0.342, bays: [] },
    { slug: 'fortinet-fortigate-200g-ngfw', family: 'chassis-fortinet-fg200g', pack: 'firewalls', h: 0.04445, l: 0.380, bays: [] },
    {
      slug: 'sonicwall-nssp-15700', family: 'chassis-sonicwall-nssp15700', pack: 'firewalls', h: 0.088, l: 0.686,
      bays: ['psu_bay_1', 'psu_bay_2', ...Array.from({ length: 10 }, (_, i) => `fan_bay_${i + 1}`)],
    },
    {
      slug: 'celestica-ds5000', family: 'chassis-celestica-ds5000', pack: 'switches', h: 0.087, l: 0.750,
      bays: ['psu_bay_1', 'psu_bay_2', 'psu_bay_3', 'psu_bay_4', ...Array.from({ length: 3 }, (_, i) => `fan_bay_${i + 1}`)],
    },
    { slug: 'celestica-es1500-48', family: 'chassis-celestica-es1500-48', pack: 'switches', h: 0.0434, l: 0.3956, bays: ['psu_bay_1', 'psu_bay_2'] },
    {
      slug: 'ericsson-router-6678', family: 'chassis-ericsson-router6678', pack: 'routers', h: 0.044, l: 0.510,
      bays: ['psu_bay_1', 'psu_bay_2', ...Array.from({ length: 5 }, (_, i) => `fan_bay_${i + 1}`)],
    },
  ];
  it.each(IND1)('loads the $slug IND1 fidelity chassis with its exact envelope, logo mesh and bay anchors', async (c) => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, `../../../../network/devices/packs/${c.pack}/manifest.json`), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets([c.family as ChassisFamily], nodeFetch);
    list.mockRestore();
    expect(chassisFamilyForDeviceSlug(c.slug)).toBe(c.family);
    expect(manifest.assets[c.family].trademark_pending).toBe(true);
    const scene = getVisualChassis(c.family as ChassisFamily)!;
    const size = new THREE.Box3().setFromObject(scene).getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(0.4826, 3);
    expect(size.y).toBeCloseTo(c.h, 3);
    expect(size.z).toBeCloseTo(c.l, 3);
    expectLogo(scene, expect);
    for (const bay of c.bays) expect(scene.getObjectByName(bay), bay).toBeTruthy();
  });

  // IND2 indoor successors: pack-verified envelope (width is the 19-inch ear span unless the unit is desktop / tray mounted),
  // a separate logo mesh, the FRU anchors the pack defines and none the pack leaves UNVERIFIED.
  const IND2: { slug: string; family: string; pack: string; w: number; h: number; l: number; bays: string[]; absent: string[] }[] = [
    {
      slug: 'juniper-mx301-edge', family: 'chassis-juniper-mx301', pack: 'routers', w: 0.4826, h: 0.0445, l: 0.450,
      bays: ['psu_bay_1', 'psu_bay_2', ...Array.from({ length: 6 }, (_, i) => `fan_bay_${i + 1}`)], absent: ['psu_bay_3', 'fan_bay_7'],
    },
    { slug: 'mikrotik-e50ug', family: 'chassis-mikrotik-e50ug', pack: 'routers', w: 0.113, h: 0.028, l: 0.089, bays: [], absent: ['psu_bay_1', 'fan_bay_1'] },
    { slug: 'paloalto-pa560-ngfw', family: 'chassis-paloalto-pa560', pack: 'firewalls', w: 0.3302, h: 0.0442, l: 0.3073, bays: [], absent: ['psu_bay_1', 'fan_bay_1'] },
    {
      slug: 'fortinet-fortigate-900g-ngfw', family: 'chassis-fortinet-fg900g', pack: 'firewalls', w: 0.4826, h: 0.04445, l: 0.380,
      bays: ['psu_bay_1', 'psu_bay_2'], absent: ['psu_bay_3', 'fan_bay_1'],
    },
    { slug: 'ale-os6560-p48x4', family: 'chassis-ale-os6560-p48x4', pack: 'switches', w: 0.4826, h: 0.044, l: 0.35, bays: ['psu_bay_1', 'psu_bay_2'], absent: ['psu_bay_3', 'fan_bay_1'] },
    { slug: 'juniper-ex4400-48p', family: 'chassis-juniper-ex4400-48p', pack: 'switches', w: 0.4826, h: 0.0437, l: 0.399, bays: ['psu_bay_1', 'psu_bay_2', 'fan_bay_1', 'fan_bay_2', 'slot_em'], absent: ['psu_bay_3', 'fan_bay_3'] },
    { slug: 'zte-zxr10-5960-4m-hc', family: 'chassis-zte-zxr10-5960-4m-hc', pack: 'switches', w: 0.4826, h: 0.0881, l: 0.6, bays: ['psu_bay_1', 'psu_bay_2', 'fan_bay_1', 'fan_bay_2', 'fan_bay_3', 'slot_sub1', 'slot_sub2', 'slot_sub3', 'slot_sub4'], absent: ['psu_bay_3', 'fan_bay_4'] },
    { slug: 'zte-zxr10-5960-56qu-hc', family: 'chassis-zte-zxr10-5960-56qu-hc', pack: 'switches', w: 0.4826, h: 0.0436, l: 0.44, bays: ['psu_bay_1', 'psu_bay_2', 'fan_bay_1', 'fan_bay_2'], absent: ['psu_bay_3', 'fan_bay_3'] },
    { slug: 'zte-zxr10-9904-s', family: 'chassis-zte-zxr10-9904-s', pack: 'switches', w: 0.4826, h: 0.3528, l: 0.681, bays: ['psu_bay_1', 'psu_bay_2', 'psu_bay_3', 'psu_bay_4', 'fan_bay_1', 'fan_bay_2', 'fan_bay_3', 'slot_lc1', 'slot_lc2', 'slot_lc3', 'slot_lc4', 'slot_mpu1', 'slot_mpu2', 'slot_sfu1', 'slot_sfu2', 'slot_sfu3', 'slot_sfu4'], absent: ['psu_bay_5', 'fan_bay_4'] },
    { slug: 'zte-zxr10-9908', family: 'chassis-zte-zxr10-9908', pack: 'switches', w: 0.4826, h: 0.9306, l: 0.819, bays: ['psu_bay_1', 'psu_bay_2', 'psu_bay_3', 'psu_bay_4', 'psu_bay_5', 'psu_bay_6', 'psu_bay_7', 'psu_bay_8', 'fan_bay_1', 'fan_bay_2', 'fan_bay_3', 'fan_bay_4', 'fan_bay_5', 'fan_bay_6', 'fan_bay_7', 'fan_bay_8', 'fan_bay_9', 'fan_bay_10', 'fan_bay_11', 'fan_bay_12', 'fan_bay_13', 'fan_bay_14', 'fan_bay_15', 'fan_bay_16', 'fan_bay_17', 'fan_bay_18', 'fan_bay_19', 'fan_bay_20', 'slot_imb1', 'slot_imb2', 'slot_lc1', 'slot_lc2', 'slot_lc3', 'slot_lc4', 'slot_lc5', 'slot_lc6', 'slot_lc7', 'slot_lc8', 'slot_mpu1', 'slot_mpu2', 'slot_sfu1', 'slot_sfu2', 'slot_sfu3', 'slot_sfu4', 'slot_sfu5', 'slot_sfu6', 'slot_sfu7', 'slot_sfu8'], absent: ['psu_bay_9', 'fan_bay_21'] },
    { slug: 'bdcom-gp3600-8cgp', family: 'chassis-bdcom-gp3600-8cgp', pack: 'olt', w: 0.4826, h: 0.044, l: 0.27, bays: [], absent: ['psu_bay_1', 'fan_bay_1'] },
    { slug: 'cdata-fd1700s', family: 'chassis-cdata-fd1700s', pack: 'olt', w: 0.4826, h: 0.044, l: 0.375, bays: ['psu_bay_1', 'psu_bay_2'], absent: ['psu_bay_3', 'fan_bay_1'] },
    { slug: 'vsol-v5600x7', family: 'chassis-vsol-v5600x7', pack: 'olt', w: 0.4826, h: 0.2667, l: 0.299, bays: ['psu_bay_1', 'fan_bay_1', 'slot_csmu1', 'slot_csmu2', 'slot_exp', 'slot_svc1', 'slot_svc2', 'slot_svc3', 'slot_svc4', 'slot_svc5', 'slot_svc6', 'slot_svc7'], absent: ['psu_bay_2', 'fan_bay_2'] },
    { slug: 'extreme-slx-9740-40c', family: 'chassis-extreme-slx-9740-40c', pack: 'routers', w: 0.4826, h: 0.0431, l: 0.64, bays: ['psu_bay_1', 'psu_bay_2', 'fan_bay_1', 'fan_bay_2', 'fan_bay_3', 'fan_bay_4', 'fan_bay_5', 'fan_bay_6'], absent: ['psu_bay_3', 'fan_bay_7'] },
    {
      slug: 'hpe-dl380-gen12-8sff', family: 'chassis-hpe-dl380-gen12', pack: 'servers', w: 0.4826, h: 0.0875, l: 0.727,
      bays: ['slot_ocp1', 'slot_ocp2'], absent: ['psu_bay_1', 'fan_bay_1'],
    },
    {
      slug: 'cisco-n9k-c93180yc-fx3-leaf', family: 'chassis-cisco-n93180yc-fx3', pack: 'switches', w: 0.4826, h: 0.044, l: 0.496,
      bays: ['psu_bay_1', 'psu_bay_2', ...Array.from({ length: 4 }, (_, i) => `fan_bay_${i + 1}`)], absent: ['psu_bay_3', 'fan_bay_5'],
    },
    {
      slug: 'nokia-7220-ixr-d3l-leaf', family: 'chassis-nokia-7220-ixr-d3l', pack: 'switches', w: 0.4826, h: 0.0432, l: 0.515,
      bays: ['psu_bay_1', 'psu_bay_2', ...Array.from({ length: 6 }, (_, i) => `fan_bay_${i + 1}`)], absent: ['psu_bay_3', 'fan_bay_7'],
    },
    { slug: 'nokia-7750-sr-1se-edge', family: 'chassis-nokia-7750-sr-1se', pack: 'routers', w: 0.4826, h: 0.1333, l: 0.6779, bays: [], absent: ['psu_bay_1', 'fan_bay_1'] },
  ];
  it.each(IND2)('loads the $slug IND2 fidelity chassis with its exact envelope, logo mesh and bay anchors', async (c) => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, `../../../../network/devices/packs/${c.pack}/manifest.json`), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets([c.family as ChassisFamily], nodeFetch);
    list.mockRestore();
    expect(chassisFamilyForDeviceSlug(c.slug)).toBe(c.family);
    expect(manifest.assets[c.family].trademark_pending).toBe(true);
    const scene = getVisualChassis(c.family as ChassisFamily)!;
    const size = new THREE.Box3().setFromObject(scene).getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(c.w, 3);
    expect(size.y).toBeCloseTo(c.h, 3);
    expect(size.z).toBeCloseTo(c.l, 3);
    expectLogo(scene, expect);
    for (const bay of c.bays) expect(scene.getObjectByName(bay), bay).toBeTruthy();
    for (const bay of c.absent) expect(scene.getObjectByName(bay), bay).toBeFalsy();
  });

  // Slice port-fxs: RJ-11 6P voice jack cage — narrower/shorter than the
  // 8P8C rj45 cross-section above (see build_rj11_cage() in
  // tools/blender/build_assets.py for the sourced 9.85/6.60mm numbers).
  // R3 fidelity rollout (Fortinet, Palo Alto, Ubiquiti, HPE Aruba): exact pack envelopes, a separate logo mesh,
  // data-driven bay anchors and a detail mesh that stands on the outer planes.
  const R3: { slug: string; family: string; pack: string; w: number; h: number; l: number; bays: string[] }[] = [
    { slug: 'fortinet-fortigate-120g-utm', family: 'chassis-fortinet-fg120g', pack: 'firewalls', w: 0.4826, h: 0.044, l: 0.254, bays: [] },
    { slug: 'paloalto-pa3410-ngfw', family: 'chassis-paloalto-pa3410', pack: 'firewalls', w: 0.4826, h: 0.0432, l: 0.3614, bays: ['psu_bay_1', 'psu_bay_2'] },
    {
      slug: 'paloalto-pa5550-dc-ngfw', family: 'chassis-paloalto-pa5550', pack: 'firewalls', w: 0.4826, h: 0.1321, l: 0.7569,
      bays: ['psu_bay_1', 'psu_bay_2', 'psu_bay_3', 'psu_bay_4', 'fan_bay_1', 'fan_bay_2', 'fan_bay_3', 'fan_bay_4', 'fan_bay_5'],
    },
    { slug: 'ubiquiti-udm-pro', family: 'chassis-ubiquiti-udm-pro', pack: 'routers', w: 0.4826, h: 0.0437, l: 0.2856, bays: [] },
    { slug: 'ubiquiti-usw-pro-48', family: 'chassis-ubiquiti-usw-pro-48', pack: 'switches', w: 0.4826, h: 0.044, l: 0.285, bays: [] },
    { slug: 'aruba-2930f-access', family: 'chassis-aruba-2930f', pack: 'switches', w: 0.4826, h: 0.0439, l: 0.3042, bays: [] },
    { slug: 'ubiquiti-u6-pro-wifi6', family: 'chassis-ubiquiti-u6-pro', pack: 'wireless-ap', w: 0.197, h: 0.035, l: 0.197, bays: [] },
    { slug: 'ubiquiti-u7-pro-wifi7', family: 'chassis-ubiquiti-u7-pro', pack: 'wireless-ap', w: 0.206, h: 0.046, l: 0.206, bays: [] },
  ];
  it.each(R3)('loads the $slug R3 fidelity chassis with its exact envelope, logo mesh and bay anchors', async (c) => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, `../../../../network/devices/packs/${c.pack}/manifest.json`), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets([c.family as ChassisFamily], nodeFetch);
    list.mockRestore();
    expect(chassisFamilyForDeviceSlug(c.slug)).toBe(c.family);
    expect(manifest.assets[c.family].trademark_pending).toBe(true);
    const scene = getVisualChassis(c.family as ChassisFamily)!;
    const size = new THREE.Box3().setFromObject(scene).getSize(new THREE.Vector3());
    // Meshopt quantisation moves a 757 mm chassis by a few tenths of a millimetre, so compare to the nearest 0.5 mm.
    expect(size.x).toBeCloseTo(c.w, 3);
    expect(size.y).toBeCloseTo(c.h, 3);
    expect(size.z).toBeCloseTo(c.l, 3);
    expectLogo(scene, expect);
    for (const bay of c.bays) expect(scene.getObjectByName(bay), bay).toBeDefined();
    let meshes = 0;
    scene.traverse((obj) => { if ((obj as THREE.Mesh).isMesh) meshes += 1; });
    expect(meshes).toBe((HAS_LOGOS ? 4 : 3) + (scene.getObjectByName('leds') ? 1 : 0)); // face atlas, shell, merged detail, (logo), (leds: hooked flagships FG-120G/PA-3410/USW-Pro-48)
  });

  // GLB-PWR: PWR-1 power pack chassis (UPS, PDU, ATS, -48 V shelves, floor cabinets). Exact pack envelopes
  // (19-inch units include the rack ears), a separate logo mesh and one anchor per module slot.
  const POWER: { slug: string; family: string; w: number; h: number; l: number; anchors: string[] }[] = [
    { slug: 'cyberpower-pdu81105', family: 'chassis-cyberpower-pdu81105', w: 0.056, h: 1.665, l: 0.048, anchors: [] },
    { slug: 'delta-dps-2900b-48-3', family: 'chassis-delta-dps-2900b-48-3', w: 0.4826, h: 0.0868, l: 0.323, anchors: ['rect1', 'rect2', 'rect3'] },
    { slug: 'eaton-5px1500rtng2', family: 'chassis-eaton-5px1500rtng2', w: 0.4826, h: 0.0855, l: 0.448, anchors: ['card1'] },
    { slug: 'eaton-9px3000irt2u', family: 'chassis-eaton-9px3000irt2u', w: 0.4826, h: 0.0865, l: 0.605, anchors: ['ebm1', 'ebm2', 'ebm3', 'ebm4'] },
    { slug: 'eaton-9px3000rt', family: 'chassis-eaton-9px3000rt', w: 0.4826, h: 0.0865, l: 0.605, anchors: ['card1', 'ebm1', 'ebm2', 'ebm3', 'ebm4'] },
    { slug: 'vertiv-geist-vp8886', family: 'chassis-vertiv-geist-vp8886', w: 0.051, h: 1.829, l: 0.058, anchors: [] },
    { slug: 'vertiv-liebert-gxt5-3000irt2uxl', family: 'chassis-vertiv-liebert-gxt5-3000irt2uxl', w: 0.4826, h: 0.085, l: 0.54, anchors: ['ebm1', 'ebm10', 'card1'] },
    { slug: 'apc-srtl3krm1uic', family: 'chassis-apc-srtl3krm1uic', w: 0.4826, h: 0.043, l: 0.56, anchors: [] },
    { slug: 'apc-srt5krmxli', family: 'chassis-apc-srt5krmxli', w: 0.4826, h: 0.13, l: 0.7194, anchors: ['ebm1', 'ebm10', 'card1', 'card2'] },
    { slug: 'apc-smt3000rmi2uc', family: 'chassis-apc-smt3000rmi2uc', w: 0.4826, h: 0.086, l: 0.683, anchors: ['card1'] },
    { slug: 'cyberpower-ol3000ertxl2u', family: 'chassis-cyberpower-ol3000ertxl2u', w: 0.4826, h: 0.088, l: 0.6, anchors: ['ebm1', 'ebm10', 'card1'] },
    { slug: 'cyberpower-ol3000rtxl2u', family: 'chassis-cyberpower-ol3000rtxl2u', w: 0.4826, h: 0.088, l: 0.6, anchors: ['ebm1', 'ebm10', 'card1'] },
    { slug: 'raritan-px4-5161-e7m27', family: 'chassis-raritan-px4-5161-e7m27', w: 0.056, h: 1.539, l: 0.065, anchors: [] },
    { slug: 'apc-apdu9941', family: 'chassis-apc-apdu9941', w: 0.055, h: 1.829, l: 0.046, anchors: [] },
    { slug: 'cyberpower-pdu44005', family: 'chassis-cyberpower-pdu44005', w: 0.4826, h: 0.044, l: 0.215, anchors: [] },
    { slug: 'vertiv-netsure-7100-17k5', family: 'chassis-vertiv-netsure-7100-17k5', w: 0.4827, h: 0.2215, l: 0.442, anchors: ['rect1', 'rect5'] },
    { slug: 'vertiv-pss4850-23gv', family: 'chassis-vertiv-pss4850-23gv', w: 0.5842, h: 0.13335, l: 0.4445, anchors: ['rect1', 'rect6'] },
    { slug: 'vertiv-netsure-inverter-cassette', family: 'chassis-vertiv-netsure-inverter-cassette', w: 0.4825, h: 0.0441, l: 0.367, anchors: ['inv1', 'inv3'] },
    { slug: 'delta-modulon-dph-80k', family: 'chassis-delta-modulon-dph-80k', w: 0.6, h: 1.445, l: 0.85, anchors: ['pm1', 'pm4'] },
    { slug: 'huawei-ups5000-e-120k-fm', family: 'chassis-huawei-ups5000-e-120k-fm', w: 0.6, h: 2.0, l: 0.85, anchors: ['pm1', 'pm4'] },
  ];
  it.each(POWER)('loads the $slug power chassis with its exact envelope, logo mesh and slot anchors', async (c) => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/power/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets([c.family as ChassisFamily], nodeFetch);
    list.mockRestore();
    expect(chassisFamilyForDeviceSlug(c.slug)).toBe(c.family);
    expect(manifest.assets[c.family].trademark_pending).toBe(true);
    const scene = getVisualChassis(c.family as ChassisFamily)!;
    const size = new THREE.Box3().setFromObject(scene).getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(c.w, 3);
    expect(size.y).toBeCloseTo(c.h, 3);
    expect(size.z).toBeCloseTo(c.l, 3);
    expectLogo(scene, expect);
    for (const anchor of c.anchors) expect(scene.getObjectByName(`slot_${anchor}`), anchor).toBeDefined();
    let meshes = 0;
    scene.traverse((obj) => { if ((obj as THREE.Mesh).isMesh && !obj.name.startsWith('cover_')) meshes += 1; });
    expect(meshes).toBe((HAS_LOGOS && !scene.getObjectByName('cover_hinge') ? 4 : 3) + (scene.getObjectByName('leds') ? 1 : 0)); // a front cover has meshes of its own, the mark among them; face atlas, shell, merged detail, (logo), (leds: hooked flagships FG-120G/PA-3410/USW-Pro-48)
  });

  it('rj11 jack cage parses and is narrower/shorter than the 8P8C rj45 cross-section', async () => {
    const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
    const rj11Buf = await nodeFetch('/3d/cage-rj11.glb');
    const rj11Gltf = await loader.parseAsync(rj11Buf, '');
    const rj11Box = new THREE.Box3().setFromObject(rj11Gltf.scene);
    const rj11Size = new THREE.Vector3();
    rj11Box.getSize(rj11Size);
    expect(rj11Size.x).toBeCloseTo(0.01085, 2); // 9.85mm opening + 2x0.5mm wall
    expect(rj11Size.y).toBeCloseTo(0.0137, 2); // depth (derived, see source comment)
    expect(rj11Size.z).toBeCloseTo(0.0076, 2); // 6.60mm opening + 2x0.5mm wall

    // must not be mistakable for the 8P8C rj45 body (0.01168 x 0.02875)
    expect(rj11Size.x).toBeLessThan(0.01168);
  });

  // Slice 5: outdoor NEMA cabinet — loader-only as of this slice (not yet
  // rendered into the scene, see build_cabinet_outdoor() in
  // tools/blender/build_assets.py for the sourced 600x800x2000mm numbers).
  it('outdoor cabinet parses and matches the Rittal TS 8 Type 3R footprint', async () => {
    const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
    const buf = await nodeFetch('/3d/cabinet-outdoor.glb');
    const gltf = await loader.parseAsync(buf, '');
    const box = new THREE.Box3().setFromObject(gltf.scene);
    const size = new THREE.Vector3();
    box.getSize(size);
    // 600(W) x 800(D) x 2000(H) mm == RACK_SPECS['outdoor-nema'] in rack3d.ts.
    // Local Z (height, base at 0) -> exported Y; the door protrudes past the
    // depth footprint by a few mm so depth (exported Z) isn't asserted here.
    expect(size.x).toBeCloseTo(0.6, 1);
    expect(size.y).toBeCloseTo(2.0, 1);
    expect(box.min.y).toBeCloseTo(0, 2); // origin at the base, sits on the ground/pad
  });

  // Slice 7: tower structures — NORMALIZED unit height (1.0), no verified
  // real-world tower height exists (tower-structure-taxonomy.md memory §7),
  // so these are representative silhouettes rescaled by height_agl_m at
  // render time, not a vendor dimension claim. Loader-only, not yet
  // rendered (Slice 6).
  it('tower structures parse at their normalized unit height', async () => {
    const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
    for (const file of ['tower-monopole.glb', 'tower-lattice4.glb', 'tower-lattice3.glb']) {
      const buf = await nodeFetch(`/3d/${file}`);
      const gltf = await loader.parseAsync(buf, '');
      const box = new THREE.Box3().setFromObject(gltf.scene);
      const size = new THREE.Vector3();
      box.getSize(size);
      expect(size.y).toBeCloseTo(1.0, 1);
      expect(box.min.y).toBeCloseTo(0, 2); // origin at the base
    }
  });
});

it('finds a bundled model by the pack-scoped id the catalog API returns', () => {
  expect(chassisFamilyForDeviceSlug('servers:dell-r760-server')).toBe('chassis-dell-r760');
});

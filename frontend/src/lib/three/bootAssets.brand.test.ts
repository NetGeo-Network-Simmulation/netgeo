import { describe, expect, it, vi } from 'vitest';
import { glbFile, HAS_LOGOS } from './testGlbPath';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import * as THREE from 'three';
import { chassisFamilyForDeviceSlug, chassisFamilyForType, getBootGeometry, getVisualChassis, invalidatePackAssetRegistry, loadBootAssets, loadBrandAssets } from './bootAssets';
import { devicePacksApi, http } from '@/api/client';
import { buildScene, disposeScene } from './rack3d';
import { SWITCH_CONVERSIONS } from './switchConversions.fixture';

const fetched: string[] = [];
async function nodeFetch(url: string): Promise<ArrayBuffer> {
  fetched.push(url);
  const file = glbFile(url);
  const buf = await readFile(file);
  return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
}

describe('optional device brand assets', () => {
  it('aligns every pack-batch-7 slug, manifest family and Blender GLB', async () => {
    const fixtures = [
      ['switches', 'netberg-aurora-830', 'chassis-netberg-aurora830'],
      ['switches', 'ruckus-icx7850-32q', 'chassis-ruckus-icx7850-32q'],
      ['switches', 'draytek-vigorswitch-q2200x', 'chassis-draytek-q2200x'],
      ['firewalls', 'watchguard-firebox-m695', 'chassis-watchguard-m695'],
      ['wireless-ap', 'ruckus-r770', 'chassis-ruckus-r770'],
      ['firewalls', 'moxa-edr-g9010-vpn-2mgsfp', 'chassis-moxa-edr-g9010'],
      ['routers', 'ericsson-router-6671', 'chassis-ericsson-router6671'],
    ] as const;
    const manifests = await Promise.all([...new Set(fixtures.map(([pack]) => pack))].map(async (pack) => ({
      ...JSON.parse(await readFile(path.resolve(__dirname, `../../../../network/devices/packs/${pack}/manifest.json`), 'utf8')),
      enabled: true,
    })));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue(manifests);
    invalidatePackAssetRegistry();
    await loadBrandAssets(fixtures.map(([, , family]) => family), nodeFetch);
    for (const [pack, slug, family] of fixtures) {
      expect(chassisFamilyForDeviceSlug(slug)).toBe(family);
      expect(fetched).toContain(manifests.find((manifest) => manifest.id === pack)!.assets[family].body);
      expect(getVisualChassis(family)).toBeDefined();
    }
    list.mockRestore();
    invalidatePackAssetRegistry();
  });
  it('loads all six passive rack visuals with verified rack envelopes', async () => {
    const fixtures = [
      ['passive:panduit-dp246x88tgy', 'chassis-panduit-dp246x88tgy', 0.4826, 0.0437],
      ['passive:panduit-dp48688tgy', 'chassis-panduit-dp48688tgy', 0.4826, 0.0881],
      ['passive:corning-cch-01u', 'chassis-corning-cch-01u', 0.4826, 0.04711],
      ['passive:hubersuhner-lisa-1u-right', 'chassis-hubersuhner-lisa-1u-right', 0.4826, 0.0436],
      ['passive:rittal-pdu-7955-255', 'chassis-rittal-pdu-7955-255', 0.4826, 0.044],
      ['passive:panduit-wmpfse', 'chassis-panduit-wmpfse', 0.483, 0.044],
    ] as const;
    await loadBrandAssets(fixtures.map(([, family]) => family), nodeFetch);
    for (const [slug, family, width, height] of fixtures) {
      expect(chassisFamilyForDeviceSlug(slug)).toBe(family);
      const visual = getVisualChassis(family)!;
      const size = new THREE.Box3().setFromObject(visual).getSize(new THREE.Vector3());
      expect(size.x).toBeCloseTo(width, 3);
      expect(size.y).toBeCloseTo(height, 3);
    }
  });
  it('loads an arbitrary installed family lazily and falls back when disabled', async () => {
    const body = '/api/device-packs/sample/assets/body.glb';
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{
      id: 'sample', name: 'Sample', version: '1.0.0', categories: [], device_count: 1,
      enabled_by_default: false, source_note: '', enabled: true,
      assets: { 'sample:novel-switch': { body } },
    }]);
    invalidatePackAssetRegistry();
    const reads: string[] = [];
    await loadBrandAssets(['sample:novel-switch'], async (url) => {
      reads.push(url);
      // fixture must be a non-hooked GLB: hooked SKUs carry a _LEDIDX 'leds' mesh that mergeGeometries cannot merge
      const bytes = await readFile(glbFile('/3d/brands/cisco/c9500-32c.glb'));
      return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
    });
    expect(reads).toEqual([body]);
    expect(getBootGeometry('sample:novel-switch')).toBeDefined();
    const scene = buildScene({ racks: [{ key: 'r1', enclosure: 'apc', ruHeight: 42, devices: [{
      id: 'novel', u: 1, h: 1, kind: 'switch', brand: 'Fixture', model: 'Novel',
      accent: 0x444444, chassis: 0x222222, ports: 1, chassisAsset: 'sample:novel-switch',
    }] }], links: [] });
    expect((scene.root.getObjectByName('chassis') as THREE.Mesh).geometry).toBe(getBootGeometry('sample:novel-switch'));
    disposeScene(scene);
    list.mockResolvedValue([]);
    invalidatePackAssetRegistry();
    expect(getBootGeometry('sample:novel-switch')).toBeUndefined();
    await loadBrandAssets(['sample:novel-switch'], async () => { throw new Error('should not fetch disabled pack'); });
    expect(getBootGeometry('sample:novel-switch')).toBeUndefined();
    list.mockRestore();
  });
  it('fetches installed GLB bytes through the authenticated API client', async () => {
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{
      id: 'sample', name: 'Sample', version: '1.0.0', categories: [], device_count: 1,
      enabled_by_default: false, source_note: '', enabled: true,
      assets: { 'sample:second-switch': { body: '/api/device-packs/sample/assets/second.glb' } },
    }]);
    const bytes = await readFile(glbFile('/3d/brands/cisco/c9500-32c.glb'));
    const get = vi.spyOn(http, 'get').mockResolvedValue({ data: bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) });
    invalidatePackAssetRegistry();
    await loadBrandAssets(['sample:second-switch']);
    expect(get).toHaveBeenCalledWith('/device-packs/sample/assets/second.glb', { responseType: 'arraybuffer' });
    expect(getBootGeometry('sample:second-switch')).toBeDefined();
    get.mockRestore();
    list.mockRestore();
    invalidatePackAssetRegistry();
  });
  it('resolves the Cisco GLB from the enabled pack manifest on demand', async () => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/switches/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets(['chassis-cisco-c9300-48p-nm8x'], nodeFetch);
    expect(fetched).toContain(manifest.assets['chassis-cisco-c9300-48p-nm8x'].body);
    expect(getVisualChassis('chassis-cisco-c9300-48p-nm8x')).toBeDefined();
    list.mockRestore();
    invalidatePackAssetRegistry();
  });
  it('resolves the Huawei S5735 GLB from the enabled pack manifest on demand', async () => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/switches/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets(['chassis-huawei-s5735-l48t4s-a-v2'], nodeFetch);
    expect(fetched).toContain(manifest.assets['chassis-huawei-s5735-l48t4s-a-v2'].body);
    expect(getVisualChassis('chassis-huawei-s5735-l48t4s-a-v2')).toBeDefined();
    list.mockRestore();
    invalidatePackAssetRegistry();
  });
  it('resolves the CCR2116 GLB from the enabled routers pack on demand', async () => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/routers/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets(['chassis-mikrotik-ccr2116-12g-4splus'], nodeFetch);
    expect(fetched).toContain(manifest.assets['chassis-mikrotik-ccr2116-12g-4splus'].body);
    expect(getVisualChassis('chassis-mikrotik-ccr2116-12g-4splus')).toBeDefined();
    list.mockRestore();
    invalidatePackAssetRegistry();
  });
  it('resolves the hEX GLB from the enabled routers pack on demand', async () => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/routers/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets(['chassis-mikrotik-hex-rb750gr3'], nodeFetch);
    expect(fetched).toContain(manifest.assets['chassis-mikrotik-hex-rb750gr3'].body);
    expect(getVisualChassis('chassis-mikrotik-hex-rb750gr3')).toBeDefined();
    list.mockRestore();
    invalidatePackAssetRegistry();
  });
  it.each(SWITCH_CONVERSIONS)('resolves the $slug GLB from the enabled pack manifest on demand', async ({ family }) => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/switches/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets([family], nodeFetch);
    expect(fetched).toContain(manifest.assets[family].body);
    expect(getVisualChassis(family)).toBeDefined();
    list.mockRestore();
    invalidatePackAssetRegistry();
  });
  it('resolves the Forcepoint N60L GLB from the enabled firewalls pack on demand', async () => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/firewalls/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets(['chassis-forcepoint-n60l'], nodeFetch);
    expect(fetched).toContain(manifest.assets['chassis-forcepoint-n60l'].body);
    expect(getVisualChassis('chassis-forcepoint-n60l')).toBeDefined();
    list.mockRestore();
    invalidatePackAssetRegistry();
  });
  it.each([
    ['checkpoint-quantum-spark-1800', 'chassis-checkpoint-quantum-spark-1800', 0.0442, 0.300],
    ['sophos-xgs-3300', 'chassis-sophos-xgs-3300', 0.044, 0.405],
    ['sonicwall-nsa-2800', 'chassis-sonicwall-nsa2800', 0.045, 0.325],
    ['watchguard-firebox-m395', 'chassis-watchguard-m395', 0.044, 0.440],
    ['watchguard-firebox-m695', 'chassis-watchguard-m695', 0.044, 0.440],
    ['barracuda-cloudgen-f400c', 'chassis-barracuda-cloudgen-f400c', 0.044, 0.440],
    ['hillstone-sg-6000-a2600-in', 'chassis-hillstone-sg-6000-a2600-in', 0.044, 0.320],
    ['stormshield-sn2200', 'chassis-stormshield-sn2200', 0.04445, 0.610],
    ['netgate-8200-max', 'chassis-netgate-8200-max', 0.04445, 0.254],
  ] as const)('loads R4b firewall %s with its exact rack envelope', async (slug, family, height, depth) => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/firewalls/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets([family], nodeFetch);
    expect(chassisFamilyForDeviceSlug(slug)).toBe(family);
    expect(fetched).toContain(manifest.assets[family].body);
    const size = new THREE.Box3().setFromObject(getVisualChassis(family)!).getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(0.4826, 3);
    expect(size.y).toBeCloseTo(height, 3);
    expect(size.z).toBeCloseTo(depth, 3);
    list.mockRestore();
    invalidatePackAssetRegistry();
  });
  it.each([
    ['supermicro-sys-112c-tn', 'chassis-supermicro-sys-112c-tn'],
    ['gigabyte-r264-s30-aav1', 'chassis-gigabyte-r264-s30-aav1'],
    ['netapp-aff-a90', 'chassis-netapp-aff-a90'],
    ['ibm-flashsystem-5600', 'chassis-ibm-flashsystem-5600'],
    ['dell-r760-server', 'chassis-dell-r760'],
    ['lenovo-sr650-v4', 'chassis-lenovo-sr650-v4'],
    ['pure-flasharray-x70-r5', 'chassis-pure-flasharray-x70-r5'],
    ['hitachi-vsp-one-block', 'chassis-hitachi-vsp-one-block'],
  ] as const)('resolves batch-4 server/storage %s from the enabled servers pack', async (slug, family) => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/servers/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets([family], nodeFetch);
    expect(chassisFamilyForDeviceSlug(slug)).toBe(family);
    expect(fetched).toContain(manifest.assets[family].body);
    expect(getVisualChassis(family)).toBeDefined();
    list.mockRestore();
    invalidatePackAssetRegistry();
  });
  it.each([
    ['moxa-mds-g4028-l3-4xgs', 'chassis-moxa-mds-g4028-l3-4xgs'],
    ['h3c-s6530x-48y8c', 'chassis-h3c-s6530x-48y8c'],
  ] as const)('resolves batch-4 switch %s from the enabled switches pack', async (slug, family) => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/switches/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets([family], nodeFetch);
    expect(chassisFamilyForDeviceSlug(slug)).toBe(family);
    expect(fetched).toContain(manifest.assets[family].body);
    expect(getVisualChassis(family)).toBeDefined();
    list.mockRestore();
    invalidatePackAssetRegistry();
  });
  it.each([
    ['inspur-nf5280g7', 'chassis-inspur-nf5280g7'],
    ['qct-quantagrid-d55q-2u', 'chassis-qct-d55q-2u'],
    ['wiwynn-sv328r', 'chassis-wiwynn-sv328r'],
  ] as const)('resolves refreshed server %s from the enabled servers pack', async (slug, family) => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/servers/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets([family], nodeFetch);
    expect(chassisFamilyForDeviceSlug(slug)).toBe(family);
    expect(fetched).toContain(manifest.assets[family].body);
    expect(getVisualChassis(family)).toBeDefined();
    list.mockRestore();
    invalidatePackAssetRegistry();
  });
  it('resolves the Ruijie RG-NBR6215-E GLB from the enabled routers pack on demand', async () => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/routers/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets(['chassis-ruijie-rg-nbr6215-e'], nodeFetch);
    expect(fetched).toContain(manifest.assets['chassis-ruijie-rg-nbr6215-e'].body);
    expect(getVisualChassis('chassis-ruijie-rg-nbr6215-e')).toBeDefined();
    list.mockRestore();
    invalidatePackAssetRegistry();
  });
  it('resolves the Baicells Neutrino430 GLB from the enabled cell-site pack on demand', async () => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/cell-site/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets(['chassis-baicells-neutrino430'], nodeFetch);
    expect(fetched).toContain(manifest.assets['chassis-baicells-neutrino430'].body);
    expect(getVisualChassis('chassis-baicells-neutrino430')).toBeDefined();
    list.mockRestore();
    invalidatePackAssetRegistry();
  });
  it('resolves the Huawei OLT GLB from the enabled pack manifest on demand', async () => {
    const manifest = JSON.parse(await readFile(path.resolve(__dirname, '../../../../network/devices/packs/olt/manifest.json'), 'utf8'));
    const list = vi.spyOn(devicePacksApi, 'list').mockResolvedValue([{ ...manifest, enabled: true }]);
    invalidatePackAssetRegistry();
    await loadBrandAssets(['chassis-huawei-ma5800-x2'], nodeFetch);
    expect(fetched).toContain(manifest.assets['chassis-huawei-ma5800-x2'].body);
    expect(getVisualChassis('chassis-huawei-ma5800-x2')).toBeDefined();
    list.mockRestore();
    invalidatePackAssetRegistry();
  });
  it('loads core parts without fetching any brand device, then only the requested SKU', async () => {
    fetched.length = 0;
    await loadBootAssets(nodeFetch);
    expect(fetched.some((url) => url.includes('/brands/') || url.includes('/chassis-'))).toBe(false);
    await loadBrandAssets(['chassis-mikrotik-rb5009-k79'], nodeFetch);
    expect(fetched.filter((url) => url.includes('/brands/'))).toEqual([
      '/3d/brands/mikrotik/rb5009ug-s-in.glb',
    ]);
    const bodyOnly = getVisualChassis('chassis-mikrotik-rb5009-k79')!;
    expect(new THREE.Box3().setFromObject(bodyOnly).getSize(new THREE.Vector3()).x).toBeCloseTo(0.220, 3);
    await loadBrandAssets(
      ['chassis-mikrotik-rb5009-k79'], nodeFetch,
      new Set(['chassis-mikrotik-rb5009-k79']),
    );
    expect(fetched.filter((url) => url.includes('/brands/'))).toEqual([
      '/3d/brands/mikrotik/rb5009ug-s-in.glb',
      '/3d/brands/mikrotik/k79-rackmount.glb',
    ]);
    const scene = getVisualChassis('chassis-mikrotik-rb5009-k79')!;
    expect(scene).toBeDefined();
    const desktopAfterMount = getVisualChassis('chassis-mikrotik-rb5009-k79', false)!;
    expect(desktopAfterMount.getObjectByName('k79-left-ear')).toBeUndefined();
    expect(new THREE.Box3().setFromObject(desktopAfterMount).getSize(new THREE.Vector3()).x).toBeCloseTo(0.220, 3);
    const size = new THREE.Box3().setFromObject(scene).getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(0.4826, 3);
    expect(size.y).toBeCloseTo(0.04445, 3);
    // R1 rollout: the data-driven RB5009 is one merged shell/face/detail/logo set (no per-part meshes).
    const caseMesh = scene.getObjectByName('rb5009-shell') as THREE.Mesh;
    const caseSize = new THREE.Box3().setFromObject(caseMesh).getSize(new THREE.Vector3());
    expect(caseSize.x).toBeCloseTo(0.220, 3);
    expect(new THREE.Box3().setFromObject(desktopAfterMount).getSize(new THREE.Vector3()).z).toBeCloseTo(0.125, 3);
    const names: string[] = [];
    const materials = new Set<string>();
    scene.traverse((obj) => {
      if (obj instanceof THREE.Mesh) {
        names.push(obj.name);
        for (const mat of Array.isArray(obj.material) ? obj.material : [obj.material]) materials.add(mat.name);
      }
    });
    expect(names).toEqual(expect.arrayContaining(['rb5009-shell', 'rb5009-face', 'rb5009-detail', ...(HAS_LOGOS ? ['logo'] : [])]));
    expect(names).toContain('k79-left-ear');
    expect(names).toContain('k79-right-ear');
    const ear = scene.getObjectByName('k79-left-ear') as THREE.Mesh;
    const ray = new THREE.Raycaster(new THREE.Vector3(-0.229, 0.015, 0.1),
      new THREE.Vector3(0, 0, -1));
    expect(ray.intersectObject(ear).length).toBe(0); // punched rack slot
    ray.set(new THREE.Vector3(-0.200, 0, 0.1), new THREE.Vector3(0, 0, -1));
    expect(ray.intersectObject(ear).length).toBeGreaterThan(0);
    // Real K-79 kit: 1U sheet-metal brackets, EIA-310 slots 15.875 mm off centre, anchors for device + ears.
    const earBox = new THREE.Box3().setFromObject(ear).getSize(new THREE.Vector3());
    expect(earBox.y).toBeCloseTo(0.04445, 3);
    expect(earBox.x).toBeCloseTo(0.1313, 3);
    for (const name of ['mount_device', 'ear_l', 'ear_r']) expect(scene.getObjectByName(name)).toBeDefined();
    expect(scene.getObjectByName('ear_r')!.userData.slot_z_mm).toBeCloseTo(15.875, 3);
    expect(materials.size).toBeGreaterThanOrEqual(4);
  });
  it('keeps optional brand failures out of the critical scene load', async () => {
    let attempts = 0;
    const missing = async () => { attempts++; throw new Error('404'); };
    await expect(loadBrandAssets(['chassis-mikrotik-crs328'], missing)).resolves.toBeUndefined();
    await loadBrandAssets(['chassis-mikrotik-crs328'], missing);
    expect(attempts).toBe(1);
  });
});

describe('chassisFamilyForType (RC4 F14: C9300 "3D preview unavailable")', () => {
  it('falls back to the bundled family when the catalog entry has no pack-scoped chassis_asset', () => {
    expect(chassisFamilyForType({ id: 'switches:cisco-c9300-48p-access', chassis_asset: null })).toBe('chassis-cisco-c9300-48p-nm8x');
    expect(chassisFamilyForType({ id: 'x:y', chassis_asset: 'x:y' })).toBe('x:y');
    expect(chassisFamilyForType({ id: 'custom:unknown' })).toBeUndefined();
  });
});

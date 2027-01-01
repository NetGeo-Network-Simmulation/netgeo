import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';
import { devicePacksApi } from '@/api/client';
import { emptyModuleFor, getModuleAsset, loadModuleAssets, moduleAnchor, MODULE_ASSET_URLS, resetPackModuleUrls } from './moduleAssets';

describe('OLT board assets', () => {
  it('maps default boards, empty slots and slot anchors', () => {
    expect(MODULE_ASSET_URLS.H901GPHF).toBe('/3d/modules/h901gphf.glb');
    expect(MODULE_ASSET_URLS['ZTE-C620-GPON16']).toBe('/3d/modules/zte-c620-gpon16.glb');
    expect(MODULE_ASSET_URLS['FWLT-C']).toBe('/3d/modules/fwlt-c.glb');
    expect(MODULE_ASSET_URLS.XG801).toBe('/3d/modules/xg801.glb');
    expect(moduleAnchor('svc1')).toBe('slot_svc1');
    expect(moduleAnchor('psu2')).toBe('psu_bay_2');
    expect(emptyModuleFor('chassis-huawei-ma5800-x7', 'svc3')).toBe('MA5800-X7-BLANK');
    expect(emptyModuleFor('chassis-zte-zxa10-c620', 'ctl2')).toBe('C620-BLANK');
    expect(emptyModuleFor('chassis-vsol-v5600x7', 'svc3')).toBe('V5600X7-BLANK');
    expect(emptyModuleFor('chassis-raisecom-iscom6860', 'svc2')).toBe('ISCOM6860-BLANK-SVC');
    expect(emptyModuleFor('chassis-raisecom-iscom6860', 'smc2')).toBe('ISCOM6860-BLANK-SMC');
    expect(emptyModuleFor('chassis-cisco-c9500-32c', 'psu2')).toBe('BLANK-760X340'); // any other bay gets a cover of its size
    expect(emptyModuleFor('chassis-cisco-c9500-32c', 'nosuch')).toBeUndefined();
    expect(emptyModuleFor('chassis-nokia-lightspan-fx16', 'lt16')).toBe('LIGHTSPAN-FX16-BLANK');
  });
});

describe('server and storage PSU assets', () => {
  it('maps representative CRPS modules to generated GLBs', () => {
    expect(MODULE_ASSET_URLS['DELL-R760-PSU-700W-TI-HLAC']).toBe('/3d/modules/dell-r760-psu-700w-ti-hlac.glb');
    expect(MODULE_ASSET_URLS['LENOVO-SR650V4-CRPS-3200W-TI']).toBe('/3d/modules/lenovo-sr650v4-crps-3200w-ti.glb');
    expect(MODULE_ASSET_URLS['03GH925']).toBe('/3d/modules/03gh925.glb');
    expect(MODULE_ASSET_URLS['NETAPP-AFF-A90-PSU-DC']).toBe('/3d/modules/netapp-aff-a90-psu-dc.glb');
  });
});

describe('IND2 FRU assets', () => {
  it('maps the MX301 and FortiGate 900G pack PSU and fan parts to generated GLBs', () => {
    expect(MODULE_ASSET_URLS['JPSU-850W-AC-AFO']).toBe('/3d/modules/jpsu-850w-ac-afo.glb');
    expect(MODULE_ASSET_URLS['JPSU-850W-DC-AFO']).toBe('/3d/modules/jpsu-850w-dc-afo.glb');
    expect(MODULE_ASSET_URLS['JPSU-850W-HV-AFO']).toBe('/3d/modules/jpsu-850w-hv-afo.glb');
    expect(MODULE_ASSET_URLS['JNP-FAN3-1RU']).toBe('/3d/modules/jnp-fan3-1ru.glb');
    expect(MODULE_ASSET_URLS['SP-FG400F-PS']).toBe('/3d/modules/sp-fg400f-ps.glb');
    expect(MODULE_ASSET_URLS['SP-FG400F-DC-PS']).toBe('/3d/modules/sp-fg400f-dc-ps.glb');
  });
});

describe('Netgear M4300 FRU assets', () => {
  it('maps the pack PSU and fan parts to generated GLBs', () => {
    expect(MODULE_ASSET_URLS['APS550W']).toBe('/3d/modules/aps550w.glb');
    expect(MODULE_ASSET_URLS['APS1000W']).toBe('/3d/modules/aps1000w.glb');
  });
});

describe('RUCKUS ICX FRU assets', () => {
  it('maps the pack PSU and fan parts to generated GLBs', () => {
    expect(MODULE_ASSET_URLS['RPS19-E']).toBe('/3d/modules/rps19-e.glb');
    expect(MODULE_ASSET_URLS['RPS19DC-I']).toBe('/3d/modules/rps19dc-i.glb');
    expect(MODULE_ASSET_URLS['ICX-FAN12-E']).toBe('/3d/modules/icx-fan12-e.glb');
    expect(MODULE_ASSET_URLS['ICX-FAN12-I']).toBe('/3d/modules/icx-fan12-i.glb');
  });
});

describe('H3C S6530X FRU assets', () => {
  it('maps the pack PSU and fan parts to generated GLBs', () => {
    expect(MODULE_ASSET_URLS['PSR250-12A']).toBe('/3d/modules/psr250-12a.glb');
    expect(MODULE_ASSET_URLS['PSR450-12D']).toBe('/3d/modules/psr450-12d.glb');
    expect(MODULE_ASSET_URLS['LSPM1FANSA-SN']).toBe('/3d/modules/lspm1fansa-sn.glb');
  });
});

describe('FS S5860 FRU assets', () => {
  it('maps the pack PSU and fan parts to generated GLBs', () => {
    expect(MODULE_ASSET_URLS['PSM-C550WAC']).toBe('/3d/modules/psm-c550wac.glb');
    expect(MODULE_ASSET_URLS['FS-S5860-48SC-FAN']).toBe('/3d/modules/fs-s5860-48sc-fan.glb');
  });
});

describe('Moxa MDS-G4028 FRU assets', () => {
  it('maps the pack PSU and fan parts to generated GLBs', () => {
    expect(MODULE_ASSET_URLS['PWR-HV-P48-A']).toBe('/3d/modules/pwr-hv-p48-a.glb');
    expect(MODULE_ASSET_URLS['PWR-LV-P48-A']).toBe('/3d/modules/pwr-lv-p48-a.glb');
    expect(MODULE_ASSET_URLS['PWR-HV-NP']).toBe('/3d/modules/pwr-hv-np.glb');
    expect(MODULE_ASSET_URLS['PWR-LV-NP']).toBe('/3d/modules/pwr-lv-np.glb');
  });
});

describe('Extreme SLX 9740 FRU assets', () => {
  const cases = [
    ['XN-ACPWR-1600W-F', 'xn-acpwr-1600w-f.glb', 0.0863, 0.0401, 0.240],
    ['XN-ACPWR-1600W-R', 'xn-acpwr-1600w-r.glb', 0.0863, 0.0401, 0.240],
    ['XN-DCPWR-1600W-F', 'xn-dcpwr-1600w-f.glb', 0.0863, 0.0401, 0.255],
    ['XN-FAN-003-F', 'xn-fan-003-f.glb', 0.0401, 0.0401, 0.1399],
    ['XN-FAN-003-R', 'xn-fan-003-r.glb', 0.0401, 0.0401, 0.1399],
  ] as const;

  it.each(cases)('maps %s and keeps its exact published envelope', async (part, filename, w, h, d) => {
    expect(MODULE_ASSET_URLS[part]).toBe(`/3d/modules/${filename}`);
    const file = path.resolve(__dirname, `../../../public/3d/modules/${filename}`);
    const buf = await readFile(file);
    const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
    const gltf = await loader.parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '');
    const size = new THREE.Box3().setFromObject(gltf.scene).getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(w, 3);
    expect(size.y).toBeCloseTo(h, 3);
    expect(size.z).toBeCloseTo(d, 3);
  });
});

describe('Cisco Catalyst 9300 exact FRU assets', () => {
  const cases = [
    ['PWR-C1-715WAC-P', 'pwr-c1-715wac-p.glb', 0.08255, 0.0401, 0.3099],
    ['PWR-C1-715WAC', 'pwr-c1-715wac.glb', 0.08255, 0.0401, 0.3099],
    ['PWR-C1-1100WAC-P', 'pwr-c1-1100wac-p.glb', 0.08255, 0.0401, 0.3482],
    ['PWR-C1-1900WAC-P', 'pwr-c1-1900wac-p.glb', 0.08255, 0.0401, 0.3482],
    ['PWR-C1-715WDC', 'pwr-c1-715wdc.glb', 0.08255, 0.0401, 0.3099],
    ['FAN-T2', 'fan-t2.glb', 0.0439, 0.0411, 0.1076],
  ] as const;

  it.each(cases)('maps %s and keeps its Cisco-published envelope', async (part, filename, w, h, d) => {
    expect(MODULE_ASSET_URLS[part]).toBe(`/3d/modules/${filename}`);
    const file = path.resolve(__dirname, `../../../public/3d/modules/${filename}`);
    const buf = await readFile(file);
    const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
    const gltf = await loader.parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '');
    const size = new THREE.Box3().setFromObject(gltf.scene).getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(w, 3);
    expect(size.y).toBeCloseTo(h, 3);
    expect(size.z).toBeCloseTo(d, 3);
  });
});

describe('Cisco Catalyst 9300 stacking cable assets', () => {
  it('maps every published stock length to its dedicated GLB', () => {
    expect(MODULE_ASSET_URLS['STACK-T1-50CM']).toBe('/3d/modules/stack-t1-50cm.glb');
    expect(MODULE_ASSET_URLS['STACK-T1-1M']).toBe('/3d/modules/stack-t1-1m.glb');
    expect(MODULE_ASSET_URLS['STACK-T1-3M']).toBe('/3d/modules/stack-t1-3m.glb');
    expect(MODULE_ASSET_URLS['CAB-SPWR-30CM']).toBe('/3d/modules/cab-spwr-30cm.glb');
    expect(MODULE_ASSET_URLS['CAB-SPWR-150CM']).toBe('/3d/modules/cab-spwr-150cm.glb');
  });

  it.each([
    ['STACK-T1-1M', 'stack-t1-1m.glb', .132],
    ['STACK-T1-3M', 'stack-t1-3m.glb', .182],
  ] as const)('loads %s as a compact coil no tighter than Cisco permits', async (part, filename, minimumDiameter) => {
    const file = path.resolve(__dirname, `../../../public/3d/modules/${filename}`);
    const buf = await readFile(file);
    const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
    const gltf = await loader.parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '');
    const size = new THREE.Box3().setFromObject(gltf.scene).getSize(new THREE.Vector3());
    let meshes = 0;
    gltf.scene.traverse((object) => { if ((object as THREE.Mesh).isMesh) meshes += 1; });
    expect(MODULE_ASSET_URLS[part]).toBe(`/3d/modules/${filename}`);
    expect(size.y).toBeGreaterThanOrEqual(minimumDiameter);
    expect(size.x).toBeLessThan(.5);
    expect(meshes).toBe(7);
  });
});

describe('MikroTik S+RJ10 copper transceiver asset', () => {
  it('maps the exact SKU and keeps its compact dedicated service envelope', async () => {
    expect(MODULE_ASSET_URLS['S+RJ10']).toBe('/3d/modules/mikrotik-splusrj10.glb');
    const file = path.resolve(__dirname, '../../../public/3d/modules/mikrotik-splusrj10.glb');
    const buf = await readFile(file);
    const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
    const gltf = await loader.parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '');
    const size = new THREE.Box3().setFromObject(gltf.scene).getSize(new THREE.Vector3());
    let meshes = 0;
    let triangles = 0;
    gltf.scene.traverse((object) => {
      if (!(object as THREE.Mesh).isMesh) return;
      const mesh = object as THREE.Mesh;
      meshes += 1;
      const geometry = mesh.geometry;
      const position = geometry.attributes.position;
      expect(position).toBeDefined();
      triangles += geometry.index ? geometry.index.count / 3 : position!.count / 3;
    });
    expect(size.x).toBeCloseTo(0.0155, 4);
    expect(size.y).toBeCloseTo(0.0143, 4);
    expect(size.z).toBeCloseTo(0.0655, 4);
    expect(meshes).toBe(2);
    expect(triangles).toBe(208);
  });
});

describe('MikroTik UP1302C-12 internal PSU asset', () => {
  it('maps the exact SKU and keeps the MikroTik-published envelope', async () => {
    expect(MODULE_ASSET_URLS['UP1302C-12']).toBe('/3d/modules/up1302c-12.glb');
    const file = path.resolve(__dirname, '../../../public/3d/modules/up1302c-12.glb');
    const buf = await readFile(file);
    const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
    const gltf = await loader.parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '');
    const size = new THREE.Box3().setFromObject(gltf.scene).getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(0.055, 3);
    expect(size.y).toBeCloseTo(0.034, 3);
    expect(size.z).toBeCloseTo(0.106, 3);
  });
});

describe('ALE OS6560-BP-PX hot-swap PSU asset', () => {
  it('maps the exact SKU and keeps the ALE-published H x W x L envelope', async () => {
    expect(MODULE_ASSET_URLS['OS6560-BP-PX']).toBe('/3d/modules/os6560-bp-px.glb');
    const file = path.resolve(__dirname, '../../../public/3d/modules/os6560-bp-px.glb');
    const buf = await readFile(file);
    const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
    const gltf = await loader.parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '');
    const size = new THREE.Box3().setFromObject(gltf.scene).getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(0.073, 3);
    expect(size.y).toBeCloseTo(0.040, 3);
    expect(size.z).toBeCloseTo(0.185, 3);
  });
});

describe('Juniper JPSU-1600-C-AC-AFO hot-swap PSU asset', () => {
  it('maps the exact SKU and keeps the Juniper-published W x H x D envelope', async () => {
    expect(MODULE_ASSET_URLS['JPSU-1600-C-AC-AFO']).toBe('/3d/modules/jpsu-1600-c-ac-afo.glb');
    const file = path.resolve(__dirname, '../../../public/3d/modules/jpsu-1600-c-ac-afo.glb');
    const buf = await readFile(file);
    const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
    const gltf = await loader.parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '');
    const size = new THREE.Box3().setFromObject(gltf.scene).getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(0.083, 3);
    expect(size.y).toBeCloseTo(0.0404, 3);
    expect(size.z).toBeCloseTo(0.2256, 3);
  });
});

describe('Juniper EX4400 extension-module SKU assets', () => {
  const cases = [
    ['EX4400-EM-4S', 'ex4400-em-4s.glb', 914],
    ['EX4400-EM-4Y', 'ex4400-em-4y.glb', 914],
    ['EX4400-EM-1C', 'ex4400-em-1c.glb', 556],
  ] as const;

  it.each(cases)('maps %s to its dedicated host-fitting GLB', async (part, filename, expectedTriangles) => {
    expect(MODULE_ASSET_URLS[part]).toBe(`/3d/modules/${filename}`);
    const file = path.resolve(__dirname, `../../../public/3d/modules/${filename}`);
    const buf = await readFile(file);
    const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
    const gltf = await loader.parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '');
    const size = new THREE.Box3().setFromObject(gltf.scene).getSize(new THREE.Vector3());
    let meshes = 0;
    let triangles = 0;
    gltf.scene.traverse((object) => {
      if (!(object as THREE.Mesh).isMesh) return;
      const geometry = (object as THREE.Mesh).geometry;
      meshes += 1;
      const position = geometry.attributes.position;
      expect(position).toBeDefined();
      triangles += geometry.index ? geometry.index.count / 3 : position!.count / 3;
    });
    expect(size.x).toBeCloseTo(0.074, 4);
    expect(size.y).toBeCloseTo(0.032, 4);
    expect(size.z).toBeCloseTo(0.0551, 4);
    expect(meshes).toBe(2);
    expect(triangles).toBe(expectedTriangles);
  });
});

describe('Raisecom ISCOM6860 exact chassis FRU assets', () => {
  const cases = [
    ['ISCOM6800-SMCA', 'iscom6800-smca.glb', 0.392, 0.025, 0.222],
    ['ISCOM6800-GP16', 'iscom6800-gp16.glb', 0.392, 0.0225, 0.222],
    ['ISCOM6800-XP2A', 'iscom6800-xp2a.glb', 0.195, 0.025, 0.222],
    ['RPD2151-48S48', 'rpd2151-48s48.glb', 0.097, 0.025, 0.222],
    ['ISCOM6860-10-FANS381', 'iscom6860-10-fans381.glb', 0.0368, 0.2643, 0.216],
  ] as const;

  it.each(cases)('maps %s and keeps its Raisecom-published envelope', async (part, filename, w, h, d) => {
    expect(MODULE_ASSET_URLS[part]).toBe(`/3d/modules/${filename}`);
    const file = path.resolve(__dirname, `../../../public/3d/modules/${filename}`);
    const buf = await readFile(file);
    const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
    const gltf = await loader.parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '');
    const size = new THREE.Box3().setFromObject(gltf.scene).getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(w, 3);
    expect(size.y).toBeCloseTo(h, 3);
    expect(size.z).toBeCloseTo(d, 3);
  });
});

describe('ZTE ZXR10 9900 exact hot-swap FRU assets', () => {
  const cases = [
    ['9900ACPWA', '9900acpwa.glb', 0.102, 0.042, 0.4509],
    ['9900DCPWA', '9900dcpwa.glb', 0.1913, 0.042, 0.1747],
    ['9900FANB', '9900fanb.glb', 0.0844, 0.0844, 0.2336],
  ] as const;

  it.each(cases)('maps %s and keeps its ZTE-published envelope', async (part, filename, w, h, d) => {
    expect(MODULE_ASSET_URLS[part]).toBe(`/3d/modules/${filename}`);
    const file = path.resolve(__dirname, `../../../public/3d/modules/${filename}`);
    const buf = await readFile(file);
    const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
    const gltf = await loader.parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '');
    const size = new THREE.Box3().setFromObject(gltf.scene).getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(w, 3);
    expect(size.y).toBeCloseTo(h, 3);
    expect(size.z).toBeCloseTo(d, 3);
  });
});

describe('Lenovo 4XC7A08235 OCP NIC 3.0 SFF envelope asset', () => {
  it('maps the part and keeps the OCP-published 76 x 13.5 x 115 mm form-factor envelope', async () => {
    expect(MODULE_ASSET_URLS['4XC7A08235']).toBe('/3d/modules/4xc7a08235.glb');
    const buf = await readFile(path.resolve(__dirname, '../../../public/3d/modules/4xc7a08235.glb'));
    const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
    const gltf = await loader.parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '');
    const size = new THREE.Box3().setFromObject(gltf.scene).getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(0.076, 3);
    expect(size.y).toBeCloseTo(0.0135, 3);
    expect(size.z).toBeCloseTo(0.115, 3);
  });
});

describe('power pack module assets', () => {
  it('maps EBMs, rectifiers and network cards and anchors them on their slots', () => {
    expect(MODULE_ASSET_URLS['GXT5-EBC72VRT2U']).toBe('/3d/modules/gxt5-ebc72vrt2u.glb');
    expect(MODULE_ASSET_URLS['SRT192RMBP']).toBe('/3d/modules/srt192rmbp.glb');
    expect(MODULE_ASSET_URLS['BP72V60ART2U']).toBe('/3d/modules/bp72v60art2u.glb');
    expect(MODULE_ASSET_URLS['BPE72V60ART2U']).toBe('/3d/modules/bpe72v60art2u.glb');
    expect(MODULE_ASSET_URLS['R48-3500e']).toBe('/3d/modules/r48-3500e.glb');
    expect(MODULE_ASSET_URLS['R48-3500e3']).toBe('/3d/modules/r48-3500e3.glb');
    expect(MODULE_ASSET_URLS['R48-3500E4']).toBe('/3d/modules/r48-3500e4.glb');
    expect(MODULE_ASSET_URLS['R48-3000E3B']).toBe('/3d/modules/r48-3000e3b.glb');
    expect(MODULE_ASSET_URLS['I230-1200']).toBe('/3d/modules/i230-1200.glb');
    expect(MODULE_ASSET_URLS['AP9641']).toBe('/3d/modules/ap9641.glb');
    expect(MODULE_ASSET_URLS['RDU120']).toBe('/3d/modules/rdu120.glb');
    expect(MODULE_ASSET_URLS['RMCARD205']).toBe('/3d/modules/rmcard205.glb');
    expect(MODULE_ASSET_URLS['02312TMX']).toBe('/3d/modules/02312tmx.glb');
    expect(MODULE_ASSET_URLS['3915102002-S']).toBe('/3d/modules/3915102002-s.glb');
    expect(moduleAnchor('ebm3')).toBe('slot_ebm3');
    expect(moduleAnchor('rect5')).toBe('slot_rect5');
    expect(moduleAnchor('card1')).toBe('slot_card1');
  });

  it('keeps the Huawei 02312TMX GLB inside its exact published envelope', async () => {
    const file = path.resolve(__dirname, '../../../public/3d/modules/02312tmx.glb');
    const buf = await readFile(file);
    const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
    const gltf = await loader.parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '');
    const size = new THREE.Box3().setFromObject(gltf.scene).getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(0.442, 3);
    expect(size.y).toBeCloseTo(0.086, 3);
    expect(size.z).toBeCloseTo(0.620, 3);
  });

  it('keeps the Delta 3915102002-S GLB inside its exact-SKU envelope', async () => {
    const file = path.resolve(__dirname, '../../../public/3d/modules/3915102002-s.glb');
    const buf = await readFile(file);
    const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
    const gltf = await loader.parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), '');
    const size = new THREE.Box3().setFromObject(gltf.scene).getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(0.445, 3);
    expect(size.y).toBeCloseTo(0.088, 3);
    expect(size.z).toBeCloseTo(0.576, 3);
  });
});

describe('pack module assets (server lookup)', () => {
  const glb = async (url: string) => {
    const file = path.resolve(__dirname, '../../../public/3d/modules/fan-t2.glb');
    const buf = await readFile(file);
    calls.push(url);
    return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
  };
  const calls: string[] = [];
  beforeEach(() => { calls.length = 0; resetPackModuleUrls(); });
  afterEach(() => vi.restoreAllMocks());

  it('asks /device-packs/module-assets only for parts missing from the static map', async () => {
    const lookup = vi.spyOn(devicePacksApi, 'moduleAssets').mockResolvedValue({ 'PACK-ONLY-FAN': '/api/device-packs/acme/assets/modules/fan.glb' });

    await loadModuleAssets(['FAN-T2'], glb);
    expect(lookup).not.toHaveBeenCalled();
    expect(calls).toEqual(['/3d/modules/fan-t2.glb']);

    await loadModuleAssets(['PACK-ONLY-FAN', 'NO-GLB-ANYWHERE'], glb);
    expect(lookup).toHaveBeenCalledTimes(1);
    expect(calls).toContain('/api/device-packs/acme/assets/modules/fan.glb');
    expect(getModuleAsset('PACK-ONLY-FAN')).toBeDefined();
    expect(getModuleAsset('NO-GLB-ANYWHERE')).toBeUndefined();
  });

  it('prefers the static map when both know a part, and survives a failed lookup', async () => {
    const lookup = vi.spyOn(devicePacksApi, 'moduleAssets').mockRejectedValue({ status: 500, message: 'down' });
    await expect(loadModuleAssets(['PWR-C1-715WAC', 'STILL-MISSING'], glb)).resolves.toBeUndefined();
    expect(lookup).toHaveBeenCalledTimes(1);
    expect(calls).toEqual(['/3d/modules/pwr-c1-715wac.glb']);
  });
});

describe('VB-4 transceiver and power-module assets', () => {
  it('maps every PN of a form factor to one MSA-outline GLB', () => {
    expect(MODULE_ASSET_URLS['GLC-SX-MMD']).toBe('/3d/modules/xcvr-sfp-lc-mm.glb'); // 850 nm: beige bail
    expect(MODULE_ASSET_URLS['SFP-10G-SR-S']).toBe(MODULE_ASSET_URLS['GLC-SX-MMD']);
    expect(MODULE_ASSET_URLS['SFP-25G-SR-S']).toBe(MODULE_ASSET_URLS['GLC-SX-MMD']);
    expect(MODULE_ASSET_URLS['SFP-H10GB-CU1M']).toBe('/3d/modules/xcvr-sfp-dac.glb');
    expect(MODULE_ASSET_URLS['QSFP-100G-LR4-S']).toBe('/3d/modules/xcvr-qsfp-lc.glb');
    expect(MODULE_ASSET_URLS['QSFP-100G-SR4-S']).toBe('/3d/modules/xcvr-qsfp-mpo.glb');
    expect(MODULE_ASSET_URLS['XQ+DA0001']).toBe('/3d/modules/xcvr-qsfp-dac.glb');
    expect(MODULE_ASSET_URLS['9PXEBM72RT2U']).toBe('/3d/modules/9pxebm72rt2u.glb');
    expect(MODULE_ASSET_URLS['9PXEBM72RT']).toBe('/3d/modules/9pxebm72rt.glb');
    expect(MODULE_ASSET_URLS['DPR-2900B-48']).toBe('/3d/modules/dpr-2900b-48.glb');
    expect(MODULE_ASSET_URLS['NETWORK-M3']).toBe('/3d/modules/network-m3.glb');
  });
});

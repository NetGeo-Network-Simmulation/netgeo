import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';

export const MODULE_ASSET_URLS: Readonly<Record<string, string>> = {
  'PWR-C1-715WAC-P': '/3d/modules/pwr-c1-715wac-p.glb',
  'PWR-C1-715WAC': '/3d/modules/pwr-c1-715wac.glb',
  'PWR-C1-1100WAC-P': '/3d/modules/pwr-c1-1100wac-p.glb',
  'PWR-C1-1100WAC': '/3d/modules/pwr-c1-1100wac.glb',
  'PWR-C1-BLANK': '/3d/modules/pwr-c1-blank.glb',
  'FAN-T2': '/3d/modules/fan-t2.glb',
  'JPSU-650W-AC-AO': '/3d/modules/jpsu-650w-ac-ao.glb',
  'JPSU-650W-DC-AFO': '/3d/modules/jpsu-650w-dc-afo.glb',
  'JNP-PWR-BLNK-1': '/3d/modules/jnp-pwr-blnk-1.glb',
  'JNP-FAN-1RU': '/3d/modules/jnp-fan-1ru.glb',
  'PWR-500AC-F': '/3d/modules/pwr-500ac-f.glb',
  'PWR-500AC-R': '/3d/modules/pwr-500ac-r.glb',
  'PWR-500-DC-F': '/3d/modules/pwr-500-dc-f.glb',
  'PWR-500-DC-R': '/3d/modules/pwr-500-dc-r.glb',
  'FAN-7000H-F': '/3d/modules/fan-7000h-f.glb',
  'FAN-7000H-R': '/3d/modules/fan-7000h-r.glb',
  'PWR-511-AC-RED': '/3d/modules/pwr-511-ac-red.glb',
  'PWR-511-AC-BLUE': '/3d/modules/pwr-511-ac-blue.glb',
  'PWR-511-DC-RED': '/3d/modules/pwr-511-dc-red.glb',
  'PWR-511-DC-BLUE': '/3d/modules/pwr-511-dc-blue.glb',
  'FAN-7011M-F': '/3d/modules/fan-7011m-f.glb',
  'FAN-7011M-R': '/3d/modules/fan-7011m-r.glb',
  'H901PILA': '/3d/modules/h901pila.glb',
  'H902PILA': '/3d/modules/h902pila.glb',
  'CR5B2PWRAC01': '/3d/modules/cr5b2pwrac01.glb',
  'CR5B2PWRDC01': '/3d/modules/cr5b2pwrdc01.glb',
  'PAN-PA3400-PSU-AC-450W': '/3d/modules/pan-pa3400-psu-ac-450w.glb',
  'PAN-PA3400-PSU-DC-450W': '/3d/modules/pan-pa3400-psu-dc-450w.glb',
  'PAN-PA-5500-PWR-2700-AC': '/3d/modules/pan-pa-5500-pwr-2700-ac.glb',
  'PAN-PA-5500-PWR-2000-DC': '/3d/modules/pan-pa-5500-pwr-2000-dc.glb',
  'PAN-PA-FAN-2RU-A': '/3d/modules/pan-pa-fan-2ru-a.glb',
  'A9K-24X10GE-1G-SE': '/3d/modules/a9k-24x10ge-1g-se.glb',
  'A9K-4X100GE-QSFP28': '/3d/modules/a9k-4x100ge-qsfp28.glb',
  'A9K-RSP5-SE': '/3d/modules/a9k-rsp5-se.glb',
  'C-NIM-WAN-2X': '/3d/modules/c-nim-wan-2x.glb',
  'C-NIM-WAN-4S': '/3d/modules/c-nim-wan-4s.glb',
  'C-NIM-1M': '/3d/modules/c-nim-1m.glb',
  'C-NIM-8T': '/3d/modules/c-nim-8t.glb',
  'NIM-2T': '/3d/modules/nim-2t.glb',
  'NIM-4T': '/3d/modules/nim-4t.glb',
  'C-NIM-1X': '/3d/modules/c-nim-1x.glb',
  'C9300-NM-4G': '/3d/modules/c9300-nm-4g.glb',
  'C9300-NM-8X': '/3d/modules/c9300-nm-8x.glb',
  'C9300-NM-2Q': '/3d/modules/c9300-nm-2q.glb',
  'C9300-NM-2Y': '/3d/modules/c9300-nm-2y.glb',
  'C9300-NM-BLANK': '/3d/modules/c9300-nm-blank.glb',
};

const cache = new Map<string, THREE.Group>();
const inflight = new Map<string, Promise<void>>();

export function emptyModuleFor(chassis: string | undefined, slotId: string): string | undefined {
  if (!slotId.startsWith('psu')) return undefined;
  if (chassis === 'chassis-cisco-c9300-48p-nm8x') return 'PWR-C1-BLANK';
  if (chassis === 'chassis-juniper-mx204') return 'JNP-PWR-BLNK-1';
  return undefined;
}

export function moduleAnchor(slotId: string): string | undefined {
  const match = /^(psu|fan)(\d+)$/.exec(slotId);
  return match ? `${match[1]}_bay_${match[2]}` : `slot_${slotId}`;
}

export function loadModuleAssets(
  parts: Iterable<string>,
  fetchArrayBuffer: (url: string) => Promise<ArrayBuffer> = async (url) => {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
    return response.arrayBuffer();
  },
): Promise<void> {
  return Promise.all([...new Set(parts)].map((part) => {
    const url = MODULE_ASSET_URLS[part];
    if (!url || cache.has(part)) return Promise.resolve();
    if (!inflight.has(part)) {
      inflight.set(part, (async () => {
        const gltf = await new GLTFLoader().setMeshoptDecoder(MeshoptDecoder)
          .parseAsync(await fetchArrayBuffer(url), '');
        cache.set(part, gltf.scene);
      })().finally(() => { inflight.delete(part); }));
    }
    return inflight.get(part)!;
  })).then(() => undefined);
}

export function getModuleAsset(part: string): THREE.Group | undefined {
  return cache.get(part);
}

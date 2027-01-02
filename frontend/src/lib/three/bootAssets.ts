/**
 * Loader for the Blender-authored assets (tools/blender/build_assets.py ->
 * frontend/public/3d/*.glb): cable-end boots/transceivers (RJ45, LC duplex,
 * SFP LC/DAC/AOC, QSFP DAC/AOC), device-faceplate
 * port cages (sfp/qsfp/rj11), the outdoor NEMA cabinet, and generic tower
 * structures (monopole/lattice — outdoor placement track, Slice 5 + 7),
 * plus verified, Blender-authored MikroTik and Cisco chassis packs.
 * Kept out of rack3d.ts so buildScene() itself never touches the network/
 * filesystem — it stays a pure, synchronous scene builder the rest of the
 * app (and every existing test) can keep calling the way it already does.
 * A host component loads these once and rebuilds the scene after they
 * resolve; buildScene() falls back to its old procedural shape for any
 * family not yet cached (first paint, or a test that never calls
 * loadBootAssets()). The cabinet/tower families (Slice 5/7) have no
 * procedural fallback of their own — outdoor-nema racks keep the generic
 * rack frame and towers simply don't render until cached (Slice 6).
 */
import * as THREE from 'three';
import { upliftScene } from './surfaceDetail';
import { GLTFLoader, type GLTF } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';
import { devicePacksApi, http } from '@/api/client';
import { fetchGlb } from './glbFetch';

export type BootFamily =
  | 'rj45' | 'lc' | 'mpo'
  | 'sfp-lc' | 'sfp-lc-mm' | 'sfp-dac' | 'sfp-rj45'
  | 'qsfp-dac' | 'qsfp-lc' | 'qsfp-mpo' | 'qsfp-mpo-open'
  | 'rj45-hood' | 'qsfp-pull-loop' | 'iec-c13' | 'iec-c19';
/** Rack-PDU outlet tiles and the plugs that fit them, per national standard. */
/** What a -48 V lead ends in. Which one goes where: `DC_END` in rack3d.ts. */
export type TerminalFamily = 'ferrule' | 'lug-two-hole-90' | 'lug-ring' | 'lug-ring-90' | 'lug-ring-small' | 'lug-fork' | 'plug-epc' | 'plug-dc-inline' | 'plug-dc-dsub';
export type MainsFamily = TerminalFamily | 'mcb-bridge' | 'mcb-lever' | 'plug-battery' | 'adapter-wall' | 'plug-dc-barrel' | 'outlet-iec-c13' | 'outlet-iec-c19' | `${'outlet' | 'plug'}-${'cee7' | 'bs1363' | 'nema5' | 'as3112'}`;
export type CageFamily = 'cage-sfp' | 'cage-qsfp' | 'cage-rj11' | 'jack-rj45' | 'jack-lc';
export type EnclosureFamily = 'cabinet-outdoor' | RoomFamily;
/** Free-standing room equipment, front towards +z, origin on the floor. */
export type RoomFamily = 'room-cooler' | 'room-inrow' | 'room-cabinet' | 'room-battery' | 'room-genset-33' | 'room-genset-50' | 'room-genset-900' | 'room-ats' | 'room-ats-630' | 'tray-dropout' | 'wall-entry' | 'wall-conduit' | 'j-hook';
export type StructureFamily = 'tower-monopole' | 'tower-lattice4' | 'tower-lattice3';
export type ChassisFamily =
  | 'chassis-mikrotik-ccr2004'
  | 'chassis-mikrotik-crs317'
  | 'chassis-mikrotik-crs328'
  | 'chassis-mikrotik-rb5009-k79'
  | 'chassis-mikrotik-ccr2116-12g-4splus'
  | 'chassis-mikrotik-hex-rb750gr3'
  | 'chassis-mikrotik-crs326-24s-2q'
  | 'chassis-mikrotik-cap-ax'
  | 'chassis-cisco-asr9006'
  | 'chassis-cisco-c9500-32c'
  | 'chassis-cisco-c9166'
  | 'chassis-juniper-mx204'
  | 'chassis-juniper-qfx5120-48y'
  | 'chassis-forcepoint-n60l'
  | 'chassis-paloalto-pa3410'
  | 'chassis-paloalto-pa5550'
  | 'chassis-fortinet-fg120g'
  | 'chassis-draytek-vigor3912'
  | 'chassis-cisco-c8235-e-g2'
  | 'chassis-arista-7050sx3-48yc8c'
  | 'chassis-arista-7050cx3-32c'
  | 'chassis-watchguard-m395'
  | 'chassis-sonicwall-nsa2800'
  | 'chassis-stormshield-sn2200'
  | 'chassis-checkpoint-quantum-spark-1800'
  | 'chassis-sophos-xgs-3300'
  | 'chassis-barracuda-cloudgen-f400c'
  | 'chassis-hillstone-sg-6000-a2600-in'
  | 'chassis-netgate-8200-max'
  | 'chassis-netberg-aurora615'
  | 'chassis-ruckus-icx8200-48p'
  | 'chassis-mikrotik-ltap-lte7'
  | 'chassis-supermicro-sys-112c-tn'
  | 'chassis-gigabyte-r264-s30-aav1'
  | 'chassis-moxa-mds-g4028-l3-4xgs'
  | 'chassis-h3c-s6530x-48y8c'
  | 'chassis-netapp-aff-a90'
  | 'chassis-ibm-flashsystem-5600'
  | 'chassis-ceragon-ip-50gp'
  | 'chassis-radwin-jet-duo-5ghz'
  | 'chassis-tarana-g2-base-node'
  | 'chassis-mimosa-b6x-backhaul'
  | 'chassis-sangfor-athena-nsf-7500a-i'
  | 'chassis-zte-zxa10-c620'
  | 'chassis-inspur-nf5280g7'
  | 'chassis-qct-d55q-2u'
  | 'chassis-wiwynn-sv328r'
  | 'chassis-dell-r760'
  | 'chassis-zyxel-xgs4600-52f'
  | 'chassis-dlink-dgs-3630-52pc'
  | 'chassis-netgear-m4300-52g-poe-plus'
  | 'chassis-tplink-omada-er8411'
  | 'chassis-lenovo-sr650-v4'
  | 'chassis-pure-flasharray-x70-r5'
  | 'chassis-hitachi-vsp-one-block'
  | 'chassis-ruijie-rg-nbr6215-e'
  | 'chassis-baicells-neutrino430'
  | 'chassis-cisco-c9300-48p-nm8x'
  | 'chassis-huawei-ma5800-x2'
  | 'chassis-huawei-s5735-l48t4s-a-v2'
  | 'chassis-huawei-bbu5900'
  | 'chassis-huawei-ma5800-x7'
  | 'chassis-huawei-ne40e-m2k'
  | 'chassis-huawei-eg8145x6-10'
  | 'chassis-aruba-2930f'
  | 'chassis-ubiquiti-udm-pro'
  | 'chassis-ubiquiti-usw-pro-48'
  | 'chassis-ubiquiti-u6-pro'
  | 'chassis-ubiquiti-u7-pro'
  | 'chassis-nokia-lightspan-fx16'
  | 'chassis-dzs-velocity-v14'
  | 'chassis-iskratel-lumia-t14'
  | 'chassis-raisecom-iscom6860'
  | 'chassis-raisecom-iscom6800e-7'
  | 'chassis-nokia-1830-pss32'
  | 'chassis-zte-f6600p'
  | 'chassis-tplink-omada-sg3428x'
  | 'chassis-alliedtelesis-x230-28gp'
  | 'chassis-fs-s5860-48sc'
  | 'chassis-netberg-aurora830'
  | 'chassis-ruckus-icx7850-32q'
  | 'chassis-draytek-q2200x'
  | 'chassis-watchguard-m695'
  | 'chassis-ruckus-r770'
  | 'chassis-moxa-edr-g9010'
  | 'chassis-ericsson-router6671'
  | 'chassis-edgecore-as7726-32x'
  | 'chassis-cisco-n93180yc-fx3'
  | 'chassis-cisco-n9364d-gx2a'
  | 'chassis-nokia-7220-ixr-d3l'
  | 'chassis-nokia-7750-sr-1se'
  | 'chassis-nvidia-sn5600'
  | 'chassis-ufispace-s9600-72xc'
  | 'chassis-ciena-6500-dwdm'
  | 'chassis-smartoptics-dcp-m-mux'
  | 'chassis-padtec-combiner-10g-odu-xc'
  | 'chassis-ekinops-ekinops360-c200hc'
  | 'chassis-fujitsu-1finity-t310'
  | 'chassis-adtran-fsp3000-cloudconnect-sh1r'
  | 'chassis-adtran-sdx-6320'
  | 'chassis-cambium-xv3-8'
  | 'chassis-fiberhome-sfu-onu'
  | 'chassis-skyworth-gn630v'
  | 'chassis-glcom-gl-x822u-mtk'
  | 'chassis-comtrend-grg-4361'
  | 'chassis-hitron-nova2208'
  | 'chassis-actiontec-xg-99m'
  | 'chassis-vantiva-fxa530z'
  | 'chassis-humax-bgw320-500'
  | 'chassis-ericsson-baseband-6648'
  | 'chassis-benetel-ran650'
  | 'chassis-solid-alliance-nbiu'
  | 'chassis-airspan-airstrand-2200'
  | 'chassis-samsung-mmu-mt6402-48a'
  | 'chassis-mavenir-b12-4t4r-mr44ea'
  | 'chassis-comba-cws-4240-71'
  | 'chassis-grandstream-gwn7660'
  | 'chassis-engenius-ecw230'
  | 'chassis-araknis-an-520-ap-i'
  | 'chassis-hikvision-ds-3wap622e-si'
  | 'chassis-peplink-ap-one-ax'
  | 'chassis-tenda-i27'
  | 'chassis-ericsson-router6678'
  | 'chassis-celestica-ds5000'
  | 'chassis-celestica-es1500-48'
  | 'chassis-fortinet-fg700g'
  | 'chassis-fortinet-fg200g'
  | 'chassis-sonicwall-nssp15700'
  | 'chassis-juniper-mx301'
  | 'chassis-mikrotik-e50ug'
  | 'chassis-paloalto-pa560'
  | 'chassis-fortinet-fg900g'
  | 'chassis-hpe-dl380-gen12'
  | 'chassis-nvidia-dgx-h100'
  | 'chassis-ale-os6560-p48x4'
  | 'chassis-juniper-ex4400-48p'
  | 'chassis-zte-zxr10-5960-4m-hc'
  | 'chassis-zte-zxr10-5960-56qu-hc'
  | 'chassis-zte-zxr10-9904-s'
  | 'chassis-zte-zxr10-9908'
  | 'chassis-bdcom-gp3600-8cgp'
  | 'chassis-cdata-fd1700s'
  | 'chassis-vsol-v5600x7'
  | 'chassis-extreme-slx-9740-40c'
  | 'chassis-cyberpower-pdu81105'
  | 'chassis-delta-dps-2900b-48-3'
  | 'chassis-pylontech-us2000c'
  | 'chassis-huawei-dcdu-12b'
  | 'chassis-eaton-5px1500rtng2'
  | 'chassis-eaton-9px3000irt2u'
  | 'chassis-eaton-9px3000rt'
  | 'chassis-vertiv-geist-vp8886'
  | 'chassis-vertiv-liebert-gxt5-3000irt2uxl'
  | 'chassis-apc-srtl3krm1uic'
  | 'chassis-apc-srt5krmxli'
  | 'chassis-apc-smt3000rmi2uc'
  | 'chassis-cyberpower-ol3000ertxl2u'
  | 'chassis-cyberpower-ol3000rtxl2u'
  | 'chassis-raritan-px4-5161-e7m27'
  | 'chassis-apc-apdu9941'
  | 'chassis-cyberpower-pdu44005'
  | 'chassis-vertiv-netsure-7100-17k5'
  | 'chassis-vertiv-pss4850-23gv'
  | 'chassis-vertiv-netsure-inverter-cassette'
  | 'chassis-delta-modulon-dph-80k'
  | 'chassis-huawei-ups5000-e-120k-fm'
  | 'chassis-panduit-dp246x88tgy'
  | 'chassis-panduit-dp48688tgy'
  | 'chassis-corning-cch-01u'
  | 'chassis-hubersuhner-lisa-1u-right'
  | 'chassis-rittal-pdu-7955-255'
  | 'chassis-panduit-wmpfse'
  | `${string}:${string}`;
export type AssetFamily = MainsFamily | BootFamily | CageFamily | EnclosureFamily | StructureFamily | ChassisFamily;

const URLS: Record<Exclude<AssetFamily, ChassisFamily>, string> = {
  rj45: '/3d/boot-rj45.glb',
  lc: '/3d/boot-lc.glb',
  // No sourced standalone MPO envelope exists in the verified matrix yet.
  // Generic MPO uses rack3d's explicit inferred placeholder and is therefore
  // intentionally omitted from the Blender asset table.
  mpo: '',
  'sfp-lc': '/3d/connector-sfp-lc.glb',
  'sfp-lc-mm': '/3d/connector-sfp-lc-mm.glb',
  'sfp-dac': '/3d/connector-sfp-dac.glb',
  'sfp-rj45': '/3d/connector-sfp-rj45.glb',
  'qsfp-dac': '/3d/connector-qsfp-dac.glb',
  'qsfp-lc': '/3d/connector-qsfp-lc.glb',
  'qsfp-mpo': '/3d/connector-qsfp-mpo.glb',
  'qsfp-mpo-open': '/3d/connector-qsfp-mpo-open.glb',
  'rj45-hood': '/3d/connector-rj45-hood.glb',
  'outlet-iec-c13': '/3d/outlet-iec-c13.glb', 'outlet-iec-c19': '/3d/outlet-iec-c19.glb',
  'plug-battery': '/3d/plug-battery.glb', 'adapter-wall': '/3d/adapter-wall.glb', 'plug-dc-barrel': '/3d/plug-dc-barrel.glb',
  'ferrule': '/3d/ferrule.glb', 'mcb-bridge': '/3d/mcb-bridge.glb', 'mcb-lever': '/3d/mcb-lever.glb', 'lug-two-hole-90': '/3d/lug-two-hole-90.glb', 'lug-ring': '/3d/lug-ring.glb', 'lug-ring-90': '/3d/lug-ring-90.glb', 'lug-ring-small': '/3d/lug-ring-small.glb', 'lug-fork': '/3d/lug-fork.glb', 'plug-epc': '/3d/plug-epc.glb', 'plug-dc-inline': '/3d/plug-dc-inline.glb', 'plug-dc-dsub': '/3d/plug-dc-dsub.glb',
  'outlet-cee7': '/3d/outlet-cee7.glb', 'plug-cee7': '/3d/plug-cee7.glb',
  'outlet-bs1363': '/3d/outlet-bs1363.glb', 'plug-bs1363': '/3d/plug-bs1363.glb',
  'outlet-nema5': '/3d/outlet-nema5.glb', 'plug-nema5': '/3d/plug-nema5.glb',
  'outlet-as3112': '/3d/outlet-as3112.glb', 'plug-as3112': '/3d/plug-as3112.glb',
  'iec-c13': '/3d/connector-iec-c13.glb',
  'iec-c19': '/3d/connector-iec-c19.glb',
  'qsfp-pull-loop': '/3d/connector-qsfp-pull-loop.glb',
  'cage-sfp': '/3d/cage-sfp.glb',
  'cage-qsfp': '/3d/cage-qsfp.glb',
  'cage-rj11': '/3d/cage-rj11.glb',
  'jack-rj45': '/3d/jack-rj45.glb',
  'jack-lc': '/3d/jack-lc.glb',
  'cabinet-outdoor': '/3d/cabinet-outdoor.glb',
  'room-cooler': '/3d/room-cooler.glb', 'room-inrow': '/3d/room-inrow.glb', 'room-cabinet': '/3d/room-cabinet.glb', 'wall-entry': '/3d/wall-entry.glb', 'j-hook': '/3d/j-hook.glb', 'wall-conduit': '/3d/wall-conduit.glb', 'room-genset-33': '/3d/room-genset-33.glb', 'room-genset-50': '/3d/room-genset-50.glb', 'room-genset-900': '/3d/room-genset-900.glb', 'room-battery': '/3d/room-battery.glb', 'room-ats': '/3d/room-ats.glb', 'room-ats-630': '/3d/room-ats-630.glb', 'tray-dropout': '/3d/tray-dropout.glb',
  'tower-monopole': '/3d/tower-monopole.glb',
  'tower-lattice4': '/3d/tower-lattice4.glb',
  'tower-lattice3': '/3d/tower-lattice3.glb',
};

// Brand packs are optional. A Plant mount fetches the shared connector and
// cabinet assets above; only a visible SKU requests its brand GLB below.
const BRAND_URLS: Partial<Record<ChassisFamily, { body: string; rackmountAccessory?: string }>> = {
  'chassis-mikrotik-ccr2004': { body: '/3d/brands/mikrotik/ccr2004-1g-12s-2xs.glb' },
  'chassis-mikrotik-crs317': { body: '/3d/chassis-mikrotik-crs317.glb' },
  'chassis-mikrotik-crs328': { body: '/3d/chassis-mikrotik-crs328.glb' },
  'chassis-mikrotik-rb5009-k79': {
    body: '/3d/brands/mikrotik/rb5009ug-s-in.glb',
    rackmountAccessory: '/3d/brands/mikrotik/k79-rackmount.glb',
  },
  'chassis-mikrotik-crs326-24s-2q': { body: '/3d/brands/mikrotik/crs326-24s-2q.glb' },
  'chassis-mikrotik-cap-ax': { body: '/3d/brands/mikrotik/cap-ax.glb' },
  'chassis-cisco-asr9006': { body: '/3d/brands/cisco/asr9006.glb' },
  'chassis-cisco-c9500-32c': { body: '/3d/brands/cisco/c9500-32c.glb' },
  'chassis-cisco-c9166': { body: '/3d/brands/cisco/c9166.glb' },
  'chassis-juniper-mx204': { body: '/3d/brands/juniper/mx204.glb' },
  'chassis-juniper-qfx5120-48y': { body: '/3d/brands/juniper/qfx5120-48y.glb' },
  'chassis-panduit-dp246x88tgy': { body: '/3d/brands/passive/panduit-dp246x88tgy.glb' },
  'chassis-panduit-dp48688tgy': { body: '/3d/brands/passive/panduit-dp48688tgy.glb' },
  'chassis-corning-cch-01u': { body: '/3d/brands/passive/corning-cch-01u.glb' },
  'chassis-hubersuhner-lisa-1u-right': { body: '/3d/brands/passive/hubersuhner-lisa-1u-right.glb' },
  'chassis-rittal-pdu-7955-255': { body: '/3d/brands/passive/rittal-pdu-7955-255.glb' },
  'chassis-panduit-wmpfse': { body: '/3d/brands/passive/panduit-wmpfse.glb' },
};
/** Families whose GLB is a full visual chassis (own materials, ports, brackets),
 *  kept as a scene in `visualCache`; all others merge into one geometry. */
const VISUAL_CHASSIS: ReadonlySet<ChassisFamily> = new Set<ChassisFamily>([
  'chassis-mikrotik-rb5009-k79', 'chassis-mikrotik-ccr2116-12g-4splus', 'chassis-mikrotik-hex-rb750gr3',
  'chassis-mikrotik-ccr2004', 'chassis-mikrotik-crs326-24s-2q', 'chassis-mikrotik-cap-ax',
  'chassis-cisco-asr9006', 'chassis-cisco-c9500-32c', 'chassis-cisco-c9166',
  'chassis-juniper-mx204', 'chassis-juniper-qfx5120-48y',
  'chassis-cisco-c9300-48p-nm8x', 'chassis-huawei-ma5800-x2', 'chassis-huawei-s5735-l48t4s-a-v2',
  'chassis-huawei-bbu5900', 'chassis-huawei-ma5800-x7', 'chassis-huawei-ne40e-m2k', 'chassis-huawei-eg8145x6-10',
  'chassis-aruba-2930f', 'chassis-ubiquiti-udm-pro', 'chassis-ubiquiti-usw-pro-48', 'chassis-ubiquiti-u6-pro', 'chassis-ubiquiti-u7-pro',
  'chassis-nokia-lightspan-fx16', 'chassis-dzs-velocity-v14', 'chassis-iskratel-lumia-t14', 'chassis-raisecom-iscom6860', 'chassis-raisecom-iscom6800e-7', 'chassis-nokia-1830-pss32',
  'chassis-zte-f6600p',
  'chassis-panduit-dp246x88tgy', 'chassis-panduit-dp48688tgy', 'chassis-corning-cch-01u',
  'chassis-hubersuhner-lisa-1u-right', 'chassis-rittal-pdu-7955-255', 'chassis-panduit-wmpfse',
  'chassis-forcepoint-n60l', 'chassis-supermicro-sys-112c-tn', 'chassis-gigabyte-r264-s30-aav1',
  'chassis-moxa-mds-g4028-l3-4xgs', 'chassis-h3c-s6530x-48y8c',
  'chassis-netapp-aff-a90', 'chassis-ibm-flashsystem-5600',
  'chassis-ceragon-ip-50gp', 'chassis-radwin-jet-duo-5ghz',
  'chassis-tarana-g2-base-node', 'chassis-mimosa-b6x-backhaul',
  'chassis-sangfor-athena-nsf-7500a-i', 'chassis-zte-zxa10-c620',
  'chassis-inspur-nf5280g7', 'chassis-qct-d55q-2u', 'chassis-wiwynn-sv328r',
  'chassis-dell-r760', 'chassis-lenovo-sr650-v4', 'chassis-pure-flasharray-x70-r5', 'chassis-hitachi-vsp-one-block',
  'chassis-tplink-omada-er8411',
  'chassis-netgear-m4300-52g-poe-plus',
  'chassis-dlink-dgs-3630-52pc',
  'chassis-zyxel-xgs4600-52f',
  'chassis-paloalto-pa3410', 'chassis-paloalto-pa5550', 'chassis-fortinet-fg120g',
  'chassis-draytek-vigor3912',
  'chassis-cisco-c8235-e-g2', 'chassis-arista-7050sx3-48yc8c', 'chassis-arista-7050cx3-32c',
  'chassis-watchguard-m395', 'chassis-sonicwall-nsa2800', 'chassis-stormshield-sn2200',
  'chassis-checkpoint-quantum-spark-1800', 'chassis-sophos-xgs-3300',
  'chassis-barracuda-cloudgen-f400c', 'chassis-hillstone-sg-6000-a2600-in', 'chassis-netgate-8200-max',
  'chassis-netberg-aurora615', 'chassis-ruckus-icx8200-48p', 'chassis-mikrotik-ltap-lte7',
  'chassis-ruijie-rg-nbr6215-e', 'chassis-baicells-neutrino430',
  'chassis-tplink-omada-sg3428x', 'chassis-alliedtelesis-x230-28gp', 'chassis-fs-s5860-48sc',
  'chassis-netberg-aurora830', 'chassis-ruckus-icx7850-32q', 'chassis-draytek-q2200x',
  'chassis-watchguard-m695', 'chassis-ruckus-r770', 'chassis-moxa-edr-g9010',
  'chassis-ericsson-router6671',
  'chassis-cisco-n93180yc-fx3', 'chassis-cisco-n9364d-gx2a', 'chassis-nokia-7220-ixr-d3l', 'chassis-nokia-7750-sr-1se',
  'chassis-edgecore-as7726-32x', 'chassis-nvidia-sn5600', 'chassis-ufispace-s9600-72xc',
  'chassis-ciena-6500-dwdm', 'chassis-smartoptics-dcp-m-mux',
  'chassis-padtec-combiner-10g-odu-xc', 'chassis-ekinops-ekinops360-c200hc',
  'chassis-fujitsu-1finity-t310', 'chassis-adtran-fsp3000-cloudconnect-sh1r',
  'chassis-adtran-sdx-6320', 'chassis-cambium-xv3-8',
  'chassis-fiberhome-sfu-onu', 'chassis-skyworth-gn630v', 'chassis-glcom-gl-x822u-mtk',
  'chassis-comtrend-grg-4361', 'chassis-hitron-nova2208', 'chassis-actiontec-xg-99m',
  'chassis-vantiva-fxa530z', 'chassis-humax-bgw320-500', 'chassis-ericsson-baseband-6648',
  'chassis-benetel-ran650', 'chassis-solid-alliance-nbiu', 'chassis-airspan-airstrand-2200',
  'chassis-samsung-mmu-mt6402-48a', 'chassis-mavenir-b12-4t4r-mr44ea', 'chassis-comba-cws-4240-71',
  'chassis-grandstream-gwn7660', 'chassis-engenius-ecw230', 'chassis-araknis-an-520-ap-i',
  'chassis-hikvision-ds-3wap622e-si', 'chassis-peplink-ap-one-ax', 'chassis-tenda-i27',
  'chassis-ericsson-router6678',
  'chassis-celestica-ds5000', 'chassis-celestica-es1500-48',
  'chassis-fortinet-fg700g', 'chassis-fortinet-fg200g', 'chassis-sonicwall-nssp15700',
  'chassis-juniper-mx301', 'chassis-mikrotik-e50ug', 'chassis-paloalto-pa560', 'chassis-fortinet-fg900g', 'chassis-hpe-dl380-gen12', 'chassis-nvidia-dgx-h100',
  // PWR-1 power pack (GLB-PWR)
  'chassis-ale-os6560-p48x4', 'chassis-juniper-ex4400-48p', 'chassis-zte-zxr10-5960-4m-hc', 'chassis-zte-zxr10-5960-56qu-hc', 'chassis-zte-zxr10-9904-s', 'chassis-zte-zxr10-9908', 'chassis-bdcom-gp3600-8cgp', 'chassis-cdata-fd1700s',
  'chassis-vsol-v5600x7', 'chassis-extreme-slx-9740-40c', 'chassis-cyberpower-pdu81105', 'chassis-delta-dps-2900b-48-3', 'chassis-pylontech-us2000c', 'chassis-huawei-dcdu-12b', 'chassis-eaton-5px1500rtng2', 'chassis-eaton-9px3000irt2u', 'chassis-eaton-9px3000rt', 'chassis-vertiv-geist-vp8886',
  'chassis-vertiv-liebert-gxt5-3000irt2uxl',
  'chassis-apc-srtl3krm1uic',
  'chassis-apc-srt5krmxli',
  'chassis-apc-smt3000rmi2uc',
  'chassis-cyberpower-ol3000ertxl2u',
  'chassis-cyberpower-ol3000rtxl2u',
  'chassis-raritan-px4-5161-e7m27',
  'chassis-apc-apdu9941',
  'chassis-cyberpower-pdu44005',
  'chassis-vertiv-netsure-7100-17k5',
  'chassis-vertiv-pss4850-23gv',
  'chassis-vertiv-netsure-inverter-cassette',
  'chassis-delta-modulon-dph-80k',
  'chassis-huawei-ups5000-e-120k-fm',
]);
let packAssetRegistry: Promise<Record<string, { body: string; rackmountAccessory?: string }>> | undefined;
let packAssetRegistryAt = 0;
const dynamicFamilies = new Set<ChassisFamily>();
export function invalidatePackAssetRegistry(): void {
  packAssetRegistry = undefined;
  for (const family of dynamicFamilies) {
    delete cache[family];
    delete visualCache[family];
    delete accessoryCache[family];
    delete mountedVisualCache[family];
    unavailableBrands.delete(family);
  }
  dynamicFamilies.clear();
}
function getPackAssetRegistry() {
  if (!packAssetRegistry) packAssetRegistryAt = Date.now();
  packAssetRegistry ??= devicePacksApi.list().then((packs) => Object.assign({}, ...packs
    .filter((pack) => pack.enabled)
    .map((pack) => pack.assets ?? {}))).catch(() => { packAssetRegistry = undefined; return {}; }); // a failed fetch must not pin every pack GLB to the procedural fallback for the session
  return packAssetRegistry;
}

const CHASSIS_BY_DEVICE_SLUG: Record<string, ChassisFamily> = {
  'panduit-dp246x88tgy': 'chassis-panduit-dp246x88tgy',
  'panduit-dp48688tgy': 'chassis-panduit-dp48688tgy',
  'corning-cch-01u': 'chassis-corning-cch-01u',
  'hubersuhner-lisa-1u-right': 'chassis-hubersuhner-lisa-1u-right',
  'rittal-pdu-7955-255': 'chassis-rittal-pdu-7955-255',
  'mikrotik-ccr2004-1g-12s-2xs': 'chassis-mikrotik-ccr2004',
  'mikrotik-crs317-1g-16splus-rm': 'chassis-mikrotik-crs317',
  'mikrotik-crs328-24p-4splus-rm': 'chassis-mikrotik-crs328',
  'mikrotik-rb5009ug-s-in': 'chassis-mikrotik-rb5009-k79',
  'mikrotik-ccr2116-12g-4splus': 'chassis-mikrotik-ccr2116-12g-4splus',
  'mikrotik-hex-rb750gr3': 'chassis-mikrotik-hex-rb750gr3',
  'mikrotik-crs326-l3': 'chassis-mikrotik-crs326-24s-2q',
  'mikrotik-cap-ax-wifi6': 'chassis-mikrotik-cap-ax',
  'cisco-asr9006-core': 'chassis-cisco-asr9006',
  'cisco-c9500-distribution': 'chassis-cisco-c9500-32c',
  'cisco-c9166-wifi6e': 'chassis-cisco-c9166',
  'juniper-mx204-edge': 'chassis-juniper-mx204',
  'juniper-qfx5120-48y': 'chassis-juniper-qfx5120-48y',
  'forcepoint-n60l': 'chassis-forcepoint-n60l',
  'paloalto-pa3410-ngfw': 'chassis-paloalto-pa3410',
  'paloalto-pa5550-dc-ngfw': 'chassis-paloalto-pa5550',
  'fortinet-fortigate-120g-utm': 'chassis-fortinet-fg120g',
  'draytek-vigor-3912': 'chassis-draytek-vigor3912',
  'cisco-c8235-e-g2-access': 'chassis-cisco-c8235-e-g2',
  'arista-7050sx3-48yc8c-leaf': 'chassis-arista-7050sx3-48yc8c',
  'arista-7050cx3-32c-spine': 'chassis-arista-7050cx3-32c',
  'watchguard-firebox-m395': 'chassis-watchguard-m395',
  'sonicwall-nsa-2800': 'chassis-sonicwall-nsa2800',
  'stormshield-sn2200': 'chassis-stormshield-sn2200',
  'checkpoint-quantum-spark-1800': 'chassis-checkpoint-quantum-spark-1800',
  'sophos-xgs-3300': 'chassis-sophos-xgs-3300',
  'barracuda-cloudgen-f400c': 'chassis-barracuda-cloudgen-f400c',
  'hillstone-sg-6000-a2600-in': 'chassis-hillstone-sg-6000-a2600-in',
  'netgate-8200-max': 'chassis-netgate-8200-max',
  'netberg-aurora-615': 'chassis-netberg-aurora615',
  'ruckus-icx8200-48p': 'chassis-ruckus-icx8200-48p',
  'mikrotik-ltap-lte7-fwa': 'chassis-mikrotik-ltap-lte7',
  'supermicro-sys-112c-tn': 'chassis-supermicro-sys-112c-tn',
  'gigabyte-r264-s30-aav1': 'chassis-gigabyte-r264-s30-aav1',
  'moxa-mds-g4028-l3-4xgs': 'chassis-moxa-mds-g4028-l3-4xgs',
  'h3c-s6530x-48y8c': 'chassis-h3c-s6530x-48y8c',
  'netapp-aff-a90': 'chassis-netapp-aff-a90',
  'ibm-flashsystem-5600': 'chassis-ibm-flashsystem-5600',
  'ceragon-ip-50gp': 'chassis-ceragon-ip-50gp',
  'radwin-jet-duo-5ghz': 'chassis-radwin-jet-duo-5ghz',
  'tarana-g2-base-node': 'chassis-tarana-g2-base-node',
  'mimosa-b6x-backhaul': 'chassis-mimosa-b6x-backhaul',
  'sangfor-athena-nsf-7500a-i': 'chassis-sangfor-athena-nsf-7500a-i',
  'zte-zxa10-c620': 'chassis-zte-zxa10-c620',
  'zte-f6600p-ont': 'chassis-zte-f6600p',
  'inspur-nf5280g7': 'chassis-inspur-nf5280g7',
  'qct-quantagrid-d55q-2u': 'chassis-qct-d55q-2u',
  'wiwynn-sv328r': 'chassis-wiwynn-sv328r',
  'dell-r760-server': 'chassis-dell-r760',
  'lenovo-sr650-v4': 'chassis-lenovo-sr650-v4',
  'pure-flasharray-x70-r5': 'chassis-pure-flasharray-x70-r5',
  'hitachi-vsp-one-block': 'chassis-hitachi-vsp-one-block',
  'zyxel-xgs4600-52f': 'chassis-zyxel-xgs4600-52f',
  'dlink-dgs-3630-52pc': 'chassis-dlink-dgs-3630-52pc',
  'netgear-m4300-52g-poe-plus': 'chassis-netgear-m4300-52g-poe-plus',
  'tplink-omada-er8411': 'chassis-tplink-omada-er8411',
  'ruijie-rg-nbr6215-e': 'chassis-ruijie-rg-nbr6215-e',
  'baicells-neutrino430': 'chassis-baicells-neutrino430',
  'cisco-c9300-48p-access': 'chassis-cisco-c9300-48p-nm8x',
  'cisco-c9300-48p': 'chassis-cisco-c9300-48p-nm8x',
  'huawei-ma5800-x2': 'chassis-huawei-ma5800-x2',
  'huawei-s5735-l48t4s-a-v2': 'chassis-huawei-s5735-l48t4s-a-v2',
  'huawei-bbu5900-enb': 'chassis-huawei-bbu5900',
  'huawei-ma5800-x7-chassis': 'chassis-huawei-ma5800-x7',
  'huawei-ne40e-edge': 'chassis-huawei-ne40e-m2k',
  'huawei-eg8145x6-ont': 'chassis-huawei-eg8145x6-10',
  'aruba-2930f-access': 'chassis-aruba-2930f',
  'ubiquiti-udm-pro': 'chassis-ubiquiti-udm-pro',
  'ubiquiti-usw-pro-48': 'chassis-ubiquiti-usw-pro-48',
  'ubiquiti-u6-pro-wifi6': 'chassis-ubiquiti-u6-pro',
  'ubiquiti-u7-pro-wifi7': 'chassis-ubiquiti-u7-pro',
  'nokia-lightspan-fx-olt': 'chassis-nokia-lightspan-fx16',
  'dzs-velocity-v14': 'chassis-dzs-velocity-v14',
  'iskratel-lumia-t14': 'chassis-iskratel-lumia-t14',
  'raisecom-iscom6860': 'chassis-raisecom-iscom6860',
  'raisecom-iscom6800e-7': 'chassis-raisecom-iscom6800e-7',
  'nokia-1830-pss-roadm': 'chassis-nokia-1830-pss32',
  'tplink-omada-sg3428x': 'chassis-tplink-omada-sg3428x',
  'alliedtelesis-x230-28gp': 'chassis-alliedtelesis-x230-28gp',
  'fs-s5860-48sc': 'chassis-fs-s5860-48sc',
  'netberg-aurora-830': 'chassis-netberg-aurora830',
  'ruckus-icx7850-32q': 'chassis-ruckus-icx7850-32q',
  'draytek-vigorswitch-q2200x': 'chassis-draytek-q2200x',
  'watchguard-firebox-m695': 'chassis-watchguard-m695',
  'ruckus-r770': 'chassis-ruckus-r770',
  'moxa-edr-g9010-vpn-2mgsfp': 'chassis-moxa-edr-g9010',
  'ericsson-router-6671': 'chassis-ericsson-router6671',
  'edgecore-as7726-32x': 'chassis-edgecore-as7726-32x',
  'cisco-n9k-c93180yc-fx3-leaf': 'chassis-cisco-n93180yc-fx3',
  'cisco-n9k-c9364d-gx2a-spine': 'chassis-cisco-n9364d-gx2a',
  'nokia-7220-ixr-d3l-leaf': 'chassis-nokia-7220-ixr-d3l',
  'nokia-7750-sr-1se-edge': 'chassis-nokia-7750-sr-1se',
  'nvidia-sn5600-spine-400g': 'chassis-nvidia-sn5600',
  'ufispace-s9600-72xc': 'chassis-ufispace-s9600-72xc',
  'ciena-6500-dwdm': 'chassis-ciena-6500-dwdm',
  'smartoptics-dcp-m-mux': 'chassis-smartoptics-dcp-m-mux',
  'padtec-combiner-10g-odu-xc': 'chassis-padtec-combiner-10g-odu-xc',
  'ekinops-ekinops360-c200hc': 'chassis-ekinops-ekinops360-c200hc',
  'fujitsu-1finity-t310': 'chassis-fujitsu-1finity-t310',
  'adtran-fsp3000-cloudconnect-sh1r': 'chassis-adtran-fsp3000-cloudconnect-sh1r',
  'adtran-sdx-6320': 'chassis-adtran-sdx-6320',
  'cambium-xv3-8': 'chassis-cambium-xv3-8',
  'onu:fiberhome-sfu-onu': 'chassis-fiberhome-sfu-onu',
  'skyworth-gn630v': 'chassis-skyworth-gn630v',
  'glcom-gl-x822u-mtk': 'chassis-glcom-gl-x822u-mtk',
  'comtrend-grg-4361': 'chassis-comtrend-grg-4361',
  'hitron-nova2208': 'chassis-hitron-nova2208',
  'actiontec-xg-99m': 'chassis-actiontec-xg-99m',
  'vantiva-fxa530z': 'chassis-vantiva-fxa530z',
  'humax-bgw320-500': 'chassis-humax-bgw320-500',
  'ericsson-baseband-6648-gnb': 'chassis-ericsson-baseband-6648',
  'benetel-ran650': 'chassis-benetel-ran650',
  'solid-alliance-nbiu': 'chassis-solid-alliance-nbiu',
  'airspan-airstrand-2200': 'chassis-airspan-airstrand-2200',
  'samsung-mmu-mt6402-48a': 'chassis-samsung-mmu-mt6402-48a',
  'mavenir-b12-4t4r-mr44ea': 'chassis-mavenir-b12-4t4r-mr44ea',
  'comba-cws-4240-71': 'chassis-comba-cws-4240-71',
  'grandstream-gwn7660': 'chassis-grandstream-gwn7660',
  'engenius-ecw230': 'chassis-engenius-ecw230',
  'araknis-an-520-ap-i': 'chassis-araknis-an-520-ap-i',
  'hikvision-ds-3wap622e-si': 'chassis-hikvision-ds-3wap622e-si',
  'peplink-ap-one-ax': 'chassis-peplink-ap-one-ax',
  'tenda-i27': 'chassis-tenda-i27',
  'ericsson-router-6678': 'chassis-ericsson-router6678',
  'celestica-ds5000': 'chassis-celestica-ds5000',
  'celestica-es1500-48': 'chassis-celestica-es1500-48',
  'fortinet-fortigate-700g-ngfw': 'chassis-fortinet-fg700g',
  'fortinet-fortigate-200g-ngfw': 'chassis-fortinet-fg200g',
  'sonicwall-nssp-15700': 'chassis-sonicwall-nssp15700',
  'juniper-mx301-edge': 'chassis-juniper-mx301',
  'mikrotik-e50ug': 'chassis-mikrotik-e50ug',
  'paloalto-pa560-ngfw': 'chassis-paloalto-pa560',
  'fortinet-fortigate-900g-ngfw': 'chassis-fortinet-fg900g',
  'hpe-dl380-gen12-8sff': 'chassis-hpe-dl380-gen12',
  'nvidia-dgx-h100': 'chassis-nvidia-dgx-h100',
  'ale-os6560-p48x4': 'chassis-ale-os6560-p48x4',
  'juniper-ex4400-48p': 'chassis-juniper-ex4400-48p',
  'zte-zxr10-5960-4m-hc': 'chassis-zte-zxr10-5960-4m-hc',
  'zte-zxr10-5960-56qu-hc': 'chassis-zte-zxr10-5960-56qu-hc',
  'zte-zxr10-9904-s': 'chassis-zte-zxr10-9904-s',
  'zte-zxr10-9908': 'chassis-zte-zxr10-9908',
  'bdcom-gp3600-8cgp': 'chassis-bdcom-gp3600-8cgp',
  'cdata-fd1700s': 'chassis-cdata-fd1700s',
  'vsol-v5600x7': 'chassis-vsol-v5600x7',
  'extreme-slx-9740-40c': 'chassis-extreme-slx-9740-40c',
  'cyberpower-pdu81105': 'chassis-cyberpower-pdu81105',
  'delta-dps-2900b-48-3': 'chassis-delta-dps-2900b-48-3',
  'pylontech-us2000c': 'chassis-pylontech-us2000c',
  'huawei-dcdu-12b': 'chassis-huawei-dcdu-12b',
  'eaton-5px1500rtng2': 'chassis-eaton-5px1500rtng2',
  'eaton-9px3000irt2u': 'chassis-eaton-9px3000irt2u',
  'eaton-9px3000rt': 'chassis-eaton-9px3000rt',
  'vertiv-geist-vp8886': 'chassis-vertiv-geist-vp8886',
  'vertiv-liebert-gxt5-3000irt2uxl': 'chassis-vertiv-liebert-gxt5-3000irt2uxl',
  'apc-srtl3krm1uic': 'chassis-apc-srtl3krm1uic',
  'apc-srt5krmxli': 'chassis-apc-srt5krmxli',
  'apc-smt3000rmi2uc': 'chassis-apc-smt3000rmi2uc',
  'cyberpower-ol3000ertxl2u': 'chassis-cyberpower-ol3000ertxl2u',
  'cyberpower-ol3000rtxl2u': 'chassis-cyberpower-ol3000rtxl2u',
  'raritan-px4-5161-e7m27': 'chassis-raritan-px4-5161-e7m27',
  'apc-apdu9941': 'chassis-apc-apdu9941',
  'cyberpower-pdu44005': 'chassis-cyberpower-pdu44005',
  'vertiv-netsure-7100-17k5': 'chassis-vertiv-netsure-7100-17k5',
  'vertiv-pss4850-23gv': 'chassis-vertiv-pss4850-23gv',
  'vertiv-netsure-inverter-cassette': 'chassis-vertiv-netsure-inverter-cassette',
  'delta-modulon-dph-80k': 'chassis-delta-modulon-dph-80k',
  'huawei-ups5000-e-120k-fm': 'chassis-huawei-ups5000-e-120k-fm',
  'passive:panduit-dp246x88tgy': 'chassis-panduit-dp246x88tgy',
  'passive:panduit-dp48688tgy': 'chassis-panduit-dp48688tgy',
  'passive:corning-cch-01u': 'chassis-corning-cch-01u',
  'passive:hubersuhner-lisa-1u-right': 'chassis-hubersuhner-lisa-1u-right',
  'passive:rittal-pdu-7955-255': 'chassis-rittal-pdu-7955-255',
  'passive:panduit-wmpfse': 'chassis-panduit-wmpfse',
};

export function chassisFamilyForDeviceSlug(slug: string): ChassisFamily | undefined {
  return CHASSIS_BY_DEVICE_SLUG[slug] ?? CHASSIS_BY_DEVICE_SLUG[slug.split(':').pop()!]; // catalog ids arrive pack-scoped (`servers:dell-r760-server`)
}

/** Visual family for a catalog entry: its pack-scoped asset, else the bundled family its id maps to (bundled packs ship
 *  no `chassis_asset`, which left e.g. the C9300 hardware panel on "3D preview unavailable", RC4 F14). */
export function chassisFamilyForType(t: { id: string; chassis_asset?: string | null }): string | undefined {
  return t.chassis_asset ?? CHASSIS_BY_DEVICE_SLUG[t.id.split(':').pop()!];
}

const cache: Partial<Record<AssetFamily, THREE.BufferGeometry>> = {};
const visualCache: Partial<Record<ChassisFamily, THREE.Group>> = {};
const accessoryCache: Partial<Record<ChassisFamily, THREE.Group>> = {};
const mountedVisualCache: Partial<Record<ChassisFamily, THREE.Group>> = {};
const brandInflight: Partial<Record<ChassisFamily, Promise<void>>> = {};
const unavailableBrands = new Set<ChassisFamily>();
const inflight: Partial<Record<Exclude<AssetFamily, ChassisFamily>, Promise<void>>> = {};

/** Every mesh in the loaded glTF, world-baked and merged into one geometry
 *  (Blender's `join()` already leaves a single mesh, but this stays correct
 *  if a future asset ships more than one primitive). */
function mergedGeometry(gltf: GLTF): THREE.BufferGeometry {
  const geos: THREE.BufferGeometry[] = [];
  gltf.scene.updateMatrixWorld(true);
  gltf.scene.traverse((o) => {
    // the hooked `leds` quads carry an extra _ledidx attribute that mergeGeometries rejects (whole merge -> null)
    if (o instanceof THREE.Mesh && !o.geometry.getAttribute('_ledidx')) geos.push(o.geometry.clone().applyMatrix4(o.matrixWorld));
  });
  return geos.length === 1 ? geos[0]! : mergeGeometries(geos, false);
}

/** Fetches and caches every Blender-authored geometry. Idempotent — safe to
 *  call from every mount. `fetchArrayBuffer` is injectable so tests can read
 *  the committed .glb bytes straight off disk instead of hitting the
 *  network. */
export function loadBootAssets(
  fetchArrayBuffer: (url: string) => Promise<ArrayBuffer> = fetchGlb,
): Promise<void> {
  return loadAssetFamilies((Object.keys(URLS) as Exclude<AssetFamily, ChassisFamily>[])
    .filter((family) => URLS[family]), fetchArrayBuffer);
}

/** Load only the connector/cage/structure families required by one scene.
 * Requests are cached independently, so a copper-only rack never downloads
 * optical heads, towers, outdoor cabinets, or another brand package. */
export function loadAssetFamilies(
  families: Iterable<Exclude<AssetFamily, ChassisFamily>>,
  fetchArrayBuffer: (url: string) => Promise<ArrayBuffer> = fetchGlb,
): Promise<void> {
  const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
  return Promise.all([...new Set(families)].map((fam) => {
    const url = URLS[fam];
    if (!url || cache[fam]) return Promise.resolve();
    if (!inflight[fam]) inflight[fam] = (async () => {
      const gltf = await loader.parseAsync(await fetchArrayBuffer(url), '');
      cache[fam] = mergedGeometry(gltf);
    })();
    return inflight[fam];
  })).then(() => undefined);
}

export function loadBrandAssets(
  families: Iterable<ChassisFamily>,
  fetchArrayBuffer: (url: string) => Promise<ArrayBuffer> = async (url) => {
    if (url.startsWith('/api/device-packs/')) {
      const response = await http.get<ArrayBuffer>(url.slice('/api'.length), { responseType: 'arraybuffer' });
      return response.data;
    }
    return fetchGlb(url);
  },
  rackmountAccessories: ReadonlySet<ChassisFamily> = new Set(),
): Promise<void> {
  const requested = [...new Set(families)];
  const registry = requested.some((family) => !BRAND_URLS[family])
    ? getPackAssetRegistry().then((assets) => {
      // A registry read before the packs were enabled stays empty for the session and silently pins every pack chassis
      // (MA5800...) to the procedural fallback: when a family is missing, re-read it at most every 10 s.
      const missing = requested.some((family) => !BRAND_URLS[family] && !assets[family] && !visualCache[family] && !cache[family]);
      if (!missing || Date.now() - packAssetRegistryAt < 10_000) return assets;
      packAssetRegistry = undefined;
      return getPackAssetRegistry();
    })
    : Promise.resolve({} as Record<string, { body: string; rackmountAccessory?: string }>);
  return registry.then((packAssets) => Promise.all(requested.map((fam) => {
    const source = BRAND_URLS[fam] ?? packAssets[fam];
    if (!source) return Promise.resolve();
    if (!BRAND_URLS[fam]) dynamicFamilies.add(fam);
    const needsAccessory = !!source.rackmountAccessory && rackmountAccessories.has(fam);
    if ((cache[fam] || visualCache[fam]) && (!needsAccessory || accessoryCache[fam])) return Promise.resolve();
    if (unavailableBrands.has(fam)) return Promise.resolve();
    if (!brandInflight[fam]) {
      brandInflight[fam] = (async () => {
        const appendAccessory = needsAccessory && !!visualCache[fam] && !!source.rackmountAccessory;
        const urls = appendAccessory
          ? [source.rackmountAccessory!]
          : [source.body, ...(needsAccessory && source.rackmountAccessory ? [source.rackmountAccessory] : [])];
        const gltfs = await Promise.all(urls.map(async (url) => (
          new GLTFLoader().setMeshoptDecoder(MeshoptDecoder).parseAsync(await fetchArrayBuffer(url), '')
        )));
        for (const g of gltfs) upliftScene(g.scene);
        if (VISUAL_CHASSIS.has(fam)) {
          if (appendAccessory) accessoryCache[fam] = gltfs[0]!.scene;
          else {
            visualCache[fam] = gltfs[0]!.scene;
            if (needsAccessory) accessoryCache[fam] = gltfs[1]!.scene;
          }
        } else cache[fam] = mergedGeometry(gltfs[0]!);
      })().catch((error) => {
        // Optional brand art never blocks the procedural chassis and ports.
        unavailableBrands.add(fam);
        console.warn(`Optional 3D asset unavailable: ${fam}`, error);
      }).finally(() => {
        brandInflight[fam] = undefined;
      });
    }
    return brandInflight[fam]!.then(() => needsAccessory && !accessoryCache[fam]
      ? loadBrandAssets([fam], fetchArrayBuffer, rackmountAccessories)
      : undefined);
  })).then(() => undefined));
}

export function getVisualChassis(fam: ChassisFamily, rackMounted = true): THREE.Group | undefined {
  const body = visualCache[fam];
  if (!body || !rackMounted || !accessoryCache[fam]) return body;
  if (!mountedVisualCache[fam]) {
    const packageGroup = new THREE.Group();
    packageGroup.name = fam + '-packages';
    packageGroup.add(body.clone(true), accessoryCache[fam]!.clone(true));
    mountedVisualCache[fam] = packageGroup;
  }
  return mountedVisualCache[fam];
}

export function getBootGeometry(fam: AssetFamily): THREE.BufferGeometry | undefined {
  return cache[fam];
}

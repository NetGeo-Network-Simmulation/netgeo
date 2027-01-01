import * as THREE from 'three';
import { upliftScene } from './surfaceDetail';
import { fetchGlb } from './glbFetch';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';
import { devicePacksApi, http } from '@/api/client';
import BAYS from './bays.json';

export const MODULE_ASSET_URLS: Readonly<Record<string, string>> = {
  'PWR-C1-715WAC-P': '/3d/modules/pwr-c1-715wac-p.glb',
  'PWR-C1-715WAC': '/3d/modules/pwr-c1-715wac.glb',
  'PWR-C1-1100WAC-P': '/3d/modules/pwr-c1-1100wac-p.glb',
  'PWR-C1-1100WAC': '/3d/modules/pwr-c1-1100wac.glb',
  'PWR-C1-1900WAC-P': '/3d/modules/pwr-c1-1900wac-p.glb',
  'PWR-C1-715WDC': '/3d/modules/pwr-c1-715wdc.glb',
  'PWR-C1-BLANK': '/3d/modules/pwr-c1-blank.glb',
  'FAN-T2': '/3d/modules/fan-t2.glb',
  'STACK-T1-50CM': '/3d/modules/stack-t1-50cm.glb',
  'STACK-T1-1M': '/3d/modules/stack-t1-1m.glb',
  'STACK-T1-3M': '/3d/modules/stack-t1-3m.glb',
  'CAB-SPWR-30CM': '/3d/modules/cab-spwr-30cm.glb',
  'CAB-SPWR-150CM': '/3d/modules/cab-spwr-150cm.glb',
  'UP1302C-12': '/3d/modules/up1302c-12.glb',
  'OS6560-BP-PX': '/3d/modules/os6560-bp-px.glb',
  'JPSU-1600-C-AC-AFO': '/3d/modules/jpsu-1600-c-ac-afo.glb',
  'EX4400-EM-4S': '/3d/modules/ex4400-em-4s.glb',
  'EX4400-EM-4Y': '/3d/modules/ex4400-em-4y.glb',
  'EX4400-EM-1C': '/3d/modules/ex4400-em-1c.glb',
  'RPD2151-48S48': '/3d/modules/rpd2151-48s48.glb',
  'ISCOM6860-10-FANS381': '/3d/modules/iscom6860-10-fans381.glb',
  'JPSU-650W-AC-AO': '/3d/modules/jpsu-650w-ac-ao.glb',
  'JPSU-650W-DC-AFO': '/3d/modules/jpsu-650w-dc-afo.glb',
  'JNP-PWR-BLNK-1': '/3d/modules/jnp-pwr-blnk-1.glb',
  'JNP-FAN-1RU': '/3d/modules/jnp-fan-1ru.glb',
  'JPSU-850W-AC-AFO': '/3d/modules/jpsu-850w-ac-afo.glb',
  'JPSU-850W-DC-AFO': '/3d/modules/jpsu-850w-dc-afo.glb',
  'JPSU-850W-HV-AFO': '/3d/modules/jpsu-850w-hv-afo.glb',
  'JNP-FAN3-1RU': '/3d/modules/jnp-fan3-1ru.glb',
  'SP-FG400F-PS': '/3d/modules/sp-fg400f-ps.glb',
  'SP-FG400F-DC-PS': '/3d/modules/sp-fg400f-dc-ps.glb',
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
  'H901GPHF': '/3d/modules/h901gphf.glb',
  'H901GPSF': '/3d/modules/h901gpsf.glb',
  'H901XGHD': '/3d/modules/h901xghd.glb',
  'H901XSED': '/3d/modules/h901xsed.glb',
  'H901TWED': '/3d/modules/h901twed.glb',
  'H901CGCD': '/3d/modules/h901cgcd.glb',
  'H901XSHF': '/3d/modules/h901xshf.glb',
  'H901XGSF': '/3d/modules/h901xgsf.glb',
  'H901CSHF': '/3d/modules/h901cshf.glb',
  'H901CGHF': '/3d/modules/h901cghf.glb',
  'H901FLHF': '/3d/modules/h901flhf.glb',
  'H901NXED': '/3d/modules/h901nxed.glb',
  'H901OXHD': '/3d/modules/h901oxhd.glb',
  'H901OGHK': '/3d/modules/h901oghk.glb',
  'H901OXEG': '/3d/modules/h901oxeg.glb',
  'H902NCEB01': '/3d/modules/h902nceb01.glb',
  'H901CIUA': '/3d/modules/h901ciua.glb',
  'H901MPLA': '/3d/modules/h901mpla.glb',
  'H901MPLB': '/3d/modules/h901mplb.glb',
  'H901MPSC': '/3d/modules/h901mpsc.glb',
  'HUAWEI-MA5800-MPLH': '/3d/modules/huawei-ma5800-mplh.glb',
  'H901PISA': '/3d/modules/h901pisa.glb',
  'H901PISB': '/3d/modules/h901pisb.glb',
  'H901FMMA': '/3d/modules/h901fmma.glb',
  'H901FMSA': '/3d/modules/h901fmsa.glb',
  'ZTE-C620-GPON16': '/3d/modules/zte-c620-gpon16.glb',
  'ZTE-C620-XGPON16': '/3d/modules/zte-c620-xgpon16.glb',
  'ZTE-C620-XGSPON16': '/3d/modules/zte-c620-xgspon16.glb',
  'ZTE-C620-COMBO-XGPON-GPON16': '/3d/modules/zte-c620-combo-xgpon-gpon16.glb',
  'ZTE-C620-COMBO-XGSPON-GPON16': '/3d/modules/zte-c620-combo-xgspon-gpon16.glb',
  'ZTE-C620-ANYPON16': '/3d/modules/zte-c620-anypon16.glb',
  'ZTE-C620-P2P-10GE16': '/3d/modules/zte-c620-p2p-10ge16.glb',
  'SPUF': '/3d/modules/spuf.glb',
  'PSRF': '/3d/modules/psrf.glb',
  'ZTE-C620-FAN': '/3d/modules/zte-c620-fan.glb',
  'FWLT-C': '/3d/modules/fwlt-c.glb',
  'FWLT-B': '/3d/modules/fwlt-b.glb',
  'FANT-F': '/3d/modules/fant-f.glb',
  'FANT-G': '/3d/modules/fant-g.glb',
  'FANT-H': '/3d/modules/fant-h.glb',
  'CSMUX701': '/3d/modules/csmux701.glb',
  'CBG1601': '/3d/modules/cbg1601.glb',
  'CBXG08C01': '/3d/modules/cbxg08c01.glb',
  'ISCOM6800-SMCA': '/3d/modules/iscom6800-smca.glb',
  'ISCOM6800-GP16': '/3d/modules/iscom6800-gp16.glb',
  'ISCOM6800-XP2A': '/3d/modules/iscom6800-xp2a.glb',
  '9900ACPWA': '/3d/modules/9900acpwa.glb',
  '9900DCPWA': '/3d/modules/9900dcpwa.glb',
  '9900FANB': '/3d/modules/9900fanb.glb',
  '4XC7A08235': '/3d/modules/4xc7a08235.glb',
  'XG801': '/3d/modules/xg801.glb',
  'MA5800-X7-BLANK': '/3d/modules/ma5800-x7-blank.glb',
  'MA5800-X2-BLANK': '/3d/modules/ma5800-x2-blank.glb',
  'C620-BLANK': '/3d/modules/c620-blank.glb',
  'V5600X7-BLANK': '/3d/modules/v5600x7-blank.glb',
  'ISCOM6860-BLANK-SVC': '/3d/modules/iscom6860-blank-svc.glb',
  'ISCOM6860-BLANK-SMC': '/3d/modules/iscom6860-blank-smc.glb',
  'LIGHTSPAN-FX16-BLANK': '/3d/modules/lightspan-fx16-blank.glb',
  'DELL-R760-PSU-700W-TI-HLAC': '/3d/modules/dell-r760-psu-700w-ti-hlac.glb',
  'DELL-R760-PSU-800W-PT': '/3d/modules/dell-r760-psu-800w-pt.glb',
  'DELL-R760-PSU-1100W-TI': '/3d/modules/dell-r760-psu-1100w-ti.glb',
  'DELL-R760-PSU-1400W-PT': '/3d/modules/dell-r760-psu-1400w-pt.glb',
  'DELL-R760-PSU-1400W-TI': '/3d/modules/dell-r760-psu-1400w-ti.glb',
  'DELL-R760-PSU-1400W-TI-277VAC': '/3d/modules/dell-r760-psu-1400w-ti-277vac.glb',
  'DELL-R760-PSU-1800W-TI-HLAC': '/3d/modules/dell-r760-psu-1800w-ti-hlac.glb',
  'DELL-R760-PSU-2400W-PT': '/3d/modules/dell-r760-psu-2400w-pt.glb',
  'DELL-R760-PSU-2800W-TI-HLAC': '/3d/modules/dell-r760-psu-2800w-ti-hlac.glb',
  'DELL-R760-PSU-3200W-TI-277VAC': '/3d/modules/dell-r760-psu-3200w-ti-277vac.glb',
  'DELL-R760-PSU-1100W-48VDC': '/3d/modules/dell-r760-psu-1100w-48vdc.glb',
  'INSPUR-NF5280G7-CRPS-800W': '/3d/modules/inspur-nf5280g7-crps-800w.glb',
  'INSPUR-NF5280G7-CRPS-1300W': '/3d/modules/inspur-nf5280g7-crps-1300w.glb',
  'INSPUR-NF5280G7-CRPS-1600W': '/3d/modules/inspur-nf5280g7-crps-1600w.glb',
  'INSPUR-NF5280G7-CRPS-2000W': '/3d/modules/inspur-nf5280g7-crps-2000w.glb',
  'INSPUR-NF5280G7-CRPS-2700W': '/3d/modules/inspur-nf5280g7-crps-2700w.glb',
  'QCT-D55Q-2U-CRPS-800W': '/3d/modules/qct-d55q-2u-crps-800w.glb',
  'QCT-D55Q-2U-CRPS-1600W': '/3d/modules/qct-d55q-2u-crps-1600w.glb',
  'QCT-D55Q-2U-CRPS-2000W': '/3d/modules/qct-d55q-2u-crps-2000w.glb',
  'QCT-D55Q-2U-CRPS-2700W': '/3d/modules/qct-d55q-2u-crps-2700w.glb',
  'QCT-D55Q-2U-CRPS-3200W': '/3d/modules/qct-d55q-2u-crps-3200w.glb',
  'WIWYNN-SV328R-CRPS': '/3d/modules/wiwynn-sv328r-crps.glb',
  'SUPERMICRO-SYS-112C-TN-PSU-1000W': '/3d/modules/supermicro-sys-112c-tn-psu-1000w.glb',
  'GIGABYTE-R264-S30-PSU-1600W': '/3d/modules/gigabyte-r264-s30-psu-1600w.glb',
  'LENOVO-SR650V4-CRPS-800W-PT': '/3d/modules/lenovo-sr650v4-crps-800w-pt.glb',
  'LENOVO-SR650V4-CRPS-800W-TI': '/3d/modules/lenovo-sr650v4-crps-800w-ti.glb',
  'LENOVO-SR650V4-CRPS-1300W-PT': '/3d/modules/lenovo-sr650v4-crps-1300w-pt.glb',
  'LENOVO-SR650V4-CRPS-1300W-TI': '/3d/modules/lenovo-sr650v4-crps-1300w-ti.glb',
  'LENOVO-SR650V4-CRPS-1300W-PT-HVAC-HVDC': '/3d/modules/lenovo-sr650v4-crps-1300w-pt-hvac-hvdc.glb',
  'LENOVO-SR650V4-CRPS-1300W-48VDC': '/3d/modules/lenovo-sr650v4-crps-1300w-48vdc.glb',
  'LENOVO-SR650V4-CRPS-2000W-TI': '/3d/modules/lenovo-sr650v4-crps-2000w-ti.glb',
  'LENOVO-SR650V4-CRPS-2700W-PT': '/3d/modules/lenovo-sr650v4-crps-2700w-pt.glb',
  'LENOVO-SR650V4-CRPS-2700W-TI': '/3d/modules/lenovo-sr650v4-crps-2700w-ti.glb',
  'LENOVO-SR650V4-CRPS-3200W-TI': '/3d/modules/lenovo-sr650v4-crps-3200w-ti.glb',
  '03GH925': '/3d/modules/03gh925.glb',
  'NETAPP-AFF-A90-PSU-AC': '/3d/modules/netapp-aff-a90-psu-ac.glb',
  'NETAPP-AFF-A90-PSU-DC': '/3d/modules/netapp-aff-a90-psu-dc.glb',
  'PWR-HV-P48-A': '/3d/modules/pwr-hv-p48-a.glb',
  'PWR-LV-P48-A': '/3d/modules/pwr-lv-p48-a.glb',
  'PWR-HV-NP': '/3d/modules/pwr-hv-np.glb',
  'PWR-LV-NP': '/3d/modules/pwr-lv-np.glb',
  'PSM-C550WAC': '/3d/modules/psm-c550wac.glb',
  'FS-S5860-48SC-FAN': '/3d/modules/fs-s5860-48sc-fan.glb',
  'PSR250-12A': '/3d/modules/psr250-12a.glb',
  'PSR250-12A1': '/3d/modules/psr250-12a1.glb',
  'PSR450-12D': '/3d/modules/psr450-12d.glb',
  'LSPM1FANSA-SN': '/3d/modules/lspm1fansa-sn.glb',
  'LSPM1FANSB-SN': '/3d/modules/lspm1fansb-sn.glb',
  'RPS19-E': '/3d/modules/rps19-e.glb',
  'RPS19-I': '/3d/modules/rps19-i.glb',
  'RPS19DC-E': '/3d/modules/rps19dc-e.glb',
  'RPS19DC-I': '/3d/modules/rps19dc-i.glb',
  'ICX-FAN12-E': '/3d/modules/icx-fan12-e.glb',
  'ICX-FAN12-I': '/3d/modules/icx-fan12-i.glb',
  'APS550W': '/3d/modules/aps550w.glb',
  'APS1000W': '/3d/modules/aps1000w.glb',
  'YM-2651Y-B01R': '/3d/modules/ym-2651y-b01r.glb',
  'YM-2651Y-C01R': '/3d/modules/ym-2651y-c01r.glb',
  'FAN-1U-1x1C-F': '/3d/modules/fan-1u-1x1c-f.glb',
  'FAN-1U-1x1C-B2': '/3d/modules/fan-1u-1x1c-b2.glb',
  'PSU-NBA830-ACF': '/3d/modules/psu-nba830-acf.glb',
  'PSU-NBA830-ACB': '/3d/modules/psu-nba830-acb.glb',
  'PSU-NBA830-DCF': '/3d/modules/psu-nba830-dcf.glb',
  'PSU-NBA830-DCB': '/3d/modules/psu-nba830-dcb.glb',
  'FAN-NBA830-F': '/3d/modules/fan-nba830-f.glb',
  'FAN-NBA830-B': '/3d/modules/fan-nba830-b.glb',
  'NETBERG-A615-PSU-AC-600W': '/3d/modules/netberg-a615-psu-ac-600w.glb',
  'NETBERG-A615-PSU-DC-800W': '/3d/modules/netberg-a615-psu-dc-800w.glb',
  'NETBERG-A615-FAN': '/3d/modules/netberg-a615-fan.glb',
  '930-9SPSU-00RA-00B': '/3d/modules/930-9spsu-00ra-00b.glb',
  '930-9SFAN-00RM-00A': '/3d/modules/930-9sfan-00rm-00a.glb',
  'DCP-2-PSU-AC-FB': '/3d/modules/dcp-2-psu-ac-fb.glb',
  'DCP-2-PSU-DC-FB': '/3d/modules/dcp-2-psu-dc-fb.glb',
  'DCP-2-FAN-FB': '/3d/modules/dcp-2-fan-fb.glb',
  // PWR-1 power pack: EBMs, -48 V rectifiers (one family GLB) and network cards
  'GXT5-EBC72VRT2U': '/3d/modules/gxt5-ebc72vrt2u.glb',
  'SRT192RMBP': '/3d/modules/srt192rmbp.glb',
  'BP72V60ART2U': '/3d/modules/bp72v60art2u.glb',
  'BPE72V60ART2U': '/3d/modules/bpe72v60art2u.glb',
  'R48-3500e': '/3d/modules/r48-3500e.glb',
  'R48-3500e3': '/3d/modules/r48-3500e3.glb',
  'R48-3500E4': '/3d/modules/r48-3500e4.glb',
  'R48-3000E3B': '/3d/modules/r48-3000e3b.glb',
  'I230-1200': '/3d/modules/i230-1200.glb',
  'AP9641': '/3d/modules/ap9641.glb',
  'RDU120': '/3d/modules/rdu120.glb',
  'RMCARD205': '/3d/modules/rmcard205.glb',
  '02312TMX': '/3d/modules/02312tmx.glb',
  '3915102002-S': '/3d/modules/3915102002-s.glb',
  'XN-ACPWR-1600W-F': '/3d/modules/xn-acpwr-1600w-f.glb',
  'XN-ACPWR-1600W-R': '/3d/modules/xn-acpwr-1600w-r.glb',
  'XN-DCPWR-1600W-F': '/3d/modules/xn-dcpwr-1600w-f.glb',
  'XN-FAN-003-F': '/3d/modules/xn-fan-003-f.glb',
  'XN-FAN-003-R': '/3d/modules/xn-fan-003-r.glb',
  // VB-4 batch 2: pluggable optics/DAC by MSA outline (SFP, SFP+ and SFP28 share SFF-8432; QSFP+/QSFP28 share SFF-8661) and V-dimension power parts
  'GLC-LH-SMD': '/3d/modules/xcvr-sfp-lc.glb',
  'GLC-SX-MMD': '/3d/modules/xcvr-sfp-lc-mm.glb',
  'S-31DLC20D': '/3d/modules/xcvr-sfp-lc.glb',
  'S-85DLC05D': '/3d/modules/xcvr-sfp-lc-mm.glb',
  'SFP-10G-LR-S': '/3d/modules/xcvr-sfp-lc.glb',
  'SFP-10G-SR-S': '/3d/modules/xcvr-sfp-lc-mm.glb',
  'S+31DLC10D': '/3d/modules/xcvr-sfp-lc.glb',
  'S+85DLC03D': '/3d/modules/xcvr-sfp-lc-mm.glb',
  'SFP-25G-SR-S': '/3d/modules/xcvr-sfp-lc-mm.glb',
  'XS+31LC10D': '/3d/modules/xcvr-sfp-lc.glb',
  'S+RJ10': '/3d/modules/mikrotik-splusrj10.glb',
  'SFP-10G-AOC1M': '/3d/modules/xcvr-sfp-dac.glb',
  'SFP-H10GB-CU1M': '/3d/modules/xcvr-sfp-dac.glb',
  'XS+DA0001': '/3d/modules/xcvr-sfp-dac.glb',
  'QSFP-100G-DR': '/3d/modules/xcvr-qsfp-lc.glb',
  'QSFP-100G-LR4-S': '/3d/modules/xcvr-qsfp-lc.glb',
  'QSFP-100G-SR4-S': '/3d/modules/xcvr-qsfp-mpo.glb',
  'XQ+85MP01D': '/3d/modules/xcvr-qsfp-mpo.glb',
  'XQ+DA0001': '/3d/modules/xcvr-qsfp-dac.glb',
  '9PXEBM72RT2U': '/3d/modules/9pxebm72rt2u.glb',
  '9PXEBM72RT': '/3d/modules/9pxebm72rt.glb',
  'DPR-2900B-48': '/3d/modules/dpr-2900b-48.glb',
  'NETWORK-M3': '/3d/modules/network-m3.glb',
  // tools/blender/fru_modules.py
  'C9K-PWR-1600WAC-R': '/3d/modules/c9k-pwr-1600wac-r.glb',
  'C9K-PWR-1600WDC-R': '/3d/modules/c9k-pwr-1600wdc-r.glb',
  'C9K-T2-FANTRAY': '/3d/modules/c9k-t2-fantray.glb',
  'NXA-PAC-650W-PE': '/3d/modules/nxa-pac-650w-pe.glb',
  'NXA-PAC-650W-PI': '/3d/modules/nxa-pac-650w-pi.glb',
  'NXA-FAN-35CFM-PE': '/3d/modules/nxa-fan-35cfm-pe.glb',
  'NXA-FAN-35CFM-PI': '/3d/modules/nxa-fan-35cfm-pi.glb',
  'JPSU-650W-AC-AI': '/3d/modules/jpsu-650w-ac-ai.glb',
  'JPSU-650W-DC-AFI': '/3d/modules/jpsu-650w-dc-afi.glb',
  'QFX5110-FANAFO': '/3d/modules/qfx5110-fanafo.glb',
  'QFX5110-FANAFI': '/3d/modules/qfx5110-fanafi.glb',
  'PWR-3KW-AC-V2': '/3d/modules/pwr-3kw-ac-v2.glb',
  'PWR-2KW-DC-V2': '/3d/modules/pwr-2kw-dc-v2.glb',
  'ASR-9006-FAN': '/3d/modules/asr-9006-fan.glb',
  'ASR-9006-FAN-V2': '/3d/modules/asr-9006-fan-v2.glb',
  'PWR-C1-1900WHV-T': '/3d/modules/pwr-c1-1900whv-t.glb',
  'nMPSU_AC': '/3d/modules/nmpsu_ac.glb',
  'nMPSU_DC': '/3d/modules/nmpsu_dc.glb',
  'PDX701': '/3d/modules/pdx701.glb',
  'FX701': '/3d/modules/fx701.glb',
  '9900-SACPWA': '/3d/modules/9900-sacpwa.glb',
  '9900-SDCPWA': '/3d/modules/9900-sdcpwa.glb',
  '9900-SFANA': '/3d/modules/9900-sfana.glb',
  '5960-PWR-AC70': '/3d/modules/5960-pwr-ac70.glb',
  '5960-PWR-DC40': '/3d/modules/5960-pwr-dc40.glb',
  '5960-PWR-DC80': '/3d/modules/5960-pwr-dc80.glb',
  '5960H-FAN': '/3d/modules/5960h-fan.glb',
  '5960M-FAN': '/3d/modules/5960m-fan.glb',
  '4XC7A08238': '/3d/modules/4xc7a08238.glb',
  '4XC7A62580': '/3d/modules/4xc7a62580.glb',
  '4XC7A81883': '/3d/modules/4xc7a81883.glb',
};

const cache = new Map<string, THREE.Group>();
const inflight = new Map<string, Promise<void>>();

/** Parts that only an installed pack ships a GLB for: asked of the server when the static map misses.
 * Remembered briefly so one scene rebuild is one request, yet a freshly installed pack shows up soon. */
const PACK_URLS_TTL_MS = 30_000;
let packUrls: { at: number; urls: Promise<Readonly<Record<string, string>>> } | undefined;
function packModuleUrls(): Promise<Readonly<Record<string, string>>> {
  if (!packUrls || Date.now() - packUrls.at > PACK_URLS_TTL_MS) {
    const entry = { at: Date.now(), urls: devicePacksApi.moduleAssets().catch(() => ({})) };
    packUrls = entry;
  }
  return packUrls.urls;
}
export function resetPackModuleUrls(): void {
  packUrls = undefined;
}

/** Pack URLs are rooted at `/api`; go through the API client so the token and a remote origin apply. */
async function defaultFetch(url: string): Promise<ArrayBuffer> {
  if (url.startsWith('/api/')) return (await http.get<ArrayBuffer>(url.slice(4), { responseType: 'arraybuffer' })).data;
  return fetchGlb(url);
}

export function emptyModuleFor(chassis: string | undefined, slotId: string): string | undefined {
  if (slotId.startsWith('psu')) {
    if (chassis === 'chassis-cisco-c9300-48p-nm8x') return 'PWR-C1-BLANK';
    if (chassis === 'chassis-juniper-mx204') return 'JNP-PWR-BLNK-1';
  }
  if (chassis === 'chassis-huawei-ma5800-x7' && !/^(psu|fan)/.test(slotId)) return 'MA5800-X7-BLANK';
  if (chassis === 'chassis-huawei-ma5800-x2' && !/^(psu|fan)/.test(slotId)) return 'MA5800-X2-BLANK';
  if (chassis === 'chassis-zte-zxa10-c620' && !/^(psu|fan)/.test(slotId)) return 'C620-BLANK';
  if (chassis === 'chassis-nokia-lightspan-fx16' && !slotId.startsWith('fan')) return 'LIGHTSPAN-FX16-BLANK';
  if (chassis === 'chassis-vsol-v5600x7' && /^(svc|csmu|exp)/.test(slotId)) return 'V5600X7-BLANK';
  if (chassis === 'chassis-raisecom-iscom6860' && slotId.startsWith('svc')) return 'ISCOM6860-BLANK-SVC';
  if (chassis === 'chassis-raisecom-iscom6860' && slotId.startsWith('smc')) return 'ISCOM6860-BLANK-SMC';
  return coverFor(chassis, slotId);
}

/** Sheet-metal cover for an empty bay, one model per size of opening: `BLANK-760X340` is 76 x 34 mm. */
function coverFor(chassis: string | undefined, slotId: string): string | undefined {
  const bay = (BAYS as unknown as Record<string, Record<string, number[]>>)[chassis ?? '']?.[slotId];
  if (!bay) return undefined;
  const [w, h] = bay.slice(-2) as [number, number]; // a chassis that scales its boards to the slot gives the size they are drawn at last
  return `BLANK-${Math.round(w * 10)}X${Math.round(h * 10)}`;
}
/** Model file of a part the app ships itself. */
export const moduleAssetUrl = (part: string): string | undefined => MODULE_ASSET_URLS[part]
  ?? (/^BLANK-\d+X\d+$/.test(part) ? `/3d/modules/covers/${part.toLowerCase()}.glb` : undefined);

export function moduleAnchor(slotId: string): string | undefined {
  const match = /^(psu|fan)(\d+)$/.exec(slotId);
  return match ? `${match[1]}_bay_${match[2]}` : `slot_${slotId}`;
}

/** Where the power socket sits on a supply's face, mm right and up of its middle as modelled: read from the Blender builders
 *  (tools/blender/fidelity_devices.py), which draw it 14 % of the width off the middle unless listed here. */
const SOCKET_AT: Readonly<Record<string, readonly [number, number]>> = {
  'pwr-c1-715wac-p': [17.0, 2], 'pwr-c1-715wac': [17.0, 2], 'pwr-c1-1100wac-p': [17.0, 2], 'pwr-c1-1900wac-p': [17.0, 2],
  'pwr-c1-1100wac': [11.1, 0],
  'jpsu-650w-ac-ao': [10.4, 0],
  'rps19-e': [8.4, 0], 'rps19-i': [8.4, 0],
  'pwr-c1-715wdc': [-16.0, -3],
  'os6560-bp-px': [-17.0, -6],
  'jpsu-1600-c-ac-afo': [-14.5, -1],
  '9900acpwa': [22.0, -1],
  '9900dcpwa': [-14.0, -1],
  'bp72v60art2u': [93.0, 19], 'bpe72v60art2u': [93.0, 19],
  'xn-acpwr-1600w-f': [-21.5, -1.5], 'xn-acpwr-1600w-r': [-21.5, -1.5],
  'xn-dcpwr-1600w-f': [-22.5, -1],
  // tools/blender/fru_modules.py: inlet towards +x, latch outside it
  'c9k-pwr-1600wac-r': [16.5, -1], 'c9k-pwr-1600wdc-r': [14, -1], 'nxa-pac-650w-pe': [12.5, -1], 'nxa-pac-650w-pi': [12.5, -1],
  'jpsu-650w-ac-ai': [12.5, -1], 'jpsu-650w-dc-afi': [10, -1], 'pwr-3kw-ac-v2': [26, -1], 'pwr-2kw-dc-v2': [26, -1],
  'pwr-c1-1900whv-t': [19.75, -1], 'nmpsu_ac': [12.5, -1], 'nmpsu_dc': [10, -1], 'pdx701': [31, -12],
  '9900-sacpwa': [21, -7.2], '9900-sdcpwa': [21, -7.2], '5960-pwr-ac70': [12.5, -1], '5960-pwr-dc40': [10, -1],
  '5960-pwr-dc80': [11, -7.2],
};
export function moduleSocket(part: string): readonly [number, number] {
  const file = /([^/]+)\.glb$/.exec(MODULE_ASSET_URLS[part] ?? '')?.[1] ?? part.toLowerCase();
  return SOCKET_AT[file] ?? [9.5, 0];
}

export async function loadModuleAssets(
  parts: Iterable<string>,
  fetchArrayBuffer: (url: string) => Promise<ArrayBuffer> = defaultFetch,
): Promise<void> {
  const wanted = [...new Set(parts)].filter((part) => !cache.has(part));
  const fromPacks: Readonly<Record<string, string>> = wanted.some((part) => !moduleAssetUrl(part)) ? await packModuleUrls() : {};
  await Promise.all(wanted.map((part) => {
    const url = moduleAssetUrl(part) ?? fromPacks[part];
    if (!url) return Promise.resolve();
    if (!inflight.has(part)) {
      inflight.set(part, (async () => {
        const gltf = await new GLTFLoader().setMeshoptDecoder(MeshoptDecoder)
          .parseAsync(await fetchArrayBuffer(url), '');
        upliftScene(gltf.scene);
        cache.set(part, gltf.scene);
      })().finally(() => { inflight.delete(part); }));
    }
    return inflight.get(part)!;
  }));
}

export function getModuleAsset(part: string): THREE.Group | undefined {
  return cache.get(part);
}

/** Generic-panel switch GLB conversions (batch C1), shared by the 3D tests.
 *  Counts mirror tools/blender/build_assets.py and the switches pack. */
import type { ChassisFamily } from './bootAssets';

export interface SwitchConversion {
  slug: string; family: ChassisFamily; vendor: string; model: string; name: string;
  /** Labelled-axis V envelope; ears widen the GLB to 482.6 mm. */
  widthM: number; depthM: number; heightM: number;
  packPorts: { count: number; type: string }[];
  /** Interface ordinals per anchor zone, in pack order. */
  zoneCounts: number[];
  /** Front-panel zones as resolved by resolveDeviceType. */
  zones: [string, number][];
  prefix: string; nickelBoxes: number; rearMaterial: string;
}

export const SWITCH_CONVERSIONS: SwitchConversion[] = [
  {
    slug: 'tplink-omada-sg3428x', family: 'chassis-tplink-omada-sg3428x', vendor: 'TP-Link',
    model: 'Omada SG3428X', name: 'TP-Link Omada SG3428X',
    widthM: 0.440, depthM: 0.180, heightM: 0.044,
    packPorts: [{ count: 24, type: 'eth' }, { count: 4, type: 'sfp+' }], zoneCounts: [24, 4],
    zones: [['rj45', 24], ['sfp+', 4], ['console-rj45', 1]],
    // 24 RJ45 + 4 SFP+ + RJ45 console + Micro-USB console.
    prefix: 'sg3428x', nickelBoxes: 30, rearMaterial: 'sg3428x-inlet',
  },
  {
    slug: 'alliedtelesis-x230-28gp', family: 'chassis-alliedtelesis-x230-28gp', vendor: 'Allied Telesis',
    model: 'x230-28GP', name: 'Allied Telesis x230-28GP',
    widthM: 0.440, depthM: 0.290, heightM: 0.044,
    packPorts: [{ count: 24, type: 'eth' }, { count: 4, type: 'sfp' }], zoneCounts: [24, 4],
    zones: [['rj45', 24], ['sfp', 4], ['console-rj45', 1]],
    // 24 RJ45 + 4 SFP + console + SD slot.
    prefix: 'x230', nickelBoxes: 30, rearMaterial: 'x230-inlet',
  },
  {
    slug: 'fs-s5860-48sc', family: 'chassis-fs-s5860-48sc', vendor: 'FS.com',
    model: 'S5860-48SC', name: 'FS.com S5860-48SC',
    widthM: 0.442, depthM: 0.387, heightM: 0.044,
    packPorts: [{ count: 48, type: 'sfp+' }, { count: 8, type: 'qsfp' }, { count: 1, type: 'eth' }],
    zoneCounts: [48, 8, 1],
    zones: [['sfp+', 48], ['qsfp28', 8], ['mgmt-rj45', 1], ['console-rj45', 1]],
    // 48 SFP+ + 8 QSFP28 + mgmt + console on the front, USB on the rear.
    prefix: 'fs5860', nickelBoxes: 59, rearMaterial: 'fs5860-inlet',
  },
];

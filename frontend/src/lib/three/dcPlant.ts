/** Where -48 V gear takes its cables, per chassis model: front-panel positions in millimetres from the panel centre (x right,
 *  y up), the same figures the Blender builders draw the breakers and terminals at. */
import type { ChassisFamily } from './bootAssets';

type Spot = readonly [number, number];
export interface DcTerminals {
  role: 'rectifier' | 'distribution' | 'battery';
  /** Load outputs, one -48 V / return pair each. */
  loads: readonly Spot[];
  /** Rectifier plant: breakers for the battery strings. */
  battery?: readonly Spot[];
  /** Distribution unit: its -48 V and return input studs. */
  input?: readonly [Spot, Spot];
  /** Battery: two parallel pairs, `[negative, positive]` each; one towards the plant, one towards the next battery. */
  poles?: readonly [readonly [Spot, Spot], readonly [Spot, Spot]];
  earth?: Spot;
}

const row = (n: number, x0: number, pitch: number, y: number): Spot[] => Array.from({ length: n }, (_, i) => [x0 + pitch * i, y] as const);

export const DC_TERMINALS: Partial<Record<ChassisFamily, DcTerminals>> = {
  'chassis-vertiv-netsure-7100-17k5': { role: 'rectifier', loads: [...row(18, -20, 12.4, -50), ...row(11, -20, 12.4, -82)], battery: row(6, 118, 12.4, -82) },
  'chassis-delta-dps-2900b-48-3': { role: 'rectifier', loads: [[-92, 30], [-92, 12], [18, 30], [18, 12]], battery: [[128, 30], [128, 12]] },
  'chassis-huawei-dcdu-12b': { role: 'distribution', loads: row(10, -138, 30, -8.5), input: [[-198, -3], [-176, -3]] },
  'chassis-pylontech-us2000c': { role: 'battery', loads: [], poles: [[[37, -10], [135, -10]], [[77, -10], [176, -10]]], earth: [-205, 2] },
};

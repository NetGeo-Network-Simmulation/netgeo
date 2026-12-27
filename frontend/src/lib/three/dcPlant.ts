/** Where -48 V gear takes its cables, per chassis model: front-panel positions in millimetres from the panel centre (x right,
 *  y up), the same figures the Blender builders draw the breakers and terminals at. */
import type { ChassisFamily } from './bootAssets';

type Spot = readonly [number, number];
export interface DcTerminals {
  role: 'rectifier' | 'distribution' | 'battery';
  /** Load outputs, one -48 V / return pair each. */
  loads: readonly Spot[];
  /** Its cables are made off inside and leave through the back, `out` high and `rear` behind the front. With `clamp`: depths behind the
   *  front of the box clamps on the breakers and on the neutral bar, and of the studs of the positive bar; the loads are then given at
   *  the top of the breakers, and `FEEDER_POLES` of them bridged carry a thick cable. Without: how they are made off is not published. */
  inside?: { out: number; rear: number; clamp?: { breaker: number; neutral: number; stud: number } };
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
  // Vertiv NetSure 7100 installation manual 10097821-01-UM, 4.5: -48 V into the top terminal of the breaker, return to the neutral bar, out at the top of the rear
  'chassis-vertiv-netsure-7100-17k5': { role: 'rectifier', loads: row(29, 208, -13, 74), battery: row(4, -169, -13, 74), inside: { out: 98.5, rear: 442, clamp: { breaker: 52, neutral: 100, stud: 138 } } },
  'chassis-delta-dps-2900b-48-3': { role: 'rectifier', loads: [[-92, 30], [-92, 12], [18, 30], [18, 12]], battery: [[128, 30], [128, 12]], inside: { out: 33, rear: 323 } }, // Delta, CellD 100: "connections are easily accessible from the top or optionally on the rear panel"
  'chassis-huawei-dcdu-12b': { role: 'distribution', loads: row(10, -138, 30, -8.5), input: [[-198, -3], [-176, -3]] },
  'chassis-pylontech-us2000c': { role: 'battery', loads: [], poles: [[[37, -10], [135, -10]], [[77, -10], [176, -10]]], earth: [-205, 2] },
};

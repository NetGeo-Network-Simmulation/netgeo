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
  inside?: { out: number; rear: number; clamp?: { breaker: number; neutral: number; stud: number }; /** Room for cables in it: under the cover, and above the breakers and bars, which end `to` behind the front. */ room?: { cover: number; bars: number; to: number } };
  /** Rectifier plant: breakers for the battery strings. */
  battery?: readonly Spot[];
  /** Distribution unit: its -48 V and return input studs. */
  input?: readonly [Spot, Spot];
  /** Battery: two parallel pairs, `[negative, positive]` each; one towards the plant, one towards the next battery. */
  poles?: readonly [readonly [Spot, Spot], readonly [Spot, Spot]];
  earth?: Spot;
  /** The handles of its breakers: where the axis is from the terminal of the same breaker (mm, `out` = before the front), how big the
   *  paddle is, how large an area takes the click, and whether it is thrown sideways instead of up. */
  lever?: { dx?: number; dy: number; out: number; wide: number; long: number; area: readonly [number, number]; flat?: boolean; colour: number };
}

const row = (n: number, x0: number, pitch: number, y: number): Spot[] => Array.from({ length: n }, (_, i) => [x0 + pitch * i, y] as const);

export const DC_TERMINALS: Partial<Record<ChassisFamily, DcTerminals>> = {
  // Vertiv NetSure 7100 installation manual 10097821-01-UM, 4.5: -48 V into the top terminal of the breaker, return to the neutral bar, out at the top of the rear
  'chassis-vertiv-netsure-7100-17k5': { role: 'rectifier', loads: row(29, 208, -13, 74), battery: row(4, -169, -13, 74), inside: { out: 94, rear: 442, clamp: { breaker: 52, neutral: 100, stud: 138 }, room: { cover: 104.5, bars: 74.5, to: 155 } }, lever: { dy: -45.6, out: -21, wide: 6.4, long: 12, area: [12.6, 45], colour: 0xf4f4f0 } },
  'chassis-delta-dps-2900b-48-3': { role: 'rectifier', loads: [[-92, 30], [-92, 12], [18, 30], [18, 12]], battery: [[128, 30], [128, 12]], inside: { out: 33, rear: 323 }, lever: { dy: 0, out: 0.5, wide: 4.2, long: 5, area: [27, 16], flat: true, colour: 0xc9ccd0 } }, // Delta, CellD 100: "connections are easily accessible from the top or optionally on the rear panel"
  'chassis-huawei-dcdu-12b': { role: 'distribution', loads: row(10, -138, 30, -8.5), input: [[-198, -3], [-176, -3]], lever: { dy: 17, out: 4.2, wide: 8, long: 6, area: [21, 13], colour: 0x3a3a40 } },
  'chassis-pylontech-us2000c': { role: 'battery', loads: [], poles: [[[37, -10], [135, -10]], [[77, -10], [176, -10]]], earth: [-205, 2] },
};

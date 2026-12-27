/** -48 V feeders between racks: which rectifier feeds which distribution unit, and the pair of cables that carries it. */
import { DC_TERMINALS } from './dcPlant';
import type { RackBay } from './rack3d';

/** H07RN-F single-core cable, Nexans TRIFLEX datasheet: size mm², largest outer diameter mm, conductor resistance at 20 °C Ω/km, current laid fixed in free air at 30 °C, A. */
const CORE1 = [[6, 9.8, 3.3, 55], [10, 11.9, 1.91, 76], [16, 13.4, 1.21, 102], [25, 15.8, 0.78, 129], [35, 17.9, 0.554, 161]] as const; // the input of a DCDU-12B takes one pair of at most 35 mm²
/** Copper at the 60 °C a rubber cable may reach, against 20 °C (IEC 60228 temperature correction). */
const WARM = 1 + 0.00393 * 40;
/** ETSI EN 300 132-2 V2.4.6: nominal voltage; protection at 1.5 times the largest steady current (4.6); the supply network it is tested against drops no more than 1 V. */
export const DC_NOMINAL_V = 48, DC_PROTECTION = 1.5, DC_DROP_V = 1;
/** Rated input of the Huawei DCDU-12B: what a feeder is sized for when the draw of a device is not published. */
const UNIT_INPUT_A = 160;

export interface DcCable { size: string; odM: number; bendM: number; amps: number; protectA: number; ohmPerM: number }
export const dcDrop = (c: Pick<DcCable, 'amps' | 'ohmPerM'>, lengthM: number) => 2 * lengthM * c.ohmPerM * c.amps;
/** The thinnest pair that carries what its protection lets through and drops no more than 1 V over `lengthM`; the thickest one if none does. */
export function dcCable(watts: number | null | undefined, lengthM: number): DcCable {
  const amps = watts == null ? UNIT_INPUT_A / DC_PROTECTION : watts / DC_NOMINAL_V, protectA = amps * DC_PROTECTION;
  const of = (r: (typeof CORE1)[number]): DcCable => ({ size: `2x1x${r[0]}`, odM: r[1] / 1000, bendM: (r[1] * 4) / 1000, amps, protectA, ohmPerM: (r[2] / 1000) * WARM });
  return of(CORE1.find((r) => r[3] >= protectA && dcDrop(of(r), lengthM) <= DC_DROP_V) ?? CORE1.at(-1)!);
}

/** One feeder: from a breaker of `dev` in rack `from`, or from the building's DC panel, to distribution unit `unit` of rack `to`. */
export interface DcFeeder { id: string; to: string; unit: number; side: 'A' | 'B'; from?: string; dev?: string; /** Place among the feeders of that rectifier. */ nth: number; cable: DcCable; label: string; /** Name of its breaker (backend: Rack.breakers). */ circuit: string }

/** Small breaker places a feeder takes on a rectifier shelf that has a row of them. */
export const FEEDER_POLES = 4;
const room = (places: number) => (places > 4 ? Math.floor(places / FEEDER_POLES) : places);
const plantOf = (b: RackBay, role: string) => b.devices.filter((d) => d.chassisAsset && DC_TERMINALS[d.chassisAsset]?.role === role);
/** Every distribution unit without a rectifier in its own rack takes its supply from one elsewhere: A from the first, B from the second when there is one. */
export function dcFeeders(racks: readonly RackBay[], unitsOf: (b: RackBay) => readonly ('A' | 'B')[], reachM: number): DcFeeder[] {
  const sources = racks.flatMap((b) => plantOf(b, 'rectifier').map((d) => ({ rack: b.key, dev: d.id, free: room(DC_TERMINALS[d.chassisAsset!]!.loads.length), used: 0 })));
  return racks.flatMap((b) => {
    if ((b.powerDomain ?? 'ac') === 'ac' || b.enclosure === 'outdoor-nema' || plantOf(b, 'rectifier').length) return [];
    const own = plantOf(b, 'distribution');
    return unitsOf(b).map((side, unit): DcFeeder => {
      const order = side === 'B' ? [...sources.slice(1), ...sources.slice(0, 1)] : sources, at = order.find((s) => s.used < s.free);
      return { id: `${b.key}:${unit}`, to: b.key, unit, side, from: at?.rack, dev: at?.dev, nth: at ? at.used++ : 0, cable: dcCable(b.dcLoadW, reachM), label: b.name ?? 'rack', circuit: own[unit] ? `node:${own[unit].id}` : `rack:${b.key}:${side}` };
    });
  });
}

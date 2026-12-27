/**
 * Physical cable classes for the rack scene: real outer diameter (not the
 * exaggerated render radius in MEDIA.r), and the bend-radius rule that applies to
 * the class. Sources and UNVERIFIED
 * marks: memory-vault/research/netgeo-rack-cables-2026-11-08.md.
 */
export type CableClass = 'copper' | 'fiber' | 'twinax' | 'power';

export interface CableSpec {
  cls: CableClass;
  /** physical outer diameter of the cable (one leg for a duplex fibre cord), metres */
  odM: number;
  /** minimum bend radius = factor x odM (installed / dynamic, see research note) */
  bendFactor: number;
}

/** copper UTP 4xOD (TIA-568.2-D), fibre patch cord 10xOD, twinax/AOC 5xOD (vendor
 *  datasheets), power 5xOD. Cat6A patch cord OD 6.0 mm (RC23: the 6.8 mm horizontal-cable figure read as a thick tube); 2.0 mm per fibre leg; coax RG-58 class 5 mm. */
export const CABLE_SPEC: Record<string, CableSpec> = {
  cat6a: { cls: 'copper', odM: 0.006, bendFactor: 4 },
  cat6a_xc: { cls: 'copper', odM: 0.0068, bendFactor: 4 },
  cat6a_oob: { cls: 'copper', odM: 0.006, bendFactor: 4 },
  coax: { cls: 'copper', odM: 0.008, bendFactor: 4 },
  os2: { cls: 'fiber', odM: 0.002, bendFactor: 10 },
  os2apc: { cls: 'fiber', odM: 0.002, bendFactor: 10 },
  om3: { cls: 'fiber', odM: 0.002, bendFactor: 10 },
  om4: { cls: 'fiber', odM: 0.002, bendFactor: 10 },
  om5: { cls: 'fiber', odM: 0.002, bendFactor: 10 },
  mpo: { cls: 'fiber', odM: 0.003, bendFactor: 10 },
  dac: { cls: 'twinax', odM: 0.006, bendFactor: 5 },
  aoc: { cls: 'twinax', odM: 0.0035, bendFactor: 5 },
  pwrA: { cls: 'power', odM: 0.0076, bendFactor: 5 },
  pwrB: { cls: 'power', odM: 0.0076, bendFactor: 5 },
  pwrDC: { cls: 'power', odM: 0.0063, bendFactor: 4 }, // Lapp H07V-K 10 mm2: 6.3 mm, 4 x OD up to 8 mm
  pwrDCrtn: { cls: 'power', odM: 0.0063, bendFactor: 4 },
  pwrBatP: { cls: 'power', odM: 0.0076, bendFactor: 5 },
  pwrBatN: { cls: 'power', odM: 0.0076, bendFactor: 5 },
  pwrPE: { cls: 'power', odM: 0.004, bendFactor: 5 },
};

/** Smallest bend radius (m) the class allows for `mediaKey`; undefined when unknown. */
export function bendFloorM(mediaKey: string): number | undefined {
  const s = CABLE_SPEC[mediaKey];
  return s && s.odM * s.bendFactor;
}

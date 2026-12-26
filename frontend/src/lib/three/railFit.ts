import * as THREE from 'three';
import { getVisualChassis } from './bootAssets';

/** Front face of the front rails, metres behind the cabinet front. A unit's ears lie flat on it (EIA-310). */
export const RAIL_FACE = 0.0932;
/** Front of a 3 mm ear on that rail: the plane every unit is hung by. */
export const EAR_FRONT = 0.09;
const OPENING = 0.2262; // half the clear width between the rails: what is wider than this in a model is its mounting ears

export interface RailFit {
  /** Model z of the front of its ears. */
  front: number;
  /** From the ears to the back of the model. */
  depth: number;
  /** False: the model has nothing to screw to a 19-inch rail, it stands on a shelf. */
  ears: boolean;
}
const known = new Map<string, RailFit | null>();

/** Where a device model has its mounting ears, measured on the model itself, so it hangs right whatever origin it was built with. */
export function railFit(family: string | undefined, publishedDepthM?: number): RailFit | null {
  if (!family) return null;
  const key = `${family}|${publishedDepthM ?? ''}`, hit = known.get(key);
  if (hit !== undefined) return hit;
  const model = getVisualChassis(family as never, true);
  if (!model) return null; // not loaded yet
  model.updateMatrixWorld(true);
  const p = new THREE.Vector3(), all = new THREE.Box3(), ear = new THREE.Box3();
  model.traverse((o) => {
    const m = o as THREE.Mesh;
    if (!m.isMesh) return;
    const a = m.geometry.getAttribute('position');
    for (let i = 0; i < a.count; i++) {
      p.fromBufferAttribute(a, i).applyMatrix4(m.matrixWorld);
      all.expandByPoint(p);
      if (Math.abs(p.x) > OPENING && !/-screw/.test((m.material as THREE.Material).name)) ear.expandByPoint(p); // the ear itself, not the screw head on it
    }
  });
  let fit: RailFit | null = null;
  if (!all.isEmpty()) {
    const ears = !ear.isEmpty(), thick = ears ? ear.max.z - ear.min.z : 0;
    // plain ears: their front. Side parts that run to the rear (slides, a body as wide as its ears) hide it: then the published body,
    // whose front stands on the rail while latches reach further out
    const front = ears ? (thick > 0.09 && publishedDepthM ? Math.min(ear.max.z, publishedDepthM / 2) : ear.max.z) : all.max.z;
    fit = { front, depth: front - all.min.z, ears };
  }
  known.set(key, fit);
  return fit;
}

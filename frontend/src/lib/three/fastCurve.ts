import * as THREE from 'three';

/**
 * A cable is sampled from end to end many times, and three.js works out the cubic of a stretch again (four roots, twelve divisions) for
 * every point on it. The cubic of the stretch sampled last is kept with the curve; it is used again only while the four points that
 * make it are where they were, so the result is the same to the last bit.
 */
type Curve = THREE.CatmullRomCurve3 & { lastStretch?: Float64Array };
const plain = THREE.CatmullRomCurve3.prototype.getPoint;
const first = new THREE.Vector3(), last = new THREE.Vector3();

function cubic(out: Float64Array, o: number, x0: number, x1: number, x2: number, x3: number, dt0: number, dt1: number, dt2: number): void {
  let t1 = (x1 - x0) / dt0 - (x2 - x0) / (dt0 + dt1) + (x2 - x1) / dt1, t2 = (x2 - x1) / dt1 - (x3 - x1) / (dt1 + dt2) + (x3 - x2) / dt2;
  t1 *= dt1; t2 *= dt1;
  out[o] = x1; out[o + 1] = t1; out[o + 2] = -3 * x1 + 3 * x2 - 2 * t1 - t2; out[o + 3] = 2 * x1 - 2 * x2 + t1 + t2;
}

THREE.CatmullRomCurve3.prototype.getPoint = function getPoint(this: Curve, t: number, target = new THREE.Vector3()) {
  const pts = this.points, l = pts.length;
  if (this.closed || this.curveType !== 'centripetal' || l < 2) return plain.call(this, t, target);
  const p = (l - 1) * t;
  let i = Math.floor(p), w = p - i;
  if (w === 0 && i === l - 1) { i = l - 2; w = 1; }
  if (i < 0 || i > l - 2) return plain.call(this, t, target);
  const p1 = pts[i]!, p2 = pts[i + 1]!, p0 = i > 0 ? pts[i - 1]! : first.subVectors(p1, p2).add(p1), p3 = i + 2 < l ? pts[i + 2]! : last.subVectors(p2, p1).add(p2);
  const c = (this.lastStretch ??= new Float64Array(24));
  if (!(c[12] === p0.x && c[13] === p0.y && c[14] === p0.z && c[15] === p1.x && c[16] === p1.y && c[17] === p1.z
    && c[18] === p2.x && c[19] === p2.y && c[20] === p2.z && c[21] === p3.x && c[22] === p3.y && c[23] === p3.z)) {
    let dt0 = Math.pow(p0.distanceToSquared(p1), 0.25), dt1 = Math.pow(p1.distanceToSquared(p2), 0.25), dt2 = Math.pow(p2.distanceToSquared(p3), 0.25);
    if (dt1 < 1e-4) dt1 = 1; // repeated points
    if (dt0 < 1e-4) dt0 = dt1;
    if (dt2 < 1e-4) dt2 = dt1;
    cubic(c, 0, p0.x, p1.x, p2.x, p3.x, dt0, dt1, dt2); cubic(c, 4, p0.y, p1.y, p2.y, p3.y, dt0, dt1, dt2); cubic(c, 8, p0.z, p1.z, p2.z, p3.z, dt0, dt1, dt2);
    p0.toArray(c, 12); p1.toArray(c, 15); p2.toArray(c, 18); p3.toArray(c, 21);
  }
  const w2 = w * w, w3 = w2 * w;
  return target.set(c[0]! + c[1]! * w + c[2]! * w2 + c[3]! * w3, c[4]! + c[5]! * w + c[6]! * w2 + c[7]! * w3, c[8]! + c[9]! * w + c[10]! * w2 + c[11]! * w3);
};

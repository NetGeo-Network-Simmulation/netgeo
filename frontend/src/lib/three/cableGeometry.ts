/** Cable jackets with moulded strain reliefs that bend with the cable: one swept mesh per cable (one draw call), rings only
 *  where the path curves or the profile changes, boot colour in the vertex colours. */
import * as THREE from 'three';

/** One terminated end, measured along the cable from its plug's face. */
export interface CableEnd {
  /** Where the jacket leaves the rigid plug body. */
  free: number;
  /** Strain relief: length, radius at the plug and at the cable; omitted = bare jacket. */
  boot?: { length: number; r0: number; r1: number; ribbed?: boolean };
  /** Two-leg cords: half the distance between the legs at the plug (they close up behind the boots). */
  spread?: number;
  /** Boot colour divided by jacket colour (linear), the material carries the jacket colour. */
  tint?: readonly [number, number, number];
  /** Coloured marker sleeve on the jacket (feed or polarity), centred `at` metres from the plug's face. */
  band?: { at: number; length: number; tint: readonly [number, number, number] };
}

interface Path { p: THREE.Vector3[]; s: number[]; length: number }

/** The curve as a polyline that is dense only in its bends. */
function flatten(curve: THREE.Curve<THREE.Vector3>): Path {
  const p: THREE.Vector3[] = [];
  const push = (v: THREE.Vector3) => { if (!p.length || p[p.length - 1]!.distanceToSquared(v) > 1e-10) p.push(v); };
  const sample = (c: THREE.Curve<THREE.Vector3>) => {
    if (c instanceof THREE.LineCurve3) { push(c.v1.clone()); push(c.v2.clone()); return; }
    const probe = Array.from({ length: 13 }, (_, i) => c.getPoint(i / 12));
    let turn = 0;
    for (let i = 2; i < probe.length; i++) {
      turn += probe[i]!.clone().sub(probe[i - 1]!).angleTo(probe[i - 1]!.clone().sub(probe[i - 2]!));
    }
    const n = Math.max(4, Math.min(48, Math.ceil(turn / 0.11)));
    for (let i = 0; i <= n; i++) push(c.getPoint(i / n));
  };
  if (curve instanceof THREE.CurvePath) for (const c of curve.curves as THREE.Curve<THREE.Vector3>[]) sample(c);
  else {
    const dense = curve.getSpacedPoints(Math.max(48, Math.min(1600, Math.ceil(curve.getLength() / 0.005))));
    let kept = 0;
    dense.forEach((v, i) => { // drop points a straight chord already covers
      const next = dense[i + 1];
      if (!i || !next) { push(v); kept = i; return; }
      const chord = v.clone().sub(dense[kept]!), ahead = next.clone().sub(v);
      if (chord.angleTo(ahead) > 0.03 || chord.length() > 0.025) { push(v); kept = i; }
    });
  }
  const s = [0];
  for (let i = 1; i < p.length; i++) s.push(s[i - 1]! + p[i]!.distanceTo(p[i - 1]!));
  return { p, s, length: s[s.length - 1]! };
}

interface Ring { s: number; r: number; slope: number; boot: number; tint?: readonly [number, number, number] }

const smooth = (t: number) => { const x = Math.min(1, Math.max(0, t)); return x * x * (3 - 2 * x); };

/** Radius profile of one boot as [distance from its plug end, radius]: a taper cut by shallow grooves. */
function bootProfile(b: NonNullable<CableEnd['boot']>): [number, number][] {
  const at = (x: number) => b.r0 + (b.r1 - b.r0) * (x / b.length) ** 0.85;
  if (!b.ribbed) return Array.from({ length: 6 }, (_, i) => [(b.length * i) / 5, at((b.length * i) / 5)] as [number, number]);
  const out: [number, number][] = [[0, at(0)]];
  const pitch = 0.0026, lead = Math.min(0.004, b.length * 0.25);
  for (let x = lead; x + pitch < b.length - 0.0015; x += pitch) {
    out.push([x, at(x)], [x + 0.0003, at(x) * 0.8], [x + 0.0011, at(x) * 0.8], [x + 0.0014, at(x + 0.0014)]);
  }
  out.push([b.length - 0.0004, at(b.length)], [b.length, at(b.length) * 0.9]);
  return out;
}

/** Sweep `legs` round jackets of radius `r` along `curve`; `ends` = [start, end] plugs. */
export function cableGeometry(
  curve: THREE.Curve<THREE.Vector3>, r: number, legs: 1 | 2, ends: readonly [CableEnd | undefined, CableEnd | undefined] = [undefined, undefined], sides = 10,
  /** Second colour of a two-coloured jacket, divided by the first: down one half of it, as on green-and-yellow earth. */
  stripe?: readonly [number, number, number],
): THREE.BufferGeometry {
  const path = flatten(curve);
  const L = path.length;
  const rings: Ring[] = [];
  const zone = ends.map((e) => (e ? [e.free, e.free + (e.boot?.length ?? 0)] as const : [0, 0] as const));
  const from = zone[0]![0], to = L - zone[1]![0];
  const bootA = zone[0]![1], bootB = L - zone[1]![1];
  const add = (end: 0 | 1) => {
    const e = ends[end];
    if (e?.band) {
      const { at, length, tint } = e.band;
      const steps = [[0, 0.98], [0.0006, 1.14], ...[1, 2, 3].map((k) => [(length * k) / 4, 1.14]), [length - 0.0006, 1.14], [length, 0.98]] as const;
      for (const [x, k] of steps) rings.push({ s: end ? L - at + length / 2 - x : at - length / 2 + x, r: r * k, slope: 0, boot: end + 3, tint });
    }
    if (!e?.boot) return;
    for (const [x, rad] of bootProfile(e.boot)) rings.push({ s: end ? to - x : from + x, r: rad, slope: 0, boot: end + 1, tint: e.tint });
  };
  add(0); add(1);
  // jacket: every bend vertex between the boots, plus the ring that slides into each boot (or plug)
  rings.push({ s: Math.max(from, bootA - 0.001), r, slope: 0, boot: 0 });
  path.s.forEach((s) => { if (s > bootA && s < bootB) rings.push({ s, r, slope: 0, boot: 0 }); });
  if (legs === 2) { // the legs close up over the first centimetres: give that stretch rings of its own
    for (let k = 1; k <= 8; k++) for (const s of [bootA + k * 0.005, bootB - k * 0.005]) if (s > bootA && s < bootB) rings.push({ s, r, slope: 0, boot: 0 });
  }
  rings.push({ s: Math.min(to, bootB + 0.001), r, slope: 0, boot: 0 });
  // boot rings must also follow a bend that starts inside the boot
  const part = (b: Ring['boot']) => rings.filter((x) => x.boot === b).sort((a, c) => a.s - c.s);
  const strips = [part(1), part(0), part(2), part(3), part(4)].filter((x) => x.length > 1);
  for (const strip of strips) {
    if (!strip[0]!.boot) continue;
    strip.forEach((x, i) => {
      const a = strip[Math.max(0, i - 1)]!, c = strip[Math.min(strip.length - 1, i + 1)]!;
      x.slope = c.s - a.s > 1e-6 ? (c.r - a.r) / (c.s - a.s) : 0;
    });
  }

  // frames: start with the pair side by side along x, transport it, and share the leftover twist out so it ends that way too
  const tan = path.p.map((_, i) => {
    const a = path.p[Math.max(0, i - 1)]!, c = path.p[Math.min(path.p.length - 1, i + 1)]!;
    return c.clone().sub(a).normalize();
  });
  const flat = (t: THREE.Vector3) => {
    const x = new THREE.Vector3(1, 0, 0).addScaledVector(t, -t.x);
    return x.lengthSq() > 0.05 ? x.normalize() : new THREE.Vector3(0, 0, 1).addScaledVector(t, -t.z).normalize();
  };
  const side = [flat(tan[0]!)];
  const q = new THREE.Quaternion();
  for (let i = 1; i < tan.length; i++) side.push(side[i - 1]!.clone().applyQuaternion(q.setFromUnitVectors(tan[i - 1]!, tan[i]!)).normalize());
  const last = tan.length - 1, want = flat(tan[last]!);
  if (want.dot(side[last]!) < 0) want.negate();
  const twist = Math.atan2(new THREE.Vector3().crossVectors(side[last]!, want).dot(tan[last]!), side[last]!.dot(want));
  if (legs === 2) side.forEach((v, i) => v.applyAxisAngle(tan[i]!, twist * smooth(path.s[i]! / L)));

  const pos: number[] = [], nor: number[] = [], col: number[] = [], idx: number[] = [];
  const c = new THREE.Vector3(), t = new THREE.Vector3(), n = new THREE.Vector3(), b = new THREE.Vector3(), d = new THREE.Vector3();
  const spreadAt = (s: number) => {
    let half = r;
    for (const [e, x, z] of [[ends[0], s - from, bootA - from], [ends[1], to - s, to - bootB]] as const) {
      if (e?.spread) half += (e.spread - r) * (1 - smooth((x - z * 0.5) / 0.045));
    }
    return half;
  };
  for (let leg = 0; leg < legs; leg++) {
    for (const strip of strips) {
      const base = pos.length / 3;
      let k = 1;
      for (const ring of strip) {
        const s = Math.min(L, Math.max(0, ring.s));
        while (k < path.s.length - 1 && path.s[k]! < s) k++;
        const f = (s - path.s[k - 1]!) / Math.max(1e-9, path.s[k]! - path.s[k - 1]!);
        c.lerpVectors(path.p[k - 1]!, path.p[k]!, f);
        t.lerpVectors(tan[k - 1]!, tan[k]!, f).normalize();
        n.lerpVectors(side[k - 1]!, side[k]!, f);
        n.addScaledVector(t, -n.dot(t)).normalize();
        b.crossVectors(t, n);
        if (legs === 2) c.addScaledVector(n, (leg ? 1 : -1) * spreadAt(s));
        const tint = ring.tint;
        const m = Math.hypot(1, ring.slope);
        for (let i = 0; i <= sides; i++) {
          const a = (i / sides) * Math.PI * 2;
          d.set(0, 0, 0).addScaledVector(n, Math.cos(a)).addScaledVector(b, Math.sin(a));
          pos.push(c.x + d.x * ring.r, c.y + d.y * ring.r, c.z + d.z * ring.r);
          nor.push((d.x - t.x * ring.slope) / m, (d.y - t.y * ring.slope) / m, (d.z - t.z * ring.slope) / m);
          if (tint) col.push(...tint); else if (stripe && Math.sin(a) < -0.1) col.push(...stripe); else col.push(1, 1, 1);
        }
      }
      for (let j = 0; j < strip.length - 1; j++) {
        for (let i = 0; i < sides; i++) {
          const v = base + j * (sides + 1) + i, w = v + sides + 1;
          idx.push(v, v + 1, w, w, v + 1, w + 1);
        }
      }
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3));
  g.setAttribute('color', new THREE.Float32BufferAttribute(col, 3));
  g.setIndex(idx);
  return g;
}

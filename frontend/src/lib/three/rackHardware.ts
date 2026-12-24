/**
 * Rack hardware: EIA-310 hole pattern, mounting screws and cage nuts,
 * horizontal cable-manager slots and 0U PDU outlet layout. Pure numbers plus
 * small geometry builders; rack3d.ts merges the output so draw calls stay flat.
 *
 * Sources: ANSI/EIA-310-D (vertical hole pitch 5/8, 5/8, 1/2 in per 1.75 in
 * rack unit; 465.1 mm hole-centre width; 9.5 mm square holes), cited in
 * memory-vault/research/netgeo-rack-cables-2026-11-08.md. UNVERIFIED items are
 * marked inline: PDU outlet counts/pitches and cage-nut/screw head sizes are
 * authored visual values, not vendor datasheet numbers.
 */
import * as THREE from 'three';

export const U_M = 0.04445;
/** Hole centres inside one rack unit, metres above the U's lower boundary:
 *  gaps 15.875 / 15.875 / 12.7 mm (the 12.7 mm gap straddles the U boundary). */
export const EIA_HOLE_OFFSETS_M = [0.00635, 0.022225, 0.0381] as const;
export const EIA_HOLE_SQUARE_M = 0.0095;
/** Rail zone starts this far above the floor (rack3d buildRack). */
export const RAIL_BASE_M = 0.055;

/** Nominal EIA envelope for a device placed at `u` for `h` rack units. */
export function rackUnitYRange(u: number, h: number): [number, number] {
  return [RAIL_BASE_M + (u - 1) * U_M, RAIL_BASE_M + (u + h - 1) * U_M];
}

/** Y (rack-local metres) of the three hole centres of unit `u` (1 = bottom). */
export function eiaHoleYs(u: number): number[] {
  return EIA_HOLE_OFFSETS_M.map((o) => RAIL_BASE_M + (u - 1) * U_M + o);
}

/** Screw positions for a device occupying `h` units from `u`: the lowest hole of
 *  its bottom unit and the highest hole of its top unit, per side (2 per side on
 *  a 1U device uses its first and third hole). */
export function mountHoleYs(u: number, h: number): number[] {
  return [eiaHoleYs(u)[0]!, eiaHoleYs(u + h - 1)[2]!];
}

/** Free single-U slots that can hold a 1U horizontal cable manager: at most
 *  one per `every` occupied units, never U1, never inside a device. */
export function pickManagerSlots(
  devices: readonly { u: number; h: number }[], totalU: number, every = 8,
): number[] {
  const busy = new Set<number>();
  for (const d of devices) for (let k = 0; k < d.h; k++) busy.add(d.u + k);
  const out: number[] = [];
  let since = 0;
  for (let u = 1; u <= totalU; u++) {
    if (busy.has(u)) { since++; continue; }
    if (u > 1 && since >= every) { out.push(u); since = 0; }
  }
  return out;
}

export type OutletKind = 'c13' | 'c19';
export interface PduOutlet { kind: OutletKind; y: number; w: number; h: number }
/** C19 pitch / C13 pitch and face sizes are authored (UNVERIFIED). */
const C19 = { w: 0.034, h: 0.0185, pitch: 0.04 };
const C13 = { w: 0.026, h: 0.0135, pitch: 0.032 };

/** Outlet rows of a 0U PDU `lengthM` tall: a C19 block at the bottom, C13 above
 *  (the usual high-power-first ordering). y is measured from the PDU's bottom. */
export function pduOutlets(lengthM: number): PduOutlet[] {
  const usable = Math.max(0, lengthM - 0.08);
  const n19 = Math.min(6, Math.floor((usable * 0.15) / C19.pitch));
  const n13 = Math.max(0, Math.floor((usable - n19 * C19.pitch) / C13.pitch));
  const out: PduOutlet[] = [];
  let y = 0.04 + C19.pitch / 2;
  for (let i = 0; i < n19; i++, y += C19.pitch) out.push({ kind: 'c19', y, w: C19.w, h: C19.h });
  y += (C13.pitch - C19.pitch) / 2;
  for (let i = 0; i < n13; i++, y += C13.pitch) out.push({ kind: 'c13', y, w: C13.w, h: C13.h });
  return out;
}

const place = (g: THREE.BufferGeometry, x: number, y: number, z: number) => g.translate(x, y, z);

/** Mounting screw heads (pan head, axis z) and cage nuts (square, behind the
 *  rail) for every rack-mounted device, as two plain geometry lists. */
export function mountHardware(
  devices: readonly { u: number; h: number }[], mountW: number, faceZ: number, railRearZ: number,
): THREE.BufferGeometry[] {
  const out: THREE.BufferGeometry[] = [];
  for (const d of devices) {
    for (const y of mountHoleYs(d.u, d.h)) {
      for (const sx of [-1, 1]) {
        const x = sx * mountW / 2;
        const head = new THREE.CylinderGeometry(0.0052, 0.0052, 0.0028, 6, 1, false).rotateX(Math.PI / 2);
        out.push(place(head, x, y, faceZ + 0.0035));
        out.push(place(new THREE.BoxGeometry(0.0125, 0.0125, 0.0035), x, y, railRearZ));
      }
    }
  }
  return out;
}

/** Finger comb of a horizontal cable manager: thin fingers along the top and bottom edge, each with a turned-in tip, so the
 *  leads lie in the open channel between them. */
export function fingerComb(width: number, h: number, y: number, z: number, reach: number, n: number): THREE.BufferGeometry[] {
  const out: THREE.BufferGeometry[] = [];
  for (let i = 0; i < n; i++) {
    const x = -width / 2 + 0.008 + (i * (width - 0.016)) / (n - 1);
    for (const s of [-1, 1]) {
      out.push(place(new THREE.BoxGeometry(0.0065, 0.0024, reach), x, y + s * (h / 2 - 0.002), z + reach / 2));
      out.push(place(new THREE.BoxGeometry(0.0095, h * 0.24, 0.0024), x, y + s * (h / 2 - 0.0008 - h * 0.12), z + reach - 0.0012));
    }
  }
  return out;
}

/** One horizontal cable manager at unit `u`: back bar plus finger comb, `n` fingers reaching `reach` metres toward the front. */
export function managerGeometry(
  u: number, width: number, faceZ: number, reach = 0.045, n = 14,
): THREE.BufferGeometry[] {
  const h = U_M - 0.0015, y = RAIL_BASE_M + (u - 0.5) * U_M;
  return [place(new THREE.BoxGeometry(width, h, 0.004), 0, y, faceZ + 0.002), ...fingerComb(width, h, y, faceZ + 0.004, reach, n)];
}

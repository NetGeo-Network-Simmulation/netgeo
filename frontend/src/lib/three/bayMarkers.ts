/**
 * Outlines of the module bays of one device, drawn over the picture: every bay on the side in view as a thin frame, the chosen one
 * as a strong frame. They say which opening a row of the module list stands for.
 */
import * as THREE from 'three';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';
import BAYS from './bays.json';
import type { DeviceInstancer } from './deviceInstancing';
import { getModuleAsset, moduleAnchor } from './moduleAssets';

export interface Bay { slotId: string; /** Middle of the opening, world metres. */ at: THREE.Vector3; w: number; h: number; /** +1: on the front, -1: on the back. */ outward: 1 | -1 }

/** Opening of a bay in metres, from the table the models are built with. */
export function baySize(chassis: string | undefined, slotId: string): [number, number] | undefined {
  const mm = (BAYS as unknown as Record<string, Record<string, [number, number]>>)[chassis ?? '']?.[slotId];
  return mm && [mm[0] / 1000, mm[1] / 1000];
}

export function baysOf(inst: DeviceInstancer, dev: string, chassis: string | undefined, slots: { id: string; part?: string | null }[]): Bay[] {
  return slots.flatMap(({ id, part }) => {
    const name = moduleAnchor(id), hit = name ? inst.anchorWorld(dev, name) : undefined;
    if (!hit) return [];
    let size = baySize(chassis, id);
    const asset = !size && part ? getModuleAsset(part) : undefined;
    if (asset) { const s = new THREE.Box3().setFromObject(asset).getSize(new THREE.Vector3()); size = [s.x, s.y]; }
    return [{ slotId: id, at: new THREE.Vector3().setFromMatrixPosition(hit.world), w: size?.[0] ?? 0.068, h: size?.[1] ?? 0.034, outward: hit.outward }];
  });
}

/** The bay under a point of the scene, if it lies on that side of the device. */
export function bayAt(bays: Bay[], p: THREE.Vector3, outward: 1 | -1): Bay | undefined {
  return bays.find((b) => b.outward === outward && Math.abs(p.x - b.at.x) <= b.w / 2 && Math.abs(p.y - b.at.y) <= b.h / 2);
}

const frame = (w: number, h: number, t: number) => {
  const bar = (bw: number, bh: number, x: number, y: number) => new THREE.PlaneGeometry(bw, bh).translate(x, y, 0);
  const parts = [bar(w + 2 * t, t, 0, h / 2 + t / 2), bar(w + 2 * t, t, 0, -h / 2 - t / 2), bar(t, h, -w / 2 - t / 2, 0), bar(t, h, w / 2 + t / 2, 0)];
  const out = mergeGeometries(parts, false)!;
  parts.forEach((g) => g.dispose());
  return out;
};

export class BayMarkers {
  readonly group = new THREE.Group();
  constructor() { this.group.name = 'bay-markers'; }

  /** `span`: half the height of the view in metres, so a frame keeps its thickness on screen. */
  show(bays: Bay[], chosen: string | null, side: 1 | -1, span: number, accent: number) {
    this.clear();
    for (const b of bays) {
      if (b.outward !== side) continue;
      const on = b.slotId === chosen;
      const material = new THREE.MeshBasicMaterial({ color: on ? accent : 0xffffff, transparent: true, opacity: on ? 1 : 0.55, depthTest: false, depthWrite: false, side: THREE.DoubleSide });
      const mesh = new THREE.Mesh(frame(b.w, b.h, span * (on ? 0.008 : 0.0028)), material);
      mesh.name = `bay-${b.slotId}`;
      mesh.position.copy(b.at);
      mesh.position.z += b.outward * 0.004;
      mesh.renderOrder = on ? 1002 : 1001;
      this.group.add(mesh);
    }
  }
  clear() {
    for (const m of this.group.children.splice(0) as THREE.Mesh[]) { m.geometry.dispose(); (m.material as THREE.Material).dispose(); }
  }
}

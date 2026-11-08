/**
 * Rack 3D hot-swap animation: a transient ghost of the module slides along its rail (latch release, ~1.5x its
 * depth, ease-out, fade) on removal and the reverse on insertion. The scene is rebuilt wholesale on a node change,
 * so the ghost is the only moving part; bay LEDs are static markers coloured by the backend power verdict.
 */
import * as THREE from 'three';
import { getModuleAsset, moduleAnchor } from './moduleAssets';
import type { DeviceDef } from './rack3d';
import type { DeviceInstancer } from './deviceInstancing';

export type Mount = { slotId: string; part: string };
export type SwapChange = { dev: string; slotId: string; part: string; kind: 'remove' | 'insert' };

export const LATCH_S = 0.12;
export const SLIDE_S = 0.6;
export const TRAVEL_DEPTHS = 1.5;
const PLACEHOLDER_DIMS = new THREE.Vector3(0.08, 0.04, 0.22); // used when a module GLB is missing; marked `placeholder`

export const easeOutCubic = (t: number) => 1 - (1 - Math.min(1, Math.max(0, t))) ** 3;

/** Slots whose part changed between two builds (blank parts count as empty). */
export function diffMounts(prev: DeviceDef[] | undefined, next: DeviceDef[]): SwapChange[] {
  if (!prev) return [];
  const live = (m?: Mount) => (m && !/blank/i.test(m.part) ? m.part : undefined);
  const before = new Map(prev.map((d) => [d.id, d]));
  const out: SwapChange[] = [];
  for (const dev of next) {
    const old = before.get(dev.id);
    if (!old) continue;
    const slots = new Set([...(old.moduleMounts ?? []), ...(dev.moduleMounts ?? [])].map((m) => m.slotId));
    for (const slotId of slots) {
      const a = live(old.moduleMounts?.find((m) => m.slotId === slotId));
      const b = live(dev.moduleMounts?.find((m) => m.slotId === slotId));
      if (a === b) continue;
      if (a) out.push({ dev: dev.id, slotId, part: a, kind: 'remove' });
      if (b) out.push({ dev: dev.id, slotId, part: b, kind: 'insert' });
    }
  }
  return out;
}

/** Slide offset (fraction of full travel, 0 = seated) and opacity at ``t`` seconds into a swap. */
export function swapFrame(kind: 'remove' | 'insert', t: number): { offset: number; opacity: number; done: boolean } {
  const p = easeOutCubic((t - LATCH_S) / SLIDE_S);
  if (kind === 'remove') return { offset: p, opacity: p < 0.6 ? 1 : 1 - (p - 0.6) / 0.4, done: t >= LATCH_S + SLIDE_S };
  return { offset: 1 - p, opacity: Math.min(1, 0.3 + p * 2), done: t >= LATCH_S + SLIDE_S };
}

const LED_COLORS = { off: 0x1a1a1a, amber: 0xffa500, green: 0x2ee66b } as const;

interface Ghost { obj: THREE.Object3D; base: THREE.Matrix4; axis: THREE.Vector3; travel: number; kind: 'remove' | 'insert'; t: number; mats: THREE.Material[] }

export class HotSwapAnimator {
  private ghosts: Ghost[] = [];
  constructor(private readonly root: THREE.Object3D, private readonly instancer: DeviceInstancer, private readonly reduced: boolean) {}

  /** Static LED marker per PSU/fan bay, coloured by power state (instant, never animated). */
  addLeds(defs: DeviceDef[]) {
    for (const dev of defs) for (const led of dev.bayLeds ?? []) {
      const anchor = this.place(dev.id, led.slotId);
      if (!anchor) continue;
      const mesh = new THREE.Mesh(new THREE.BoxGeometry(0.004, 0.004, 0.002), new THREE.MeshBasicMaterial({ color: LED_COLORS[led.state] }));
      mesh.name = `bay-led-${led.slotId}-${led.state}`;
      mesh.matrixAutoUpdate = false;
      mesh.matrix.copy(anchor.world).multiply(new THREE.Matrix4().makeTranslation(0.012, 0.012, anchor.outward * 0.004));
      this.root.add(mesh);
    }
  }

  play(changes: SwapChange[]) {
    if (this.reduced) return; // prefers-reduced-motion: the rebuilt scene is already the end state
    for (const c of changes) {
      const anchor = this.place(c.dev, c.slotId);
      if (!anchor) continue;
      const src = getModuleAsset(c.part);
      const obj = src ? src.clone(true) : new THREE.Mesh(new THREE.BoxGeometry(...PLACEHOLDER_DIMS.toArray()), new THREE.MeshStandardMaterial({ color: 0x8a8a8a, wireframe: true }));
      if (!src) obj.name = `placeholder-module-${c.part}`;
      const mats: THREE.Material[] = [];
      obj.traverse((o) => {
        const m = o as THREE.Mesh;
        if (!m.isMesh) return;
        const clone = (x: THREE.Material) => { const y = x.clone(); y.transparent = true; mats.push(y); return y; };
        m.material = Array.isArray(m.material) ? m.material.map(clone) : clone(m.material);
      });
      const depth = new THREE.Box3().setFromObject(obj).getSize(new THREE.Vector3()).z || PLACEHOLDER_DIMS.z;
      const wrap = new THREE.Group();
      wrap.name = `hotswap-${c.kind}-${c.slotId}`;
      wrap.matrixAutoUpdate = false;
      wrap.add(obj);
      this.root.add(wrap);
      const g: Ghost = { obj: wrap, base: anchor.world, axis: new THREE.Vector3(0, 0, anchor.outward), travel: depth * TRAVEL_DEPTHS, kind: c.kind, t: 0, mats };
      this.apply(g);
      this.ghosts.push(g);
    }
  }

  update(dt: number) {
    for (const g of this.ghosts) { g.t += dt; this.apply(g); }
    this.ghosts = this.ghosts.filter((g) => {
      if (!swapFrame(g.kind, g.t).done) return true;
      g.obj.removeFromParent();
      g.mats.forEach((m) => m.dispose());
      return false;
    });
  }

  get active() { return this.ghosts.length > 0; }

  private apply(g: Ghost) {
    const f = swapFrame(g.kind, g.t);
    const latch = g.t < LATCH_S ? Math.sin((g.t / LATCH_S) * Math.PI) * 0.002 : 0; // latch click: a 2 mm nudge
    g.obj.matrix.copy(g.base).multiply(new THREE.Matrix4().makeTranslation(0, 0, g.axis.z * (f.offset * g.travel + latch * (g.kind === 'remove' ? 1 : -1))));
    g.obj.matrixWorldNeedsUpdate = true;
    g.mats.forEach((m) => { m.opacity = f.opacity; });
  }

  private place(dev: string, slotId: string) {
    const name = moduleAnchor(slotId);
    const hit = name ? this.instancer.anchorWorld(dev, name) : undefined;
    if (!hit) return undefined;
    return { world: new THREE.Matrix4().multiplyMatrices(new THREE.Matrix4().copy(this.root.matrixWorld).invert(), hit.world), outward: hit.outward };
  }
}

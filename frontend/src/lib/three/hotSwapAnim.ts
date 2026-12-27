/**
 * Rack 3D hot-swap animation: a copy of the module slides along its rail (latch release, ~1.2x its depth) on
 * removal and the reverse on insertion; a swap does one after the other. The module that is already seated in the rebuilt scene
 * stays out of the picture until its copy has arrived. The scene is rebuilt wholesale on a node change and again when the model of a
 * new part has loaded, so what has not been shown to the end is handed to the next animator (`pending`).
 * Bay LEDs are static markers coloured by the backend power verdict.
 */
import * as THREE from 'three';
import { getModuleAsset, moduleAnchor } from './moduleAssets';
import type { DeviceDef } from './rack3d';
import type { DeviceInstancer } from './deviceInstancing';

export type Mount = { slotId: string; part: string };
export type SwapChange = { dev: string; slotId: string; part: string; kind: 'remove' | 'insert' };
/** A change and how far it has been shown, in seconds; negative = still waiting for the one before it. */
export type PendingSwap = { change: SwapChange; t: number };

export const LATCH_S = 0.18;
export const SLIDE_S = 0.85;
export const TRAVEL_DEPTHS = 1.2;

/** Hands move a module gently at both ends. */
export const easeInOut = (t: number) => { const p = Math.min(1, Math.max(0, t)); return p < 0.5 ? 2 * p * p : 1 - (2 - 2 * p) ** 2 / 2; };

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

/** Slide offset (fraction of full travel, 0 = seated) and whether it is there at all at ``t`` seconds into a swap. */
export function swapFrame(kind: 'remove' | 'insert', t: number): { offset: number; shown: boolean; done: boolean } {
  const q = Math.max(0, t);
  if (kind === 'remove') { const p = easeInOut((q - LATCH_S) / SLIDE_S); return { offset: p, shown: true, done: t >= LATCH_S + SLIDE_S }; }
  const p = easeInOut(q / SLIDE_S); // seats first, then the latch
  return { offset: 1 - p, shown: t >= 0, done: t >= LATCH_S + SLIDE_S };
}

/** Drawn as instances like the seated modules, so it uses the shader programs that are there already and starts without a pause. */
function movingCopy(src: THREE.Object3D): THREE.Group {
  const out = new THREE.Group();
  src.updateMatrixWorld(true);
  src.traverse((o) => {
    const m = o as THREE.Mesh;
    if (!m.isMesh) return;
    const im = new THREE.InstancedMesh(m.geometry, m.material, 1);
    im.setMatrixAt(0, new THREE.Matrix4().copy(src.matrixWorld).invert().multiply(m.matrixWorld));
    im.frustumCulled = false;
    im.raycast = () => {};
    out.add(im);
  });
  return out;
}

const LED_COLORS = { off: 0x1a1a1a, amber: 0xffa500, green: 0x2ee66b } as const;

interface Ghost { change: SwapChange; obj: THREE.Object3D; base: THREE.Matrix4; axis: THREE.Vector3; travel: number; kind: 'remove' | 'insert'; t: number; well?: THREE.Mesh }

export class HotSwapAnimator {
  private ghosts: Ghost[] = [];
  /** Changes whose model is still on its way: shown by the animator of the next build. */
  private waiting: PendingSwap[] = [];
  constructor(private readonly root: THREE.Object3D, private readonly instancer: DeviceInstancer, private readonly reduced: boolean, private readonly cords?: ReadonlyMap<string, ((hide: boolean) => void)[]>) {}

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

  play(changes: SwapChange[], carried: PendingSwap[] = []) {
    if (this.reduced) return; // prefers-reduced-motion: the rebuilt scene is already the end state
    const fresh = changes.map((change) => ({ change, t: change.kind === 'insert' && changes.some((o) => o.kind === 'remove' && o.dev === change.dev && o.slotId === change.slotId) ? -(LATCH_S + SLIDE_S) : 0 }));
    const slot = (c: SwapChange) => `${c.dev}/${c.slotId}`, taken = new Set(fresh.map((f) => slot(f.change)));
    const late = new Set<string>();
    for (const item of [...carried.filter((c) => !taken.has(slot(c.change))), ...fresh]) {
      const c = item.change, anchor = this.place(c.dev, c.slotId);
      if (!anchor) continue;
      const src = getModuleAsset(c.part);
      if (!src) { late.add(slot(c)); this.waiting.push({ change: c, t: Math.min(0, item.t) }); continue; }
      const obj = movingCopy(src);
      const depth = new THREE.Box3().setFromObject(obj).getSize(new THREE.Vector3()).z || 0.2;
      const wrap = new THREE.Group();
      wrap.name = `hotswap-${c.kind}-${c.slotId}`;
      wrap.matrixAutoUpdate = false;
      wrap.add(obj);
      this.root.add(wrap);
      const g: Ghost = { change: c, obj: wrap, base: anchor.world, axis: new THREE.Vector3(0, 0, anchor.outward), travel: Math.min(0.32, depth * TRAVEL_DEPTHS), kind: c.kind, t: item.t };
      this.apply(g);
      this.ghosts.push(g);
      this.away(c, true);
      g.well = this.well(anchor.world, anchor.outward, obj);
    }
    // a swap is one story: when half of it still has to load, the other half waits too
    for (const g of this.ghosts.filter((q) => late.has(slot(q.change)))) { this.waiting.push({ change: g.change, t: g.t }); this.drop(g); }
    this.ghosts = this.ghosts.filter((g) => !late.has(slot(g.change)));
  }

  /** What the next build has to take over. */
  pending(): PendingSwap[] { return [...this.waiting, ...this.ghosts.map((g) => ({ change: g.change, t: g.t }))]; }

  update(dt: number) {
    for (const g of this.ghosts) { g.t += Math.min(dt, 0.05); this.apply(g); } // a slow frame delays the movement instead of skipping it
    const over = this.ghosts.filter((g) => swapFrame(g.kind, g.t).done);
    if (!over.length) return;
    this.ghosts = this.ghosts.filter((g) => !over.includes(g));
    over.forEach((g) => this.drop(g));
  }

  /** The seated module and its cord stay out of the picture until the moving copy has arrived. */
  private away(c: SwapChange, hide: boolean) {
    this.instancer.hideModule(c.dev, c.slotId, hide);
    this.cords?.get(`${c.dev}/${c.slotId}`)?.forEach((f) => f(hide));
  }
  /** The dark inside of the open bay. */
  private well(world: THREE.Matrix4, outward: 1 | -1, module: THREE.Object3D) {
    const s = new THREE.Box3().setFromObject(module).getSize(new THREE.Vector3()), depth = Math.max(0.05, s.z);
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(s.x, s.y, depth), new THREE.MeshBasicMaterial({ color: 0x0b0c0e, side: THREE.BackSide }));
    mesh.name = 'open-bay';
    mesh.matrixAutoUpdate = false;
    mesh.matrix.copy(world).multiply(new THREE.Matrix4().makeTranslation(0, 0, -outward * (depth / 2 + 0.0005)));
    this.root.add(mesh);
    return mesh;
  }

  private drop(g: Ghost) {
    g.obj.traverse((o) => (o as THREE.InstancedMesh).isInstancedMesh && (o as THREE.InstancedMesh).dispose());
    g.obj.removeFromParent();
    if (g.well) { g.well.removeFromParent(); g.well.geometry.dispose(); (g.well.material as THREE.Material).dispose(); }
    const c = g.change;
    if (!this.ghosts.some((o) => o !== g && o.change.dev === c.dev && o.change.slotId === c.slotId)) this.away(c, false);
  }

  get active() { return this.ghosts.length > 0; }

  /** A supply is among them: its cord comes or goes with it, below the bay. */
  get corded() { return this.ghosts.some((g) => /^psu/.test(g.change.slotId)); }

  /** The part of the screen the modules move through, 0..1: left, bottom, right, top. */
  onScreen(cam: THREE.Camera): THREE.Vector4 {
    const box = new THREE.Box2(), p = new THREE.Vector3();
    cam.updateMatrixWorld();
    for (const g of this.ghosts) {
      // what stands out of the bay, and its mouth; the rest is inside the device
      const b = new THREE.Box3().setFromObject(g.obj, true), mouth = new THREE.Vector3().setFromMatrixPosition(g.base).applyMatrix4(this.root.matrixWorld).z;
      if (g.axis.z > 0) { b.min.z = mouth; b.max.z = Math.max(b.max.z, mouth + 0.02); } else { b.max.z = mouth; b.min.z = Math.min(b.min.z, mouth - 0.02); }
      for (let i = 0; i < 8; i++) {
        p.set(i & 1 ? b.max.x : b.min.x, i & 2 ? b.max.y : b.min.y, i & 4 ? b.max.z : b.min.z).project(cam);
        box.expandByPoint(new THREE.Vector2((p.x + 1) / 2, (p.y + 1) / 2));
      }
    }
    return new THREE.Vector4(box.min.x - 0.02, box.min.y - 0.02, box.max.x + 0.02, box.max.y + 0.02);
  }

  private apply(g: Ghost) {
    const f = swapFrame(g.kind, g.t);
    const click = g.kind === 'remove' ? g.t / LATCH_S : (g.t - SLIDE_S) / LATCH_S; // the latch: a 2 mm nudge before it leaves, or after it has seated
    const latch = click > 0 && click < 1 ? Math.sin(click * Math.PI) * 0.002 : 0;
    g.obj.visible = f.shown;
    g.obj.matrix.copy(g.base).multiply(new THREE.Matrix4().makeTranslation(0, 0, g.axis.z * (f.offset * g.travel + latch)));
    g.obj.matrixWorldNeedsUpdate = true;
  }

  private place(dev: string, slotId: string) {
    const name = moduleAnchor(slotId);
    const hit = name ? this.instancer.anchorWorld(dev, name) : undefined;
    if (!hit) return undefined;
    return { world: new THREE.Matrix4().multiplyMatrices(new THREE.Matrix4().copy(this.root.matrixWorld).invert(), hit.world), outward: hit.outward };
  }
}

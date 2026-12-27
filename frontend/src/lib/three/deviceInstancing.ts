/**
 * Per-SKU instancing + per-device LOD for the physical plant (3D-PERF-1).
 *
 * A Blender SKU is loaded once; every device of that SKU is one *instance* of one InstancedMesh per source mesh
 * (no `clone(true)` per device). A device's per-frame cost is therefore zero JS and ~0 extra draw calls.
 *
 * LOD is budget driven, recomputed only when the camera changes (applyView, O(n)):
 *   cull : outside the view, nothing drawn
 *   far  : one shared impostor box per model (baked face texture), no LEDs
 *   mid  : instanced chassis + LED shader
 *   near : mid + FRU modules + screen tile + button hit boxes (+ port hit boxes)
 * Scenes of <= LARGE_SCENE devices keep the exact pre-instancing look: everything is `near` at every zoom (no
 * impostor swap) and procedural devices are left alone.
 */
import * as THREE from 'three';
import { LED_W, LedPanel, ifnameResolver, isPowered, ledMaterial, parseLedNode, type LedSlot } from './ledPanel';
import { ScreenAtlas, slotUv } from './screenAtlas';
import type { PanelNodeState } from '@/api/panelState';

export type DeviceLod = 'cull' | 'far' | 'mid' | 'near';
export const NEAR_MAX = 24;
export const LARGE_SCENE = 200;
/** Max non-instanced (procedural) devices drawn above `far` in a large scene, summed by their own draw-call cost. */
export const PROC_BUDGET = 100;
/** Port hit boxes stay available for every in-view device while at most this many are in view (cable mode at rack zoom). */
export const FAR_PICK_MAX = 150;

export interface LodView {
  far: boolean;
  /** Visible world rectangle (x/y centre + half extents). Omitted = nothing is culled. */
  cx?: number; cy?: number; halfW?: number; halfH?: number;
}

interface SkuHooks {
  leds: LedSlot[];
  ifnameByOrdinal: Map<number, string>;
  buttons: { action: string; rel: THREE.Matrix4; size: [number, number] }[];
  screen?: { rel: THREE.Matrix4; kind?: string; size: [number, number] };
}
interface Part { name: string; geo: THREE.BufferGeometry; mat: THREE.Material | THREE.Material[]; rel: THREE.Matrix4 }
interface Sku {
  key: string; source: THREE.Object3D; parts: Part[]; led?: Part; hooks: SkuHooks;
  meshes: THREE.InstancedMesh[]; ledMesh?: THREE.InstancedMesh; ledRow?: THREE.InstancedBufferAttribute; entries: Entry[];
}
interface ModuleMount { slotId: string; part: string; asset: THREE.Object3D; anchorRel: THREE.Matrix4 }
interface Entry {
  dev: string; node: THREE.Object3D; world: THREE.Matrix4; x: number; y: number;
  sku?: Sku; imp: ImpBatch; impLocal: THREE.Matrix4; proc?: { group: THREE.Object3D; cost: number; ensure: (() => void)[] };
  vendor: string; ledRow: number; level: DeviceLod; dist: number;
  modules: ModuleMount[]; portLocal?: Float32Array; portCount: number;
}
interface ImpBatch { key: string; mat: () => THREE.Material; mesh?: THREE.InstancedMesh; entries: Entry[]; total: number }
interface ModBatch { part: string; parts: Part[]; meshes: THREE.InstancedMesh[]; items: { e: Entry; m: ModuleMount }[] }

/** Instance data changed: re-upload and drop the stale bounding volumes (InstancedMesh.raycast trusts them). */
function touch(m: THREE.InstancedMesh) { m.instanceMatrix.needsUpdate = true; m.boundingSphere = null; m.boundingBox = null; }
const _a = new THREE.Matrix4();
const _b = new THREE.Matrix4();
const rel = (root: THREE.Object3D, o: THREE.Object3D) => new THREE.Matrix4().copy(root.matrixWorld).invert().multiply(o.matrixWorld);

function partsOf(source: THREE.Object3D): { parts: Part[]; led?: Part } {
  const parts: Part[] = [];
  let led: Part | undefined;
  source.updateMatrixWorld(true);
  source.traverse((o) => {
    const m = o as THREE.Mesh;
    if (!m.isMesh || m.name.startsWith('cover_')) return; // a cover hangs on a hinge of its own (rack3d)
    const p = { name: m.name, geo: m.geometry, mat: m.material, rel: rel(source, o) };
    if (m.name === 'leds' && m.geometry.getAttribute('_ledidx')) led = p; else parts.push(p);
  });
  return { parts, led };
}

function hooksOf(source: THREE.Object3D): SkuHooks {
  const h: SkuHooks = { leds: [], ifnameByOrdinal: new Map(), buttons: [] };
  source.traverse((o) => {
    const u = o.userData as Record<string, unknown>;
    const slot = parseLedNode(o.name, u as { led_index?: number; palette?: string });
    if (slot) h.leds.push(slot);
    else if (/^port_\d+$/.test(o.name) && typeof u.ordinal === 'number' && typeof u.ifname === 'string') h.ifnameByOrdinal.set(u.ordinal, u.ifname);
    else if (o.name.startsWith('btn_')) h.buttons.push({
      action: (u.action as string) ?? o.name.slice(4), rel: rel(source, o),
      size: [((u.w_mm as number) ?? 10) / 1000, ((u.h_mm as number) ?? 6) / 1000],
    });
    else if (o.name === 'scr_main') {
      const px = (u.px as [number, number]) ?? [128, 64];
      const w = ((u.w_mm as number) ?? 40) / 1000;
      h.screen = { rel: rel(source, o), kind: u.kind as string | undefined, size: [w, ((u.h_mm as number) ?? (40 * px[1]) / px[0]) / 1000] };
    }
  });
  // a display without keys of its own is turned by a tap on the glass
  if (h.screen && !h.buttons.some((b) => b.action === 'down')) h.buttons.push({ action: 'down', rel: h.screen.rel, size: h.screen.size });
  return h;
}

export class DeviceInstancer {
  led?: LedPanel;
  atlas?: ScreenAtlas;
  readonly entries: Entry[] = [];
  private skus = new Map<string, Sku>();
  private imps = new Map<string, ImpBatch>();
  private mods = new Map<string, ModBatch>();
  private byDev = new Map<string, Entry>();
  private ports?: THREE.InstancedMesh;
  private buttons?: THREE.InstancedMesh;
  private screens?: THREE.InstancedMesh;
  private screenUv?: THREE.InstancedBufferAttribute;
  private view: LodView = { far: false };
  private ownDisposables: { dispose(): void }[] = [];
  private nearIds: string[] = [];
  private hidden = new Set<string>();

  private imp(key: string, mat: () => THREE.Material): ImpBatch {
    let b = this.imps.get(key);
    if (!b) this.imps.set(key, b = { key, mat, entries: [], total: 0 });
    b.total++;
    return b;
  }
  private push(e: Entry) { this.entries.push(e); this.byDev.set(e.dev, e); }

  /** A Blender device: `node` is the (empty) per-device chassis anchor already parented in the scene. */
  addGlb(a: {
    dev: string; skuKey: string; source: THREE.Object3D; node: THREE.Object3D; dims: THREE.Vector3;
    impKey: string; impMat: () => THREE.Material; vendor: string;
    modules: { slotId: string; part: string; asset: THREE.Object3D; anchorName: string }[];
    portLocal?: Float32Array; portCount?: number;
  }) {
    let sku = this.skus.get(a.skuKey);
    if (!sku) {
      const p = partsOf(a.source);
      this.skus.set(a.skuKey, sku = { key: a.skuKey, source: a.source, ...p, hooks: hooksOf(a.source), meshes: [], entries: [] });
    }
    const mods: ModuleMount[] = [];
    for (const m of a.modules) {
      const anchor = a.source.getObjectByName(m.anchorName);
      if (anchor) mods.push({ slotId: m.slotId, part: m.part, asset: m.asset, anchorRel: rel(a.source, anchor) });
    }
    const e: Entry = {
      dev: a.dev, node: a.node, world: new THREE.Matrix4(), x: 0, y: 0, sku, imp: this.imp(a.impKey, a.impMat),
      impLocal: new THREE.Matrix4().makeScale(a.dims.x, a.dims.y, a.dims.z), vendor: a.vendor, ledRow: -1, level: 'near', dist: 0,
      modules: mods, portLocal: a.portLocal, portCount: a.portCount ?? 0,
    };
    sku.entries.push(e);
    this.push(e);
  }

  /** A procedural device (many small meshes). Only managed once the scene is large; below that it is left untouched. */
  addProc(a: { dev: string; group: THREE.Object3D; center: THREE.Vector3; dims: THREE.Vector3; impKey: string; impMat: () => THREE.Material; cost: number; ensure: (() => void)[]; vendor: string }) {
    this.push({
      dev: a.dev, node: a.group, world: new THREE.Matrix4(), x: 0, y: 0, imp: this.imp(a.impKey, a.impMat),
      impLocal: new THREE.Matrix4().compose(a.center, new THREE.Quaternion(), a.dims), proc: { group: a.group, cost: a.cost, ensure: a.ensure },
      vendor: a.vendor, ledRow: -1, level: 'near', dist: 0, modules: [], portCount: 0,
    });
  }

  get large() { return this.entries.length > LARGE_SCENE; }

  /** Create every InstancedMesh. Call once, after the scene graph is final and `root.updateMatrixWorld(true)` ran. */
  flush(root: THREE.Object3D, track: <T extends THREE.BufferGeometry | THREE.Material | THREE.Texture>(x: T) => T) {
    const add = (m: THREE.InstancedMesh, name: string) => { m.name = name; m.frustumCulled = false; m.count = 0; m.visible = false; root.add(m); return m; };
    // LED rows: one per device whose SKU has LEDs
    let rows = 0;
    for (const e of this.entries) if (e.sku?.hooks.leds.length) e.ledRow = rows++;
    if (rows) this.led = new LedPanel(rows);
    for (const sku of this.skus.values()) {
      const n = sku.entries.length;
      sku.parts.forEach((p, i) => sku.meshes.push(add(new THREE.InstancedMesh(p.geo, p.mat, n), `chassis-instanced:${sku.key}:${i}`)));
      if (sku.led && this.led) {
        const mat = track(ledMaterial(Array.isArray(sku.led.mat) ? sku.led.mat[0]! : sku.led.mat, this.led));
        const geo = sku.led.geo.clone(); // shared source geometry stays untouched; this copy carries the per-instance row
        sku.ledRow = new THREE.InstancedBufferAttribute(new Float32Array(n), 1);
        sku.ledRow.setUsage(THREE.DynamicDrawUsage);
        geo.setAttribute('ledRow', sku.ledRow);
        this.ownDisposables.push(geo);
        sku.ledMesh = add(new THREE.InstancedMesh(geo, mat, n), `led-instanced:${sku.key}`);
      }
    }
    const unit = track(new THREE.BoxGeometry(1, 1, 1));
    for (const b of this.imps.values()) {
      const mat = track(b.mat());
      b.mesh = add(new THREE.InstancedMesh(unit, mat, b.total), 'chassis-lod-far-instanced:' + b.key);
    }
    // FRU modules (near only)
    const nearCap = (n: number) => Math.min(n, NEAR_MAX * 8);
    for (const e of this.entries) for (const m of e.modules) {
      let mb = this.mods.get(m.part);
      if (!mb) {
        const { parts } = partsOf(m.asset);
        this.mods.set(m.part, mb = { part: m.part, parts, meshes: [], items: [] });
      }
      mb.items.push({ e, m });
    }
    for (const mb of this.mods.values()) {
      const cap = nearCap(mb.items.length);
      mb.parts.forEach((p, i) => mb.meshes.push(add(new THREE.InstancedMesh(p.geo, p.mat, cap), `module-instanced:${mb.part}:${i}`)));
    }
    // hit proxies: never rendered (material.visible=false), still raycastable
    const hitMat = track(new THREE.MeshBasicMaterial());
    hitMat.visible = false;
    let maxPorts = 0, totalPorts = 0, btnTotal = 0, scr = 0;
    for (const e of this.entries) {
      maxPorts = Math.max(maxPorts, e.portCount); totalPorts += e.portCount;
      btnTotal += e.sku?.hooks.buttons.length ?? 0; scr += e.sku?.hooks.screen ? 1 : 0;
    }
    if (totalPorts) this.ports = add(new THREE.InstancedMesh(unit, hitMat, Math.min(totalPorts, Math.max(NEAR_MAX, FAR_PICK_MAX) * maxPorts)), 'port-hit-instanced');
    if (btnTotal) this.buttons = add(new THREE.InstancedMesh(unit, hitMat, Math.min(btnTotal, NEAR_MAX * 8)), 'button-hit-instanced');
    if (scr) {
      this.atlas = new ScreenAtlas();
      this.ownDisposables.push(this.atlas);
      const plane = track(new THREE.PlaneGeometry(1, 1));
      this.screenUv = new THREE.InstancedBufferAttribute(new Float32Array(NEAR_MAX * 4), 4);
      plane.setAttribute('slotUv', this.screenUv);
      const mat = track(new THREE.ShaderMaterial({
        uniforms: { map: { value: this.atlas.texture } },
        vertexShader: 'attribute vec4 slotUv; varying vec2 vUv; void main(){ vUv = slotUv.xy + uv * slotUv.zw; gl_Position = projectionMatrix * modelViewMatrix * instanceMatrix * vec4(position, 1.0); }',
        fragmentShader: 'uniform sampler2D map; varying vec2 vUv; void main(){ gl_FragColor = texture2D(map, vUv);\n#include <colorspace_fragment>\n}',
      }));
      this.screens = add(new THREE.InstancedMesh(plane, mat, NEAR_MAX), 'screen-instanced');
    }
    this.refresh();
  }

  /** Re-read device world matrices (after a move) and rebuild every instance set for the current view. */
  refresh() {
    for (const e of this.entries) {
      e.node.updateWorldMatrix(true, false);
      e.world.copy(e.node.matrixWorld);
      const t = e.world.elements;
      e.x = t[12]!; e.y = t[13]!;
    }
    this.applyView(this.view);
  }

  /**
   * A plain Object3D tree equivalent to what a per-device clone used to be (meshes in chassis-local space, plus one
   * `module-<slot>-<part>` group per FRU). For tests and tooling only: it is not part of the scene and costs nothing there.
   */
  materialize(dev: string): THREE.Group | undefined {
    const e = this.byDev.get(dev);
    if (!e?.sku) return undefined;
    const g = new THREE.Group();
    const put = (parent: THREE.Object3D, p: Part, m: THREE.Matrix4) => {
      const mesh = new THREE.Mesh(p.geo, p.mat);
      mesh.name = p.name;
      mesh.matrixAutoUpdate = false;
      mesh.matrix.copy(m);
      parent.add(mesh);
    };
    e.sku.source.traverse((o) => { // named anchors / hook empties, so tooling can still look them up by name
      if ((o as THREE.Mesh).isMesh || !/^(slot_|psu_bay|fan_bay|btn_|port_|led_|scr_)/.test(o.name)) return;
      const n = new THREE.Group();
      n.name = o.name; n.userData = o.userData; n.matrixAutoUpdate = false; n.matrix.copy(rel(e.sku!.source, o));
      g.add(n);
    });
    for (const p of e.sku.parts) put(g, p, p.rel);
    if (e.sku.led) put(g, e.sku.led, e.sku.led.rel);
    for (const m of e.modules) {
      const mg = new THREE.Group();
      mg.name = `module-${m.slotId}-${m.part}`;
      mg.matrixAutoUpdate = false;
      mg.matrix.copy(m.anchorRel);
      g.add(mg);
      for (const p of partsOf(m.asset).parts) put(mg, p, p.rel);
    }
    g.matrixAutoUpdate = false;
    g.matrix.copy(e.node.matrixWorld);
    g.updateMatrixWorld(true);
    return g;
  }

  /** World matrix + local outward sign (+1 front / -1 rear) of a named bay anchor, for hot-swap animation. */
  anchorWorld(dev: string, anchorName: string): { world: THREE.Matrix4; outward: 1 | -1 } | undefined {
    const e = this.byDev.get(dev);
    const anchor = e?.sku?.source.getObjectByName(anchorName);
    if (!e || !anchor) return undefined;
    e.node.updateWorldMatrix(true, false);
    const local = rel(e.sku!.source, anchor);
    return { world: new THREE.Matrix4().multiplyMatrices(e.node.matrixWorld, local), outward: local.elements[14] >= 0 ? 1 : -1 };
  }

  /** Leave the module in that slot out of the picture, while a moving copy of it stands in. */
  hideModule(dev: string, slotId: string, hide: boolean) {
    const key = `${dev}/${slotId}`;
    if (this.hidden.has(key) === hide) return;
    if (hide) this.hidden.add(key); else this.hidden.delete(key);
    this.applyView(this.view);
  }

  /** Backend interface names in GLB `port_NNN` order, for the dev-mode mock. */
  ifnamesOf(dev: string): string[] { return [...(this.byDev.get(dev)?.sku?.hooks.ifnameByOrdinal.entries() ?? [])].sort((a, b) => a[0] - b[0]).map((x) => x[1]); }

  levelOf(dev: string): DeviceLod | undefined { return this.byDev.get(dev)?.level; }
  /** Distance from the view centre at the last applyView. */
  distOf(dev: string): number { return this.byDev.get(dev)?.dist ?? Infinity; }
  /** Devices whose LEDs/screens are currently drawn (what the panel feed should subscribe to). */
  activeNodes(): string[] { return this.entries.filter((e) => e.level === 'mid' || e.level === 'near').filter((e) => e.sku?.hooks.leds.length || e.sku?.hooks.screen).map((e) => e.dev); }
  /** True only while a visible LED is in blink state, so a settled solid panel can stop rendering. */
  hasBlinkingLeds(): boolean {
    if (!this.led) return false;
    for (const entry of this.entries) {
      if (entry.ledRow < 0 || (entry.level !== 'mid' && entry.level !== 'near')) continue;
      const offset = entry.ledRow * LED_W * 4;
      for (let index = 0; index < LED_W * 4; index += 4) {
        if (this.led.data[offset + index] === 2 && this.led.data[offset + index + 2]! > 0) return true;
      }
    }
    return false;
  }

  applyView(view: LodView) {
    this.view = view;
    const large = this.large;
    const rect = view.halfW != null && view.halfH != null && view.cx != null && view.cy != null;
    const cand: Entry[] = [];
    for (const e of this.entries) {
      e.dist = rect ? Math.hypot(e.x - view.cx!, e.y - view.cy!) : 0;
      const inView = !rect || !large || (Math.abs(e.x - view.cx!) <= view.halfW! && Math.abs(e.y - view.cy!) <= view.halfH!);
      e.level = inView ? 'far' : 'cull';
      if (inView) cand.push(e);
    }
    // Small plants never swap a Blender chassis for its far impostor: the impostor's painted face is a different
    // material, so every device visibly changed look whenever the zoom crossed the far span (RC4 F13).
    if (!view.far || !large) {
      if (large) cand.sort((p, q) => p.dist - q.dist);
      let budget = PROC_BUDGET, nearN = 0;
      for (const e of cand) {
        if (e.proc) {
          if (!large) { e.level = 'near'; continue; } // small plant: procedural devices are never managed
          if (e.proc.cost > budget) continue;
          budget -= e.proc.cost;
        }
        e.level = !large || nearN++ < NEAR_MAX ? 'near' : 'mid';
      }
    }
    this.rebuild(cand.length);
  }

  private rebuild(inView: number) {
    const large = this.large;
    if (large) for (const e of this.entries) {
      if (!e.proc) continue;
      e.proc.group.visible = e.level === 'near' || e.level === 'mid';
      if (e.proc.group.visible && e.proc.ensure.length) { e.proc.ensure.forEach((f) => f()); e.proc.ensure.length = 0; }
    }
    for (const b of this.imps.values()) b.entries.length = 0;
    for (const e of this.entries) if (e.level === 'far' && (e.sku || large)) e.imp.entries.push(e);
    // far impostors
    for (const b of this.imps.values()) {
      const m = b.mesh;
      if (!m) continue;
      let k = 0;
      const ids: string[] = [];
      for (const e of b.entries) {
        if (k >= m.instanceMatrix.count) break;
        _a.multiplyMatrices(e.world, e.impLocal);
        m.setMatrixAt(k++, _a); ids.push(e.dev);
      }
      m.count = k; m.visible = k > 0; touch(m); m.userData.instDev = ids;
    }
    // chassis + leds
    this.nearIds = [];
    for (const sku of this.skus.values()) {
      let k = 0;
      const ids: string[] = [];
      for (const e of sku.entries) {
        if (e.level !== 'mid' && e.level !== 'near') continue;
        sku.parts.forEach((p, i) => { _a.multiplyMatrices(e.world, p.rel); sku.meshes[i]!.setMatrixAt(k, _a); });
        if (sku.ledMesh && sku.led) {
          _a.multiplyMatrices(e.world, sku.led.rel); sku.ledMesh.setMatrixAt(k, _a);
          sku.ledRow!.setX(k, e.ledRow);
        }
        ids.push(e.dev); k++;
        if (e.level === 'near') this.nearIds.push(e.dev);
      }
      for (const m of [...sku.meshes, ...(sku.ledMesh ? [sku.ledMesh] : [])]) {
        m.count = k; m.visible = k > 0; touch(m); m.userData.instDev = ids;
      }
      if (sku.ledRow) sku.ledRow.needsUpdate = true;
    }
    // modules (near)
    for (const mb of this.mods.values()) {
      let k = 0;
      const ids: string[] = [];
      for (const { e, m } of mb.items) {
        if (e.level !== 'near' || k >= mb.meshes[0]!.instanceMatrix.count || this.hidden.has(`${e.dev}/${m.slotId}`)) continue;
        mb.parts.forEach((p, i) => { _b.multiplyMatrices(e.world, m.anchorRel); _a.multiplyMatrices(_b, p.rel); mb.meshes[i]!.setMatrixAt(k, _a); });
        ids.push(e.dev); k++;
      }
      mb.meshes.forEach((m) => { m.count = k; m.visible = k > 0; touch(m); m.userData.instDev = ids; });
    }
    // hit proxies: ports for near devices, and for every in-view device while the view is small
    if (this.ports) {
      const all = inView <= FAR_PICK_MAX;
      const map: { dev: string; port: number }[] = [];
      let k = 0;
      const cap = this.ports.instanceMatrix.count;
      for (const e of this.entries) {
        if (!e.portLocal || e.level === 'cull' || !(all || e.level === 'near') || k + e.portCount > cap) continue;
        for (let i = 0; i < e.portCount; i++, k++) {
          const p = e.portLocal;
          _b.compose(_v.set(p[i * 6]!, p[i * 6 + 1]!, p[i * 6 + 2]!), _q, _s.set(p[i * 6 + 3]!, p[i * 6 + 4]!, p[i * 6 + 5]!));
          _a.multiplyMatrices(e.world, _b); this.ports.setMatrixAt(k, _a); map.push({ dev: e.dev, port: i });
        }
      }
      this.ports.count = k; touch(this.ports); this.ports.userData.portMap = map;
    }
    if (this.buttons) {
      const map: { dev: string; action: string }[] = [];
      let k = 0;
      const cap = this.buttons.instanceMatrix.count;
      for (const e of this.entries) {
        if (e.level !== 'near' || !e.sku) continue;
        for (const b of e.sku.hooks.buttons) {
          if (k >= cap) break;
          _b.compose(_v.set(0, 0, b.rel.elements[14]! >= 0 ? 0.003 : -0.003), _q, _s.set(b.size[0], b.size[1], 0.006));
          _a.multiplyMatrices(e.world, b.rel).multiply(_b); this.buttons.setMatrixAt(k++, _a); map.push({ dev: e.dev, action: b.action });
        }
      }
      this.buttons.count = k; touch(this.buttons); this.buttons.userData.btnMap = map;
    }
    if (this.screens && this.atlas && this.screenUv) {
      const devs = this.nearIds.filter((d) => this.byDev.get(d)?.sku?.hooks.screen);
      const slots = this.atlas.assign(devs);
      let k = 0;
      for (const d of devs) {
        if (k >= NEAR_MAX) break;
        const e = this.byDev.get(d)!, sc = e.sku!.hooks.screen!;
        const flip = sc.rel.elements[14]! < 0 ? Math.PI : 0;
        _b.compose(_v.set(0, 0, flip ? -0.0004 : 0.0004), _q.setFromAxisAngle(_y, flip), _s.set(sc.size[0], sc.size[1], 1));
        _q.identity();
        _a.multiplyMatrices(e.world, sc.rel).multiply(_b); this.screens.setMatrixAt(k, _a);
        this.atlas.ensureIdle(d, slots.get(d) ?? 0, sc.kind);
        const uv = slotUv(slots.get(d) ?? 0);
        this.screenUv.setXYZW(k, uv[0], uv[1], uv[2], uv[3]);
        k++;
      }
      this.screens.count = k; this.screens.visible = k > 0; touch(this.screens); this.screenUv.needsUpdate = true;
      this.screens.userData.instDev = devs.slice(0, k);
    }
  }

  /** Feed backend state: only writes the texels/lines of the nodes in `nodes`. */
  applyStates(nodes: Record<string, PanelNodeState>) {
    const dirty: number[] = [];
    for (const [dev, st] of Object.entries(nodes)) {
      const e = this.byDev.get(dev);
      const sku = e?.sku;
      if (!e || !sku) continue;
      if (this.led && e.ledRow >= 0) {
        this.led.applyNode(e.ledRow, sku.hooks.leds, st, e.vendor, ifnameResolver(sku.hooks.ifnameByOrdinal, Object.keys(st.ports)));
        dirty.push(e.ledRow);
      }
      if (sku.hooks.screen) this.atlas?.setLines(dev, isPowered(st) ? st.screen?.lines ?? null : null, sku.hooks.screen.kind);
    }
    if (this.led && dirty.length) {
      dirty.sort((a, b) => a - b);
      this.led.markRows(dirty[0]!, dirty[dirty.length - 1]!);
    }
  }

  setTime(seconds: number, nowMs: number) {
    if (this.led) this.led.uTime.value = seconds;
    this.atlas?.update(nowMs);
  }

  dispose() {
    this.led?.texture.dispose();
    for (const d of this.ownDisposables) d.dispose();
  }
}

const _v = new THREE.Vector3();
const _q = new THREE.Quaternion();
const _s = new THREE.Vector3();
const _y = new THREE.Vector3(0, 1, 0);

/** Device id behind a raycast hit on any instanced mesh managed here (chassis, impostor, modules, screens). */
export function instancedDev(h: { object: THREE.Object3D; instanceId?: number }): string | undefined {
  const ids = h.object.userData?.instDev as string[] | undefined;
  return ids && h.instanceId != null ? ids[h.instanceId] : undefined;
}

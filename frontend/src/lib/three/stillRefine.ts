import * as THREE from 'three';

/**
 * While the view stands still, the same scene is drawn again and again from jittered sub-pixel positions and with the key light moved
 * over its real area and over the sky dome, and the results are averaged. That is a Monte Carlo estimate of direct light:
 *
 *   E(n) = ∫_dome L (n.w)+ V(w) dw  ≈  mean of  2πL (n.w)+ V(w)   for w uniform on the dome, V from the shadow map
 *
 * so it converges to soft contact shadows, ambient occlusion and clean edges. Averaging stops while the view moves and after SAMPLES
 * frames. The camera has no perspective, so a pan or a zoom only shifts and scales the finished picture: it is carried along over the
 * plain one, and a new average fades in from what is on screen. Shadows therefore neither blink nor vanish; only a turn starts plain.
 * ponytail: direct light only; a path tracer would add colour bleeding at many times the cost.
 */
const SAMPLES = 64;
/** The first averages are still noisy: from which sample on they fade in, and over how many. The better the picture they replace, the later. */
const FADE = { plain: [4, 26], hold: [14, 14], carried: [20, 36] } as const;
const KEY_RADIUS = 0.45; // m, half size of the softbox the key light stands for
const SKY = 5.5; // dome light on an upward face, replacing the flat ambient terms and part of the studio reflections
const ENV = 0.25;
const FILL = 0.3; // the two fills cast no shadow, so the sky takes over most of their share
const BOUNCE = 0.3; // light that reached the inside after a bounce

const halton = (i: number, b: number) => { let f = 1, r = 0; for (let k = i; k > 0; k = Math.floor(k / b)) { f /= b; r += f * (k % b); } return r; };

type View = { pos: THREE.Vector3; quat: THREE.Quaternion; l: number; r: number; t: number; b: number };
const viewOf = (c: THREE.OrthographicCamera): View => ({ pos: c.position.clone(), quat: c.quaternion.clone(), l: c.left, r: c.right, t: c.top, b: c.bottom });
/** Where a point of the picture taken in `was` lies in the view `now`: uv_was = uv_now * scale + shift. Null when the camera has turned. */
export function carried(was: View, now: View): { scale: THREE.Vector2; shift: THREE.Vector2 } | null {
  if (was.quat.angleTo(now.quat) > 1e-4) return null;
  const d = was.pos.clone().sub(now.pos).applyQuaternion(now.quat.clone().invert()), w = was.r - was.l, h = was.t - was.b;
  return { scale: new THREE.Vector2((now.r - now.l) / w, (now.t - now.b) / h), shift: new THREE.Vector2((now.l - d.x - was.l) / w, (now.b - d.y - was.b) / h) };
}

export class StillRefiner {
  private readonly quadScene = new THREE.Scene();
  private readonly quadCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
  private readonly quad: THREE.Mesh;
  private readonly blend: THREE.ShaderMaterial;
  /** The picture on screen: the plain one under the averaged one. `show` for the canvas, `keep` the same without tone mapping. */
  private readonly show: THREE.ShaderMaterial;
  private readonly keep: THREE.ShaderMaterial;
  private readonly mix = {
    map: { value: null as THREE.Texture | null }, from: { value: null as THREE.Texture | null }, k: { value: 0 },
    scale: { value: new THREE.Vector2(1, 1) }, shift: { value: new THREE.Vector2() }, hole: { value: new THREE.Vector4(2, 2, 2, 2) }, floor_: { value: -1 }, edge: { value: 0 },
  };
  private sample: THREE.WebGLRenderTarget | null = null;
  private sum: THREE.WebGLRenderTarget | null = null;
  /** The plain picture, or what was on screen when this round began. */
  private from: THREE.WebGLRenderTarget | null = null;
  /** The view of the finished picture in `sum`, while it is being carried along. */
  private still: View | null = null;
  private seen: View | null = null;
  private fade: readonly [number, number] = FADE.plain;
  private hold = false;
  private i = 0;

  constructor(private readonly renderer: THREE.WebGLRenderer, private readonly scene: THREE.Scene, private readonly cam: THREE.OrthographicCamera) {
    const vertexShader = 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }';
    const base = { vertexShader, depthTest: false, depthWrite: false } as const;
    this.blend = new THREE.ShaderMaterial({
      ...base, uniforms: { map: { value: null } }, toneMapped: false, transparent: true, blending: THREE.CustomBlending,
      blendSrc: THREE.ConstantAlphaFactor, blendDst: THREE.OneMinusConstantAlphaFactor,
      blendSrcAlpha: THREE.ConstantAlphaFactor, blendDstAlpha: THREE.OneMinusConstantAlphaFactor,
      fragmentShader: 'uniform sampler2D map; varying vec2 vUv; void main(){ gl_FragColor = min(texture2D(map, vUv), vec4(8.0)); }',
    });
    const both = `uniform sampler2D map; uniform sampler2D from; uniform float k; uniform vec2 scale; uniform vec2 shift; uniform vec4 hole; uniform float floor_; uniform float edge; varying vec2 vUv;
      vec4 both(){
        vec2 uv = vUv * scale + shift, d = min(uv, 1.0 - uv);
        float w = k * (edge > 0.0 ? smoothstep(0.0, edge, min(d.x, d.y)) : 1.0);
        vec2 o = max(hole.xy - vUv, vUv - hole.zw);
        w *= smoothstep(-0.01, 0.02, max(o.x, o.y)) * smoothstep(floor_ - 0.01, floor_ + 0.01, vUv.y);
        return mix(texture2D(from, vUv), texture2D(map, clamp(uv, 0.0, 1.0)), w);
      }`;
    this.keep = new THREE.ShaderMaterial({ ...base, uniforms: this.mix, toneMapped: false, blending: THREE.NoBlending, fragmentShader: `${both} void main(){ gl_FragColor = both(); }` });
    this.show = new THREE.ShaderMaterial({
      ...base, uniforms: this.mix, blending: THREE.NoBlending,
      fragmentShader: `${both}
        void main(){ vec4 c = both(); gl_FragColor = vec4(c.rgb / max(c.a, 1e-4), 1.0);
          #include <tonemapping_fragment>
          #include <colorspace_fragment>
          gl_FragColor = vec4(gl_FragColor.rgb * c.a, c.a); }`,
    });
    this.quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), this.show);
    this.quad.frustumCulled = false;
    this.quadScene.add(this.quad);
  }

  get done() { return this.i >= SAMPLES; }
  /** The averaged picture is on screen (or fading in). */
  get showing() { return this.i > this.fade[0] || this.hold; }
  /** Start averaging over. What is on screen stays the base the new average fades in from, unless it was forgotten. */
  reset() { this.i = 0; this.hold = false; this.fade = FADE.plain; }
  /** The scene has changed: the finished picture no longer shows it. */
  forget() { this.still = null; this.i = 0; this.hold = false; }
  /** Start over for a change that leaves the view where it is (a lamp, a highlight): the picture on screen stays until the new average fades in. */
  restart() {
    if (!this.showing || !this.sum) { this.reset(); return; }
    if (this.i > this.fade[0]) this.settle();
    this.i = 0; this.hold = true; this.fade = FADE.hold; this.still = null;
  }

  private pass(m: THREE.Material, target: THREE.WebGLRenderTarget | null) {
    const { renderer } = this, auto = renderer.autoClear;
    this.quad.material = m;
    renderer.autoClear = false;
    renderer.setRenderTarget(target);
    renderer.render(this.quadScene, this.quadCam);
    renderer.setRenderTarget(null);
    renderer.autoClear = auto;
  }
  private copy(from: THREE.WebGLRenderTarget, to: THREE.WebGLRenderTarget, share = 1) {
    this.blend.uniforms.map!.value = from.texture;
    this.blend.blendAlpha = share;
    this.pass(this.blend, to);
  }
  private aim(k: number, edge = 0, hole?: THREE.Vector4) {
    this.mix.map.value = this.sum!.texture;
    this.mix.from.value = this.from!.texture;
    this.mix.k.value = k;
    this.mix.edge.value = edge;
    if (hole) this.mix.hole.value.copy(hole); else this.mix.hole.value.set(2, 2, 2, 2);
    this.mix.floor_.value = -1;
    if (!edge) { this.mix.scale.value.set(1, 1); this.mix.shift.value.set(0, 0); }
  }
  /** What is on screen becomes the base picture. */
  private settle(aimed = false) {
    if (!aimed) this.aim(this.weight);
    this.pass(this.keep, this.sample);
    this.copy(this.sample!, this.from!);
  }
  private get weight() { return THREE.MathUtils.clamp((this.i - this.fade[0]) / this.fade[1], 0, 1); }

  /** Draw the averaged picture again, e.g. under a pointer highlight that has moved. */
  present() { this.aim(this.weight); this.pass(this.show, null); }

  /** Draw the scene as it is. Everything goes through the same target, so each material needs one shader program, not one for the
   *  canvas and one for the averaging: compiling them is what a slow GPU driver takes seconds for. */
  plain() {
    this.paint();
    this.mix.map.value = this.from!.texture;
    this.mix.from.value = this.from!.texture;
    this.mix.k.value = 0;
    this.pass(this.show, null);
  }
  /** Have the driver build the shader programs of a new scene beside the page: drawing before they are ready stops everything for seconds. */
  async compile() {
    const { renderer, scene, cam } = this;
    this.target();
    renderer.setRenderTarget(this.from!);
    const waiting = renderer.compile(scene, cam) as unknown as Set<THREE.Material>;
    renderer.setRenderTarget(null);
    // not compileAsync: it throws in a timer, and never answers, once one of the materials is disposed meanwhile
    const programOf = (m: THREE.Material) => (renderer.properties.get(m) as { currentProgram?: { isReady(): boolean } }).currentProgram;
    for (const until = performance.now() + 6000; waiting.size && performance.now() < until;) {
      await new Promise((next) => setTimeout(next, 10));
      waiting.forEach((m) => { if (programOf(m)?.isReady() ?? true) waiting.delete(m); });
    }
  }
  private target() {
    const size = this.renderer.getDrawingBufferSize(new THREE.Vector2());
    this.from ??= new THREE.WebGLRenderTarget(size.x, size.y, { type: THREE.HalfFloatType, samples: 4 }); // the plain picture has only this for clean edges
    if (this.from.width !== size.x || this.from.height !== size.y) this.from.setSize(size.x, size.y);
  }
  private paint() {
    const { renderer, scene, cam } = this;
    this.target();
    renderer.setRenderTarget(this.from!);
    renderer.clear();
    renderer.render(scene, cam);
    renderer.setRenderTarget(null);
  }

  /** Draw a moving view with the finished picture carried along. False: there is none for it (the camera has turned). `hole`: a part of
   *  the screen, in 0..1, where something moves and the plain picture must show; likewise everything below `floor`, where its cord hangs. */
  carry(hole?: THREE.Vector4, floor = -1): boolean {
    if (!this.sum || !this.from || !this.sample || !this.seen) return false;
    if (!this.still) {
      if (!this.i) return false;
      if (this.showing) { this.settle(); this.copy(this.sample, this.sum); } else this.copy(this.from, this.sum); // interrupted early: the base picture is the one on screen
      this.still = this.seen;
    }
    if (!this.reach(hole)) { this.still = null; return false; }
    this.mix.floor_.value = floor;
    this.paint();
    this.pass(this.show, null);
    return true;
  }
  /** Aim the finished picture at the present view. */
  private reach(hole?: THREE.Vector4): boolean {
    const at = this.still && carried(this.still, viewOf(this.cam));
    if (!at) return false;
    const zoomed = Math.abs(Math.log2(at.scale.y)); // far enough in or out it is too coarse to stand in for the real thing
    this.aim(1 - THREE.MathUtils.smoothstep(zoomed, 0.8, 2.2), 0.05, hole);
    this.mix.scale.value.copy(at.scale);
    this.mix.shift.value.copy(at.shift);
    return true;
  }

  /** Add one sample and show the average. False when there is nothing (left) to refine. */
  step(root: THREE.Object3D): boolean {
    const { renderer, scene, cam } = this;
    const light = (n: string) => root.getObjectByName(n) as THREE.Light | undefined;
    const key = light('faceplate-key') as THREE.DirectionalLight | undefined;
    if (this.done || !key?.castShadow) return false;
    const size = renderer.getDrawingBufferSize(new THREE.Vector2());
    if (!this.sample || this.sample.width !== size.x || this.sample.height !== size.y) {
      this.sample?.dispose();
      this.sum?.dispose();
      this.still = null;
      this.hold = false;
      this.sample = new THREE.WebGLRenderTarget(size.x, size.y, { type: THREE.HalfFloatType, samples: 0 });
      this.sum = new THREE.WebGLRenderTarget(size.x, size.y, { type: THREE.HalfFloatType, depthBuffer: false });
      this.i = 0;
    }
    if (!this.i && !this.hold) {
      this.paint();
      if (this.reach() && this.mix.k.value > 0.5) { this.settle(true); this.fade = FADE.carried; }
      this.still = null;
    }
    this.seen = viewOf(cam);
    const i = this.i, hemi = light('room-ambient'), omni = light('omni-fill'), fills = ['faceplate-fill', 'rear-fill'].flatMap((n) => light(n) ?? []), sc = key.shadow.camera;
    const keep = {
      pos: key.position.clone(), power: key.intensity, hemi: hemi?.intensity ?? 0, omni: omni?.intensity ?? 0, env: scene.environmentIntensity,
      box: [sc.left, sc.right, sc.top, sc.bottom, sc.near, sc.far] as const, normalBias: key.shadow.normalBias, color: key.color.clone(),
    };
    const target = key.target.position, reach = Math.hypot(sc.right - sc.left, sc.top - sc.bottom) / 2, u = halton((i >> 1) + 1, 2), v = halton((i >> 1) + 1, 3), a = 2 * Math.PI * v;
    if (i % 2) { // the sky: uniform over the dome, as strong for an open upward face as the ambient it stands in for
      const y = 0.03 + 0.97 * u, s = Math.sqrt(1 - y * y), far = reach * 2 + 1;
      key.position.set(s * Math.cos(a), y, s * Math.sin(a)).multiplyScalar(far / 2 + 0.2).add(target);
      Object.assign(sc, { left: -reach, right: reach, top: reach, bottom: -reach, near: 0.05, far: far + 0.4 });
      key.intensity = 2 * 2 * SKY;
      key.color.set(0xeef3ff);
      key.shadow.normalBias = 0.003;
    } else {
      const dir = keep.pos.clone().sub(target).normalize(), side = new THREE.Vector3(0, 1, 0).cross(dir).normalize(), up = dir.clone().cross(side), r = KEY_RADIUS * Math.sqrt(u);
      key.position.copy(keep.pos).addScaledVector(side, r * Math.cos(a)).addScaledVector(up, r * Math.sin(a));
      key.intensity = 2 * 0.75 * keep.power;
    }
    sc.updateProjectionMatrix();
    if (hemi) hemi.intensity = 0;
    if (omni) omni.intensity = BOUNCE;
    fills.forEach((f) => { f.intensity *= FILL; });
    scene.environmentIntensity = ENV;
    renderer.shadowMap.needsUpdate = true;
    cam.setViewOffset(size.x, size.y, halton(i + 1, 2) - 0.5, halton(i + 1, 3) - 0.5, size.x, size.y);
    const tone = renderer.toneMapping;
    renderer.setRenderTarget(this.sample);
    renderer.clear();
    renderer.render(scene, cam);
    cam.clearViewOffset();
    key.position.copy(keep.pos); key.intensity = keep.power; key.color.copy(keep.color); key.shadow.normalBias = keep.normalBias;
    [sc.left, sc.right, sc.top, sc.bottom, sc.near, sc.far] = keep.box;
    sc.updateProjectionMatrix();
    fills.forEach((f) => { f.intensity /= FILL; });
    if (hemi) hemi.intensity = keep.hemi;
    if (omni) omni.intensity = keep.omni;
    scene.environmentIntensity = keep.env;

    renderer.setRenderTarget(null);
    this.copy(this.sample, this.sum!, 1 / (i + 1));
    renderer.toneMapping = tone;
    renderer.shadowMap.needsUpdate = true; // the next moving frame wants the plain key shadow back
    this.i++;
    if (this.showing) this.present();
    return !this.done;
  }

  private free() { this.sample?.dispose(); this.sum?.dispose(); this.from?.dispose(); this.sample = this.sum = this.from = null; this.still = null; this.i = 0; this.hold = false; }
  dispose() { this.free(); this.quad.geometry.dispose(); this.blend.dispose(); this.show.dispose(); this.keep.dispose(); }
}

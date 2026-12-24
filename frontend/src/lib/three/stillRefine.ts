import * as THREE from 'three';

/**
 * While the view stands still, the same scene is drawn again and again from jittered sub-pixel positions and with the key light moved
 * over its real area and over the sky dome, and the results are averaged. That is a Monte Carlo estimate of direct light:
 *
 *   E(n) = ∫_dome L (n.w)+ V(w) dw  ≈  mean of  2πL (n.w)+ V(w)   for w uniform on the dome, V from the shadow map
 *
 * so it converges to soft contact shadows, ambient occlusion and clean edges. Nothing of it runs while the view moves, and it stops
 * after SAMPLES frames. ponytail: direct light only; a path tracer would add colour bleeding at many times the cost.
 */
const SAMPLES = 64;
const KEY_RADIUS = 0.45; // m, half size of the softbox the key light stands for
const SKY = 5.5; // dome light on an upward face, replacing the flat ambient terms and part of the studio reflections
const ENV = 0.25;
const FILL = 0.15; // the two fills cast no shadow, so the sky takes over most of their share

const halton = (i: number, b: number) => { let f = 1, r = 0; for (let k = i; k > 0; k = Math.floor(k / b)) { f /= b; r += f * (k % b); } return r; };

export class StillRefiner {
  private readonly quadScene = new THREE.Scene();
  private readonly quadCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
  private readonly quad: THREE.Mesh;
  private readonly blend: THREE.ShaderMaterial;
  private readonly show: THREE.ShaderMaterial;
  private sample: THREE.WebGLRenderTarget | null = null;
  private sum: THREE.WebGLRenderTarget | null = null;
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
    this.show = new THREE.ShaderMaterial({
      ...base, uniforms: { map: { value: null } }, blending: THREE.NoBlending,
      fragmentShader: `uniform sampler2D map; varying vec2 vUv;
        void main(){ vec4 c = texture2D(map, vUv); gl_FragColor = vec4(c.rgb / max(c.a, 1e-4), 1.0);
          #include <tonemapping_fragment>
          #include <colorspace_fragment>
          gl_FragColor = vec4(gl_FragColor.rgb * c.a, c.a); }`,
    });
    this.quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), this.show);
    this.quad.frustumCulled = false;
    this.quadScene.add(this.quad);
  }

  get done() { return this.i >= SAMPLES; }
  reset() { this.i = 0; }

  /** Add one sample and show the average. False when there is nothing (left) to refine. */
  step(root: THREE.Object3D): boolean {
    const { renderer, scene, cam } = this;
    const light = (n: string) => root.getObjectByName(n) as THREE.Light | undefined;
    const key = light('faceplate-key') as THREE.DirectionalLight | undefined;
    if (this.done || !key?.castShadow) return false;
    const size = renderer.getDrawingBufferSize(new THREE.Vector2());
    if (!this.sample || this.sample.width !== size.x || this.sample.height !== size.y) {
      this.free();
      this.sample = new THREE.WebGLRenderTarget(size.x, size.y, { type: THREE.HalfFloatType, samples: 0 });
      this.sum = new THREE.WebGLRenderTarget(size.x, size.y, { type: THREE.HalfFloatType, depthBuffer: false });
      this.i = 0;
    }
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
    if (omni) omni.intensity = keep.omni; // light that reached the inside after a bounce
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

    const auto = renderer.autoClear;
    renderer.autoClear = false;
    this.quad.material = this.blend;
    this.blend.uniforms.map!.value = this.sample.texture;
    this.blend.blendAlpha = 1 / (i + 1);
    renderer.setRenderTarget(this.sum);
    renderer.render(this.quadScene, this.quadCam);
    renderer.setRenderTarget(null);
    renderer.toneMapping = tone;
    // the first few averages are still noisy: the plain picture stays up until they are not
    if (i >= 7) {
      this.quad.material = this.show;
      this.show.uniforms.map!.value = this.sum!.texture;
      renderer.render(this.quadScene, this.quadCam);
    }
    renderer.autoClear = auto;
    renderer.shadowMap.needsUpdate = true; // the next moving frame wants the plain key shadow back
    this.i++;
    return !this.done;
  }

  private free() { this.sample?.dispose(); this.sum?.dispose(); this.sample = this.sum = null; }
  dispose() { this.free(); this.quad.geometry.dispose(); this.blend.dispose(); this.show.dispose(); }
}

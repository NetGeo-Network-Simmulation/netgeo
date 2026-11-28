/**
 * Shared surface finish for every device and rack material (RC4: "textures far below Packet Tracer").
 *
 * No textures and no extra draw calls: a material keeps its own maps and gets a small shader patch that adds
 * object-space micro-variation (powder-coat orange peel or brushed streaks) to roughness, a hint of it to albedo, and a
 * screen-space bump from the same field, faded out where it would alias. One program per finish, shared by every SKU.
 * Plus a neutral studio IBL (generated in code) so metal reads as metal instead of flat grey.
 */
import * as THREE from 'three';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';

export type Finish = 'powder' | 'brushed';

/** GLB material names are `<sku>-<layer>`; painted shells get powder coat, bare metal parts brushed. `-face` carries the printed
 *  silkscreen atlas: the orange-peel noise/bump scratched its labels and speckled the plate (RC18 F-06), so it stays clean. */
export function finishFor(name: string): Finish | null {
  if (/-(nickel|steel-bare|handle|latch|mount)$/.test(name)) return 'brushed';
  if (/-(steel|panel|coat|case|cover|bezel|shell|lid|rear|top|main|dark)$/.test(name)) return 'powder';
  return null;
}

const VERT_DECL = 'varying vec3 vNgPos;\n';
const FRAG_DECL = /* glsl */ `
varying vec3 vNgPos;
float ngHash(vec3 p) { p = fract(p * 0.3183099 + 0.1); p *= 17.0; return fract(p.x * p.y * p.z * (p.x + p.y + p.z)); }
float ngNoise(vec3 x) {
  vec3 i = floor(x), f = fract(x); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(mix(ngHash(i), ngHash(i + vec3(1,0,0)), f.x), mix(ngHash(i + vec3(0,1,0)), ngHash(i + vec3(1,1,0)), f.x), f.y),
             mix(mix(ngHash(i + vec3(0,0,1)), ngHash(i + vec3(1,0,1)), f.x), mix(ngHash(i + vec3(0,1,1)), ngHash(i + vec3(1,1,1)), f.x), f.y), f.z);
}
`;

/** Field in [-0.5, 0.5]: powder = isotropic ~4 mm orange peel; brushed = streaks along x (~0.6 mm across). */
const FIELD: Record<Finish, string> = {
  powder: 'ngNoise(vNgPos * 260.0) * 0.65 + ngNoise(vNgPos * 900.0) * 0.35 - 0.5',
  brushed: 'ngNoise(vNgPos * vec3(18.0, 1600.0, 1600.0)) - 0.5',
};
const AMP: Record<Finish, { rough: number; tint: number; bump: number }> = {
  powder: { rough: 0.1, tint: 0.02, bump: 0.00012 }, // bump = height amplitude in metres (exaggerated)
  brushed: { rough: 0.22, tint: 0.05, bump: 0.0002 },
};

/** Patch a standard material in place (idempotent). Returns whether it was patched. */
export function applyFinish(material: THREE.Material, finish: Finish): boolean {
  const m = material as THREE.MeshStandardMaterial;
  if (!m.isMeshStandardMaterial || m.userData.ngFinish) return false;
  m.userData.ngFinish = finish;
  const a = AMP[finish];
  m.onBeforeCompile = (sh) => {
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', '#include <common>\n' + VERT_DECL)
      .replace('#include <begin_vertex>', '#include <begin_vertex>\nvNgPos = transformed;');
    sh.fragmentShader = sh.fragmentShader
      .replace('#include <common>', '#include <common>\n' + FRAG_DECL)
      .replace('#include <color_fragment>', `#include <color_fragment>
float ngField = ${FIELD[finish]};
// fade where one pixel already spans several features (distant rack): avoids sparkle, keeps the mean
float ngFade = clamp(1.0 - length(fwidth(vNgPos)) * ${finish === 'powder' ? '180.0' : '400.0'}, 0.0, 1.0);
diffuseColor.rgb *= 1.0 + ngField * ${a.tint.toFixed(4)} * ngFade;`)
      .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
roughnessFactor = clamp(roughnessFactor + ngField * ${a.rough.toFixed(4)} * ngFade, 0.04, 1.0);`)
      .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>
{
  vec3 dpx = dFdx(-vViewPosition), dpy = dFdy(-vViewPosition);
  float hx = dFdx(ngField), hy = dFdy(ngField);
  vec3 r1 = cross(dpy, normal), r2 = cross(normal, dpx);
  float det = dot(dpx, r1);
  normal = normalize(abs(det) * normal - sign(det) * (hx * r1 + hy * r2) * ${a.bump.toFixed(5)} * ngFade);
}`);
  };
  m.customProgramCacheKey = () => 'ng-finish-' + finish;
  m.needsUpdate = true;
  return true;
}

/** Finish every material of a loaded GLB scene by its layer name; sharpens its face atlases at grazing angles too. */
export function upliftScene(root: THREE.Object3D): void {
  root.traverse((o) => {
    const mesh = o as THREE.Mesh;
    if (!mesh.isMesh) return;
    for (const mat of Array.isArray(mesh.material) ? mesh.material : [mesh.material]) {
      const f = finishFor(mat.name);
      if (f) applyFinish(mat, f);
      const map = (mat as THREE.MeshStandardMaterial).map;
      if (map && map.anisotropy < 16) { map.anisotropy = 16; map.needsUpdate = true; } // silkscreen stays readable off-axis
    }
  });
}

/** Neutral studio reflections (PMREM of three's RoomEnvironment): one small cube texture per renderer, no file. */
export function studioEnvironment(renderer: THREE.WebGLRenderer): THREE.Texture {
  const pmrem = new THREE.PMREMGenerator(renderer);
  const room = new RoomEnvironment();
  const tex = pmrem.fromScene(room, 0.04).texture;
  room.dispose();
  pmrem.dispose();
  return tex;
}

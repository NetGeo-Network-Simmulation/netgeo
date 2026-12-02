import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { Box } from 'lucide-react';
import { FidelityLabel } from '@/components/ui/FidelityLabel';
import type { DeviceType } from '@/api/client';
import { getBootGeometry, getVisualChassis, loadBrandAssets, type ChassisFamily } from '@/lib/three/bootAssets';

export function DevicePreview3D({ family, label, fidelity }: { family?: string | null; label: string; fidelity?: DeviceType['fidelity'] }) {
  const hostRef = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<'idle' | 'loading' | 'ready' | 'error'>(family ? 'loading' : 'idle');

  useEffect(() => {
    const host = hostRef.current;
    if (!host || !family) {
      setState('idle');
      return;
    }
    const probe = document.createElement('canvas');
    if (!probe.getContext('webgl2') && !probe.getContext('webgl')) {
      setState('error');
      return;
    }

    let renderer: THREE.WebGLRenderer | undefined;
    let observer: ResizeObserver | undefined;
    let frame = 0;
    let disposed = false;
    setState('loading');
    loadBrandAssets([family as ChassisFamily]).then(() => {
      if (disposed) return;
      const visual = getVisualChassis(family as ChassisFamily)?.clone(true);
      const geometry = getBootGeometry(family as ChassisFamily);
      const root = visual ?? (geometry ? new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ color: 0x7f8996, roughness: 0.62 })) : undefined);
      if (!root) throw new Error('No preview asset');

      const scene = new THREE.Scene();
      scene.add(root);
      scene.add(new THREE.HemisphereLight(0xffffff, 0x30343b, 2.4));
      const key = new THREE.DirectionalLight(0xffffff, 2.8);
      key.position.set(3, 4, 5);
      scene.add(key);
      const box = new THREE.Box3().setFromObject(root);
      const size = box.getSize(new THREE.Vector3());
      root.position.sub(box.getCenter(new THREE.Vector3()));
      const camera = new THREE.PerspectiveCamera(28, 1, 0.01, 100);
      camera.position.set(size.x * 0.9, Math.max(size.y, size.x * 0.16), Math.max(size.z * 2.2, size.x * 1.25));
      camera.lookAt(0, 0, 0);
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      renderer.outputColorSpace = THREE.SRGBColorSpace;
      renderer.toneMapping = THREE.ReinhardToneMapping;
      host.appendChild(renderer.domElement);

      const resize = () => {
        const width = host.clientWidth || 1;
        const height = host.clientHeight || 1;
        renderer!.setSize(width, height, false);
        camera.aspect = width / height;
        camera.updateProjectionMatrix();
      };
      resize();
      observer = new ResizeObserver(resize);
      observer.observe(host);
      const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      const render = () => {
        if (!reduceMotion) root.rotation.y += 0.0025;
        renderer!.render(scene, camera);
        frame = requestAnimationFrame(render);
      };
      render();
      setState('ready');
    }).catch(() => !disposed && setState('error'));

    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
      observer?.disconnect();
      renderer?.forceContextLoss(); // free the GPU context now, not at a later GC (F-11)
      renderer?.dispose();
      renderer?.domElement.remove();
    };
  }, [family]);

  return (
    <div className="relative h-52 overflow-hidden rounded-xl border border-fg/10 bg-recess/35" aria-label={`3D preview of ${label}`}>
      <div ref={hostRef} className="h-full w-full" />
      <FidelityLabel fidelity={fidelity} className="absolute bottom-2 left-2 bg-recess/60" />
      {state !== 'ready' && (
        <div className="absolute inset-0 grid place-items-center text-center text-fg/40">
          <div><Box className="mx-auto h-7 w-7" /><p className="mt-2 text-xs">{state === 'loading' ? 'Loading 3D preview…' : '3D preview unavailable'}</p></div>
        </div>
      )}
    </div>
  );
}

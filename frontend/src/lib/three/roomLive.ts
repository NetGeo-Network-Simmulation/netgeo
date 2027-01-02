import * as THREE from 'three';
import type { SiteCooling } from '@/api/client';
import { baseY, itemModel, modelId, type RoomItem, type RoomKind, type RoomMount, type SiteRoom } from './roomPlan';

/** What decides how the room is built. Switches, setpoints and ratings are not in it: they only change what the screens say. */
export const roomShapeKey = (room: SiteRoom | null) =>
  room ? JSON.stringify([room.width_m, room.depth_m, room.height_m, room.walls, room.items.map((i) => [i.id, i.kind, modelId(i), i.x, i.z, i.turn]), room.mounts ?? [], room.rows ?? [], room.floor_tile ?? '']) : '';

/** Where each model shows its state: x and height of the display's middle, its size and how far it stands off the front, metres. */
const SCREEN: Record<string, { x: number; y: number; w: number; h: number; out: number }> = {
  'room-cooler': { x: 0.21, y: 1.533, w: 0.196, h: 0.098, out: 0.0172 }, 'room-inrow': { x: 0, y: 1.889, w: 0.13, h: 0.067, out: 0.0172 },
  'room-cabinet': { x: 0, y: 1.616, w: 0.245, h: 0.123, out: 0.0172 }, 'room-battery': { x: 0, y: 1.44, w: 0.2, h: 0.034, out: 0.003 },
  'room-ats': { x: 0, y: 0.5396, w: 0.164, h: 0.0744, out: 0.0172 }, 'room-ats-630': { x: 0, y: 0.9250, w: 0.2624, h: 0.1275, out: 0.0258 },
  'room-genset-33': { x: 0, y: 1.0926, w: 0.21, h: 0.1, out: -0.0275 }, 'room-genset-50': { x: 0, y: 1.1996, w: 0.21, h: 0.1, out: -0.0275 }, 'room-genset-900': { x: 0, y: 2.1361, w: 0.4783, h: 0.1781, out: -0.0701 },
  'chassis-delta-modulon-dph-80k': { x: 0, y: 1.2625, w: 0.224, h: 0.13, out: 0.012 }, 'chassis-huawei-ups5000-e-120k-fm': { x: 0, y: 1.78, w: 0.2, h: 0.1, out: 0.012 },
};
const CELL_W = 256, CELL_H = 128;
export type RoomItemState = SiteCooling['items'][number];

export const minutes = (m: number | null | undefined) => (m == null ? '' : m >= 90 ? `${(m / 60).toFixed(1)} h` : `${Math.round(m)} min`);
/** Two lines for the display, and whether it is a good (green), waiting (amber) or bad (red) state. */
export function screenText(kind: RoomKind, s: RoomItemState | undefined): { big: string; small: string; tone: 'ok' | 'warn' | 'bad' | 'off' } {
  if (!s) return { big: '--', small: '', tone: 'off' };
  if (s.state === 'off') return { big: 'OFF', small: 'switched off', tone: 'off' };
  if (s.state === 'no-power') return { big: 'NO POWER', small: 'mains lost', tone: 'bad' };
  if (s.state === 'no-fuel') return { big: 'NO FUEL', small: 'tank is empty', tone: 'bad' };
  if (s.state === 'not-connected') return { big: 'NOT WIRED', small: 'needs a transfer switch', tone: 'bad' };
  if (s.state === 'standby') return { big: 'READY', small: `tank for ${minutes(s.runtime_min)}`, tone: 'ok' };
  if (s.state === 'setup') return { big: 'SETUP', small: 'enter its capacity', tone: 'warn' };
  const tone = s.state === 'overload' ? 'bad' : s.state === 'battery' ? 'warn' : 'ok';
  if (kind === 'ats') return { big: s.state === 'genset' ? 'GENERATOR' : 'MAINS', small: s.state === 'overload' ? 'OVERLOAD' : `${Math.round(s.load_pct ?? 0)} % of its rating`, tone: s.state === 'genset' ? 'warn' : tone };
  if (kind === 'battery') return { big: minutes(s.runtime_min) || 'READY', small: s.state === 'battery' ? 'discharging' : 'charged', tone };
  if (kind === 'genset') return { big: `${Math.round(s.load_pct ?? 0)} %`, small: s.state === 'overload' ? 'OVERLOAD' : `fuel for ${minutes(s.runtime_min)}`, tone };
  if (kind === 'ups') return { big: s.load_pct == null ? 'READY' : `${Math.round(s.load_pct)} %`, small: s.state === 'overload' ? 'OVERLOAD' : `${s.state === 'battery' ? 'battery' : 'mains'}${s.runtime_min ? `, ${minutes(s.runtime_min)}` : ''}`, tone };
  return { big: `${(s.setpoint_c ?? 22).toFixed(1)} °C`, small: s.state === 'overload' ? 'cannot keep up' : `cooling ${Math.round(s.load_pct ?? 0)} %`, tone };
}

export interface RoomScreens { mesh: THREE.Mesh; /** Redraws what changed; false when every display already says this. */ show: (states: readonly RoomItemState[]) => boolean; /** Carries one item's display ``dx``, ``dz`` metres from where it was built. */ shift: (id: string, dx: number, dz: number) => void; dispose: () => void }

/** The displays of all room equipment: one texture and one mesh, so they cost a single draw call. */
export function roomScreens(items: readonly RoomItem[]): RoomScreens | null {
  if (!items.length) return null;
  const canvas = document.createElement('canvas');
  canvas.width = CELL_W;
  canvas.height = CELL_H * items.length;
  const cx = canvas.getContext('2d'), n = items.length;
  if (!cx) return null;
  const pos: number[] = [], uv: number[] = [], index: number[] = [], up = new THREE.Vector3(0, 1, 0), said: string[] = [];
  items.forEach((item, k) => {
    const m = itemModel(item), s = SCREEN[m.asset]!, z = m.d / 2 + s.out;
    for (const [sx, sy] of [[-1, -1], [1, -1], [1, 1], [-1, 1]] as const) {
      const p = new THREE.Vector3(s.x + (sx * s.w) / 2, s.y + (sy * s.h) / 2, z).applyAxisAngle(up, (item.turn * Math.PI) / 180);
      pos.push(item.x + p.x, p.y + baseY(item), item.z + p.z);
      uv.push((sx + 1) / 2, 1 - (k + (1 - sy) / 2) / n);
    }
    index.push(...[0, 1, 2, 0, 2, 3].map((q) => q + k * 4));
  });
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  geometry.setIndex(index);
  geometry.computeVertexNormals();
  const map = new THREE.CanvasTexture(canvas);
  map.colorSpace = THREE.SRGBColorSpace;
  map.anisotropy = 4;
  const material = new THREE.MeshBasicMaterial({ map, toneMapped: false }), mesh = new THREE.Mesh(geometry, material);
  mesh.name = 'room-screens';
  mesh.raycast = () => {}; // a click lands on the cabinet behind it
  const TONE = { ok: '#59d98a', warn: '#f2b54b', bad: '#ff6b5e', off: '#7c858c' };
  return {
    mesh,
    shift(id, dx, dz) {
      const k = items.findIndex((i) => i.id === id), at = geometry.getAttribute('position');
      if (k < 0) return;
      for (let v = k * 4; v < k * 4 + 4; v++) at.setXYZ(v, pos[v * 3]! + dx, pos[v * 3 + 1]!, pos[v * 3 + 2]! + dz);
      at.needsUpdate = true;
      geometry.computeBoundingSphere();
    },
    show(states) {
      let changed = false;
      items.forEach((item, k) => {
        const t = screenText(item.kind, states.find((s) => s.id === item.id)), key = `${t.big}|${t.small}|${t.tone}`;
        if (said[k] === key) return;
        said[k] = key;
        changed = true;
        const y = k * CELL_H;
        cx.fillStyle = '#07141a';
        cx.fillRect(0, y, CELL_W, CELL_H);
        cx.fillStyle = TONE[t.tone];
        cx.fillRect(0, y, 7, CELL_H);
        cx.textAlign = 'center';
        cx.textBaseline = 'middle';
        cx.font = `600 ${t.big.length > 7 ? 42 : 54}px system-ui, sans-serif`;
        cx.fillText(t.big, CELL_W / 2 + 3, y + 50, CELL_W - 24);
        cx.fillStyle = '#b9c7cd';
        cx.font = '26px system-ui, sans-serif';
        cx.fillText(t.small, CELL_W / 2 + 3, y + 98, CELL_W - 24);
      });
      if (changed) map.needsUpdate = true;
      return changed;
    },
    dispose() { mesh.removeFromParent(); geometry.dispose(); material.dispose(); map.dispose(); },
  };
}

/** Camera pose straight in front of one item, a little from the side and above, with whatever stands before it cut away. */
/** The camera in front of a device that hangs in the room: from below for the ceiling, from inside the room for a wall. */
export function mountView(room: SiteRoom, m: RoomMount, aspect: number): { az: number; elev: number; span: number; cx: number; cy: number; cz: number; clear: number } {
  const up = m.on === 'ceiling';
  return { az: up ? (38 * Math.PI) / 180 : ((m.turn + 20) * Math.PI) / 180, elev: ((up ? -35 : 10) * Math.PI) / 180, span: Math.max(0.4, 0.5 / aspect), cx: m.x, cy: up ? room.height_m : m.up, cz: m.z, clear: 1.2 };
}
export function itemPose(item: RoomItem, aspect: number): { az: number; elev: number; span: number; cx: number; cy: number; cz: number; clear: number } {
  const s = itemModel(item), az = ((item.turn + 9) * Math.PI) / 180;
  return { az, elev: (6 * Math.PI) / 180, span: Math.max(s.h / 2 + 0.22, (s.w / 2 + 0.75) / aspect), cx: item.x, cy: s.h / 2 - 0.05 + baseY(item), cz: item.z, clear: Math.max(s.d / 2 + 0.2, 0.72) };
}

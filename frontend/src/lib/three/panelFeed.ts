/** Keeps the backend panel-state subscription equal to "the devices drawn in detail" (mid/near with LEDs or a screen). */
import type { DeviceInstancer } from './deviceInstancing';
import type { PanelSource } from '@/api/panelState';

export const FEED_MAX_NODES = 400;
export const FEED_POLL_MS = 500;

export function startPanelFeed(inst: DeviceInstancer, source: PanelSource, onUpdate?: () => void): () => void {
  let key = '';
  let unsub: (() => void) | null = null;
  let stopped = false;
  const sync = async () => {
    const ids = inst.activeNodes().slice(0, FEED_MAX_NODES).sort();
    const next = ids.join(',');
    if (next === key) return;
    key = next;
    unsub?.(); unsub = null;
    if (!ids.length) return;
    try {
      const snap = await source.snapshot(ids);
      if (!stopped && key === next) {
        inst.applyStates(snap.nodes);
        onUpdate?.();
      }
    } catch { /* no panel endpoint yet: LEDs stay off, nothing else breaks */ }
    if (!stopped && key === next) {
      unsub = source.subscribe(ids, (d) => {
        inst.applyStates(d.nodes);
        onUpdate?.();
      });
    }
  };
  const timer = setInterval(() => void sync(), FEED_POLL_MS);
  void sync();
  return () => { stopped = true; clearInterval(timer); unsub?.(); };
}

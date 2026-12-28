import { useState } from 'react';
import { EdgeLabelRenderer, useReactFlow } from '@xyflow/react';

/** Called when a cable end is dropped on a device: the canvas then asks for the port. */
export type MoveCableEnd = (linkId: string, end: 'source' | 'target', nodeId: string) => void;

/** Grips on both drawn ends of a selected cable. Drag one onto a device, its own included, to plug that end in elsewhere. */
export function CableGrips({ id, ends, onMove }: { id: string; ends: { source: [number, number]; target: [number, number] }; onMove: MoveCableEnd }) {
  const { screenToFlowPosition } = useReactFlow();
  const [drag, setDrag] = useState<{ end: 'source' | 'target'; x: number; y: number } | null>(null);
  return (
    <EdgeLabelRenderer>
      {(['source', 'target'] as const).map((end) => {
        const [x, y] = drag?.end === end ? [drag.x, drag.y] : ends[end];
        return (
          <button
            key={end}
            type="button"
            tabIndex={-1}
            aria-label="Move this cable end"
            title="Drag to another port or device"
            className="nodrag nopan absolute size-4 cursor-grab touch-none rounded-full border-2 border-[var(--ng-primary)] bg-[var(--ng-bg-0)] active:cursor-grabbing"
            style={{ transform: `translate(-50%, -50%) translate(${x}px, ${y}px)`, zIndex: 2000, pointerEvents: drag ? 'none' : 'all' }}
            onPointerDown={(e) => {
              if (e.button !== 0) return;
              e.preventDefault();
              e.stopPropagation();
              const from = { x: e.clientX, y: e.clientY };
              const move = (ev: PointerEvent) => setDrag({ end, ...screenToFlowPosition({ x: ev.clientX, y: ev.clientY }) });
              const stop = () => {
                window.removeEventListener('pointermove', move);
                window.removeEventListener('pointerup', up);
                window.removeEventListener('pointercancel', stop);
                window.removeEventListener('keydown', key, true);
                setDrag(null);
              };
              const up = (ev: PointerEvent) => {
                stop();
                if (Math.hypot(ev.clientX - from.x, ev.clientY - from.y) < 4) return;
                const node = document.elementsFromPoint(ev.clientX, ev.clientY).map((el) => el.closest<HTMLElement>('.react-flow__node')).find(Boolean)?.dataset.id;
                if (node) onMove(id, end, node);
              };
              const key = (ev: KeyboardEvent) => { if (ev.key === 'Escape') { ev.stopPropagation(); stop(); } };
              window.addEventListener('pointermove', move);
              window.addEventListener('pointerup', up);
              window.addEventListener('pointercancel', stop);
              window.addEventListener('keydown', key, true);
            }}
          />
        );
      })}
    </EdgeLabelRenderer>
  );
}

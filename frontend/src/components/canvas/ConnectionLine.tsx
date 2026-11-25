/**
 * ConnectionLine — live preview while dragging a new connection: a straight
 * dashed cable (same shape the link will take) with a dot at the free end.
 * Registered via `connectionLineComponent` prop on ReactFlow.
 */
import type { ConnectionLineComponentProps } from '@xyflow/react';

export function ConnectionLine({ fromX, fromY, toX, toY }: ConnectionLineComponentProps) {
  // React Flow can report the pointer before the source handle has a measurable position.
  if (![fromX, fromY, toX, toY].every(Number.isFinite)) return null;
  return (
    <g>
      <path
        d={`M${fromX},${fromY} L${toX},${toY}`}
        fill="none"
        stroke="var(--ng-primary)"
        strokeWidth={1.75}
        strokeDasharray="6 4"
        strokeLinecap="round"
        opacity={0.85}
      />
      <circle cx={toX} cy={toY} r={3.5} fill="var(--ng-primary)" />
    </g>
  );
}

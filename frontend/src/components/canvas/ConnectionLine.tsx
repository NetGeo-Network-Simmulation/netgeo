/**
 * ConnectionLine — live preview while dragging a new connection: a straight
 * dashed cable (same shape the link will take) with a dot at the free end.
 * Registered via `connectionLineComponent` prop on ReactFlow.
 */
import type { ConnectionLineComponentProps } from '@xyflow/react';

export function ConnectionLine({ fromX, fromY, toX, toY }: ConnectionLineComponentProps) {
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

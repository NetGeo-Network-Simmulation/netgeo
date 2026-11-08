/**
 * PulseEdge — floating bezier edge with Figma-style endpoint dots (NG-CAP-04).
 *
 * On hover or selection, small circles appear at both endpoints (Figma handle
 * affordance). Pulse dot travels along the path via SMIL animateMotion.
 * Reconnectable: React Flow v12 `reconnectable` prop wired in TopologyCanvas.
 */
import {
  BaseEdge,
  EdgeLabelRenderer,
  Position,
  useInternalNode,
  useStore,
  type EdgeProps,
} from '@xyflow/react';
import type { PacketPulse } from '@/store/labStore';
import { useUiStore } from '@/store/uiStore';
import { routingOf, useTopoUiStore } from '@/store/topoUiStore';
import { getFloatingEdgeParams } from './floatingEdge';
import { edgeStroke } from '@/lib/topologyEdgeStyle';
import { edgeLabelAnchor, edgePath, showEdgeDetail, zigzagPath } from './edgeRouting';

/** Port-label anchor next to a cable end, pushed outward from the icon. */
export function portLabelPos(x: number, y: number, side: Position) {
  switch (side) {
    case Position.Right:
      return { x: x + 6, y: y - 4, anchor: 'start' as const };
    case Position.Left:
      return { x: x - 6, y: y - 4, anchor: 'end' as const };
    case Position.Top:
      return { x: x + 5, y: y - 6, anchor: 'start' as const };
    default:
      return { x: x + 5, y: y + 12, anchor: 'start' as const };
  }
}

export interface PulseEdgeData extends Record<string, unknown> {
  pulse?: PacketPulse;
  /** true when the pulse travels target -> source. */
  pulseReverse?: boolean;
  /** Midpoint label shown whenever a link carries bandwidth (design §6.1). */
  label?: string;
  /** Stashed iface IDs for onReconnect rollback (not rendered). */
  a_iface?: string;
  b_iface?: string;
  statusFill?: string;
  /** Per-end dot fill (a = source end); falls back to statusFill. */
  aFill?: string;
  bFill?: string;
  aPort?: string;
  bPort?: string;
  /** Serial cable: lightning zig-zag instead of a routed path. */
  zigzag?: boolean;
  rails?: boolean;
  mediaLabel?: string;
}

export function PulseEdge(props: EdgeProps) {
  const mode = useTopoUiStore((s) => routingOf(s.edgeRouting, useUiStore.getState().projectId));
  const detail = useStore((s) => showEdgeDetail(s.transform[2]));
  const zoom = useStore((s) => s.transform[2]);
  const sourceNode = useInternalNode(props.source);
  const targetNode = useInternalNode(props.target);

  // Nodes not yet measured (first paint) — skip; React Flow re-renders once sized.
  if (!sourceNode || !targetNode) return null;

  const { sx, sy, tx, ty, sourcePos, targetPos } = getFloatingEdgeParams(sourceNode, targetNode);
  const data = (props.data ?? {}) as PulseEdgeData;
  const [routed] = edgePath(mode, {
    sourceX: sx,
    sourceY: sy,
    sourcePosition: sourcePos,
    targetX: tx,
    targetY: ty,
    targetPosition: targetPos,
  });
  const path = data.zigzag ? zigzagPath(sx, sy, tx, ty) : routed;
  const labelAt = edgeLabelAnchor(sx, sy, tx, ty, zoom, !!props.selected);
  const aFill = data.aFill ?? data.statusFill ?? 'var(--ng-fg-muted)';
  const bFill = data.bFill ?? data.statusFill ?? 'var(--ng-fg-muted)';
  const ends = [
    { x: sx, y: sy, side: sourcePos, text: data.aPort },
    { x: tx, y: ty, side: targetPos, text: data.bPort },
  ];
  const pulse = data.pulse;
  // Show Figma-style endpoint handles on hover or selection.
  const showHandles = props.selected;

  return (
    <>
      <BaseEdge id={props.id} path={path} style={{ ...props.style, stroke: edgeStroke({ stroke: String(props.style?.stroke ?? 'var(--ng-fg-muted)') }, props.selected) }} />
      {data.rails && (
        // Inner bg-coloured stroke carves the thick line into two parallel rails.
        <path d={path} fill="none" stroke="var(--ng-panel)" strokeWidth={2} pointerEvents="none" />
      )}

      {/* Figma-style endpoint circles — visible when edge is selected. */}
      {showHandles && (
        <g pointerEvents="none">
          <circle cx={sx} cy={sy} r={5} fill="var(--ng-primary)" stroke="var(--ng-panel)" strokeWidth={2} opacity={0.95} />
          <circle cx={tx} cy={ty} r={5} fill="var(--ng-primary)" stroke="var(--ng-panel)" strokeWidth={2} opacity={0.95} />
        </g>
      )}

      <g pointerEvents="none">
        <circle cx={sx} cy={sy} r={3.5} fill={aFill} stroke="var(--ng-panel)" strokeWidth={1.2} />
        <circle cx={tx} cy={ty} r={3.5} fill={bFill} stroke="var(--ng-panel)" strokeWidth={1.2} />
        {detail &&
          ends.map((e, i) => {
            if (!e.text) return null;
            const p = portLabelPos(e.x, e.y, e.side);
            return (
              <text
                key={i}
                x={p.x}
                y={p.y}
                textAnchor={p.anchor}
                className="fill-fg/70"
                style={{ fontSize: 8, paintOrder: 'stroke', stroke: 'var(--ng-panel)', strokeWidth: 2.5 }}
              >
                {e.text}
              </text>
            );
          })}
        <title>{data.mediaLabel ?? 'Unplanned link'}</title>
      </g>

      {data.label && labelAt && (
        <EdgeLabelRenderer>
          <div
            style={{ transform: `translate(-50%, -50%) translate(${labelAt.x}px, ${labelAt.y}px)` }}
            className="pointer-events-none absolute rounded border border-fg/10 bg-panel px-1 py-0.5 text-[10px] text-fg/70 backdrop-blur-sm"
          >
            {data.label}
          </div>
        </EdgeLabelRenderer>
      )}
      {pulse && (
        // Keyed by pulse so a new pulse restarts the SMIL animation.
        <g key={pulse.key} pointerEvents="none" className="motion-reduce:hidden">
          <circle r={5} fill="var(--ng-primary)" stroke="var(--ng-panel)" strokeWidth={1.5}>
            <animateMotion
              dur="0.9s"
              repeatCount="1"
              fill="freeze"
              path={path}
              calcMode="linear"
              keyPoints={data.pulseReverse ? '1;0' : '0;1'}
              keyTimes="0;1"
            />
            <animate attributeName="opacity" values="1;1;0" keyTimes="0;0.85;1" dur="1.1s" fill="freeze" />
            <title>{pulse.info}</title>
          </circle>
        </g>
      )}
    </>
  );
}

/**
 * PulseEdge — Packet Tracer style link: a straight cable from icon edge to icon
 * edge (parallel links bow apart), with a link light sitting on each end.
 * Cable type reads from the stroke pattern (topologyEdgeStyle). Port labels and
 * the link tooltip live in LinkLabels so they can avoid each other.
 * The pulse dot travels along the path via SMIL animateMotion.
 */
import { BaseEdge, useInternalNode, type EdgeProps } from '@xyflow/react';
import type { PacketPulse } from '@/store/labStore';
import { edgeGeometry, linkSamples } from './floatingEdge';
import { edgeStroke } from '@/lib/topologyEdgeStyle';
import { zigzagPath } from './edgeRouting';

import { CableGrips, type MoveCableEnd } from './CableGrips';

export interface PulseEdgeData extends Record<string, unknown> {
  pulse?: PacketPulse;
  /** true when the pulse travels target -> source. */
  pulseReverse?: boolean;
  /** Link tooltip text ("Copper, 1G, 1 m estimate"), shown on hover/selection. */
  label?: string;
  /** Stashed iface IDs for onReconnect rollback (not rendered). */
  a_iface?: string;
  b_iface?: string;
  statusFill?: string;
  /** Per-end light fill (a = source end); falls back to statusFill. */
  aFill?: string;
  bFill?: string;
  aPort?: string;
  bPort?: string;
  /** Serial cable: lightning zig-zag instead of a plain line. */
  zigzag?: boolean;
  rails?: boolean;
  mediaLabel?: string;
  /** Sideways bow in px: parallel links fan out, 0 = straight. */
  bend?: number;
  /** Status in words on the cable (high-contrast theme, telemetry overlay): never colour alone. */
  badge?: string;
  onMoveEnd?: MoveCableEnd;
}

export function PulseEdge(props: EdgeProps) {
  const sourceNode = useInternalNode(props.source);
  const targetNode = useInternalNode(props.target);

  // Nodes not yet measured (first paint) — skip; React Flow re-renders once sized.
  if (!sourceNode || !targetNode) return null;

  const data = (props.data ?? {}) as PulseEdgeData;
  const g = edgeGeometry(sourceNode, targetNode, data.bend ?? 0);
  const path = data.zigzag && !data.bend ? zigzagPath(g.sx, g.sy, g.tx, g.ty) : g.path;
  const aFill = data.aFill ?? data.statusFill ?? 'var(--ng-fg-muted)';
  const bFill = data.bFill ?? data.statusFill ?? 'var(--ng-fg-muted)';
  const pulse = data.pulse;
  const mid = data.badge ? linkSamples(g, Infinity)[1] : undefined;

  return (
    <>
      {props.selected && (
        // Selection reads along the cable itself: a soft accent halo under the line.
        <path d={path} fill="none" stroke="var(--ng-primary)" strokeOpacity={0.22} strokeWidth={9} strokeLinecap="round" pointerEvents="none" />
      )}
      <BaseEdge id={props.id} path={path} style={{ ...props.style, stroke: edgeStroke({ stroke: String(props.style?.stroke ?? 'var(--ng-fg-muted)') }, props.selected) }} />
      {data.rails && (
        // Inner ground-coloured stroke carves the thick line into two parallel rails.
        <path d={path} fill="none" stroke="var(--ng-bg-0)" strokeWidth={2} pointerEvents="none" />
      )}

      {/* Link lights: on the cable end, which sits on the icon edge. */}
      <g pointerEvents="none">
        <circle cx={g.sx} cy={g.sy} r={4} fill={aFill} stroke="var(--ng-bg-0)" strokeWidth={1.25} />
        <circle cx={g.tx} cy={g.ty} r={4} fill={bFill} stroke="var(--ng-bg-0)" strokeWidth={1.25} />
      </g>

      {props.selected && data.onMoveEnd && <CableGrips id={props.id} ends={{ source: [g.sx, g.sy], target: [g.tx, g.ty] }} onMove={data.onMoveEnd} />}

      {mid && data.badge && (
        <g pointerEvents="none" transform={`translate(${mid.x} ${mid.y})`}>
          <rect x={-(data.badge.length * 3.2 + 5)} y={-8} width={data.badge.length * 6.4 + 10} height={16} rx={4} fill="var(--ng-bg-0)" stroke="var(--ng-fg-muted)" />
          <text textAnchor="middle" dominantBaseline="central" fontSize={10} fontWeight={600} fill="var(--ng-fg)">{data.badge}</text>
        </g>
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

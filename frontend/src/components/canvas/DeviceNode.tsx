/**
 * DeviceNode — custom React Flow node renderer for a NetGeo device.
 * Sketch style (no card box): hand-drawn icon, name below, small IP / gateway
 * caption, so dense labs stay readable. Status dot on the icon corner; selection
 * is an outline glow around the icon. Handles on all four sides allow link
 * creation in any direction (revealed on hover).
 * Memoized: with thousands of nodes, re-rendering only changed nodes matters.
 */
import { memo } from 'react';
import { Handle, Position, type NodeProps } from '@xyflow/react';
import type { NodeKind, NodeMode, NodeStatus, Nos } from '@/api/types';
import type { NetworkIconKind } from '@/components/icons/NetworkDeviceIcon';
import { cn } from '@/lib/cn';
import { DeviceIcon } from './DeviceIcon';

export interface DeviceNodeData extends Record<string, unknown> {
  name: string;
  kind: NodeKind;
  nos: Nos;
  mode: NodeMode;
  status: NodeStatus;
  /** Management IP (first configured interface address), if any. */
  ip?: string;
  /** Default gateway, shown as `gw x` under the IP on hosts. */
  gateway?: string;
  /** Protocol overlay active but this node isn't a member → fade it back. */
  dim?: boolean;
  /** Protocol overlay member → ring it so the set stands out. */
  highlight?: boolean;
  /** Custom icon id from iconStore, if assigned. */
  icon?: string;
  iconKind?: NetworkIconKind;
  vendorBadge?: string;
}

/** Status → badge dot color (theme-aware semantic tokens). */
const STATUS_DOT: Record<NodeStatus, string> = {
  running: 'bg-success',
  booting: 'bg-warning animate-pulse',
  stopped: 'bg-fg/30',
  degraded: 'bg-warning',
  error: 'bg-danger',
};

const STATUS_LABEL: Record<NodeStatus, string> = {
  running: 'Running',
  booting: 'Booting',
  stopped: 'Stopped',
  degraded: 'Degraded',
  error: 'Error',
};

const SIDES = [
  ['top', Position.Top],
  ['right', Position.Right],
  ['bottom', Position.Bottom],
  ['left', Position.Left],
] as const;

function DeviceNodeImpl({ data, selected }: NodeProps) {
  const d = data as DeviceNodeData;

  return (
    <div
      title={`${d.name} — ${STATUS_LABEL[d.status]} (${d.nos})`}
      className={cn('group relative flex w-[120px] flex-col items-center gap-0.5 px-1 py-1', d.dim && 'opacity-60 grayscale')}
    >
      {/* Connection ports (n8n-style): size lives only in globals.css `.react-flow__handle`.
          Faint at rest so they don't crowd the canvas; fully revealed on hover. */}
      {SIDES.map(([side, position]) => (
        <Handle
          key={side}
          type="source"
          position={position}
          id={side}
          className="!opacity-40 transition-opacity duration-fast group-hover:!opacity-100"
        />
      ))}

      <span
        className={cn(
          'relative grid h-14 w-14 place-items-center rounded-full text-fg/85 transition-shadow duration-fast',
          selected && 'text-fg shadow-[0_0_0_1.5px_rgb(var(--ng-fg-rgb)/0.55),0_0_12px_rgb(var(--ng-fg-rgb)/0.25)]',
          !selected && 'group-hover:text-fg',
          d.highlight && 'shadow-[0_0_0_2px_var(--ng-primary)]',
        )}
      >
        <DeviceIcon kind={d.kind} iconKind={d.iconKind} iconId={d.icon} className="h-12 w-12" />
        <span
          className={cn('absolute bottom-1 right-1 h-2.5 w-2.5 rounded-full ring-2 ring-recess/40', STATUS_DOT[d.status])}
          aria-hidden
        />
      </span>

      <p className="max-w-full truncate text-[12px] font-semibold leading-tight text-fg/90">{d.name}</p>
      {(d.ip || d.gateway || d.mode === 'emul' || d.vendorBadge) && (
        <div className="flex max-w-full flex-col items-center font-mono text-[10px] leading-tight text-fg/70">
          {d.ip && <span className="max-w-full truncate">{d.ip}</span>}
          {d.gateway && <span className="max-w-full truncate text-fg/60">gw {d.gateway}</span>}
          {(d.mode === 'emul' || d.vendorBadge) && (
            <span className="max-w-full truncate text-[9px] uppercase tracking-wide text-fg/60">
              {[d.vendorBadge, d.mode === 'emul' ? 'emul' : ''].filter(Boolean).join(' · ')}
            </span>
          )}
        </div>
      )}
    </div>
  );
}

export const DeviceNode = memo(DeviceNodeImpl);

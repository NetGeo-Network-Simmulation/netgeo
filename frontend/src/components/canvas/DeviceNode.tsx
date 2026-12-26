/**
 * DeviceNode — custom React Flow node renderer for a NetGeo device.
 * Packet Tracer logical-view style (no card box): hand-drawn icon, name and kind
 * below on a ground-coloured halo, then IP / gateway. Status dot on the icon
 * corner; selection is a tight terracotta ring around the icon. Handles on the
 * icon's four sides allow drag-to-link (revealed only in Link mode).
 * Memoized: with thousands of nodes, re-rendering only changed nodes matters.
 */
import { memo } from 'react';
import { Handle, Position, type NodeProps } from '@xyflow/react';
import type { HostOS, NodeKind, NodeMode, NodeStatus, Nos } from '@/api/types';
import type { NetworkIconKind } from '@/components/icons/NetworkDeviceIcon';
import { cn } from '@/lib/cn';
import { DeviceIcon } from './DeviceIcon';
import { DeviceName } from '@/components/ui/DeviceName';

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
  /** Host/server operating system, shown in the tooltip caption. */
  os?: HostOS;
}

/** Status → badge dot color (theme-aware semantic tokens). */
const STATUS_DOT: Record<NodeStatus, string> = {
  running: 'bg-success',
  booting: 'bg-warning animate-pulse',
  stopped: 'bg-fg/30',
  degraded: 'bg-warning',
  error: 'bg-danger',
};

export const STATUS_LABEL: Record<NodeStatus, string> = {
  running: 'Running',
  booting: 'Booting',
  stopped: 'Stopped',
  degraded: 'Degraded',
  error: 'Error',
};

const KIND_LABEL: Record<NodeKind, string> = {
  router: 'Router',
  switch: 'Switch',
  host: 'Host',
  ap: 'Access point',
  cpe: 'CPE',
  olt: 'OLT',
  firewall: 'Firewall',
  server: 'Server',
  cloud: 'Cloud',
};

/** Kind line under the name: the pack category / vendor when known, else the device kind. */
export const kindCaption = (d: Pick<DeviceNodeData, 'vendorBadge' | 'kind' | 'mode'>) =>
  [d.vendorBadge || KIND_LABEL[d.kind], d.mode === 'emul' ? 'emul' : ''].filter(Boolean).join(', ');

/** Tooltip suffix: the operating system of a host/server ("" for everything else). */
export const osLabel = (d: Pick<DeviceNodeData, 'kind' | 'os'>) =>
  (d.kind === 'host' || d.kind === 'server') && d.os ? ` — ${d.os === 'windows' ? 'Windows' : 'Linux'}` : '';

const SIDES = [
  ['top', Position.Top],
  ['right', Position.Right],
  ['bottom', Position.Bottom],
  ['left', Position.Left],
] as const;

function DeviceNodeImpl({ data, selected }: NodeProps) {
  const d = data as DeviceNodeData;
  const caption = kindCaption(d);

  return (
    // `title` is safe: ui/TooltipLayer swaps it for a themed tooltip (native ones paint as a black box in the desktop webview).
    <div title={`${d.name} — ${caption}${osLabel(d)}`} className={cn('group relative flex w-[144px] flex-col items-center gap-0.5 px-1 py-1', d.dim && 'opacity-60 grayscale')}>
      <span
        className={cn(
          'ng-node-disc relative grid h-[72px] w-[72px] place-items-center rounded-[20px] text-fg/85 transition-shadow duration-fast',
          selected ? 'text-fg shadow-[0_0_0_2px_var(--ng-primary)]' : 'group-hover:text-fg',
          !selected && d.highlight && 'shadow-[0_0_0_1.5px_rgb(var(--ng-fg-rgb)/0.45)]',
        )}
      >
        {/* Link ports sit on the icon disc. Hidden; shown subtly only on hover in Link mode
            or while a connection is being dragged (globals.css). Still hit-testable for drag-to-link. */}
        {SIDES.map(([side, position]) => (
          <Handle key={side} type="source" position={position} id={side} className="ng-port-handle" />
        ))}
        <DeviceIcon kind={d.kind} iconKind={d.iconKind} iconId={d.icon} className="h-[60px] w-[60px]" size={60} />
        <span
          data-status={d.status}
          className={cn('ng-status-dot absolute bottom-1 right-1 h-3 w-3 rounded-full ring-2 ring-[var(--ng-bg-0)]', STATUS_DOT[d.status])}
          aria-hidden
        />
      </span>

      {/* Caption halo: a ground-coloured backing so a cable passing under it never strikes through the text.
          Long names truncate; hovering the node shows the whole name. */}
      <div className="ng-node-caption flex max-w-full flex-col items-center rounded-md px-1 leading-tight group-hover:z-10 group-hover:max-w-none">
        <p className="max-w-[136px] text-[13px] font-semibold leading-[17px] text-fg/90 group-hover:max-w-none group-hover:overflow-visible">
          <DeviceName name={d.name} />
        </p>
        {d.ip && <span className="max-w-full truncate text-[11px] leading-[14px] text-fg/80">{d.ip}</span>}
        {d.gateway && <span className="max-w-full truncate text-[11px] leading-[14px] text-fg/75">gw {d.gateway}</span>}
      </div>
    </div>
  );
}

export const DeviceNode = memo(DeviceNodeImpl);

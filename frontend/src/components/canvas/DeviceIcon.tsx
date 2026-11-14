import type { NodeKind } from '@/api/types';
import { NetworkDeviceIcon, type NetworkIconKind } from '@/components/icons/NetworkDeviceIcon';
import { useIconStore } from '@/store/iconStore';
import { cn } from '@/lib/cn';

const DEFAULT_ICON: Record<NodeKind, NetworkIconKind> = {
  router: 'router',
  switch: 'switch-l2',
  host: 'desktop',
  ap: 'ap',
  cpe: 'onu',
  olt: 'olt',
  firewall: 'firewall',
  server: 'server',
  cloud: 'cloud',
};

export function DeviceIcon({
  kind,
  iconKind,
  iconId,
  className,
  size,
}: {
  kind: NodeKind;
  iconKind?: NetworkIconKind;
  iconId?: string;
  className?: string;
  /** Rendered px, so the pencil stroke is weighted for it. */
  size?: number;
}) {
  const icon = useIconStore((s) => (iconId ? s.icons.find((item) => item.id === iconId) : undefined));
  if (icon) return <img src={icon.dataUrl} alt="" className={cn('object-contain', className)} />;
  return <NetworkDeviceIcon kind={iconKind ?? DEFAULT_ICON[kind]} className={className} size={size} />;
}

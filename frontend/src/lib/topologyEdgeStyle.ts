import type { LinkStatus, LinkType } from '@/api/types';

export type EdgeMedia =
  | 'cat5e'
  | 'cat6'
  | 'cat6a'
  | 'mmf_om3'
  | 'mmf_om4'
  | 'smf_os2'
  | 'gpon_drop'
  | 'dac'
  | 'aoc'
  | 'coax'
  | 'serial';

export type LinkWiring = 'straight' | 'crossover' | 'rollover' | string;

export interface EdgeVisual {
  stroke: string;
  strokeWidth: number;
  strokeDasharray?: string;
  opacity: number;
  label: string;
  statusFill: string;
  /** Serial cables draw as a lightning zig-zag. */
  zigzag?: boolean;
}

const STATUS_FILL: Record<LinkStatus, string> = {
  up: 'var(--ng-success)',
  down: 'var(--ng-danger)',
  admin_down: 'var(--ng-warning)',
  errored: 'var(--ng-danger)',
  unknown: 'var(--ng-warning)',
};

/** Pure mapping shared by the canvas and its legend/specs. */
export function topologyEdgeVisual({
  media,
  linkType,
  wiring,
  status = 'unknown',
}: {
  media?: EdgeMedia | string | null;
  linkType: LinkType;
  wiring?: LinkWiring | null;
  status?: LinkStatus;
}): EdgeVisual {
  if (!media && linkType !== 'wireless') {
    return {
      stroke: 'var(--ng-fg-muted)',
      strokeWidth: 1,
      strokeDasharray: '2 5',
      opacity: 0.38,
      label: 'Not yet planned',
      statusFill: STATUS_FILL[status],
    };
  }

  let visual: Omit<EdgeVisual, 'statusFill'>;
  if (linkType === 'wireless') {
    visual = { stroke: 'var(--ng-primary)', strokeWidth: 2, strokeDasharray: '2 6', opacity: 0.9, label: 'Wireless' };
  } else if (media === 'mmf_om3' || media === 'mmf_om4' || media === 'smf_os2' || media === 'gpon_drop') {
    visual = { stroke: 'var(--ng-warning)', strokeWidth: 2.6, opacity: 1, label: media === 'gpon_drop' ? 'PON fiber' : 'Fiber' };
  } else if (media === 'dac') {
    visual = { stroke: 'var(--ng-primary)', strokeWidth: 3, strokeDasharray: '10 3', opacity: 1, label: 'DAC' };
  } else if (media === 'aoc') {
    visual = { stroke: 'var(--ng-primary)', strokeWidth: 2.6, strokeDasharray: '10 3 2 3', opacity: 1, label: 'AOC' };
  } else if (media === 'coax') {
    visual = { stroke: 'var(--ng-fg)', strokeWidth: 2.2, strokeDasharray: '1 3', opacity: 0.85, label: 'Coax' };
  } else if (media === 'serial') {
    visual = { stroke: 'var(--ng-danger)', strokeWidth: 1.8, opacity: 0.95, label: 'Serial', zigzag: true };
  } else {
    visual = { stroke: 'var(--ng-fg-muted)', strokeWidth: 2, opacity: 0.9, label: 'Copper' };
  }

  if (wiring === 'crossover') visual.strokeDasharray = '7 4';
  if (wiring === 'rollover') visual.strokeDasharray = '2 3';
  return { ...visual, statusFill: STATUS_FILL[status] };
}

import type { Interface } from '@/api/types';
import { portCompatibility, type CableChoice } from '@/lib/cablePorts';

export interface CableEndSource {
  cableId: string;
  linkId: string;
  end: 0 | 1;
  devId: string;
  port: number;
  fixedDevId: string;
  fixedPort: number;
  ifaceId: string;
  fixedIfaceId: string;
  media: CableChoice;
}

export interface ConnectorTarget {
  devId: string;
  port: number;
  ifaceId: string;
}

export interface ConnectorVerdict {
  status: 'original' | 'compatible' | 'incompatible';
  reason: string;
  color: 'green' | 'red' | 'neutral';
}

export type ConnectorDragState =
  | { phase: 'idle' }
  | { phase: 'armed'; source: CableEndSource; startX: number; startY: number }
  | {
      phase: 'loose';
      source: CableEndSource;
      target: ConnectorTarget | null;
      verdict: ConnectorVerdict | null;
    };

export type ConnectorDropAction =
  | { action: 'cancel' }
  | { action: 'plug'; source: CableEndSource; target: ConnectorTarget };

const IDLE: ConnectorDragState = { phase: 'idle' };

export function beginConnectorDrag(
  source: CableEndSource,
  pointer: { x: number; y: number },
): ConnectorDragState {
  return { phase: 'armed', source, startX: pointer.x, startY: pointer.y };
}

/** Moves arm only after the same four-pixel threshold as device drags. */
export function moveConnectorDrag(
  state: ConnectorDragState,
  pointer: { x: number; y: number },
  target: ConnectorTarget | null,
  verdict: ConnectorVerdict | null,
  threshold = 4,
): ConnectorDragState {
  if (state.phase !== 'armed') return state;
  if (Math.hypot(pointer.x - state.startX, pointer.y - state.startY) < threshold) return state;
  return { phase: 'loose', source: state.source, target, verdict };
}

export function updateConnectorTarget(
  state: ConnectorDragState,
  target: ConnectorTarget | null,
  verdict: ConnectorVerdict | null,
): ConnectorDragState {
  if (state.phase !== 'loose') return state;
  return { ...state, target, verdict };
}

export function finishConnectorDrag(state: ConnectorDragState): ConnectorDropAction {
  if (
    state.phase === 'loose'
    && state.target
    && state.verdict?.status === 'compatible'
  ) {
    return { action: 'plug', source: state.source, target: state.target };
  }
  return { action: 'cancel' };
}

export function cancelConnectorDrag(): ConnectorDragState {
  return IDLE;
}

/** Existing cable media is authoritative: moving an end may not silently
 *  change the cable into a medium that only happens to fit both cages. */
export function connectorTargetVerdict(args: {
  source: CableEndSource;
  fixedPort?: Interface;
  target: Interface;
  occupiedByOtherLink: boolean;
}): ConnectorVerdict {
  const { source, fixedPort, target, occupiedByOtherLink } = args;
  if (target.node_id === source.devId && target.id === source.ifaceId) {
    return { status: 'original', reason: 'Original connector — release here to keep it plugged', color: 'neutral' };
  }
  if (target.id === source.fixedIfaceId) {
    return { status: 'incompatible', reason: 'The other end of this cable is already plugged there', color: 'red' };
  }
  if (occupiedByOtherLink) {
    return { status: 'incompatible', reason: `${target.name} is already used by another link`, color: 'red' };
  }
  if (!fixedPort) {
    return { status: 'incompatible', reason: 'The fixed end of this cable is missing', color: 'red' };
  }
  const compatibility = portCompatibility(fixedPort, target, source.media);
  return compatibility.ok
    ? { status: 'compatible', reason: compatibility.reason, color: 'green' }
    : { status: 'incompatible', reason: compatibility.reason, color: 'red' };
}

export function missingConnectorVerdict(reason = 'Drop on a physical port to plug it back in'): ConnectorVerdict {
  return { status: 'incompatible', reason, color: 'red' };
}

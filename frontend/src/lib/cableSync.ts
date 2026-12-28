import { create } from 'zustand';
import { linksApi, physicalApi, type ApiError } from '@/api/client';
import type { Cable, Interface, LinkModel } from '@/api/types';

export interface RePortState {
  a_iface: string;
  b_iface: string;
  bandwidth: number;
  mtu: number;
}

/** A re-port moves a Link's ends in place (`PATCH /links/{id}`): the Link id and its Cable survive,
 * so one plan serves both directions (undo = the same PATCH with the old ifaces). */
export interface RePortPlan {
  projectId: string;
  before: RePortState;
  after: RePortState;
  linkId: string;
  cable: Cable | null;
  /** New run length for the Cable (the rack view estimates it from the 3D route); the media never changes. */
  cableAfter: { length_m: number; label?: string } | null;
}

export function planRePort(
  link: LinkModel,
  movedEnd: 'a' | 'b',
  fixedPort: Interface,
  targetPort: Interface,
  cable: Cable | null,
  estimatedLengthM: number,
  lengthIsEstimate = false,
  /** The port the cable leaves: tells a bandwidth or MTU the user set from one that only followed the ports. */
  oldPort?: Interface,
): RePortPlan {
  const was = oldPort && Math.min(fixedPort.speed, oldPort.speed), speed = Math.min(fixedPort.speed, targetPort.speed);
  return {
    projectId: link.project_id,
    before: { a_iface: link.a_iface, b_iface: link.b_iface, bandwidth: link.bandwidth, mtu: link.mtu },
    after: {
      a_iface: movedEnd === 'a' ? targetPort.id : fixedPort.id,
      b_iface: movedEnd === 'b' ? targetPort.id : fixedPort.id,
      bandwidth: was !== undefined && link.bandwidth !== was ? Math.min(link.bandwidth, speed) : speed,
      mtu: oldPort && link.mtu !== Math.min(fixedPort.mtu, oldPort.mtu) ? link.mtu : Math.min(fixedPort.mtu, targetPort.mtu),
    },
    linkId: link.id,
    cable,
    cableAfter: cable && estimatedLengthM !== cable.length_m
      ? { length_m: estimatedLengthM, ...(lengthIsEstimate ? { label: 'estimate' } : {}) }
      : null,
  };
}

export interface AppliedRePort {
  link: LinkModel;
  cable: Cable | null;
  undoPlan: RePortPlan;
}

/** Human copy per backend refusal code (PATCH /links/{id}); the backend's own reason follows it. */
const REPORT_REFUSALS: Record<string, string> = {
  port_not_found: 'That port no longer exists. Refresh the topology and try again.',
  same_port: 'A link needs two different ports.',
  media_port_mismatch: 'The existing cable does not fit that port.',
  cage_mismatch: "The cable's transceiver head does not fit that port's cage.",
  port_occupied: 'That port is already cabled to another link.',
  rollover_requires_console: 'A rollover cable can only join a console port to a host or terminal.',
};

export function rePortErrorMessage(error: unknown): string {
  const { code, message } = (error ?? {}) as Partial<ApiError>;
  const copy = typeof code === 'string' ? REPORT_REFUSALS[code] : undefined;
  if (copy) return message ? `${copy} (${message})` : copy;
  return message ? `Re-port failed: ${message}` : 'Re-port failed. The original Link and Cable were kept.';
}

export async function applyRePort(plan: RePortPlan, direction: 'after' | 'before'): Promise<AppliedRePort> {
  const link = await linksApi.update(plan.linkId, direction === 'after' ? plan.after : plan.before);
  let cable = plan.cable;
  if (cable && plan.cableAfter) {
    // The move is atomic and already kept; a failed length update just leaves the old length.
    const patch = direction === 'after' ? plan.cableAfter : { length_m: cable.length_m, label: cable.label };
    const original = cable;
    cable = await physicalApi.updateCable(cable.id, patch).catch(() => original);
  }
  return { link, cable, undoPlan: plan };
}

interface RePortUndoState {
  last: RePortPlan | null;
  remember: (plan: RePortPlan) => void;
  clear: () => void;
}

export const useRePortUndo = create<RePortUndoState>((set) => ({
  last: null,
  remember: (last) => set({ last }),
  clear: () => set({ last: null }),
}));

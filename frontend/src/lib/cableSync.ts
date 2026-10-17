import { create } from 'zustand';
import { linksApi, physicalApi } from '@/api/client';
import type { Cable, CableMedia, Interface, LinkModel, LinkType } from '@/api/types';

export interface RePortState {
  a_iface: string;
  b_iface: string;
  type: LinkType;
  bandwidth: number;
  mtu: number;
}

export interface RePortPlan {
  projectId: string;
  before: RePortState;
  after: RePortState;
  linkId: string;
  cable: Cable | null;
  cableAfter: { media: CableMedia; length_m: number; label?: string } | null;
}

export function planRePort(
  link: LinkModel,
  movedEnd: 'a' | 'b',
  fixedPort: Interface,
  targetPort: Interface,
  type: LinkType,
  cable: Cable | null,
  media: CableMedia | null,
  estimatedLengthM: number,
  lengthIsEstimate = false,
): RePortPlan {
  const before: RePortState = {
    a_iface: link.a_iface,
    b_iface: link.b_iface,
    type: link.type,
    bandwidth: link.bandwidth,
    mtu: link.mtu,
  };
  const after: RePortState = {
    a_iface: movedEnd === 'a' ? targetPort.id : fixedPort.id,
    b_iface: movedEnd === 'b' ? targetPort.id : fixedPort.id,
    type,
    bandwidth: Math.min(fixedPort.speed, targetPort.speed),
    mtu: Math.min(fixedPort.mtu, targetPort.mtu),
  };
  return {
    projectId: link.project_id,
    before,
    after,
    linkId: link.id,
    cable,
    cableAfter: cable && media
      ? { media, length_m: estimatedLengthM, ...(lengthIsEstimate ? { label: 'estimate' } : {}) }
      : null,
  };
}

export async function applyRePort(plan: RePortPlan, direction: 'after' | 'before') {
  const linkPatch = direction === 'after' ? plan.after : plan.before;
  const cablePatch = direction === 'after'
    ? plan.cableAfter
    : plan.cable && { media: plan.cable.media, length_m: plan.cable.length_m, label: plan.cable.label };
  const link = await linksApi.update(plan.linkId, linkPatch);
  try {
    if (plan.cable && cablePatch) await physicalApi.updateCable(plan.cable.id, cablePatch);
    return link;
  } catch (error) {
    const rollback = direction === 'after' ? plan.before : plan.after;
    await linksApi.update(plan.linkId, rollback).catch(() => undefined);
    throw error;
  }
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

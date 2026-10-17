import { create } from 'zustand';
import { linksApi, physicalApi } from '@/api/client';
import type { Cable, CableMedia, Interface, LinkModel, LinkType } from '@/api/types';

export interface RePortState {
  a_iface: string;
  b_iface: string;
  type: LinkType;
  bandwidth: number;
  mtu: number;
  delay: number;
  loss: number;
  status: LinkModel['status'];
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
    delay: link.delay,
    loss: link.loss,
    status: link.status,
  };
  const after: RePortState = {
    a_iface: movedEnd === 'a' ? targetPort.id : fixedPort.id,
    b_iface: movedEnd === 'b' ? targetPort.id : fixedPort.id,
    type,
    bandwidth: Math.min(fixedPort.speed, targetPort.speed),
    mtu: Math.min(fixedPort.mtu, targetPort.mtu),
    delay: link.delay,
    loss: link.loss,
    status: link.status,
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

export interface AppliedRePort {
  link: LinkModel;
  cable: Cable | null;
  replacedLinkId: string;
  undoPlan: RePortPlan;
}

async function recreateCable(projectId: string, linkId: string, cable: Cable, patch: RePortPlan['cableAfter']) {
  return physicalApi.createCable({
    project_id: projectId,
    link_id: linkId,
    media: patch?.media ?? cable.media,
    length_m: patch?.length_m ?? cable.length_m,
    label: patch?.label ?? cable.label,
    transceivers: cable.transceivers,
    cable_profile: cable.cable_profile,
    stock_length_m: cable.stock_length_m,
  });
}

async function recreateLink(projectId: string, state: RePortState) {
  return linksApi.create({ project_id: projectId, ...state });
}

export async function applyRePort(plan: RePortPlan, direction: 'after' | 'before'): Promise<AppliedRePort> {
  const next = direction === 'after' ? plan.after : plan.before;
  const cablePatch = direction === 'after'
    ? plan.cableAfter
    : plan.cable && { media: plan.cable.media, length_m: plan.cable.length_m, label: plan.cable.label };
  await linksApi.remove(plan.linkId);
  let link: LinkModel | null = null;
  try {
    link = await recreateLink(plan.projectId, next);
    const cable = plan.cable && cablePatch ? await recreateCable(plan.projectId, link.id, plan.cable, cablePatch) : null;
    return {
      link,
      cable,
      replacedLinkId: plan.linkId,
      undoPlan: { ...plan, linkId: link.id },
    };
  } catch (error) {
    if (link) await linksApi.remove(link.id).catch(() => undefined);
    const rollbackState = direction === 'after' ? plan.before : plan.after;
    const rollbackCable = direction === 'after' ? null : plan.cableAfter;
    const rollback = await recreateLink(plan.projectId, rollbackState).catch(() => null);
    if (rollback && plan.cable) await recreateCable(plan.projectId, rollback.id, plan.cable, rollbackCable).catch(() => undefined);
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

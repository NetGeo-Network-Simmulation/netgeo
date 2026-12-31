import type { NodeModel } from '@/api/types';

/** Ports a console made: loopbacks, SVIs and 802.1Q sub-interfaces (`parent` = the port that carries one). */
interface VirtualPort { name: string; ip?: string[]; parent?: string }

export const virtualPorts = (node: NodeModel): VirtualPort[] => {
  const v = (node.intent as { virtual_ifaces?: unknown } | null | undefined)?.virtual_ifaces;
  return Array.isArray(v) ? (v as VirtualPort[]) : [];
};

/** Every address of a device: its ports first, then what the console made. */
export const nodeIps = (node: NodeModel): string[] => [...node.interfaces.flatMap((i) => i.ip), ...virtualPorts(node).flatMap((v) => v.ip ?? [])];

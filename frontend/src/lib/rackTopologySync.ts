import type { LinkModel, NodeModel } from '@/api/types';
import { hierarchyLayout } from '@/components/canvas/hierarchyLayout';

/** Rack-first installs share the topology's existing hierarchy layout instead
 * of inventing a second placement rule. The returned snapshots are ready for
 * the store and the node position PATCHes. */
export function layoutRackInstalledNode(
  nodes: Iterable<NodeModel>,
  links: Iterable<LinkModel>,
  installed: NodeModel,
): NodeModel[] {
  const byId = new Map(Array.from(nodes, (node) => [node.id, node]));
  byId.set(installed.id, installed);
  const list = Array.from(byId.values());
  const positions = hierarchyLayout(list, Array.from(links));
  return list.map((node) => ({ ...node, ...positions.get(node.id)! }));
}


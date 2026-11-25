interface DraggedNode {
  id: string;
  position: { x: number; y: number };
}

export function commitDraggedNodePositions({
  nodes,
  annotations,
  moveNode,
  updateAnnotation,
  persist,
  onError,
}: {
  nodes: readonly DraggedNode[];
  annotations: ReadonlyMap<string, unknown>;
  moveNode: (id: string, x: number, y: number) => void;
  updateAnnotation: (id: string, patch: { x: number; y: number }) => void;
  persist: (id: string, x: number, y: number) => Promise<unknown>;
  onError: () => void;
}) {
  const seen = new Set<string>();
  const network: DraggedNode[] = [];
  for (const node of nodes) {
    if (seen.has(node.id)) continue;
    seen.add(node.id);
    if (annotations.has(node.id)) {
      updateAnnotation(node.id, node.position);
    } else {
      moveNode(node.id, node.position.x, node.position.y);
      network.push(node);
    }
  }
  if (network.length === 0) return;
  void Promise.allSettled(
    network.map((node) => persist(node.id, node.position.x, node.position.y)),
  ).then((results) => {
    if (results.some((result) => result.status === 'rejected')) onError();
  });
}

/** Device to select when React Flow reports a single selected device the store does not know (keyboard Enter/Space, T-22). */
export function keyboardSelectedNode(flowIds: string[], selectedNodeId: string | null): string | null {
  return flowIds.length === 1 && flowIds[0] !== selectedNodeId ? (flowIds[0] ?? null) : null;
}

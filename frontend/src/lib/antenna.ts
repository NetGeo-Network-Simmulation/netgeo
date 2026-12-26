import type { NodeModel } from '@/api/types';

/** Height of a node's antenna above the ground: where it is mounted, else what its radio says. The tower in 3D and the map both use it. */
export const antennaHeightM = (n: Pick<NodeModel, 'mount' | 'radio'>): number | undefined => n.mount?.height_agl_m ?? n.radio?.height_agl_m;

import { useEffect } from 'react';
import type { Topology } from '@/api/types';

/** Load the fetched topology into the store. Keyed on nodes/links, not the whole
 *  object: cache writes that only touch cables (attachPhysicalCable) must not
 *  reload the store from a stale link list (a 2nd/3rd link vanished). */
export function useTopologySnapshot(topology: Topology | undefined, load: (t: Topology) => void): void {
  const nodes = topology?.nodes;
  const links = topology?.links;
  const annotations = topology?.annotations;
  useEffect(() => {
    if (topology) load(topology);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nodes, links, annotations, load]);
}

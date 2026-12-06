/** Live state and actions of a node's virtual machine (polled while mounted). */
import { useCallback, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { vmApi, type ApiError, type VmStatus } from '@/api/client';

export function useVm(nodeId: string, enabled = true) {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: ['vm', nodeId],
    queryFn: () => vmApi.status(nodeId),
    enabled,
    refetchInterval: 3000,
    retry: false,
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const act = useCallback(async (action: 'start' | 'stop' | 'reload') => {
    setBusy(true);
    setError(null);
    try {
      queryClient.setQueryData<VmStatus>(['vm', nodeId], await vmApi.action(nodeId, action));
    } catch (e) {
      setError((e as ApiError).message || 'The virtual machine did not respond.');
    } finally {
      setBusy(false);
      void queryClient.invalidateQueries({ queryKey: ['vm', nodeId] });
      void queryClient.invalidateQueries({ queryKey: ['vm-host'] });
    }
  }, [nodeId, queryClient]);

  return { status: query.data, act, busy, error, setError };
}

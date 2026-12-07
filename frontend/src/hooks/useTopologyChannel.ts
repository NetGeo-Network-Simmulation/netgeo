/**
 * Binds the /ws/topology channel to the topology store for the open project.
 * Mounts one channel for the app lifetime; feeds realtime events into the
 * store's reducer and exposes the connection state for status UI.
 */
import { useEffect, useState } from 'react';
import { topologyChannel } from '@/api/ws';
import { simApi } from '@/api/client';
import type { ConnState } from '@/api/ws';
import { useTopologyStore } from '@/store/topologyStore';
import { useUiStore } from '@/store/uiStore';
import { NOTIFY_ERROR_EVENT } from '@/components/ui/Toast';

export function useTopologyChannel(enabled: boolean, projectId?: string | null): ConnState {
  const applyEvent = useTopologyStore((s) => s.applyEvent);
  const applySimTick = useUiStore((s) => s.applySimTick);
  const [state, setState] = useState<ConnState>('connecting');

  useEffect(() => {
    if (!enabled || !projectId) return;
    const channel = topologyChannel(projectId);
    // sim.tick carries live engine telemetry/state → UI store; everything else
    // is graph topology → topology store. Routing both keeps the transport bar
    // authoritative without the topology reducer needing to know about the sim.
    const offMsg = channel.onMessage((ev) => {
      if (ev.type === 'sim.tick') {
        applySimTick(ev.t, ev.metrics, ev.state);
        // A run that stops on its own (e.g. a bad address stored mid-run, T-27) says why.
        if (ev.state === 'error') window.dispatchEvent(new CustomEvent(NOTIFY_ERROR_EVENT, { detail: ev.message || 'The simulation stopped with an error.' }));
        return;
      }
      applyEvent(ev);
    });
    let wasOpen = false;
    const offState = channel.onState((s) => {
      setState(s);
      // A dropped or frozen engine is said out loud, once per outage; the status dot alone was easy to miss (RC24 T-34).
      if (s === 'open') wasOpen = true;
      else if (s === 'reconnecting' && wasOpen) {
        wasOpen = false;
        window.dispatchEvent(new CustomEvent(NOTIFY_ERROR_EVENT, { detail: 'Lost the connection to the NetGeo engine. Reconnecting; changes you make now may not be saved.' }));
      }
    });
    channel.connect();
    // Ticks only arrive while a run is live: read where this project's run stands now (RC24 T-02).
    void simApi.status(projectId).then((st: { state?: string; sim_time?: number; metrics?: Record<string, number> }) => {
      if (useUiStore.getState().projectId !== projectId) return;
      if (st.state === 'running' || st.state === 'paused') applySimTick(st.sim_time ?? 0, st.metrics, st.state);
    }).catch(() => undefined);
    return () => {
      offMsg();
      offState();
      channel.close();
    };
  }, [enabled, projectId, applyEvent, applySimTick]);

  return state;
}

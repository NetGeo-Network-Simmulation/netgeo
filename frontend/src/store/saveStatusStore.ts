/**
 * RC24 T-08: whether the last write reached disk. Set by the API client from every write response
 * (`X-NetGeo-Save-Error`) and from writes the engine never answered; read by SaveErrorBanner.
 */
import { create } from 'zustand';

interface SaveStatus {
  error: string | null;
  setError: (error: string | null) => void;
  /** Times the engine confirmed that everything written so far is on disk. */
  confirmed: number;
}

export const useSaveStatus = create<SaveStatus>((set) => ({
  error: null,
  confirmed: 0,
  setError: (error) => set((s) => (s.error === error ? s : { error })),
}));

export const ENGINE_UNREACHABLE = 'The NetGeo engine did not answer, so the last change was not applied or saved.';

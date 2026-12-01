/**
 * Canvas undo/redo (F-07). Every user edit of the topology canvas pushes one entry holding the two async steps
 * that take the backend and the local store from "after" to "before" and back. Steps run one at a time; a step
 * that fails drops its entry (the server state is then whatever it is) and the error reaches the toast.
 * History is per project and in memory only: switching project or reloading starts empty.
 */
import { create } from 'zustand';
import { NOTIFY_ERROR_EVENT } from '@/components/ui/Toast';
import { useUiStore } from '@/store/uiStore';

export interface HistoryEntry {
  label: string;
  undo: () => Promise<void> | void;
  redo: () => Promise<void> | void;
  /** Entries with the same key pushed within MERGE_MS merge into one (a resize or typing burst is one step). */
  key?: string;
}

interface Stamped extends HistoryEntry { at: number }

const LIMIT = 100;
const MERGE_MS = 1000;

interface HistoryState {
  projectId: string | null;
  past: Stamped[];
  future: Stamped[];
  busy: boolean;
  push: (projectId: string, entry: HistoryEntry) => void;
  undo: () => Promise<void>;
  redo: () => Promise<void>;
  reset: (projectId: string | null) => void;
}

export const useHistoryStore = create<HistoryState>((set, get) => {
  const step = async (from: 'past' | 'future') => {
    const s = get();
    const entry = s[from][s[from].length - 1];
    if (!entry || s.busy) return;
    set({ busy: true });
    try {
      await (from === 'past' ? entry.undo() : entry.redo());
      set((cur) => ({
        [from]: cur[from].slice(0, -1),
        [from === 'past' ? 'future' : 'past']: [...cur[from === 'past' ? 'future' : 'past'], { ...entry, at: 0 }],
      }) as Partial<HistoryState>);
    } catch (err) {
      set((cur) => ({ [from]: cur[from].slice(0, -1) }) as Partial<HistoryState>);
      const why = (err as { message?: string } | null)?.message ?? 'unknown error'; // ApiError is a plain object
      window.dispatchEvent(new CustomEvent(NOTIFY_ERROR_EVENT, { detail: `Could not ${from === 'past' ? 'undo' : 'redo'} "${entry.label}": ${why}` }));
    } finally {
      set({ busy: false });
    }
  };
  return {
    projectId: null,
    past: [],
    future: [],
    busy: false,
    push: (projectId, entry) =>
      set((s) => {
        const past = s.projectId === projectId ? s.past : [];
        const last = past[past.length - 1];
        const now = Date.now();
        if (entry.key && last?.key === entry.key && now - last.at < MERGE_MS) {
          // keep the oldest "before" (last.undo) and take the newest "after" (entry.redo)
          return { projectId, future: [], past: [...past.slice(0, -1), { ...last, redo: entry.redo, at: now }] };
        }
        return { projectId, future: [], past: [...past, { ...entry, at: now }].slice(-LIMIT) };
      }),
    undo: () => step('past'),
    redo: () => step('future'),
    reset: (projectId) => {
      if (get().projectId !== projectId) set({ projectId, past: [], future: [] });
    },
  };
});

// Another project's steps never apply here.
useUiStore.subscribe((s) => useHistoryStore.getState().reset(s.projectId));

/** Record a canvas edit for the open project (no-op without one). */
export function recordEdit(projectId: string | null | undefined, entry: HistoryEntry): void {
  if (projectId) useHistoryStore.getState().push(projectId, entry);
}

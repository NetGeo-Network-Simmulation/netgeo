import { QueryClient } from '@tanstack/react-query';

/** The app's one server-state cache, importable by non-React code (undo/redo steps refresh it). */
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      staleTime: 30_000,
      retry: 1,
    },
  },
});

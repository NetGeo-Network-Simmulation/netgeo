/**
 * NetGeo entry point.
 * Mounts <App/> with a single QueryClient (server-state cache) and the global
 * design-system stylesheet. React Query handles fetch dedupe/caching so the
 * shell stays light; realtime updates flow through the WS channels, not polling.
 */
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClientProvider } from '@tanstack/react-query';
import { queryClient } from '@/lib/queryClient';
import App from './App';
import ConsoleWindow from './ConsoleWindow';
import { consoleNodeIdFromPath } from '@/lib/consolePopout';
import { ToastProvider } from '@/components/ui/Toast';
import { ErrorBoundary } from '@/components/ui/ErrorBoundary';
import './theme/globals.css';


const popoutNodeId = consoleNodeIdFromPath(window.location.pathname);
const rootEl = document.getElementById('root');
if (!rootEl) throw new Error('Root element #root not found');

createRoot(rootEl).render(
  <StrictMode>
    <ErrorBoundary>
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        {popoutNodeId ? <ConsoleWindow nodeId={popoutNodeId} /> : <App />}
      </ToastProvider>
    </QueryClientProvider>
    </ErrorBoundary>
  </StrictMode>,
);

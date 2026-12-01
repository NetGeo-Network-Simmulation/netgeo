/**
 * BottomDrawer — the one shared bottom drawer (design 12-UI §2.1, design §14).
 * Replaces the old N floating Console/Diagnostics/Ledger/Config windows with a
 * single collapsible tray: tabs Console · Diagnostics · Event Ledger · Config,
 * each body the existing panel rendered 1:1. Node-scoped tabs (Console, Config)
 * follow the current topology selection.
 *
 * Full-width over the workspace, anchored above the StatusBar. Resizable by the
 * top drag handle; height persists for the session (uiStore). AppShell mounts it
 * only in topology/map — other workspaces own their bottom edge.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Activity, FileCode2, ListVideo, TerminalSquare, X, type LucideIcon } from 'lucide-react';
import { drawerMax, useUiStore, type DrawerTab } from '@/store/uiStore';
import { ConsolePanel } from '@/components/ConsolePanel';
import { DiagnosticsPanel } from '@/components/DiagnosticsPanel';
import { EventLedgerPanel } from '@/components/EventLedgerPanel';
import { ConfigViewer } from '@/components/ConfigViewer';
import { cn } from '@/lib/cn';
import { CollapseToggle, DockToggle, FloatingWindow, useDock } from '@/components/ui/FloatingWindow';
import { effectiveDockMode } from '@/lib/dockLayout';
import { zc } from '@/theme/z';

const TABS: { id: DrawerTab; label: string; icon: LucideIcon }[] = [
  { id: 'console', label: 'Console', icon: TerminalSquare },
  { id: 'diagnostics', label: 'Diagnostics', icon: Activity },
  { id: 'ledger', label: 'Event Ledger', icon: ListVideo },
  { id: 'config', label: 'Config', icon: FileCode2 },
];

export function BottomDrawer() {
  const open = useUiStore((s) => s.drawerOpen);
  const tab = useUiStore((s) => s.drawerTab);
  const height = Math.min(useUiStore((s) => s.drawerHeight), drawerMax());
  const setDrawerOpen = useUiStore((s) => s.setDrawerOpen);
  const setDrawerTab = useUiStore((s) => s.setDrawerTab);
  const setDrawerHeight = useUiStore((s) => s.setDrawerHeight);
  const dragRef = useRef<number | null>(null);
  const [diagnosticsMounted, setDiagnosticsMounted] = useState(tab === 'diagnostics');
  const [viewportWidth, setViewportWidth] = useState(() => window.innerWidth);
  useEffect(() => {
    const onResize = () => setViewportWidth(window.innerWidth);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);
  useEffect(() => {
    if (tab === 'diagnostics') setDiagnosticsMounted(true);
  }, [tab]);
  const dock = useDock('console-drawer', {
    mode: 'docked',
    // Floats to the right of the bottom toolbar (RC7 M08), not over it.
    rect: { x: window.innerWidth >= 900 ? 440 : 140, y: Math.max(0, window.innerHeight - 420), w: Math.min(820, window.innerWidth - (window.innerWidth >= 900 ? 460 : 160)), h: 360 },
  });

  // Drag the top edge to resize — pointer capture keeps it smooth over the canvas.
  const onHandleDown = useCallback(
    (e: React.PointerEvent) => {
      (e.target as HTMLElement).setPointerCapture(e.pointerId);
      dragRef.current = e.clientY;
    },
    [],
  );
  const onHandleMove = useCallback(
    (e: React.PointerEvent) => {
      if (dragRef.current === null) return;
      const dy = dragRef.current - e.clientY;
      dragRef.current = e.clientY;
      setDrawerHeight(useUiStore.getState().drawerHeight + dy);
    },
    [setDrawerHeight],
  );
  const onHandleUp = useCallback(() => {
    dragRef.current = null;
  }, []);

  const floating = dock.mode === 'floating' && effectiveDockMode(dock.mode, viewportWidth) === 'floating';
  // A docked drawer shrinks the workspace layer (AppShell reads this var) so no canvas control or node sits under it (RC7 M05).
  // At narrow widths a saved floating drawer is presented docked: this caps its height/width without discarding the preference.
  const inset = open && !floating ? height : 0;
  useEffect(() => {
    document.documentElement.style.setProperty('--ng-dock-bottom', `${inset}px`);
    return () => { document.documentElement.style.removeProperty('--ng-dock-bottom'); };
  }, [inset]);

  const content = (
    <>
      {/* tab strip */}
      <div data-dock-drag className="flex shrink-0 items-center gap-1 border-b border-fg/10 px-2 py-1.5">
        {TABS.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            onClick={() => setDrawerTab(id)}
            aria-pressed={tab === id}
            className={cn(
              'flex min-h-6 min-w-6 items-center gap-1.5 rounded-md px-2.5 py-1 text-xs transition-colors',
              tab === id ? 'bg-fg/10 text-fg' : 'text-fg/55 hover:bg-fg/8 hover:text-fg/85',
            )}
          >
            <Icon className="h-3.5 w-3.5" />
            <span className="hidden whitespace-nowrap sm:inline">{label}</span>
          </button>
        ))}
        <div className="flex-1" />
        {floating && <CollapseToggle collapsed={dock.collapsed} onChange={dock.setCollapsed} />}
        <DockToggle mode={dock.mode} onChange={dock.setMode} edge="bottom" />
        <button
          onClick={() => setDrawerOpen(false)}
          aria-label="Close drawer"
          className="grid h-6 w-6 place-items-center rounded text-fg/50 hover:bg-fg/10 hover:text-fg"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* body — one panel per tab, rendered 1:1 */}
      <div className="min-h-0 flex-1 overflow-hidden">
        <div
          data-dock-panel-body="console"
          aria-hidden={tab !== 'console'}
          className={cn('h-full', tab !== 'console' && 'hidden')}
        >
          <ConsolePanel />
        </div>
        {diagnosticsMounted && (
          <div
            data-dock-panel-body="diagnostics"
            aria-hidden={tab !== 'diagnostics'}
            className={cn('h-full', tab !== 'diagnostics' && 'hidden')}
          >
            <DiagnosticsPanel />
          </div>
        )}
        {tab === 'ledger' && <EventLedgerPanel />}
        {tab === 'config' && <ConfigViewer />}
      </div>
    </>
  );

  if (floating) {
    return (
      <div className={cn(!open && 'hidden')} aria-hidden={!open}>
        <FloatingWindow label="Console drawer" rect={dock.rect} onRect={dock.setRect} collapsed={dock.collapsed} onClose={() => setDrawerOpen(false)} panel="console-drawer">
          {content}
        </FloatingWindow>
      </div>
    );
  }

  return (
    <section
      aria-label="Diagnostics drawer"
      data-occupant
      data-docked="bottom"
      aria-hidden={!open}
      className={cn(
        'glass-strong pointer-events-auto absolute inset-x-0 bottom-0 flex flex-col border-t border-fg/15 shadow-glass-lg',
        !open && 'hidden',
        zc.drawer,
      )}
      style={{ height }}
    >
      {/* resize handle */}
      <div
        onPointerDown={onHandleDown}
        onPointerMove={onHandleMove}
        onPointerUp={onHandleUp}
        onPointerCancel={onHandleUp}
        className="group absolute inset-x-0 -top-1 h-2 cursor-ns-resize"
        role="separator"
        aria-orientation="horizontal"
        aria-label="Resize drawer"
      >
        <span className="mx-auto mt-0.5 block h-0.5 w-10 rounded-full bg-fg/20 group-hover:bg-fg/40" />
      </div>
      {content}
    </section>
  );
}

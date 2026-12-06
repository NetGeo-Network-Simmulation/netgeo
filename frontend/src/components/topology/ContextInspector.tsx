/**
 * ContextInspector — right slide-in that hosts the existing PropertiesPanel
 * (design §5.3). It is NOT a permanent panel: it appears only when an object is
 * selected, can be pinned open, and closes on Esc (handled globally in
 * useShortcuts) or its close button. ~360px, resizing is deferred to a later
 * phase. The panel body is the untouched PropertiesPanel component.
 */
import { useEffect, useState } from 'react';
import { Pin, PinOff, Trash2, X } from 'lucide-react';
import { clampRect, NARROW_PANEL_PX, type Rect } from '@/lib/dockLayout';
import { PropertiesPanel } from '@/components/PropertiesPanel';
import { AnnotationInspector } from './AnnotationInspector';
import { useTopologyStore } from '@/store/topologyStore';
import { useTopoUiStore } from '@/store/topoUiStore';
import { cn } from '@/lib/cn';
import { CollapseToggle, clearOfOverlays, DockToggle, FloatingWindow, overlayElementsFor, useDock } from '@/components/ui/FloatingWindow';
import { zc } from '@/theme/z';

/** Below this width a docked inspector would swallow the topology (RC5 R04): it floats, narrow, instead. */
export const NARROW_PX = NARROW_PANEL_PX;
// A docked bottom Console owns the lower band (--ng-dock-bottom): a floating inspector stops above it so it never hides the ledger columns (RC7 M08).
const dockPx = () => parseInt(document.documentElement.style.getPropertyValue('--ng-dock-bottom'), 10) || 0;
const narrowRect = (): Rect => clearOfOverlays(clampRect({ x: window.innerWidth - 292, y: 72, w: 280, h: Math.max(200, Math.min(420, window.innerHeight - 160 - dockPx())) }, window.innerWidth, window.innerHeight));

export function ContextInspector() {
  const [narrow, setNarrow] = useState(() => window.innerWidth < NARROW_PX);
  const [nRect, setNRect] = useState<Rect>(narrowRect);
  useEffect(() => {
    const f = () => setNarrow(window.innerWidth < NARROW_PX);
    window.addEventListener('resize', f);
    return () => window.removeEventListener('resize', f);
  }, []);
  const selectedNodeId = useTopologyStore((s) => s.selectedNodeId);
  const selectedLinkId = useTopologyStore((s) => s.selectedLinkId);
  const multi = useTopologyStore((s) => (s.selectedNodeIds.length > 1 ? s.selectedNodeIds : null));
  const selectedAnnotation = useTopologyStore((s) =>
    s.selectedAnnotationId ? s.annotations.get(s.selectedAnnotationId) : undefined,
  );
  const select = useTopologyStore((s) => s.select);
  const pinned = useTopoUiStore((s) => s.inspectorPinned);
  const togglePin = useTopoUiStore((s) => s.togglePin);
  const deleteSelected = useTopoUiStore((s) => s.deleteSelected);

  const dock = useDock('inspector', {
    mode: 'docked',
    rect: { x: Math.max(0, window.innerWidth - 400), y: 96, w: 360, h: Math.max(200, Math.min(520, window.innerHeight - 140 - dockPx())) },
  });

  const hasSelection = Boolean(selectedNodeId || selectedLinkId || selectedAnnotation || multi);
  const visible = hasSelection || pinned;
  const floatNarrow = narrow && dock.mode === 'docked';
  useEffect(() => {
    if (!visible || !floatNarrow) return;
    let raf = 0;
    let ro: ResizeObserver | null = null;
    const refit = () => {
      raf = 0;
      const obstacles = overlayElementsFor('inspector');
      if (ro) {
        ro.disconnect();
        for (const el of obstacles) ro.observe(el);
      }
      setNRect((current) => {
        const wanted = { ...current, h: Math.max(200, Math.min(420, window.innerHeight - 160 - dockPx())) };
        const next = clearOfOverlays(wanted, obstacles);
        return next.x === current.x && next.y === current.y && next.w === current.w && next.h === current.h ? current : next;
      });
    };
    const schedule = () => { if (!raf) raf = requestAnimationFrame(refit); };
    ro = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(schedule);
    const mo = new MutationObserver((recs) => { if (recs.some((r) => !(r.target as Element).closest?.('.react-flow__renderer'))) schedule(); }); // graph-internal changes move no obstacle
    mo.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['class', 'data-collapsed', 'data-docked'] });
    window.addEventListener('resize', schedule);
    const timer = window.setTimeout(schedule, 250);
    schedule();
    return () => {
      mo.disconnect();
      ro?.disconnect();
      window.removeEventListener('resize', schedule);
      window.clearTimeout(timer);
      if (raf) cancelAnimationFrame(raf);
    };
  }, [floatNarrow, visible]);
  if (!visible) return null;

  const isFloating = dock.mode === 'floating' || floatNarrow;
  const close = () => {
    select({ nodeId: null, linkId: null });
    if (pinned) togglePin();
  };

  const body = (
    <>
      <div data-dock-drag className="flex shrink-0 items-center justify-between border-b border-fg/10 px-3 py-2">
        <span className="text-xs font-medium text-fg/50">Inspector</span>
        <div className="flex items-center gap-1">
          {hasSelection && (
            <button
              onClick={() => deleteSelected?.()}
              aria-label={multi ? `Delete ${multi.length} devices` : selectedNodeId ? 'Delete device' : selectedAnnotation ? 'Delete annotation' : 'Delete link'}
              title={multi ? `Delete ${multi.length} devices` : selectedNodeId ? 'Delete device' : selectedAnnotation ? 'Delete annotation' : 'Delete link'}
              className="grid h-6 w-6 place-items-center rounded text-fg/50 transition-colors hover:bg-danger/10 hover:text-danger"
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          )}
          {isFloating && <CollapseToggle collapsed={dock.collapsed} onChange={dock.setCollapsed} />}
          <DockToggle mode={isFloating ? 'floating' : 'docked'} onChange={dock.setMode} edge="right" />
          <button
            onClick={togglePin}
            aria-label={pinned ? 'Unpin inspector' : 'Pin inspector'}
            aria-pressed={pinned}
            title={pinned ? 'Unpin (auto-hide when nothing selected)' : 'Pin open'}
            className={cn(
              'grid h-6 w-6 place-items-center rounded transition-colors',
              pinned ? 'text-fg hover:bg-fg/10' : 'text-fg/50 hover:bg-fg/10 hover:text-fg/80',
            )}
          >
            {pinned ? <Pin className="h-3.5 w-3.5" /> : <PinOff className="h-3.5 w-3.5" />}
          </button>
          <button
            onClick={close}
            aria-label="Close inspector"
            title="Close (Esc)"
            className="grid h-6 w-6 place-items-center rounded text-fg/50 transition-colors hover:bg-fg/10 hover:text-fg/80"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-hidden">
        {multi ? <MultiSelection ids={multi} onDelete={() => deleteSelected?.()} /> : selectedAnnotation ? <AnnotationInspector annotation={selectedAnnotation} /> : <PropertiesPanel />}
      </div>
    </>
  );
  if (isFloating) {
    return (
      <FloatingWindow label="Selection inspector" rect={floatNarrow ? nRect : dock.rect} onRect={floatNarrow ? setNRect : dock.setRect} collapsed={dock.collapsed} onClose={close} panel="inspector">
        {body}
      </FloatingWindow>
    );
  }
  return (
    <aside
      aria-label="Selection inspector"
      data-occupant
      data-docked="right"
      className={cn(
        // B2-glitch-2 fix: removed animate-fade-in — its opacity:0→1 + translateY
        // left the panel semi-transparent over the map workspace during the
        // topology-mount frame (the animation starts before React commits the
        // old workspace unmount). The panel surface (.panel) is already opaque;
        // no transition is needed to avoid layout pop because the panel
        // is absolutely positioned outside normal flow.
        'panel absolute right-0 top-0 flex h-full w-[360px] max-w-[85vw] flex-col border-l border-fg/10 shadow-glass-lg',
        zc.workspace,
      )}
    >
      {body}
    </aside>
  );
}

/** T-11: several devices selected (box, Shift/Ctrl+click, Ctrl+A): say how many and what can be done with them. */
function MultiSelection({ ids, onDelete }: { ids: string[]; onDelete: () => void }) {
  const nodes = useTopologyStore((s) => s.nodes);
  const names = ids.flatMap((id) => nodes.get(id)?.name ?? []);
  const shown = names.slice(0, 12);
  return (
    <div className="flex h-full flex-col gap-3 overflow-auto p-3 text-xs ng-scroll">
      <p className="text-sm font-semibold text-fg" aria-live="polite">{ids.length} devices selected</p>
      <ul className="flex flex-wrap gap-1">
        {shown.map((n) => <li key={n} className="rounded border border-fg/15 px-1.5 py-0.5 text-fg/80">{n}</li>)}
        {names.length > shown.length && <li className="px-1.5 py-0.5 text-fg/60">and {names.length - shown.length} more</li>}
      </ul>
      <p className="leading-5 text-fg/70">Drag any of them to move all. Ctrl+C copies, Ctrl+D duplicates them with the links between them; right-click for more.</p>
      <button
        type="button"
        onClick={onDelete}
        className="flex min-h-8 items-center justify-center gap-1.5 rounded-lg border border-danger/50 px-3 font-medium text-danger hover:bg-danger/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fg/60"
      >
        <Trash2 className="size-3.5" aria-hidden /> Delete {ids.length} devices
      </button>
    </div>
  );
}

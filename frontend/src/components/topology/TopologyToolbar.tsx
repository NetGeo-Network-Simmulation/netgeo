/**
 * TopologyToolbar — floating bottom-left tool dock (design §5.1).
 * Add opens the device picker; Select/Link are the canvas tool modes
 * (Select is the default direct-manipulation pointer; Link is a hint mode —
 * links are drawn by dragging between device ports). The cable legend and the
 * not-yet-available Group action live in the Legend popover.
 *
 * The topology workspace bleeds its canvas to x=0 (AppShell), and the
 * floating nav rail is vertically centered (NavigationRail.tsx) — this dock
 * sits at `bottom-4`, well outside the rail's vertical band, so it just
 * needs a plain `left-4` margin (slice/ui-edge-fit, Surya QA 2026-09-07:
 * this used to borrow `CHROME_INSET`'s 136px meant for chrome the rail
 * actually floats over, leaving a dead gap at the left edge for no reason).
 */
import { BookOpen, Circle, MousePointer2, Redo2, Spline, Plus, Square, Trash2, Type, Undo2 } from 'lucide-react';
import { useTopoUiStore } from '@/store/topoUiStore';
import { useTopologyStore } from '@/store/topologyStore';
import { useHistoryStore } from '@/store/historyStore';
import { useUiStore } from '@/store/uiStore';
import { LegendPopover } from './LegendPopover';
import { cn } from '@/lib/cn';
import { zc } from '@/theme/z';

export function TopologyToolbar() {
  const tool = useTopoUiStore((s) => s.tool);
  const setTool = useTopoUiStore((s) => s.setTool);
  const openPicker = useTopoUiStore((s) => s.openPicker);
  const deleteSelected = useTopoUiStore((s) => s.deleteSelected);
  const selectedNodeId = useTopologyStore((s) => s.selectedNodeId);
  const multiCount = useTopologyStore((s) => (s.selectedNodeIds.length > 1 ? s.selectedNodeIds.length : 0));
  const selectedLinkId = useTopologyStore((s) => s.selectedLinkId);
  const selectedAnnotationId = useTopologyStore((s) => s.selectedAnnotationId);
  const projectId = useUiStore((s) => s.projectId);
  const undoLabel = useHistoryStore((s) => (s.projectId === projectId ? s.past[s.past.length - 1]?.label : undefined));
  const redoLabel = useHistoryStore((s) => (s.projectId === projectId ? s.future[s.future.length - 1]?.label : undefined));
  const busy = useHistoryStore((s) => s.busy);
  const undo = useHistoryStore((s) => s.undo);
  const redo = useHistoryStore((s) => s.redo);
  const hasSelection = Boolean(selectedNodeId || selectedLinkId || selectedAnnotationId || multiCount);
  const deleteLabel = multiCount
    ? `Delete ${multiCount} devices`
    : selectedNodeId
    ? 'Delete device'
    : selectedLinkId
      ? 'Delete link'
      : selectedAnnotationId
        ? 'Delete annotation'
        : 'Delete';

  return (
    <div data-occupant data-canvas-cover data-topo-toolbar className={cn('pointer-events-auto absolute bottom-4 left-4 flex flex-wrap items-center gap-1', hasSelection && 'max-w-[calc(100%-400px)]', zc.workspace)}>
      <div className="glass flex flex-wrap items-center gap-0.5 rounded-full border border-fg/10 p-1">
        <button
          onClick={() => openPicker()}
          aria-label="Add device"
          title="Add device (A)"
          className="flex items-center gap-1.5 rounded-full bg-accent px-3 py-2 text-xs font-medium text-accent-fg transition-colors hover:bg-accent-soft"
        >
          <Plus className="h-4 w-4" />
          <span className="hidden sm:inline">Add</span>
        </button>
        <ToolButton active={false} onClick={() => useUiStore.getState().openModal('deviceLibrary')} icon={BookOpen} label="Library" hint="Device library: see a device in 3D with its size, ports and power before you add it" />

        <span className="mx-0.5 h-6 w-px bg-fg/10" aria-hidden />

        <ToolButton active={tool === 'select'} onClick={() => setTool('select')} icon={MousePointer2} label="Select" hint="Select (V). Shift+drag a box or Ctrl/Shift+click to select several, Ctrl+A for all; right-click for actions" />
        <ToolButton active={tool === 'link'} onClick={() => setTool('link')} icon={Spline} label="Link" hint="Link mode (L) — drag between device ports" />
        <ToolButton active={tool === 'rectangle'} onClick={() => setTool('rectangle')} icon={Square} label="Rectangle" hint="Rectangle zone — drag on the canvas to draw (click for default size), Esc to cancel" />
        <ToolButton active={tool === 'ellipse'} onClick={() => setTool('ellipse')} icon={Circle} label="Ellipse" hint="Ellipse zone — drag on the canvas to draw (click for default size), Esc to cancel" />
        <ToolButton active={tool === 'text'} onClick={() => setTool('text')} icon={Type} label="Text" hint="Text label — click or drag on the canvas to place, Esc to cancel" />

        <span className="mx-0.5 h-6 w-px bg-fg/10" aria-hidden />

        <button
          onClick={() => deleteSelected?.()}
          disabled={!hasSelection}
          aria-label={deleteLabel}
          title={hasSelection ? `${deleteLabel} (Delete/Backspace)` : 'Select a device or link to delete'}
          className={cn(
            'flex items-center gap-1.5 rounded-full px-2.5 py-2 text-xs transition-colors',
            hasSelection
              ? 'text-danger/80 hover:bg-danger/10 hover:text-danger'
              : 'cursor-not-allowed opacity-40',
          )}
        >
          <Trash2 className="h-4 w-4" />
          <span className="hidden lg:inline">Delete</span>
        </button>

        <span className="flex items-center gap-0.5">
        <ToolButton active={false} onClick={() => void undo()} disabled={!undoLabel || busy} icon={Undo2} label="Undo" compact hint={undoLabel ? `Undo ${undoLabel} (Ctrl+Z)` : 'Nothing to undo: the history keeps this session\'s edits and starts empty when the app or page reloads'} />
        <ToolButton active={false} onClick={() => void redo()} disabled={!redoLabel || busy} icon={Redo2} label="Redo" compact hint={redoLabel ? `Redo ${redoLabel} (Ctrl+Shift+Z)` : 'Nothing to redo'} />
        </span>

        <span className="mx-0.5 h-6 w-px bg-fg/10" aria-hidden />

        <LegendPopover />
      </div>
    </div>
  );
}

function ToolButton({
  active,
  onClick,
  icon: Icon,
  label,
  hint,
  disabled,
  compact,
}: {
  active: boolean;
  onClick: () => void;
  icon: typeof MousePointer2;
  label: string;
  hint: string;
  disabled?: boolean;
  /** Icon only at every width (the dock already carries six labels). */
  compact?: boolean;
}) {
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      aria-pressed={active}
      title={hint}
      className={cn(
        'flex items-center gap-1.5 rounded-full px-2.5 py-2 text-xs transition-colors',
        disabled && 'cursor-not-allowed opacity-40',
        !disabled && active && 'bg-fg/12 text-fg',
        !disabled && !active && 'text-fg/60 hover:bg-fg/8 hover:text-fg/90',
      )}
    >
      <Icon className="h-4 w-4" />
      {!compact && <span className="hidden lg:inline">{label}</span>}
    </button>
  );
}

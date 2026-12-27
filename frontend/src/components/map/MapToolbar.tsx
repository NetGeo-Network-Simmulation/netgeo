/**
 * MapToolbar — left-side vertical toolbar for the satellite map view.
 * Also includes a rain rate slider for field-condition simulation.
 *
 * QA-visual #6 (2026-09-12): the 8 tools collapsed into Select (standalone —
 * it's the neutral default mode, not a placement/measurement action) plus 3
 * grouped parent buttons, each opening a flyout of its real sub-tools:
 *  - Place: deploy a real device / drop a Site — both create actual topology
 *    objects on the map.
 *  - RF Planning: the AP/CPE/Tower planning tools (see each
 *    tool's own label below — they were already
 *    documented as one family, just not grouped in the UI).
 *  - Measure: the link planner (distance, terrain, radio link) — reads the map, never
 *    places anything.
 * A group's parent button swaps to the active child's icon/color so the
 * engaged tool stays visible without opening the flyout (QA requirement).
 * Hover, focus or a click opens a flyout, and only one is ever open: opening
 * the next closes the last, so they cannot lie over each other. Tab focuses
 * the parent button, then continues into the flyout's own buttons.
 */
import { useEffect, useRef, useState } from 'react';
import { MousePointer2, Radio, Smartphone, RadioTower, Ruler, Trash2, Droplets, MapPin, Building2, Activity, type LucideIcon } from 'lucide-react';
import { useMapStore, rainRateLabel, type MapTool } from '@/store/mapStore';
import { useUiStore } from '@/store/uiStore';
import { cn } from '@/lib/cn';
import { zc } from '@/theme/z';
import { CHROME_INSET, RAIL_BOTTOM_CLEAR, RAIL_TOP_CLEAR } from '@/theme/shell';

interface ToolItem {
  tool: MapTool;
  icon: LucideIcon;
  label: string;
  color: string;
}

interface ToolGroup {
  id: string;
  label: string;
  icon: LucideIcon;
  tools: ToolItem[];
}

// ponytail-debt: every color below is a raw hex literal, not a theme token —
// pre-existing convention in this file (every tool was already keyed this
// way before this slice touched it). Kept consistent rather than making
// `site` the one entry that reads a token while its seven siblings don't;
// a partial migration would look like an accident, not a decision. If this
// ever gets tokenized, do the whole array in one pass.
const SELECT_TOOL: ToolItem = { tool: 'select', icon: MousePointer2, label: 'Select', color: 'rgb(var(--ng-fg-rgb))' };

const TOOL_GROUPS: ToolGroup[] = [
  {
    id: 'place',
    label: 'Place',
    icon: MapPin,
    tools: [
      { tool: 'deploy', icon: MapPin, label: 'Deploy Device', color: 'rgb(var(--ng-fg-rgb))' },
      { tool: 'site', icon: Building2, label: 'Place Site', color: 'rgb(var(--ng-fg-rgb))' }, // matches TopologySiteLayer's SITE_COLOR (MapView.tsx)
    ],
  },
  {
    id: 'rf-planning',
    label: 'RF Planning',
    icon: Radio,
    tools: [
      { tool: 'ap', icon: Radio, label: 'Place AP (RF planning)', color: 'rgb(var(--ng-fg-rgb))' },
      { tool: 'cpe', icon: Smartphone, label: 'Place CPE (RF planning)', color: 'rgb(var(--ng-fg-rgb))' },
      { tool: 'tower', icon: RadioTower, label: 'Place Tower (RF planning)', color: 'rgb(var(--ng-fg-rgb))' },
    ],
  },
  {
    id: 'measure',
    label: 'Measure',
    icon: Ruler,
    tools: [
      { tool: 'measure', icon: Ruler, label: 'Distance, terrain and radio link', color: 'rgb(var(--ng-fg-rgb))' },
    ],
  },
];

export function MapToolbar() {
  const tool    = useMapStore((s) => s.tool);
  const setTool = useMapStore((s) => s.setTool);
  const selectedId   = useMapStore((s) => s.selectedDeviceId);
  const removeDevice = useMapStore((s) => s.removeDevice);
  const selectDevice = useMapStore((s) => s.selectDevice);
  const rainRate     = useMapStore((s) => s.rainRate);
  const setRainRate  = useMapStore((s) => s.setRainRate);
  const viewMode     = useUiStore((s) => s.viewMode);
  const setViewMode   = useUiStore((s) => s.setViewMode);

  const [open, setOpen] = useState<string | null>(null);
  const closing = useRef<ReturnType<typeof setTimeout>>();
  useEffect(() => () => clearTimeout(closing.current), []);
  /** Handlers of a button with a flyout. The short delay lets the pointer cross the gap between the two. */
  const flyout = (id: string) => ({
    onPointerEnter: () => { clearTimeout(closing.current); setOpen(id); },
    onPointerLeave: () => { clearTimeout(closing.current); closing.current = setTimeout(() => setOpen((o) => (o === id ? null : o)), 180); },
    onFocus: () => { clearTimeout(closing.current); setOpen(id); },
    onBlur: (e: React.FocusEvent) => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen((o) => (o === id ? null : o)); },
    onKeyDown: (e: React.KeyboardEvent) => { if (e.key === 'Escape') setOpen(null); },
  });
  const tip = (text: string) => !open && (
    <span className="pointer-events-none absolute left-[calc(100%+10px)] top-1/2 -translate-y-1/2 whitespace-nowrap rounded-md border border-hairline bg-panel-2 px-2 py-1 text-[11px] text-fg/90 opacity-0 shadow transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100">
      {text}
    </span>
  );

  const handleDelete = () => {
    if (selectedId) { removeDevice(selectedId); selectDevice(null); }
  };

  return (
    <div className={cn('pointer-events-none absolute flex flex-col justify-center', RAIL_TOP_CLEAR, RAIL_BOTTOM_CLEAR, CHROME_INSET, zc.workspace)}>
      <div className="glass-strong pointer-events-auto flex flex-col gap-1 rounded-xl border border-fg/15 p-1.5 shadow-glass-lg">

        {/* Select — the neutral default mode, not a placement/measurement
            action, so it stays its own standalone button. */}
        <button
          onClick={() => setTool(SELECT_TOOL.tool)}
          aria-label={SELECT_TOOL.label}
          aria-pressed={tool === SELECT_TOOL.tool}
          className={cn(
            'group relative grid h-10 w-10 place-items-center rounded-lg transition-all duration-fast',
            tool === SELECT_TOOL.tool ? 'shadow-lg' : 'text-fg/50 hover:bg-fg/10 hover:text-fg',
          )}
          style={
            tool === SELECT_TOOL.tool
              ? { background: 'rgb(var(--ng-fg-rgb) / 0.15)', color: 'rgb(var(--ng-fg-rgb))'  }
              : undefined
          }
        >
          <SELECT_TOOL.icon className="h-5 w-5" />
          {tip(SELECT_TOOL.label)}
        </button>

        <div className="my-0.5 border-t border-fg/10" />

        {/* Grouped tools — each parent opens a flyout of its real sub-tools
            (see the QA-visual #6 header comment). The parent shows the
            active child's own icon/color so the engaged tool is visible at
            a glance without opening the flyout. */}
        {TOOL_GROUPS.map((group) => {
          const activeChild = group.tools.find((t) => t.tool === tool);
          const Icon = activeChild?.icon ?? group.icon;
          const color = activeChild?.color;
          const only = group.tools.length === 1 ? group.tools[0]! : null; // nothing to choose: the button is the tool
          return (
            <div key={group.id} className="group relative" {...(only ? {} : flyout(group.id))}>
              <button
                aria-label={only?.label ?? (activeChild ? `${group.label}: ${activeChild.label}` : group.label)}
                aria-haspopup={only ? undefined : 'true'}
                aria-expanded={only ? undefined : open === group.id}
                aria-pressed={only ? tool === only.tool : undefined}
                onClick={only ? () => {
                  if (viewMode === 'rf') setViewMode('map'); // the link planner panel lives there
                  setTool(tool === only.tool ? 'select' : only.tool);
                } : () => setOpen(group.id)}
                className={cn(
                  'relative grid h-10 w-10 place-items-center rounded-lg transition-all duration-fast',
                  activeChild ? 'shadow-lg' : 'text-fg/50 hover:bg-fg/10 hover:text-fg',
                )}
                style={
                  activeChild
                    ? { background: 'rgb(var(--ng-fg-rgb) / 0.15)', color  }
                    : undefined
                }
              >
                <Icon className="h-5 w-5" />
              </button>
              {only && tip(only.label)}

              {!only && open === group.id && <div className="pointer-events-auto absolute left-[calc(100%+10px)] top-1/2 -translate-y-1/2">
                <div className="glass-strong flex flex-col gap-0.5 rounded-lg border border-fg/15 p-1.5 shadow-glass-lg">
                  <p className="px-1.5 pb-0.5 text-[9px] font-medium text-fg/45">
                    {group.label}
                  </p>
                  {group.tools.map(({ tool: t, icon: SubIcon, label, color: c }) => (
                    <button
                      key={t}
                      onClick={() => { setTool(t); setOpen(null); }}
                      aria-label={label}
                      aria-pressed={tool === t}
                      className={cn(
                        'flex items-center gap-2 whitespace-nowrap rounded-md px-2 py-1.5 text-left text-xs transition-colors',
                        tool === t ? '' : 'text-fg/60 hover:bg-fg/10 hover:text-fg',
                      )}
                      style={tool === t ? { background: 'rgb(var(--ng-fg-rgb) / 0.15)', color: c } : undefined}
                    >
                      <SubIcon className="h-4 w-4 shrink-0" />
                      {label}
                    </button>
                  ))}
                </div>
              </div>}
            </div>
          );
        })}

        {/* The RF link-budget / rain-fade / line-of-sight workspace is not on the rail: reach it from here (RC5 R13). */}
        {viewMode === 'map' && (
          <button
            onClick={() => setViewMode('rf')}
            aria-label="Open RF link analysis"
            className="group relative grid h-10 w-10 place-items-center rounded-lg text-fg/50 transition-all duration-fast hover:bg-fg/10 hover:text-fg"
          >
            <Activity className="h-5 w-5" />
            {tip('RF link analysis: link budget, rain fade, line of sight')}
          </button>
        )}

        {/* Delete separator */}
        <div className="my-0.5 border-t border-fg/10" />
        <button
          onClick={handleDelete}
          aria-label="Delete selected device"
          disabled={!selectedId}
          className={cn(
            'group relative grid h-10 w-10 place-items-center rounded-lg transition-all duration-fast',
            selectedId
              ? 'text-danger/80 hover:bg-danger/10 hover:text-danger'
              : 'cursor-not-allowed text-fg/20',
          )}
        >
          <Trash2 className="h-5 w-5" />
          {tip(selectedId ? 'Delete selected device' : 'Select a device to delete it')}
        </button>

        {/* Rain rate separator */}
        <div className="my-0.5 border-t border-fg/10" />

        {/* Rain indicator button (opens tooltip with slider) */}
        <div className="relative" {...flyout('rain')}>
          <button
            onClick={() => setOpen('rain')}
            aria-expanded={open === 'rain'}
            aria-label="Rain rate control"
            className={cn(
              'grid h-10 w-10 place-items-center rounded-lg transition-all duration-fast',
              rainRate > 0
                ? 'text-info'
                : 'text-fg/40 hover:bg-fg/10 hover:text-fg/80',
            )}
            style={rainRate > 0 ? { background: 'rgb(var(--ng-fg-rgb) / 0.15)' } : undefined}
          >
            <Droplets className="h-5 w-5" />
          </button>

          {/* Rain slider popover */}
          {open === 'rain' && <div className="pointer-events-auto absolute left-[calc(100%+10px)] top-1/2 w-56 -translate-y-1/2">
            <div className="glass-strong rounded-lg border border-fg/15 p-3 shadow-glass-lg">
              <div className="mb-2 flex items-center justify-between">
                <span className="text-[11px] font-medium text-fg/80">
                  Rain rate
                </span>
                <span className="font-mono text-xs font-semibold text-fg">
                  {rainRate === 0 ? 'Clear' : `${rainRate} mm/hr`}
                </span>
              </div>
              <input
                type="range"
                min={0} max={100} step={2.5}
                value={rainRate}
                onChange={(e) => setRainRate(Number(e.target.value))}
                aria-label="Rain rate in millimetres per hour"
                className="w-full accent-accent"
              />
              <div className="mt-1 flex justify-between text-[10px] text-fg/70">
                <span>Clear</span>
                <span>Drizzle</span>
                <span>Heavy</span>
              </div>
              <p className="mt-1.5 text-center text-[11px] text-fg/80">
                {rainRateLabel(rainRate)}
              </p>
            </div>
          </div>}
        </div>

      </div>
    </div>
  );
}

/**
 * NavigationRail — floating device-rail, the app's primary navigation
 * (design §3.2; visual approved in docs/design/stitch-html/clay/
 * shell-device-rail/). 11 destinations collapse into 5 groups + Settings;
 * every non-primary member of a group shows up in TopBar's contextual
 * sub-nav strip (see GROUPS export) when that group is active.
 *
 * RF Planning and Fiber/FTTH are deliberately NOT members here (S8 NAV-02):
 * the map is the single surface the rail/sub-nav exposes, and those two
 * workspaces open contextually instead — auto-open on device deploy
 * (mapDeploy.ts), the command palette (CommandPalette.tsx), or their /rf
 * and /fiber deep links (uiStore.ts VIEW_PATHS, unaffected by this list).
 *
 * Diagnostics is likewise NOT a member (Surya decision, 2026-09-11): it's a
 * panel of the topology workspace, not a navigation destination. Reach it
 * from StatusBar's drawer toggle or the command palette's "Open Diagnostics".
 *
 * Groups (fixed IA, do not redesign): Projects · Design(topology/plant/
 * config) · Map(map) · Simulate(twin/edu/scenarios) ·
 * Operate(problems/reports). Settings stays a separate bottom button.
 *
 * Look: the Map toolbar's glass card (theme/shell.ts SIDE_PANEL, Surya 19 Dec 2026); it replaced the rack-chassis
 * drawing with screws, vents and nameplate.
 *
 * Height: centred in the band between RAIL_TOP_CLEAR/RAIL_BOTTOM_CLEAR (theme/shell.ts), clear of the workspace's
 * top and bottom bars; when the band is shorter than the icons, the list scrolls so every button stays reachable.
 */
import {
  FolderKanban,
  Network,
  Map as MapIcon,
  Boxes,
  Server,
  FileCode2,
  Siren,
  FileBarChart2,
  FlaskConical,
  GraduationCap,
  Settings2,
  type LucideIcon,
} from 'lucide-react';
import { useUiStore, type ViewMode } from '@/store/uiStore';
import { cn } from '@/lib/cn';
import { zc } from '@/theme/z';
import { RAIL_BOTTOM_CLEAR, RAIL_TOP_CLEAR } from '@/theme/shell';

export type RailMember =
  | { key: string; label: string; icon: LucideIcon; view: ViewMode }
  | { key: string; label: string; icon: LucideIcon; action: 'scenarios' };

export interface RailGroup {
  key: string;
  label: string;
  icon: LucideIcon;
  /** First member is the group's primary — what a rail click navigates to. */
  members: [RailMember, ...RailMember[]];
}

/** Exported so TopBar's contextual sub-nav strip shares this one data model
 *  instead of a second, drifting copy of the IA. */
export const GROUPS: RailGroup[] = [
  {
    key: 'projects',
    label: 'Projects',
    icon: FolderKanban,
    members: [{ key: 'projects', label: 'Projects', icon: FolderKanban, view: 'projects' }],
  },
  {
    key: 'design',
    label: 'Design',
    icon: Network,
    members: [
      { key: 'topology', label: 'Topology', icon: Network, view: 'topology' },
      { key: 'plant', label: 'Physical Plant', icon: Server, view: 'plant' },
      { key: 'config', label: 'Config Center', icon: FileCode2, view: 'config' },
    ],
  },
  {
    key: 'map',
    label: 'Map',
    icon: MapIcon,
    members: [{ key: 'map', label: 'Map', icon: MapIcon, view: 'map' }],
  },
  {
    key: 'simulate',
    label: 'Simulate',
    icon: Boxes,
    members: [
      { key: 'twin', label: 'Digital Twin', icon: Boxes, view: 'twin' },
      { key: 'edu', label: 'Education Lab', icon: GraduationCap, view: 'edu' },
      { key: 'labs', label: 'Labs', icon: FlaskConical, action: 'scenarios' },
    ],
  },
  {
    key: 'operate',
    label: 'Operate',
    icon: Siren,
    members: [
      { key: 'problems', label: 'Problem Center', icon: Siren, view: 'problems' },
      { key: 'reports', label: 'Reports Center', icon: FileBarChart2, view: 'reports' },
    ],
  },
];

/** True if `viewMode` belongs to one of this group's view-typed members. */
export function isGroupActive(group: RailGroup, viewMode: ViewMode): boolean {
  return group.members.some((m) => 'view' in m && m.view === viewMode);
}

/** Navigate to (or trigger) a rail member — shared by the rail and TopBar's
 *  sub-nav strip so the two surfaces can never disagree on what a click does. */
export function activateMember(member: RailMember): void {
  const ui = useUiStore.getState();
  if ('view' in member) {
    ui.setViewMode(member.view);
    return;
  }
  ui.openModal('scenarios');
}

const SETTINGS = { key: 'settings', label: 'Settings', icon: Settings2 };

export function NavigationRail() {
  const viewMode = useUiStore((s) => s.viewMode);
  const activeModal = useUiStore((s) => s.activeModal);

  return (
    <div className={cn('pointer-events-none absolute left-6 flex w-[76px] flex-col justify-center', RAIL_TOP_CLEAR, RAIL_BOTTOM_CLEAR)}>
      <nav
        aria-label="Primary"
        data-occupant
        className={cn('glass-strong ng-scroll pointer-events-auto flex max-h-full min-h-0 w-[58px] flex-col gap-1 overflow-y-auto rounded-xl border border-fg/15 p-1.5 shadow-glass-lg', zc.workspace)}
      >
        {GROUPS.map((group) => (
          <RailButton
            key={group.key}
            icon={group.icon}
            label={group.label}
            active={isGroupActive(group, viewMode)}
            onClick={() => activateMember(group.members[0])}
          />
        ))}
        <div className="my-0.5 shrink-0 border-t border-fg/10" aria-hidden />
        <RailButton
          icon={SETTINGS.icon}
          label={SETTINGS.label}
          active={activeModal === 'settings'}
          onClick={() => useUiStore.getState().openModal('settings')}
        />
      </nav>
    </div>
  );
}

function RailButton({
  icon: Icon,
  label,
  active,
  onClick,
}: {
  icon: LucideIcon;
  label: string;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      aria-label={label}
      aria-current={active ? 'page' : undefined}
      title={label}
      className={cn(
        'relative grid h-11 w-full shrink-0 place-items-center rounded-lg transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-fg/60',
        active ? 'bg-fg/15 text-fg' : 'text-fg/60 hover:bg-fg/10 hover:text-fg',
      )}
    >
      {active && <span className="absolute inset-y-2.5 left-0 w-0.5 rounded-r-sm bg-accent" aria-hidden />}
      <Icon className="h-5 w-5" />
    </button>
  );
}

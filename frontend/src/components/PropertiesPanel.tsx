/**
 * PropertiesPanel — inspector for the selected node (or empty state).
 * Edits name / NOS / mode and lists interfaces. Field commits patch the store
 * optimistically and PATCH the backend. Includes custom NOS entries from
 * nosStore so user-defined images are selectable alongside built-ins.
 */
import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Cpu, MapPin, RefreshCw, Settings2, Trash2, Image as ImageIcon } from 'lucide-react';
import { useTopoUiStore } from '@/store/topoUiStore';
import { useTopologyStore } from '@/store/topologyStore';
import { useNosStore } from '@/store/nosStore';
import { useIconStore } from '@/store/iconStore';
import { useUiStore } from '@/store/uiStore';
import { nodesApi, configsApi, deviceTypesApi, physicalApi } from '@/api/client';
import { patchNodeNow } from '@/lib/canvasEdits';
import { recordEdit } from '@/store/historyStore';
import { VmPanel } from '@/components/VmPanel';
import { CloudUplink } from '@/components/CloudUplink';
import { Select } from '@/components/ui/Select';
import { DeviceIcon } from '@/components/canvas/DeviceIcon';
import { DeviceName } from '@/components/ui/DeviceName';
import { networkIconKind, nodeTypeLabel } from '@/components/icons/NetworkDeviceIcon';
import { semantic } from '@/theme/tokens';
import { frontPortList } from '@/components/rack/DeviceFaceplate';
import { PortStrip, PoeBudget, LinksTable, ConfigTabs } from '@/components/DeviceConsoleSections';
import type { HostOS, Interface, NodeMode, Nos } from '@/api/types';

const HOSTNAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$/;

const BUILTIN_NOS: { value: string; label: string }[] = [
  { value: 'forgeos', label: 'NetGeo OS' },
  { value: 'ios', label: 'Cisco IOS' },
  { value: 'iosxr', label: 'Cisco IOS-XR' },
  { value: 'nxos', label: 'Cisco NX-OS' },
  { value: 'junos', label: 'Juniper JunOS' },
  { value: 'eos', label: 'Arista EOS' },
  { value: 'routeros', label: 'MikroTik RouterOS' },
  { value: 'vyos', label: 'VyOS' },
  { value: 'sros', label: 'Nokia SR-OS' },
  { value: 'srl', label: 'Nokia SR Linux' },
  { value: 'frr', label: 'FRRouting' },
  { value: 'vrp', label: 'Huawei VRP' },
  { value: 'ovs', label: 'Open vSwitch' },
  { value: 'bird', label: 'BIRD' },
];

// Status → brand token (design tokens, not the old iOS palette). Hex values so
// the inline `${statusColor}20` alpha suffix stays valid; the neutral "stopped"
// reuses the app's ink.muted / node.host grey.
const STATUS_COLORS: Record<string, string> = {
  running: semantic.success,
  booting: semantic.warning,
  stopped: 'rgb(var(--ng-fg-rgb) / 0.5)',
  error: semantic.danger,
};

export function PropertiesPanel() {
  const node = useTopologyStore((s) => s.selectedNode());
  const upsertNode = useTopologyStore((s) => s.upsertNode);
  const openDrawer = useUiStore((s) => s.openDrawer);
  const openModal = useUiStore((s) => s.openModal);
  const { customNos } = useNosStore();
  const icons = useIconStore((s) => s.icons);
  const simState = useUiStore((s) => s.simState);
  const deleteSelected = useTopoUiStore((s) => s.deleteSelected);
  const links = useTopologyStore((s) => s.links);
  const nodesById = useTopologyStore((s) => s.nodes);
  const selectedLinkId = useTopologyStore((s) => s.selectedLinkId);
  const [name, setName] = useState('');
  const [locationText, setLocationText] = useState('');
  const [patchError, setPatchError] = useState<string | null>(null);

  useEffect(() => setName(node?.name ?? ''), [node?.id, node?.name]);
  useEffect(() => {
    setLocationText(node?.lat != null && node?.lon != null ? `${node.lat}, ${node.lon}` : '');
  }, [node?.id, node?.lat, node?.lon]);

  // Device console (P4): product-model catalog (for PoE budget + the identity
  // dropdown) and this project's sites (for the Site field) — same
  // staleTime:Infinity + query-key pattern RackElevationPanel already uses.
  const deviceTypesQ = useQuery({
    queryKey: ['device-types'],
    queryFn: () => deviceTypesApi.list(),
    staleTime: Infinity,
  });
  const sitesQ = useQuery({
    queryKey: ['sites', node?.project_id],
    queryFn: () => physicalApi.listSites(node!.project_id),
    enabled: !!node?.project_id,
  });

  if (!node && selectedLinkId && links.get(selectedLinkId)) {
    const link = links.get(selectedLinkId)!;
    const end = (ifaceId: string) => {
      for (const n of nodesById.values()) {
        const i = n.interfaces.find((x) => x.id === ifaceId);
        if (i) return `${n.name} ${i.name}`;
      }
      return ifaceId;
    };
    const rows: [string, string][] = [
      ['From', end(link.a_iface)],
      ['To', end(link.b_iface)],
      ['Cable type', link.type],
      // A stopped sim carries no live state: "up" there was a lie (RC7 M19). An admin-down link stays down.
      ['State', link.status === 'down' ? 'down' : simState === 'running' ? link.status ?? 'unknown' : 'idle (simulation stopped)'],
      ['Bandwidth', `${link.bandwidth} Mbps`],
    ];
    return (
      <div className="space-y-3 p-4">
        <p className="text-sm font-medium">Link</p>
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 text-xs">
          {rows.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-fg/50">{k}</dt>
              <dd className="break-words text-fg/90">{v}</dd>
            </div>
          ))}
        </dl>
        <button
          type="button"
          onClick={() => deleteSelected?.()}
          className="flex min-h-9 items-center gap-1.5 rounded-lg border border-danger/30 px-3 text-xs text-danger/90 transition-colors hover:bg-danger/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fg/60"
        >
          <Trash2 className="size-3.5" aria-hidden /> Delete link
        </button>
      </div>
    );
  }

  if (!node) {
    return (
      <div className="grid h-full place-items-center p-6 text-center">
        <div className="space-y-3 text-fg/40">
          <Cpu className="mx-auto h-9 w-9 opacity-60" />
          <p className="text-sm font-medium">No device selected</p>
          <p className="text-xs leading-relaxed">
            Click a node on the canvas to inspect and edit its properties.
          </p>
        </div>
      </div>
    );
  }

  const patch = (p: Partial<typeof node>) => {
    const updated = { ...node, ...p };
    const before = Object.fromEntries(Object.keys(p).map((k) => [k, node[k as keyof typeof node] ?? null])) as Partial<typeof node>;
    const keys = Object.keys(p).sort().join(',');
    recordEdit(node.project_id, {
      label: 'name' in p ? `Rename ${node.name}` : `Edit ${node.name}`,
      key: `node:${node.id}:${keys}`,
      undo: () => patchNodeNow(node.id, before),
      redo: () => patchNodeNow(node.id, p),
    });
    upsertNode(updated);
    setPatchError(null);
    void nodesApi.update(node.id, p).catch((e) => {
      console.error('Failed to save node change', node.id, e);
      setPatchError('Failed to save this change to the server. It may not persist.');
    });
  };

  // Device console (P5): per-port admin/PoE/IP edits all round-trip through
  // the same generic node PATCH — replace the one interface, patch the array.
  const patchInterface = (ifaceId: string, p: Partial<Interface>) => {
    patch({ interfaces: node.interfaces.map((i) => (i.id === ifaceId ? { ...i, ...p } : i)) });
  };

  const deviceTypeId = node.device_type_id ?? '';
  const selectedDeviceType = deviceTypesQ.data?.find((dt) => dt.id === deviceTypeId);
  // N4: same id -> catalog entry lookup RackElevationPanel/Rack3DElevationPanel
  // use, so the console's port strip matches the rack faceplate's real ports.
  // A catalog product is always shown by name (its id while the catalog loads); no product = "Generic".
  const productOptions = (deviceTypesQ.data ?? []).map((dt) => ({ value: dt.id, label: dt.name }));
  if (deviceTypeId && !selectedDeviceType) productOptions.unshift({ value: deviceTypeId, label: deviceTypeId });
  const deviceTypesById = new Map((deviceTypesQ.data ?? []).map((dt) => [dt.id, dt]));
  // The node's interfaces are the source of truth for the port count; a catalog port without one is not listed.
  const ports = frontPortList(node, deviceTypesById).filter((p) => p.iface || node.interfaces.length === 0);

  // During a live sim run the engine is stepping every node; reflect that in the
  // status indicator rather than showing the stored topology state ("stopped").
  // The backend only publishes sim.tick events during a run — it does not emit
  // per-node node.status events — so we derive the effective status here.
  const effectiveStatus =
    simState === 'running' || simState === 'paused' ? 'running' : node.status;
  const statusColor = STATUS_COLORS[effectiveStatus] ?? "rgb(var(--ng-fg-rgb) / 0.5)";

  // Custom icon assigned to this node (via intent.icon), if any.
  const assignedIconId = typeof node.intent?.icon === 'string' ? node.intent.icon : undefined;
  const assignedIcon = assignedIconId ? icons.find((i) => i.id === assignedIconId) : undefined;

  // Combine built-in + custom NOS options.
  const nosOptions = [
    ...BUILTIN_NOS,
    ...(customNos.length > 0
      ? [
          { value: '__sep__', label: '— Custom NOS —', disabled: true } as {
            value: string;
            label: string;
            disabled?: boolean;
          },
          ...customNos.map((n) => ({ value: n.key, label: n.label })),
        ]
      : []),
  ];

  return (
    <div className="ng-scroll h-full space-y-4 overflow-auto p-3">
      {patchError && (
        <p className="rounded-md bg-danger/10 px-3 py-2 text-xs text-danger">{patchError}</p>
      )}

      {/* Node summary header */}
      <div className="flex items-center gap-2.5 rounded-lg border border-fg/8 bg-fg/4 px-3 py-2">
        <div
          className="relative flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-fg/5 text-fg/85"
          title={effectiveStatus}
        >
          <DeviceIcon kind={node.kind} iconKind={networkIconKind(node)} iconId={assignedIconId} className="h-8 w-8" />
          <span
            className="absolute bottom-0 right-0 h-2.5 w-2.5 rounded-full ring-2 ring-recess/40"
            style={{ background: statusColor }}
            aria-label={`Status: ${effectiveStatus}`}
          />
        </div>
        <div className="min-w-0">
          <DeviceName name={node.name} className="text-sm font-medium text-fg/90" />
          <p className="text-[10px] text-fg/40">
            {nodeTypeLabel(node, selectedDeviceType)} &middot; {node.nos}
          </p>
        </div>
      </div>

      <Field label="Product Model">
        <Select
          aria-label="Product model"
          value={deviceTypeId}
          onChange={(v) => patch({ device_type_id: v || null })}
          placeholder="Generic"
          options={productOptions}
          className="w-full"
        />
      </Field>

      {(node.kind === 'host' || node.kind === 'server') && (
        <Field label="Operating system">
          <Select
            aria-label="Operating system"
            value={node.os ?? 'linux'}
            onChange={(v) => patch({ os: v as HostOS })}
            options={[
              { value: 'linux', label: 'Linux (Debian/Ubuntu)' },
              { value: 'windows', label: 'Windows' },
            ]}
            className="w-full"
          />
        </Field>
      )}

      <Field label="Hostname">
        <input
          value={name}
          aria-label="Hostname"
          onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()}
          onChange={(e) => setName(e.target.value)}
          onBlur={() => {
            if (name === node.name) return;
            // Same rule the API enforces: the name is the exported `hostname` (F-24).
            if (!HOSTNAME_RE.test(name)) {
              setPatchError('Hostname: letters, digits, ".", "-" or "_", up to 63 characters, starting with a letter or digit.');
              setName(node.name);
              return;
            }
            patch({ name });
          }}
          className="w-full rounded-md border border-fg/10 bg-recess/20 px-2 py-1.5 text-sm text-fg/90 outline-none transition-colors focus:border-fg/50"
        />
      </Field>

      <Field label="Site">
        <Select
          aria-label="Site"
          value={node.site_id ?? ''}
          onChange={(v) => patch({ site_id: v || null })}
          placeholder="No site"
          options={(sitesQ.data ?? []).map((s) => ({ value: s.id, label: s.name }))}
          className="w-full"
        />
      </Field>

      <Field label="Location (lat, lon)">
        <div className="relative">
          <MapPin className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-fg/35" />
          <input
            value={locationText}
            aria-label="Location (lat, lon)"
            onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()}
            onChange={(e) => setLocationText(e.target.value)}
            onBlur={() => {
              const parts = locationText.split(',').map((s) => s.trim());
              if (locationText.trim() === '') {
                if (node.lat != null || node.lon != null) patch({ lat: null, lon: null });
                return;
              }
              const [lat, lon] = parts.map(Number);
              if (parts.length === 2 && Number.isFinite(lat) && Number.isFinite(lon)) {
                if (lat !== node.lat || lon !== node.lon) patch({ lat, lon });
              } else {
                // Invalid input — revert to the last known-good value.
                setLocationText(node.lat != null && node.lon != null ? `${node.lat}, ${node.lon}` : '');
              }
            }}
            placeholder="-6.121435, 106.774213"
            className="w-full rounded-md border border-fg/15 bg-recess/20 py-1.5 pl-8 pr-2 text-sm text-fg/90 outline-none transition-colors placeholder:text-fg/55 focus:border-fg/50"
          />
        </div>
      </Field>

      <div className="grid grid-cols-2 gap-2">
        <Field label="NOS">
          <Select
            aria-label="Network OS"
            value={node.nos}
            onChange={(v) => patch({ nos: v as Nos })}
            options={nosOptions}
            className="w-full"
          />
        </Field>
        <Field label="Mode">
          <div className="flex rounded-md border border-fg/10 bg-recess/20 p-0.5">
            {(['sim', 'emul'] as NodeMode[]).map((m) => (
              <button
                key={m}
                onClick={() => patch({ mode: m })}
                className={`flex-1 rounded px-2 py-1 text-xs uppercase transition-colors ${
                  node.mode === m
                    ? 'bg-fg/15 text-fg'
                    : 'text-fg/50 hover:text-fg/80'
                }`}
              >
                {m}
              </button>
            ))}
          </div>
        </Field>
      </div>

      {node.mode === 'emul' && <VmPanel key={node.id} node={node} patch={patch} />}

      {!(node.mode === 'emul' && node.vm) && (
      <Field label="Status">
        <span className="inline-flex items-center gap-1.5 rounded-md bg-fg/5 px-2.5 py-1 text-xs text-fg/80">
          <span className="h-1.5 w-1.5 rounded-full" style={{ background: statusColor }} />
          {effectiveStatus}
        </span>
      </Field>
      )}

      <Field label="Icon">
        <button
          onClick={() => openModal('iconLibrary')}
          className="flex w-full items-center gap-2 rounded-md border border-fg/10 bg-recess/20 px-2 py-1.5 text-sm text-fg/80 outline-none transition-colors hover:border-fg/40 hover:text-fg"
        >
          {assignedIcon ? (
            <img src={assignedIcon.dataUrl} alt="" className="h-5 w-5 shrink-0 object-contain" />
          ) : (
            <ImageIcon className="h-4 w-4 shrink-0 text-fg/45" />
          )}
          <span className="truncate">
            {assignedIcon ? assignedIcon.name.replace(/\.[^.]+$/, '') : 'Default (kind icon)'}
          </span>
          <span className="ml-auto text-[11px] text-fg/40">Change</span>
        </button>
      </Field>

      {node.kind === 'cloud' && <CloudUplink node={node} patch={patch} />}

      <PortStrip ports={ports} />
      {node.kind !== 'host' && selectedDeviceType?.icon !== 'ups' && <PoeBudget node={node} deviceType={selectedDeviceType} />}
      <LinksTable node={node} links={links} nodesById={nodesById} />
      <ConfigTabs node={node} ports={ports} patchInterface={patchInterface} />

      <div className="flex gap-2">
        <button
          onClick={() =>
            void configsApi.generate(node.id, node.nos).then(() => openDrawer('config'))
          }
          className="flex flex-1 items-center justify-center gap-2 rounded-md bg-accent px-3 py-2 text-sm font-medium text-accent-fg transition-colors hover:bg-accent-soft"
        >
          <RefreshCw className="h-4 w-4" />
          Generate config
        </button>

        {customNos.length > 0 && (
          <button
            onClick={() => openModal('settings')}
            title="Manage custom NOS in Settings"
            className="flex items-center justify-center rounded-md border border-fg/10 bg-fg/5 px-2.5 py-2 text-fg/50 transition-colors hover:border-fg/40 hover:text-fg"
          >
            <Settings2 className="h-4 w-4" />
          </button>
        )}
      </div>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block space-y-1">
      <span className="text-[11px] font-medium text-fg/40">{label}</span>
      {children}
    </label>
  );
}

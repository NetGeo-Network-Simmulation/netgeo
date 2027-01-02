/**
 * SettingsPanel — application settings window.
 * Sections:
 *   1. General — theme, simulation defaults
 *   2. Network OS — manage built-in NOS list + add custom NOS/images
 *   3. Account — username display, sign-out
 */
import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Contrast,
  Cpu,
  KeyRound,
  LogOut,
  Moon,
  Plus,
  Sun,
  Trash2,
  Monitor,
  Package,
  Radio,
  Boxes,
  Wifi,
} from 'lucide-react';
import { useUiStore, type SettingsSection } from '@/store/uiStore';
import { useAuthStore } from '@/store/authStore';
import { useNosStore, type CustomNosEntry } from '@/store/nosStore';
import { devicePacksApi, healthApi, mapsApi, updateApi, type ApiError, type DevicePack } from '@/api/client';
import { UPDATE_PREFS_KEY } from '@/components/shell/UpdatesButton';
import { cn } from '@/lib/cn';
import { useToast } from '@/components/ui/Toast';
import { Select } from '@/components/ui/Select';
import { ConfirmDialog } from '@/components/shell/ConfirmDialog';
import { ByoiImagesPanel } from '@/components/byoi/ByoiImagesPanel';
import {
  type DistributionMode,
  applyRuntimeProfile,
  checkRemoteEngine,
  modeForEngine,
  normalizeLocalOrigin,
  normalizeRemoteOrigin,
  readRuntimeProfile,
  readsRemoteBackend,
  remoteTransport,
  remoteTransportError,
} from '@/config/runtimeProfile';
import { WslEngine } from '@/components/WslEngine';

const invalidatePackAssetRegistry = () => void import('@/lib/three/bootAssets').then((m) => m.invalidatePackAssetRegistry()); // brings three.js along

const SPEED_OPTIONS = [0.5, 1, 2, 4, 8].map((s) => ({ value: String(s), label: `${s}×` }));

const SECTIONS: { key: SettingsSection; label: string; icon: typeof Cpu }[] = [
  { key: 'general', label: 'General', icon: Monitor },
  { key: 'runtime', label: 'Runtime', icon: Wifi },
  { key: 'nos', label: 'Network OS', icon: Package },
  { key: 'devices', label: 'Device Types', icon: Radio },
  { key: 'packs', label: 'Device Packs', icon: Boxes },
  { key: 'account', label: 'Account', icon: Cpu },
];

/** Built-in NOS list (read-only display). */
const BUILTIN_NOS = [
  { key: 'forgeos', label: 'NetGeo OS', description: 'Native simulation NOS' },
  { key: 'ios', label: 'Cisco IOS', description: 'Classic IOS CLI' },
  { key: 'iosxr', label: 'Cisco IOS-XR', description: 'Service-provider grade' },
  { key: 'nxos', label: 'Cisco NX-OS', description: 'Datacenter switching' },
  { key: 'junos', label: 'Juniper JunOS', description: 'Junos platform' },
  { key: 'eos', label: 'Arista EOS', description: 'Arista Extensible OS' },
  { key: 'routeros', label: 'MikroTik RouterOS', description: 'Embedded router OS' },
  { key: 'vyos', label: 'VyOS', description: 'Open-source network OS' },
  { key: 'sros', label: 'Nokia SR-OS', description: 'Service Router OS' },
  { key: 'srl', label: 'Nokia SR Linux', description: 'SR Linux (bring your own image)' },
  { key: 'frr', label: 'FRRouting (FRR)', description: 'Free Range Routing daemon' },
  { key: 'vrp', label: 'Huawei VRP', description: 'Versatile Routing Platform' },
  { key: 'ovs', label: 'Open vSwitch (OVS)', description: 'Emulated L2 switch' },
  { key: 'bird', label: 'BIRD', description: 'Emulated routing daemon' },
];

export function SettingsPanel() {
  const settingsSection = useUiStore((state) => state.settingsSection);
  const [activeSection, setActiveSection] = useState<SettingsSection>(settingsSection);
  useEffect(() => setActiveSection(settingsSection), [settingsSection]);

  return (
    <div className="flex h-full">
      {/* Sidebar */}
      <nav className="w-40 shrink-0 border-r border-fg/10 py-3">
        {SECTIONS.map(({ key, label, icon: Icon }) => (
          <button
            key={key}
            onClick={() => setActiveSection(key)}
            className={cn(
              'flex w-full items-center gap-2.5 px-4 py-2.5 text-left text-sm transition-colors',
              activeSection === key
                ? 'bg-fg/10 font-medium text-fg'
                : 'text-fg/60 hover:bg-fg/5 hover:text-fg/85',
            )}
          >
            <Icon className="h-4 w-4 shrink-0" />
            {label}
          </button>
        ))}
      </nav>

      {/* Content */}
      <div className="ng-scroll min-h-0 flex-1 overflow-auto p-5">
        {activeSection === 'general' && <GeneralSection />}
        {activeSection === 'runtime' && <RuntimeSection />}
        {activeSection === 'nos' && <NosSection />}
        {activeSection === 'devices' && <DeviceTypesSection />}
        {activeSection === 'packs' && <DevicePacksSection />}
        {activeSection === 'account' && <AccountSection />}
      </div>
    </div>
  );
}

const RUNTIME_MODES: {
  mode: DistributionMode;
  label: string;
  description: string;
  disabled?: boolean;
}[] = [
  {
    mode: 'native-offline',
    label: '1. Native full offline',
    description: 'Local REST and socket. Install an MBTiles region to keep the map offline too.',
  },
  {
    mode: 'native-google',
    label: '2. Native + Google Maps',
    description: 'Not available yet: Google Maps API and key handling have not been implemented.',
    disabled: true,
  },
  {
    mode: 'native-remote',
    label: '3. Native + remote backend',
    description: 'This native window uses the selected server for REST and WebSocket traffic.',
  },
  {
    mode: 'headless',
    label: '4. Headless',
    description: 'Browser UI with local REST and socket; relaunch with --no-window. A separate loopback engine is optional.',
  },
  {
    mode: 'full-online',
    label: '5. Full online',
    description: 'Use the selected server for REST and WebSocket traffic, or open it in a browser.',
  },
];

function RuntimeSection() {
  const [profile, setProfile] = useState(readRuntimeProfile);
  const managedNative = Boolean(window.pywebview?.api.switch_runtime_profile);
  const [error, setError] = useState<string | null>(null);
  const [health, setHealth] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const remote = readsRemoteBackend(profile.mode);
  const normalizedOrigin = normalizeRemoteOrigin(profile.remoteOrigin);
  const local = profile.mode === 'headless';
  const normalizedLocalOrigin = profile.localOrigin?.trim() ? normalizeLocalOrigin(profile.localOrigin) : null;
  const engineOrigin = remote ? normalizedOrigin : local ? normalizedLocalOrigin : null;
  const endpoint = new URL(engineOrigin ?? window.location.origin);

  const verify = async (origin: string) => {
    setChecking(true);
    setError(null);
    setHealth(null);
    try {
      const version = await checkRemoteEngine(origin, profile.allowInsecureLan);
      setHealth(`NetGeo ${version} is reachable.`);
      return true;
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not reach the server. Check its address and CORS settings.');
      return false;
    } finally {
      setChecking(false);
    }
  };

  const apply = async () => {
    if (remote && !normalizedOrigin) {
      setError('Enter an http:// or https:// server origin before applying this mode.');
      return;
    }
    const insecure = remote && normalizedOrigin ? remoteTransportError(normalizedOrigin, profile.allowInsecureLan) : null;
    if (insecure) {
      setError(insecure);
      return;
    }
    if (local && profile.localOrigin?.trim() && !normalizedLocalOrigin) {
      setError('Enter a loopback HTTP(S) address (localhost, 127.0.0.1, or [::1]) with a port from 1 to 65535.');
      return;
    }
    setChecking(true);
    setError(null);
    try {
      await applyRuntimeProfile({ ...profile, remoteOrigin: normalizedOrigin ?? '', localOrigin: normalizedLocalOrigin ?? '' }, () => window.location.reload());
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not reach the server.');
    } finally {
      setChecking(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <SectionHeading>Distribution Runtime</SectionHeading>
        <p className="mt-1 text-xs text-fg/45">
          Choose how this client reaches NetGeo. Native mode restarts its engine lifecycle; browser mode reloads so REST and WebSocket reconnect together.
        </p>
      </div>

      <WslEngine />

      <fieldset className="space-y-2">
        <legend className="text-sm font-medium text-fg/85">Engine execution</legend>
        <p className="text-xs text-fg/45">Choose where simulation runs. REST and live WebSocket traffic use the same backend.</p>
        <div className="flex flex-wrap gap-2">
          {([
            { remote: false, label: 'Local / offline', detail: 'Same origin or headless loopback' },
            { remote: true, label: 'Remote / online', detail: 'Configured server' },
          ] as const).map((choice) => (
            <label key={choice.label} className={cn('cursor-pointer rounded-lg border px-3 py-2 text-sm', remote === choice.remote ? 'border-fg/40 bg-fg/10 text-fg' : 'border-fg/10 bg-fg/5 text-fg/70')}>
              <input type="radio" name="engine-execution" className="mr-2 accent-accent" checked={remote === choice.remote}
                onChange={() => { setProfile((current) => ({ ...current, mode: modeForEngine(current.mode, choice.remote) })); setError(null); setHealth(null); }} />
              {choice.label}<span className="ml-2 text-xs text-fg/45">{choice.detail}</span>
            </label>
          ))}
        </div>
      </fieldset>

      <div className="space-y-2">
        {RUNTIME_MODES.map((option) => {
          const selected = profile.mode === option.mode;
          const disabled = option.disabled || (managedNative && (option.mode === 'headless' || option.mode === 'full-online'));
          return (
            <button
              key={option.mode}
              type="button"
              disabled={disabled}
              onClick={() => { setProfile((current) => ({ ...current, mode: option.mode })); setError(null); setHealth(null); }}
              aria-pressed={selected}
              className={cn(
                'w-full rounded-lg border px-3 py-2.5 text-left transition-colors',
                selected
                  ? 'border-fg/40 bg-fg/10'
                  : 'border-fg/10 bg-fg/5 hover:border-fg/40',
                disabled && 'cursor-not-allowed opacity-45',
              )}
            >
              <p className="text-sm font-medium text-fg/85">{option.label}</p>
              <p className="mt-0.5 text-xs text-fg/45">{option.description}{managedNative && option.mode === 'headless' ? ' Launch with --no-window to use this mode.' : ''}{managedNative && option.mode === 'full-online' ? ' Open the server in a browser for this mode.' : ''}</p>
            </button>
          );
        })}
      </div>

      {remote && (
        <Row label="Remote server origin" description="HTTP(S) host and optional port; /api and ws(s) use this same endpoint.">
          <input
            aria-label="Remote server origin"
            type="url"
            value={profile.remoteOrigin}
            onChange={(event) => { setProfile((current) => ({ ...current, remoteOrigin: event.target.value })); setError(null); setHealth(null); }}
            placeholder="https://netgeo.example.com:8443"
            className={inputCls}
          />
        </Row>
      )}

      {remote && normalizedOrigin && remoteTransport(normalizedOrigin) === 'lan' && (
        <Row
          label="Allow insecure LAN (http://)"
          description="Warning: plain http sends your password and session token unencrypted. Enable only for a private or tailnet address you trust; https:// is strongly preferred."
        >
          <input
            type="checkbox"
            aria-label="Allow insecure LAN"
            checked={profile.allowInsecureLan === true}
            onChange={(event) => { setProfile((current) => ({ ...current, allowInsecureLan: event.target.checked })); setError(null); setHealth(null); }}
            className="h-4 w-4 accent-accent"
          />
        </Row>
      )}

      {local && (
        <Row label="Local engine origin" description="Optional. Leave blank to use this browser's origin. Only localhost, 127.0.0.1, or [::1] is allowed.">
          <input
            aria-label="Local engine origin"
            type="url"
            value={profile.localOrigin ?? ''}
            onChange={(event) => { setProfile((current) => ({ ...current, localOrigin: event.target.value })); setError(null); setHealth(null); }}
            placeholder="http://127.0.0.1:8000"
            className={inputCls}
          />
        </Row>
      )}

      <div className="rounded-lg border border-fg/10 bg-fg/5 px-4 py-3 text-xs text-fg/55">
        <p><span className="font-medium text-fg/80">Engine host: </span>{endpoint.hostname}</p>
        <p><span className="font-medium text-fg/80">Engine port: </span>{endpoint.port || (endpoint.protocol === 'https:' ? '443' : '80')}{!engineOrigin && ' (same origin)'}</p>
        <p><span className="font-medium text-fg/80">Socket target: </span>{engineOrigin ? engineOrigin.replace(/^http/, 'ws') : 'same-origin socket'}</p>
      </div>

      {remote && normalizedOrigin && remoteTransport(normalizedOrigin) === 'blocked' && (
        <p role="alert" className="text-xs text-danger">{remoteTransportError(normalizedOrigin, false)}</p>
      )}
      {engineOrigin && <p className="text-xs text-fg/45">The server must allow this app origin through CORS. A separate server may require a new login after reconnect.</p>}
      {error && <p role="alert" className="text-xs text-danger">{error}</p>}
      {health && <p role="status" className="text-xs text-fg">{health}</p>}

      <div className="flex flex-wrap gap-2">
        {(remote || local) && <button type="button" onClick={() => { if (engineOrigin) void verify(engineOrigin); }} disabled={checking || !engineOrigin}
          className="rounded-md border border-fg/10 bg-fg/5 px-3 py-1.5 text-xs text-fg/70 disabled:opacity-50">
          {checking ? 'Checking…' : 'Check connection'}
        </button>}
        <button
          type="button"
          onClick={() => { void apply(); }}
          disabled={checking}
          className="rounded-md bg-accent px-3 py-1.5 text-xs font-medium text-accent-fg transition-colors hover:bg-accent-soft"
        >
          Apply and reconnect
        </button>
        {profile.mode === 'full-online' && normalizedOrigin && (
          <button
            type="button"
            onClick={() => window.open(normalizedOrigin, '_blank', 'noopener,noreferrer')}
            className="rounded-md border border-fg/10 bg-fg/5 px-3 py-1.5 text-xs text-fg/70 transition-colors hover:border-fg/40 hover:text-fg"
          >
            Open server in browser
          </button>
        )}
      </div>
    </div>
  );
}

/* ---------- General ---------- */

function GeneralSection() {
  const { data: health } = useQuery({ queryKey: ['health'], queryFn: healthApi.get, staleTime: Infinity, retry: 0 });
  const theme = useUiStore((s) => s.theme);
  const setTheme = useUiStore((s) => s.setTheme);
  const simSpeed = useUiStore((s) => s.simSpeed);
  const setSimSpeed = useUiStore((s) => s.setSimSpeed);

  return (
    <div className="space-y-6">
      <SectionHeading>Appearance</SectionHeading>

      <Row label="Theme" description="Light, Dark, or High contrast (colour-blind friendly status colours).">
        <div className="flex flex-wrap gap-2">
          {([
            { key: 'dark', label: 'Dark', icon: Moon },
            { key: 'light', label: 'Light', icon: Sun },
            { key: 'high-contrast', label: 'High contrast', icon: Contrast },
          ] as const).map(({ key, label, icon: Icon }) => (
            <button
              key={key}
              onClick={() => setTheme(key)}
              aria-pressed={theme === key}
              className={cn(
                'flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-xs transition-colors',
                theme === key
                  ? 'border-fg/40 bg-fg/10 text-fg'
                  : 'border-fg/10 bg-fg/5 text-fg/60 hover:border-fg/20 hover:text-fg/85',
              )}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
          ))}
        </div>
      </Row>

      <SectionHeading>Simulation</SectionHeading>

      <Row label="Default speed" description="Simulation speed multiplier applied on play.">
        <Select
          aria-label="Default simulation speed"
          value={String(simSpeed)}
          onChange={(v) => setSimSpeed(Number(v))}
          options={SPEED_OPTIONS}
          className="w-24"
        />
      </Row>

      <SectionHeading>Offline Map</SectionHeading>
      <OfflineMapSection />

      <SectionHeading>About</SectionHeading>
      <AutoUpdateCheckRow />
      <div className="rounded-lg border border-fg/10 bg-fg/5 px-4 py-3 text-sm text-fg/60">
        <p className="font-medium text-fg/80">NetGeo v{health?.version ?? __APP_VERSION__}</p>
        <p className="mt-0.5 text-xs">
          Network Simulation, Planning, GIS Digital-Twin, AI — React + FastAPI
        </p>
      </div>
    </div>
  );
}

/** Pack size line: devices, else "Parts only" for module/FRU packs (RC8 M20). A pack with neither is hidden by the caller. */
export const packCounts = (p: Pick<DevicePack, 'device_count' | 'module_count'>) =>
  p.device_count > 0 ? `${p.device_count} device${p.device_count !== 1 ? 's' : ''}` : `Parts only \u00b7 ${p.module_count ?? 0} parts`;

/** Opt-in for background update checks (off by default; "Check now" lives in the Updates menu). */
function AutoUpdateCheckRow() {
  const queryClient = useQueryClient();
  const { data } = useQuery({ queryKey: UPDATE_PREFS_KEY, queryFn: updateApi.settings });
  const save = useMutation({
    mutationFn: (on: boolean) => updateApi.setSettings(on),
    onSuccess: (next) => queryClient.setQueryData(UPDATE_PREFS_KEY, next),
  });
  return (
    <Row
      label="Check for updates automatically"
      description="Off by default. When on, NetGeo asks GitHub for new releases on open and once a day. Otherwise it contacts GitHub only when you press Check now."
    >
      <input
        type="checkbox"
        aria-label="Check for updates automatically"
        checked={data?.auto_check === true}
        disabled={!data || save.isPending}
        onChange={(e) => save.mutate(e.target.checked)}
        className="h-4 w-4 accent-accent"
      />
    </Row>
  );
}

/** Change the map source later — the same choice offered once during
 *  first-run setup (FirstRunMapSetup), reachable here afterward so skipping
 *  it there is never a one-way door. */
function OfflineMapSection() {
  const queryClient = useQueryClient();
  const statusQ = useQuery({ queryKey: ['maps-status'], queryFn: mapsApi.status });
  const [url, setUrl] = useState('');
  const [error, setError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const invalidate = () => queryClient.invalidateQueries({ queryKey: ['maps-status'] });
  const onError = (err: unknown, fallback: string) =>
    setError((err as ApiError)?.message || fallback);

  const uploadMutation = useMutation({
    mutationFn: (file: File) => mapsApi.uploadOfflineMap(file),
    onSuccess: () => { setError(null); invalidate(); },
    onError: (err) => onError(err, 'Could not install that file.'),
  });
  const urlMutation = useMutation({
    mutationFn: (u: string) => mapsApi.installOfflineMapFromUrl(u),
    onSuccess: () => { setError(null); setUrl(''); invalidate(); },
    onError: (err) => onError(err, 'Download failed.'),
  });
  const removeMutation = useMutation({
    mutationFn: () => mapsApi.removeOfflineMap(),
    onSuccess: () => { setError(null); invalidate(); },
    onError: (err) => onError(err, 'Could not remove the offline file.'),
  });

  const status = statusQ.data;
  const busy = uploadMutation.isPending || urlMutation.isPending || removeMutation.isPending;

  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-fg/10 bg-fg/5 px-4 py-3 text-sm">
        {status?.available ? (
          <>
            <p className="font-medium text-fg/80">
              Offline file installed{status.region ? `: ${status.region}` : ''}
            </p>
            <p className="mt-0.5 text-xs text-fg/40">
              The map is served from this file instead of the internet.
            </p>
          </>
        ) : (
          <p className="text-fg/60">Using the online map (default). No offline file installed.</p>
        )}
      </div>

      {error && (
        <p className="rounded-md border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">
          {error}
        </p>
      )}

      <input
        ref={fileInputRef}
        type="file"
        accept=".mbtiles"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) uploadMutation.mutate(file);
          e.target.value = '';
        }}
      />
      <div className="flex flex-wrap gap-2">
        <button
          onClick={() => fileInputRef.current?.click()}
          disabled={busy}
          className="rounded-md border border-fg/10 bg-fg/5 px-3 py-1.5 text-xs text-fg/70 transition-colors hover:border-fg/40 hover:text-fg disabled:cursor-not-allowed disabled:opacity-50"
        >
          {uploadMutation.isPending ? 'Installing…' : 'Upload .mbtiles file…'}
        </button>
        {status?.available && (
          <button
            onClick={() => removeMutation.mutate()}
            disabled={busy}
            className="rounded-md border border-fg/10 bg-fg/5 px-3 py-1.5 text-xs text-fg/50 transition-colors hover:border-danger/40 hover:text-danger disabled:cursor-not-allowed disabled:opacity-50"
          >
            {removeMutation.isPending ? 'Removing…' : 'Use online map instead'}
          </button>
        )}
      </div>

      <div className="flex gap-2">
        <input
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder="https://example.com/region.mbtiles"
          className={inputCls}
        />
        <button
          onClick={() => urlMutation.mutate(url.trim())}
          disabled={busy || !url.trim()}
          className={cn(
            'shrink-0 rounded-md px-3 py-1.5 text-xs font-medium text-accent-fg transition-colors',
            busy || !url.trim() ? 'cursor-not-allowed bg-accent/40' : 'bg-accent hover:bg-accent-soft',
          )}
        >
          {urlMutation.isPending ? 'Downloading…' : 'Install from URL'}
        </button>
      </div>
    </div>
  );
}

/* ---------- Network OS ---------- */

function NosSection() {
  const { customNos, addNos, removeNos } = useNosStore();
  const [showForm, setShowForm] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState<CustomNosEntry | null>(null);

  const [formKey, setFormKey] = useState('');
  const [formLabel, setFormLabel] = useState('');
  const [formImage, setFormImage] = useState('');
  const [formDesc, setFormDesc] = useState('');

  const handleAdd = () => {
    if (!formLabel.trim()) return;
    addNos({
      key: formKey.trim() || undefined,
      label: formLabel.trim(),
      dockerImage: formImage.trim() || undefined,
      description: formDesc.trim() || undefined,
    });
    setFormKey('');
    setFormLabel('');
    setFormImage('');
    setFormDesc('');
    setShowForm(false);
  };

  return (
    <div className="space-y-6">
      <ByoiImagesPanel />

      <SectionHeading>Built-in Network Operating Systems</SectionHeading>
      <p className="text-xs text-fg/45">
        These NOS entries are built into NetGeo and cannot be removed.
      </p>

      <div className="space-y-1.5">
        {BUILTIN_NOS.map((n) => (
          <div
            key={n.key}
            className="flex items-center justify-between rounded-md border border-fg/8 bg-fg/5 px-3 py-2"
          >
            <div>
              <p className="text-sm font-medium text-fg/85">{n.label}</p>
              <p className="text-xs text-fg/40">{n.description}</p>
            </div>
            <span className="rounded bg-fg/8 px-1.5 py-0.5 font-mono text-[10px] text-fg/50">
              {n.key}
            </span>
          </div>
        ))}
      </div>

      <div className="flex items-center justify-between">
        <SectionHeading>Custom Network OS</SectionHeading>
        <button
          onClick={() => setShowForm((v) => !v)}
          className="flex items-center gap-1.5 rounded-md border border-fg/10 bg-fg/5 px-3 py-1.5 text-xs text-fg/70 transition-colors hover:border-fg/40 hover:text-fg"
        >
          <Plus className="h-3.5 w-3.5" />
          Add NOS
        </button>
      </div>

      {/* Add form */}
      {showForm && (
        <div className="space-y-3 rounded-lg border border-fg/25 bg-fg/5 p-4">
          <h3 className="text-sm font-medium text-fg/80">New Network OS</h3>
          <div className="grid grid-cols-2 gap-3">
            <FormField label="Label *" hint="e.g. OpenWRT 23.05">
              <input
                value={formLabel}
                onChange={(e) => setFormLabel(e.target.value)}
                placeholder="OpenWRT 23.05"
                className={inputCls}
              />
            </FormField>
            <FormField label="Key (slug)" hint="Auto-generated if blank">
              <input
                value={formKey}
                onChange={(e) => setFormKey(e.target.value)}
                placeholder="openwrt-23"
                className={inputCls}
              />
            </FormField>
          </div>
          <FormField label="Docker image / ISO" hint="Optional — used by the emulation engine">
            <input
              value={formImage}
              onChange={(e) => setFormImage(e.target.value)}
              placeholder="openwrt/openwrt:23.05"
              className={inputCls}
            />
          </FormField>
          <FormField label="Description" hint="Short note shown in dropdowns">
            <input
              value={formDesc}
              onChange={(e) => setFormDesc(e.target.value)}
              placeholder="Embedded Linux router OS"
              className={inputCls}
            />
          </FormField>
          <div className="flex justify-end gap-2 pt-1">
            <button
              onClick={() => setShowForm(false)}
              className="rounded-md px-3 py-1.5 text-sm text-fg/50 hover:text-fg/80"
            >
              Cancel
            </button>
            <button
              onClick={handleAdd}
              disabled={!formLabel.trim()}
              className={cn(
                'rounded-md px-4 py-1.5 text-sm font-medium text-accent-fg transition-colors',
                formLabel.trim()
                  ? 'bg-accent hover:bg-accent-soft'
                  : 'cursor-not-allowed bg-accent/40',
              )}
            >
              Add
            </button>
          </div>
        </div>
      )}

      {customNos.length === 0 ? (
        <p className="rounded-md border border-dashed border-fg/10 p-4 text-center text-xs text-fg/35">
          No custom NOS entries yet. Click "Add NOS" to define one.
        </p>
      ) : (
        <div className="space-y-1.5">
          {customNos.map((entry) => (
            <CustomNosRow key={entry.key} entry={entry} onRemove={() => setConfirmRemove(entry)} />
          ))}
        </div>
      )}

      {confirmRemove && (
        <ConfirmDialog
          title={`Remove "${confirmRemove.label}"?`}
          message="This custom NOS definition will be deleted. This can't be undone."
          confirmLabel="Remove"
          danger
          onConfirm={() => {
            removeNos(confirmRemove.key);
            setConfirmRemove(null);
          }}
          onCancel={() => setConfirmRemove(null)}
        />
      )}
    </div>
  );
}

function CustomNosRow({ entry, onRemove }: { entry: CustomNosEntry; onRemove: () => void }) {
  return (
    <div className="flex items-start justify-between rounded-md border border-fg/10 bg-fg/5 px-3 py-2">
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <p className="text-sm font-medium text-fg/85">{entry.label}</p>
          <span className="rounded bg-fg/10 px-1.5 py-0.5 font-mono text-[10px] text-fg">
            {entry.key}
          </span>
        </div>
        {entry.description && (
          <p className="mt-0.5 text-xs text-fg/40">{entry.description}</p>
        )}
        {entry.dockerImage && (
          <p className="mt-0.5 font-mono text-[10px] text-fg/30">{entry.dockerImage}</p>
        )}
      </div>
      <button
        onClick={onRemove}
        aria-label={`Remove ${entry.label}`}
        className="ml-2 mt-0.5 shrink-0 rounded p-1 text-fg/30 transition-colors hover:bg-danger/15 hover:text-danger"
      >
        <Trash2 className="h-3.5 w-3.5" />
      </button>
    </div>
  );
}

/* ---------- Device Types (Map mode) ---------- */

interface CustomDeviceType {
  id: string;
  name: string;
  kind: 'iso' | 'docker' | 'manual';
  source: string;      // Docker image name or ISO path
  description?: string;
  createdAt: string;
}

const DEVICE_TYPES_KEY = 'netgeo.deviceTypes';

function loadDeviceTypes(): CustomDeviceType[] {
  try {
    const raw = localStorage.getItem(DEVICE_TYPES_KEY);
    return raw ? (JSON.parse(raw) as CustomDeviceType[]) : [];
  } catch {
    return [];
  }
}

function saveDeviceTypes(list: CustomDeviceType[]): void {
  localStorage.setItem(DEVICE_TYPES_KEY, JSON.stringify(list));
}

function DeviceTypesSection() {
  const [types, setTypes] = useState<CustomDeviceType[]>(loadDeviceTypes);
  const [showForm, setShowForm] = useState(false);
  const [kind, setKind] = useState<CustomDeviceType['kind']>('docker');
  const [name, setName] = useState('');
  const [source, setSource] = useState('');
  const [desc, setDesc] = useState('');

  const add = () => {
    if (!name.trim()) return;
    const entry: CustomDeviceType = {
      id: `dt-${Date.now()}`,
      name: name.trim(),
      kind,
      source: source.trim(),
      description: desc.trim() || undefined,
      createdAt: new Date().toISOString(),
    };
    const updated = [...types, entry];
    setTypes(updated);
    saveDeviceTypes(updated);
    setName(''); setSource(''); setDesc('');
    setShowForm(false);
  };

  const remove = (id: string) => {
    const updated = types.filter((t) => t.id !== id);
    setTypes(updated);
    saveDeviceTypes(updated);
  };

  const kindMeta: Record<CustomDeviceType['kind'], { label: string; placeholder: string; hint: string }> = {
    docker: {
      label: 'Docker Image',
      placeholder: 'vyos/vyos:1.4-rolling-202401',
      hint: 'Any Docker Hub or private registry image',
    },
    iso: {
      label: 'ISO / Appliance Path',
      placeholder: '/opt/images/mikrotik-chr-7.12.img',
      hint: 'Path to qcow2 / ISO / vmdk on the server',
    },
    manual: {
      label: 'Identifier (optional)',
      placeholder: 'custom-device-v1',
      hint: 'Manual entry — no image required',
    },
  };

  return (
    <div className="space-y-5">
      <SectionHeading>Custom Device Types</SectionHeading>
      <p className="text-xs text-fg/45">
        Register network device types for use in map-mode emulation. Sources can be
        Docker images, local appliance images (ISO / qcow2), or manual entries.
      </p>

      <div className="flex items-center justify-between">
        <span className="text-xs text-fg/50">{types.length} custom type{types.length !== 1 ? 's' : ''}</span>
        <button
          onClick={() => setShowForm((v) => !v)}
          className="flex items-center gap-1.5 rounded-md border border-fg/10 bg-fg/5 px-3 py-1.5 text-xs text-fg/70 transition-colors hover:border-fg/40 hover:text-fg"
        >
          <Plus className="h-3.5 w-3.5" />
          Add Device Type
        </button>
      </div>

      {showForm && (
        <div className="space-y-3 rounded-lg border border-fg/25 bg-fg/5 p-4">
          <h3 className="text-sm font-medium text-fg/80">New Device Type</h3>

          {/* Kind selector */}
          <div className="flex rounded-md border border-fg/10 bg-recess/20 p-0.5">
            {(['docker', 'iso', 'manual'] as const).map((k) => (
              <button
                key={k}
                onClick={() => setKind(k)}
                className={cn(
                  'flex-1 rounded px-2 py-1 text-xs capitalize transition-colors',
                  kind === k
                    ? 'text-fg'
                    : 'text-fg/50 hover:text-fg/80',
                )}
                style={kind === k ? { background: 'rgb(var(--ng-fg-rgb) / 0.15)', color: 'rgb(var(--ng-fg-rgb))' } : undefined}
              >
                {k}
              </button>
            ))}
          </div>

          <FormField label="Name *">
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. VyOS 1.4 Router"
              className={inputCls}
            />
          </FormField>

          <FormField label={kindMeta[kind].label} hint={kindMeta[kind].hint}>
            <input
              value={source}
              onChange={(e) => setSource(e.target.value)}
              placeholder={kindMeta[kind].placeholder}
              className={inputCls}
            />
          </FormField>

          <FormField label="Description (optional)">
            <input
              value={desc}
              onChange={(e) => setDesc(e.target.value)}
              placeholder="Short description…"
              className={inputCls}
            />
          </FormField>

          <div className="flex justify-end gap-2 pt-1">
            <button
              onClick={() => setShowForm(false)}
              className="rounded-md px-3 py-1.5 text-sm text-fg/50 hover:text-fg/80"
            >
              Cancel
            </button>
            <button
              onClick={add}
              disabled={!name.trim()}
              className={cn(
                'rounded-md px-4 py-1.5 text-sm font-medium text-fg transition-colors',
                name.trim() ? 'bg-accent hover:bg-accent-soft' : 'cursor-not-allowed bg-accent/40',
              )}
            >
              Add
            </button>
          </div>
        </div>
      )}

      {types.length === 0 ? (
        <p className="rounded-md border border-dashed border-fg/10 p-4 text-center text-xs text-fg/35">
          No custom device types yet.
        </p>
      ) : (
        <div className="space-y-1.5">
          {types.map((t) => (
            <div
              key={t.id}
              className="flex items-start justify-between rounded-md border border-fg/10 bg-fg/5 px-3 py-2"
            >
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <p className="text-sm font-medium text-fg/85">{t.name}</p>
                  <span
                    className="rounded px-1.5 py-0.5 text-[10px] capitalize"
                    style={{ background: 'rgb(var(--ng-fg-rgb) / 0.12)', color: 'rgb(var(--ng-fg-rgb))' }}
                  >
                    {t.kind}
                  </span>
                </div>
                {t.description && (
                  <p className="mt-0.5 text-xs text-fg/40">{t.description}</p>
                )}
                {t.source && (
                  <p className="mt-0.5 font-mono text-[10px] text-fg/30 truncate">{t.source}</p>
                )}
              </div>
              <button
                onClick={() => remove(t.id)}
                aria-label={`Remove ${t.name}`}
                className="ml-2 shrink-0 rounded p-1 text-fg/30 hover:bg-danger/15 hover:text-danger"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      )}

      <SectionHeading>Built-in Wireless Device Templates</SectionHeading>
      <p className="text-xs text-fg/45">
        Default device types available in map mode. These cannot be removed.
      </p>
      {[
        { name: 'Access Point (Generic)', desc: 'Wi-Fi AP — 5 GHz, 20 dBm, 500 m range' },
        { name: 'CPE / Client Device', desc: 'Customer Premises Equipment — auto-links to nearest AP' },
        { name: 'Backhaul Tower', desc: 'Long-range tower — 5 GHz, 27 dBm, 2 km range' },
      ].map((t) => (
        <div
          key={t.name}
          className="flex items-center justify-between rounded-md border border-fg/8 bg-fg/5 px-3 py-2"
        >
          <div>
            <p className="text-sm font-medium text-fg/75">{t.name}</p>
            <p className="text-xs text-fg/35">{t.desc}</p>
          </div>
          <span className="rounded bg-fg/8 px-1.5 py-0.5 text-[10px] text-fg/40">built-in</span>
        </div>
      ))}
    </div>
  );
}

/* ---------- Device Library Packs (NG-DL-02) ---------- */

/** The native file picker and a slow install must not dismiss Settings (QA RC4 F19): the scrim ignores
 *  click-outside closes until this time. Escape and the X button still close. */
let keepOpenUntil = 0;
export const settingsKeepsOpen = (): boolean => Date.now() < keepOpenUntil;
const holdSettingsOpen = (ms: number): void => { keepOpenUntil = Date.now() + ms; };

function DevicePacksSection() {
  const qc = useQueryClient();
  const toast = useToast();
  const { data: packs, isLoading, isError } = useQuery({
    queryKey: ['device-packs'],
    queryFn: devicePacksApi.list,
  });
  const [toggleError, setToggleError] = useState<string | null>(null);
  const [installFile, setInstallFile] = useState<File | null>(null);
  const packFileRef = useRef<HTMLInputElement>(null);

  const toggle = useMutation({
    mutationFn: (pack: DevicePack) =>
      pack.enabled ? devicePacksApi.disable(pack.id) : devicePacksApi.enable(pack.id),
    onSuccess: (_d, pack) => {
      toast.info(pack.enabled
        ? `Disabled "${pack.name}". Its devices are hidden from the palette; devices already placed stay on the canvas.`
        : `Enabled "${pack.name}". Its devices now appear in the device palette.`);
      invalidatePackAssetRegistry();
      setToggleError(null);
      qc.invalidateQueries({ queryKey: ['device-packs'] });
      qc.invalidateQueries({ queryKey: ['device-types'] });
    },
    onError: (e, pack) => {
      console.error('Failed to toggle device pack', pack.id, e);
      setToggleError(`Could not ${pack.enabled ? 'disable' : 'enable'} "${pack.name}". Try again.`);
    },
  });
  const install = useMutation({
    mutationFn: (file: File) => { holdSettingsOpen(30_000); return devicePacksApi.install(file); },
    onSettled: () => holdSettingsOpen(2_000),
    onSuccess: (pack) => {
      toast.success(`Installed "${pack.name}". It is disabled until you enable it below.`);
      invalidatePackAssetRegistry();
      setInstallFile(null);
      setToggleError(null);
      qc.invalidateQueries({ queryKey: ['device-packs'] });
      qc.invalidateQueries({ queryKey: ['device-types'] });
    },
    onError: (e: ApiError) => {
      setToggleError(e.message || 'Pack installation failed.');
      toast.error(e.message || 'Pack installation failed.');
    },
  });
  const [confirmPack, setConfirmPack] = useState<{ id: string; name: string } | null>(null);
  const uninstall = useMutation({
    mutationFn: devicePacksApi.uninstall,
    onSuccess: () => {
      invalidatePackAssetRegistry();
      setToggleError(null);
      qc.invalidateQueries({ queryKey: ['device-packs'] });
      qc.invalidateQueries({ queryKey: ['device-types'] });
    },
    onError: (e: ApiError) => setToggleError(e.message || 'Pack removal failed.'),
  });

  return (
    <div className="space-y-6">
      <SectionHeading>Device Library Packs</SectionHeading>
      <p className="text-xs text-fg/45">
        Brand device packs add vendor-specific models (Huawei, ZTE, Nokia, …) to the
        device catalog. Disabled packs are never parsed, so only enable the brands
        relevant to the project you're working on — this keeps the catalog fast.
      </p>
      <div className="flex items-center gap-2">
        <input ref={packFileRef} aria-label="Device pack archive" type="file" accept=".ngpack,.zip" onClick={() => { holdSettingsOpen(30_000); window.addEventListener('focus', () => holdSettingsOpen(1_500), { once: true }); }} onChange={(e) => { holdSettingsOpen(2_000); setInstallFile(e.target.files?.[0] ?? null); }} className="hidden" />
        <button type="button" onClick={() => packFileRef.current?.click()} className="min-h-7 rounded-md border border-fg/20 bg-fg/5 px-3 py-1.5 text-xs text-fg/80 hover:bg-fg/10">Choose pack (.ngpack)…</button>
        {installFile && <span className="max-w-[16rem] truncate text-xs text-fg/60">{installFile.name}</span>}
        <button type="button" disabled={!installFile || install.isPending} onClick={() => installFile && install.mutate(installFile)} className="rounded-md border border-fg/20 px-3 py-1.5 text-xs text-fg/80 disabled:opacity-50">Install pack</button>
      </div>

      {isLoading && <p className="text-xs text-fg/40">Loading packs…</p>}
      {isError && (
        <p className="rounded-md border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">
          Failed to load device packs.
        </p>
      )}
      {toggleError && (
        <p className="rounded-md border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">
          {toggleError}
        </p>
      )}

      {packs && packs.length === 0 && (
        <p className="rounded-md border border-dashed border-fg/10 p-4 text-center text-xs text-fg/35">
          No device packs installed yet.
        </p>
      )}

      {packs && packs.length > 0 && (
        <div className="space-y-1.5">
          {packs.filter((p) => p.device_count > 0 || (p.module_count ?? 0) > 0).map((p) => (
            <div
              key={p.id}
              className="flex items-center justify-between rounded-md border border-fg/10 bg-fg/5 px-3 py-2"
            >
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <p className="text-sm font-medium text-fg/85">{p.name}</p>
                  <span className="rounded bg-fg/8 px-1.5 py-0.5 font-mono text-[10px] text-fg/50">
                    {p.id}
                  </span>
                </div>
                <p className="mt-0.5 text-xs text-fg/40">
                  {packCounts(p)}, v{p.version}
                </p>
                {p.summary && <p className="text-[11px] text-fg/55">{p.summary}</p>}
                <details className="text-[11px] text-fg/45">
                  <summary className="cursor-pointer">Sources and rights</summary>
                  {p.provenance?.map((entry, i) => <p key={`source-${i}`}>Source: {entry.source}{entry.note ? `, ${entry.note}` : ''}</p>)}
                  {p.licenses?.map((entry, i) => <p key={`license-${i}`}>License: {entry.name}{entry.scope ? `, ${entry.scope}` : ''}</p>)}
                  {p.rights_note && <p>Rights: {p.rights_note}</p>}
                </details>
              </div>
              {p.removable && <button type="button" disabled={uninstall.isPending} onClick={() => setConfirmPack({ id: p.id, name: p.name })} className="mr-2 rounded-md border border-danger/30 px-2 py-1.5 text-xs text-danger">Uninstall</button>}
              <button
                type="button"
                role="switch"
                aria-checked={p.enabled}
                aria-label={`${p.name}: ${p.enabled ? 'enabled' : 'disabled'}`}
                title={p.enabled ? 'Enabled. Click to disable.' : 'Disabled. Click to enable.'}
                onClick={() => toggle.mutate(p)}
                disabled={toggle.isPending}
                className="flex shrink-0 items-center gap-2 rounded-md px-1.5 py-1 text-xs font-medium text-fg/80 transition-colors hover:bg-fg/8 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fg/60 disabled:opacity-50"
              >
                <span aria-hidden className={cn('relative h-4 w-7 rounded-full border transition-colors', p.enabled ? 'border-fg/50 bg-fg/40' : 'border-fg/20 bg-fg/8')}>
                  <span className={cn('absolute top-0.5 size-3 rounded-full bg-fg transition-all', p.enabled ? 'left-3.5' : 'left-0.5 opacity-50')} />
                </span>
                {p.enabled ? 'Enabled' : 'Disabled'}
              </button>
            </div>
          ))}
        </div>
      )}
      {confirmPack && (
        <ConfirmDialog
          title="Uninstall device pack"
          message={`Uninstall ${confirmPack.name}? Its devices are removed from the library.`}
          confirmLabel="Uninstall"
          danger
          onConfirm={() => { uninstall.mutate(confirmPack.id); setConfirmPack(null); }}
          onCancel={() => setConfirmPack(null)}
        />
      )}
    </div>
  );
}

/* ---------- Account ---------- */

function AccountSection() {
  const username = useAuthStore((s) => s.username);
  const logout = useAuthStore((s) => s.logout);

  return (
    <div className="space-y-6">
      <SectionHeading>Signed-in account</SectionHeading>

      <div className="flex items-center gap-4 rounded-lg border border-fg/10 bg-fg/5 px-4 py-3">
        <div className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-fg/10 text-lg font-semibold text-fg">
          {username?.[0]?.toUpperCase() ?? '?'}
        </div>
        <div>
          <p className="font-medium text-fg/90">{username}</p>
          <p className="text-xs text-fg/40">Local account</p>
        </div>
      </div>

      <ChangePasswordForm />

      <button
        onClick={logout}
        className="flex items-center gap-2 rounded-md border border-danger/30 bg-danger/10 px-4 py-2.5 text-sm text-danger transition-colors hover:bg-danger/20"
      >
        <LogOut className="h-4 w-4" />
        Sign out
      </button>
    </div>
  );
}

const MIN_PASSWORD_LENGTH = 8;

function ChangePasswordForm() {
  const changePassword = useAuthStore((s) => s.changePassword);

  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);

  const tooShort = newPassword.length > 0 && newPassword.length < MIN_PASSWORD_LENGTH;
  const mismatch = confirmPassword.length > 0 && newPassword !== confirmPassword;
  const disabled =
    saving ||
    !currentPassword ||
    newPassword.length < MIN_PASSWORD_LENGTH ||
    newPassword !== confirmPassword;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (disabled) return;
    setSaving(true);
    setError(null);
    setSuccess(false);
    const err = await changePassword(currentPassword, newPassword);
    setSaving(false);
    if (err) {
      setError(err);
      return;
    }
    setSuccess(true);
    setCurrentPassword('');
    setNewPassword('');
    setConfirmPassword('');
  };

  return (
    <div className="space-y-3">
      <SectionHeading>Change password</SectionHeading>
      <form
        onSubmit={handleSubmit}
        className="space-y-3 rounded-lg border border-fg/10 bg-fg/5 px-4 py-4"
      >
        <input
          type="password"
          autoComplete="current-password"
          value={currentPassword}
          onChange={(e) => { setCurrentPassword(e.target.value); setError(null); setSuccess(false); }}
          placeholder="Current password"
          className={inputCls}
        />
        <input
          type="password"
          autoComplete="new-password"
          value={newPassword}
          onChange={(e) => { setNewPassword(e.target.value); setError(null); setSuccess(false); }}
          placeholder={`New password (min. ${MIN_PASSWORD_LENGTH} characters)`}
          className={inputCls}
        />
        <input
          type="password"
          autoComplete="new-password"
          value={confirmPassword}
          onChange={(e) => { setConfirmPassword(e.target.value); setError(null); setSuccess(false); }}
          placeholder="Confirm new password"
          className={inputCls}
        />

        {tooShort && (
          <p className="text-xs text-danger">
            New password must be at least {MIN_PASSWORD_LENGTH} characters.
          </p>
        )}
        {mismatch && <p className="text-xs text-danger">Passwords do not match.</p>}
        {error && (
          <p className="rounded-md border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">
            {error}
          </p>
        )}
        {success && (
          <p className="rounded-md border border-success/30 bg-success/10 px-3 py-2 text-xs text-success">
            Password updated.
          </p>
        )}

        <button
          type="submit"
          disabled={disabled}
          className={cn(
            'flex items-center gap-2 rounded-md px-4 py-2 text-sm font-medium text-accent-fg transition-all',
            disabled
              ? 'cursor-not-allowed bg-accent/40'
              : 'bg-accent hover:bg-accent-soft active:scale-[0.98]',
          )}
        >
          {saving ? (
            <span className="h-4 w-4 animate-spin rounded-full border-2 border-fg/30 border-t-fg" />
          ) : (
            <KeyRound className="h-4 w-4" />
          )}
          {saving ? 'Updating…' : 'Update password'}
        </button>
      </form>
    </div>
  );
}

/* ---------- Shared helpers ---------- */

const inputCls =
  'w-full rounded-md border border-fg/10 bg-recess/25 px-3 py-1.5 text-sm text-fg/90 outline-none transition-colors focus:border-fg/50 placeholder:text-fg/25';

function SectionHeading({ children }: { children: React.ReactNode }) {
  return (
    <h3 className="text-[11px] font-medium text-fg/45">{children}</h3>
  );
}

function Row({
  label,
  description,
  children,
}: {
  label: string;
  description?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex items-start justify-between gap-4">
      <div className="min-w-0">
        <p className="text-sm text-fg/80">{label}</p>
        {description && <p className="mt-0.5 text-xs text-fg/40">{description}</p>}
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  );
}

function FormField({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="space-y-1">
      <label className="block text-[11px] font-medium text-fg/45">
        {label}
      </label>
      {children}
      {hint && <p className="text-[10px] text-fg/30">{hint}</p>}
    </div>
  );
}

/**
 * DeviceLibraryModal — look a device up (3D, size, ports, power), then add it to the topology; opened from the topology
 * toolbar, the Add device dialog, Physical Plant and the command palette.
 *
 * Surfaces the backend device-type registry (`/api/device-types`) and lets the
 * operator extend it three ways, UISP/EVE-NG style:
 *   1. Upload an appliance image (ISO/qcow2/img) → POST /api/device-types/upload
 *   2. Register a Docker image by name           → POST /api/device-types
 *   3. Enter a fully custom device manually      → POST /api/device-types
 *
 * Built-in types are read-only; custom types can be deleted. All network calls
 * surface first-class loading / error / empty states.
 */
import { Fragment, lazy, Suspense, useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Boxes, Container, UploadCloud, Plus, X, Loader2,
  AlertTriangle, CheckCircle2, type LucideIcon,
} from 'lucide-react';
import {
  deviceTypesApi,
  type ApiError,
  type DeviceType,
} from '@/api/client';
import { useUiStore } from '@/store/uiStore';
import { placePackDevice } from '@/lib/placeDevice';
import { Select } from '@/components/ui/Select';
import { cn } from '@/lib/cn';
import { zc } from '@/theme/z';

const DeviceLibraryBrowser = lazy(() => import('@/components/library/DeviceLibraryBrowser').then((m) => ({ default: m.DeviceLibraryBrowser }))); // its preview brings three.js along

type Tab = 'library' | 'upload' | 'docker' | 'manual';

/* -------------------------------------------------------------------------- */
/* Modal                                                                       */
/* -------------------------------------------------------------------------- */
export function DeviceLibraryModal() {
  const close = () => useUiStore.getState().closeModal();
  const [tab, setTab] = useState<Tab>('library');
  const qc = useQueryClient();

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => event.key === 'Escape' && close();
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, []);

  const { data: types, isLoading, isError, error } = useQuery({
    queryKey: ['device-types'],
    queryFn: deviceTypesApi.list,
    staleTime: 30_000,
  });

  /** Puts the device in the middle of the topology and shows it there. */
  const add = (type: DeviceType) => {
    const { projectId, setViewMode } = useUiStore.getState();
    if (!projectId) return;
    setViewMode('topology');
    placePackDevice(projectId, type);
    close();
  };
  const invalidate = () => qc.invalidateQueries({ queryKey: ['device-types'] });

  const TABS: { key: Tab; label: string; icon: LucideIcon }[] = [
    { key: 'library', label: 'Browse devices', icon: Boxes },
    { key: 'upload', label: 'From a disk image', icon: UploadCloud },
    { key: 'docker', label: 'From a Docker image', icon: Container },
    { key: 'manual', label: 'By hand', icon: Plus },
  ];

  return (
    <div
      className={cn('fixed inset-0 flex items-center justify-center bg-recess/60 p-4 backdrop-blur-sm animate-fade-in', zc.modal)}
      onClick={(e) => e.target === e.currentTarget && close()}
      role="dialog"
      aria-modal="true"
      aria-label="Device library"
    >
      <div className="glass-strong relative flex h-[min(82vh,780px)] w-full max-w-6xl flex-col overflow-hidden rounded-2xl border border-fg/15 shadow-glass-lg animate-scale-in">
        {/* Header */}
        <div className="flex items-center gap-3 border-b border-fg/10 px-6 py-4">
          <div className="grid h-9 w-9 place-items-center rounded-lg bg-fg/10 text-fg">
            <Boxes className="h-5 w-5" />
          </div>
          <div className="flex-1">
            <h2 className="text-base font-semibold text-fg">Device library</h2>
            <p className="text-xs text-fg/45">
              Pick a device, check its look, size, ports and power, then add it to your topology.
            </p>
          </div>
          <button
            onClick={close}
            aria-label="Close device library"
            className="grid h-7 w-7 place-items-center rounded-md text-fg/40 hover:bg-fg/10 hover:text-fg"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Tabs */}
        <div className="flex gap-1 border-b border-fg/10 px-4 pt-3">
          {TABS.map(({ key, label, icon: Icon }) => (
            <Fragment key={key}>
            {key === 'upload' && <span className="ml-3 self-center border-l border-fg/10 pl-3 pr-1 text-[11px] text-fg/45">Add your own:</span>}
            <button
              onClick={() => setTab(key)}
              className={cn(
                'flex items-center gap-1.5 rounded-t-lg px-3 py-2 text-xs font-medium transition-colors',
                tab === key
                  ? 'bg-fg/10 text-fg'
                  : 'text-fg/45 hover:text-fg/80',
              )}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
            </Fragment>
          ))}
        </div>

        {/* Body */}
        <div className={cn('ng-scroll min-h-[280px] flex-1', tab === 'library' ? 'overflow-hidden p-4' : 'overflow-auto p-6')}>
          {tab === 'library' && (
            <Suspense>
              <DeviceLibraryBrowser
                types={types}
                isLoading={isLoading}
                isError={isError}
                error={error as ApiError | null}
                onChanged={invalidate}
                onAdd={add}
              />
            </Suspense>
          )}
          {tab === 'upload' && <UploadIsoForm onDone={invalidate} />}
          {tab === 'docker' && <DockerForm onDone={invalidate} />}
          {tab === 'manual' && <ManualForm onDone={invalidate} />}
        </div>
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Upload ISO form                                                             */
/* -------------------------------------------------------------------------- */
function UploadIsoForm({ onDone }: { onDone: () => void }) {
  const fileRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState('');
  const [pct, setPct] = useState(0);

  const upload = useMutation({
    mutationFn: () =>
      deviceTypesApi.uploadImage(file!, { name: name.trim() || undefined, onProgress: setPct }),
    onSuccess: () => {
      onDone();
      setFile(null);
      setName('');
      setPct(0);
      if (fileRef.current) fileRef.current.value = '';
    },
  });

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (file) upload.mutate();
      }}
    >
      <p className="text-xs leading-relaxed text-fg/50">
        Upload an appliance image (<code className="text-fg/70">.iso</code>,{' '}
        <code className="text-fg/70">.qcow2</code>, <code className="text-fg/70">.img</code>)
        to register it as a bootable device type.
      </p>

      <label
        className={cn(
          'flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border border-dashed px-4 py-8 text-center transition-colors',
          file ? 'border-fg/25 bg-fg/5' : 'border-fg/20 hover:border-fg/35 hover:bg-fg/5',
        )}
      >
        <UploadCloud className="h-7 w-7 text-fg/40" />
        {file ? (
          <span className="text-sm text-fg/90">{file.name}</span>
        ) : (
          <span className="text-sm text-fg/55">Click to choose an image file</span>
        )}
        <span className="text-[10px] text-fg/35">
          {file ? `${(file.size / 1_048_576).toFixed(1)} MB` : 'ISO / qcow2 / img'}
        </span>
        <input
          ref={fileRef}
          type="file"
          accept=".iso,.qcow2,.img,.ova,.vmdk"
          className="hidden"
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        />
      </label>

      <Field label="Display name (optional)">
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="e.g. MikroTik CHR 7.x"
          className="w-full rounded-md border border-fg/10 bg-recess/20 px-2.5 py-1.5 text-sm text-fg/90 outline-none focus:border-fg/50"
        />
      </Field>

      {upload.isPending && pct > 0 && (
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-fg/10">
          <div className="h-full rounded-full bg-fg/60 transition-all" style={{ width: `${pct}%` }} />
        </div>
      )}

      <FormStatus mutation={upload} successText="Image uploaded and registered." />

      <button
        type="submit"
        disabled={!file || upload.isPending}
        className="flex w-full items-center justify-center gap-2 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
      >
        {upload.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <UploadCloud className="h-4 w-4" />}
        {upload.isPending ? 'Uploading…' : 'Upload & Register'}
      </button>
    </form>
  );
}

/* -------------------------------------------------------------------------- */
/* Docker form                                                                 */
/* -------------------------------------------------------------------------- */
function DockerForm({ onDone }: { onDone: () => void }) {
  const [image, setImage] = useState('');
  const [name, setName] = useState('');

  const create = useMutation({
    mutationFn: () => deviceTypesApi.fromDocker(image.trim(), name.trim() || undefined),
    onSuccess: () => {
      onDone();
      setImage('');
      setName('');
    },
  });

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (image.trim()) create.mutate();
      }}
    >
      <p className="text-xs leading-relaxed text-fg/50">
        Register a device backed by a container image pulled from a registry.
      </p>

      <Field label="Docker image">
        <input
          value={image}
          onChange={(e) => setImage(e.target.value)}
          placeholder="e.g. frrouting/frr:latest"
          className="w-full rounded-md border border-fg/10 bg-recess/20 px-2.5 py-1.5 font-mono text-sm text-fg/90 outline-none focus:border-fg/50"
        />
      </Field>

      <Field label="Display name (optional)">
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Defaults to the image name"
          className="w-full rounded-md border border-fg/10 bg-recess/20 px-2.5 py-1.5 text-sm text-fg/90 outline-none focus:border-fg/50"
        />
      </Field>

      <FormStatus mutation={create} successText="Docker device type added." />

      <button
        type="submit"
        disabled={!image.trim() || create.isPending}
        className="flex w-full items-center justify-center gap-2 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
      >
        {create.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Container className="h-4 w-4" />}
        Add Docker Device
      </button>
    </form>
  );
}

/* -------------------------------------------------------------------------- */
/* Manual custom form                                                          */
/* -------------------------------------------------------------------------- */
function ManualForm({ onDone }: { onDone: () => void }) {
  const [name, setName] = useState('');
  const [category, setCategory] = useState('custom');
  const [description, setDescription] = useState('');

  const create = useMutation({
    mutationFn: () =>
      deviceTypesApi.create({ name: name.trim(), category, description: description.trim() }),
    onSuccess: () => {
      onDone();
      setName('');
      setDescription('');
      setCategory('custom');
    },
  });

  const CATEGORIES = ['custom', 'wireless', 'wired', 'fiber', 'security', 'infrastructure'];

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (name.trim()) create.mutate();
      }}
    >
      <Field label="Name">
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="e.g. Ubiquiti LiteBeam 5AC"
          className="w-full rounded-md border border-fg/10 bg-recess/20 px-2.5 py-1.5 text-sm text-fg/90 outline-none focus:border-fg/50"
        />
      </Field>

      <Field label="Category">
        <Select
          aria-label="Category"
          value={category}
          onChange={setCategory}
          options={CATEGORIES.map((c) => ({ value: c, label: c }))}
          className="w-full"
        />
      </Field>

      <Field label="Description (optional)">
        <textarea
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          rows={3}
          placeholder="Notes about this device type…"
          className="w-full resize-none rounded-md border border-fg/10 bg-recess/20 px-2.5 py-1.5 text-sm text-fg/90 outline-none focus:border-fg/50"
        />
      </Field>

      <FormStatus mutation={create} successText="Custom device type created." />

      <button
        type="submit"
        disabled={!name.trim() || create.isPending}
        className="flex w-full items-center justify-center gap-2 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
      >
        {create.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
        Create Device Type
      </button>
    </form>
  );
}

/* -------------------------------------------------------------------------- */
/* Shared bits                                                                 */
/* -------------------------------------------------------------------------- */
function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block space-y-1">
      <span className="text-[10px] font-medium text-fg/40">{label}</span>
      {children}
    </label>
  );
}

function FormStatus({
  mutation,
  successText,
}: {
  mutation: { isError: boolean; isSuccess: boolean; error: unknown };
  successText: string;
}) {
  if (mutation.isError) {
    const err = mutation.error as ApiError | undefined;
    return (
      <p className="flex items-center gap-1.5 text-xs text-danger">
        <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
        {err?.message ?? 'Something went wrong.'}
      </p>
    );
  }
  if (mutation.isSuccess) {
    return (
      <p className="flex items-center gap-1.5 text-xs text-success">
        <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
        {successText}
      </p>
    );
  }
  return null;
}

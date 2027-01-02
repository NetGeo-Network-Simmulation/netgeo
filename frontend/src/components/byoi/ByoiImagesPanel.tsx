import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, CheckCircle2, ExternalLink, HardDrive, Plus, ShieldCheck, Trash2 } from 'lucide-react';
import {
  emulationImagesApi,
  vmApi,
  type ApiError,
  type EmulationImage,
  type VmHost,
} from '@/api/client';
import { cn } from '@/lib/cn';
import { Select } from '@/components/ui/Select';
import { ConfirmDialog } from '@/components/shell/ConfirmDialog';
import { vmProblem } from '@/components/VmPanel';
import { ModalScrim } from '@/components/shell/ModalScrim';

const copy = {
  title: 'My images',
  intro: 'Add the network operating systems you obtained yourself: a virtual machine disk, a Dynamips image, or a container image in podman.',
  policy: 'NetGeo does not download, bundle, or export these images.',
  emptyTitle: 'Needs image',
  emptyBody: 'Load a licensed image into podman yourself and register it here, or add an image file from this computer.',
  addVm: 'Add image',
  add: 'Register container image',
  vmTitle: 'Add an image file from this computer',
  vmKind: 'What is it?',
  vmPath: 'Full path of the file',
  vmPathHint: 'A disk (raw, qcow2 or single-file VMDK) or a Dynamips image, extracted from its archive. NetGeo reads it and never changes or copies it.',
  vmAdd: 'Add image',
  vmAdding: 'Checking the image…',
  unverified: 'Port names and defaults of this preset are not confirmed by NetGeo.',
  official: 'Official page',
  remove: 'Remove',
  removeTitle: 'Remove this image from the list?',
  removeBody: 'Devices that use it cannot start until you choose another image. The file on your computer is not touched.',
  statement: (label: string, url: string) => `I obtained this ${label} image myself. I may use it under the vendor's licence and I accept that licence${url ? ` (vendor page: ${url})` : ''}. NetGeo did not supply this image.`,
  cancel: 'Cancel',
  imageRef: 'Local image reference',
  imageHint: 'A tag, ID, or digest already present in podman.',
  kind: 'NOS kind',
  kindHint: 'For example: srl. The backend verifies that this kind uses BYOI.',
  register: 'Register',
  registering: 'Registering…',
  notLocal: 'That image is not in the local podman store. Load it into podman yourself first; NetGeo never pulls it.',
  genericRegisterError: 'Could not register this image.',
  loading: 'Loading your images…',
  loadError: 'Could not load your image registry.',
  needsAck: 'Needs acknowledgment',
  ready: 'Ready',
  review: 'Review EULA',
  acknowledged: 'EULA acknowledged',
  dialogTitle: 'Vendor EULA acknowledgment',
  dialogIntro: 'Paste the exact vendor EULA text you reviewed and link its official HTTPS page.',
  vmIntro: 'Read the licence on the vendor\'s official page. Keep the statement below, or replace it with the exact licence text.',
  eulaText: 'EULA text',
  eulaUrl: 'Official EULA page',
  openOfficial: 'Open official EULA page',
  consent: 'I have read this exact text and accept the vendor EULA.',
  accept: 'Accept and enable image',
  accepting: 'Saving acknowledgment…',
  genericAckError: 'Could not save the acknowledgment.',
} as const;

const inputCls =
  'w-full rounded-md border border-fg/15 bg-recess/25 px-3 py-2 text-sm text-fg/90 outline-none transition-colors placeholder:text-fg/30 focus:border-fg/50 focus:ring-2 focus:ring-fg/20';

function errorMessage(error: unknown, fallback: string): string {
  const apiError = error as ApiError;
  return apiError.code === 'BYOI_IMAGE_NOT_LOCAL' ? copy.notLocal : apiError.message || fallback;
}

function validOfficialUrl(value: string): boolean {
  try {
    return new URL(value).protocol === 'https:';
  } catch {
    return false;
  }
}

export function ByoiImagesPanel() {
  const queryClient = useQueryClient();
  const images = useQuery({ queryKey: ['emulation-images'], queryFn: emulationImagesApi.list });
  const [showRegister, setShowRegister] = useState(false);
  const [imageRef, setImageRef] = useState('');
  const [kind, setKind] = useState('srl');
  const [registerError, setRegisterError] = useState<string | null>(null);
  const [ackImage, setAckImage] = useState<EmulationImage | null>(null);
  const [showVm, setShowVm] = useState(false);
  const [removing, setRemoving] = useState<EmulationImage | null>(null);
  const host = useQuery({ queryKey: ['vm-host'], queryFn: vmApi.host }).data;
  const remove = useMutation({
    mutationFn: (id: string) => emulationImagesApi.forget(id),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ['emulation-images'] }),
  });

  const register = useMutation({
    mutationFn: () => emulationImagesApi.register(imageRef.trim(), kind.trim()),
    onSuccess: (row) => {
      queryClient.setQueryData<EmulationImage[]>(['emulation-images'], (current = []) => [...current, row]);
      setImageRef('');
      setRegisterError(null);
      setShowRegister(false);
      if (!row.eula_ack) setAckImage(row);
    },
    onError: (error) => setRegisterError(errorMessage(error, copy.genericRegisterError)),
  });

  return (
    <section className="space-y-3" aria-labelledby="byoi-images-heading">
      <div className="space-y-2 pr-8">
        <div>
          <h3 id="byoi-images-heading" className="text-[11px] font-medium text-fg/45">
            {copy.title}
          </h3>
          <p className="mt-1 text-xs text-fg/55">{copy.intro}</p>
          <p className="mt-0.5 text-xs font-medium text-fg/75">{copy.policy}</p>
        </div>
        <div className="flex flex-wrap gap-1.5">
        {host?.enabled && (
          <button
            type="button"
            onClick={() => { setShowVm((value) => !value); setShowRegister(false); }}
            className="flex min-h-11 shrink-0 items-center gap-1.5 rounded-md border border-fg/15 bg-fg/5 px-3 py-2 text-xs text-fg/75 transition-colors hover:border-fg/40 hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fg/40"
          >
            <Plus className="h-3.5 w-3.5" />
            {copy.addVm}
          </button>
        )}
        <button
          type="button"
          onClick={() => { setShowRegister((value) => !value); setShowVm(false); setRegisterError(null); }}
          className="flex min-h-11 shrink-0 items-center gap-1.5 rounded-md border border-fg/15 bg-fg/5 px-3 py-2 text-xs text-fg/75 transition-colors hover:border-fg/40 hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fg/40"
        >
          <Plus className="h-3.5 w-3.5" />
          {copy.add}
        </button>
        </div>
      </div>
      {host && !host.enabled && <p className="text-[11px] text-fg/50">{host.reason}</p>}
      {showVm && host?.enabled && (
        <VmImageForm
          host={host}
          onCancel={() => setShowVm(false)}
          onAdded={(row) => {
            queryClient.setQueryData<EmulationImage[]>(['emulation-images'], (current = []) => [...current, row]);
            setShowVm(false);
            setAckImage(row);
          }}
        />
      )}

      {showRegister && (
        <form
          className="space-y-3 rounded-lg border border-fg/25 bg-fg/5 p-4"
          onSubmit={(event) => { event.preventDefault(); register.mutate(); }}
        >
          <label className="block text-xs font-medium text-fg/75">
            {copy.imageRef}
            <input
              value={imageRef}
              onChange={(event) => { setImageRef(event.target.value); setRegisterError(null); }}
              className={cn(inputCls, 'mt-1')}
              placeholder="localhost/vendor/nos:version"
              autoComplete="off"
            />
            <span className="mt-1 block text-[11px] font-normal text-fg/40">{copy.imageHint}</span>
          </label>
          <label className="block text-xs font-medium text-fg/75">
            {copy.kind}
            <input
              value={kind}
              onChange={(event) => { setKind(event.target.value); setRegisterError(null); }}
              className={cn(inputCls, 'mt-1 font-mono')}
              autoComplete="off"
            />
            <span className="mt-1 block text-[11px] font-normal text-fg/40">{copy.kindHint}</span>
          </label>
          {registerError && <p role="alert" className="rounded-md border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">{registerError}</p>}
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setShowRegister(false)} className="min-h-11 rounded-md px-3 text-xs text-fg/60 hover:bg-fg/10">{copy.cancel}</button>
            <button
              type="submit"
              disabled={register.isPending || !imageRef.trim() || !kind.trim()}
              className="min-h-11 rounded-md bg-accent px-4 text-xs font-medium text-accent-fg transition-colors hover:bg-accent-soft disabled:cursor-not-allowed disabled:opacity-45"
            >
              {register.isPending ? copy.registering : copy.register}
            </button>
          </div>
        </form>
      )}

      {images.isLoading ? (
        <p role="status" className="rounded-lg border border-fg/10 bg-fg/5 p-4 text-xs text-fg/50">{copy.loading}</p>
      ) : images.isError ? (
        <p role="alert" className="rounded-lg border border-danger/30 bg-danger/10 p-4 text-xs text-danger">{copy.loadError}</p>
      ) : images.data?.length ? (
        <div className="space-y-2">
          {images.data.map((image) => <ImageRow key={image.id} image={image} label={host?.kinds.find((k) => k.key === image.kind)?.label} onReview={() => setAckImage(image)} onRemove={() => setRemoving(image)} />)}
        </div>
      ) : (
        <div className="flex gap-3 rounded-lg border border-warning/30 bg-warning/10 p-4">
          <HardDrive className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
          <div>
            <p className="text-sm font-medium text-fg/85">{copy.emptyTitle}</p>
            <p className="mt-0.5 text-xs text-fg/55">{copy.emptyBody}</p>
          </div>
        </div>
      )}

      {ackImage && <EulaDialog key={ackImage.id} image={ackImage} host={host} onClose={() => setAckImage(null)} />}
      {removing && (
        <ConfirmDialog
          danger title={copy.removeTitle} message={`${removing.image_ref}: ${copy.removeBody}`} confirmLabel={copy.remove}
          onCancel={() => setRemoving(null)}
          onConfirm={() => { remove.mutate(removing.id); setRemoving(null); }}
        />
      )}
    </section>
  );
}

/** Adding a disk or Dynamips image: its path on this computer and what it is. The backend checks the file. */
function VmImageForm({ host, onAdded, onCancel }: { host: VmHost; onAdded: (row: EmulationImage) => void; onCancel: () => void }) {
  const [path, setPath] = useState('');
  const [kind, setKind] = useState('chr');
  const spec = host.kinds.find((k) => k.key === kind);
  const problem = vmProblem(host, spec);
  const add = useMutation({ mutationFn: () => emulationImagesApi.register(path.trim(), kind), onSuccess: onAdded });
  return (
    <form className="space-y-3 rounded-lg border border-fg/25 bg-fg/5 p-4" aria-label={copy.vmTitle} onSubmit={(event) => { event.preventDefault(); add.mutate(); }}>
      <label className="block text-xs font-medium text-fg/75">
        {copy.vmKind}
        <Select aria-label={copy.vmKind} value={kind} onChange={(v) => { setKind(v); add.reset(); }} options={host.kinds.filter((k) => k.engine !== 'virtualbox').map((k) => ({ value: k.key, label: k.label }))} className="mt-1 w-full" />
        {spec && (
          <span className="mt-1 block text-[11px] font-normal text-fg/50">
            {spec.ram_mb} MB RAM{spec.engine === 'qemu' ? `, ${spec.vcpus} CPU` : ''}. {spec.note} {!spec.verified && copy.unverified}{' '}
            {spec.vendor_url && <a href={spec.vendor_url} target="_blank" rel="noreferrer" className="underline">{copy.official}</a>}
          </span>
        )}
      </label>
      {problem && <p role="status" className="text-xs text-warning">{problem}</p>}
      <label className="block text-xs font-medium text-fg/75">
        {copy.vmPath}
        <input value={path} onChange={(event) => { setPath(event.target.value); add.reset(); }} className={cn(inputCls, 'mt-1 font-mono')} placeholder="/home/you/images/chr.img" autoComplete="off" spellCheck={false} />
        <span className="mt-1 block text-[11px] font-normal text-fg/50">{copy.vmPathHint}</span>
      </label>
      {add.error && <p role="alert" className="rounded-md border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">{errorMessage(add.error, copy.genericRegisterError)}</p>}
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onCancel} className="min-h-11 rounded-md px-3 text-xs text-fg/60 hover:bg-fg/10">{copy.cancel}</button>
        <button type="submit" disabled={add.isPending || !path.trim()} className="min-h-11 rounded-md bg-accent px-4 text-xs font-medium text-accent-fg transition-colors hover:bg-accent-soft disabled:cursor-not-allowed disabled:opacity-45">
          {add.isPending ? copy.vmAdding : copy.vmAdd}
        </button>
      </div>
    </form>
  );
}

function ImageRow({ image, label, onReview, onRemove }: { image: EmulationImage; label?: string; onReview: () => void; onRemove: () => void }) {
  const acknowledged = Boolean(image.eula_ack);
  return (
    <div className="flex items-center gap-3 rounded-lg border border-fg/10 bg-fg/5 px-3 py-3">
      {acknowledged
        ? <CheckCircle2 className="h-4 w-4 shrink-0 text-success" />
        : <AlertTriangle className="h-4 w-4 shrink-0 text-warning" />}
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <p className="truncate font-mono text-xs text-fg/85">{image.image_ref}</p>
          <span className={cn('rounded px-1.5 py-0.5 text-[10px] font-medium', acknowledged ? 'bg-success/15 text-success' : 'bg-warning/15 text-warning')}>
            {acknowledged ? copy.ready : copy.needsAck}
          </span>
        </div>
        <p className="mt-1 text-[11px] text-fg/45">
          {label ?? `${image.kind}, ${image.digest || image.image_id.slice(0, 18)}`}
        </p>
        {image.eula_ack && (
          <a href={image.eula_ack.url} target="_blank" rel="noreferrer" className="mt-1 inline-flex items-center gap-1 text-[11px] text-fg hover:underline">
            {copy.acknowledged}<ExternalLink className="h-3 w-3" />
          </a>
        )}
      </div>
      {!acknowledged && (
        <button type="button" onClick={onReview} className="min-h-11 shrink-0 rounded-md border border-warning/35 bg-warning/10 px-3 text-xs font-medium text-warning transition-colors hover:bg-warning/20">
          {copy.review}
        </button>
      )}
      <button type="button" onClick={onRemove} aria-label={`${copy.remove} ${image.image_ref}`} title={copy.remove} className="grid h-11 w-11 shrink-0 place-items-center rounded-md text-fg/45 hover:bg-fg/10 hover:text-danger">
        <Trash2 className="h-4 w-4" />
      </button>
    </div>
  );
}

function EulaDialog({ image, host, onClose }: { image: EmulationImage; host?: VmHost; onClose: () => void }) {
  const queryClient = useQueryClient();
  const vmKind = host?.kinds.find((k) => k.key === image.kind);
  const [text, setText] = useState(vmKind ? copy.statement(vmKind.label, vmKind.vendor_url) : '');
  const [url, setUrl] = useState(vmKind?.vendor_url ?? '');
  const [accepted, setAccepted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const urlIsValid = validOfficialUrl(url.trim());
  const canAccept = Boolean(text.trim() && urlIsValid && accepted);
  const acknowledge = useMutation({
    mutationFn: () => emulationImagesApi.acknowledge(image.id, text, url.trim()),
    onSuccess: (row) => {
      queryClient.setQueryData<EmulationImage[]>(['emulation-images'], (current = []) =>
        current.map((item) => item.id === row.id ? row : item));
      onClose();
    },
    onError: (cause) => setError(errorMessage(cause, copy.genericAckError)),
  });

  return (
    <ModalScrim label={copy.dialogTitle} onClose={onClose} className="max-w-2xl">
      <form className="ng-scroll max-h-[80vh] overflow-y-auto p-5" onSubmit={(event) => { event.preventDefault(); if (canAccept) acknowledge.mutate(); }}>
        <div className="flex items-start gap-3 pr-8">
          <div className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-warning/15 text-warning"><ShieldCheck className="h-5 w-5" /></div>
          <div>
            <h2 className="text-base font-semibold text-fg/90">{copy.dialogTitle}</h2>
            <p className="mt-1 text-xs text-fg/55">{image.kind}, {image.image_ref}</p>
          </div>
        </div>
        <p className="mt-4 text-sm text-fg/70">{vmKind ? copy.vmIntro : copy.dialogIntro}</p>
        <p className="mt-1 text-xs font-medium text-fg/75">{copy.policy}</p>

        <label className="mt-4 block text-xs font-medium text-fg/75">
          {copy.eulaUrl}
          <input type="url" value={url} onChange={(event) => { setUrl(event.target.value); setError(null); }} className={cn(inputCls, 'mt-1')} placeholder="https://vendor.example/legal/eula" />
        </label>
        {urlIsValid && (
          <a href={url.trim()} target="_blank" rel="noreferrer" className="mt-2 inline-flex min-h-11 items-center gap-1.5 text-xs font-medium text-fg hover:underline">
            {copy.openOfficial}<ExternalLink className="h-3.5 w-3.5" />
          </a>
        )}

        <label className="mt-3 block text-xs font-medium text-fg/75">
          {copy.eulaText}
          <textarea value={text} onChange={(event) => { setText(event.target.value); setAccepted(false); setError(null); }} rows={10} className={cn(inputCls, 'mt-1 resize-y font-mono text-xs leading-5')} />
        </label>

        <label className="mt-4 flex cursor-pointer items-start gap-3 rounded-lg border border-fg/10 bg-fg/5 p-3 text-sm text-fg/75">
          <input type="checkbox" checked={accepted} disabled={!text.trim()} onChange={(event) => setAccepted(event.target.checked)} className="mt-0.5 h-4 w-4 accent-accent" />
          <span>{copy.consent}</span>
        </label>
        {error && <p role="alert" className="mt-3 rounded-md border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">{error}</p>}

        <div className="mt-5 flex justify-end gap-2 border-t border-fg/10 pt-4">
          <button type="button" onClick={onClose} className="min-h-11 rounded-md px-4 text-sm text-fg/65 hover:bg-fg/10">{copy.cancel}</button>
          <button type="submit" disabled={!canAccept || acknowledge.isPending} className="min-h-11 rounded-md bg-accent px-4 text-sm font-medium text-accent-fg transition-colors hover:bg-accent-soft disabled:cursor-not-allowed disabled:opacity-45">
            {acknowledge.isPending ? copy.accepting : copy.accept}
          </button>
        </div>
      </form>
    </ModalScrim>
  );
}

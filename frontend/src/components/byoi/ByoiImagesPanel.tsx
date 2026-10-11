import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, CheckCircle2, ExternalLink, HardDrive, Plus, ShieldCheck } from 'lucide-react';
import {
  emulationImagesApi,
  type ApiError,
  type EmulationImage,
} from '@/api/client';
import { cn } from '@/lib/cn';
import { ModalScrim } from '@/components/shell/ModalScrim';

const copy = {
  title: 'My images',
  intro: 'Register NOS images that you loaded into the local podman store.',
  policy: 'NetGeo does not download, bundle, or export these images.',
  emptyTitle: 'Needs image',
  emptyBody: 'Load a licensed image into podman yourself, then register its local reference here.',
  add: 'Register local image',
  cancel: 'Cancel',
  imageRef: 'Local image reference',
  imageHint: 'A tag, ID, or digest already present in podman.',
  kind: 'NOS kind',
  kindHint: 'For example: srlinux. The backend verifies that this kind uses BYOI.',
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
  eulaText: 'EULA text',
  eulaUrl: 'Official EULA page',
  openOfficial: 'Open official EULA page',
  consent: 'I have read this exact text and accept the vendor EULA.',
  accept: 'Accept and enable image',
  accepting: 'Saving acknowledgment…',
  genericAckError: 'Could not save the acknowledgment.',
} as const;

const inputCls =
  'w-full rounded-md border border-fg/15 bg-recess/25 px-3 py-2 text-sm text-fg/90 outline-none transition-colors placeholder:text-fg/30 focus:border-accent focus:ring-2 focus:ring-accent/20';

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
  const [kind, setKind] = useState('srlinux');
  const [registerError, setRegisterError] = useState<string | null>(null);
  const [ackImage, setAckImage] = useState<EmulationImage | null>(null);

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
      <div className="flex items-start justify-between gap-4">
        <div>
          <h3 id="byoi-images-heading" className="text-[11px] font-semibold uppercase tracking-wider text-fg/45">
            {copy.title}
          </h3>
          <p className="mt-1 text-xs text-fg/55">{copy.intro}</p>
          <p className="mt-0.5 text-xs font-medium text-fg/75">{copy.policy}</p>
        </div>
        <button
          type="button"
          onClick={() => { setShowRegister((value) => !value); setRegisterError(null); }}
          className="flex min-h-11 shrink-0 items-center gap-1.5 rounded-md border border-fg/15 bg-fg/5 px-3 py-2 text-xs text-fg/75 transition-colors hover:border-accent/50 hover:text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <Plus className="h-3.5 w-3.5" />
          {copy.add}
        </button>
      </div>

      {showRegister && (
        <form
          className="space-y-3 rounded-lg border border-accent/25 bg-accent/5 p-4"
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
          {images.data.map((image) => <ImageRow key={image.id} image={image} onReview={() => setAckImage(image)} />)}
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

      {ackImage && <EulaDialog image={ackImage} onClose={() => setAckImage(null)} />}
    </section>
  );
}

function ImageRow({ image, onReview }: { image: EmulationImage; onReview: () => void }) {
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
          {image.kind} · {image.digest || image.image_id.slice(0, 18)}
        </p>
        {image.eula_ack && (
          <a href={image.eula_ack.url} target="_blank" rel="noreferrer" className="mt-1 inline-flex items-center gap-1 text-[11px] text-accent hover:underline">
            {copy.acknowledged}<ExternalLink className="h-3 w-3" />
          </a>
        )}
      </div>
      {!acknowledged && (
        <button type="button" onClick={onReview} className="min-h-11 shrink-0 rounded-md border border-warning/35 bg-warning/10 px-3 text-xs font-medium text-warning transition-colors hover:bg-warning/20">
          {copy.review}
        </button>
      )}
    </div>
  );
}

function EulaDialog({ image, onClose }: { image: EmulationImage; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [text, setText] = useState('');
  const [url, setUrl] = useState('');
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
            <p className="mt-1 text-xs text-fg/55">{image.kind} · {image.image_ref}</p>
          </div>
        </div>
        <p className="mt-4 text-sm text-fg/70">{copy.dialogIntro}</p>
        <p className="mt-1 text-xs font-medium text-fg/75">{copy.policy}</p>

        <label className="mt-4 block text-xs font-medium text-fg/75">
          {copy.eulaUrl}
          <input type="url" value={url} onChange={(event) => { setUrl(event.target.value); setError(null); }} className={cn(inputCls, 'mt-1')} placeholder="https://vendor.example/legal/eula" />
        </label>
        {urlIsValid && (
          <a href={url.trim()} target="_blank" rel="noreferrer" className="mt-2 inline-flex min-h-11 items-center gap-1.5 text-xs font-medium text-accent hover:underline">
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

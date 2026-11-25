import { cn } from '@/lib/cn';

/** Split a trailing ordinal so narrow layouts can truncate the model while keeping "-1" / "-2" visible. */
export function deviceNameParts(name: string): { stem: string; suffix: string } {
  const match = /^(.*?)(-\d+|\d+)$/.exec(name);
  if (!match?.[1] || !match[2]) return { stem: name, suffix: '' };
  return { stem: match[1], suffix: match[2] };
}

/** One-line device name with middle truncation via a fixed suffix. */
export function DeviceName({ name, className }: { name: string; className?: string }) {
  const { stem, suffix } = deviceNameParts(name);
  if (!suffix) return <span className={cn('block min-w-0 truncate', className)} title={name}>{name}</span>;
  return (
    <span className={cn('flex min-w-0 max-w-full', className)} title={name}>
      <span className="min-w-0 truncate">{stem}</span>
      <span className="shrink-0">{suffix}</span>
    </span>
  );
}

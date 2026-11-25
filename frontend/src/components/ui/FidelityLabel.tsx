import { cn } from '@/lib/cn';
import type { DeviceType } from '@/api/client';

/** Neutral marker for models without a fully measured SKU layout. Absent `fidelity` counts as preview. */
export function FidelityLabel({ fidelity, className }: { fidelity?: DeviceType['fidelity']; className?: string }) {
  if (fidelity === 'verified') return null;
  if (fidelity === 'spec-verified') {
    return (
      <span
        title="SKU dimensions and ports verified; positions use a measured same-family template"
        className={cn('inline-flex shrink-0 items-center rounded border border-fg/15 px-1.5 py-px text-[10px] font-medium text-fg/60', className)}
      >
        Spec-verified layout
      </span>
    );
  }
  return (
    <span
      title="Geometry not yet verified against official drawings"
      className={cn('inline-flex shrink-0 items-center rounded border border-fg/15 px-1.5 py-px text-[10px] font-medium text-fg/50', className)}
    >
      Preview model
    </span>
  );
}

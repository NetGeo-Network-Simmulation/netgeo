import { useEffect, useState } from 'react';
import { Trash2 } from 'lucide-react';
import type { Annotation } from '@/api/types';
import { useTopologyStore } from '@/store/topologyStore';
import { useTopoUiStore } from '@/store/topoUiStore';
import { ANNOTATION_COLORS, ANNOTATION_FONT_SIZES, annotationToken } from '@/components/canvas/annotationLogic';
import { cn } from '@/lib/cn';

export function AnnotationInspector({ annotation }: { annotation: Annotation }) {
  const updateAnnotation = useTopologyStore((s) => s.updateAnnotation);
  const deleteSelected = useTopoUiStore((s) => s.deleteSelected);
  const [label, setLabel] = useState(annotation.label);

  useEffect(() => setLabel(annotation.label), [annotation.id, annotation.label]);

  const commitLabel = () => updateAnnotation(annotation.id, { label: label.trim().slice(0, 160) });

  return (
    <div className="ng-scroll h-full space-y-4 overflow-auto p-4">
      <div>
        <p className="text-sm font-medium text-fg/90">Canvas annotation</p>
        <p className="mt-0.5 text-xs capitalize text-fg/50">{annotation.kind}</p>
      </div>

      <label className="block space-y-1.5">
        <span className="text-xs font-medium text-fg/60">Label</span>
        <input
          value={label}
          maxLength={160}
          aria-label="Annotation label"
          onChange={(event) => setLabel(event.target.value)}
          onBlur={commitLabel}
          onKeyDown={(event) => {
            if (event.key === 'Enter') event.currentTarget.blur();
          }}
          placeholder="Optional label"
          className="w-full rounded-md border border-fg/10 bg-recess/20 px-2 py-1.5 text-sm text-fg/90 outline-none focus:border-fg/50"
        />
      </label>

      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <span className="text-xs font-medium text-fg/60">Fill colour</span>
        <div className="inline-flex shrink-0 overflow-hidden rounded-full border border-fg/15">
          {ANNOTATION_COLORS.map((color) => {
            const active = annotation.color === color;
            const token = annotationToken(color);
            return (
              <button
                key={color}
                type="button"
                onClick={() => updateAnnotation(annotation.id, { color })}
                aria-label={`${color} annotation colour`}
                aria-pressed={active}
                title={color}
                className={cn(
                  'size-7 shrink-0 transition-transform hover:scale-105',
                  active && 'ring-2 ring-inset ring-fg',
                )}
                style={{ backgroundColor: token }}
              />
            );
          })}
        </div>
      </div>

      {annotation.kind === 'text' && (
        <div className="space-y-2">
          <span className="text-xs font-medium text-fg/60">Font size</span>
          <div className="flex gap-1">
            {ANNOTATION_FONT_SIZES.map((size) => (
              <button
                key={size}
                type="button"
                onClick={() => updateAnnotation(annotation.id, { font_size: size })}
                aria-label={`${size} text`}
                aria-pressed={annotation.font_size === size}
                className={cn(
                  'min-h-8 rounded-md border px-3 text-xs transition-colors',
                  annotation.font_size === size
                    ? 'border-fg/25 bg-fg/12 text-fg'
                    : 'border-fg/10 text-fg/60 hover:bg-fg/8 hover:text-fg',
                )}
              >
                {size === 'small' ? 'S' : size === 'large' ? 'L' : 'M'}
              </button>
            ))}
          </div>
        </div>
      )}

      <button
        type="button"
        onClick={() => deleteSelected?.()}
        className="flex min-h-9 items-center gap-1.5 rounded-lg border border-danger/30 px-3 text-xs text-danger/90 transition-colors hover:bg-danger/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-fg/60"
      >
        <Trash2 className="size-3.5" aria-hidden /> Delete annotation
      </button>
    </div>
  );
}

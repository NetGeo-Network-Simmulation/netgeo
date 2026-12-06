import { useEffect, useRef, useState } from 'react';
import { NodeResizer, type Node, type NodeProps } from '@xyflow/react';
import type { Annotation } from '@/api/types';
import { useTopologyStore } from '@/store/topologyStore';
import { annotationToken, freshTextAnnotations } from './annotationLogic';

export interface AnnotationNodeData extends Record<string, unknown> {
  annotation: Annotation;
}

export type AnnotationFlowNode = Node<AnnotationNodeData, 'annotation'>;

const FONT_CLASS = {
  small: 'text-sm leading-5',
  medium: 'text-base leading-6',
  large: 'text-xl leading-7',
} as const;

function AnnotationNodeImpl({ id, data, selected }: NodeProps<AnnotationFlowNode>) {
  const { annotation } = data;
  const updateAnnotation = useTopologyStore((s) => s.updateAnnotation);
  const [editing, setEditing] = useState(() => freshTextAnnotations.has(annotation.id));
  useEffect(() => { freshTextAnnotations.delete(annotation.id); }, [annotation.id]);
  const [draft, setDraft] = useState(annotation.label);
  const [keepAspect, setKeepAspect] = useState(false);
  const [liveSize, setLiveSize] = useState<{ w: number; h: number } | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const token = annotationToken(annotation.color);

  useEffect(() => {
    if (!editing) setDraft(annotation.label);
  }, [annotation.label, editing]);

  useEffect(() => {
    if (!editing) return;
    inputRef.current?.focus();
    inputRef.current?.select();
  }, [editing]);

  useEffect(() => {
    if (!selected) {
      setKeepAspect(false);
      return;
    }
    const sync = (event: KeyboardEvent) => setKeepAspect(event.shiftKey);
    window.addEventListener('keydown', sync);
    window.addEventListener('keyup', sync);
    return () => {
      window.removeEventListener('keydown', sync);
      window.removeEventListener('keyup', sync);
    };
  }, [selected]);

  const commit = () => {
    const label = draft.trim().slice(0, 160);
    if (label !== annotation.label) updateAnnotation(id, { label });
    setEditing(false);
  };

  const edit = (event: React.MouseEvent) => {
    event.stopPropagation();
    setDraft(annotation.label);
    setEditing(true);
  };

  return (
    <div
      className="group relative h-full w-full"
      onDoubleClick={edit}
      title="Double-click to edit text"
    >
      <NodeResizer
        isVisible={selected}
        minWidth={40}
        minHeight={24}
        maxWidth={10_000}
        maxHeight={10_000}
        keepAspectRatio={keepAspect}
        autoScale
        color="var(--ng-primary)"
        handleClassName="!border-[var(--ng-panel)]"
        handleStyle={{
          width: 12,
          height: 12,
          border: '2px solid var(--ng-panel)',
          borderRadius: 3,
          backgroundColor: 'var(--ng-primary)',
          boxShadow: '0 0 0 1px var(--ng-primary), 0 2px 6px rgb(0 0 0 / 0.35)',
          zIndex: 20,
        }}
        lineClassName="!border-[var(--ng-primary)]"
        lineStyle={{ borderWidth: 2, opacity: 0.95 }}
        onResizeStart={(event) => setKeepAspect(Boolean(event.sourceEvent?.shiftKey))}
        onResize={(event, params) => {
          setKeepAspect(Boolean(event.sourceEvent?.shiftKey));
          setLiveSize({ w: params.width, h: params.height });
          updateAnnotation(id, {
            x: params.x,
            y: params.y,
            width: params.width,
            height: params.height,
          });
        }}
        onResizeEnd={() => setLiveSize(null)}
      />
      {liveSize && (
        <div
          data-annotation-resize-size
          className="pointer-events-none absolute bottom-2 left-1/2 z-30 -translate-x-1/2 rounded-md border border-fg/20 bg-panel px-2 py-0.5 font-mono text-[10px] text-fg shadow-glass"
        >
          {Math.round(liveSize.w)} × {Math.round(liveSize.h)}
        </div>
      )}
      <div
        data-annotation-kind={annotation.kind}
        className={[
          'flex h-full w-full items-center justify-center overflow-hidden px-3 text-center',
          annotation.kind === 'rectangle' ? 'rounded-lg' : annotation.kind === 'text' ? 'rounded-md' : '',
          selected ? 'shadow-[0_0_0_2px_var(--ng-primary)]' : '',
        ].join(' ')}
        style={{
          // 50% of each side is a true ellipse; rounded-full (9999px) drew a pill (F-13)
          borderRadius: annotation.kind === 'ellipse' ? '50%' : undefined,
          border: annotation.kind === 'text' ? 'none' : `1.5px solid ${token}`,
          background: annotation.kind === 'text' ? 'transparent' : `color-mix(in srgb, ${token} 14%, transparent)`,
          color: 'var(--ng-fg)',
          textShadow: annotation.kind === 'text' ? 'none' : '0 1px 2px var(--ng-bg-0)',
        }}
      >
        {editing ? (
          <input
            ref={inputRef}
            value={draft}
            maxLength={160}
            aria-label="Annotation text"
            className={`nodrag nopan w-full bg-transparent text-center font-medium text-fg outline-none ${FONT_CLASS[annotation.font_size]}`}
            onChange={(event) => setDraft(event.target.value)}
            onBlur={commit}
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
                event.preventDefault();
                commit();
              } else if (event.key === 'Escape') {
                event.preventDefault();
                event.stopPropagation();
                setDraft(annotation.label);
                setEditing(false);
              }
            }}
          />
        ) : annotation.label ? (
          <span className={`whitespace-pre-wrap break-words font-medium ${annotation.kind === 'text' ? FONT_CLASS[annotation.font_size] : 'text-lg leading-6'}`}>
            {annotation.label}
          </span>
        ) : selected ? (
          <span className="text-xs text-fg/55">Double-click to label</span>
        ) : null}
      </div>
    </div>
  );
}

export const AnnotationNode = AnnotationNodeImpl;

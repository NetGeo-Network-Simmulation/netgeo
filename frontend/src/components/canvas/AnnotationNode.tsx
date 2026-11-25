import { useEffect, useRef, useState } from 'react';
import { NodeResizer, type Node, type NodeProps } from '@xyflow/react';
import type { Annotation } from '@/api/types';
import { useTopologyStore } from '@/store/topologyStore';
import { annotationToken } from './annotationLogic';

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
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(annotation.label);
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
        color="var(--ng-primary)"
        handleClassName="!border-[var(--ng-panel)]"
        lineClassName="!border-[var(--ng-primary)]"
        onResize={(_event, params) => {
          updateAnnotation(id, {
            x: params.x,
            y: params.y,
            width: params.width,
            height: params.height,
          });
        }}
      />
      <div
        data-annotation-kind={annotation.kind}
        className={[
          'flex h-full w-full items-center justify-center overflow-hidden px-3 text-center',
          annotation.kind === 'ellipse' ? 'rounded-full' : annotation.kind === 'rectangle' ? 'rounded-lg' : 'rounded-md',
          selected ? 'shadow-[0_0_0_2px_var(--ng-primary)]' : '',
        ].join(' ')}
        style={{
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

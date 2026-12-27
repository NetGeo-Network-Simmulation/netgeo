import type {
  Annotation,
  AnnotationColor,
  AnnotationFontSize,
  AnnotationKind,
} from '@/api/types';

export const ANNOTATION_COLORS: readonly AnnotationColor[] = [
  'neutral',
  'accent',
  'success',
  'warning',
  'danger',
  'info',
];

export const ANNOTATION_FONT_SIZES: readonly AnnotationFontSize[] = ['small', 'medium', 'large'];

export const annotationToken = (color: AnnotationColor) =>
  color === 'neutral' ? 'var(--ng-fg)' : color === 'accent' ? 'rgb(var(--ng-accent-rgb))' : `var(--ng-${color})`;

const DEFAULT_SIZE: Record<AnnotationKind, { width: number; height: number }> = {
  rectangle: { width: 240, height: 140 },
  ellipse: { width: 220, height: 140 },
  text: { width: 200, height: 44 },
};

/** Text annotations just placed from the toolbar: their node opens straight into editing (T-29). */
export const freshTextAnnotations = new Set<string>();

export function createAnnotation(
  kind: AnnotationKind,
  x: number,
  y: number,
  id?: string,
): Annotation {
  const size = DEFAULT_SIZE[kind];
  const made = id ?? globalThis.crypto.randomUUID();
  if (kind === 'text' && !id) freshTextAnnotations.add(made);
  return {
    id: made,
    kind,
    x: x - size.width / 2,
    y: y - size.height / 2,
    width: size.width,
    height: size.height,
    label: kind === 'text' ? 'Text' : '',
    color: kind === 'text' ? 'info' : 'neutral',
    font_size: 'medium',
  };
}

export function annotationRows(annotations: ReadonlyMap<string, Annotation>): Annotation[] {
  return Array.from(annotations.values(), (annotation) => ({ ...annotation }));
}

export function networkCounts(
  nodes: ReadonlyMap<string, unknown>,
  links: ReadonlyMap<string, unknown>,
  annotations: ReadonlyMap<string, unknown>,
) {
  return { nodes: nodes.size, links: links.size, annotations: annotations.size };
}

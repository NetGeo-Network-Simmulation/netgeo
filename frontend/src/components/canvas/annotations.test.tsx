import { renderToStaticMarkup } from 'react-dom/server';
import { ReactFlowProvider } from '@xyflow/react';
import { readFileSync } from 'node:fs';
import { beforeEach, describe, expect, it } from 'vitest';
import type { Annotation, LinkModel, NodeModel, Topology } from '@/api/types';
import { useTopologyStore } from '@/store/topologyStore';
import { AnnotationNode } from './AnnotationNode';
import { ANNOTATION_COLORS, annotationToken, createAnnotation, freshTextAnnotations, networkCounts } from './annotationLogic';
import { THEMES } from '@/theme/tokens';

const annotation: Annotation = {
  id: 'a1',
  kind: 'rectangle',
  x: 10,
  y: 20,
  width: 240,
  height: 140,
  label: 'DMZ',
  color: 'accent',
  font_size: 'medium',
};

const networkNode = {
  id: 'n1',
  name: 'edge',
  interfaces: [],
} as unknown as NodeModel;

function reset() {
  useTopologyStore.setState({
    nodes: new Map(),
    links: new Map(),
    annotations: new Map(),
    selectedNodeId: null,
    selectedLinkId: null,
    selectedAnnotationId: null,
    annotationRevision: 0,
    dirty: false,
  });
}

describe('canvas annotations', () => {
  beforeEach(reset);

  it('places rectangles, ellipses and text without adding network objects', () => {
    const store = useTopologyStore.getState();
    store.upsertNode(networkNode);
    store.upsertAnnotation(createAnnotation('rectangle', 200, 120, 'r1'));
    store.upsertAnnotation(createAnnotation('ellipse', 300, 120, 'e1'));
    store.upsertAnnotation(createAnnotation('text', 400, 120, 't1'));

    const state = useTopologyStore.getState();
    expect([...state.annotations.keys()]).toEqual(['r1', 'e1', 't1']);
    expect(state.nodes.size).toBe(1);
    expect(state.links.size).toBe(0);
    expect(networkCounts(state.nodes, state.links, state.annotations)).toEqual({
      nodes: 1,
      links: 0,
      annotations: 3,
    });
    expect(state.nodes.has('r1')).toBe(false);
  });

  it('moves, resizes, edits the label/style and deletes locally', () => {
    const store = useTopologyStore.getState();
    store.upsertAnnotation(annotation);
    store.updateAnnotation('a1', { x: 48, y: 80 });
    store.updateAnnotation('a1', { width: 320, height: 180 });
    store.updateAnnotation('a1', { label: 'Campus core', color: 'success', font_size: 'large' });

    expect(useTopologyStore.getState().annotations.get('a1')).toMatchObject({
      x: 48,
      y: 80,
      width: 320,
      height: 180,
      label: 'Campus core',
      color: 'success',
      font_size: 'large',
    });

    store.select({ annotationId: 'a1' });
    store.removeAnnotation('a1');
    expect(useTopologyStore.getState().annotations.size).toBe(0);
    expect(useTopologyStore.getState().selectedAnnotationId).toBeNull();
  });

  it('loads annotations with the project snapshot and defaults old payloads to empty', () => {
    const topology = {
      nodes: [networkNode],
      links: [] as LinkModel[],
      annotations: [annotation],
    } as Topology;
    useTopologyStore.getState().loadSnapshot(topology);
    expect(useTopologyStore.getState().annotations.get('a1')).toEqual(annotation);
    expect(useTopologyStore.getState().nodes.size).toBe(1);

    useTopologyStore.getState().loadSnapshot({
      nodes: [networkNode],
      links: [],
    });
    expect(useTopologyStore.getState().annotations.size).toBe(0);
  });

  it('renders a themed shape label as a React Flow annotation node', () => {
    const html = renderToStaticMarkup(
      <ReactFlowProvider>
        <AnnotationNode
          {...({
            id: 'a1',
            type: 'annotation',
            data: { annotation },
            selected: false,
            draggable: true,
            selectable: true,
            deletable: true,
            dragging: false,
            zIndex: 0,
            isConnectable: false,
            positionAbsoluteX: 10,
            positionAbsoluteY: 20,
          } as unknown as React.ComponentProps<typeof AnnotationNode>)}
        />
      </ReactFlowProvider>,
    );
    expect(html).toContain('DMZ');
    expect(html).toContain('data-annotation-kind="rectangle"');
    expect(html).toContain('--ng-accent');
    expect(html).toContain('text-lg');
  });

  it('renders text borderless/transparent and separates the fill label from its gapless swatches (N-11/N-19)', () => {
    const text = createAnnotation('text', 10, 10, 't2');
    const html = renderToStaticMarkup(
      <ReactFlowProvider>
        <AnnotationNode
          {...({
            id: 't2', type: 'annotation', data: { annotation: text }, selected: false, draggable: true,
            selectable: true, deletable: true, dragging: false, zIndex: 0, isConnectable: false,
            positionAbsoluteX: 10, positionAbsoluteY: 10,
          } as unknown as React.ComponentProps<typeof AnnotationNode>)}
        />
      </ReactFlowProvider>,
    );
    expect(html).toContain('border:none');
    expect(html).toContain('background:transparent');
    const inspector = readFileSync('src/components/topology/AnnotationInspector.tsx', 'utf8');
    expect(inspector).toContain('flex flex-wrap items-center gap-x-3 gap-y-2');
    expect(inspector).toContain('inline-flex shrink-0 overflow-hidden rounded-full');
  });
});

describe('text annotation placement (T-29)', () => {
  it('a text shape placed from the toolbar is flagged to open in edit mode, one given an id is not', () => {
    const placed = createAnnotation('text', 10, 10);
    expect(freshTextAnnotations.has(placed.id)).toBe(true);
    expect(freshTextAnnotations.has(createAnnotation('text', 10, 10, 'loaded').id)).toBe(false);
    expect(freshTextAnnotations.has(createAnnotation('rectangle', 10, 10).id)).toBe(false);
  });
});

describe('zone colours', () => {
  it.each(Object.entries(THEMES))('every choice names a colour the %s theme defines', (_, vars) => {
    for (const color of ANNOTATION_COLORS) {
      expect(Object.keys(vars)).toContain(annotationToken(color).match(/--ng-[a-z-]+/)![0]);
    }
  });
});

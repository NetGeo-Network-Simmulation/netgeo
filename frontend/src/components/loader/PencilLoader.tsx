import { useEffect, useRef, useState } from 'react';
import { CAPTIONS, drawStaticWord, startPencil, type PencilParts, type PencilPhase } from './pencilEngine';

interface Props {
  /** Loops until true; then plays the wordmark finale once and calls onDone. Omit for an endless busy indicator. */
  ready?: boolean;
  onDone?: () => void;
  /** Width in px of the drawing (default 330). */
  size?: number;
  caption?: string | false;
  className?: string;
}

// Monochrome pencil, theme tokens only (reads in dark and light).
const PEN = {
  line: { stroke: 'var(--ng-fg)' },
  body: { fill: 'var(--ng-bg-1)', stroke: 'var(--ng-fg)' },
  lead: { fill: 'var(--ng-fg)', stroke: 'none' },
  cap: { fill: 'var(--ng-fg-muted)', stroke: 'var(--ng-fg)' },
  muted: { stroke: 'var(--ng-fg-muted)' },
} as const;

const reduced = () => typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

/** Hand-drawn loader: a pencil sketches globe / topology / map pin, erases, and always ends a cycle with the NetGeo wordmark. */
export default function PencilLoader({ ready = false, onDone, size = 330, caption, className }: Props) {
  const svgRef = useRef<SVGSVGElement>(null);
  const ctl = useRef<ReturnType<typeof startPencil> | null>(null);
  const done = useRef(onDone);
  done.current = onDone;
  const [cap, setCap] = useState(CAPTIONS[0]);
  const [phase, setPhase] = useState<PencilPhase>('scene');
  const still = reduced();

  useEffect(() => {
    const svg = svgRef.current!;
    const q = (id: string) => svg.querySelector(`[data-p="${id}"]`) as never;
    const parts: PencilParts = { svg, art: q('art'), L: q('L'), W: q('W'), A: q('A'), pk: q('pk'), pen: q('pen'), trail: q('trail'), crumbs: q('crumbs') };
    if (still) { drawStaticWord(parts); return; }
    const c = startPencil(parts, {
      onCaption: setCap,
      onPhase: (p) => { setPhase(p); if (p === 'done') done.current?.(); },
    });
    ctl.current = c;
    return () => { c.stop(); ctl.current = null; };
  }, [still]);

  useEffect(() => {
    if (!ready) return;
    if (still) { const t = setTimeout(() => done.current?.(), 300); return () => clearTimeout(t); }
    ctl.current?.setReady();
  }, [ready, still]);

  const maskId = useRef(`ng-mk-${Math.random().toString(36).slice(2, 8)}`).current;
  const text = caption === undefined ? cap : caption;
  return (
    <div className={`flex flex-col items-center gap-2 ${className ?? ''}`} role="status" aria-label="Loading NetGeo" data-phase={still ? 'static' : phase}>
      <svg ref={svgRef} viewBox="0 0 200 200" width={size} height={size} className="overflow-visible text-fg" aria-hidden="true">
        <defs>
          <mask id={maskId} maskUnits="userSpaceOnUse" x="-30" y="-30" width="260" height="260">
            <rect x="-30" y="-30" width="260" height="260" fill="white" />
            <g data-p="trail" />
          </mask>
        </defs>
        <g data-p="art" mask={`url(#${maskId})`}><g data-p="L" /><g data-p="W" /></g>
        <g data-p="A" className="text-accent" />
        <circle data-p="pk" r="4" className="fill-accent" opacity="0" />
        <g data-p="crumbs" />
        <g data-p="pen" strokeWidth="1" style={PEN.line}>
          <polygon points="12,-5 5,-12 35,-42 42,-35" style={PEN.body} />
          <line x1="8.5" y1="-8.5" x2="38.5" y2="-38.5" strokeWidth="1.2" style={PEN.muted} />
          <polygon points="0,0 5,-12 12,-5" style={PEN.body} />
          <polygon points="0,0 2,-5 5,-2" style={PEN.lead} />
          <polygon points="35,-42 39,-46 46,-39 42,-35" style={PEN.body} />
          <polygon points="39,-46 43,-50 50,-43 46,-39" style={PEN.cap} />
        </g>
      </svg>
      {text !== false && <div className="min-h-5 text-[13px] text-fg/55">{still ? '' : text}</div>}
    </div>
  );
}

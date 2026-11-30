import { useEffect } from 'react';
import { Cable, Check, CircleOff, X } from 'lucide-react';
import type { Interface, NodeModel } from '@/api/types';
import { candidatePorts, portCompatibility, type CableChoice } from '@/lib/cablePorts';
import { cn } from '@/lib/cn';
import { useTopologyStore } from '@/store/topologyStore';

/** "CCR2004 ether1": the far end of the link that occupies `portId` (RC8 N07), or undefined while the link is unknown to the store. */
function peerOf(portId: string, linkId: string): string | undefined {
  const { links, nodes } = useTopologyStore.getState();
  const l = links.get(linkId);
  if (!l) return undefined;
  const other = l.a_iface === portId ? l.b_iface : l.a_iface;
  for (const n of nodes.values()) {
    const i = n.interfaces.find((x) => x.id === other);
    if (i) return `${n.name} ${i.name}`;
  }
  return undefined;
}

export function PortPopover({
  node,
  source,
  choice,
  currentLinkId,
  onPick,
  onClose,
}: {
  node: NodeModel;
  source?: Interface;
  choice: CableChoice;
  currentLinkId?: string;
  onPick: (port: Interface) => void;
  onClose: () => void;
}) {
  // an unused combo-port `-sfp` twin is the same physical port as its copper base: not a second choice (RC20 R19-13)
  const ports = candidatePorts(node.interfaces, node.id).filter((p) => !(p.name.endsWith('-sfp') && p.peer_link_id == null && node.interfaces.some((o) => o.name === p.name.slice(0, -4))));
  // Esc cancels the picker (RC5 R14); capture phase so the global handler does not also drop the selection.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      e.stopPropagation();
      onClose();
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [onClose]);
  return (
    <section aria-label={`Choose a port on ${node.name}`} className="glass-strong w-[340px] overflow-hidden rounded-xl border border-fg/15 shadow-glass-lg">
      <header className="flex items-center gap-2 border-b border-fg/10 px-3 py-2.5">
        <Cable className="h-4 w-4 text-fg" />
        <div className="min-w-0 flex-1">
          <h2 title={node.name} className="truncate text-xs font-semibold text-fg">{node.name}</h2>
          <p className="text-[10px] text-fg/45">Choose {source ? 'the destination' : 'a source'} port</p>
        </div>
        <button type="button" onClick={onClose} aria-label="Cancel cable" className="grid h-9 w-9 place-items-center rounded-lg text-fg/50 hover:bg-fg/10 hover:text-fg"><X className="h-4 w-4" /></button>
      </header>
      <div className="ng-scroll max-h-72 space-y-1 overflow-y-auto p-2">
        {ports.map((port) => {
          const compatibility = source ? portCompatibility(source, port, choice) : null;
          const used = port.peer_link_id != null && port.peer_link_id !== currentLinkId;
          const disabled = used || compatibility?.ok === false;
          const reason = used ? `Used by link to ${peerOf(port.id, port.peer_link_id!) ?? 'another device'}` : compatibility?.reason ?? `${port.type}, ${port.speed} Mbps`;
          return (
            <button
              key={port.id}
              type="button"
              disabled={disabled}
              onClick={() => onPick(port)}
              className={cn(
                'flex min-h-12 w-full items-center gap-2 rounded-lg border px-2.5 py-2 text-left transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-fg/60',
                disabled ? 'cursor-not-allowed border-fg/8 bg-fg/[0.025] opacity-45' : 'border-fg/10 bg-recess/25 hover:border-fg/40 hover:bg-fg/8',
              )}
            >
              {disabled ? <CircleOff className="h-4 w-4 shrink-0 text-fg/35" /> : <Check className="h-4 w-4 shrink-0 text-success" />}
              <span className="min-w-0 flex-1">
                <span title={port.name} className="block truncate text-xs font-medium text-fg/85">{port.name}</span>
                <span className="block break-words text-[10px] leading-snug text-fg/45" title={reason}>{reason}</span>
              </span>
              <span className="rounded bg-fg/8 px-1.5 py-0.5 font-mono text-[9px] uppercase text-fg/55">{port.type}</span>
            </button>
          );
        })}
      </div>
    </section>
  );
}

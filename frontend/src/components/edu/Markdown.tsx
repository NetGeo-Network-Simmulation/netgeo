/**
 * Markdown — the small subset activity instructions need (#22): `#`/`##`/`###` headings,
 * `-`/`*` and `1.` lists, blank-line paragraphs, `**bold**`, `*italic*`, `` `code` ``.
 * Builds React elements only (no innerHTML), so author text can never inject markup.
 *
 * ponytail: no links, tables or nesting; swap in a real parser if authors need them.
 */
import type { ReactNode } from 'react';

const INLINE = /(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)/g;

function inline(text: string): ReactNode[] {
  return text.split(INLINE).map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4)
      return <strong key={i} className="font-semibold text-fg/90">{part.slice(2, -2)}</strong>;
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2)
      return <code key={i} className="rounded bg-recess/50 px-1 font-mono text-[12px] text-fg/85">{part.slice(1, -1)}</code>;
    if (part.startsWith('*') && part.endsWith('*') && part.length > 2) return <em key={i}>{part.slice(1, -1)}</em>;
    return part;
  });
}

export function Markdown({ text, className }: { text: string; className?: string }) {
  const blocks: ReactNode[] = [];
  let list = null as { ordered: boolean; items: string[] } | null;
  let para: string[] = [];
  const flush = () => {
    if (para.length) blocks.push(<p key={blocks.length}>{inline(para.join(' '))}</p>);
    para = [];
    if (list) {
      const items = list.items.map((it, i) => <li key={i}>{inline(it)}</li>);
      blocks.push(
        list.ordered
          ? <ol key={blocks.length} className="list-decimal space-y-1 pl-5">{items}</ol>
          : <ul key={blocks.length} className="list-disc space-y-1 pl-5">{items}</ul>,
      );
    }
    list = null;
  };
  for (const raw of text.split('\n')) {
    const line = raw.trim();
    const h = /^(#{1,3})\s+(.*)$/.exec(line);
    const li = /^(?:([-*])|(\d+)\.)\s+(.*)$/.exec(line);
    if (!line) flush();
    else if (h) {
      flush();
      const size = ['text-sm', 'text-[13px]', 'text-xs'][(h[1] ?? '#').length - 1];
      blocks.push(<h4 key={blocks.length} className={`${size} font-semibold text-fg/90`}>{inline(h[2] ?? '')}</h4>);
    } else if (li) {
      const ordered = !!li[2];
      if (para.length || (list && list.ordered !== ordered)) flush();
      list ??= { ordered, items: [] };
      list.items.push(li[3] ?? '');
    } else {
      if (list) flush();
      para.push(line);
    }
  }
  flush();
  return <div className={className}>{blocks}</div>;
}

import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { Markdown } from './Markdown';

describe('Markdown', () => {
  it('renders the instruction subset and escapes raw HTML', () => {
    const html = renderToStaticMarkup(
      <Markdown text={'## Step 1\nAdd **two** routers\n\n- set `ip ospf`\n- *verify*\n1. ping\n<img src=x onerror=alert(1)>'} />,
    );
    expect(html).toContain('<h4');
    expect(html).toContain('<strong class="font-semibold text-fg/90">two</strong>');
    expect(html).toMatch(/<ul[^>]*><li>set <code[^>]*>ip ospf<\/code><\/li><li><em>verify<\/em><\/li><\/ul><ol/);
    expect(html).not.toContain('<img');
    expect(html).toContain('&lt;img');
  });
});

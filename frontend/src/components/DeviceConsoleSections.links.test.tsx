import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { LinksTable } from './DeviceConsoleSections';
import type { LinkModel, NodeModel } from '@/api/types';

const node = (id: string, name: string, ifaces: [string, string, string | null][]) =>
  ({ id, name, interfaces: ifaces.map(([iid, n, peer]) => ({ id: iid, name: n, peer_link_id: peer })) }) as unknown as NodeModel;

describe('LinksTable (F16)', () => {
  it('names the remote from the link list even when the port copy of peer_link_id lags', () => {
    const ccr = node('ccr', 'CCR2116', [['c1', 'ether1', null], ['c2', 'ether2', 'gone']]);
    const cat = node('cat', 'Catalyst9300', [['k1', 'Gi1/0/1', 'L1']]);
    const links = new Map([['L1', { id: 'L1', a_iface: 'c1', b_iface: 'k1' } as LinkModel]]);
    const html = renderToStaticMarkup(<LinksTable node={ccr} links={links} nodesById={new Map([['ccr', ccr], ['cat', cat]])} />);
    expect(html).toContain('Catalyst9300 Gi1/0/1');
    expect(html).not.toContain('Unknown');
  });
});

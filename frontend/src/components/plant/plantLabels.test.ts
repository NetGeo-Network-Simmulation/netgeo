import { describe, expect, it } from 'vitest';
import type { CableMeta } from '@/lib/three/rack3d';
import { cableText } from './plantLabels';

const node = (id: string) => id.toUpperCase(), port = (dev: string, n: number) => `${node(dev)} ge${n}`;
const power = (over: Partial<NonNullable<CableMeta['power']>>, media: string): CableMeta => ({
  name: 'x', devs: ['sw'], live: false, media, stockLengthM: 1.5, power: { domain: 'ac', side: 'B', psuSlot: 'psu2', connector: 'c13', sourceConnector: 'c14', inferred: false, ...over },
});

describe('cableText', () => {
  it('names both ends of a data cable', () => {
    expect(cableText({ name: 'x', devs: ['a', 'b'], live: false, media: 'cat6a', stockLengthM: 2, ends: [{ dev: 'a', port: 1 }, { dev: 'b', port: 3 }] }, node, port)).toBe('A ge1 to B ge3: Cat6A patch cord, 2 m');
    expect(cableText({ name: 'x', devs: ['a'], live: false, media: 'cat6a', ends: [{ dev: 'a', port: 1 }, null] }, node, port)).toBe('A ge1 to outside: Cat6A patch cord');
  });
  it('names the plug of a power cord, and says so when the maker does not publish it', () => {
    expect(cableText(power({ inlet: 'iec-c16' }, 'pwrB'), node, port)).toBe('SW, supply 2, feed B: AC power cord, C15 plug, 1.5 m');
    expect(cableText(power({ domain: 'dc', side: 'A', psuSlot: 'fixed1', inlet: 'dc-two-hole-lug' }, 'pwrDC'), node, port)).toBe('SW, supply 1, feed A: DC -48 V lead, two-hole lugs, 1.5 m');
    expect(cableText(power({ domain: 'dc', inlet: 'dc-ring-lug', unpublished: true }, 'pwrDCrtn'), node, port)).toContain('DC RTN lead, ring lugs (the maker does not say which');
  });
});

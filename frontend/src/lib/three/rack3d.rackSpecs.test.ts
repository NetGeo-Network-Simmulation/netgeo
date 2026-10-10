import { describe, expect, it } from 'vitest';
import { RACK_SPECS } from './rack3d';

describe('vendor rack exterior envelopes', () => {
  it('uses the Rittal TS IT 5508.110 exterior dimensions', () => {
    expect(RACK_SPECS.rittal).toMatchObject({ u: 42, w: 597, d: 1024, h: 1998.5 });
  });

  it('models CPI as the full-depth ZetaFrame instead of a 76mm two-post channel', () => {
    expect(RACK_SPECS.cpi).toMatchObject({ u: 42, w: 600, d: 1000, h: 2017, door: true });
  });
});

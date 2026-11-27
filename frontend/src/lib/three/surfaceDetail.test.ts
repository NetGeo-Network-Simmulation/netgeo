import { describe, expect, it } from 'vitest';
import { finishFor } from './surfaceDetail';

describe('finishFor', () => {
  it('keeps the printed face atlas free of procedural noise', () => {
    expect(finishFor('huawei-ma5800-x7-face')).toBeNull();
    expect(finishFor('huawei-ma5800-x7-shell')).toBe('powder');
    expect(finishFor('x-nickel')).toBe('brushed');
  });
});

import { describe, expect, it } from 'vitest';
import { diffMounts, easeOutCubic, swapFrame, LATCH_S, SLIDE_S } from './hotSwapAnim';
import type { DeviceDef } from './rack3d';

const dev = (mounts: { slotId: string; part: string }[]) => [{ id: 'd1', moduleMounts: mounts } as unknown as DeviceDef];

describe('hot-swap animation', () => {
  it('diffs removed / inserted / swapped slots and ignores blanks', () => {
    expect(diffMounts(undefined, dev([]))).toEqual([]);
    expect(diffMounts(dev([{ slotId: 'psu1', part: 'P' }]), dev([{ slotId: 'psu1', part: 'PSU-BLANK' }]))).toEqual([
      { dev: 'd1', slotId: 'psu1', part: 'P', kind: 'remove' }]);
    expect(diffMounts(dev([{ slotId: 'psu1', part: 'PSU-BLANK' }]), dev([{ slotId: 'psu1', part: 'P' }]))).toEqual([
      { dev: 'd1', slotId: 'psu1', part: 'P', kind: 'insert' }]);
    expect(diffMounts(dev([{ slotId: 'psu1', part: 'P' }]), dev([{ slotId: 'psu1', part: 'P' }]))).toEqual([]);
  });
  it('eases out and fades on removal, reverses on insertion', () => {
    expect(easeOutCubic(0.5)).toBeGreaterThan(0.5);
    expect(swapFrame('remove', 0)).toMatchObject({ offset: 0, opacity: 1, done: false });
    const end = swapFrame('remove', LATCH_S + SLIDE_S);
    expect(end).toMatchObject({ offset: 1, opacity: 0, done: true });
    expect(swapFrame('insert', 0).offset).toBe(1);
    expect(swapFrame('insert', LATCH_S + SLIDE_S)).toMatchObject({ offset: 0, opacity: 1, done: true });
  });
});

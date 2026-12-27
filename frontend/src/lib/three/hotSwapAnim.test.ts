import { describe, expect, it } from 'vitest';
import { diffMounts, easeInOut, swapFrame, LATCH_S, SLIDE_S } from './hotSwapAnim';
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
  it('starts and stops gently, reverses on insertion', () => {
    expect([easeInOut(0), easeInOut(0.5), easeInOut(1)]).toEqual([0, 0.5, 1]);
    expect(swapFrame('remove', 0)).toMatchObject({ offset: 0, shown: true, done: false });
    const end = swapFrame('remove', LATCH_S + SLIDE_S);
    expect(end).toMatchObject({ offset: 1, done: true });
    expect(swapFrame('insert', 0).offset).toBe(1);
    expect(swapFrame('insert', LATCH_S + SLIDE_S)).toMatchObject({ offset: 0, shown: true, done: true });
    expect(swapFrame('insert', -0.5).shown).toBe(false); // waits for the old part to come out
  });
});

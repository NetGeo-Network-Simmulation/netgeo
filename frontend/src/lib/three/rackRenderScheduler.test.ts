import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  createRackRenderScheduler,
  rackPixelRatio,
  type RackAnimationMode,
} from './rackRenderScheduler';

let frames: Map<number, FrameRequestCallback>;
let nextFrame: number;

const runFrame = (now: number) => {
  const [id, callback] = frames.entries().next().value as [number, FrameRequestCallback];
  frames.delete(id);
  callback(now);
};

describe('rack render scheduling', () => {
  beforeEach(() => {
    frames = new Map();
    nextFrame = 1;
    vi.useFakeTimers();
    vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
      const id = nextFrame++;
      frames.set(id, callback);
      return id;
    });
    vi.stubGlobal('cancelAnimationFrame', (id: number) => frames.delete(id));
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('caps the rack device pixel ratio at 1.5', () => {
    expect(rackPixelRatio(2)).toBe(1.5);
    expect(rackPixelRatio(1.25)).toBe(1.25);
    expect(rackPixelRatio(undefined)).toBe(1);
  });

  it('renders a settled scene on demand and stops until the next invalidation', () => {
    let mode: RackAnimationMode = 'none';
    const renderer = vi.fn();
    const scheduler = createRackRenderScheduler(renderer, () => mode);

    scheduler.invalidate();
    scheduler.invalidate();
    expect(frames.size).toBe(1);
    runFrame(16);
    expect(renderer).toHaveBeenCalledTimes(1);
    expect(frames.size).toBe(0);
    expect(vi.getTimerCount()).toBe(0);

    scheduler.invalidate();
    runFrame(32);
    expect(renderer).toHaveBeenCalledTimes(2);

    mode = 'slow';
    scheduler.invalidate();
    runFrame(48);
    expect(renderer).toHaveBeenCalledTimes(3);
    vi.advanceTimersByTime(249);
    expect(renderer).toHaveBeenCalledTimes(3);
    vi.advanceTimersByTime(1);
    expect(renderer).toHaveBeenCalledTimes(4);

    mode = 'none';
    scheduler.invalidate();
    runFrame(64);
    expect(renderer).toHaveBeenCalledTimes(5);
    vi.advanceTimersByTime(1_000);
    expect(renderer).toHaveBeenCalledTimes(5);
    scheduler.dispose();
  });
});

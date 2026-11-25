export const RACK_MAX_PIXEL_RATIO = 1.5;
export const RACK_SLOW_RENDER_MS = 250;
export const RACK_ANIMATION_FRAME_MS = 1000 / 30;

export type RackAnimationMode = 'full' | 'slow' | 'none';

export function rackPixelRatio(devicePixelRatio: number | undefined): number {
  return Math.min(devicePixelRatio || 1, RACK_MAX_PIXEL_RATIO);
}

/** Coalesces invalidations into one frame and stops scheduling entirely at rest. */
export function createRackRenderScheduler(
  render: (now: number) => void,
  animationMode: () => RackAnimationMode,
) {
  let frame = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let timerMode: 'full' | 'slow' | null = null;
  let stopped = false;
  let lastDraw = Number.NEGATIVE_INFINITY;

  const draw = (now: number) => {
    if (stopped) return;
    frame = 0;
    timer = undefined;
    timerMode = null;
    render(now);
    lastDraw = now;
    const mode = animationMode();
    if (mode === 'full') {
      const wait = Math.max(0, lastDraw + RACK_ANIMATION_FRAME_MS - performance.now());
      timerMode = 'full';
      timer = setTimeout(() => draw(performance.now()), wait);
    }
    else if (mode === 'slow') {
      timerMode = 'slow';
      timer = setTimeout(() => draw(performance.now()), RACK_SLOW_RENDER_MS);
    }
  };

  const invalidate = () => {
    if (stopped) return;
    if (frame) return;
    if (timer !== undefined && timerMode === 'full') return;
    if (timer !== undefined) clearTimeout(timer);
    timer = undefined;
    timerMode = null;
    if (!frame) frame = requestAnimationFrame(draw);
  };

  const dispose = () => {
    stopped = true;
    if (frame) cancelAnimationFrame(frame);
    if (timer !== undefined) clearTimeout(timer);
    frame = 0;
    timer = undefined;
    timerMode = null;
  };

  return { invalidate, dispose };
}

export const RACK_MAX_PIXEL_RATIO = 1.5;
export const RACK_SLOW_RENDER_MS = 250;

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
  let stopped = false;

  const draw = (now: number) => {
    if (stopped) return;
    frame = 0;
    timer = undefined;
    render(now);
    const mode = animationMode();
    if (mode === 'full') frame = requestAnimationFrame(draw);
    else if (mode === 'slow') timer = setTimeout(() => draw(performance.now()), RACK_SLOW_RENDER_MS);
  };

  const invalidate = () => {
    if (stopped) return;
    if (timer !== undefined) {
      clearTimeout(timer);
      timer = undefined;
    }
    if (!frame) frame = requestAnimationFrame(draw);
  };

  const dispose = () => {
    stopped = true;
    if (frame) cancelAnimationFrame(frame);
    if (timer !== undefined) clearTimeout(timer);
    frame = 0;
    timer = undefined;
  };

  return { invalidate, dispose };
}

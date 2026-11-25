export type RackCameraPose = { az: number; span: number; cx: number; cy: number };

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

/** Zoom an orthographic rack pose while keeping the world point under the pointer fixed. */
export function zoomCameraAtCursor(
  pose: RackCameraPose,
  ndc: { x: number; y: number },
  factor: number,
  aspect: number,
  elevation: number,
  minSpan = 0.08,
  maxSpan = Number.POSITIVE_INFINITY,
): RackCameraPose {
  const span = clamp(pose.span * factor, minSpan, maxSpan);
  const yaw = Math.cos(pose.az);
  if (Math.abs(yaw) < 1e-6) return { ...pose, span };
  const xOffset = ndc.x * aspect * (pose.span - span) / yaw;
  const yOffset = ndc.y * (pose.span - span) / Math.cos(elevation);
  return { az: pose.az, span, cx: pose.cx + xOffset, cy: pose.cy + yOffset };
}

/** Pan in screen pixels; the content follows the pointer. */
export function panCameraByPixels(
  pose: RackCameraPose,
  dx: number,
  dy: number,
  viewportWidth: number,
  viewportHeight: number,
  aspect: number,
  elevation: number,
): RackCameraPose {
  const perX = 2 * pose.span * aspect / Math.max(1, viewportWidth) / Math.max(0.1, Math.cos(pose.az));
  const perY = 2 * pose.span / Math.max(1, viewportHeight) / Math.max(0.1, Math.cos(elevation));
  return { ...pose, cx: pose.cx - dx * perX, cy: pose.cy + dy * perY };
}

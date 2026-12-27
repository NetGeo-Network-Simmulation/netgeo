export type RackCameraPose = {
  az: number; span: number; cx: number; cy: number;
  /** Look-at depth: set when something else than the rack row (which stands on z = 0) is in view. */
  cz?: number;
  elev?: number;
  /** Metres in front of the look-at point beyond which nothing is drawn, so what stands in between does not hide it. */
  clear?: number;
};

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
  if (pose.cz === undefined && Math.abs(yaw) < 1e-6) return { ...pose, span };
  const side = ndc.x * aspect * (pose.span - span);
  const yOffset = ndc.y * (pose.span - span) / Math.cos(elevation);
  if (pose.cz !== undefined) return { ...pose, span, cx: pose.cx + side * yaw, cz: pose.cz - side * Math.sin(pose.az), cy: pose.cy + yOffset };
  return { ...pose, span, cx: pose.cx + side / yaw, cy: pose.cy + yOffset };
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
  const metres = 2 * pose.span * aspect / Math.max(1, viewportWidth), perX = metres / Math.max(0.1, Math.cos(pose.az));
  const perY = 2 * pose.span / Math.max(1, viewportHeight) / Math.max(0.1, Math.cos(elevation));
  if (pose.cz !== undefined) return { ...pose, cx: pose.cx - dx * metres * Math.cos(pose.az), cz: pose.cz + dx * metres * Math.sin(pose.az), cy: pose.cy + dy * perY };
  return { ...pose, cx: pose.cx - dx * perX, cy: pose.cy + dy * perY };
}

/** Keep the look-at point within `side` metres of the middle and between the floor and `top`. */
export function clampPose(pose: RackCameraPose, side: number, top: number): RackCameraPose {
  return { ...pose, cx: clamp(pose.cx, -side, side), cy: clamp(pose.cy, 0, top), ...(pose.cz === undefined ? {} : { cz: clamp(pose.cz, -side, side) }) };
}

/** Name of the marker of the center of gravity among the parts of a view. */
export const CG = "mass_properties";

/** A place on the body that a part may take [m from the nose]. */
export interface Travel {
  position: number;
  low: number;
  high: number;
}

type Point = [number, number, number];

/**
 * Distance along the x axis, from `origin`, of the point closest to a ray.
 * Returns null when the ray runs along the axis and so points at no single place on it.
 */
export function alongAxis(origin: Point, from: Point, direction: Point): number | null {
  const between = origin.map((value, i) => value - from[i]!) as Point;
  const dot = (a: Point, b: Point) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const length = dot(direction, direction);
  const slope = direction[0];
  const spread = length - slope * slope;
  if (spread < 1e-6 * length) return null;
  return (slope * dot(direction, between) - length * between[0]) / spread;
}

/** A round step for dragging: 1 cm on a vehicle of a few meters. */
export function dragStep(length: number): number {
  return length > 0 ? 10 ** (Math.floor(Math.log10(length)) - 2) : 0.01;
}

/** The nearest multiple of a step, without the noise of the arithmetic. */
export function snap(value: number, step: number): number {
  const digits = Math.max(0, Math.ceil(-Math.log10(step)));
  return Number((Math.round(value / step) * step).toFixed(digits)) + 0;
}

/** Position after dragging by `shift`, on a round step and inside the allowed range. */
export function dragTo({ position, low, high }: Travel, shift: number, step: number): number {
  return Math.min(high, Math.max(low, snap(position + shift, step)));
}

import type { Metric, Series, SeriesColumn } from "../api/client";

/** Values of the swept variable, or an empty list for an outline. */
export function sweptValues(series: Series): number[] {
  const column = series.columns.find((item) => item.name === series.x);
  return (column?.values ?? []) as number[];
}

/** Quantities that depend on the swept variable. A column that never changes says nothing. */
export function dependentColumns(series: Series): SeriesColumn[] {
  const others = series.columns.filter((column) => column.name !== series.x);
  // Of a flight, the altitude and the speeds matter most.
  if (series.flight) others.sort((a, b) => Number(a.name === "x_m") - Number(b.name === "x_m"));
  const varying = others.filter((column) => new Set(column.values).size > 1);
  return varying.length > 0 ? varying : others;
}

/** Whether the slider should stop only at whole numbers, such as a count of shocks. */
export function countsWholeNumbers(column: SeriesColumn): boolean {
  return !column.unit && column.values.length <= 30 && column.values.every(Number.isInteger);
}

/** Linear interpolation in samples sorted by `xs`. Null next to a missing sample. */
export function interpolate(xs: number[], ys: (number | null)[], x: number): number | null {
  if (xs.length === 0) return null;
  let low = 0;
  let high = xs.length - 1;
  if (x <= xs[low]!) return ys[low] ?? null;
  if (x >= xs[high]!) return ys[high] ?? null;
  while (high - low > 1) {
    const middle = (low + high) >> 1;
    if (xs[middle]! <= x) low = middle;
    else high = middle;
  }
  const [a, b] = [ys[low], ys[high]];
  if (a === null || a === undefined || b === null || b === undefined) return null;
  return a + ((b - a) * (x - xs[low]!)) / (xs[high]! - xs[low]!);
}

/** Where the slider starts: the condition of the run itself, the last event on the way, or the middle. */
export function startPosition(series: Series, metrics: Metric[]): number {
  const xs = sweptValues(series);
  const [first, last] = [xs[0] ?? 0, xs.at(-1) ?? 0];
  const own = metrics.find((metric) => metric.name === series.x || `${metric.name}_deg` === series.x)?.value;
  if (own !== null && own !== undefined && own >= first && own <= last) return own;
  const events = (series.markers ?? []).filter((event) => event.x > first && event.x < last);
  return events.at(-1)?.x ?? (first + last) / 2;
}

/** Largest magnitude in a column, which decides its unit and digits. */
export function largest(values: (number | null)[]): number {
  return values.reduce<number>((top, value) => Math.max(top, Math.abs(value ?? 0)), 0);
}

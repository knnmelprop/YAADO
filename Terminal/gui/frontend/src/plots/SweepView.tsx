import { lazy, Suspense, useMemo, useState } from "react";
import type { Metric, Series } from "../api/client";
import { midSentence, readoutDigits, scaleFor } from "../format";
import { countsWholeNumbers, dependentColumns, interpolate, largest, startPosition, sweptValues } from "./sweep";

const Plot = lazy(() => import("./Plot"));

const SMALL = 176;
const LARGE = 380;
const READOUTS = 5;

/** A sweep: readouts at the slider's position above one plot per quantity. */
export default function SweepView({ series, metrics }: { series: Series; metrics: Metric[] }) {
  const xs = useMemo(() => sweptValues(series), [series]);
  const [enlarged, setEnlarged] = useState<string | null>(null);

  const swept = series.columns.find((column) => column.name === series.x)!;
  const whole = countsWholeNumbers(swept);
  const [at, setAt] = useState(() => {
    const start = startPosition(series, metrics);
    return whole ? Math.round(start) : start;
  });
  const xScale = scaleFor(swept.unit, largest(swept.values));
  const scaledXs = useMemo(() => xs.map((x) => x / xScale.scale), [xs, xScale.scale]);
  const columns = useMemo(
    () =>
      dependentColumns(series).map((column) => {
        const top = largest(column.values);
        const scale = scaleFor(column.unit, top);
        return {
          ...column,
          ...scale,
          digits: readoutDigits(top / scale.scale),
          scaled: column.values.map((value) => (value === null ? null : value / scale.scale)),
        };
      }),
    [series],
  );

  const [first, last] = [xs[0]!, xs.at(-1)!];
  const within = (x: number) => Math.max(first, Math.min(last, whole ? Math.round(x) : x));
  const values = columns.map((column) => interpolate(xs, column.scaled, at));
  const share = (at - first) / (last - first);
  const xDigits = whole ? 0 : readoutDigits(largest(swept.values) / xScale.scale);
  const readX = (x: number) => (x / xScale.scale).toFixed(xDigits);

  return (
    <div className="sweep">
      <div className="readouts" aria-live="off">
        <Readout label={swept.label} value={readX(at)} unit={xScale.unit} />
        {columns.slice(0, READOUTS).map((column, index) => (
          <Readout
            key={column.name}
            label={column.label}
            value={values[index]?.toFixed(column.digits) ?? "n/a"}
            unit={column.unit}
          />
        ))}
      </div>
      <div className="scrub-box" style={{ "--share": share } as React.CSSProperties}>
        <Events series={series} first={first} last={last} read={(x) => `${readX(x)} ${xScale.unit}`} pick={setAt} />
        <input
          className="scrub"
          type="range"
          min={first}
          max={last}
          step={whole ? 1 : (last - first) / 1000}
          value={at}
          aria-label={swept.label}
          aria-valuetext={`${readX(at)} ${xScale.unit}`}
          onChange={(event) => setAt(Number(event.target.value))}
        />
      </div>
      <div className="plots">
        {columns.map((column, index) => (
          <section key={column.name} className={enlarged === column.name ? "plot large" : "plot"}>
            <h4>
              <button
                type="button"
                aria-pressed={enlarged === column.name}
                title={enlarged === column.name ? "Shrink" : "Enlarge"}
                onClick={() => setEnlarged(enlarged === column.name ? null : column.name)}
              >
                {column.label}
                {column.unit && <span>, {column.unit}</span>}
              </button>
              <span className="mono">{values[index]?.toFixed(column.digits) ?? "n/a"}</span>
            </h4>
            <Suspense fallback={<div style={{ height: SMALL }} />}>
              <Plot
                label={`${column.label} against ${midSentence(swept.label)}`}
                x={scaledXs}
                y={column.scaled}
                yUnit={column.unit}
                at={at / xScale.scale}
                atText={`${readX(at)} ${xScale.unit}`.trim()}
                value={values[index]}
                height={enlarged === column.name ? LARGE : SMALL}
                onPick={(x) => setAt(within(x * xScale.scale))}
              />
            </Suspense>
          </section>
        ))}
      </div>
      <p className="hint">
        Against {midSentence(swept.label)}
        {xScale.unit && ` in ${xScale.unit}`}. Drag the line to move it, or drag elsewhere in a plot to zoom. Double-click the plot or press Space to go back.
      </p>
    </div>
  );
}

/** A large live number. */
export function Readout({ label, value, unit }: { label: string; value: string; unit: string }) {
  return (
    <div className="readout">
      <div className="readout-label">{label}</div>
      <div className="readout-value">
        {value}
        {unit && <span> {unit}</span>}
      </div>
    </div>
  );
}

function Events(props: {
  series: Series;
  first: number;
  last: number;
  read: (x: number) => string;
  pick: (x: number) => void;
}) {
  const { series, first, last, read, pick } = props;
  const events = spreadOut(series.markers ?? [], (last - first) * 0.16);
  if (events.length === 0) return null;
  return (
    <div className="events">
      {events.map((event) => {
        const share = (event.x - first) / (last - first);
        return (
          <button
            key={event.label}
            type="button"
            style={{ "--share": share, "--shift": `${-100 * Math.max(0, Math.min(1, share * 1.6 - 0.3))}%` } as React.CSSProperties}
            onClick={() => pick(event.x)}
          >
            {event.label} <span>{read(event.x)}</span>
          </button>
        );
      })}
    </div>
  );
}

/** Drop events that would be written over an earlier one. */
function spreadOut<T extends { x: number }>(events: T[], gap: number): T[] {
  const kept: T[] = [];
  for (const event of events) if (kept.length === 0 || event.x - kept.at(-1)!.x >= gap) kept.push(event);
  return kept;
}

/** An outline, such as an airfoil section, drawn to scale. */
export function OutlineView({ series }: { series: Series }) {
  const [x, y] = series.columns;
  if (!x || !y) return null;
  return (
    <Suspense fallback={<div style={{ height: 220 }} />}>
      <Plot
        label={series.label}
        x={x.values as number[]}
        y={y.values}
        yUnit={y.unit}
        equal
        height={220}
      />
    </Suspense>
  );
}


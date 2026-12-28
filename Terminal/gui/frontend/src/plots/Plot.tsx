import * as Plotly from "plotly.js-basic-dist-min";
import { useEffect, useRef, useState } from "react";
import { ACCENT, usePalette } from "../theme";
import { holdLine } from "./line";
import { useZoom } from "./zoom";

export interface PlotProps {
  label: string;
  x: number[];
  y: (number | null)[];
  yUnit: string;
  /** Marked position along x. */
  at?: number;
  /** Marked position as text, shown below the line while it is dragged. */
  atText?: string;
  /** Value at the marked position. */
  value?: number | null;
  /** Same scale on both axes, for outlines. */
  equal?: boolean;
  height: number;
  /** Whether the line is being drawn up to the marked position. The rest of it is then faint. */
  drawing?: boolean;
  onPick?: (x: number) => void;
  /** Tells whether the pointer holds the marked line. */
  onHold?: (held: boolean) => void;
}

const FONT = "'DM Mono', monospace";

/** One interactive line plot: hover for values, drag the marked line, drag elsewhere to zoom, double-click or Space to go back. */
export default function Plot({ label, x, y, yUnit, at, atText, value, equal, height, drawing, onPick, onHold }: PlotProps) {
  const box = useRef<HTMLDivElement>(null);
  const [held, setHeld] = useState(false);
  const marked = useRef(at);
  marked.current = at;
  /** Where the line was before a click, for the case that it becomes a double-click. */
  const before = useRef(at);
  const pick = useRef(onPick);
  pick.current = onPick;
  const report = useRef(onHold);
  report.current = onHold;
  const palette = usePalette();
  const { reset, check } = useZoom(box, equal ? null : [x[0]!, x.at(-1)!]);

  useEffect(() => {
    const element = box.current as Plotly.PlotlyHTMLElement | null;
    if (!element) return;
    const axis = {
      gridcolor: palette.grid,
      zerolinecolor: palette.line,
      linecolor: palette.line,
      tickfont: { family: FONT, size: 12, color: palette.muted },
      nticks: 6,
      automargin: true,
    };
    const suffix = (unit: string) => (unit ? ` ${unit}` : "");
    void Plotly.react(
      element,
      [
        {
          x,
          y,
          mode: x.length < 12 ? "lines+markers" : "lines",
          line: { color: palette.text, width: 1.8 },
          marker: { color: palette.text, size: 5 },
          hovertemplate: `%{y:.4~g}${suffix(yUnit)}<extra></extra>`,
        },
      ],
      {
        height,
        margin: { l: 8, r: 10, t: 6, b: 8 },
        paper_bgcolor: "rgba(0,0,0,0)",
        plot_bgcolor: "rgba(0,0,0,0)",
        showlegend: false,
        dragmode: "zoom",
        // Anywhere above or below the line counts, so a click need not hit it.
        hovermode: equal ? "closest" : "x",
        hoverlabel: { bgcolor: palette.text, bordercolor: palette.text, font: { family: FONT, size: 12, color: palette.bg } },
        xaxis: { ...axis, showgrid: false, hoverformat: ".4~g", ...(equal ? {} : { range: [x[0], x.at(-1)] }) },
        yaxis: { ...axis, rangemode: "normal", ...(equal ? { scaleanchor: "x" } : {}) },
      },
      { displayModeBar: false, responsive: true, showTips: false, doubleClick: false },
    ).then((plot) => {
      plot.removeAllListeners("plotly_click");
      plot.on("plotly_click", (event) => {
        const picked = event.points[0]?.x;
        if (typeof picked === "number") pick.current?.(picked);
      });
      plot.removeAllListeners("plotly_doubleclick");
      plot.on("plotly_doubleclick", reset);
      plot.removeAllListeners("plotly_relayout");
      plot.on("plotly_relayout", (change) => {
        if (Object.keys(change).some((key) => key.includes("axis"))) check();
      });
      check();
    });
  }, [x, y, yUnit, equal, height, palette, reset, check]);

  // The marker is made of shapes: Plotly redraws them without a look at the data, so moving it stays smooth.
  useEffect(() => {
    const element = box.current;
    if (!element || at === undefined) return;
    const shapes: Partial<Plotly.Shape>[] = [];
    // Covers what is still to come.
    if (drawing) shapes.push({ type: "rect", x0: at, x1: x.at(-1), yref: "paper", y0: 0, y1: 1, fillcolor: palette.bg, opacity: 0.8, line: { width: 0 } });
    shapes.push({ type: "line", x0: at, x1: at, yref: "paper", y0: 0, y1: 1, line: { color: palette.playhead, width: 1.5 } });
    if (value !== null && value !== undefined) {
      const size = { x0: -4.5, x1: 4.5, y0: -4.5, y1: 4.5 };
      shapes.push({ type: "circle", xsizemode: "pixel", ysizemode: "pixel", xanchor: at, yanchor: value, ...size, fillcolor: palette.playhead, line: { width: 0 } });
    }
    void Plotly.relayout(element, {
      shapes,
      annotations: held && atText
        ? [{ x: at, y: 0, yref: "paper", yanchor: "top", yshift: -3, showarrow: false, text: atText, bgcolor: ACCENT, borderpad: 3, font: { family: FONT, size: 12, color: "#000" } }]
        : [],
    });
  }, [at, atText, held, value, x, y, palette, height, drawing]);

  useEffect(() => {
    const element = box.current;
    if (!element) return;
    return holdLine(element, () => marked.current, (position) => pick.current?.(position), (now) => {
      setHeld(now);
      report.current?.(now);
    });
  }, []);

  useEffect(() => {
    const element = box.current;
    return () => {
      if (element) Plotly.purge(element);
    };
  }, []);

  return (
    <div ref={box} role="img" aria-label={label} style={{ height }}
      // Plotly keeps the focus where it was, so Space would press that button again.
      onPointerDown={() => (document.activeElement as HTMLElement | null)?.blur()}
      onMouseDownCapture={(event) => {
        if (event.detail === 1) before.current = marked.current;
      }}
      onDoubleClick={() => {
        // Plotly does not hear presses on the marked line.
        reset();
        if (before.current !== undefined) pick.current?.(before.current);
      }} />
  );
}

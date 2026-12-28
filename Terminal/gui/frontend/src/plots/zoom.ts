import * as Plotly from "plotly.js-basic-dist-min";
import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import { useKeys } from "../keys";
import { useSession } from "../session";

const HINT = "Plot zoomed in. Double-click it or press Space to go back.";

/** What resets each plot that is zoomed in now. */
const zoomed = new Set<() => void>();

function resetAll(): void {
  for (const reset of [...zoomed]) reset();
}

type Axes = Pick<Partial<Plotly.Layout>, "xaxis" | "yaxis">;

/** Whether a plot shows less than all of its data. Without `full`, the plot chooses both ranges itself. */
export function isZoomed({ xaxis, yaxis }: Axes, full: [number, number] | null): boolean {
  if (!yaxis?.autorange) return true;
  if (!full) return !xaxis?.autorange;
  const range = xaxis?.range ?? full;
  const slack = Math.abs(full[1] - full[0]) * 1e-9;
  return full.some((edge, index) => Math.abs(Number(range[index]) - edge) > slack);
}

/**
 * Show how to leave the zoom of a plot, and let Space do it for all plots.
 *
 * @param full Range of x that shows all data, or null to leave it to the plot.
 * @returns `reset`, and `check` to call after each change of the axes.
 */
export function useZoom(box: RefObject<HTMLDivElement | null>, full: [number, number] | null) {
  const { notify } = useSession();
  const [zoomedIn, setZoomedIn] = useState(false);
  const range = useRef(full);
  range.current = full;
  const hideHint = useRef(() => {});

  const reset = useCallback(() => {
    if (!box.current) return;
    const x = range.current ? { "xaxis.range": [...range.current] } : { "xaxis.autorange": true };
    void Plotly.relayout(box.current, { ...x, "yaxis.autorange": true } as Partial<Plotly.Layout>);
  }, [box]);
  const check = useCallback(() => {
    const layout = (box.current as Plotly.PlotlyHTMLElement | null)?.layout;
    if (!layout) return;
    const now = isZoomed(layout, range.current);
    setZoomedIn(now);
    hideHint.current();
    hideHint.current = now ? notify(HINT, { label: "Reset zoom", run: resetAll }) : () => {};
    if (now) zoomed.add(reset);
    else zoomed.delete(reset);
  }, [box, notify, reset]);

  useKeys(zoomedIn ? { " ": resetAll } : {});
  useEffect(
    () => () => {
      zoomed.delete(reset);
      hideHint.current();
    },
    [reset],
  );
  return { reset, check };
}

import type { PlotlyHTMLElement } from "plotly.js-basic-dist-min";

/** Reach of the marked line on both sides [px]. A finger is less exact than a mouse. */
const REACH = { mouse: 8, touch: 22 };

export interface Axis {
  /** Edges of the plot in the window [px]. */
  left: number;
  right: number;
  /** Values at these edges. */
  from: number;
  to: number;
}

export function toPixel({ left, right, from, to }: Axis, value: number): number {
  return left + ((value - from) / (to - from)) * (right - left);
}

/** Value at a place in the window, inside the visible part of the axis. */
export function toValue({ left, right, from, to }: Axis, pixel: number): number {
  const share = Math.max(0, Math.min(1, (pixel - left) / (right - left)));
  return from + share * (to - from);
}

/** The horizontal axis as it is drawn now, also after zooming. */
function axisOf(element: HTMLElement): (Axis & { top: number; bottom: number }) | null {
  const range = (element as PlotlyHTMLElement).layout?.xaxis?.range;
  const area = element.querySelector(".nsewdrag")?.getBoundingClientRect();
  if (!range || !area || area.width === 0) return null;
  return { left: area.left, right: area.right, top: area.top, bottom: area.bottom, from: Number(range[0]), to: Number(range[1]) };
}

/**
 * Let the pointer drag the marked line of a plot. Presses beside the line go on to Plotly.
 *
 * @returns A function that ends it.
 */
export function holdLine(
  element: HTMLElement,
  position: () => number | undefined,
  move: (value: number) => void,
  report: (held: boolean) => void,
): () => void {
  /** Distance from the pointer to the line when it was grabbed, so that the line does not jump. */
  let grip: number | null = null;

  const distance = (event: PointerEvent): number | null => {
    const at = position();
    const axis = axisOf(element);
    if (at === undefined || !axis || event.clientY < axis.top || event.clientY > axis.bottom) return null;
    if (at < Math.min(axis.from, axis.to) || at > Math.max(axis.from, axis.to)) return null;
    const away = event.clientX - toPixel(axis, at);
    return Math.abs(away) <= (event.pointerType === "touch" ? REACH.touch : REACH.mouse) ? away : null;
  };
  const down = (event: PointerEvent) => {
    grip = event.button === 0 ? distance(event) : null;
    if (grip === null) return;
    element.setPointerCapture(event.pointerId);
    element.classList.add("held");
    report(true);
  };
  const drag = (event: PointerEvent) => {
    if (grip === null) {
      if (!event.buttons) element.classList.toggle("on-line", distance(event) !== null);
      return;
    }
    const axis = axisOf(element);
    if (axis) move(toValue(axis, event.clientX - grip));
  };
  const up = () => {
    if (grip === null) return;
    grip = null;
    element.classList.remove("held");
    report(false);
  };
  // Plotly starts a zoom from these.
  const block = (event: Event) => {
    if (grip === null) return;
    event.stopPropagation();
    event.preventDefault();
  };
  const blocked = ["mousedown", "mousemove", "touchstart", "touchmove"] as const;
  const early = { capture: true, passive: false };

  element.addEventListener("pointerdown", down, true);
  element.addEventListener("pointermove", drag, true);
  element.addEventListener("pointerup", up, true);
  element.addEventListener("pointercancel", up, true);
  for (const name of blocked) element.addEventListener(name, block, early);
  return () => {
    element.removeEventListener("pointerdown", down, true);
    element.removeEventListener("pointermove", drag, true);
    element.removeEventListener("pointerup", up, true);
    element.removeEventListener("pointercancel", up, true);
    for (const name of blocked) element.removeEventListener(name, block, early);
  };
}

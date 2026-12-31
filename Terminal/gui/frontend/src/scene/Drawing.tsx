import { memo, useEffect, useImperativeHandle, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode, type Ref } from "react";
import type { VehicleDetail, Wing } from "../api/client";
import { formatNumber } from "../format";
import { CG, dragStep, dragTo, snap, type Travel } from "./drag";
import { changesOf, dragHandle, handlesOf, keyStep, type Handle } from "./handles";
import { controlOutline, placedSections } from "./planform";
import { arrange, boundsOf, project, silhouette, unproject, wingMesh, type Mesh, type PlacedView, type Point, type Sheet } from "./sheet";
import type { ViewerHandle } from "./Viewer";

export interface DrawingProps {
  vehicle: VehicleDetail;
  /** Names of the selected components. */
  selected: string[];
  onPick: (name: string, add: boolean) => void;
  /** Parts that can be dragged along the body. Without it, the drawing is read-only. */
  travel?: Record<string, Travel>;
  /** Save a dragged part. */
  onMove: (name: string, position: number) => Promise<unknown>;
  /** Save new values of a wing. */
  onShape: (name: string, changes: Partial<Wing>) => Promise<unknown>;
  /** Neutral point from the nose [m]. */
  neutralPoint?: number | null;
  /** What stands in the free corner of the sheet. */
  children?: ReactNode;
  handle?: Ref<ViewerHandle>;
}

interface Part {
  name: string;
  mesh: Mesh;
  wing?: Wing;
}

/** What is under the pointer until it is saved: a wing with new values, or a part moved along the body. */
interface Draft {
  name: string;
  wing?: Wing;
  shift?: number;
  text: string;
  problem?: boolean;
  /** Where to write the text [px]. */
  at: [number, number];
}

/** Title block [px]. Narrower sheets have it below them instead. */
const BLOCK = { width: 240, height: 272 };
const NARROW_PX = 640;
const CLICK_PX = 4;
const KEY_DELAY_MS = 500;
const ARROWS: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
const WHOLE = { factor: 1, x: 0, y: 0 };

export const isWing = (component: { type?: string }): component is Wing => component.type === "wing";

/** Parts to draw. Wings come from their values, so that they can change under the pointer. */
function partsOf({ config, shape }: VehicleDetail): Part[] {
  const surfaces = Object.entries(config.aero_surfaces ?? {});
  const wings = surfaces.flatMap(([name, component]) =>
    isWing(component) && typeof component.root_le_from_nose === "number" ? [{ name, wing: component, mesh: wingMesh(component) }] : [],
  );
  const others = shape.parts.filter((part) => !surfaces.some(([name, component]) => name === part.name && isWing(component)));
  return [...others.map((part) => ({ name: part.name, mesh: part })), ...wings];
}

/** Top, side and rear view of a vehicle on one sheet, on which wings can be shaped by hand. */
export default function Drawing(props: DrawingProps) {
  const { vehicle, selected, onPick, travel, onMove, onShape, neutralPoint, children, handle } = props;
  const box = useRef<HTMLDivElement>(null);
  const svg = useRef<SVGSVGElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const [draft, setDraft] = useState<Draft | null>(null);
  const [zoom, setZoom] = useState(WHOLE);
  const parts = useMemo(() => partsOf(vehicle), [vehicle]);
  const narrow = size.width < NARROW_PX;
  const sheet = useMemo<Sheet | null>(
    () => (size.width && size.height ? zoomed(arrange(boundsOf(parts.map((part) => part.mesh)), size.width, size.height, narrow ? { width: 0, height: 0 } : BLOCK), zoom) : null),
    [parts, size, narrow, zoom],
  );
  const step = dragStep(vehicle.shape.length || Math.max(...parts.map(({ wing }) => wing?.span ?? 0), 0));

  useEffect(() => {
    const element = box.current!;
    const measure = () => setSize({ width: element.clientWidth, height: element.clientHeight });
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  // The wheel zooms once the drawing has the focus. Otherwise it scrolls the page.
  useEffect(() => {
    const element = svg.current!;
    const wheel = (event: WheelEvent) => {
      if (!element.contains(document.activeElement)) return;
      event.preventDefault();
      const { left, top } = element.getBoundingClientRect();
      const [x, y] = [event.clientX - left, event.clientY - top];
      setZoom((old) => {
        const factor = Math.min(12, Math.max(1, old.factor * Math.exp(-event.deltaY / 500)));
        const ratio = factor / old.factor;
        return factor === 1 ? WHOLE : { factor, x: x - ratio * (x - old.x), y: y - ratio * (y - old.y) };
      });
    };
    element.addEventListener("wheel", wheel, { passive: false });
    return () => element.removeEventListener("wheel", wheel);
  }, []);

  useImperativeHandle(handle, () => ({
    locate: (clientX, clientY) => {
      if (!sheet || !svg.current) return null;
      const { left, top } = svg.current.getBoundingClientRect();
      const [x, y] = [clientX - left, clientY - top];
      const under = sheet.views.find((view) => view.view.name !== "rear" && x > view.left - 30 && x < view.left + view.width + 30 && y > view.top - 30 && y < view.top + view.height + 30);
      return under ? unproject(under.view, (x - under.x) / sheet.scale, (y - under.y) / sheet.scale)[0] : null;
    },
  }));

  /** Show a change until it is saved, or until the server refused it. */
  const settle = (saved: Promise<unknown>, shown: Draft) => {
    const clear = () => setDraft((now) => (now === shown ? null : now));
    saved.then(clear, clear);
  };
  const saveWing = (name: string, before: Wing, shown: Draft | null) => {
    if (!shown?.wing) return setDraft(null);
    const changes = changesOf(before, shown.wing);
    if (Object.keys(changes).length === 0) return setDraft(null);
    settle(onShape(name, changes), shown);
  };

  /** Follow the pointer until it is let go. `follow` gets its travel [px], `drop` whether it moved at all. */
  const track = (event: PointerEvent, follow: (right: number, down: number, at: [number, number]) => void, drop: (moved: boolean) => void) => {
    const { clientX: fromX, clientY: fromY } = event;
    const { left, top } = svg.current!.getBoundingClientRect();
    let moved = false;
    const move = (e: globalThis.PointerEvent) => {
      let [right, down] = [e.clientX - fromX, e.clientY - fromY];
      moved ||= Math.hypot(right, down) >= CLICK_PX;
      // Shift keeps to one direction.
      if (e.shiftKey) [right, down] = Math.abs(right) > Math.abs(down) ? [right, 0] : [0, down];
      if (moved) follow(right, down, [e.clientX - left, e.clientY - top]);
    };
    const stop = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", cancel);
      window.removeEventListener("keydown", escape, true);
    };
    const up = () => {
      stop();
      drop(moved);
    };
    const cancel = () => {
      stop();
      setDraft(null);
    };
    const escape = (e: globalThis.KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      cancel();
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", cancel);
    window.addEventListener("keydown", escape, true);
  };

  const pressSheet = (event: PointerEvent) => {
    if (event.button !== 0 || !sheet) return;
    const name = (event.target as Element).closest<SVGElement>("[data-part]")?.dataset.part;
    const more = event.ctrlKey || event.metaKey || event.shiftKey;
    const place = name && selected.includes(name) ? travel?.[name] : undefined;
    const under = (event.target as Element).closest<SVGElement>("[data-view]")?.dataset.view;
    const view = sheet.views.find((item) => item.view.name === under)?.view;
    if (name && place && view && view.name !== "rear") {
      let shown: Draft | null = null;
      let position = place.position;
      track(
        event,
        (right, down, at) => {
          position = dragTo(place, unproject(view, right / sheet.scale, down / sheet.scale)[0], step);
          setDraft((shown = { name, shift: position - place.position, text: `${formatNumber(position)} m from the nose`, at }));
        },
        (moved) => {
          if (!moved) return onPick(name, more);
          if (shown && position !== place.position) settle(onMove(name, position), shown);
          else setDraft(null);
        },
      );
      return;
    }
    const start = zoom;
    track(
      event,
      (right, down) => start.factor > 1 && !name && setZoom({ ...start, x: start.x + right, y: start.y + down }),
      (moved) => !moved && name && onPick(name, more),
    );
  };

  // Presses of the arrow keys add up and are saved together.
  const pressed = useRef<{ id: string; name: string; base: Wing; move: [number, number]; timer: ReturnType<typeof setTimeout>; save: () => void } | null>(null);
  useEffect(() => () => pressed.current?.save(), []);
  /** The wing as it is drawn: with changes that are not saved yet. */
  const shownWing = (name: string, saved: Wing) => (draft?.name === name && draft.wing ? draft.wing : saved);

  const grab = (event: PointerEvent, name: string, wing: Wing, point: Handle, { view }: PlacedView) => {
    if (event.button !== 0 || !sheet) return;
    event.stopPropagation();
    pressed.current?.save();
    const base = shownWing(name, wing);
    let shown: Draft | null = null;
    track(
      event,
      (right, down, at) => {
        const next = dragHandle(base, point, view, unproject(view, right / sheet.scale, down / sheet.scale), step);
        // A shape the wing cannot have stops at the last one it can have.
        shown = { name, wing: next.wing ?? shown?.wing ?? base, text: next.text, problem: !next.wing, at };
        setDraft(shown);
      },
      () => saveWing(name, wing, shown),
    );
  };

  /** Move a point with the arrow keys. */
  const nudge = (event: KeyboardEvent, name: string, wing: Wing, point: Handle, placed: PlacedView) => {
    const direction = ARROWS[event.key];
    if (!direction || !sheet || event.ctrlKey || event.metaKey || event.altKey) return;
    event.preventDefault();
    const id = `${name} ${placed.view.name} ${point.id}`;
    // Another point of the same wing continues from what the last one left. Another wing is saved first.
    if (pressed.current?.name === name) clearTimeout(pressed.current.timer);
    else pressed.current?.save();
    const last = pressed.current?.id === id ? pressed.current : { base: shownWing(name, wing), move: [0, 0] };
    const length = keyStep(wing, point, step) * (event.shiftKey ? 10 : 1);
    const move: [number, number] = [last.move[0]! + direction[0] * length, last.move[1]! + direction[1] * length];
    const next = dragHandle(last.base, point, placed.view, unproject(placed.view, ...move), step);
    const [right, down] = project(placed.view, point.at);
    const shown: Draft = { name, wing: next.wing ?? shownWing(name, wing), text: next.text, problem: !next.wing, at: [placed.x + right * sheet.scale, placed.y + down * sheet.scale] };
    setDraft(shown);
    const save = () => {
      clearTimeout(pressed.current?.timer);
      pressed.current = null;
      saveWing(name, wing, shown);
    };
    pressed.current = { id, name, base: last.base, move: next.wing ? move : (last.move as [number, number]), timer: setTimeout(save, KEY_DELAY_MS), save };
  };

  const single = selected.length === 1 ? parts.find((part) => part.name === selected[0]) : undefined;
  const shaped = travel && single?.wing ? { name: single.name, saved: single.wing, wing: draft?.name === single.name && draft.wing ? draft.wing : single.wing } : null;
  const cg = vehicle.shape.cg;
  const cgShift = draft?.name === CG ? (draft.shift ?? 0) : 0;
  const cgHeight = vehicle.config.mass_properties?.cg_z ?? 0;
  return (
    <>
      <div ref={box} className="drawing">
        <svg ref={svg} width={size.width} height={size.height} tabIndex={0} role="group" aria-label={`Drawing of ${vehicle.config.name}`} onPointerDown={pressSheet}>
          {sheet?.views.map((placed) => (
            <g key={placed.view.name} data-view={placed.view.name}>
              <Dimensions placed={placed} scale={sheet.scale} />
              {inOrder(parts, placed.view.name).map((part) => {
                const own = draft?.name === part.name ? draft : null;
                return (
                  <PartOutline key={part.name} name={part.name} mesh={own?.wing ? null : part.mesh} wing={own?.wing ?? part.wing} placed={placed}
                    scale={sheet.scale} shift={own?.shift ?? 0} chosen={selected.includes(part.name)} />
                );
              })}
              {neutralPoint !== null && neutralPoint !== undefined && placed.view.name !== "rear" && (
                <Mark kind="np" at={[neutralPoint, 0, 0]} placed={placed} scale={sheet.scale} />
              )}
              {cg !== null && cg !== undefined && <Mark kind="cg" at={[cg + cgShift, 0, cgHeight]} placed={placed} scale={sheet.scale} chosen={selected.includes(CG)} />}
            </g>
          ))}
          {sheet && shaped && sheet.views.map((placed) => (
            <g key={placed.view.name} className="handles">
              {handlesOf(shaped.wing, placed.view).map((point) => {
                const [right, down] = project(placed.view, point.at);
                const [x, y] = [placed.x + right * sheet.scale, placed.y + down * sheet.scale];
                // A drag starts from the saved wing, on which the handle has the same name.
                const start = handlesOf(shaped.saved, placed.view).find((item) => item.id === point.id) ?? point;
                return (
                  <g key={point.id} tabIndex={0} role="button" aria-label={`${point.label}, ${placed.view.label.toLowerCase()} view`} transform={`translate(${x} ${y})`} data-kind={point.kind}
                    onPointerDown={(event) => grab(event, shaped.name, shaped.saved, start, placed)}
                    onKeyDown={(event) => nudge(event, shaped.name, shaped.saved, start, placed)}>
                    <title>{`${point.label}: drag it, or use the arrow keys`}</title>
                    <circle r={11} className="reach" />
                    {point.kind === "chord" ? <circle r={4.5} /> : point.kind === "height" ? <path d="M0-6.5L6.5 0L0 6.5L-6.5 0Z" /> : <path d="M-4.5-4.5H4.5V4.5H-4.5Z" />}
                  </g>
                );
              })}
            </g>
          ))}
        </svg>
        {sheet && !narrow && children && <div className="title-block" style={{ left: sheet.block.left, top: sheet.block.top, width: BLOCK.width }}>{children}</div>}
        {draft && <p className={draft.problem ? "drag-note problem" : "drag-note"} role="status" style={draft.at[0] > size.width / 2 ? { right: size.width - draft.at[0] + 14, top: Math.max(0, draft.at[1] - 40) } : { left: draft.at[0] + 14, top: Math.max(0, draft.at[1] - 40) }}>{draft.text}</p>}
        {zoom.factor > 1 && <button type="button" className="link whole" onClick={() => setZoom(WHOLE)}>Whole sheet</button>}
      </div>
      {narrow && children && <div className="title-block below">{children}</div>}
    </>
  );
}

function zoomed(sheet: Sheet, { factor, x, y }: typeof WHOLE): Sheet {
  if (factor === 1) return sheet;
  const views = sheet.views.map((item) => ({
    ...item, x: x + factor * item.x, y: y + factor * item.y, left: x + factor * item.left, top: y + factor * item.top, width: factor * item.width, height: factor * item.height,
  }));
  return { ...sheet, scale: factor * sheet.scale, views };
}

/** Parts from the farthest to the nearest one of a view, so that near ones cover the others. */
function inOrder(parts: Part[], view: PlacedView["view"]["name"]): Part[] {
  const nearness = ({ mesh, wing }: Part) => {
    const axis = view === "top" ? 2 : view === "side" ? 1 : 0;
    const values = mesh.vertices.filter((_, i) => i % 3 === axis);
    // Seen from above, a wing covers the body when its root is above most of the body.
    if (view === "top") return wing ? (wing.root_z ?? 0) : 0.7 * highest(values);
    return view === "side" ? highest(values.map((y) => -y)) : highest(values);
  };
  return parts.map((part) => ({ part, near: nearness(part) })).sort((one, other) => one.near - other.near).map(({ part }) => part);
}

const highest = (values: number[]) => values.reduce((most, value) => Math.max(most, value), -Infinity);

/** One part in one view. The skin covers the lines between its triangles and leaves its outline. */
const PartOutline = memo(function PartOutline(props: { name: string; mesh: Mesh | null; wing?: Wing; placed: PlacedView; scale: number; shift: number; chosen: boolean }) {
  const { name, mesh, wing, placed, scale, shift, chosen } = props;
  const { view } = placed;
  const path = useMemo(() => silhouette(mesh ?? wingMesh(wing!), view), [mesh, wing, view]);
  const lines = useMemo(() => (wing && view.name !== "rear" ? planLines(wing, view) : ""), [wing, view]);
  const [right, down] = project(view, [shift, 0, 0]);
  return (
    <g data-part={name} className={chosen ? "part chosen" : "part"} transform={`matrix(${scale} 0 0 ${scale} ${placed.x + right * scale} ${placed.y + down * scale})`}>
      <title>{name.replaceAll("_", " ")}</title>
      <path className="rim" d={path} />
      <path className="skin" d={path} />
      {lines && <path className="lines" d={lines} />}
    </g>
  );
});

/** Sections between root and tip and the control surfaces, as lines on the planform. */
function planLines(wing: Wing, view: PlacedView["view"]): string {
  const sections = placedSections(wing);
  const line = (points: Point[], side: number) => `M${points.map(([x, y, z]) => project(view, [x, side * y, z]).map((value) => value.toFixed(4)).join(" ")).join("L")}`;
  return (wing.mirrored === false ? [1] : [1, -1])
    .flatMap((side) => [
      ...sections.slice(1, -1).map(({ x, y, z, chord }) => line([[x, y, z], [x + chord, y, z]], side)),
      ...(wing.control_surfaces ?? []).filter((item) => item.span_fraction_end > item.span_fraction_start).map((item) => `${line(controlOutline(sections, item), side)}Z`),
    ])
    .join("");
}

/** Overall length and span on the top view, and the names of the views. */
function Dimensions({ placed, scale }: { placed: PlacedView; scale: number }) {
  const { view, left, top, width, height } = placed;
  const meters = (pixels: number) => `${formatNumber(snap(pixels / scale, pixels / scale < 1 ? 0.001 : 0.01))} m`;
  return (
    <g className="dimensions">
      <text x={left} y={top + height + 20}>{view.label}</text>
      {view.name === "top" && (
        <>
          <path d={`M${left} ${top - 20}v12M${left + width} ${top - 20}v12M${left} ${top - 14}h${width}`} />
          <text x={left + width / 2} y={top - 19} textAnchor="middle">{meters(width)}</text>
          <path d={`M${left - 20} ${top}h12M${left - 20} ${top + height}h12M${left - 14} ${top}v${height}`} />
          <text transform={`translate(${left - 19} ${top + height / 2}) rotate(-90)`} textAnchor="middle">{meters(height)}</text>
        </>
      )}
    </g>
  );
}

/** Center of gravity as a quartered disc, or the neutral point as a diamond. */
function Mark({ kind, at, placed, scale, chosen }: { kind: "cg" | "np"; at: Point; placed: PlacedView; scale: number; chosen?: boolean }) {
  const [right, down] = project(placed.view, at);
  const [x, y] = [placed.x + right * scale, placed.y + down * scale];
  const name = kind === "cg" ? "Center of gravity" : "Neutral point";
  // The two are often close, so their names go to opposite sides of the body axis.
  const upright = placed.view.right[0] === 0;
  const side = kind === "cg" ? -1 : 1;
  const text = upright ? { x: side * 13, y: 5, textAnchor: side < 0 ? "end" : "start" } as const : { x: 0, y: side < 0 ? -12 : 22, textAnchor: "middle" } as const;
  return (
    <g className={`mark ${kind}${chosen ? " chosen" : ""}`} data-part={kind === "cg" ? CG : undefined} transform={`translate(${x} ${y})`}>
      <title>{`${name}, ${formatNumber(at[0])} m from the nose`}</title>
      {kind === "cg" ? (
        <>
          <circle r={7} />
          <path d="M0-7A7 7 0 0 1 7 0H0ZM0 7A7 7 0 0 1-7 0H0Z" />
        </>
      ) : (
        <path d="M0-7L7 0L0 7L-7 0Z" />
      )}
      {placed.view.name !== "rear" && <text {...text}>{kind.toUpperCase()}</text>}
    </g>
  );
}

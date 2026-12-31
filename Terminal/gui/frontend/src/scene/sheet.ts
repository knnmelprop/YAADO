import type { Wing } from "../api/client";
import { placedSections } from "./planform";

export type Point = [number, number, number];

/** Triangles as flat lists, like the parts of the 3D view. x runs aft, y to starboard, z up. */
export interface Mesh {
  vertices: number[];
  triangles: number[];
}

/** One view of the drawing: which way the vehicle's axes run on the sheet. */
export interface View {
  name: "top" | "side" | "rear";
  label: string;
  right: Point;
  down: Point;
}

const NOSE_UP: View[] = [
  { name: "top", label: "Top", right: [0, 1, 0], down: [1, 0, 0] },
  { name: "rear", label: "Rear", right: [0, 1, 0], down: [0, 0, -1] },
  { name: "side", label: "Side", right: [1, 0, 0], down: [0, 0, -1] },
];
const NOSE_LEFT: View[] = [
  { name: "top", label: "Top", right: [1, 0, 0], down: [0, -1, 0] },
  { name: "side", label: "Side", right: [1, 0, 0], down: [0, 0, -1] },
  { name: "rear", label: "Rear", right: [0, 1, 0], down: [0, 0, -1] },
];

const along = (axis: Point, point: Point) => axis[0] * point[0] + axis[1] * point[1] + axis[2] * point[2];

/** Place of a point of the vehicle in a view [m]. */
export const project = (view: View, point: Point): [number, number] => [along(view.right, point), along(view.down, point)];

/** Move on the vehicle that belongs to a move in a view [m]. */
export const unproject = (view: View, right: number, down: number): Point =>
  [0, 1, 2].map((i) => view.right[i]! * right + view.down[i]! * down) as Point;

/** SVG path of a closed mesh as seen in a view: the triangles that face one way, which cover its outline. */
export function silhouette(mesh: Mesh, view: View): string {
  const flat: [number, number][] = [];
  for (let i = 0; i < mesh.vertices.length; i += 3)
    flat.push(project(view, [mesh.vertices[i]!, mesh.vertices[i + 1]!, mesh.vertices[i + 2]!]));
  let path = "";
  for (let i = 0; i < mesh.triangles.length; i += 3) {
    const [a, b, c] = [flat[mesh.triangles[i]!]!, flat[mesh.triangles[i + 1]!]!, flat[mesh.triangles[i + 2]!]!];
    // Both sides of a closed part cover the same area, so one is enough.
    if ((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]) <= 1e-9) continue;
    path += `M${a.map(short)}L${b.map(short)}L${c.map(short)}Z`;
  }
  return path;
}

const short = (value: number) => Number(value.toFixed(4));

/** Half thickness of a NACA 4-digit section over its chord, for a thickness of 1. */
const halfThickness = (x: number) => 5 * (0.2969 * Math.sqrt(x) - 0.126 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1036 * x ** 4);
const CHORD_POINTS = [0, 0.02, 0.08, 0.2, 0.35, 0.55, 0.8, 1];
const RING: [number, number][] = [
  ...CHORD_POINTS.map((x): [number, number] => [x, halfThickness(x)]),
  ...CHORD_POINTS.slice(1, -1).reverse().map((x): [number, number] => [x, -halfThickness(x)]),
];

/** Thickness over chord from the last two digits of a NACA name, or 12 %. */
function thickness(airfoil: string): number {
  const digits = /^naca\s?\d{2,3}(\d{2})$/i.exec(airfoil.trim());
  return digits ? Math.max(0.03, Number(digits[1]) / 100) : 0.12;
}

/** Wing without its camber, drawn from its values so that it can follow the pointer. */
export function wingMesh(wing: Wing): Mesh {
  const sections = placedSections(wing);
  const vertices: number[] = [];
  const triangles: number[] = [];
  for (const side of wing.mirrored === false ? [1] : [1, -1]) {
    const start = vertices.length / 3;
    sections.forEach((section, i) => {
      const inboard = sections[i - 1]?.dihedral ?? section.dihedral;
      const outboard = i === sections.length - 1 ? inboard : section.dihedral;
      const lean = (((inboard + outboard) / 2) * Math.PI) / 180;
      const pitch = (((wing.incidence ?? 0) + section.twist) * Math.PI) / 180;
      for (const [aft, half] of RING) {
        const up = half * thickness(section.airfoil) * section.chord;
        const height = up * Math.cos(pitch) - aft * section.chord * Math.sin(pitch);
        vertices.push(section.x + aft * section.chord * Math.cos(pitch) + up * Math.sin(pitch), side * (section.y - height * Math.sin(lean)), section.z + height * Math.cos(lean));
      }
    });
    const size = RING.length;
    for (let ring = 0; ring < sections.length - 1; ring += 1)
      for (let k = 0; k < size; k += 1) {
        const [a, b] = [start + ring * size + k, start + ring * size + ((k + 1) % size)];
        triangles.push(a, a + size, b, b, a + size, b + size);
      }
    const tip = start + (sections.length - 1) * size;
    for (let k = 1; k < size - 1; k += 1) triangles.push(start, start + k + 1, start + k, tip, tip + k, tip + k + 1);
  }
  return { vertices, triangles };
}

export interface Box {
  low: Point;
  high: Point;
}

/** Box around meshes that is symmetric about the middle of the vehicle. */
export function boundsOf(meshes: Mesh[]): Box {
  const low: Point = [0, 0, 0];
  const high: Point = [0, 0, 0];
  for (const { vertices } of meshes)
    vertices.forEach((value, i) => {
      const axis = i % 3;
      low[axis] = Math.min(low[axis]!, value);
      high[axis] = Math.max(high[axis]!, value);
    });
  const wide = Math.max(-low[1], high[1]);
  return { low: [low[0], -wide, low[2]], high: [high[0], wide, high[2]] };
}

export interface PlacedView {
  view: View;
  /** Where the vehicle's origin is on the sheet [px]. */
  x: number;
  y: number;
  /** The view's own rectangle [px]. */
  left: number;
  top: number;
  width: number;
  height: number;
}

export interface Sheet {
  /** Pixels per meter, the same in every view. */
  scale: number;
  views: PlacedView[];
  /** Free rectangle for the title block [px]. */
  block: { left: number; top: number; width: number; height: number };
}

/** Room around and between the views, for dimensions and handles [px]. */
const EDGE = { left: 34, top: 34, right: 16, bottom: 34 };
const GAP = 44;

const extent = (box: Box, axis: Point): [number, number] => {
  const ends = [along(axis, box.low), along(axis, box.high)];
  return [Math.min(...ends), Math.max(...ends)];
};

/**
 * Three views at one scale that share their axes, as on an engineering drawing. The nose points
 * up or to the left, whichever makes the views larger, and the title block goes in the free
 * corner or beside the views.
 */
export function arrange(box: Box, width: number, height: number, block: { width: number; height: number }): Sheet {
  let best: Sheet | null = null;
  for (const views of [NOSE_UP, NOSE_LEFT]) {
    // The first view stands above the second one, and the third stands beside the second one.
    const [upper, lower, beside] = views as [View, View, View];
    const wide = [extent(box, upper.right), extent(box, beside.right)].map(([low, high]) => high - low) as [number, number];
    const tall = [extent(box, upper.down), extent(box, lower.down)].map(([low, high]) => high - low) as [number, number];
    for (const reserved of [0, block.width + GAP / 2]) {
      const across = width - EDGE.left - EDGE.right - GAP - reserved;
      const down = height - EDGE.top - EDGE.bottom - GAP;
      const scale = Math.min(across / (wide[0] + wide[1]), down / (tall[0] + tall[1]));
      const corner = { width: wide[1] * scale, height: tall[0] * scale };
      const spare = across - (wide[0] + wide[1]) * scale;
      if (!reserved && (corner.width + spare < block.width || corner.height < block.height)) continue;
      if (best && scale <= best.scale) continue;
      const drop = Math.max(0, down - (tall[0] + tall[1]) * scale) / 2;
      const columns = [EDGE.left + spare / 3, EDGE.left + spare / 3 + wide[0] * scale + GAP + spare / 3];
      const rows = [EDGE.top + drop, EDGE.top + drop + tall[0] * scale + GAP];
      const place = (view: View, left: number, top: number): PlacedView => {
        const [r, d] = [extent(box, view.right), extent(box, view.down)];
        return { view, left, top, width: (r[1] - r[0]) * scale, height: (d[1] - d[0]) * scale, x: left - r[0] * scale, y: top - d[0] * scale };
      };
      best = {
        scale,
        views: [place(upper, columns[0]!, rows[0]!), place(lower, columns[0]!, rows[1]!), place(beside, columns[1]!, rows[1]!)],
        block: reserved
          ? { left: width - EDGE.right - block.width, top: EDGE.top, ...block }
          : { left: columns[1]!, top: EDGE.top, width: Math.max(block.width, width - EDGE.right - columns[1]!), height: block.height },
      };
    }
  }
  return best!;
}

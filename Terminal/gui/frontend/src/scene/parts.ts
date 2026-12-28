import type { SurfaceMesh, VehicleShape } from "../api/client";

/** Triangles to draw. `values` holds one number per vertex, to color by. */
export interface Part {
  name: string;
  vertices: number[];
  triangles: number[];
  mirror?: "x" | "y" | "z" | null;
  values?: number[];
  /** Outline the facets as a computed mesh instead of only the edges. */
  isMesh: boolean;
  /** Root leading edge of a wing or fin set [m from the nose]. */
  position?: number | null;
}

export function shapeParts(shape: VehicleShape): Part[] {
  return shape.parts.map((part) => ({ ...part, isMesh: false }));
}

export function surfaceParts(surface: SurfaceMesh, field: string | null): Part[] {
  return [
    {
      name: "surface",
      vertices: surface.vertices,
      triangles: surface.triangles,
      mirror: surface.mirror_axis,
      values: surface.fields?.find((item) => item.name === field)?.values,
      isMesh: true,
    },
  ];
}

/** Viridis, sampled. It keeps its order in gray and for color-blind readers. */
const VIRIDIS: [number, number, number][] = [
  [68, 1, 84],
  [70, 50, 126],
  [54, 92, 141],
  [39, 127, 142],
  [31, 161, 135],
  [74, 193, 109],
  [160, 218, 57],
  [253, 231, 37],
];

/** Red, green and blue from 0 to 255 at a share of the scale. */
export function colorAt(share: number): [number, number, number] {
  const place = Math.min(1, Math.max(0, share)) * (VIRIDIS.length - 1);
  const index = Math.min(VIRIDIS.length - 2, Math.floor(place));
  const [low, high] = [VIRIDIS[index]!, VIRIDIS[index + 1]!];
  const mix = (i: 0 | 1 | 2) => Math.round(low[i] + (high[i] - low[i]) * (place - index));
  return [mix(0), mix(1), mix(2)];
}

/** Color limits that a few extreme vertices, at a tip or an edge, cannot stretch. */
export function colorRange(values: number[]): [number, number] {
  const sorted = [...values].sort((a, b) => a - b);
  const pick = (share: number) => sorted[Math.round(share * (sorted.length - 1))] ?? 0;
  const [low, high] = [pick(0.01), pick(0.99)];
  return high > low ? [low, high] : [low - 0.5, low + 0.5];
}

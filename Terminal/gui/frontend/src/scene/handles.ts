import type { Wing } from "../api/client";
import { formatNumber } from "../format";
import { snap } from "./drag";
import { placedSections, sectionProblem, sectionsOf, withSections, type Section } from "./planform";
import type { Point, View } from "./sheet";

/** A point of a wing that can be dragged in a view. */
export interface Handle {
  id: string;
  /** Leading edge, trailing edge, or height of a section. */
  kind: "edge" | "chord" | "height";
  /** Section, from the root. */
  index: number;
  at: Point;
  label: string;
}

/** Steps of a dihedral [deg]. */
const ANGLE_STEP = 0.5;
const radians = (angle: number) => (angle * Math.PI) / 180;

/** `Root`, `Section 2` or `Tip`. */
export const sectionName = (index: number, count: number) => (index === 0 ? "Root" : index === count - 1 ? "Tip" : `Section ${index + 1}`);

/** Handles of the starboard half of a wing in a view: only those that move something the view shows. */
export function handlesOf(wing: Wing, view: View): Handle[] {
  const sections = placedSections(wing);
  const central = wing.mirrored === false && Math.abs(wing.dihedral ?? 0) === 90;
  return sections.flatMap((section, index) => {
    const angle = radians((sections[index - 1] ?? section).dihedral);
    const at: Point = [section.x, section.y, section.z];
    const name = sectionName(index, sections.length);
    const edge: Handle = { id: `${index} edge`, kind: "edge", index, at, label: `${name}, leading edge` };
    const chord: Handle = { id: `${index} chord`, kind: "chord", index, at: [section.x + section.chord, section.y, section.z], label: `${name}, trailing edge` };
    if (view.name === "rear")
      return central ? [] : [{ id: `${index} height`, kind: "height" as const, index, at, label: `${name}, height` }];
    const shown = Math.abs(view.name === "top" ? Math.cos(angle) : Math.sin(angle));
    if (shown > 0.4) return [edge, chord];
    return index === 0 && view.name === "side" ? [edge] : [];
  });
}

/**
 * The wing after a handle was dragged by `move` [m], on round steps, with words for it.
 * There is no wing if it cannot have that shape; the words then say why.
 */
export function dragHandle(wing: Wing, handle: Handle, view: View, move: Point, step: number): { wing: Wing | null; text: string } {
  const { kind, index } = handle;
  const sections = sectionsOf(wing);
  const meters = (value: number) => `${formatNumber(value)} m`;
  const change = (values: Partial<Section>, of = index): Section[] => sections.map((section, i) => (i === of ? { ...section, ...values } : section));
  const result = (next: Section[], text: string) => {
    const problem = sectionProblem(wing, next);
    return problem ? { wing: null, text: problem } : { wing: withSections(wing, next), text };
  };
  const section = sections[index]!;

  if (kind === "chord") {
    const chord = Math.max(step, snap(section.chord + move[0], step));
    return result(change({ chord }), `Chord ${meters(chord)}`);
  }
  if (index === 0) {
    const nose = Math.max(0, snap((wing.root_le_from_nose ?? 0) + (kind === "edge" ? move[0] : 0), step));
    const height = snap((wing.root_z ?? 0) + move[2], step);
    // Surfaces beside the body, such as twin fins, also move sideways.
    const side = kind === "height" && wing.root_y ? Math.max(step, snap(wing.root_y + move[1], step)) : (wing.root_y ?? 0);
    const words = [];
    if (kind === "edge") words.push(`${meters(nose)} from the nose`);
    if (view.name !== "top") words.push(`${meters(height)} above the axis`);
    if (kind === "height" && wing.root_y) words.push(`${meters(side)} to the side`);
    return { wing: { ...wing, root_le_from_nose: nose, root_z: view.name === "top" ? wing.root_z : height, root_y: side }, text: words.join(", ") };
  }

  const inner = sections[index - 1]!;
  if (kind === "height") {
    const placed = placedSections(wing);
    const [from, to] = [placed[index - 1]!, placed[index]!];
    const angle = (Math.atan2(to.z + move[2] - from.z, to.y + move[1] - from.y) * 180) / Math.PI;
    const dihedral = Math.min(90, Math.max(-90, snap(angle, ANGLE_STEP)));
    return result(change({ dihedral }, index - 1).map((item, i) => (i === index && i === sections.length - 1 ? { ...item, dihedral } : item)), `Dihedral ${formatNumber(dihedral)}°`);
  }
  const angle = radians(inner.dihedral);
  const outward = view.name === "top" ? move[1] / Math.cos(angle) : move[2] / Math.sin(angle);
  const nose = wing.root_le_from_nose ?? 0;
  const limit = index === sections.length - 1 ? Infinity : sections[index + 1]!.from - step;
  const from = Math.min(limit, Math.max(inner.from + step, snap(section.from + outward, step)));
  const edge = snap(nose + section.edge + move[0], step) - nose;
  return result(change({ from, edge }), `${meters(from)} from the root, leading edge ${meters(nose + edge)} from the nose`);
}

/** Move of one press of an arrow key that changes the value of a handle by one step [m]. */
export function keyStep(wing: Wing, handle: Handle, step: number): number {
  if (handle.kind !== "height" || handle.index === 0) return step;
  const sections = sectionsOf(wing);
  const length = sections[handle.index]!.from - sections[handle.index - 1]!.from;
  return Math.max(step, 1.02 * length * Math.tan(radians(ANGLE_STEP)));
}

/** Values of a wing that differ from those of another one. */
export function changesOf(before: Wing, after: Wing): Partial<Wing> {
  return Object.fromEntries(Object.entries(after).filter(([key, value]) => JSON.stringify(value) !== JSON.stringify(before[key as keyof Wing])));
}


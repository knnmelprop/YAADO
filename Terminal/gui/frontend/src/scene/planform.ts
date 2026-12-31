import type { Wing } from "../api/client";

/** A section of a wing at its root, a break or its tip, as the drawing and the table show it. */
export interface Section {
  /** Distance from the root along the surface [m]. */
  from: number;
  /** Leading edge behind that of the root [m]. */
  edge: number;
  /** Chord [m]. */
  chord: number;
  /** Dihedral outboard of the section, or inboard of the tip [deg]. */
  dihedral: number;
  /** Angle of the chord to the root chord [deg]. */
  twist: number;
  airfoil: string;
}

/** A section with the place of its leading edge on the starboard half [m]. */
export interface Placed extends Section {
  x: number;
  y: number;
  z: number;
}

const radians = (angle: number) => (angle * Math.PI) / 180;
const degrees = (angle: number) => (angle * 180) / Math.PI;
/** Enough digits to come back to the same drawing, without the noise of the arithmetic. */
const tidy = (value: number) => Number(value.toPrecision(6)) + 0;

const SWEEP = [-45, 70] as const;
const MAX_ASPECT_RATIO = 50;
const MAX_CHORD_RATIO = 5;
const MAX_TWIST = 15;
/** Largest dihedral of a wing that gives the reference area [deg]. */
const MAX_REFERENCE_DIHEDRAL = 45;

/** Length from root to tip along the surface [m]. */
export const panelSpan = (wing: Wing) => (wing.mirrored === false ? wing.span : wing.span / 2);

/** Sections from the root to the tip. */
export function sectionsOf(wing: Wing): Section[] {
  const breaks = wing.breaks ?? [];
  const length = panelSpan(wing);
  const ends = [...breaks.map((item) => ({ at: item.span_fraction, ratio: item.chord_ratio, twist: item.twist ?? 0 })), { at: 1, ratio: wing.taper_ratio, twist: wing.twist ?? 0 }];
  let share = 0;
  ends.forEach((end, i) => {
    const before = ends[i - 1] ?? { at: 0, ratio: 1 };
    share += ((before.ratio + end.ratio) / 2) * (end.at - before.at);
  });
  const root = wing.span / wing.aspect_ratio / share;
  const sections: Section[] = [{ from: 0, edge: 0, chord: root, dihedral: wing.dihedral ?? 0, twist: 0, airfoil: wing.airfoil_root }];
  let sweep = wing.sweep;
  ends.forEach((end, i) => {
    const last = sections[i]!;
    const from = end.at * length;
    const chord = end.ratio * root;
    const edge = last.edge + (last.chord - chord) / 4 + (from - last.from) * Math.tan(radians(sweep));
    const outboard = breaks[i];
    sweep = outboard?.sweep ?? sweep;
    const airfoil = (outboard ? outboard.airfoil : wing.airfoil_tip) ?? last.airfoil;
    sections.push({ from, edge, chord, dihedral: outboard?.dihedral ?? last.dihedral, twist: end.twist, airfoil });
  });
  return sections;
}

/** The wing with other sections. The rest of its values stay. */
export function withSections(wing: Wing, sections: Section[]): Wing {
  const root = sections[0]!;
  const tip = sections.at(-1)!;
  const pairs = sections.slice(1).map((outer, i) => [sections[i]!, outer] as const);
  const half = pairs.reduce((sum, [inner, outer]) => sum + ((inner.chord + outer.chord) / 2) * (outer.from - inner.from), 0);
  const halves = wing.mirrored === false ? 1 : 2;
  const span = halves * tip.from;
  const sweeps = pairs.map(([inner, outer]) => degrees(Math.atan((outer.edge - inner.edge + (outer.chord - inner.chord) / 4) / (outer.from - inner.from))));
  return {
    ...wing,
    span: tidy(span),
    aspect_ratio: tidy(span ** 2 / (halves * half)),
    taper_ratio: tidy(tip.chord / root.chord),
    sweep: tidy(sweeps[0]!),
    dihedral: tidy(root.dihedral),
    twist: tidy(tip.twist),
    airfoil_root: root.airfoil,
    airfoil_tip: tip.airfoil,
    breaks: sections.slice(1, -1).map((section, i) => ({
      span_fraction: tidy(section.from / tip.from),
      chord_ratio: tidy(section.chord / root.chord),
      sweep: tidy(sweeps[i + 1]!),
      dihedral: section.dihedral === sections[i]!.dihedral ? null : tidy(section.dihedral),
      twist: tidy(section.twist),
      airfoil: section.airfoil === sections[i]!.airfoil ? null : section.airfoil,
    })),
  };
}

/** Why a wing cannot have these sections, or null if it can. The server checks again. */
export function sectionProblem(wing: Wing, sections: Section[]): string | null {
  const root = sections[0]!;
  if (sections.some((section) => !(section.chord > 0))) return "A chord must be more than 0";
  if (sections.some((section, i) => i > 0 && !(section.from > sections[i - 1]!.from))) return "Sections go from the root outward";
  if (sections.at(-1)!.chord > root.chord) return "The tip chord cannot be larger than the root chord";
  if (sections.some((section) => section.chord > MAX_CHORD_RATIO * root.chord)) return `A chord can be at most ${MAX_CHORD_RATIO} times the root chord`;
  if (sections.some((section) => Math.abs(section.twist) > MAX_TWIST)) return `The twist can be at most ${MAX_TWIST}° either way`;
  if (sections.some((section) => Math.abs(section.dihedral) > 90)) return "The dihedral can be at most 90° either way";
  const next = withSections(wing, sections);
  const sweeps = [next.sweep, ...(next.breaks ?? []).map((item) => item.sweep)];
  if (sweeps.some((sweep) => sweep < SWEEP[0] || sweep > SWEEP[1])) return `The sweep must be between ${SWEEP[0]}° and ${SWEEP[1]}°`;
  if (next.aspect_ratio > MAX_ASPECT_RATIO) return `The aspect ratio can be at most ${MAX_ASPECT_RATIO}`;
  if (wing.is_reference && Math.abs(root.dihedral) > MAX_REFERENCE_DIHEDRAL) return `The dihedral of the reference wing can be at most ${MAX_REFERENCE_DIHEDRAL}°`;
  if (wing.mirrored !== false && !wing.root_y && Math.abs(root.dihedral) === 90) return "Both halves would be the same panel";
  return null;
}

/** Sections with their places on the vehicle, from the root of the starboard half. */
export function placedSections(wing: Wing): Placed[] {
  let y = wing.root_y ?? 0;
  let z = wing.root_z ?? 0;
  const nose = wing.root_le_from_nose ?? 0;
  const sections = sectionsOf(wing);
  return sections.map((section, i) => {
    const inner = sections[i - 1];
    if (inner) {
      const angle = radians(inner.dihedral);
      y += (section.from - inner.from) * Math.cos(angle);
      z += (section.from - inner.from) * Math.sin(angle);
    }
    return { ...section, x: nose + section.edge, y, z };
  });
}

/** Split the longest panel in its middle, or the one outboard of `after`. The shape stays. */
export function withSectionAdded(sections: Section[], after?: number): Section[] {
  const lengths = sections.slice(1).map((outer, i) => outer.from - sections[i]!.from);
  const at = after !== undefined && after < lengths.length ? after : lengths.indexOf(Math.max(...lengths));
  const [inner, outer] = [sections[at]!, sections[at + 1]!];
  const mean = (one: number, other: number) => (one + other) / 2;
  const middle: Section = {
    from: mean(inner.from, outer.from),
    edge: mean(inner.edge, outer.edge),
    chord: mean(inner.chord, outer.chord),
    dihedral: inner.dihedral,
    twist: mean(inner.twist, outer.twist),
    airfoil: inner.airfoil,
  };
  return [...sections.slice(0, at + 1), middle, ...sections.slice(at + 1)];
}

/** Point of the wing at a share of its length and of the chord there [m]. */
export function pointOn(sections: Placed[], share: number, chordShare: number): [number, number, number] {
  const from = share * sections.at(-1)!.from;
  const at = Math.max(1, sections.findIndex((section) => section.from >= from - 1e-9));
  const [inner, outer] = [sections[at - 1]!, sections[at]!];
  const part = Math.min(1, Math.max(0, (from - inner.from) / (outer.from - inner.from)));
  const mix = (key: "x" | "y" | "z" | "chord") => inner[key] + part * (outer[key] - inner[key]);
  return [mix("x") + chordShare * mix("chord"), mix("y"), mix("z")];
}

/** Outline of a control surface on the planform, from its inner to its outer hinge and back. */
export function controlOutline(sections: Placed[], control: { span_fraction_start: number; span_fraction_end: number; chord_fraction: number }): [number, number, number][] {
  const { span_fraction_start: start, span_fraction_end: end, chord_fraction: chord } = control;
  const length = sections.at(-1)!.from;
  const shares = [start, ...sections.map((section) => section.from / length).filter((share) => share > start && share < end), end];
  return [...shares.map((share) => pointOn(sections, share, 1 - chord)), ...shares.reverse().map((share) => pointOn(sections, share, 1))];
}

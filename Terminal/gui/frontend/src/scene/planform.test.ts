import { expect, it } from "vitest";
import type { Wing } from "../api/client";
import { controlOutline, placedSections, sectionProblem, sectionsOf, withSectionAdded, withSections } from "./planform";

const WING: Wing = {
  type: "wing", span: 12, aspect_ratio: 7.5, taper_ratio: 0.35, sweep: 4, dihedral: 3, twist: -2.5, mirrored: true,
  airfoil_root: "NACA2415", airfoil_tip: "NACA0012", root_le_from_nose: 2, root_y: 0, root_z: -0.4, incidence: 0, is_reference: true,
  breaks: [
    { span_fraction: 0.4, chord_ratio: 1, sweep: 8, dihedral: null, twist: -0.5, airfoil: null },
    { span_fraction: 0.9, chord_ratio: 0.6, sweep: 35, dihedral: 70, twist: -1, airfoil: "NACA0012" },
  ],
  control_surfaces: [],
};

it("places the sections where the solvers do", () => {
  // From Wings.stations of the same wing in Python: from the root, leading edge, chord, y and z.
  const expected = [
    [0, 0, 1.88791, 0, 0],
    [2.4, 0.16782, 1.88791, 2.39671, 0.12561],
    [5.4, 0.77824, 1.13274, 5.3926, 0.28261],
    [6, 1.31636, 0.66077, 5.59781, 0.84643],
  ];
  placedSections(WING).forEach((section, i) => {
    const [from, edge, chord, y, z] = expected[i]!;
    expect(section.from).toBeCloseTo(from!, 4);
    expect(section.edge).toBeCloseTo(edge!, 4);
    expect(section.x).toBeCloseTo(2 + edge!, 4);
    expect(section.chord).toBeCloseTo(chord!, 4);
    expect(section.y).toBeCloseTo(y!, 4);
    expect(section.z).toBeCloseTo(-0.4 + z!, 4);
  });
  expect(sectionsOf(WING).map((section) => section.airfoil)).toEqual(["NACA2415", "NACA2415", "NACA0012", "NACA0012"]);
});

it("turns sections back into the values of the wing", () => {
  expect(withSections(WING, sectionsOf(WING))).toEqual(WING);
  const fin: Wing = { ...WING, mirrored: false, dihedral: 90, is_reference: false, breaks: [] };
  expect(withSections(fin, sectionsOf(fin))).toEqual(fin);
});

it("moves one section and leaves the others in place", () => {
  const sections = sectionsOf(WING);
  const moved = withSections(WING, sections.map((section, i) => (i === 1 ? { ...section, from: 3, chord: 2 } : section)));
  const after = sectionsOf(moved);
  expect(after[1]!.from).toBeCloseTo(3, 5);
  expect(after[1]!.chord).toBeCloseTo(2, 5);
  for (const i of [0, 2, 3]) {
    expect(after[i]!.from).toBeCloseTo(sections[i]!.from, 5);
    expect(after[i]!.edge).toBeCloseTo(sections[i]!.edge, 5);
    expect(after[i]!.chord).toBeCloseTo(sections[i]!.chord, 5);
  }
});

it("adds a section without changing the shape", () => {
  const longer = withSections(WING, withSectionAdded(sectionsOf(WING)));
  expect(longer.breaks).toHaveLength(3);
  expect(longer.span).toBeCloseTo(WING.span, 5);
  expect(longer.aspect_ratio).toBeCloseTo(WING.aspect_ratio, 5);
  expect(longer.breaks![1]!.sweep).toBeCloseTo(8, 4);
  expect(longer.breaks![2]).toMatchObject({ dihedral: 70, airfoil: "NACA0012" });
});

it("says why a wing cannot have a shape", () => {
  const change = (index: number, values: object) => sectionsOf(WING).map((section, i) => (i === index ? { ...section, ...values } : section));
  expect(sectionProblem(WING, sectionsOf(WING))).toBeNull();
  expect(sectionProblem(WING, change(3, { chord: 2.5 }))).toMatch(/tip chord/);
  expect(sectionProblem(WING, change(1, { from: 5.5 }))).toMatch(/outward/);
  expect(sectionProblem(WING, change(3, { edge: 9 }))).toMatch(/sweep/);
  expect(sectionProblem(WING, change(0, { dihedral: 70 }))).toMatch(/reference/);
});

it("bends a control surface with the wing", () => {
  const outline = controlOutline(placedSections(WING), { span_fraction_start: 0.2, span_fraction_end: 0.8, chord_fraction: 0.25 });
  // Two ends and the section between them, along the hinge and back along the trailing edge.
  expect(outline).toHaveLength(6);
  const [hinge, , , , , edge] = outline;
  expect(edge![0] - hinge![0]).toBeCloseTo(0.25 * 1.88791, 4);
});

import { expect, it } from "vitest";
import type { Wing } from "../api/client";
import { changesOf, dragHandle, handlesOf, keyStep } from "./handles";
import { placedSections, sectionsOf } from "./planform";
import { arrange, boundsOf, project, silhouette, unproject, wingMesh, type Mesh, type View } from "./sheet";

const WING = {
  type: "wing", span: 10, aspect_ratio: 8, taper_ratio: 0.6, sweep: 0, dihedral: 5, twist: 0, mirrored: true,
  airfoil_root: "NACA2412", airfoil_tip: "NACA2412", root_le_from_nose: 2, root_y: 0, root_z: -0.4, incidence: 0, is_reference: true, breaks: [], control_surfaces: [],
} as unknown as Wing;
const FIN = { ...WING, span: 1.3, aspect_ratio: 1.5, dihedral: 90, mirrored: false, is_reference: false, root_le_from_nose: 6 } as Wing;

const BODY: Mesh = { vertices: [0, 0, 0, 7, -0.6, -0.6, 7, 0.6, -0.6, 7, 0, 0.6], triangles: [0, 2, 1, 0, 3, 2, 0, 1, 3, 1, 2, 3] };
const sheet = arrange(boundsOf([BODY, wingMesh(WING), wingMesh(FIN)]), 1200, 480, { width: 230, height: 200 });
const view = (name: View["name"]) => sheet.views.find((item) => item.view.name === name)!.view;
const handle = (wing: Wing, name: View["name"], id: string) => handlesOf(wing, view(name)).find((item) => item.id === id)!;

it("offers only the handles that a view can show", () => {
  const ids = (wing: Wing, name: View["name"]) => handlesOf(wing, view(name)).map((item) => item.id);
  expect(ids(WING, "top")).toEqual(["0 edge", "0 chord", "1 edge", "1 chord"]);
  expect(ids(WING, "side")).toEqual(["0 edge"]);
  expect(ids(WING, "rear")).toEqual(["0 height", "1 height"]);
  expect(ids(FIN, "top")).toEqual([]);
  expect(ids(FIN, "side")).toEqual(["0 edge", "0 chord", "1 edge", "1 chord"]);
  expect(ids(FIN, "rear")).toEqual([]);
});

it("drags the tip outward and aft, and leaves the chords", () => {
  const top = view("top");
  const { wing, text } = dragHandle(WING, handle(WING, "top", "1 edge"), top, [0.5, 1, 0], 0.01);
  const [root, tip] = placedSections(wing!);
  // The tip follows the pointer in the view, to the nearest step along the slanted wing.
  expect(tip!.y).toBeCloseTo(placedSections(WING)[1]!.y + 1, 1);
  expect(root!.chord).toBeCloseTo(sectionsOf(WING)[0]!.chord, 5);
  expect(tip!.chord).toBeCloseTo(sectionsOf(WING)[1]!.chord, 5);
  expect(wing!.sweep).toBeGreaterThan(4);
  expect(text).toMatch(/from the root, leading edge .* from the nose/);
  expect(Object.keys(changesOf(WING, wing!)).sort()).toEqual(["aspect_ratio", "span", "sweep"]);
});

it("moves the whole wing by its root, and its dihedral in the rear view", () => {
  const moved = dragHandle(WING, handle(WING, "side", "0 edge"), view("side"), [0.304, 0, 0.2], 0.01).wing!;
  expect(changesOf(WING, moved)).toEqual({ root_le_from_nose: 2.3, root_z: -0.2 });
  const raised = dragHandle(WING, handle(WING, "rear", "1 height"), view("rear"), [0, 0, 0.45], 0.01).wing!;
  expect(changesOf(WING, raised)).toEqual({ dihedral: 10 });
  const pressed = handle(WING, "rear", "1 height");
  const once = dragHandle(WING, pressed, view("rear"), [0, 0, keyStep(WING, pressed, 0.01)], 0.01).wing!;
  expect(once.dihedral).toBe(5.5);
});

it("refuses a shape the wing cannot have and says why", () => {
  const { wing, text } = dragHandle(WING, handle(WING, "top", "1 chord"), view("top"), [3, 0, 0], 0.01);
  expect(wing).toBeNull();
  expect(text).toMatch(/tip chord/);
});

it("drags a fin upward in the side view", () => {
  const { wing } = dragHandle(FIN, handle(FIN, "side", "1 edge"), view("side"), [0, 0, 0.2], 0.01);
  expect(wing!.span).toBeCloseTo(1.5, 5);
});

it("draws a wide airplane nose up and a slender rocket nose left, at one scale and in the window", () => {
  expect(view("top").down).toEqual([1, 0, 0]);
  const slender: Mesh = { vertices: BODY.vertices.map((value, i) => (i % 3 ? value / 6 : value)), triangles: BODY.triangles };
  const rocket = arrange(boundsOf([slender]), 1200, 480, { width: 230, height: 200 });
  expect(rocket.views[0]!.view.right).toEqual([1, 0, 0]);
  for (const { views, block } of [sheet, rocket]) {
    for (const box of [...views, block]) {
      expect(box.left).toBeGreaterThanOrEqual(0);
      expect(box.left + box.width).toBeLessThanOrEqual(1200);
      expect(box.top + box.height).toBeLessThanOrEqual(480);
    }
    // The title block covers no view.
    for (const box of views)
      expect(box.left + box.width <= block.left || box.top >= block.top + block.height || box.top + box.height <= block.top).toBe(true);
  }
});

it("goes from the vehicle to the sheet and back", () => {
  for (const { view: one } of sheet.views) {
    const [right, down] = project(one, [1, 2, 3]);
    expect(project(one, unproject(one, right, down))).toEqual([right, down]);
  }
});

it("covers the planform of a wing with its outline", () => {
  const top = sheet.views[0]!.view;
  const triangles = silhouette(wingMesh(WING), top).split("Z").filter(Boolean);
  const area = triangles.reduce((sum, triangle) => {
    const [a, b, c] = triangle.slice(1).split("L").map((pair) => pair.split(",").map(Number)) as [number[], number[], number[]];
    return sum + ((b[0]! - a[0]!) * (c[1]! - a[1]!) - (b[1]! - a[1]!) * (c[0]! - a[0]!)) / 2;
  }, 0);
  expect(area).toBeCloseTo((WING.span ** 2 / WING.aspect_ratio) * Math.cos((5 * Math.PI) / 180), 1);
});

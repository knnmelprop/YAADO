import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { App } from "../App";
import type { ComponentInfo, VehicleDetail, Wing } from "../api/client";
import { FakeSocket, ROCKET, serve } from "../test/server";

const WING = {
  type: "wing", span: 10, aspect_ratio: 8, taper_ratio: 0.6, sweep: 0, dihedral: 0, twist: 0, mirrored: true, airfoil_root: "NACA2412", airfoil_tip: "NACA2412",
  root_le_from_nose: 2, root_y: 0, root_z: 0, incidence: 0, is_reference: true, breaks: [], control_surfaces: [],
} as unknown as Wing;
const COMPONENTS = [
  { type: "axisymmetric_body", label: "Body", group: "Airframe", store: "bodies", description: "", fields: [], example: { type: "axisymmetric_body" } },
  { type: "wing", label: "Wings", group: "Aerodynamics", store: "aero_surfaces", description: "", fields: [], example: WING },
] as unknown as ComponentInfo[];
const BODY = { name: "fuselage", vertices: [0, 0, 0, 7, -0.6, -0.6, 7, 0.6, -0.6, 7, 0, 0.6], triangles: [0, 2, 1, 0, 3, 2, 0, 1, 3, 1, 2, 3] };
const STABILITY = {
  mach: 0.3, alpha: 2, reference_wing: "wing", ref_area: 12.5, ref_length: 1.28, ref_span: 10, cg: 2.5, neutral_point: 2.4, static_margin: -0.08, cg_on_chord: 0.3, neutral_point_on_chord: 0.22,
  cl_alpha: 5, cm_alpha: 0.4, yaw_beta: 0.03, roll_beta: -0.05, alpha_trim: null, cl: 0.4, cd_induced: 0.01, span_efficiency: 0.9, controls: [], assumptions: [],
};

type Config = VehicleDetail["config"];

beforeEach(() => {
  vi.stubGlobal("WebSocket", FakeSocket);
  window.localStorage.clear();
  window.location.hash = "#/hangar";
  // jsdom lays nothing out, and the drawing needs a size.
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(1200);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(600);
});

/** The Hangar with an airplane that keeps what is saved. */
async function open(wing: Wing = WING) {
  let vehicle = {
    ...ROCKET,
    config: { ...ROCKET.config, aero_surfaces: { wing } } as unknown as Config,
    shape: { ...ROCKET.shape, parts: [BODY], length: 7, problem: null },
    solvers: [{ solver_id: "avl_vortex_lattice", ready: true, message: "", options: {} }],
    presets: [{ name: "tailplane", label: "Tailplane", description: "", store: "aero_surfaces", component: { ...WING, span: 3, is_reference: false } }],
  } as unknown as VehicleDetail;
  const saved = () => vehicle.config.aero_surfaces!.wing as Wing;
  const sent = serve({
    "GET /api/components": () => COMPONENTS,
    "GET /api/vehicle": () => vehicle,
    "GET /api/vehicle/stability": () => STABILITY,
    "PUT /api/vehicle": (config) => (vehicle = { ...vehicle, config: config as Config }),
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <App />
    </QueryClientProvider>,
  );
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: /^wing/ }));
  await screen.findByRole("group", { name: "Drawing of Rocket" });
  return { user, saved, sent, vehicle: () => vehicle };
}

const cell = (name: string) => screen.getByLabelText<HTMLInputElement>(name);

it("shapes a wing in the table and takes it back", async () => {
  const { user, saved } = await open();
  expect(cell("Tip, from the root").value).toBe("5");
  await user.clear(cell("Tip, from the root"));
  await user.type(cell("Tip, from the root"), "6{Enter}");
  await waitFor(() => expect(saved().span).toBe(12));
  // The chords and the sweep of the leading edge stay where they were.
  expect(saved().taper_ratio).toBe(0.6);
  await waitFor(() => expect(cell("Tip, from the root").value).toBe("6"));
  await user.click(screen.getByRole("button", { name: "Undo" }));
  await waitFor(() => expect(saved().span).toBe(10));
  await user.click(screen.getByRole("button", { name: "Redo" }));
  await waitFor(() => expect(saved().span).toBe(12));
});

it("takes back one change for every press, however fast", async () => {
  const { user, saved } = await open();
  for (const [length, span] of [["6", 12], ["7", 14], ["8", 16]] as const) {
    await user.clear(cell("Tip, from the root"));
    await user.type(cell("Tip, from the root"), `${length}{Enter}`);
    await waitFor(() => expect(saved().span).toBe(span));
    await waitFor(() => expect(cell("Tip, from the root").value).toBe(length));
  }
  for (let i = 0; i < 2; i += 1) fireEvent.keyDown(document.body, { key: "z", ctrlKey: true });
  await waitFor(() => expect(saved().span).toBe(12));
  for (let i = 0; i < 2; i += 1) fireEvent.keyDown(document.body, { key: "y", ctrlKey: true });
  await waitFor(() => expect(saved().span).toBe(16));
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "Redo" }).disabled).toBe(true);
});

it("adds and removes a section without changing the wing", async () => {
  const { user, saved } = await open();
  await user.click(screen.getByRole("button", { name: "Add section" }));
  await waitFor(() => expect(saved().breaks).toHaveLength(1));
  expect(saved().breaks![0]!.span_fraction).toBe(0.5);
  await user.click(await screen.findByRole("button", { name: "Remove section 2" }));
  await waitFor(() => expect(saved()).toEqual(WING));
});

it("explains a wrong value and keeps it for a correction", async () => {
  const { user, saved } = await open();
  await user.clear(cell("Tip, chord"));
  await user.type(cell("Tip, chord"), "9{Enter}");
  expect((await screen.findByRole("alert")).textContent).toMatch(/tip chord/);
  expect(cell("Tip, chord").value).toBe("9");
  expect(saved()).toEqual(WING);
});

it("drags a point of the wing and saves it once, when it is let go", async () => {
  const { saved, sent } = await open();
  const tip = await screen.findByRole("button", { name: "Tip, leading edge, top view" });
  fireEvent.pointerDown(tip, { button: 0, clientX: 500, clientY: 200 });
  fireEvent.pointerMove(window, { clientX: 520, clientY: 200 });
  fireEvent.pointerMove(window, { clientX: 550, clientY: 200 });
  expect((await screen.findByText(/from the root, leading edge/)).textContent).toMatch(/^[5-7]\.\d+ m/);
  expect(sent).toHaveLength(0);
  fireEvent.pointerUp(window);
  await waitFor(() => expect(saved().span).toBeGreaterThan(10));
  expect(sent).toHaveLength(1);
});

it("moves a point with the arrow keys and saves the presses together", async () => {
  const { saved, sent } = await open();
  const tip = await screen.findByRole("button", { name: "Tip, trailing edge, top view" });
  for (let i = 0; i < 3; i += 1) fireEvent.keyDown(tip, { key: "ArrowDown" });
  await waitFor(() => expect(sent).toHaveLength(1), { timeout: 2000 });
  const chord = (wing: Wing) => (wing.taper_ratio * 2 * wing.span) / wing.aspect_ratio / (1 + wing.taper_ratio);
  expect(chord(saved()) - chord(WING)).toBeCloseTo(0.0325, 2);
});

it("keeps the presses on one point when the next one follows at once", async () => {
  const { saved, sent } = await open();
  fireEvent.keyDown(await screen.findByRole("button", { name: "Tip, leading edge, top view" }), { key: "ArrowRight" });
  fireEvent.keyDown(screen.getByRole("button", { name: "Tip, trailing edge, top view" }), { key: "ArrowDown" });
  await waitFor(() => expect(sent).toHaveLength(1), { timeout: 2000 });
  expect(saved().span).toBeGreaterThan(10);
  const chord = (wing: Wing) => (wing.taper_ratio * 2 * wing.span) / wing.aspect_ratio / (1 + wing.taper_ratio);
  expect(chord(saved())).toBeGreaterThan(chord(WING) + 0.005);
});

it("shows what AVL says and marks what is unstable", async () => {
  await open();
  const block = await screen.findByRole("region", { name: "Stability from AVL" });
  const margin = await within(block).findByText("-8.0 %");
  expect(margin.closest("div")!.className).toBe("unstable");
  expect(within(block).getByText("2.4 m, 22 %")).toBeTruthy();
  expect(within(block).getByText("0.030 /rad").closest("div")!.className).toBe("");
  const files = within(block).getByRole("link", { name: "Export AVL files" });
  expect(files.getAttribute("href")).toBe(`/api/vehicle/avl?${new URLSearchParams({ id: ROCKET.id })}`);
});

it("adds a part that was sized to the vehicle", async () => {
  const { user, vehicle } = await open();
  await user.click(screen.getByRole("button", { name: "Add Tailplane" }));
  await waitFor(() => expect(vehicle().config.aero_surfaces).toHaveProperty("tailplane.span", 3));
});

it("starts a new vehicle from the airplane", async () => {
  const { user, sent } = await open();
  await user.click(screen.getByRole("button", { name: "New" }));
  // jsdom does not open dialogs, so their contents count as hidden.
  await user.click(screen.getByRole("radio", { name: /^Airplane/, hidden: true }));
  await user.click(screen.getByRole("button", { name: "Create", hidden: true }));
  await waitFor(() => expect(sent.at(-1)).toMatchObject({ path: "/api/vehicles", body: { template: "airplane" } }));
});

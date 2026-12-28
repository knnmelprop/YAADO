import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { App } from "../App";
import type { ComponentInfo, VehicleDetail } from "../api/client";
import { FakeSocket, ROCKET, serve } from "../test/server";

const SPAN = { name: "span", label: "Span", kind: "number", unit: "m", description: "", required: true, exclusive_minimum: true, preselect: false, placeholder: "" };
const COMPONENTS = [
  { type: "axisymmetric_body", label: "Body", group: "Airframe", store: "bodies", description: "The body.", fields: [], example: { type: "axisymmetric_body" } },
  { type: "fins", label: "Fins", group: "Aerodynamics", store: "aero_surfaces", description: "Set of equal fins.", fields: [SPAN], example: { type: "fins" } },
] as unknown as ComponentInfo[];

type Config = VehicleDetail["config"];
const names = (config: Config) => [...Object.keys(config.bodies ?? {}), ...Object.keys(config.aero_surfaces ?? {})];

beforeEach(() => {
  vi.stubGlobal("WebSocket", FakeSocket);
  window.location.hash = "#/hangar";
});

/** The Hangar with a vehicle that keeps what is saved. Returns the names of the parts after each save. */
async function open() {
  const surfaces = { canards: { type: "fins", span: 0.1 }, tail: { type: "fins", span: 0.2 } };
  let vehicle = { ...ROCKET, config: { ...ROCKET.config, aero_surfaces: surfaces } as unknown as Config };
  const saves: string[][] = [];
  serve({
    "GET /api/components": () => COMPONENTS,
    "GET /api/vehicle": () => vehicle,
    "PUT /api/vehicle": (config) => {
      vehicle = { ...vehicle, config: config as Config };
      saves.push(names(vehicle.config));
      return vehicle;
    },
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <App />
    </QueryClientProvider>,
  );
  await screen.findByRole("button", { name: /^tail/ });
  return { user: userEvent.setup(), saves };
}

const part = (name: RegExp) => screen.getByRole("button", { name });

it("adds a component with its button, not with a click on its name", async () => {
  const { user, saves } = await open();
  await user.click(screen.getByText("Fins"));
  expect(saves).toEqual([]);
  await user.click(screen.getByRole("button", { name: "Add Fins" }));
  await waitFor(() => expect(saves).toEqual([["fuselage", "canards", "tail", "fins"]]));
  await waitFor(() => expect(part(/^fins/).getAttribute("aria-pressed")).toBe("true"));
});

it("removes several components at once and brings them back", async () => {
  const { user, saves } = await open();
  await user.click(part(/^fuselage/));
  await user.keyboard("{Control>}");
  await user.click(part(/^canards/));
  await user.keyboard("{/Control}");
  await user.click(screen.getByRole("button", { name: "Remove 2 components" }));
  await waitFor(() => expect(saves).toEqual([["tail"]]));
  await user.click(within(await screen.findByRole("alert")).getByRole("button", { name: "Undo" }));
  await waitFor(() => expect(saves[1]).toEqual(["fuselage", "canards", "tail"]));
});

it("removes the selection with the Delete key, but not while typing a value", async () => {
  const { user, saves } = await open();
  await user.click(part(/^tail/));
  await user.click(screen.getByLabelText("Span"));
  await user.keyboard("{Delete}");
  expect(part(/^tail/)).toBeTruthy();
  await user.click(part(/^tail/));
  await user.keyboard("{Delete}");
  await waitFor(() => expect(saves.at(-1)).toEqual(["fuselage", "canards"]));
});

it("describes a component when the mouse rests on it", async () => {
  const { user } = await open();
  const fins = screen.getByText("Fins");
  await user.hover(fins);
  expect((await screen.findByRole("tooltip")).textContent).toContain("Set of equal fins.");
  await user.unhover(fins);
  expect(screen.queryByRole("tooltip")).toBeNull();
});

it("shows where the vehicle's file is", async () => {
  await open();
  expect(screen.getByText(ROCKET.path)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Copy path" })).toBeTruthy();
});

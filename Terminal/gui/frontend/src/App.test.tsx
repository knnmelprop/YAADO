import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { FakeSocket, ROCKET, serve } from "./test/server";

beforeEach(() => {
  vi.stubGlobal("WebSocket", FakeSocket);
  window.location.hash = "#/flight-deck";
});

async function open() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <App />
    </QueryClientProvider>,
  );
  await screen.findByLabelText("Launch angle");
  return userEvent.setup();
}

const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });

it("runs a solver with the values of its form", async () => {
  const sent = serve({ "POST /api/run": () => ({ id: 1 }) });
  const user = await open();
  const angle = screen.getByLabelText("Launch angle");
  await user.clear(angle);
  await user.type(angle, "75");
  await user.click(button("Run"));
  expect(sent).toEqual([
    {
      method: "POST",
      path: "/api/run",
      body: { vehicle_id: ROCKET.id, stages: [{ solver_id: "boost", params: { angle: "75" } }] },
    },
  ]);
});

it("does not run with a value out of range", async () => {
  serve();
  const user = await open();
  const angle = screen.getByLabelText("Launch angle");
  await user.clear(angle);
  await user.type(angle, "95");
  expect(screen.getByText("Must be at most 90")).toBeTruthy();
  expect(button("Run").disabled).toBe(true);
});

it("says why a solver cannot run", async () => {
  serve();
  const user = await open();
  await user.click(screen.getByRole("button", { name: /^Flow/ }));
  expect(button("Run").disabled).toBe(true);
  expect(screen.getByRole("link", { name: "installation guide" }).getAttribute("href")).toBe("https://su2code.github.io");
});

it("runs the stages of the pipeline in order", async () => {
  const sent = serve({ "POST /api/run": () => ({ id: 1 }) });
  const user = await open();
  await user.click(button("Add to pipeline"));
  const angle = screen.getByLabelText("Launch angle");
  await user.clear(angle);
  await user.type(angle, "60");
  await user.click(button("Add to pipeline"));
  await user.click(button("Run pipeline"));
  const body = sent[0]!.body as { stages: { params: object }[] };
  expect(body.stages.map((stage) => stage.params)).toEqual([{ angle: "83" }, { angle: "60" }]);
});

it("follows a run and opens its results at the end", async () => {
  serve({ "POST /api/run/cancel": () => ({ id: 1 }) });
  const user = await open();
  const stage = { solver_id: "boost", name: "Boost", state: "running", started_at: Date.now() / 1000 };
  act(() => FakeSocket.last.push({ stages: [stage] as never, log: ["2026-12-24 10:04:11,123 [INFO] [YAADO.x]: Ignition"] }));
  expect(screen.getByLabelText("Solver log").textContent).toBe("10:04:11  Ignition");
  expect(screen.getByRole("progressbar")).toBeTruthy();
  await user.click(button("Cancel"));
  expect(screen.getByRole("heading", { name: /^Cancelling/ })).toBeTruthy();

  const done = { ...stage, state: "finished", log_id: "Rocket/boost_1" };
  act(() => FakeSocket.last.push({ state: "finished", stages: [done] as never }));
  await waitFor(() => expect(window.location.hash).toContain("log=Rocket%2Fboost_1"));
});

it("shows a refusal of the server", async () => {
  serve({ "POST /api/run": () => Response.json({ detail: "A run is already in progress." }, { status: 409 }) });
  const user = await open();
  await user.click(button("Run"));
  expect((await screen.findByRole("alert")).textContent).toContain("A run is already in progress.");
});

it("switches the color mode and remembers it", async () => {
  serve();
  const user = await open();
  await user.click(button("Switch to light mode"));
  expect(button("Switch to dark mode")).toBeTruthy();
  expect(window.localStorage.getItem("yaado-mode")).toBe("light");
});

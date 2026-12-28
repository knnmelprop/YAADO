import { expect, it } from "vitest";
import { formatRoute, nextRoute, parseRoute } from "./session";

it("keeps names with slashes and spaces in the address", () => {
  const route = { tab: "hangar" as const, vehicle: "My rocket/My rocket.toml", log: "My rocket/barrowman_1" };
  expect(parseRoute(formatRoute(route))).toEqual(route);
});

it("closes the results when the vehicle changes", () => {
  const route = { tab: "main" as const, vehicle: "a.toml", log: "a/run_1" };
  expect(nextRoute(route, { vehicle: "b.toml" }).log).toBeNull();
  expect(nextRoute(route, { tab: "hangar" }).log).toBe("a/run_1");
  // The first vehicle after a start from a link to a run is not a change.
  expect(nextRoute({ ...route, vehicle: null }, { vehicle: "a.toml" }).log).toBe("a/run_1");
});

it("falls back to the main view", () => {
  expect(parseRoute("")).toEqual({ tab: "main", vehicle: null, log: null });
  expect(parseRoute("#/nowhere").tab).toBe("main");
});

import { describe, expect, it } from "vitest";
import type { Series } from "../api/client";
import { countsWholeNumbers, dependentColumns, interpolate, startPosition } from "./sweep";

function series(columns: Record<string, (number | null)[]>, markers: Series["markers"] = []): Series {
  return {
    name: "samples",
    label: "Against time",
    source: "results.json",
    x: "t_s",
    columns: Object.entries(columns).map(([name, values]) => ({ name, label: name, unit: "", values })),
    markers,
    flight: false,
  };
}

describe("interpolate", () => {
  it("works between samples and holds the ends", () => {
    expect(interpolate([0, 1, 3], [0, 10, 30], 2)).toBe(20);
    expect(interpolate([0, 1, 3], [0, 10, 30], -1)).toBe(0);
    expect(interpolate([0, 1, 3], [0, 10, 30], 9)).toBe(30);
  });

  it("takes the later value where a phase ends and the next one starts", () => {
    expect(interpolate([0, 1, 1, 2], [0, 5, 8, 8], 1)).toBe(8);
  });

  it("does not invent values next to a missing sample", () => {
    expect(interpolate([0, 1, 2], [0, null, 2], 0.5)).toBeNull();
  });
});

it("leaves out columns that never change", () => {
  const data = series({ t_s: [0, 1], h_m: [0, 5], mass: [3, 3] });
  expect(dependentColumns(data).map((column) => column.name)).toEqual(["h_m"]);
});

it("shows the distance of a flight last", () => {
  const data = { ...series({ t_s: [0, 1], x_m: [0, 5], h_m: [0, 5], mach: [0, 1] }), flight: true };
  expect(dependentColumns(data).map((column) => column.name)).toEqual(["h_m", "mach", "x_m"]);
});

it("starts at the run's own condition, then at the last event on the way, then in the middle", () => {
  const plain = series({ t_s: [0, 10], h_m: [0, 5] });
  expect(startPosition(plain, [])).toBe(5);
  const events = [{ label: "Burnout", x: 2 }, { label: "Landing", x: 10 }];
  expect(startPosition({ ...plain, markers: events }, [])).toBe(2);
  const own = { name: "t_s", label: "Time", unit: "s", value: 7, headline: false };
  expect(startPosition(plain, [own])).toBe(7);
});

it("moves counts in whole steps", () => {
  expect(countsWholeNumbers({ name: "n", label: "Shocks", unit: "", values: [1, 2, 3] })).toBe(true);
  expect(countsWholeNumbers({ name: "t", label: "Time", unit: "s", values: [1, 2, 3] })).toBe(false);
});

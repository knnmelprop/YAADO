import { expect, it, vi } from "vitest";
import { isZoomed } from "./zoom";

vi.mock("plotly.js-basic-dist-min", () => ({ relayout: vi.fn() }));

it("knows a zoomed plot by either axis", () => {
  const full: [number, number] = [0, 5];
  expect(isZoomed({ xaxis: { range: [0, 5] }, yaxis: { autorange: true } }, full)).toBe(false);
  expect(isZoomed({ xaxis: { range: [1, 2] }, yaxis: { autorange: true } }, full)).toBe(true);
  expect(isZoomed({ xaxis: { range: [0, 5] }, yaxis: { autorange: false } }, full)).toBe(true);
  expect(isZoomed({ xaxis: { autorange: true }, yaxis: { autorange: true } }, null)).toBe(false);
  expect(isZoomed({ xaxis: { autorange: false }, yaxis: { autorange: true } }, null)).toBe(true);
});

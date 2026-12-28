import { expect, it } from "vitest";
import { toPixel, toValue } from "./line";

it("finds the value below the pointer, and stops at the edges of the plot", () => {
  const axis = { left: 100, right: 300, from: 60, to: 90 };
  expect(toPixel(axis, 75)).toBe(200);
  expect(toValue(axis, 200)).toBe(75);
  expect(toValue(axis, 20)).toBe(60);
  expect(toValue(axis, 900)).toBe(90);
});

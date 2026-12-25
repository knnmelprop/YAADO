import { expect, it } from "vitest";
import { alongAxis, dragStep, dragTo } from "./drag";

it("finds the place on the body below the pointer", () => {
  expect(alongAxis([0, 0, 0], [1.5, 0, 8], [0, 0, -1])).toBeCloseTo(1.5);
  // Seen at an angle, the closest place on the axis is ahead of the camera.
  expect(alongAxis([0, 0, 0], [0, 0, 2], [1, 0, -1])).toBeCloseTo(2);
  // The grip may sit off the axis, such as on a fin tip.
  expect(alongAxis([3, 0.4, 0], [3.2, 0.4, 5], [0, 0, -1])).toBeCloseTo(0.2);
  expect(alongAxis([0, 0, 0], [-5, 0, 0], [1, 0, 0])).toBeNull();
});

it("drags in round steps and stops at the ends of the body", () => {
  expect(dragStep(4.57)).toBe(0.01);
  expect(dragStep(0.8)).toBeCloseTo(0.001);
  const travel = { position: 1.234, low: 0, high: 2.5 };
  expect(dragTo(travel, 0.5, 0.01)).toBe(1.73);
  expect(dragTo(travel, 9, 0.01)).toBe(2.5);
  expect(dragTo(travel, -9, 0.01)).toBe(0);
});

import { expect, it } from "vitest";
import { caseName, SOLUTION } from "./Results";

it("finds the surface solutions among the files of a run", () => {
  expect(SOLUTION.exec("artifacts/surface_su2_mach2p00_aoa0p00.vtu")?.[1]).toBe("su2_mach2p00_aoa0p00");
  expect(SOLUTION.test("artifacts/surface_su2_mach2p00_aoa0p00.csv")).toBe(false);
});

it("reads the flight condition from the name of an SU2 case", () => {
  expect(caseName("su2_mach2p00_aoa0p00")).toBe("Mach 2, 0 deg");
  expect(caseName("su2_mach0p85_aoam4p50")).toBe("Mach 0.85, -4.5 deg");
  expect(caseName("my_case")).toBe("my case");
});

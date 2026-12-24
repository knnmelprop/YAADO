import { expect, it } from "vitest";
import { caseName } from "./Results";

it("reads the flight condition from the name of an SU2 case", () => {
  expect(caseName("su2_mach2p00_aoa0p00")).toBe("Mach 2, 0 deg");
  expect(caseName("su2_mach0p85_aoam4p50")).toBe("Mach 0.85, -4.5 deg");
  expect(caseName("my_case")).toBe("my case");
});

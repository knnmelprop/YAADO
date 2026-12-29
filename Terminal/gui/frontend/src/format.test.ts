import { expect, it } from "vitest";
import { formatDuration, formatNumber, formatRunTime, midSentence, prettyUnit, readout, scaleFor } from "./format";

it("picks units that keep numbers short", () => {
  expect(scaleFor("m", 18_400)).toEqual({ scale: 1000, unit: "km" });
  expect(scaleFor("m", 4.57)).toEqual({ scale: 1, unit: "m" });
  expect(scaleFor("Pa", 220_815)).toEqual({ scale: 1000, unit: "kPa" });
  expect(scaleFor("Pa", -5.4e6)).toEqual({ scale: 1e6, unit: "MPa" });
  expect(scaleFor("kg/(N*s)", 6.5e-5).unit).toBe("mg/(N·s)");
});

it("writes numbers with digits that suit their size", () => {
  expect(formatNumber(4.57)).toBe("4.57");
  expect(formatNumber(220.815)).toBe("220.8");
  expect(formatNumber(1020)).toBe("1020");
  expect(formatNumber(207_262)).toBe("207\u2009262");
  expect(formatNumber(-0.0031)).toBe("-0.0031");
  expect(formatNumber(6.5e-5)).toBe("6.50e-5");
  expect(formatNumber(0)).toBe("0");
  expect(formatNumber(null)).toBe("n/a");
});

it("writes units, times and labels", () => {
  expect(prettyUnit("kg/m^3")).toBe("kg/m³");
  expect(formatRunTime("2026-12-24T10:04:11")).toBe("12-24 10:04");
  expect(formatDuration(3.21)).toBe("3.2 s");
  expect(formatDuration(125)).toBe("2 min 5 s");
  expect(midSentence("Dynamic pressure")).toBe("dynamic pressure");
  expect(midSentence("Mach")).toBe("Mach");
});

it("rounds a live readout without a negative zero", () => {
  expect(readout(-7.8e-13, 0)).toBe("0");
  expect(readout(-0.04, 1)).toBe("0.0");
  expect(readout(-25, 1)).toBe("-25.0");
  expect(readout(null, 2)).toBe("n/a");
});

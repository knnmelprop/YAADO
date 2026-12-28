import { expect, it } from "vitest";
import { csvToTabs, fullPath, tableText } from "./clipboard";

it("writes a path as its computer does", () => {
  expect(fullPath("/home/club/FlightLogs/A/run_1", "figures/polar.png")).toBe("/home/club/FlightLogs/A/run_1/figures/polar.png");
  expect(fullPath("C:\\YAADO\\FlightLogs\\run_1", "figures/polar.png")).toBe("C:\\YAADO\\FlightLogs\\run_1\\figures\\polar.png");
});

it("copies tables so that a spreadsheet pastes cells", () => {
  const columns = [{ name: "part", label: "Part", unit: "" }, { name: "x", label: "Position", unit: "m" }];
  expect(tableText({ columns, rows: [["nose", 0.45], ["fins", null]] })).toBe("Part\tPosition [m]\nnose\t0.45\nfins\t");
  expect(csvToTabs('part,note\nnose,"long, thin"\n')).toBe('part\tnote\nnose\t"long, thin"\n');
});

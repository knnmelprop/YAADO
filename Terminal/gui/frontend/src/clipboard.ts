import type { Metric, RecordTable } from "./api/client";

/** Full path of a file in a run folder, written as its computer writes paths. */
export function fullPath(folder: string, path: string): string {
  return folder.includes("\\") ? `${folder}\\${path.replaceAll("/", "\\")}` : `${folder}/${path}`;
}

const heading = (label: string, unit: string) => (unit ? `${label} [${unit}]` : label);

/** A table with tabs between its cells, which spreadsheets paste as cells. */
export function tableText({ columns, rows }: Pick<RecordTable, "columns" | "rows">): string {
  const head = columns.map((column) => heading(column.label, column.unit));
  return [head, ...rows.map((row) => row.map((cell) => String(cell ?? "")))].map((cells) => cells.join("\t")).join("\n");
}

export function metricsText(metrics: Metric[]): string {
  return metrics.map(({ label, value, unit }) => [label, value ?? "", unit].join("\t")).join("\n");
}

/** CSV text with tabs in place of the commas between cells. */
export function csvToTabs(text: string): string {
  return text.replace(/("(?:[^"]|"")*")|,/g, (_, quoted?: string) => quoted ?? "\t");
}

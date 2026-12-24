import type { RecordTable } from "../api/client";
import { formatNumber, prettyUnit } from "../format";

/** Records as a table. Numbers are right-aligned. */
export function DataTable({ table }: { table: RecordTable }) {
  return (
    <div className="table-box" tabIndex={0} role="region" aria-label={table.label}>
      <table>
        <thead>
          <tr>
            {table.columns.map((column, index) => (
              <th key={index} className={typeof table.rows[0]?.[index] === "number" ? "number" : undefined}>
                {column.label}
                {column.unit && <span> {prettyUnit(column.unit)}</span>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row, index) => (
            <tr key={index}>
              {row.map((cell, position) => (
                <td key={position} className={typeof cell === "number" ? "number" : undefined}>
                  {typeof cell === "number" ? formatNumber(cell) : typeof cell === "boolean" ? (cell ? "yes" : "no") : cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

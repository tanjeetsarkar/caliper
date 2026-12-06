import type { QueryResult } from "../api/query";
import { categoryLabel, formatValue, type Cell } from "./data";

export function DataTable({ result, caption, maxRows = 500 }: { result: QueryResult; caption: string; maxRows?: number }) {
  const columns = result.data.schema.filter((item) => !item.name.startsWith("__") || item.name === "__cohort_age__");
  const rows = Math.min(result.data.row_count, maxRows);
  return (
    <div className="table-scroll" tabIndex={0} role="region" aria-label={`${caption} (table)`}>
      <table className="data-table">
        <caption className="visually-hidden">{caption}</caption>
        <thead>
          <tr>{columns.map((item) => <th key={item.name} scope="col">{item.label ?? item.name}</th>)}</tr>
        </thead>
        <tbody>
          {Array.from({ length: rows }, (_, index) => (
            <tr key={index}>
              {columns.map((item) => {
                const value = (result.data.columns[item.name]?.[index] ?? null) as Cell;
                return (
                  <td key={item.name} className={typeof value === "number" ? "numeric" : undefined}>
                    {typeof value === "number" ? formatValue(value) : categoryLabel(value)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {result.data.row_count > rows && <p className="hint">Showing the first {rows} rows. Download CSV for all rows.</p>}
    </div>
  );
}

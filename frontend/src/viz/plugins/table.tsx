import { DataTable } from "../DataTable";
import { categoryLabel, column, columnLabel, formatValue } from "../data";
import { buildBaseIntent } from "../intent";
import type { VizPlugin, VizRenderProps } from "../types";

function TableRender({ result, height }: VizRenderProps) {
  return (
    <div style={{ maxHeight: height, overflow: "auto" }}>
      <DataTable result={result} caption="Chart data" />
    </div>
  );
}

export const tablePlugin: VizPlugin = {
  type: "table",
  label: "Table",
  description: "Exact values in rows and columns.",
  icon: "☰",
  controls: { metrics: { min: 1, max: 10 }, dimensions: { min: 0, max: 5 }, timeGrain: true, hint: "Pick at least one metric." },
  buildIntent: buildBaseIntent,
  Render: TableRender,
};

/** Pivot: first dimension as rows, second dimension as columns, first metric as values. */
export function pivotData(result: VizRenderProps["result"], rowDimension: string, columnDimension: string, metric: string) {
  const rowValues = column(result, rowDimension).map(categoryLabel);
  const columnValues = column(result, columnDimension).map(categoryLabel);
  const values = column(result, metric);
  const rows = [...new Set(rowValues)];
  const columns = [...new Set(columnValues)];
  const cells = new Map<string, unknown>();
  rowValues.forEach((row, index) => cells.set(`${row}\u0000${columnValues[index]}`, values[index]));
  return { rows, columns, value: (row: string, col: string) => cells.get(`${row}\u0000${col}`) ?? null };
}

function PivotRender({ result, query, height }: VizRenderProps) {
  const [rowDimension, columnDimension] = query.dimensions;
  if (!rowDimension || !columnDimension) return <TableRender result={result} query={query} options={{}} palette={[]} height={height} />;
  const metric = query.metrics[0];
  const pivot = pivotData(result, rowDimension.name, columnDimension.name, metric);
  return (
    <div className="table-scroll" style={{ maxHeight: height }} tabIndex={0} role="region" aria-label="Pivot table">
      <table className="data-table">
        <caption className="visually-hidden">
          {columnLabel(result, metric)} by {columnLabel(result, rowDimension.name)} and {columnLabel(result, columnDimension.name)}
        </caption>
        <thead>
          <tr>
            <th scope="col">{columnLabel(result, rowDimension.name)}</th>
            {pivot.columns.map((col) => <th key={col} scope="col">{col}</th>)}
          </tr>
        </thead>
        <tbody>
          {pivot.rows.map((row) => (
            <tr key={row}>
              <th scope="row">{row}</th>
              {pivot.columns.map((col) => <td key={col} className="numeric">{formatValue(pivot.value(row, col))}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export const pivotPlugin: VizPlugin = {
  type: "pivot",
  label: "Pivot table",
  description: "Cross-tab one metric by two dimensions (rows × columns).",
  icon: "⊞",
  controls: { metrics: { min: 1, max: 1 }, dimensions: { min: 2, max: 2 }, timeGrain: true, hint: "Pick one metric and two dimensions." },
  buildIntent: buildBaseIntent,
  Render: PivotRender,
};

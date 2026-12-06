interface CaliperTable {
  headers: string[];
  rows: (string | number | boolean)[][];
  semantic_version: string;
  generation: string;
}

async function main(
  workbook: ExcelScript.Workbook,
  caliperBaseUrl: string,
  refreshCode: string,
): Promise<string> {
  if (!/^https:\/\/[A-Za-z0-9.-]+(?::\d{1,5})?$/i.test(caliperBaseUrl)) {
    throw new Error("Enter the HTTPS Caliper origin without a path.");
  }
  const response = await fetch(`${caliperBaseUrl}/api/v1/spreadsheets/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code: refreshCode }),
    redirect: "error",
  });
  if (!response.ok) {
    throw new Error(`Caliper refresh failed (HTTP ${response.status}). Obtain a new code.`);
  }
  const data = await response.json() as CaliperTable;
  if (!data.headers.length || data.rows.some((row) => row.length !== data.headers.length)) {
    throw new Error("Caliper returned an invalid table.");
  }
  const sheet = workbook.getWorksheet("Caliper Data") ?? workbook.addWorksheet("Caliper Data");
  const previous = sheet.getUsedRange();
  if (previous) previous.clear(ExcelScript.ClearApplyTo.contents);
  const values = [data.headers, ...data.rows];
  sheet.getRangeByIndexes(0, 0, values.length, data.headers.length).setValues(values);
  return `Refreshed ${data.rows.length} rows; version ${data.semantic_version}; generation ${data.generation}.`;
}

// @vitest-environment node
import { readFileSync } from "node:fs";
import { URL } from "node:url";
import { runInNewContext } from "node:vm";
import ts from "typescript";
import { expect, it, vi } from "vitest";

const table = {
  headers: ["Region", "Revenue"],
  rows: [["North", 25], ["'=1+1", 10]],
  semantic_version: "sha256:example",
  generation: "generation-1",
};

it("the Excel script posts a one-use code and replaces only its managed sheet", async () => {
  const source = readFileSync(
    new URL("../../../integrations/excel/CaliperRefresh.ts", import.meta.url), "utf8",
  );
  const script = ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.None },
  }).outputText;
  const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => table });
  const clear = vi.fn();
  const setValues = vi.fn();
  const sheet = {
    getUsedRange: () => ({ clear }),
    getRangeByIndexes: vi.fn().mockReturnValue({ setValues }),
  };
  const workbook = { getWorksheet: vi.fn().mockReturnValue(sheet), addWorksheet: vi.fn() };
  const main = runInNewContext(`${script}\nmain`, {
    fetch, ExcelScript: { ClearApplyTo: { contents: "contents" } },
  });

  const summary = await main(workbook, "https://caliper.test", "one-use-code");
  expect(fetch).toHaveBeenCalledWith(
    "https://caliper.test/api/v1/spreadsheets/refresh",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ code: "one-use-code" }),
      redirect: "error",
    }),
  );
  expect(workbook.getWorksheet).toHaveBeenCalledWith("Caliper Data");
  expect(clear).toHaveBeenCalledOnce();
  expect(setValues).toHaveBeenCalledWith([table.headers, ...table.rows]);
  expect(summary).toContain("generation-1");

  fetch.mockResolvedValueOnce({ ok: false, status: 401 });
  clear.mockClear();
  await expect(main(workbook, "https://caliper.test", "expired")).rejects.toThrow("HTTP 401");
  expect(clear).not.toHaveBeenCalled();
});

it("the Google Sheets script asks before replacing data and does not send codes in URLs", () => {
  const script = readFileSync(
    new URL("../../../integrations/google/Code.gs", import.meta.url), "utf8",
  ).replace("https://YOUR-CALIPER-HOST", "https://caliper.test");
  const setValues = vi.fn();
  const sheet = { clearContents: vi.fn(), getRange: vi.fn().mockReturnValue({ setValues }) };
  const ui = {
    Button: { OK: "OK", CANCEL: "CANCEL" },
    ButtonSet: { OK_CANCEL: "OK_CANCEL" },
    alert: vi.fn().mockReturnValue("OK"),
    prompt: vi.fn().mockReturnValue({
      getSelectedButton: () => "OK",
      getResponseText: () => "one-use-code",
    }),
  };
  const book = { getSheetByName: vi.fn().mockReturnValue(sheet), toast: vi.fn() };
  const fetch = vi.fn().mockReturnValue({
    getResponseCode: () => 200,
    getContentText: () => JSON.stringify(table),
  });
  const refresh = runInNewContext(`${script}\nrefreshCaliper`, {
    SpreadsheetApp: { getUi: () => ui, getActiveSpreadsheet: () => book },
    UrlFetchApp: { fetch },
  });

  refresh();
  expect(fetch).toHaveBeenCalledWith(
    "https://caliper.test/api/v1/spreadsheets/refresh",
    expect.objectContaining({
      payload: JSON.stringify({ code: "one-use-code" }),
      followRedirects: false,
    }),
  );
  expect(book.getSheetByName).toHaveBeenCalledWith("Caliper Data");
  expect(sheet.clearContents).toHaveBeenCalledOnce();
  expect(setValues).toHaveBeenCalledWith([table.headers, ...table.rows]);
  ui.alert.mockReturnValueOnce("CANCEL");
  fetch.mockClear();
  refresh();
  expect(fetch).not.toHaveBeenCalled();
});

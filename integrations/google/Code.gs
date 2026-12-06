const CALIPER_ORIGIN = "https://YOUR-CALIPER-HOST";
const CALIPER_SHEET = "Caliper Data";

function onOpen() {
  SpreadsheetApp.getUi()
    .createMenu("Caliper")
    .addItem("Refresh data", "refreshCaliper")
    .addToUi();
}

function refreshCaliper() {
  const ui = SpreadsheetApp.getUi();
  if (!/^https:\/\/[A-Za-z0-9.-]+(?::\d{1,5})?$/i.test(CALIPER_ORIGIN) ||
      CALIPER_ORIGIN.includes("YOUR-CALIPER")) {
    throw new Error("Configure the HTTPS Caliper origin in the script.");
  }
  const book = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = book.getSheetByName(CALIPER_SHEET);
  if (sheet && ui.alert(
    "Replace Caliper Data",
    "This will replace all contents of the Caliper Data sheet.",
    ui.ButtonSet.OK_CANCEL,
  ) !== ui.Button.OK) return;
  const prompt = ui.prompt("Caliper refresh", "Enter your one-use refresh code:", ui.ButtonSet.OK_CANCEL);
  if (prompt.getSelectedButton() !== ui.Button.OK) return;
  const response = UrlFetchApp.fetch(`${CALIPER_ORIGIN}/api/v1/spreadsheets/refresh`, {
    method: "post",
    contentType: "application/json",
    payload: JSON.stringify({ code: prompt.getResponseText() }),
    muteHttpExceptions: true,
    followRedirects: false,
  });
  if (response.getResponseCode() !== 200) {
    throw new Error(`Caliper refresh failed (HTTP ${response.getResponseCode()}). Obtain a new code.`);
  }
  const data = JSON.parse(response.getContentText());
  if (!Array.isArray(data.headers) || !data.headers.length ||
      !Array.isArray(data.rows) || data.rows.some((row) => row.length !== data.headers.length)) {
    throw new Error("Caliper returned an invalid table.");
  }
  if (!sheet) sheet = book.insertSheet(CALIPER_SHEET);
  sheet.clearContents();
  const values = [data.headers, ...data.rows];
  sheet.getRange(1, 1, values.length, data.headers.length).setValues(values);
  book.toast(`Refreshed ${data.rows.length} rows; version ${data.semantic_version}.`, "Caliper");
}

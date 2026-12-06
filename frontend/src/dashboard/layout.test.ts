import { describe, expect, it } from "vitest";

import { emptyDefinition, type DashboardItem } from "../api/dashboards";
import { keyboardLayoutChange, pruneFilterTargets } from "./layout";

const items: DashboardItem[] = [{ id: "a", type: "chart", chart_id: "c", x: 0, y: 0, w: 6, h: 8 }];

describe("keyboard layout editing", () => {
  it("moves with arrows and resizes with shift+arrows", () => {
    expect(keyboardLayoutChange(items, "a", "ArrowRight", false)).toMatchObject({
      items: [{ x: 1, y: 0, w: 6, h: 8 }],
      message: "Moved to column 2, row 1, 6 columns wide, 8 rows tall.",
    });
    expect(keyboardLayoutChange(items, "a", "ArrowDown", true)?.items[0]).toMatchObject({ w: 6, h: 9 });
  });

  it("keeps items inside the 12-column grid", () => {
    expect(keyboardLayoutChange(items, "a", "ArrowLeft", false)?.items[0].x).toBe(0);
    const right = [{ ...items[0], x: 6 }];
    expect(keyboardLayoutChange(right, "a", "ArrowRight", false)?.items[0].x).toBe(6);
    expect(keyboardLayoutChange(right, "a", "ArrowRight", true)?.items[0].w).toBe(6);
    expect(keyboardLayoutChange(items, "a", "Enter", false)).toBeNull();
  });
});

describe("saving", () => {
  it("drops filter targets for removed items but keeps all-chart filters", () => {
    const definition = {
      ...emptyDefinition(),
      tabs: [{ id: "main", title: "Overview", items }],
      filters: [
        { id: "f1", label: "Region", kind: "dimension" as const, dimension: "region", default: null, applies_to: ["a", "gone"] },
        { id: "f2", label: "Period", kind: "time_range" as const, dimension: "order_date", default: null, applies_to: null },
      ],
    };
    expect(pruneFilterTargets(definition).filters.map((filter) => filter.applies_to)).toEqual([["a"], null]);
  });
});

import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { queryResult } from "../../test/fixtures";
import { CohortMatrixTile } from "./CohortMatrixTile";

const chart = vi.hoisted(() => ({ option: undefined as unknown }));
vi.mock("./EChartCanvas", () => ({
  EChartCanvas: ({ option }: { option: unknown }) => {
    chart.option = option;
    return <div data-testid="cohort-chart" />;
  },
}));

afterEach(cleanup);

describe("cohort matrix", () => {
  it("supports keyboard-selected diagonals and preserves nulls and low samples", async () => {
    const result = queryResult();
    result.data = {
      schema: [{
        name: "cohort_loss_or_churn_rate",
        type: "number",
        label: "Churn",
        format: null,
        direction: "lower_is_better",
        ratio_parts: {
          numerator_col: "__num_cohort_loss_or_churn_rate",
          denominator_col: "__den_cohort_loss_or_churn_rate",
          sample_size_col: "__n_cohort_loss_or_churn_rate",
          min_sample_size_threshold: 100,
        },
      }],
      columns: {
        origin_month: ["2024-12-01", "2025-01-01", "2025-02-01"],
        __cohort_age__: [1, 0, null],
        cohort_loss_or_churn_rate: [0.125, null, 0.2],
        __num_cohort_loss_or_churn_rate: [12, null, 20],
        __den_cohort_loss_or_churn_rate: [96, null, 100],
        __n_cohort_loss_or_churn_rate: [48, 48, 100],
      },
      row_count: 3,
      truncated: false,
    };
    const selectPoint = vi.fn();
    const view = render(
      <CohortMatrixTile
        result={result}
        isPending={false}
        isFetching={false}
        error={null}
        onRetry={vi.fn()}
        onSelectPoint={selectPoint}
      />,
    );
    const originalOption = chart.option;
    view.rerender(
      <CohortMatrixTile
        result={result}
        isPending={false}
        isFetching
        error={null}
        onRetry={vi.fn()}
        onSelectPoint={selectPoint}
      />,
    );
    expect(chart.option).toBe(originalOption);
    fireEvent.change(screen.getByLabelText("Highlight calendar month"), { target: { value: "2025-01" } });
    expect(screen.getByText(/Diagonal: 2025-01/)).toBeTruthy();
    expect(screen.getByText(/fewer than 100 accounts/i)).toBeTruthy();

    expect(screen.queryByRole("table", { name: "Cohort point details", hidden: true })).toBeNull();
    fireEvent.click(screen.getByText("View cohort point details and annotate"));
    const table = await screen.findByRole("table", { name: "Cohort point details" });
    expect(within(table).queryByText("2025-02")).toBeNull();
    expect(within(table).getAllByText("n/a").length).toBeGreaterThan(0);
    fireEvent.click(within(table).getByRole("button", { name: /2024-12.*age 1/i }));
    expect(selectPoint).toHaveBeenCalledWith(
      expect.objectContaining({ origin_month: "2024-12", age: 1, calendar_month: "2025-01" }),
    );

    expect(chart.option).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Curves" }));
    expect(screen.getByText(/Diagonal: 2025-01/)).toBeTruthy();
    expect(chart.option).toMatchObject({
      series: expect.arrayContaining([
        expect.objectContaining({
          name: "2024-12",
          data: expect.arrayContaining([
            expect.objectContaining({
              calendarMonth: "2025-01",
              symbol: "emptyCircle",
              itemStyle: expect.objectContaining({ color: "#c27b25", borderColor: "#c27b25" }),
            }),
          ]),
        }),
      ]),
    });
  });
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import { PointAnnotation } from "./PointAnnotation";

afterEach(cleanup);

it("does not offer annotation writes for a read-only persona", () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <PointAnnotation dashboardId="dashboard" target={{}} filterContext={{}} readOnly />
    </QueryClientProvider>,
  );
  expect(screen.getByText(/read-only access/i)).toBeTruthy();
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.queryByRole("button", { name: /add note/i })).toBeNull();
});

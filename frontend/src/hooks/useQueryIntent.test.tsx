import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { executeQuery } from "../api/client";
import { initialIntent, queryResult } from "../test/fixtures";
import { useQueryIntent } from "./useQueryIntent";

vi.mock("../api/client", () => ({ executeQuery: vi.fn() }));

function provider() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
}

describe("useQueryIntent", () => {
  beforeEach(() => {
    window.history.replaceState(null, "", "/");
    vi.resetAllMocks();
  });
  afterEach(cleanup);

  it("preserves filter history and restores back and forward navigation", async () => {
    const { result } = renderHook(() => useQueryIntent(initialIntent, false), { wrapper: provider() });
    const setRegion = (region: string) => result.current.setIntent((intent) => ({
      ...intent,
      filters: [{ dimension: "region", operator: "eq", values: [region] }],
    }));
    act(() => setRegion("north"));
    act(() => setRegion("west"));
    expect(result.current.intent.filters?.[0].values).toEqual(["west"]);
    act(() => window.history.back());
    await waitFor(() => expect(result.current.intent.filters?.[0].values).toEqual(["north"]));
    act(() => window.history.forward());
    await waitFor(() => expect(result.current.intent.filters?.[0].values).toEqual(["west"]));
  });

  it("reports malformed deep links and uses a safe default", () => {
    window.history.replaceState(null, "", `/?intent=${encodeURIComponent('{"model":"orders","metrics":"bad","filters":"bad"}')}`);
    const { result } = renderHook(() => useQueryIntent(initialIntent, false), { wrapper: provider() });
    expect(result.current.intent).toEqual(initialIntent);
    expect(result.current.intentError).toMatch(/invalid/i);
  });

  it("refetches stale cache results after the server refresh", async () => {
    const stale = queryResult(1);
    stale.state_classification = "syncing_stale";
    stale.provenance.cache_status = "hit_stale";
    stale.provenance.freshness_status = "stale";
    vi.mocked(executeQuery).mockResolvedValueOnce(stale).mockResolvedValue(queryResult(2));
    const { result } = renderHook(() => useQueryIntent(initialIntent, true, false), { wrapper: provider() });
    await waitFor(() => expect(result.current.data?.data.columns.revenue).toEqual([1]));
    await waitFor(() => expect(result.current.data?.data.columns.revenue).toEqual([2]), { timeout: 5000 });
    expect(executeQuery).toHaveBeenCalledTimes(2);
  });

  it("aborts superseded requests and keeps only the latest result", async () => {
    let firstSignal: AbortSignal | undefined;
    vi.mocked(executeQuery).mockImplementation((intent, signal) => {
      if (!intent.filters?.length) {
        firstSignal = signal;
        return new Promise((_resolve, reject) => {
          signal.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")));
        });
      }
      return Promise.resolve(queryResult(42));
    });
    const { result } = renderHook(() => useQueryIntent(initialIntent, true, false), { wrapper: provider() });
    await waitFor(() => expect(firstSignal).toBeDefined());
    act(() => result.current.setIntent((intent) => ({
      ...intent,
      filters: [{ dimension: "region", operator: "eq", values: ["north"] }],
    })));
    await waitFor(() => expect(result.current.data?.data.columns.revenue).toEqual([42]));
    expect(firstSignal?.aborted).toBe(true);
  });

  it("keeps the previous view after a failed refresh but clears it on sign-out", async () => {
    vi.mocked(executeQuery)
      .mockResolvedValueOnce(queryResult(7))
      .mockRejectedValue(new Error("network unavailable"));
    const { result, rerender } = renderHook(
      ({ enabled }) => useQueryIntent(initialIntent, enabled, false),
      { wrapper: provider(), initialProps: { enabled: true } },
    );
    await waitFor(() => expect(result.current.data?.data.columns.revenue).toEqual([7]));
    act(() => result.current.setIntent((intent) => ({
      ...intent,
      filters: [{ dimension: "region", operator: "eq", values: ["north"] }],
    })));
    await waitFor(() => expect(result.current.error?.message).toBe("network unavailable"), { timeout: 5000 });
    expect(result.current.data?.data.columns.revenue).toEqual([7]);
    rerender({ enabled: false });
    expect(result.current.data).toBeUndefined();
  });

  it.each([true, false])(
    "does not show a previous identity's result while the next session loads (cache cleared: %s)",
    async (clearCache) => {
    let finishNext: (value: ReturnType<typeof queryResult>) => void = () => {
      throw new Error("Next query did not start");
    };
    vi.mocked(executeQuery)
      .mockResolvedValueOnce(queryResult(111))
      .mockReturnValue(new Promise((resolve) => { finishNext = resolve; }));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const { result, rerender } = renderHook(
      ({ enabled }) => useQueryIntent(initialIntent, enabled, false),
      { wrapper, initialProps: { enabled: true } },
    );
    await waitFor(() => expect(result.current.data?.data.columns.revenue).toEqual([111]));
    if (clearCache) act(() => client.clear());
    rerender({ enabled: false });
    if (clearCache) act(() => client.clear());
    rerender({ enabled: true });
    await waitFor(() => expect(executeQuery).toHaveBeenCalledTimes(2));
    expect(result.current.data).toBeUndefined();
    await act(async () => finishNext(queryResult(222)));
    await waitFor(() => expect(result.current.data?.data.columns.revenue).toEqual([222]));
    },
  );
});

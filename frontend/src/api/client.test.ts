import { afterEach, describe, expect, it, vi } from "vitest";

import { initialIntent, queryResult } from "../test/fixtures";
import {
  executeQuery,
  exportCsv,
  getAccessToken,
  SESSION_EXPIRED_EVENT,
  setAccessToken,
} from "./client";

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe("authenticated requests", () => {
  it("clears an invalid session and notifies the dashboard on a 401", async () => {
    setAccessToken("expired-token");
    const expired = vi.fn();
    window.addEventListener(SESSION_EXPIRED_EVENT, expired);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: "invalid or expired" }), { status: 401 }),
    ));

    await expect(executeQuery(initialIntent, new AbortController().signal)).rejects.toMatchObject({
      status: 401,
    });
    expect(getAccessToken()).toBeNull();
    expect(expired).toHaveBeenCalledOnce();
    window.removeEventListener(SESSION_EXPIRED_EVENT, expired);
  });

  it("does not clear a newer session when an older request returns 401", async () => {
    setAccessToken("old-token");
    let respond!: (response: Response) => void;
    vi.stubGlobal("fetch", vi.fn().mockImplementation(
      () => new Promise<Response>((resolve) => { respond = resolve; }),
    ));
    const pending = executeQuery(initialIntent, new AbortController().signal);
    setAccessToken("new-token");
    respond(new Response(JSON.stringify({ detail: "invalid" }), { status: 401 }));

    await expect(pending).rejects.toMatchObject({ status: 401 });
    expect(getAccessToken()).toBe("new-token");
  });
});

describe("background queries", () => {
  it("waits for the completed job result rather than returning a job as data", async () => {
    setAccessToken("token");
    const result = queryResult(42);
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({
        job_id: "job-1", request_id: "request-1", status: "queued",
      }), { status: 202 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({
        job_id: "job-1", request_id: "request-1", status: "running",
      }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({
        job_id: "job-1", request_id: "request-1", status: "completed", result,
      }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const controller = new AbortController();

    await expect(executeQuery({
      ...initialIntent,
      execution_options: { allow_stale_cache: true, priority: "background", timeout_ms: 30000 },
    }, controller.signal)).resolves.toEqual(result);
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls[1][0]).toContain("/api/v1/query/jobs/job-1");
    expect(fetchMock.mock.calls[1][1].signal).toBe(controller.signal);
  });

  describe("CSV export", () => {
    it("quotes and neutralizes formula-like headers and values from background results", async () => {
      setAccessToken("token");
      const result = queryResult(10);
      result.data.schema[0].label = "=HYPERLINK(\"https://example.invalid\")";
      result.data.columns.revenue = ["\t=1+1", -2];
      result.data.row_count = 2;
      vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({
        job_id: "export-1",
        request_id: "request-1",
        status: "completed",
        result,
      }), { status: 202 })));

      await expect(exportCsv({
        ...initialIntent,
        execution_options: { allow_stale_cache: false, priority: "background", timeout_ms: 30000 },
      })).resolves.toBe(
        '"\'=HYPERLINK(""https://example.invalid"")"\r\n"\'\t=1+1"\r\n"-2"\r\n',
      );
    });
  });

  it("stops polling when a background query is abandoned", async () => {
    setAccessToken("token");
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
      job_id: "job-2", request_id: "request-2", status: "queued",
    }), { status: 202 }));
    vi.stubGlobal("fetch", fetchMock);
    const controller = new AbortController();
    const pending = executeQuery({
      ...initialIntent,
      execution_options: { allow_stale_cache: true, priority: "background", timeout_ms: 30000 },
    }, controller.signal);
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());
    controller.abort();

    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
    expect(fetchMock).toHaveBeenCalledOnce();
  });

  it("surfaces a failed background job", async () => {
    setAccessToken("token");
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({
        job_id: "job-3", request_id: "request-3", status: "queued",
      }), { status: 202 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({
        job_id: "job-3", request_id: "request-3", status: "failed",
        error_message: "Warehouse unavailable",
      }), { status: 200 })));

    await expect(executeQuery({
      ...initialIntent,
      execution_options: { allow_stale_cache: true, priority: "background", timeout_ms: 30000 },
    }, new AbortController().signal)).rejects.toThrow("Warehouse unavailable");
  });

  it("reports a completed job that has no result", async () => {
    setAccessToken("token");
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({
        job_id: "job-4", request_id: "request-4", status: "queued",
      }), { status: 202 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({
        job_id: "job-4", request_id: "request-4", status: "completed", result: null,
      }), { status: 200 })));

    await expect(executeQuery({
      ...initialIntent,
      execution_options: { allow_stale_cache: true, priority: "background", timeout_ms: 30000 },
    }, new AbortController().signal)).rejects.toThrow("completed without a result");
  });
});

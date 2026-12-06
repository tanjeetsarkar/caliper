import { afterEach, describe, expect, it, vi } from "vitest";

import { json } from "../test/fixtures";
import { ApiError, NetworkError, request, setAccessToken, SESSION_EXPIRED_EVENT } from "./client";
import { humanError } from "./errors";

afterEach(() => vi.unstubAllGlobals());

describe("API errors", () => {
  it("turns a failed fetch into the can't-reach message with retry", async () => {
    setAccessToken("token");
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    const error = await request("/charts").catch((caught) => caught);
    expect(error).toBeInstanceOf(NetworkError);
    expect(humanError(error)).toMatchObject({
      message: "Can't reach the Caliper server. Check that it is running, then try again.",
      retryable: true,
    });
  });

  it("maps 403 to a permission message naming the role", () => {
    const human = humanError(new ApiError("Missing scope", 403), "edit dashboards", "Analyst");
    expect(human.message).toBe("You don't have permission to edit dashboards. Ask an admin for the Analyst role.");
  });

  it("shows the server message for 409 and 422", async () => {
    setAccessToken("token");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({ detail: { code: "chart_in_use", message: "This chart is used by 2 dashboards." } }, 409)));
    const error = await request("/charts/1", { method: "DELETE" }).catch((caught) => caught);
    expect(error).toMatchObject({ status: 409, code: "chart_in_use" });
    expect(humanError(error).message).toBe("This chart is used by 2 dashboards.");
    expect(humanError(new ApiError("name: field required", 422)).message).toBe("name: field required");
  });

  it("clears the session and asks to sign in on 401", async () => {
    setAccessToken("token");
    const expired = vi.fn();
    window.addEventListener(SESSION_EXPIRED_EVENT, expired);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({ detail: "Token expired" }, 401)));
    const error = await request("/charts").catch((caught) => caught);
    window.removeEventListener(SESSION_EXPIRED_EVENT, expired);
    expect(expired).toHaveBeenCalled();
    expect(humanError(error).signIn).toBe(true);
  });
});

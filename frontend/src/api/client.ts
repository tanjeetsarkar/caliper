const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "";
const TOKEN_KEY = "caliper_access_token";
export const SESSION_EXPIRED_EVENT = "caliper:session-expired";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code?: string,
    readonly detail?: unknown,
    readonly traceId?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** Thrown when the server could not be reached at all (fetch rejected). */
export class NetworkError extends Error {
  constructor() {
    super("Can't reach the Caliper server. Check that it is running, then try again.");
    this.name = "NetworkError";
  }
}

export function getAccessToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function setAccessToken(token: string | null): void {
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
}

export function apiUrl(path: string): string {
  return `${API_BASE}/api/v1${path}`;
}

interface RequestOptions extends RequestInit {
  authenticated?: boolean;
}

/** Low-level fetch: adds auth, maps network failures and non-2xx responses to typed errors. */
export async function apiFetch(path: string, options: RequestOptions = {}): Promise<Response> {
  const { authenticated = true, ...init } = options;
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  let token: string | null = null;
  if (authenticated) {
    token = getAccessToken();
    if (!token) throw new ApiError("Sign in to continue.", 401);
    headers.set("Authorization", `Bearer ${token}`);
  }
  let response: Response;
  try {
    response = await fetch(apiUrl(path), { ...init, headers });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new NetworkError();
  }
  if (!response.ok) {
    if (response.status === 401 && token && getAccessToken() === token) {
      setAccessToken(null);
      window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
    }
    throw await apiErrorFromResponse(response);
  }
  return response;
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const response = await apiFetch(path, options);
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export function jsonBody(method: string, body: unknown): RequestInit {
  return { method, body: JSON.stringify(body) };
}

export async function apiErrorFromResponse(response: Response): Promise<ApiError> {
  const traceId = response.headers.get("X-Trace-ID") ?? undefined;
  const body: unknown = await response.json().catch(() => null);
  const detail = isRecord(body) && "detail" in body ? body.detail : body;
  let message = `Request failed (${response.status}).`;
  let code: string | undefined;
  if (typeof detail === "string") message = detail;
  else if (Array.isArray(detail)) message = validationMessage(detail);
  else if (isRecord(detail)) {
    if (typeof detail.message === "string") message = detail.message;
    if (typeof detail.code === "string") code = detail.code;
  }
  const detailTrace = isRecord(detail) && typeof detail.trace_id === "string" ? detail.trace_id : traceId;
  return new ApiError(message, response.status, code, detail, detailTrace);
}

function validationMessage(items: unknown[]): string {
  const messages = items.flatMap((item) => {
    if (!isRecord(item) || typeof item.msg !== "string") return [];
    const field = Array.isArray(item.loc) ? item.loc.filter((part) => part !== "body").join(".") : "";
    return [field ? `${field}: ${item.msg}` : item.msg];
  });
  return messages.length ? messages.join("; ") : "Some fields are not valid.";
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function downloadText(text: string, filename: string, type: string): void {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

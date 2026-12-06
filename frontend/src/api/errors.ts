import { ApiError, NetworkError } from "./client";

export interface HumanError {
  title: string;
  message: string;
  retryable: boolean;
  signIn: boolean;
}

const ROLE_FOR_SCOPE: Record<string, string> = {
  "charts:write": "Analyst",
  "dashboards:write": "Analyst",
  "drafts:write": "Analyst",
  "exports:csv": "Analyst",
  "versions:approve": "Steward",
  "versions:activate": "Steward",
  "admin:read": "Admin",
};

/**
 * Turns any thrown value into a plain-language message.
 * `action` completes "You don't have permission to …", e.g. "edit dashboards".
 */
export function humanError(error: unknown, action = "do this", role?: string): HumanError {
  if (error instanceof NetworkError) {
    return { title: "Can't reach the Caliper server", message: error.message, retryable: true, signIn: false };
  }
  if (error instanceof ApiError) {
    if (error.status === 401) {
      return { title: "Please sign in", message: "Your session has ended. Sign in again to continue.", retryable: false, signIn: true };
    }
    if (error.status === 403) {
      const needed = role ?? roleFromMessage(error.message) ?? "right";
      return {
        title: "Permission needed",
        message: `You don't have permission to ${action}. Ask an admin for the ${needed} role.`,
        retryable: false,
        signIn: false,
      };
    }
    if (error.status === 404) {
      return { title: "Not found", message: "This item doesn't exist or was deleted.", retryable: false, signIn: false };
    }
    if (error.status === 409 || error.status === 422) {
      return { title: "That didn't work", message: error.message, retryable: false, signIn: false };
    }
    if (error.status >= 500) {
      return {
        title: "Something went wrong on the server",
        message: `${error.message}${error.traceId ? ` (support code ${error.traceId})` : ""}`,
        retryable: true,
        signIn: false,
      };
    }
    return { title: "That didn't work", message: error.message, retryable: true, signIn: false };
  }
  const message = error instanceof Error ? error.message : "Something unexpected happened.";
  return { title: "Something went wrong", message, retryable: true, signIn: false };
}

function roleFromMessage(message: string): string | undefined {
  const scope = Object.keys(ROLE_FOR_SCOPE).find((key) => message.includes(key));
  return scope ? ROLE_FOR_SCOPE[scope] : undefined;
}

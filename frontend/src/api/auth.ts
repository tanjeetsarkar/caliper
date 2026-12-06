import { jsonBody, request } from "./client";

export type Role = "viewer" | "analyst" | "steward" | "admin";
export const ROLE_ORDER: Role[] = ["viewer", "analyst", "steward", "admin"];

export interface Persona {
  id: string;
  label: string;
  role: Role;
  description: string;
}

export interface OidcConfig {
  issuer: string;
  client_id: string;
  scopes: string;
  audience: string | null;
}

export interface AuthConfig {
  mode: "local" | "oidc";
  personas: Persona[];
  oidc: OidcConfig | null;
}

export interface Capabilities {
  subject: string;
  display_name: string;
  tenant_id: string;
  role: Role;
  roles: string[];
  scopes: string[];
}

export function fetchAuthConfig(signal?: AbortSignal): Promise<AuthConfig> {
  return request<AuthConfig>("/auth/config", { signal, authenticated: false });
}

export async function issueLocalToken(persona: string): Promise<string> {
  const result = await request<{ access_token: string }>("/auth/local-token", {
    ...jsonBody("POST", { persona }),
    authenticated: false,
  });
  return result.access_token;
}

export function fetchCapabilities(signal?: AbortSignal): Promise<Capabilities> {
  return request<Capabilities>("/auth/capabilities", { signal });
}

export function roleAtLeast(role: Role | undefined, minimum: Role): boolean {
  if (!role) return false;
  return ROLE_ORDER.indexOf(role) >= ROLE_ORDER.indexOf(minimum);
}

export const ROLE_LABELS: Record<Role, string> = {
  viewer: "Viewer",
  analyst: "Analyst",
  steward: "Steward",
  admin: "Admin",
};

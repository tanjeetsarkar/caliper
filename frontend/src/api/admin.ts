import { request } from "./client";

export interface SetupCheck {
  id: "warehouse" | "git" | "sign_in" | "metrics" | "dashboards";
  label: string;
  ok: boolean;
  detail: string;
  help_url: string;
}

export interface Connection {
  name: string;
  adapter: string;
  env_var: string;
  description: string;
  configured: boolean;
}

export interface ConnectionTest {
  ok: boolean;
  message: string;
  latency_ms: number | null;
}

export async function getSetup(signal?: AbortSignal): Promise<SetupCheck[]> {
  return (await request<{ checks: SetupCheck[] }>("/admin/setup", { signal })).checks;
}

export async function listConnections(signal?: AbortSignal): Promise<Connection[]> {
  return (await request<{ connections: Connection[] }>("/admin/connections", { signal })).connections;
}

export function testConnection(name: string): Promise<ConnectionTest> {
  return request<ConnectionTest>(`/admin/connections/${encodeURIComponent(name)}/test`, { method: "POST" });
}

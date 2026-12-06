import { apiFetch, jsonBody, request } from "./client";
import type { QueryIntent, QueryResult } from "./query";

export interface DraftInput {
  model: string;
  name: string;
  label: string;
  source_metric: string;
  aggregation: "sum" | "avg" | "ratio";
  denominator_metric?: string | null;
  owner: string;
  stakeholder_summary: string;
  analyst_guidance: string;
  glossary_refs: string[];
}

export interface Draft {
  id: string;
  name: string;
  label: string;
  model: string;
  status: "draft" | "submitted";
  yaml: string;
  branch?: string | null;
  commit?: string | null;
  created_by: string;
  created_at: string;
}

export interface SubmitResult {
  branch: string;
  commit: string;
  pushed: boolean;
  remote: string | null;
}

const path = (id: string) => `/drafts/${encodeURIComponent(id)}`;

export async function listDrafts(signal?: AbortSignal): Promise<Draft[]> {
  return (await request<{ drafts: Draft[] }>("/drafts", { signal })).drafts;
}

export function createDraft(input: DraftInput): Promise<Draft> {
  return request<Draft>("/drafts", jsonBody("POST", input));
}

export function previewDraft(draft: Draft, signal?: AbortSignal): Promise<QueryResult> {
  const intent: Partial<QueryIntent> = { model: draft.model, metrics: [draft.name], source_surface: "draft_preview" };
  return request<QueryResult>(`${path(draft.id)}/preview`, { ...jsonBody("POST", { intent }), signal });
}

export function submitDraft(id: string): Promise<SubmitResult> {
  return request<SubmitResult>(`${path(id)}/submit`, { method: "POST" });
}

export async function downloadDraftPatch(id: string): Promise<string> {
  return (await apiFetch(`${path(id)}/patch`)).text();
}

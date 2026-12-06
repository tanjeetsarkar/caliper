import { request } from "./client";

export interface Version {
  sha: string;
  short_sha: string;
  subject: string;
  author: string;
  committed_at: string;
  state: "live" | "available" | "previous" | "invalid";
  regulated_change: boolean;
  approvals: { by: string; at: string }[];
  approvals_required: 0 | 1;
  errors: string[];
}

export interface VersionList {
  live: Version | null;
  branch: string;
  remote: string | null;
  last_synced_at: string | null;
  versions: Version[];
}

export interface VersionDiff {
  sha: string;
  base_sha: string | null;
  files: { path: string; status: "added" | "modified" | "deleted"; diff: string }[];
  summary: {
    metrics_added: string[];
    metrics_changed: string[];
    metrics_removed: string[];
    models_changed: string[];
  };
}

const path = (sha: string) => `/versions/${encodeURIComponent(sha)}`;

export function listVersions(signal?: AbortSignal): Promise<VersionList> {
  return request<VersionList>("/versions", { signal });
}

export function syncVersions(): Promise<VersionList> {
  return request<VersionList>("/versions/sync", { method: "POST" });
}

export function getVersionDiff(sha: string, signal?: AbortSignal): Promise<VersionDiff> {
  return request<VersionDiff>(`${path(sha)}/diff`, { signal });
}

export function approveVersion(sha: string): Promise<Version> {
  return request<Version>(`${path(sha)}/approve`, { method: "POST" });
}

export function makeVersionLive(sha: string): Promise<Version> {
  return request<Version>(`${path(sha)}/make-live`, { method: "POST" });
}

export function needsApproval(version: Version): boolean {
  return version.regulated_change && version.approvals.length < version.approvals_required;
}

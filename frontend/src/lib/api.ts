import "server-only";

import type {
  AccountHit,
  AccountProfile,
  Alert,
  AlertDetail,
  ExploreOptions,
  ExploreResult,
  Health,
  ModelInfo,
  MonitoringDay,
  SarResult,
  SimulationResult,
  UploadReport,
} from "@/lib/types";

// Server-side only: the API key never reaches the browser. Behind an HTTPS-inspecting
// proxy or antivirus, start Next.js with NODE_OPTIONS=--use-system-ca.
const BASE_URL = (process.env.FINGUARD_API_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");
const API_KEY = process.env.FINGUARD_API_KEY;

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status?: number,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE_URL}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...(API_KEY ? { "X-API-Key": API_KEY } : {}),
        ...init?.headers,
      },
      cache: "no-store",
    });
  } catch (err) {
    throw new ApiError(`API unreachable at ${BASE_URL} (${(err as Error).message})`);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new ApiError(body.detail ?? `${res.status} ${res.statusText}`, res.status);
  }
  return (await res.json()) as T;
}

export const apiTarget = () =>
  BASE_URL.includes("azurecontainerapps.io") ? "Azure Container Apps" : "local";

export const getHealth = () => request<Health>("/health");
export const getModel = () => request<ModelInfo>("/model");
export const getMonitoring = () => request<MonitoringDay[]>("/monitoring");

export async function getMonitoringDay(day: string): Promise<MonitoringDay | null> {
  const rows = await request<MonitoringDay[]>(`/monitoring?date=${encodeURIComponent(day)}`);
  return rows[0] ?? null;
}

export function getAlerts(day: string, limit = 50, openOnly = false): Promise<Alert[]> {
  const params = new URLSearchParams({ date: day, limit: String(limit), open_only: String(openOnly) });
  return request<Alert[]>(`/alerts?${params}`);
}

export const getAlert = (id: string) => request<AlertDetail>(`/alerts/${encodeURIComponent(id)}`);

export const postDecision = (id: string, body: { decision: string; analyst: string; comment: string | null }) =>
  request<{ alert_id: string; decision: string }>(`/alerts/${encodeURIComponent(id)}/decision`, {
    method: "POST",
    body: JSON.stringify(body),
  });

export const postSarDraft = (id: string) =>
  request<SarResult>(`/alerts/${encodeURIComponent(id)}/sar-draft`, { method: "POST" });

export const getExploreOptions = () => request<ExploreOptions>("/explore/options");

export function getExplore(params: { metric: string; by: string; date_from?: string; date_to?: string; payment_format?: string }) {
  const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][]);
  return request<ExploreResult>(`/explore?${qs}`);
}

export const searchAccounts = (q: string) => request<AccountHit[]>(`/accounts?q=${encodeURIComponent(q)}`);
export const getAccount = (id: string) => request<AccountProfile>(`/accounts/${encodeURIComponent(id)}`);

export const postSimulation = (body: Record<string, unknown>) =>
  request<SimulationResult>("/simulate", { method: "POST", body: JSON.stringify(body) });

export async function postUpload(file: File, commit: boolean): Promise<UploadReport> {
  const form = new FormData();
  form.append("file", file, file.name);
  let res: Response;
  try {
    res = await fetch(`${BASE_URL}/ingest?commit=${commit}`, {
      method: "POST",
      body: form,
      headers: API_KEY ? { "X-API-Key": API_KEY } : {},
      cache: "no-store",
    });
  } catch (err) {
    throw new ApiError(`API unreachable at ${BASE_URL} (${(err as Error).message})`);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new ApiError(body.detail ?? `${res.status} ${res.statusText}`, res.status);
  }
  return (await res.json()) as UploadReport;
}

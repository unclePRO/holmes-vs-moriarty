import { useCallback, useEffect, useRef, useState } from "react";
import type { AppInfo, ArtifactKind, BundleSummary, CaseDetail, CasePage, CaseView, JobStatus, NewCase, NewRun, Overview, Readiness } from "./types";

export const SAMPLE_MODE = import.meta.env.MODE === "sample";

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, message: string) {
    super(message);
  }
}

/** Every request goes through here. Use it for your own routes too: request<MyView>("/cases/…/trust"). */
export async function request<T>(path: string, options: { body?: unknown; signal?: AbortSignal } = {}): Promise<T> {
  if (SAMPLE_MODE) return (await import("./sample")).answer<T>(path, options.body !== undefined);
  let reply: Response;
  try {
    reply = await fetch(`/api${path}`, options.body === undefined ? { signal: options.signal } : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(options.body), signal: options.signal,
    });
  } catch (error) {
    if (options.signal?.aborted) throw error;
    throw new ApiError(0, "offline", "The app is not answering. Check that it is still running in the terminal.");
  }
  const data = await reply.json().catch(() => null);
  if (!reply.ok || data === null) throw new ApiError(reply.status, data?.error?.code ?? "bad_reply", data?.error?.message ?? "The app is not answering properly. Check the terminal.");
  return data as T;
}

const id = encodeURIComponent;
export const paths = {
  app: "/app", overview: "/overview", bundles: "/bundles",
  readiness: (bundleId: string) => `/bundles/${id(bundleId)}/readiness`,
  cases: (query: { view?: CaseView | ""; search?: string; kind?: string; limit?: number; offset?: number } = {}) => {
    const params = new URLSearchParams(Object.entries(query).filter(([, value]) => value !== undefined && value !== "").map(([key, value]) => [key, String(value)]));
    return `/cases${params.size ? `?${params}` : ""}`;
  },
  case: (caseId: string) => `/cases/${id(caseId)}`,
  run: (caseId: string, runId: string) => `/cases/${id(caseId)}/runs/${id(runId)}`,
  artifact: (caseId: string, runId: string, kind: ArtifactKind) => `/cases/${id(caseId)}/runs/${id(runId)}/artifacts/${kind}`,
};
export const downloadUrl = (caseId: string, runId: string, kind: ArtifactKind) => `/api${paths.artifact(caseId, runId, kind)}?download=true`;

export const dossierUrl = (caseId: string, runId: string) => `/api${paths.run(caseId, runId)}/dossier`;

export const createCase = (body: NewCase) => request<CaseDetail>("/cases", { body });
export const startRun = (caseId: string, body: NewRun = {}) => request<JobStatus>(`${paths.case(caseId)}/runs`, { body });
export const cancelJob = (jobId: string) => request<JobStatus>(`/jobs/${id(jobId)}/cancel`, { body: {} });

export interface Loaded<T> {
  data: T | null;
  error: ApiError | null;
  loading: boolean;
  reload: () => Promise<void>;
}

/** Loads a path and keeps the last good data on screen while it loads again. Pass null to load nothing. */
export function useApi<T>(path: string | null, every?: (data: T | null) => number | null): Loaded<T> {
  const [state, setState] = useState<{ path: string | null; data: T | null; error: ApiError | null }>({ path: null, data: null, error: null });
  const [tick, setTick] = useState(0);
  const control = useRef<AbortController | null>(null);
  const load = useCallback(async () => {
    if (path === null) return;
    control.current?.abort();
    const mine = (control.current = new AbortController());
    try {
      const data = await request<T>(path, { signal: mine.signal });
      if (!mine.signal.aborted) setState({ path, data, error: null });
    } catch (error) {
      if (mine.signal.aborted) return;
      const known = error instanceof ApiError ? error : new ApiError(0, "unknown", "Something went wrong.");
      setState(old => ({ path, data: old.path === path ? old.data : null, error: known }));
    } finally {
      if (!mine.signal.aborted) setTick(value => value + 1);
    }
  }, [path]);
  useEffect(() => { void load(); return () => control.current?.abort(); }, [load]);
  const fresh = state.path === path, data = fresh ? state.data : null;
  const delay = path === null ? null : every?.(data) ?? null;
  useEffect(() => {
    if (delay === null || tick === 0) return;
    const timer = setTimeout(() => void load(), delay);
    return () => clearTimeout(timer);
  }, [tick, delay, load]);
  return { data, error: fresh ? state.error : null, loading: path !== null && !fresh, reload: load };
}

export const useAppInfo = () => useApi<AppInfo>(paths.app);
export const useOverview = () => useApi<Overview>(paths.overview, () => 4000);
export const useBundles = () => useApi<BundleSummary[]>(paths.bundles);
export const useReadiness = (bundleId: string | null) => useApi<Readiness>(bundleId && paths.readiness(bundleId));
export const useCases = (query: Parameters<typeof paths.cases>[0]) => useApi<CasePage>(paths.cases(query), () => 4000);
/** The raw result of a run, for example useArtifact(run, "trace"). It is masked by the server. */
export const useArtifact = <T,>(run: { case_id: string; run_id: string } | null, kind: ArtifactKind) => useApi<T>(run && paths.artifact(run.case_id, run.run_id, kind));

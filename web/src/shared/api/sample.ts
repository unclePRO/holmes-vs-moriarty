// Used only by `npm run sample`: real results saved from real runs, so pages can be built without the server.
import type { CaseDetail, CaseView } from "./types";
import { ApiError } from "./client";
import sample from "../fixtures/sample.json";
import artifacts from "../fixtures/sample-artifacts.json";
import studio from "../fixtures/sample-studio.json";

const cases = sample.cases as unknown as CaseDetail[];
const views: Record<CaseView, (item: CaseDetail) => boolean> = {
  in_progress: item => item.active_run_id !== null,
  high_severity: item => ["high", "critical"].includes(item.latest_run?.severity ?? ""),
  waiting_review: item => item.latest_run?.diagnosis_status === "diagnosed" && ["proposed", "needs_investigation"].includes(item.latest_run.approval_state ?? ""),
  inconclusive: item => item.latest_run?.diagnosis_status === "inconclusive",
  no_action: item => item.latest_run?.diagnosis_status === "false_alarm",
  failed: item => item.latest_run?.state === "failed",
  attacks: item => item.attack,
  not_started: item => item.latest_run === null,
};

function find(path: string): unknown {
  const [route, query] = path.split("?"), params = new URLSearchParams(query), parts = route.split("/").slice(1);
  if (route === "/app") return sample.app;
  if (route === "/overview") return sample.overview;
  if (route === "/bundles") return sample.bundles;
  if (parts[0] === "bundles") return (sample.readiness as Record<string, unknown>)[parts[1]];
  if (route === "/cases") {
    const view = params.get("view") as CaseView | null, search = (params.get("search") ?? "").toLowerCase();
    const items = cases.filter(item => (!view || views[view](item)) && item.display_name.toLowerCase().includes(search));
    return { items, total: items.length, limit: 50, offset: 0 };
  }
  if (route === "/memory/playbooks") return { items: studio.memory.guides };
  if (route === "/memory/incidents") {
    const like = params.get("similar_to"), words = (params.get("q") ?? "").toLowerCase().split(/\s+/).filter(Boolean);
    const items = like ? (studio.memory.similar as unknown as Record<string, typeof studio.memory.all>)[like] ?? [] : studio.memory.all;
    return { items: items.filter(one => words.every(word => JSON.stringify(one).toLowerCase().includes(word)) && (!params.get("domain") || one.failure_domain === params.get("domain")) && (!params.get("status") || one.status === params.get("status"))) };
  }
  const item = cases.find(one => one.case_id === parts[1]), run = item?.runs.find(one => one.run_id === parts[3]);
  if (parts.length === 2) return item;
  if (parts.length === 4) return run;
  if (parts[4] === "investigation" && run) return (studio.runs as Record<string, unknown>)[run.run_id];
  if (parts[4] === "artifacts" && run) return (artifacts as Record<string, Record<string, unknown>>)[run.run_id]?.[parts[5]];
}

export async function answer<T>(path: string, writes: boolean): Promise<T> {
  await new Promise(done => setTimeout(done, 150));
  if (writes) throw new ApiError(409, "sample_data", "This is sample data, so nothing can be started or changed.");
  const data = find(path);
  if (data === undefined) throw new ApiError(404, "not_found", "There is no sample data for this.");
  return data as T;
}

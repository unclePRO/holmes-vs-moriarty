import { paths } from "@shared/api/client";
import type { JobState } from "@shared/api/types";
import type { Sales } from "./Report";

export interface Menu { choices: { id: string; title: string }[]; report: Sales; questions: string[]; problems: number; kinds: { name: string; problems: { id: string; title: string }[] }[]; clues: number }
export interface View {
  questions: { ask: string; answer: string; found: boolean }[];
  title: string; short: string; advice: string; status: string; ready: boolean; changes: boolean; note: "" | "blocked" | "ignored";
  swap: { now: string; after: string } | null; total: { now: number | null; after: number } | null;
  proof: { steps: { quotes: { quote: string }[] }[]; seconds: number; unchanged: boolean; cause: string; missing: string[]; summary: string; patch: string | null; tested: string; undo: string[]; doubts: string[] };
  decision: { state: string; seen: string; error: string | null; again: { changed: boolean } | null };
}
export interface Answer { result: "right" | "half" | "unsure" | "wrong"; moriarty: string; sealed_text: string; rows: [string, string, string][] }
export interface AttackState { case_id: string; seal: string; clues: number; report: Sales; questions: string[]; run_state: JobState | null; error: string | null; view: View | null; answer: Answer | null }

export const attackPath = (caseId: string) => `${paths.case(caseId)}/attack`;
/** The report as it would be with the fix. Not shown once somebody has rejected the fix. */
export const afterFix = (view: View | null) => (view && view.decision.state !== "rejected" ? view.total?.after : undefined);

/** Worked out here in the browser, so the server cannot simply claim that the answer was not changed. */
export async function fingerprint(text: string) {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(bytes)].map(byte => byte.toString(16).padStart(2, "0")).join("");
}

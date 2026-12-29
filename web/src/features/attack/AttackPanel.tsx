import { useApi } from "@shared/api/client";
import type { JobState } from "@shared/api/types";
import { LinkButton } from "@shared/ui";
import { afterFix, attackPath, type AttackState } from "./data";
import { Report } from "./Report";
import "./attack.css";

/** The shop's report on the incident page, with the way back to the attack. */
export function AttackPanel({ caseId, state }: { caseId: string; state: JobState | null }) {
  // The state is part of the address, so the panel loads again when HOLMES finishes.
  const { data } = useApi<AttackState>(`${attackPath(caseId)}?state=${state}`);
  if (!data) return null;
  return <div className="stack tight"><Report sales={data.report} after={afterFix(data.view)} small />{data.view && <div><LinkButton to={`/attack/${caseId}?step=${data.answer ? "answer" : "watch"}`}>{data.answer ? "See the real answer" : "Watch the attack"}</LinkButton></div>}</div>;
}

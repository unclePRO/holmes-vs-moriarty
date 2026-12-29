import { createContext, useContext } from "react";
import type { CaseDetail, RunSummary } from "./api/types";

export interface CaseContext {
  item: CaseDetail;
  /** The run being looked at: the newest one, or the one chosen in the run history. */
  run: RunSummary | null;
  reload: () => Promise<void>;
}
export const CaseProvider = createContext<CaseContext | null>(null);

/** For the pages inside a case: Investigation, Remediation and Trust. */
export function useCase(): CaseContext {
  const value = useContext(CaseProvider);
  if (!value) throw new Error("useCase only works on a page inside a case.");
  return value;
}

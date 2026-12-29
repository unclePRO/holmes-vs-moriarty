import { useState } from "react";
import { Button } from "@shared/ui";

export const QUESTIONS: Record<string, string> = { recent_changes: "Recent changes to the code", config: "The settings", data: "The data", dependency: "Other services", other: "Something else" };
/** agent.approval records who decided. There are no accounts in this app, so it does not ask. */
export const REVIEWER = "Local reviewer";

/** Approve, reject or look again. The same buttons are used for attacks and for every other incident. */
export function DecisionForm({ approve, canApprove = true, busy, onDecide }: { approve: string; canApprove?: boolean; busy: boolean; onDecide: (decision: string, question: string) => void }) {
  const [again, setAgain] = useState(false), [question, setQuestion] = useState("recent_changes");
  return (
    <div className="stack">
      <div className="row"><Button look="approve" disabled={busy || !canApprove} onClick={() => onDecide("approve", question)}>{approve}</Button><Button disabled={busy} onClick={() => onDecide("reject", question)}>Reject</Button>
        <Button disabled={busy} aria-expanded={again} onClick={() => setAgain(!again)}>Look again</Button></div>
      {again && <div className="row end"><label className="field">What should HOLMES check again?<select value={question} onChange={event => setQuestion(event.target.value)}>{Object.entries(QUESTIONS).map(([key, text]) => <option key={key} value={key}>{text}</option>)}</select></label>
        <Button disabled={busy} onClick={() => { setAgain(false); onDecide("send_back", question); }}>Check it again</Button></div>}
    </div>
  );
}

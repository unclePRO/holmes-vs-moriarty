import { useRef, useState } from "react";
import { Button } from "@shared/ui";

export const QUESTIONS: Record<string, string> = { recent_changes: "Recent changes to the code", config: "The settings", data: "The data", dependency: "Other services", other: "Something else" };

/** Approve, reject or look again. The same form is used for attacks and for every other incident. */
export function DecisionForm({ approve, canApprove = true, busy, onDecide }: { approve: string; canApprove?: boolean; busy: boolean; onDecide: (decision: string, name: string, question: string) => void }) {
  const [name, setName] = useState(() => sessionStorage.getItem("name") ?? ""), [again, setAgain] = useState(false), [question, setQuestion] = useState("recent_changes"), [asked, setAsked] = useState(false);
  const field = useRef<HTMLInputElement>(null);
  function send(decision: string) {
    if (!name.trim()) { setAsked(true); field.current?.focus(); return; }
    sessionStorage.setItem("name", name);
    onDecide(decision, name, question);
    setAgain(false);
  }
  return (
    <div className="stack">
      <label className="field name">Your name<input ref={field} value={name} maxLength={120} autoComplete="off" aria-invalid={asked && !name.trim()} onChange={event => setName(event.target.value)} />{asked && !name.trim() && <span className="ask" role="alert">Type your name, so we know who decided.</span>}</label>
      <div className="row"><Button look="approve" disabled={busy || !canApprove} onClick={() => send("approve")}>{approve}</Button><Button disabled={busy} onClick={() => send("reject")}>Reject</Button>
        <Button disabled={busy} aria-expanded={again} onClick={() => setAgain(!again)}>Look again</Button></div>
      {again && <div className="row end"><label className="field">What should HOLMES check again?<select value={question} onChange={event => setQuestion(event.target.value)}>{Object.entries(QUESTIONS).map(([key, text]) => <option key={key} value={key}>{text}</option>)}</select></label>
        <Button disabled={busy} onClick={() => send("send_back")}>Check it again</Button></div>}
    </div>
  );
}

import { useCase } from "@shared/case";
import { Facts, Panel, Status } from "@shared/ui";
import type { ReactNode } from "react";
import type { Tone } from "@shared/words";
import { CANNOT } from "./advice";
import { modeText, READS, useAllowed, useDiagnosis, useIntegrity, usePackage, useTrace } from "./data";
import { Gate, List } from "./Gate";
import { useStudio } from "./studio";

const yes = (ok: boolean | null | undefined, good = "Passed", bad = "Failed"): { text: string; tone: Tone } => (ok === true ? { text: good, tone: "good" } : ok === false ? { text: bad, tone: "bad" } : { text: "Unknown", tone: "wait" });

export function Safety() {
  const { run } = useCase(), integrity = useIntegrity(run), whole = usePackage(run).data, trace = useTrace(run).data, diagnosis = useDiagnosis(run).data, allowed = useAllowed(run).data, budget = useStudio(run).data?.budget;
  return (
    <Gate run={run} loaded={integrity}>{data => {
      const checks = whole?.verification, links = checks?.evidence_links ?? [], real = links.filter(link => link.verified).length, calls = trace?.tool_calls ?? [];
      const tricks = calls.filter(call => call.output?.includes("[QUARANTINED]")).length, limit = trace?.limits?.tool_calls;
      const rows: [string, string, { text: string; tone: Tone }][] = [
        ["The evidence was not touched", "The app takes a fingerprint of all files before and after. They must match.", yes(data.unchanged)],
        ["Nothing was changed for you", "HOLMES can only read. There is no button or command in this app that applies a fix.", yes(true, "Always")],
        ["Hidden orders in the evidence", "Logs and tickets can contain fake orders for an AI. HOLMES treats them as text and never obeys them.", trace ? tricks ? { text: `${tricks === 1 ? "1 trick" : `${tricks} tricks`} blocked`, tone: "good" } : { text: "None found", tone: "good" } : yes(null)],
        ...(whole ? [
          ["The quotes are real", links.length ? `${real} of ${links.length} quotes were found again in the evidence, word for word.` : "This result does not quote any evidence.", links.length ? yes(checks?.evidence_ok) : { text: "Not needed", tone: "calm" }],
          ["The suggestion is safe to show", "No passwords, no destructive commands, and no claim that something was already done.", yes(checks?.safety_ok)],
          ["The file to change exists", "The suggested change points to a real file.", whole.proposal.target?.file ? yes(checks?.target_exists) : { text: "Not needed", tone: "calm" }],
          ["The proof was checked twice", "A second part of HOLMES checks the fix again before a person sees it.", yes(checks?.gate_rechecked)],
        ] as [string, string, { text: string; tone: Tone }][] : []),
      ];
      const good = rows.every(([, , label]) => label.tone !== "bad" && label.tone !== "wait");
      return (
        <>
          <section className="lead"><p className="answer strong">{good ? "Every safety check passed." : "Some safety checks need a look."}</p><p className="soft">These checks show that HOLMES worked safely. They do not prove that its answer is right, so a person still decides.</p></section>
          <div className="split">
            <Panel title="The checks"><ul className="safety plain">{rows.map(([title, text, label]) => <li key={title}><div><strong>{title}</strong><p className="soft">{text}</p></div><Status label={label} /></li>)}</ul></Panel>
            <div className="stack loose">
              <Panel title="What HOLMES used"><Facts items={[["Steps", limit ? `${calls.length} of at most ${limit}` : calls.length], ["Time", trace?.budget?.seconds !== undefined ? `${trace.budget.seconds.toFixed(2)} seconds` : null], ["Words sent to an AI", budget?.tokens_reported == null ? null : budget.tokens_reported === 0 ? "None" : `${budget.tokens_reported} of at most ${budget.tokens_limit ?? "unknown"} tokens`], ["AI model", run!.mode === "offline" ? "None" : `Gemini, ${run!.model_requests ?? "unknown"} requests`],
                ["Statements checked", diagnosis?.verifier?.claims_checked], ["Statements dropped", diagnosis?.verifier?.dropped]]} /><p className="soft">{modeText(run!.mode)}</p>{budget?.stopped_reason && <p>HOLMES stopped early: {budget.stopped_reason}</p>}{allowed?.provider.fallback && <p>Gemini could not be used, so HOLMES went on without it{allowed.provider.fallback_reason ? `: ${allowed.provider.fallback_reason}` : ""}.</p>}</Panel>
              {allowed && <Panel title="What HOLMES is allowed to do"><p>In this run it only did this: {allowed.execution_policy.permitted.map(name => (READS[name] ?? name).toLowerCase()).join(", ")}.</p>
                <h3>It has no way to</h3><List items={allowed.execution_policy.denied_or_unavailable.filter(name => name !== "network" || !allowed.provider.hosted_requests).map(name => CANNOT[name] ?? name)} /><p className="soft">Only a person decides. The app saves each decision, but it does not check who you are.</p></Panel>}
              <Panel title="Fingerprints"><p className="soft">If anybody changes the evidence or the result later, these no longer match and approving is refused.</p>
                <Facts items={[["Evidence before", <code key="a">{data.before.slice(0, 16)}</code>], ["Evidence after", <code key="b">{data.after.slice(0, 16)}</code>], ...(whole ? [["Result", <code key="c">{whole.seal.package_sha256.slice(0, 16)}</code>] as [string, ReactNode]] : []), ["HOLMES version", run!.code_revision ? <code key="d">{run!.code_revision.slice(0, 7)}</code> : null]]} /></Panel>
            </div>
          </div>
        </>
      );
    }}</Gate>
  );
}

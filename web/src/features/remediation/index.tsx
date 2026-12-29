import { useState } from "react";
import { ApiError, paths, request, useApi } from "@shared/api/client";
import type { RunSummary } from "@shared/api/types";
import { useCase } from "@shared/case";
import { Button, Code, ErrorBox, Facts, LinkButton, Panel, Status } from "@shared/ui";
import type { Tone } from "@shared/words";

interface RemediationView {
  schema_version: string;
  diagnosis_status: string | null;
  diagnosis: { status: string | null; root_cause: string | null; confidence: Record<string, unknown> | null };
  action: string | null;
  target: { file?: string | null; setting?: string | null; repository?: string | null } | null;
  changes: { patch: string | null; patch_applies: string; method: string | null; detail: string | null };
  gate: { status: string; passed: boolean; reasons: string[] };
  verification: Record<string, unknown>;
  proof: { result?: string; scope?: string; method?: string; detail?: string; comparison?: { now?: number | null; after?: number | null } };
  prerequisites: string[];
  uncertainties: string[];
  alternatives: Record<string, unknown>[];
  prevention: Record<string, unknown>[];
  regression_tests: Record<string, unknown>[];
  review: { state: string; decisions: Record<string, unknown>[] };
  allowed_actions: string[];
  revision: number | null;
  package_id: string | null;
  proposal_id: string | null;
  seal: { package_sha256: string };
  rollback: string[];
  validation: Record<string, unknown>[];
  revision_links: Record<string, unknown>[];
  applied: boolean;
}

interface Simulation {
  check_id: string;
  scope: string;
  limitations: string[];
  checks: { check_id: string; kind: string; status: string; measured_value: number | null; reference_value: number | null; unit: string | null; scope: string; limitations: string }[];
  applied: boolean;
}

const gateStatus = (view: RemediationView): { text: string; tone: Tone } =>
  view.gate.status === "blocked" ? { text: "Blocked", tone: "bad" } :
  view.gate.status === "not_applicable" ? { text: "Not applicable", tone: "calm" } :
  view.gate.passed ? { text: "Ready for review", tone: "wait" } : { text: "Needs review", tone: "wait" };

export default function Remediation() {
  const { item, run, reload } = useCase();
  const base = run ? `${paths.run(run.case_id, run.run_id)}` : null;
  const loaded = useApi<RemediationView>(base ? `${base}/remediation` : null);
  const [simulation, setSimulation] = useState<Simulation | null>(null);
  const [busy, setBusy] = useState(false), [failed, setFailed] = useState<ApiError | null>(null);
  const [question, setQuestion] = useState("recent_changes");
  const [reason, setReason] = useState("");

  if (!run) return <div className="page"><Panel title="No run to review"><p className="soft">Run HOLMES before opening remediation.</p></Panel></div>;
  if (loaded.loading && !loaded.data) return <div className="page"><p className="soft" role="status">Loading remediation…</p></div>;
  if (loaded.error) return <div className="page"><ErrorBox error={loaded.error} retry={loaded.reload} /></div>;
  const view = loaded.data;
  if (!view) return <div className="page"><Panel title="No proposal"><p className="soft">This run did not produce a package to review.</p></Panel></div>;
  const evidenceLinks = Array.isArray(view.verification.evidence_links)
    ? view.verification.evidence_links as Record<string, unknown>[] : [];

  async function decide(action: "approve" | "reject" | "send_back") {
    setBusy(true); setFailed(null);
    try {
      await request<RunSummary>(`${base}/review`, { body: {
        action, reviewer: "Local reviewer", reason, seen: view!.seal.package_sha256,
        revision: view!.revision, question: action === "send_back" ? question : "other",
      } });
      await reload(); await loaded.reload();
    } catch (error) {
      setFailed(error instanceof ApiError ? error : new ApiError(0, "unknown", "Something went wrong."));
      await loaded.reload();
    } finally { setBusy(false); }
  }

  async function simulate() {
    setBusy(true); setFailed(null);
    try {
      const result = await request<Simulation>(`${base}/simulate`, { body: {
        proposal_id: view!.proposal_id, revision: view!.revision,
        check_categories: ["package_integrity", "patch_applicability", "static_semantics", "synthetic_fixture"],
      } });
      setSimulation(result);
    } catch (error) {
      setFailed(error instanceof ApiError ? error : new ApiError(0, "unknown", "The simulation could not be run."));
    } finally { setBusy(false); }
  }

  return (
    <>
      <section className="lead">
        <p className="answer strong">{String(view.diagnosis_status ?? "Unknown diagnosis")}</p>
        <div className="row">
          <Status label={gateStatus(view)} />
          <Status label={{ text: `Revision ${view.revision ?? "unknown"}`, tone: "calm" }} />
          <Status label={{ text: "Not applied", tone: "calm" }} />
        </div>
      </section>
      <div className="split">
        <div className="stack loose">
          <Panel title="Proposed action">
            <Facts items={[["Action", view.action], ["Target", view.target?.file ? `${view.target.repository ?? ""}/${view.target.file}` : "None"], ["Setting", view.target?.setting], ["Approval", view.review.state]]} />
            <p>{view.diagnosis.root_cause ?? "Root cause unknown"}</p>
          </Panel>
          <Panel title="Actual proposed change">
            {view.changes.patch ? <><p className="soft small">Read-only diff. Red lines are removed; green lines are added.</p><Code label="Proposed change" text={view.changes.patch} diff /></> :
              <p className="soft">No patch is available. This state is not a fix recommendation.</p>}
            <Facts items={[["Patch applicability", view.changes.patch_applies], ["Proof", view.proof.result], ["Proof scope", view.proof.scope], ["Verification detail", view.changes.detail]]} />
            {evidenceLinks.length > 0 && <div><h3>Verified source references</h3><ul className="dots">
              {evidenceLinks.map((link, index) => <li key={index}>{String(link.location)} — {link.verified ? "verified" : "unverified"}{link.line ? `, line ${String(link.line)}` : ""}</li>)}
            </ul></div>}
          </Panel>
          <Panel title="What-if simulator">
            <p className="soft">Restricted static and synthetic checks only. No patch is executed or applied.</p>
            <Button disabled={busy} onClick={simulate}>Run bounded simulation</Button>
            {simulation && <div className="stack tight">
              <p className="soft">{simulation.scope}</p>
              <table className="compact"><thead><tr><th>Check</th><th>Status</th><th>Measured</th><th>Reference</th></tr></thead><tbody>
                {simulation.checks.map(check => <tr key={check.check_id}><td>{check.kind}</td><td>{check.status}</td><td>{check.measured_value ?? "—"} {check.unit ?? ""}</td><td>{check.reference_value ?? "—"}</td></tr>)}
              </tbody></table>
              {simulation.limitations.map(limit => <p key={limit} className="soft">{limit}</p>)}
            </div>}
          </Panel>
          <Panel title="Prevention and proposed tests">
            {view.prevention.map((row, index) => <div key={index}><strong>{String(row.monitor_or_test)}</strong><p className="soft">{String(row.validation)}. {String(row.limitations)}</p></div>)}
            {view.regression_tests.length ? view.regression_tests.map((row, index) => <p key={index}><strong>Unexecuted regression assertion:</strong> {String(row.assertion)}</p>) : <p className="soft">No evidence-supported regression assertion is available.</p>}
          </Panel>
        </div>
        <div className="stack loose">
          <Panel title="Human decision">
            {failed && <ErrorBox error={failed} />}
            {view.allowed_actions.length === 0 ? <p className="soft">No decision is permitted for the current revision and state.</p> :
              <div className="stack">
                <label className="field">Reviewer reason<textarea value={reason} maxLength={2000} onChange={event => setReason(event.target.value)} /></label>
                <div className="row">
                  {view.allowed_actions.includes("approve") && <Button look="approve" disabled={busy} onClick={() => decide("approve")}>Approve proposal</Button>}
                  {view.allowed_actions.includes("reject") && <Button disabled={busy} onClick={() => decide("reject")}>Reject</Button>}
                </div>
                {view.allowed_actions.includes("send_back") && <div className="row end">
                  <label className="field">Send back for<select value={question} onChange={event => setQuestion(event.target.value)}>
                    <option value="recent_changes">Recent changes</option><option value="config">Configuration</option><option value="data">Data</option><option value="dependency">Dependency</option><option value="other">Other</option>
                  </select></label>
                  <Button disabled={busy} onClick={() => decide("send_back")}>Check again</Button>
                </div>}
              </div>}
            {view.review.decisions.length > 0 && <ul className="plain">{view.review.decisions.map((row, index) => <li key={index}>{String(row.decision)} — {String(row.reviewer)}</li>)}</ul>}
          </Panel>
          <Panel title="Prerequisites and uncertainties">
            {view.prerequisites.length ? <ul className="dots">{view.prerequisites.map(row => <li key={row}>{row}</li>)}</ul> : <p className="soft">No prerequisites are documented.</p>}
            {view.uncertainties.length ? <ul className="dots">{view.uncertainties.map(row => <li key={row}>{row}</li>)}</ul> : null}
          </Panel>
          <Panel title="Supported alternatives">
            {view.alternatives.map((row, index) => <div key={index}><strong>{String(row.action_category ?? row.action)}</strong><p className="soft">{String(row.rationale ?? row.why_not)}</p></div>)}
          </Panel>
          <Panel title="Recovery and rollback">
            {view.rollback.length ? <ul className="dots">{view.rollback.map(row => <li key={row}>{row}</li>)}</ul> : <p className="soft">No rollback checklist is available.</p>}
          </Panel>
        </div>
      </div>
      <footer className="row spread"><LinkButton to={`/incidents/${item.case_id}/investigation`}>Related investigation</LinkButton><LinkButton to={`/incidents/${item.case_id}/trust`}>Trust Center</LinkButton></footer>
    </>
  );
}

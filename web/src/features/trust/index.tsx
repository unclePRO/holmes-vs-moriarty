import { paths, useApi } from "@shared/api/client";
import { useCase } from "@shared/case";
import { ErrorBox, Facts, Panel, Status } from "@shared/ui";

interface TrustView {
  integrity: { bundle_digest_before: string | null; bundle_digest_after: string | null; unchanged: boolean | null; package_seal: Record<string, unknown> | null; seal_status: Record<string, unknown> };
  evidence: { citation_count: number; verified_citations: number; masking: string; quarantined_fields: number; sources: Record<string, unknown>[] };
  execution_policy: { permitted: string[]; denied_or_unavailable: string[]; tool_budget: Record<string, unknown>; tool_calls_observed: number };
  provider: { requested_mode: string; actual_mode: string; hosted_requests: number; model_participation: string; fallback: boolean; fallback_reason: string | null; authorized_data_class: string; provider: string };
  human_oversight: { state: string | null; revision: number | null; identity_mode: string | null; decisions: Record<string, unknown>[]; applied: boolean };
  verification_scope: Record<string, unknown>;
  diagnosis_status: string | null;
  proposal_status: string;
}

export default function Trust() {
  const { run } = useCase();
  const base = run ? paths.run(run.case_id, run.run_id) : null;
  const loaded = useApi<TrustView>(base ? `${base}/trust` : null);
  if (loaded.error) return <div className="page"><ErrorBox error={loaded.error} retry={loaded.reload} /></div>;
  if (!loaded.data) return <div className="page"><p className="soft" role="status">Loading trust checks…</p></div>;
  const view = loaded.data;
  const seal = view.integrity.seal_status;
  return (
    <div className="stack loose">
      <section className="lead"><p className="answer strong">The system remains local and recommendation-only.</p><p className="soft">A seal confirms content linkage, not diagnosis accuracy. The proposal has not been applied.</p></section>
      <div className="split">
        <div className="stack loose">
          <Panel title="Integrity">
            <Facts items={[
              ["Bundle unchanged", view.integrity.unchanged === null ? "Not checked" : view.integrity.unchanged ? "Yes" : "No"],
              ["Bundle before", view.integrity.bundle_digest_before ? view.integrity.bundle_digest_before.slice(0, 16) : "Not checked"],
              ["Bundle after", view.integrity.bundle_digest_after ? view.integrity.bundle_digest_after.slice(0, 16) : "Not checked"],
              ["Package seal", String(seal.package ? "Verified" : "Failed or unavailable")],
              ["Bundle seal", String(seal.bundle === true ? "Verified" : seal.bundle === false ? "Failed" : "Not checked")],
            ]} />
          </Panel>
          <Panel title="Evidence provenance">
            <Facts items={[["Citations", view.evidence.citation_count], ["Verified citations", view.evidence.verified_citations], ["Masking", view.evidence.masking], ["Quarantined fields", view.evidence.quarantined_fields]]} />
          </Panel>
          <Panel title="Verification scope">
            <Facts items={Object.entries(view.verification_scope).map(([name, value]) => [name.replaceAll("_", " "), typeof value === "object" ? JSON.stringify(value) : String(value)])} />
          </Panel>
        </div>
        <div className="stack loose">
          <Panel title="Execution policy">
            <Facts items={[["Read-only tools observed", view.execution_policy.permitted.join(", ") || "None"], ["Denied operations", view.execution_policy.denied_or_unavailable.join(", ")], ["Tool calls", view.execution_policy.tool_calls_observed]]} />
          </Panel>
          <Panel title="Provider provenance">
            <Facts items={[["Requested mode", view.provider.requested_mode], ["Actual mode", view.provider.actual_mode], ["Provider", view.provider.provider], ["Hosted requests", view.provider.hosted_requests], ["Authorized data", view.provider.authorized_data_class], ["Fallback", view.provider.fallback ? "Yes" : "No"], ["Fallback reason", view.provider.fallback_reason]]} />
          </Panel>
          <Panel title="Human oversight">
            <Facts items={[["State", view.human_oversight.state], ["Revision", view.human_oversight.revision], ["Identity", view.human_oversight.identity_mode], ["Applied", "No"]]} />
            <Status label={{ text: "Approved proposal means not applied", tone: "calm" }} />
            {view.human_oversight.decisions.length > 0 && <ul className="plain">{view.human_oversight.decisions.map((row, index) => <li key={index}>{String(row.decision)} — {String(row.reviewer)}</li>)}</ul>}
          </Panel>
        </div>
      </div>
    </div>
  );
}

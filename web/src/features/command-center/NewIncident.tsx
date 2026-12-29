import { useState } from "react";
import { useNavigate } from "react-router";
import { ApiError, createCase, startRun, useBundles, useReadiness } from "@shared/api/client";
import { Button, Empty, ErrorBox, Loading, Notice, Page, Panel, Status } from "@shared/ui";
import { caseTitle, EVIDENCE, when } from "@shared/words";

export function NewIncident() {
  const bundles = useBundles(), go = useNavigate();
  const [picked, setPicked] = useState<string | null>(null), [busy, setBusy] = useState(false), [failed, setFailed] = useState<ApiError | null>(null);
  const ready = useReadiness(picked);
  async function start() {
    setBusy(true);
    setFailed(null);
    try {
      const made = await createCase({ bundle_id: picked! });
      try { await startRun(made.case_id); } finally { go(`/incidents/${made.case_id}`); }
    } catch (error) {
      setFailed(error instanceof ApiError ? error : new ApiError(0, "unknown", "Something went wrong."));
      setBusy(false);
    }
  }
  return (
    <Page title="Which incident should HOLMES look at?" about="Pick an alert. You see what evidence came with it before HOLMES starts.">
      {bundles.error && <ErrorBox error={bundles.error} retry={bundles.reload} />}
      {!bundles.data ? !bundles.error && <Loading /> : !bundles.data.length ? <Empty title="There are no incidents to pick from"><p className="soft">Restart the app to prepare the practice incidents.</p></Empty> : (
        <div className="split even">
          <fieldset className="choices">
            <legend className="hidden">Incidents</legend>
            {bundles.data.map(item => (
              <label key={item.bundle_id}>
                <input type="radio" name="bundle" checked={picked === item.bundle_id} onChange={() => { setPicked(item.bundle_id); setFailed(null); }} />
                <span><strong>{caseTitle(item)}</strong><span className="soft small">{item.source_kind === "synthetic" ? "Made-up practice data" : "Your own data"}. {item.alerts.length === 1 ? "1 alert" : `${item.alerts.length} alerts`}, {when(item.alerts[0]?.time ?? null)}</span></span>
              </label>
            ))}
          </fieldset>
          <div className="follow">
            {!picked ? <Panel title="Evidence check"><p className="soft">Pick an incident to see its evidence.</p></Panel> : (
              <Panel title="Evidence check">
                {ready.error && <ErrorBox error={ready.error} retry={ready.reload} />}
                {!ready.data ? !ready.error && <Loading what="Checking the evidence" /> : (
                  <>
                    <Notice tone={ready.data.can_run ? undefined : "bad"}>{ready.data.note}</Notice>
                    {failed && <ErrorBox error={failed} />}
                    <Button look="main" disabled={!ready.data.can_run || busy} onClick={start}>{busy ? "Starting…" : "Start the investigation"}</Button>
                    <ul className="evidence plain">{ready.data.categories.map(row => <li key={row.id}><div><strong>{row.label}</strong><div className="soft small">{row.detail}</div></div><Status label={EVIDENCE[row.state]} /></li>)}</ul>
                  </>
                )}
              </Panel>
            )}
          </div>
        </div>
      )}
    </Page>
  );
}

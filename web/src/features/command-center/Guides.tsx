import { ErrorBox, Loading, Page } from "@shared/ui";
import { problem } from "@shared/words";
import { plainName, source, useGuides, type Guide } from "../details/studio";
import { ABOUT, IncidentTabs } from "./IncidentTabs";

function OneGuide({ guide, fix }: { guide: Guide; fix?: Guide }) {
  const steps = fix?.raw_fields.ladder;
  return (
    <li className="panel"><details><summary><span><strong>{guide.name === "generic" ? "When nothing else fits" : problem(guide.name)}</strong><span className="soft">{guide.description}</span></span></summary>
      <div className="guide">
        {guide.first_evidence_to_gather.length > 0 && <div><h3>What HOLMES reads first</h3><ol className="dots">{guide.first_evidence_to_gather.map(name => <li key={name}>{source(name)}</li>)}</ol></div>}
        {guide.typical_hypotheses.length > 0 && <div><h3>What it suspects</h3><ul className="dots">{guide.typical_hypotheses.map(one => <li key={one.name}><strong>{plainName(one.name)}</strong>{one.rules_out_if && <span className="soft"> Ruled out if {one.rules_out_if}.</span>}</li>)}</ul></div>}
        {guide.error_signature_count > 0 && <p className="soft">It knows {guide.error_signature_count} kinds of error message for this{guide.clue_count > 0 && ` and ${guide.clue_count === 1 ? "1 other sign" : `${guide.clue_count} other signs`}`}.</p>}
        {fix && <div><h3>What it may suggest</h3><p>{fix.description}</p>{steps && <ul className="dots">{steps.contain && <li>First: {steps.contain}</li>}{steps.correct && <li>Then: {steps.correct}</li>}{steps.prevent && <li>So it does not come back: {steps.prevent}</li>}</ul>}</div>}
      </div></details></li>
  );
}

/** What HOLMES checks and what it may suggest, for every kind of problem. */
export function Guides() {
  const { data, error, reload } = useGuides(), items = data?.items ?? [], fixes = new Map(items.filter(item => item.kind === "remediation").map(item => [item.name, item]));
  return (
    <Page title="Incidents" about={ABOUT}>
      <IncidentTabs />
      <p className="soft">HOLMES has one guide for every kind of problem. The guides say what to check and what a safe fix looks like. A person still decides.</p>
      {!data ? error ? <ErrorBox error={error} retry={reload} /> : <Loading /> : <ul className="guides plain">{items.filter(item => item.kind === "diagnostic").sort((a, b) => Number(a.name === "generic") - Number(b.name === "generic")).map(item => <OneGuide key={item.playbook_id} guide={item} fix={fixes.get(item.name)} />)}</ul>}
    </Page>
  );
}

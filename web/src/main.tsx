import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes, useSearchParams } from "react-router";
import "@fontsource-variable/cabin";
import "@shared/ui/tokens.css";
import "@shared/ui/base.css";
import "./app/shell.css";
import { FeaturePage } from "./app/features";
import { Shell } from "./app/Shell";
import { applySavedTheme } from "./app/theme";
import { Lab } from "./features/attack/Lab";
import { AttackCase } from "./features/attack/AttackCase";
import { CaseLayout } from "./features/command-center/CaseLayout";
import { CaseOverview } from "./features/command-center/CaseOverview";
import { CommandCenter } from "./features/command-center/CommandCenter";
import { Evidence } from "./features/details/Evidence";
import { Fix } from "./features/details/Fix";
import { Safety } from "./features/details/Safety";
import { Landing } from "./features/landing/Landing";
import { Guides } from "./features/command-center/Guides";
import { Inbox } from "./features/command-center/Inbox";
import { NewIncident } from "./features/command-center/NewIncident";
import { Empty, LinkButton } from "@shared/ui";

// The first line says what the page is for. The rest says what it will do.
const RELIABILITY = ["How often HOLMES is right.", "See how many test problems HOLMES got right, wrong or was not sure about", "See which kinds of problems are hardest for it"];

/** Memory is part of Incidents now. Old links still work. */
function OldMemory() {
  const [params] = useSearchParams();
  return <Navigate to={params.get("show") === "guides" ? "/incidents/guides" : `/incidents?${params}`} replace />;
}
const Lost = () => <div className="page"><Empty title="There is no page here" action={<LinkButton to="/center">Go to the dashboard</LinkButton>} /></div>;

applySavedTheme();
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route index element={<Landing />} />
        <Route element={<Shell />}>
          <Route path="center" element={<CommandCenter />} />
          <Route path="attack" element={<Navigate to="/lab" replace />} />
          <Route path="attack/:caseId" element={<AttackCase />} />
          <Route path="incidents" element={<Inbox />} />
          <Route path="incidents/guides" element={<Guides />} />
          <Route path="incidents/new" element={<NewIncident />} />
          <Route path="incidents/:caseId" element={<CaseLayout />}>
            <Route index element={<CaseOverview />} />
            <Route path="investigation" element={<FeaturePage name="investigation" title="How HOLMES knows"><Evidence /></FeaturePage>} />
            <Route path="remediation" element={<FeaturePage name="remediation" title="The fix"><Fix /></FeaturePage>} />
            <Route path="trust" element={<FeaturePage name="trust" title="Safety checks"><Safety /></FeaturePage>} />
            <Route path="*" element={<Lost />} />
          </Route>
          <Route path="lab" element={<FeaturePage name="moriarty" title="MORIARTY Lab"><Lab /></FeaturePage>} />
          <Route path="reliability" element={<FeaturePage name="reliability" title="Reliability" soon={RELIABILITY} />} />
          <Route path="memory" element={<OldMemory />} />
          <Route path="*" element={<Lost />} />
        </Route>
      </Routes>
    </BrowserRouter>
  </StrictMode>,
);

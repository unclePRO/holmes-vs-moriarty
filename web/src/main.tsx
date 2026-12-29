import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router";
import "@fontsource-variable/cabin";
import "@shared/ui/tokens.css";
import "@shared/ui/base.css";
import "./app/shell.css";
import { FeaturePage } from "./app/features";
import { Shell } from "./app/Shell";
import { CaseLayout } from "./features/command-center/CaseLayout";
import { CaseOverview } from "./features/command-center/CaseOverview";
import { CommandCenter } from "./features/command-center/CommandCenter";
import { Inbox } from "./features/command-center/Inbox";
import { NewIncident } from "./features/command-center/NewIncident";
import { Empty, LinkButton } from "@shared/ui";

const Lost = () => <div className="page"><Empty title="There is no page here" action={<LinkButton to="/">Go to the Command Center</LinkButton>} /></div>;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route element={<Shell />}>
          <Route index element={<CommandCenter />} />
          <Route path="incidents" element={<Inbox />} />
          <Route path="incidents/new" element={<NewIncident />} />
          <Route path="incidents/:caseId" element={<CaseLayout />}>
            <Route index element={<CaseOverview />} />
            <Route path="investigation" element={<FeaturePage name="investigation" title="Investigation" />} />
            <Route path="remediation" element={<FeaturePage name="remediation" title="Remediation" />} />
            <Route path="trust" element={<FeaturePage name="trust" title="Trust" />} />
            <Route path="*" element={<Lost />} />
          </Route>
          <Route path="lab" element={<FeaturePage name="moriarty" title="MORIARTY Lab" />} />
          <Route path="reliability" element={<FeaturePage name="reliability" title="Reliability" />} />
          <Route path="memory" element={<FeaturePage name="memory" title="Incident Memory" />} />
          <Route path="*" element={<Lost />} />
        </Route>
      </Routes>
    </BrowserRouter>
  </StrictMode>,
);

import { Route, Routes } from "react-router-dom";

import { Layout } from "./components/Layout";
import { SessionGate } from "./components/Session";
import { ImportPage } from "./pages/ImportPage";
import { InsightsPage } from "./pages/InsightsPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { ReconciliationPage } from "./pages/ReconciliationPage";
import { RunImportPage } from "./pages/RunImportPage";
import { RunReconciliationPage } from "./pages/RunReconciliationPage";
import { SettingsPage } from "./pages/SettingsPage";

export function App() {
  return (
    <SessionGate>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<ImportPage />} />
          <Route path="runs/:runId/import" element={<RunImportPage />} />
          <Route path="runs/:runId/reconciliation" element={<RunReconciliationPage />} />
          <Route path="reconciliation" element={<ReconciliationPage />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="insights" element={<InsightsPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Routes>
    </SessionGate>
  );
}

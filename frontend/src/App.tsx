import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "@/components/AppShell";
import { AccountProvider } from "@/context/AccountProvider";
import { LandingPage } from "@/pages/LandingPage";
import { DemoPage } from "@/pages/DemoPage";
import { AccountPage } from "@/pages/AccountPage";
import { DashboardPage } from "@/pages/DashboardPage";
import "./portal.css";
import { AdminVoiceResearchPage } from "@/pages/AdminVoiceResearchPage";
import { BusinessFactsPage } from "@/pages/BusinessFactsPage";
import { DocumentChecklistPage } from "@/pages/DocumentChecklistPage";
import { DocumentIntakePage } from "@/pages/DocumentIntakePage";
import { EscalationPage } from "@/pages/EscalationPage";
import { EvaluationDashboardPage } from "@/pages/EvaluationDashboardPage";
import { LanguagePage } from "@/pages/LanguagePage";
import { PathwayDeltaPage } from "@/pages/PathwayDeltaPage";
import { ReadinessReportPage } from "@/pages/ReadinessReportPage";
import { RegulatoryPathwayPage } from "@/pages/RegulatoryPathwayPage";
import { ReviewerWorkspacePage } from "@/pages/ReviewerWorkspacePage";
import { SourceAdminPage } from "@/pages/SourceAdminPage";
import { VoiceResearchPortalPage } from "@/pages/VoiceResearchPortalPage";
import { VoiceWorkspacePage } from "@/pages/VoiceWorkspacePage";

export function App() {
  return (
    <AccountProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<LandingPage />} />
          <Route path="/demo" element={<DemoPage />} />
          {["/login", "/signup", "/forgot-password", "/auth/recovery", "/auth/callback"].map((path) => (
            <Route key={path} path={path} element={<AccountPage />} />
          ))}
          <Route
            path="/*"
            element={
              <AppShell>
                <Routes>
                  <Route path="/dashboard" element={<DashboardPage />} />
                  <Route path="/language" element={<LanguagePage />} />
                  <Route path="/workspace" element={<VoiceWorkspacePage />} />
                  <Route path="/facts" element={<BusinessFactsPage />} />
                  <Route path="/pathway" element={<RegulatoryPathwayPage />} />
                  <Route path="/checklist" element={<DocumentChecklistPage />} />
                  <Route path="/documents" element={<DocumentIntakePage />} />
                  <Route path="/delta" element={<PathwayDeltaPage />} />
                  <Route path="/readiness" element={<ReadinessReportPage />} />
                  <Route path="/escalation" element={<EscalationPage />} />
                  <Route path="/reviewer" element={<ReviewerWorkspacePage />} />
                  <Route path="/sources" element={<SourceAdminPage />} />
                  <Route path="/evaluation" element={<EvaluationDashboardPage />} />
                  <Route path="/research/voice" element={<VoiceResearchPortalPage />} />
                  <Route path="/research/voice/session" element={<VoiceResearchPortalPage />} />
                  <Route path="/research/voice/complete" element={<VoiceResearchPortalPage />} />
                  <Route path="/admin/voice-research" element={<AdminVoiceResearchPage />} />
                  <Route path="*" element={<Navigate to="/workspace" replace />} />
                </Routes>
              </AppShell>
            }
          />
        </Routes>
      </BrowserRouter>
    </AccountProvider>
  );
}

export default App;

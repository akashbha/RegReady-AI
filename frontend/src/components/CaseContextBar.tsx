import { Link } from "react-router-dom";
import { testerMode } from "@/lib/accounts";
import { useState } from "react";
import { KeyRound, Loader2, LogOut, Plus, RefreshCw } from "lucide-react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { useAppState } from "@/context/AppStateContext";

export function CaseContextBar() {
  const {
    authToken,
    staffRole,
    refreshSources,
    setAuthToken,
    servicesHealth,
    activeCase,
    cases,
    scenarios,
    caseLoading,
    caseError,
    clearCaseError,
    createCase,
    instantiateScenario,
    selectCase,
    refreshCaseWorkspace,
  } = useAppState();

  const [tokenInput, setTokenInput] = useState("");
  const [newBusinessName, setNewBusinessName] = useState("");
  const [selectedScenarioId, setSelectedScenarioId] = useState("SCN-01-NORMAL-PATHWAY");

  const authService = servicesHealth?.services.find((s) => s.service_name === "supabase_auth_jwt");
  const authUnconfigured = authService?.status === "unconfigured";

  const latestPack =
    activeCase && activeCase.packs.length > 0
      ? activeCase.packs[activeCase.packs.length - 1]
      : null;
  const invalidatedCount = activeCase
    ? activeCase.packs.filter((p) => p.status === "invalidated").length
    : 0;

  if (!testerMode && !authToken) return null;
  if (!testerMode) return (
    <div className="rg-casebar">
      {staffRole ? <Link to="/reviewer">Reviewer workspace →</Link> :
        <Link to="/dashboard">{activeCase?.business_name || "Choose or create an assessment"} →</Link>}
      {caseLoading && <span role="status">Saving or loading…</span>}
      <button onClick={()=>setAuthToken("")}>Sign out</button>
      {caseError && <div className="rr-error w-full" role="alert">
        {caseError.status === 409 ? "Your assessment changed. Reload to continue." : "Request failed. Please retry."}
        <button onClick={()=>void (staffRole ? refreshSources() : refreshCaseWorkspace())}>Reload</button>
        <button onClick={clearCaseError}>Dismiss</button>
      </div>}
    </div>
  );

  return (
    <Card className="bg-paper">
      <CardContent className="space-y-4 py-4">
        {/* Error / Conflict / Service-unavailable feedback */}
        {caseError && (
          <Alert variant={caseError.status === 409 ? "warning" : "danger"}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="font-semibold">
                  {caseError.status === 409
                    ? "Revision conflict detected (HTTP 409)"
                    : caseError.status === 503
                      ? "Service unavailable (HTTP 503 fail-closed)"
                      : `Request failed (${caseError.code})`}
                </p>
                <p className="mt-0.5 text-xs">{caseError.message}</p>
              </div>
              <div className="flex gap-2">
                {caseError.status === 409 && (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => void refreshCaseWorkspace()}
                  >
                    Reload latest revision
                  </Button>
                )}
                <Button type="button" size="sm" variant="ghost" onClick={clearCaseError}>
                  Dismiss
                </Button>
              </div>
            </div>
          </Alert>
        )}

        {!authToken ? (
          <details id="session-access" className="rr-access">
            <summary><KeyRound size={17}/>Prototype access</summary>
            <p className="my-3 text-sm text-ink-muted">
              {authUnconfigured
                ? "Sign-in is unavailable. Ask the project team to configure test access."
                : "For project testers only. Enter a session token issued for this prototype. Use fictional business details."}
            </p>
            <form className="flex flex-col gap-2 sm:flex-row" onSubmit={(event) => {
              event.preventDefault();
              if (!tokenInput.trim()) return;
              setAuthToken(tokenInput.trim());
              setTokenInput("");
            }}>
              <input type="password" id="session-token" autoComplete="off"
                aria-label="Bearer JWT token" value={tokenInput}
                onChange={(event) => setTokenInput(event.target.value)}
                placeholder="Test session token"
                className="min-h-[44px] min-w-0 flex-1 rounded-md border border-hairline bg-white px-3 text-sm text-ink" />
              <Button type="submit" disabled={!tokenInput.trim()}>Authenticate session</Button>
            </form>
          </details>
        ) : (
          <div className="space-y-3">
            {/* Active session & case metadata */}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                {activeCase ? (
                  <>
                    <Badge variant="forest" className="font-mono">
                      {activeCase.case_code}
                    </Badge>
                    <span className="text-sm font-semibold text-ink">
                      {activeCase.business_name}
                    </span>
                    <Badge variant="neutral" className="font-mono">
                      rev {activeCase.case_revision}
                    </Badge>
                    {activeCase.evaluated_pathway && (
                      <Badge variant="satisfied" className="font-mono">
                        {activeCase.evaluated_pathway}
                      </Badge>
                    )}
                    {latestPack && (
                      <Badge
                        variant={
                          latestPack.readiness_outcome === "ready_for_mock_preparation"
                            ? "satisfied"
                            : latestPack.readiness_outcome === "prescribed_requirement_unmet" ||
                                latestPack.readiness_outcome === "conflicting_evidence"
                              ? "danger"
                              : "warning"
                        }
                      >
                        {latestPack.readiness_outcome}
                      </Badge>
                    )}
                    {invalidatedCount > 0 && (
                      <Badge variant="warning">
                        {invalidatedCount} prior pack(s) invalidated
                      </Badge>
                    )}
                  </>
                ) : (
                  <p className="text-sm font-medium text-ink-muted">
                    No active case selected. Create a synthetic MSME case or load a reproducible
                    scenario.
                  </p>
                )}
              </div>

              <div className="flex items-center gap-2">
                {caseLoading && (
                  <span className="inline-flex items-center gap-1.5 text-xs text-ink-muted">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    Syncing
                  </span>
                )}
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => void refreshCaseWorkspace()}
                  aria-label="Reload active case"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  <span>Reload</span>
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={() => setAuthToken("")}
                >
                  <LogOut className="h-3.5 w-3.5" />
                  <span>Sign out</span>
                </Button>
              </div>
            </div>

            {/* Case creation / selection / scenario loader */}
            <div className="grid gap-3 border-t border-hairline pt-3 lg:grid-cols-3">
              <div className="flex flex-col gap-2 sm:flex-row">
                <input
                  type="text"
                  aria-label="New fictional MSME name"
                  value={newBusinessName}
                  onChange={(e) => setNewBusinessName(e.target.value)}
                  placeholder="New fictional unit name"
                  className="min-h-[40px] w-full min-w-0 flex-1 rounded-md border border-hairline bg-ivory px-3 text-xs text-ink placeholder:text-ink-muted"
                />
                <Button
                  type="button"
                  size="sm"
                  className="shrink-0"
                  disabled={caseLoading || newBusinessName.trim().length < 2}
                  onClick={() => {
                    void createCase(newBusinessName.trim());
                    setNewBusinessName("");
                  }}
                >
                  <Plus className="h-3.5 w-3.5" />
                  <span>New case</span>
                </Button>
              </div>

              <div className="flex">
                <select
                  aria-label="Select existing case"
                  value={activeCase?.case_id || ""}
                  onChange={(e) => {
                    if (e.target.value) void selectCase(e.target.value);
                  }}
                  className="min-h-[40px] w-full min-w-0 flex-1 rounded-md border border-hairline bg-ivory px-2.5 text-xs text-ink"
                >
                  <option value="">Select active case ({cases.length})</option>
                  {cases.map((c) => (
                    <option key={c.case_id} value={c.case_id}>
                      {c.case_code} — {c.business_name} (rev {c.case_revision})
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex flex-col gap-2 sm:flex-row">
                <select
                  aria-label="Synthetic scenario fixture"
                  value={selectedScenarioId}
                  onChange={(e) => setSelectedScenarioId(e.target.value)}
                  className="min-h-[40px] w-full min-w-0 flex-1 rounded-md border border-hairline bg-ivory px-2.5 text-xs text-ink"
                >
                  {(scenarios.length > 0
                    ? scenarios
                    : [
                        {
                          scenario_id: "SCN-01-NORMAL-PATHWAY",
                          title: "Normal pathway determination",
                        },
                      ]
                  ).map((sc) => (
                    <option key={sc.scenario_id} value={sc.scenario_id}>
                      {sc.scenario_id}: {sc.title}
                    </option>
                  ))}
                </select>
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  className="shrink-0"
                  disabled={caseLoading}
                  onClick={() => void instantiateScenario(selectedScenarioId, true)}
                >
                  Load fixture
                </Button>
              </div>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

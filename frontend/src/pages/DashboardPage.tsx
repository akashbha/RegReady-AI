import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight, Plus, Store } from "lucide-react";
import { useAccount } from "@/context/AccountProvider";
import { useAppState } from "@/context/AppStateContext";

export function DashboardPage() {
  const session = useAccount();
  const {
    cases,
    caseLoading,
    caseError,
    activeCase,
    selectCase,
    createCase,
    setAuthToken,
    refreshCaseWorkspace,
  } = useAppState();
  const [name, setName] = useState("");
  const navigate = useNavigate();
  const required = activeCase?.latest_evaluation?.ledger_items.filter(
    (item) => item.mandatory && item.applicability === "applicable",
  );
  return (
    <div className="rg-dash">
      <div className="rg-row justify-between">
        <div>
          <h1>My assessments</h1>
          <p>{session?.user.email || "Prototype session"}</p>
        </div>
        <button className="rg-back" onClick={() => setAuthToken("")}>
          Sign out
        </button>
      </div>
      {caseError && (
        <div role="alert" className="rr-error">
          Request failed. Check your connection and account access.
          <button onClick={() => void refreshCaseWorkspace()}>Retry</button>
        </div>
      )}
      <section className="rg-new">
        <h2>Start a new assessment</h2>
        <p>Use a fictional business. Reopen saved assessments from this dashboard.</p>
        <form
          className="rg-row"
          onSubmit={async (e) => {
            e.preventDefault();
            if (name.trim().length >= 2 && (await createCase(name.trim()))) navigate("/workspace");
          }}
        >
          <input
            aria-label="Business name"
            placeholder="e.g. Kaveri Bakery"
            required
            maxLength={120}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <button className="rg-cta" disabled={caseLoading || name.trim().length < 2}>
            <Plus size={18} />
            Create assessment
          </button>
        </form>
      </section>
      {activeCase && (
        <section className="rg-progress">
          <span className="rg-kicker">Active assessment</span>
          <h2>{activeCase.business_name}</h2>
          <div className="rg-cards">
            <Link to="/facts">
              <strong>{Object.keys(activeCase.facts).length}</strong>Business details
            </Link>
            <Link to="/checklist">
              <strong>
                {required
                  ? required.filter((x) => x.fulfilment_status === "satisfied").length +
                    " / " +
                    required.length
                  : "Pending"}
              </strong>
              Requirements met
            </Link>
            <Link to="/documents">
              <strong>{activeCase.documents?.length ?? 0}</strong>Documents
            </Link>
          </div>
          <Link className="rg-row" to="/workspace">
            Continue with the assistant <ArrowRight size={16} />
          </Link>
        </section>
      )}
      <section className="rg-progress">
        <h2>Saved assessments</h2>
        {caseLoading ? (
          <p role="status">Loading…</p>
        ) : !cases.length && !caseError ? (
          <p>
            No assessments yet. Start above or <Link to="/demo">try the bakery demo</Link>.
          </p>
        ) : (
          cases.map((c) => (
            <button
              key={c.case_id}
              className="rg-case"
              disabled={caseLoading}
              onClick={async () => {
                if (await selectCase(c.case_id)) navigate("/workspace");
              }}
            >
              <Store size={20} />
              <span>
                {c.business_name}
                <small>
                  {c.case_code} · {c.readiness_outcome?.replaceAll("_", " ") || "Assessment in progress"}
                </small>
              </span>
              <ArrowRight size={18} />
            </button>
          ))
        )}
      </section>
    </div>
  );
}

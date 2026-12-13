import { useState } from "react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppState } from "@/context/AppStateContext";

const SYNTHETIC_EVIDENCE_TYPES = [
  "synthetic_identity_declaration",
  "synthetic_turnover_ledger",
  "synthetic_audit_attestation",
  "synthetic_lease_noc",
  "synthetic_safety_plan",
];

export function DocumentIntakePage() {
  const { activeCase, registerEvidence, caseLoading } = useAppState();
  const [evidenceType, setEvidenceType] = useState("synthetic_turnover_ledger");
  const [title, setTitle] = useState("Synthetic Audited Turnover Summary PDF");
  const [status, setStatus] = useState<"verified" | "conflicting">("verified");

  const handleRegister = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeCase || !title.trim()) return;
    await registerEvidence({
      evidence_type: evidenceType,
      title: title.trim(),
      status,
    });
  };

  return (
    <div className="space-y-6">
      <Alert variant="warning">
        Do not upload real personal PAN, Aadhaar, bank statements, or unredacted customer PII.
        Binary file ingestion and private Supabase storage connect in Phase 4; Phase 2 supports
        registering synthetic/test evidence references to evaluate deterministic ledger transitions.
      </Alert>

      <Card>
        <CardHeader>
          <CardTitle>Enforced upload security boundaries</CardTitle>
          <CardDescription>
            Database constraints and FastAPI security validators enforce these file limits.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3 text-sm sm:grid-cols-3">
          <div className="rounded-md border border-hairline bg-ivory p-3.5">
            <p className="font-semibold text-ink">Allowed MIME types</p>
            <p className="mt-1 font-mono text-xs text-ink-muted">PDF, JPEG, PNG only</p>
          </div>
          <div className="rounded-md border border-hairline bg-ivory p-3.5">
            <p className="font-semibold text-ink">Maximum file size</p>
            <p className="mt-1 font-mono text-xs text-ink-muted">10 MB (10,485,760 bytes)</p>
          </div>
          <div className="rounded-md border border-hairline bg-ivory p-3.5">
            <p className="font-semibold text-ink">Storage visibility</p>
            <p className="mt-1 font-mono text-xs text-ink-muted">Private bucket + RLS</p>
          </div>
        </CardContent>
      </Card>

      {!activeCase ? (
        <Alert variant="neutral">
          Authenticate and select a synthetic MSME case above to attach synthetic evidence
          references.
        </Alert>
      ) : (
        <>
          <Card>
            <CardHeader>
              <CardTitle>Register synthetic evidence record</CardTitle>
              <CardDescription>
                Triggers PathDelta recomputation for requirements dependent on this document type.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={(e) => void handleRegister(e)} className="space-y-4">
                <div className="grid gap-3 sm:grid-cols-3">
                  <div>
                    <label htmlFor="ev-type" className="block text-xs font-semibold text-ink">
                      Evidence type
                    </label>
                    <select
                      id="ev-type"
                      value={evidenceType}
                      onChange={(e) => setEvidenceType(e.target.value)}
                      className="mt-1 min-h-[42px] w-full rounded-md border border-hairline bg-ivory px-3 text-xs text-ink"
                    >
                      {SYNTHETIC_EVIDENCE_TYPES.map((t) => (
                        <option key={t} value={t}>
                          {t}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label htmlFor="ev-title" className="block text-xs font-semibold text-ink">
                      Document title
                    </label>
                    <input
                      id="ev-title"
                      type="text"
                      value={title}
                      onChange={(e) => setTitle(e.target.value)}
                      className="mt-1 min-h-[42px] w-full rounded-md border border-hairline bg-ivory px-3 text-sm text-ink"
                    />
                  </div>

                  <div>
                    <label htmlFor="ev-status" className="block text-xs font-semibold text-ink">
                      Evidence status
                    </label>
                    <select
                      id="ev-status"
                      value={status}
                      onChange={(e) =>
                        setStatus(e.target.value === "conflicting" ? "conflicting" : "verified")
                      }
                      className="mt-1 min-h-[42px] w-full rounded-md border border-hairline bg-ivory px-3 text-sm text-ink"
                    >
                      <option value="verified">verified</option>
                      <option value="conflicting">conflicting</option>
                    </select>
                  </div>
                </div>

                <Button type="submit" disabled={caseLoading || title.trim().length < 2}>
                  Attach evidence reference
                </Button>
              </form>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Registered evidence ({activeCase.evidence_items.length})</CardTitle>
            </CardHeader>
            <CardContent>
              {activeCase.evidence_items.length === 0 ? (
                <p className="text-sm text-ink-muted">No supporting documents attached yet.</p>
              ) : (
                <ul className="divide-y divide-hairline">
                  {activeCase.evidence_items.map((ev) => (
                    <li
                      key={ev.evidence_id}
                      className="flex flex-wrap items-center justify-between gap-2 py-2.5 first:pt-0 last:pb-0"
                    >
                      <div>
                        <p className="text-sm font-semibold text-ink">{ev.title}</p>
                        <p className="font-mono text-xs text-ink-muted">
                          {ev.evidence_type} · id={ev.evidence_id}
                        </p>
                      </div>
                      <Badge variant={ev.status === "verified" ? "satisfied" : "danger"}>
                        {ev.status}
                      </Badge>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}

import { Link } from "react-router-dom";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppState } from "@/context/AppStateContext";

export function ReadinessReportPage() {
  const { manifest, activeCase } = useAppState();
  const watermark = manifest?.watermark_text || "SYNTHETIC PROTOTYPE - NOT FOR OFFICIAL SUBMISSION";

  const packs = activeCase ? [...activeCase.packs].reverse() : [];
  const currentPack = packs.find((p) => p.status === "current") || packs[0] || null;
  const docCount = activeCase?.documents?.length || 0;
  const conflictCount =
    activeCase?.document_extractions?.reduce((acc, ex) => acc + ex.discrepancies.length, 0) || 0;

  return (
    <div className="space-y-6">
      <Alert variant="danger">
        <p className="font-semibold">Non-submission watermark</p>
        <p className="mt-1 font-mono text-xs">{watermark}</p>
        <p className="mt-1 text-xs">
          RegReady AI never performs live government portal submissions and never issues official
          compliance certifications, guaranteed eligibility, or government approvals.
        </p>
      </Alert>

      {!activeCase ? (
        <Alert variant="neutral">
          Authenticate and select a synthetic MSME case above to inspect its structured readiness
          decision pack and invalidation history.
        </Alert>
      ) : currentPack ? (
        <>
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <CardTitle>
                    Structured Readiness Decision Pack (v{currentPack.version_no})
                  </CardTitle>
                  <CardDescription>
                    Case <span className="font-mono">{currentPack.case_id}</span> · revision{" "}
                    <span className="font-mono">{currentPack.case_revision}</span> · pack type{" "}
                    <span className="font-mono">{currentPack.pack_type}</span>
                  </CardDescription>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  <Badge variant={currentPack.status === "current" ? "satisfied" : "danger"}>
                    {currentPack.status}
                  </Badge>
                  <Badge
                    variant={
                      currentPack.readiness_outcome === "ready_for_mock_preparation"
                        ? "satisfied"
                        : currentPack.readiness_outcome === "prescribed_requirement_unmet" ||
                            currentPack.readiness_outcome === "conflicting_evidence"
                          ? "danger"
                          : "warning"
                    }
                  >
                    {currentPack.readiness_outcome}
                  </Badge>
                </div>
              </div>
            </CardHeader>
            <CardContent className="space-y-4 text-sm">
              <div className="rounded-md border border-hairline bg-ivory p-4">
                <p className="text-xs font-semibold text-ink-muted">Recommended next action</p>
                <p className="mt-1 font-medium text-ink">{currentPack.recommended_next_action}</p>
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <div className="rounded-md border border-hairline bg-ivory p-3.5">
                  <p className="text-xs font-semibold text-ink">Evaluated pathway</p>
                  <p className="mt-1 font-mono text-xs text-forest">
                    {currentPack.evaluated_pathway || "UNRESOLVED"}
                  </p>
                </div>
                <div className="rounded-md border border-hairline bg-ivory p-3.5">
                  <p className="text-xs font-semibold text-ink">Missing information</p>
                  <p className="mt-1 font-mono text-xs text-ink-muted">
                    {currentPack.missing_information.join(", ") || "None"}
                  </p>
                </div>
                <div className="rounded-md border border-hairline bg-ivory p-3.5">
                  <p className="text-xs font-semibold text-ink">Missing evidence</p>
                  <p className="mt-1 font-mono text-xs text-ink-muted">
                    {currentPack.missing_evidence.join(", ") || "None"}
                  </p>
                </div>
                <div className="rounded-md border border-hairline bg-ivory p-3.5">
                  <p className="text-xs font-semibold text-ink">Unmet / conflicting items</p>
                  <p className="mt-1 font-mono text-xs text-ink-muted">
                    {[...currentPack.unmet_requirements, ...currentPack.conflicting_items].join(
                      ", ",
                    ) || "None"}
                  </p>
                </div>
              </div>

              <div className="rounded-md border border-hairline bg-ivory p-3.5 text-xs">
                <p className="font-semibold text-ink">Documentary &amp; provenance status</p>
                <p className="mt-1 text-ink-muted">
                  Uploaded private files: <span className="font-mono text-ink">{docCount}</span> ·
                  Open DocIntel discrepancies:{" "}
                  <span className="font-mono text-ink">{conflictCount}</span> ·{" "}
                  <Link to="/documents" className="text-forest underline underline-offset-2">
                    Inspect documents &amp; extractions
                  </Link>
                </p>
              </div>

              <div>
                <p className="text-xs font-semibold text-ink">
                  Source references ({currentPack.source_references.length})
                </p>
                <ul className="mt-1 space-y-1 font-mono text-xs text-ink-muted">
                  {currentPack.source_references.map((ref) => (
                    <li key={ref}>
                      <Link to="/sources" className="text-forest underline underline-offset-2">
                        {ref}
                      </Link>
                    </li>
                  ))}
                </ul>
              </div>

              <p className="text-xs text-ink-muted">
                Audit references:{" "}
                <span className="font-mono">{currentPack.audit_references.join(", ")}</span>
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Pack version &amp; invalidation history ({packs.length})</CardTitle>
            </CardHeader>
            <CardContent>
              <ul className="divide-y divide-hairline text-xs">
                {packs.map((p) => (
                  <li
                    key={p.pack_id}
                    className="flex flex-wrap items-center justify-between gap-2 py-2.5 first:pt-0 last:pb-0"
                  >
                    <div>
                      <span className="font-mono font-semibold text-ink">
                        v{p.version_no} (rev {p.case_revision}) — {p.readiness_outcome}
                      </span>
                      {p.invalidated_reason && (
                        <p className="text-ink-muted">{p.invalidated_reason}</p>
                      )}
                    </div>
                    <Badge variant={p.status === "current" ? "satisfied" : "danger"}>
                      {p.status}
                    </Badge>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        </>
      ) : null}
    </div>
  );
}

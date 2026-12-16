import { Link } from "react-router-dom";
import { Download, FileCheck2, FileText } from "lucide-react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppState } from "@/context/AppStateContext";

export function ReadinessReportPage() {
  const {
    manifest,
    activeCase,
    selectedLanguage,
    caseLoading,
    generateReadinessPdf,
    downloadReadinessPdf,
  } = useAppState();
  const watermark = manifest?.watermark_text || "SYNTHETIC PROTOTYPE — NOT FOR OFFICIAL SUBMISSION";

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
          decision pack and generate a watermarked PDF artifact.
        </Alert>
      ) : currentPack ? (
        <>
          {currentPack.status === "invalidated" && (
            <Alert variant="danger" data-testid="invalidated-pack-banner">
              <p className="font-semibold">Historical / Invalidated Decision Pack</p>
              <p className="mt-1 text-xs">
                {currentPack.invalidated_reason ||
                  "Facts or authoritative sources changed after this pack was generated."}
              </p>
            </Alert>
          )}

          <Card data-testid="readiness-pack-card">
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <CardTitle>
                    {currentPack.is_complete_mock_package
                      ? "Complete Mock Preparation Package"
                      : "Incomplete Readiness & Guidance Report"}{" "}
                    ({currentPack.pack_version_label || `v${currentPack.version_no}`})
                  </CardTitle>
                  <CardDescription>
                    {currentPack.business_name || activeCase.business_name} · Journey{" "}
                    <span className="font-mono">
                      {currentPack.journey_id || activeCase.journey_id}
                    </span>{" "}
                    · Ruleset{" "}
                    <span className="font-mono">{currentPack.ruleset_version || "1.0.0"}</span> ·
                    Revision <span className="font-mono">{currentPack.case_revision}</span> · Type{" "}
                    <span className="font-mono">{currentPack.pack_type}</span>
                  </CardDescription>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  <Badge variant={currentPack.status === "current" ? "satisfied" : "danger"}>
                    {currentPack.status}
                  </Badge>
                  <Badge
                    variant={
                      currentPack.is_complete_mock_package ? "satisfied" : "warning"
                    }
                  >
                    {currentPack.is_complete_mock_package
                      ? "Complete mock package"
                      : "Incomplete / pending items"}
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
              {/* Real Private PDF Generation & Download Bar */}
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-hairline bg-sage-soft p-4">
                <div className="space-y-1 text-xs">
                  <p className="font-semibold text-forest flex items-center gap-1.5">
                    <FileText className="h-4 w-4" />
                    <span>
                      Watermarked Readiness PDF Artifact ({selectedLanguage})
                    </span>
                  </p>
                  {currentPack.artifact ? (
                    <p className="font-mono text-ink-muted">
                      Stored cleanly in private bucket{" "}
                      <span className="text-ink">{currentPack.artifact.storage_bucket}</span> ·{" "}
                      {(currentPack.artifact.size_bytes / 1024).toFixed(1)} KB · SHA-256{" "}
                      {currentPack.artifact.sha256_hash.slice(0, 12)}…
                    </p>
                  ) : (
                    <p className="text-ink-muted">
                      Generate a multi-page text-selectable PDF stamped on every page with{" "}
                      <span className="font-mono">{watermark}</span>.
                    </p>
                  )}
                </div>
                <div className="flex flex-wrap gap-2">
                  {currentPack.status === "current" && (
                    <Button
                      type="button"
                      size="sm"
                      disabled={caseLoading}
                      data-testid="generate-pdf-btn"
                      onClick={() => void generateReadinessPdf(currentPack.pack_id)}
                    >
                      <FileCheck2 className="h-4 w-4" />
                      <span>
                        {currentPack.artifact ? "PDF Ready (Verify)" : "Generate Readiness PDF"}
                      </span>
                    </Button>
                  )}
                  {currentPack.artifact && (
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      disabled={caseLoading}
                      data-testid="download-pdf-btn"
                      onClick={() =>
                        void downloadReadinessPdf(
                          currentPack.pack_id,
                          currentPack.status === "invalidated",
                        )
                      }
                    >
                      <Download className="h-4 w-4" />
                      <span>
                        {currentPack.status === "invalidated"
                          ? "Download Historical PDF"
                          : "Download PDF"}
                      </span>
                    </Button>
                  )}
                </div>
              </div>

              <div className="rounded-md border border-hairline bg-ivory p-4">
                <p className="text-xs font-semibold text-ink-muted">Recommended next action</p>
                <p className="mt-1 font-medium text-ink">{currentPack.recommended_next_action}</p>
                {currentPack.permissible_next_actions &&
                  currentPack.permissible_next_actions.length > 0 && (
                    <ul className="mt-2 list-disc pl-4 text-xs text-ink-muted space-y-0.5">
                      {currentPack.permissible_next_actions.map((act) => (
                        <li key={act}>{act}</li>
                      ))}
                    </ul>
                  )}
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

              {(currentPack.conditional_or_unmet_reasons?.length ||
                currentPack.document_contradiction_summary?.length ||
                currentPack.delta_summary ||
                currentPack.escalation_reasons?.length) && (
                <div className="rounded-md border border-hairline bg-ivory p-4 space-y-2 text-xs">
                  <p className="font-semibold text-ink">
                    Reasons, contradictions &amp; PathDelta summary
                  </p>
                  {currentPack.delta_summary && (
                    <p className="text-forest">PathDelta: {currentPack.delta_summary}</p>
                  )}
                  {currentPack.conditional_or_unmet_reasons?.map((reason) => (
                    <p key={reason} className="text-ink-muted">
                      • {reason}
                    </p>
                  ))}
                  {currentPack.document_contradiction_summary?.map((disc) => (
                    <p key={disc} className="text-[#992626]">
                      Discrepancy: {disc}
                    </p>
                  ))}
                  {currentPack.escalation_reasons?.map((esc) => (
                    <p key={esc} className="text-[#8C4F0E]">
                      Escalation: {esc}
                    </p>
                  ))}
                </div>
              )}

              <div className="rounded-md border border-hairline bg-ivory p-3.5 text-xs">
                <p className="font-semibold text-ink">Documentary &amp; provenance status</p>
                <p className="mt-1 text-ink-muted">
                  Uploaded private files: <span className="font-mono text-ink">{docCount}</span> ·
                  Open DocIntel discrepancies:{" "}
                  <span className="font-mono text-ink">{conflictCount}</span> ·{" "}
                  <Link to="/documents" className="text-forest underline underline-offset-2">
                    Inspect documents &amp; extractions
                  </Link>{" "}
                  ·{" "}
                  <Link to="/pathway" className="text-forest underline underline-offset-2">
                    View EvidenceGraph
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
                Generated at <span className="font-mono">{currentPack.created_at}</span> · Audit
                references:{" "}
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
                    data-testid={`pack-history-${p.version_no}`}
                    className="flex flex-wrap items-center justify-between gap-2 py-2.5 first:pt-0 last:pb-0"
                  >
                    <div>
                      <span className="font-mono font-semibold text-ink">
                        v{p.version_no} (rev {p.case_revision}) — {p.readiness_outcome}
                      </span>
                      {p.status === "invalidated" && (
                        <p className="text-[#992626] font-medium">
                          INVALIDATED / HISTORICAL ARTIFACT:{" "}
                          {p.invalidated_reason || "Superseded by newer case facts or sources."}
                        </p>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {p.artifact ? (
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          disabled={caseLoading}
                          onClick={() =>
                            void downloadReadinessPdf(p.pack_id, p.status === "invalidated")
                          }
                        >
                          <Download className="h-3.5 w-3.5" />
                          <span>
                            {p.status === "invalidated" ? "Download Historical PDF" : "Download PDF"}
                          </span>
                        </Button>
                      ) : p.status === "current" ? (
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          disabled={caseLoading}
                          onClick={() => void generateReadinessPdf(p.pack_id)}
                        >
                          Generate PDF
                        </Button>
                      ) : null}
                      <Badge variant={p.status === "current" ? "satisfied" : "danger"}>
                        {p.status}
                      </Badge>
                    </div>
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

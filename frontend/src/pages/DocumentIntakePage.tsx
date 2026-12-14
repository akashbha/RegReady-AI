import { useState } from "react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppState } from "@/context/AppStateContext";
import { regreadyApi, type DocumentExtractionActionResponse } from "@/lib/api";

const SYNTHETIC_EVIDENCE_TYPES = [
  "synthetic_turnover_ledger",
  "synthetic_audit_attestation",
  "synthetic_lease_noc",
  "synthetic_safety_plan",
  "synthetic_identity_declaration",
];

export function DocumentIntakePage() {
  const {
    authToken,
    selectedLanguage,
    activeCase,
    ocrCapabilities,
    uploadAndExtractDocument,
    resolveDocumentExtraction,
    speakText,
    registerEvidence,
    caseLoading,
    lastSpokenAudioUrl,
  } = useAppState();

  const [documentType, setDocumentType] = useState("synthetic_turnover_ledger");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [overrideConflicts, setOverrideConflicts] = useState(false);
  const [resolutionNote, setResolutionNote] = useState("");
  const [lastActionResult, setLastActionResult] = useState<DocumentExtractionActionResponse | null>(
    null,
  );
  const [downloadStatus, setDownloadStatus] = useState<string | null>(null);

  // Manual synthetic evidence metadata form (preserved from Phase 2 workflow)
  const [manualTitle, setManualTitle] = useState("Synthetic Audited Turnover Summary PDF");
  const [manualStatus, setManualStatus] = useState<"verified" | "conflicting">("verified");

  const handleUploadAndExtract = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeCase || !selectedFile) return;
    const res = await uploadAndExtractDocument({
      file: selectedFile,
      documentType,
    });
    if (res) {
      setLastActionResult(res);
      setOverrideConflicts(false);
    }
  };

  const handleResolve = async (
    extractionId: string,
    action: "accept_document_facts" | "flag_conflict" | "reject_extraction",
    speakSummary = false,
  ) => {
    const res = await resolveDocumentExtraction({
      extractionId,
      action,
      overrideConflictingFields: overrideConflicts,
      resolutionNotes: resolutionNote.trim() || undefined,
      synthesizeReply: speakSummary,
    });
    if (res) {
      setLastActionResult(res);
    }
  };

  const handleGetSignedUrl = async (documentId: string) => {
    if (!authToken || !activeCase) return;
    setDownloadStatus("Requesting short-lived private download link...");
    try {
      const signed = await regreadyApi.issueSignedDownloadUrl(
        authToken,
        activeCase.case_id,
        documentId,
      );
      setDownloadStatus(
        `Private link issued (${signed.expires_in_seconds}s expiry) for bucket ${signed.bucket}.`,
      );
      window.open(signed.signed_url, "_blank", "noopener,noreferrer");
    } catch (err) {
      setDownloadStatus(err instanceof Error ? err.message : "Failed to issue download URL.");
    }
  };

  const handleRegisterManual = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeCase || !manualTitle.trim()) return;
    await registerEvidence({
      evidence_type: documentType,
      title: manualTitle.trim(),
      status: manualStatus,
    });
  };

  const docs = activeCase?.documents || [];
  const extractions = activeCase?.document_extractions || [];

  return (
    <div className="space-y-6">
      <Alert variant="warning">
        Do not upload real personal PAN, Aadhaar, bank statements, or unredacted customer PII.
        Uploaded synthetic PDF/JPEG/PNG files enter private encrypted bucket storage behind FastAPI
        authorization checks and require explicit user confirmation before affecting PathDelta.
      </Alert>

      <Card>
        <CardHeader>
          <CardTitle>Private storage &amp; DocIntel security checks</CardTitle>
          <CardDescription>
            Server-side magic-byte validation, quality/blur inspection, and live OCR status.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3 text-sm sm:grid-cols-4">
          <div className="rounded-md border border-hairline bg-ivory p-3.5">
            <p className="font-semibold text-ink">Allowed MIME types</p>
            <p className="mt-1 font-mono text-xs text-ink-muted">PDF, JPEG, PNG only</p>
          </div>
          <div className="rounded-md border border-hairline bg-ivory p-3.5">
            <p className="font-semibold text-ink">Size &amp; page limits</p>
            <p className="mt-1 font-mono text-xs text-ink-muted">10 MB max · up to 50 pages</p>
          </div>
          <div className="rounded-md border border-hairline bg-ivory p-3.5">
            <p className="font-semibold text-ink">Storage boundary</p>
            <p className="mt-1 font-mono text-xs text-ink-muted">Private bucket + FastAPI ACL</p>
          </div>
          <div className="rounded-md border border-hairline bg-ivory p-3.5">
            <p className="font-semibold text-ink">Active OCR backend</p>
            <p className="mt-1 font-mono text-xs text-forest">
              {ocrCapabilities?.recommended_backend || "Inspecting after login"}
            </p>
          </div>
        </CardContent>
      </Card>

      {!activeCase ? (
        <Alert variant="neutral">
          Authenticate and select a synthetic MSME case above to upload documents and run DocIntel.
        </Alert>
      ) : (
        <>
          {/* Binary Document Upload + Extraction */}
          <Card>
            <CardHeader>
              <CardTitle>Upload document &amp; run DocIntel extraction</CardTitle>
              <CardDescription>
                Uploading extracts candidate fields with page/bbox provenance and checks against your
                confirmed business profile. Uploading alone never marks requirements satisfied.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={(e) => void handleUploadAndExtract(e)} className="space-y-4">
                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <label htmlFor="doc-type-upload" className="block text-xs font-semibold text-ink">
                      Document category
                    </label>
                    <select
                      id="doc-type-upload"
                      value={documentType}
                      onChange={(e) => setDocumentType(e.target.value)}
                      className="mt-1 min-h-[44px] w-full rounded-md border border-hairline bg-ivory px-3 text-xs text-ink"
                    >
                      {SYNTHETIC_EVIDENCE_TYPES.map((t) => (
                        <option key={t} value={t}>
                          {t}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label htmlFor="doc-file-input" className="block text-xs font-semibold text-ink">
                      Select PDF, JPEG, or PNG fixture
                    </label>
                    <input
                      id="doc-file-input"
                      data-testid="doc-file-input"
                      type="file"
                      accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
                      onChange={(e) => setSelectedFile(e.target.files?.[0] || null)}
                      className="mt-1 min-h-[44px] w-full rounded-md border border-hairline bg-ivory px-3 py-2 text-xs text-ink"
                    />
                  </div>
                </div>

                <Button
                  type="submit"
                  data-testid="upload-extract-btn"
                  disabled={caseLoading || !selectedFile}
                >
                  {caseLoading ? "Uploading & extracting..." : "Upload & run DocIntel extraction"}
                </Button>
              </form>

              {downloadStatus && (
                <p className="mt-3 text-xs text-ink-muted" role="status">
                  {downloadStatus}
                </p>
              )}
            </CardContent>
          </Card>

          {/* DocIntel Extraction Results, Quality Warnings & Discrepancy Resolution */}
          {extractions.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle>DocIntel extractions &amp; evidence review ({extractions.length})</CardTitle>
                <CardDescription>
                  Review extracted fields, page provenance, and speech-vs-document discrepancies
                  before updating confirmed business facts.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                {extractions.map((ext) => (
                  <div
                    key={ext.extraction_id}
                    data-testid={`extraction-card-${ext.document_id}`}
                    className="rounded-lg border border-hairline bg-ivory p-4 space-y-3"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <p className="text-sm font-semibold text-ink">{ext.document_type}</p>
                        <p className="font-mono text-xs text-ink-muted">
                          doc={ext.document_id} · provider={ext.extractor_provider}
                        </p>
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        <Badge
                          variant={
                            ext.reviewed_status === "accepted"
                              ? "satisfied"
                              : ext.reviewed_status === "conflicting" ||
                                  ext.discrepancies.length > 0
                                ? "danger"
                                : "warning"
                          }
                        >
                          Status: {ext.reviewed_status}
                        </Badge>
                        {ext.quality.is_scanned && <Badge variant="warning">Scanned/Image</Badge>}
                        {ext.prompt_injection_flagged && (
                          <Badge variant="danger">Prompt injection flagged</Badge>
                        )}
                      </div>
                    </div>

                    {/* Quality Metrics & Warnings */}
                    <div className="flex flex-wrap gap-2 text-xs text-ink-muted">
                      <span>Pages: {ext.quality.page_count}</span>
                      {ext.quality.blur_laplacian_score !== null && (
                        <span>Blur score: {ext.quality.blur_laplacian_score}</span>
                      )}
                      {ext.quality.ocr_backend_used && (
                        <span>OCR: {ext.quality.ocr_backend_used}</span>
                      )}
                      {ext.quality.missing_required_fields.length > 0 && (
                        <span className="font-semibold text-[#8C4F0E]">
                          Missing fields: {ext.quality.missing_required_fields.join(", ")}
                        </span>
                      )}
                    </div>

                    {ext.quality.wrong_category_warning && (
                      <Alert variant="warning">{ext.quality.wrong_category_warning}</Alert>
                    )}

                    {ext.quality.quality_warnings.length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {ext.quality.quality_warnings.map((w) => (
                          <Badge key={w} variant="warning">
                            {w}
                          </Badge>
                        ))}
                      </div>
                    )}

                    {/* Discrepancy Banner + Voice Conflict Readback */}
                    {ext.discrepancies.length > 0 && (
                      <Alert variant="danger" data-testid="doc-discrepancy-alert">
                        <div className="space-y-2">
                          <p className="font-semibold">
                            Contradiction detected between spoken profile and uploaded document
                          </p>
                          <ul className="list-disc pl-5 text-xs space-y-1">
                            {ext.discrepancies.map((d) => (
                              <li key={d.discrepancy_id}>{d.description}</li>
                            ))}
                          </ul>
                          {lastActionResult?.voice_summary_text && (
                            <p className="rounded bg-white/70 p-2 font-mono text-xs text-ink">
                              {lastActionResult.voice_summary_text}
                            </p>
                          )}
                          <div className="flex flex-wrap gap-2 pt-1">
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              disabled={caseLoading}
                              onClick={() => {
                                const msg =
                                  ext.discrepancies.map((d) => d.description).join(" ");
                                void speakText(msg, selectedLanguage);
                              }}
                            >
                              Speak conflict alert ({selectedLanguage})
                            </Button>
                          </div>
                        </div>
                      </Alert>
                    )}

                    {/* Extracted Candidate Fields Table */}
                    {ext.extracted_fields.length > 0 ? (
                      <div className="space-y-2">
                        <p className="text-xs font-semibold text-ink">
                          Extracted candidate fields (requires confirmation, not government-verified)
                        </p>
                        <ul className="divide-y divide-hairline rounded border border-hairline bg-paper text-xs">
                          {ext.extracted_fields.map((ef) => (
                            <li
                              key={`${ef.field_id}-${ef.page_number}`}
                              className="flex flex-wrap items-center justify-between gap-2 p-2.5"
                            >
                              <div>
                                <span className="font-mono font-semibold text-forest">
                                  {ef.field_id}
                                </span>{" "}
                                ={" "}
                                <span className="font-mono font-semibold text-ink">
                                  {String(ef.normalized_value)}
                                </span>
                                <p className="text-ink-muted">
                                  Span: &ldquo;{ef.raw_text}&rdquo; · Page {ef.page_number}
                                  {ef.bounding_box
                                    ? ` · bbox=[${ef.bounding_box.join(", ")}]`
                                    : ""}
                                </p>
                              </div>
                            </li>
                          ))}
                        </ul>
                      </div>
                    ) : (
                      <p className="text-xs text-ink-muted">
                        No machine-readable candidate facts could be extracted from this document.
                      </p>
                    )}

                    {/* Confirmation / Conflict Resolution Controls */}
                    {ext.reviewed_status !== "rejected" && (
                      <div className="space-y-2 border-t border-hairline pt-3">
                        <div className="grid gap-2 sm:grid-cols-2">
                          <label className="flex items-center gap-2 text-xs text-ink">
                            <input
                              type="checkbox"
                              checked={overrideConflicts}
                              onChange={(e) => setOverrideConflicts(e.target.checked)}
                            />
                            Confirm replacing conflicting spoken values with document values
                          </label>
                          <input
                            type="text"
                            placeholder="Optional verification / clarification note"
                            value={resolutionNote}
                            onChange={(e) => setResolutionNote(e.target.value)}
                            className="min-h-[38px] rounded border border-hairline bg-paper px-2.5 text-xs text-ink"
                          />
                        </div>
                        <div className="flex flex-wrap gap-2">
                          <Button
                            type="button"
                            size="sm"
                            data-testid="accept-extraction-btn"
                            disabled={caseLoading || ext.extracted_fields.length === 0}
                            onClick={() =>
                              void handleResolve(ext.extraction_id, "accept_document_facts", true)
                            }
                          >
                            Confirm doc facts &amp; run PathDelta
                          </Button>
                          {ext.discrepancies.length > 0 && (
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              data-testid="flag-conflict-btn"
                              disabled={caseLoading}
                              onClick={() =>
                                void handleResolve(ext.extraction_id, "flag_conflict", true)
                              }
                            >
                              Preserve contradiction &amp; request clarification
                            </Button>
                          )}
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            disabled={caseLoading}
                            onClick={() =>
                              void handleResolve(ext.extraction_id, "reject_extraction", false)
                            }
                          >
                            Reject extraction
                          </Button>
                        </div>
                      </div>
                    )}
                  </div>
                ))}
              </CardContent>
            </Card>
          )}

          {lastSpokenAudioUrl && (
            <Card>
              <CardHeader>
                <CardTitle>Spoken document clarification audio</CardTitle>
              </CardHeader>
              <CardContent>
                <audio controls src={lastSpokenAudioUrl} className="w-full" />
              </CardContent>
            </Card>
          )}

          {/* Uploaded Private Storage Documents */}
          <Card>
            <CardHeader>
              <CardTitle>Private bucket documents ({docs.length})</CardTitle>
            </CardHeader>
            <CardContent>
              {docs.length === 0 ? (
                <p className="text-sm text-ink-muted">No private files uploaded yet.</p>
              ) : (
                <ul className="divide-y divide-hairline">
                  {docs.map((doc) => (
                    <li
                      key={doc.document_id}
                      className="flex flex-wrap items-center justify-between gap-2 py-2.5 first:pt-0 last:pb-0"
                    >
                      <div>
                        <p className="text-sm font-semibold text-ink">{doc.original_filename}</p>
                        <p className="font-mono text-xs text-ink-muted">
                          {doc.document_type} · {doc.file_size_bytes} bytes · sha256{" "}
                          {doc.sha256_hash.slice(0, 12)}...
                        </p>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge
                          variant={
                            doc.intake_status === "accepted"
                              ? "satisfied"
                              : doc.intake_status === "conflict_detected" ||
                                  doc.intake_status === "extraction_failed"
                                ? "danger"
                                : "warning"
                          }
                        >
                          {doc.intake_status}
                        </Badge>
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={() => void handleGetSignedUrl(doc.document_id)}
                        >
                          Private link
                        </Button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>

          {/* Phase 2 Synthetic Evidence Reference Helper */}
          <Card>
            <CardHeader>
              <CardTitle>Quick synthetic evidence reference registration</CardTitle>
              <CardDescription>
                Registers metadata-only evidence items directly for synthetic rule testing ({activeCase.evidence_items.length} recorded).
              </CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={(e) => void handleRegisterManual(e)} className="space-y-3">
                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <label htmlFor="ev-title" className="block text-xs font-semibold text-ink">
                      Evidence title
                    </label>
                    <input
                      id="ev-title"
                      type="text"
                      value={manualTitle}
                      onChange={(e) => setManualTitle(e.target.value)}
                      className="mt-1 min-h-[42px] w-full rounded-md border border-hairline bg-ivory px-3 text-sm text-ink"
                    />
                  </div>
                  <div>
                    <label htmlFor="ev-status" className="block text-xs font-semibold text-ink">
                      Evidence status
                    </label>
                    <select
                      id="ev-status"
                      value={manualStatus}
                      onChange={(e) =>
                        setManualStatus(e.target.value === "conflicting" ? "conflicting" : "verified")
                      }
                      className="mt-1 min-h-[42px] w-full rounded-md border border-hairline bg-ivory px-3 text-sm text-ink"
                    >
                      <option value="verified">verified</option>
                      <option value="conflicting">conflicting</option>
                    </select>
                  </div>
                </div>
                <Button type="submit" variant="outline" disabled={caseLoading}>
                  Attach metadata reference
                </Button>
              </form>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}

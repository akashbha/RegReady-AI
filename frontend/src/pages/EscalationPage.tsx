import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileText,
  FileUp,
  History,
  MessageSquarePlus,
  Play,
  ShieldAlert,
} from "lucide-react";
import { AudioRecorderPanel } from "@/components/AudioRecorderPanel";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { useAppState } from "@/context/AppStateContext";
import type { EscalationSummary } from "@/lib/api";

interface LocalizedEscalationCopy {
  title: string;
  subtitle: string;
  disclaimerTitle: string;
  disclaimerBody: string;
  noCaseNote: string;
  noEscalationTitle: string;
  requestBtn: string;
  respondTitle: string;
  respondBtn: string;
  uploadPrompt: string;
  resolvedTitle: string;
  resumeWorkflowBtn: string;
}

const COPY_BY_LANG: Record<string, LocalizedEscalationCopy> = {
  "en-IN": {
    title: "Mock Escalation & Clarification Center",
    subtitle:
      "AuthorityBridge review handoff for ambiguous requirements, unresolved evidence conflicts, and applicant clarification.",
    disclaimerTitle: "Simulated Expert Review — Not Official Government Approval",
    disclaimerBody:
      "SYNTHETIC-MSME-REG-2026: Human reviewer feedback here clarifies synthetic regulatory rules and document discrepancies. It never constitutes official government clearance, eligibility certification, or portal submission.",
    noCaseNote:
      "Select or instantiate a synthetic case in the case bar above (for example SCN-08 Ambiguous Requirement) to manage escalations.",
    noEscalationTitle: "No Escalation Opened Yet",
    requestBtn: "Request Human Clarification Review",
    respondTitle: "Clarification Requested by Reviewer — Respond Now",
    respondBtn: "Submit Clarification Response & Re-Evaluate",
    uploadPrompt: "Upload Requested Supporting Document",
    resolvedTitle: "Reviewer Clarification & Resolution Summary",
    resumeWorkflowBtn: "Resume Interrupted Workflow / Inspect Readiness",
  },
  "hi-IN": {
    title: "मॉक एस्केलेशन और स्पष्टीकरण केंद्र",
    subtitle:
      "संदिग्ध नियामक शर्तों, प्रमाण विरोधाभास और आवेदक स्पष्टीकरण के लिए ह्यूमन-इन-द-लूप समीक्षा।",
    disclaimerTitle: "सिम्युलेटेड विशेषज्ञ समीक्षा — आधिकारिक सरकारी स्वीकृति नहीं",
    disclaimerBody:
      "SYNTHETIC-MSME-REG-2026: यहाँ समीक्षक प्रतिक्रिया केवल सिंथेटिक नियम स्पष्ट करती है। यह किसी भी सरकारी अनुमोदन, पात्रता प्रमाणन या वास्तविक आवेदन जमा करने का दावा नहीं करती।",
    noCaseNote:
      "एस्केलेशन देखने या अनुरोध करने के लिए ऊपर केस बार में सिंथेटिक केस चुनें (जैसे SCN-08)।",
    noEscalationTitle: "अभी तक कोई एस्केलेशन नहीं खोला गया है",
    requestBtn: "मानव स्पष्टीकरण समीक्षा का अनुरोध करें",
    respondTitle: "समीक्षक द्वारा स्पष्टीकरण माँगा गया — उत्तर दें",
    respondBtn: "स्पष्टीकरण जमा करें और पुनः मूल्यांकन करें",
    uploadPrompt: "अनुरोधित सहायक दस्तावेज़ अपलोड करें",
    resolvedTitle: "समीक्षक स्पष्टीकरण और समाधान सारांश",
    resumeWorkflowBtn: "वर्कफ़्लो फिर से शुरू करें / रेडीनेस देखें",
  },
  "kn-IN": {
    title: "ಮಾಕ್ ಎಸ್ಕಲೇಷನ್ ಮತ್ತು ಸ್ಪಷ್ಟೀಕರಣ ಕೇಂದ್ರ",
    subtitle:
      "ಅಸ್ಪಷ್ಟ ನಿಯಮಗಳು, ದಾಖಲೆ ವ್ಯತ್ಯಾಸಗಳು ಮತ್ತು ಅರ್ಜಿದಾರರ ಸ್ಪಷ್ಟೀಕರಣಕ್ಕಾಗಿ ಹ್ಯೂಮನ್-ಇನ್-ದಿ-ಲೂಪ್ ವಿಮರ್ಶೆ.",
    disclaimerTitle: "ಸಿಮ್ಯುಲೇಟೆಡ್ ತಜ್ಞರ ವಿಮರ್ಶೆ — ಅಧಿಕೃತ ಸರ್ಕಾರಿ ಅನುಮೋದನೆಯಲ್ಲ",
    disclaimerBody:
      "SYNTHETIC-MSME-REG-2026: ಇಲ್ಲಿನ ವಿಮರ್ಶಕರ ಟಿಪ್ಪಣಿಗಳು ಸಿಂಥೆಟಿಕ್ ನಿಯಮಗಳನ್ನು ಮಾತ್ರ ಸ್ಪಷ್ಟಪಡಿಸುತ್ತವೆ. ಇದು ಅಧಿಕೃತ ಸರ್ಕಾರಿ ಅನುಮೋದನೆ ಅಥವಾ ಪ್ರಮಾಣೀಕರಣವಲ್ಲ.",
    noCaseNote:
      "ಎಸ್ಕಲೇಷನ್ ನಿರ್ವಹಿಸಲು ಮೇಲಿನ ಕೇಸ್ ಬಾರ್‌ನಲ್ಲಿ ಸಿಂಥೆಟಿಕ್ ಕೇಸ್ (ಉದಾ. SCN-08) ಆಯ್ಕೆಮಾಡಿ.",
    noEscalationTitle: "ಇನ್ನೂ ಯಾವುದೇ ಎಸ್ಕಲೇಷನ್ ತೆರೆಯಲಾಗಿಲ್ಲ",
    requestBtn: "ತಜ್ಞರ ಸ್ಪಷ್ಟೀಕರಣ ವಿಮರ್ಶೆಗೆ ವಿನಂತಿಸಿ",
    respondTitle: "ವಿಮರ್ಶಕರು ಸ್ಪಷ್ಟೀಕರಣ ಕೇಳಿದ್ದಾರೆ — ಈಗಲೇ ಉತ್ತರಿಸಿ",
    respondBtn: "ಸ್ಪಷ್ಟೀಕರಣ ಸಲ್ಲಿಸಿ ಮತ್ತು ಮರುಮೌಲ್ಯಮಾಪನ ಮಾಡಿ",
    uploadPrompt: "ಕೇಳಲಾದ ಪೂರಕ ದಾಖಲೆಯನ್ನು ಅಪ್‌ಲೋಡ್ ಮಾಡಿ",
    resolvedTitle: "ವಿಮರ್ಶಕರ ಸ್ಪಷ್ಟೀಕರಣ ಮತ್ತು ನಿರ್ಣಯದ ಸಾರಾಂಶ",
    resumeWorkflowBtn: "ವರ್ಕ್‌ಫ್ಲೋ ಮುಂದುವರಿಸಿ / ಸಿದ್ಧತೆ ವರದಿ ನೋಡಿ",
  },
};

export function EscalationPage() {
  const {
    activeCase,
    selectedLanguage,
    authToken,
    caseLoading,
    caseError,
    providerStatus,
    workflowState,
    requestEscalation,
    respondToEscalation,
    uploadAndExtractDocument,
    refreshWorkflowState,
    runWorkflowVoiceTurn,
    resumeWorkflow,
    generateReadinessPdf,
    downloadReadinessPdf,
  } = useAppState();

  const copy = COPY_BY_LANG[selectedLanguage] || COPY_BY_LANG["en-IN"];

  const [selectedEscId, setSelectedEscId] = useState<string | null>(null);
  const [requestReason, setRequestReason] = useState("user_requested");
  const [requestSummary, setRequestSummary] = useState("");
  const [clarificationText, setClarificationText] = useState("");
  const [docType, setDocType] = useState("synthetic_udyam_registration");
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [localStatus, setLocalStatus] = useState<string | null>(null);
  const [voiceBusy, setVoiceBusy] = useState(false);

  useEffect(() => {
    if (authToken && activeCase?.case_id) {
      void refreshWorkflowState(activeCase.case_id);
    }
  }, [authToken, activeCase?.case_id, refreshWorkflowState]);

  const escalations = activeCase?.escalations || [];
  const activeEscalation: EscalationSummary | null = useMemo(() => {
    if (escalations.length === 0) return null;
    if (selectedEscId) {
      const hit = escalations.find((e) => e.escalation_id === selectedEscId);
      if (hit) return hit;
    }
    return escalations[escalations.length - 1];
  }, [escalations, selectedEscId]);

  const unresolvedLedgerItems = useMemo(
    () =>
      (activeCase?.latest_evaluation?.ledger_items || []).filter(
        (item) =>
          item.applicability === "unresolved" ||
          item.fulfilment_status === "unmet" ||
          item.fulfilment_status === "missing" ||
          item.fulfilment_status === "conflicting" ||
          item.fulfilment_status === "not_assessed",
      ),
    [activeCase],
  );

  const escalationPack = useMemo(() => {
    const packs = activeCase?.packs || [];
    const dossierPack = [...packs]
      .reverse()
      .find((p) => p.pack_type === "escalation_dossier");
    return dossierPack || (packs.length > 0 ? packs[packs.length - 1] : null);
  }, [activeCase]);

  if (!activeCase) {
    return (
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle>{copy.title}</CardTitle>
            <Badge variant="warning">SYNTHETIC-MSME-REG-2026</Badge>
          </div>
          <CardDescription>{copy.subtitle}</CardDescription>
        </CardHeader>
        <CardContent>
          <Alert variant="neutral">{copy.noCaseNote}</Alert>
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      {/* Honest Non-Official Boundary Banner */}
      <Alert variant="neutral">
        <div className="flex items-start gap-2.5">
          <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-forest" />
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-semibold text-ink">{copy.disclaimerTitle}</span>
              <Badge variant="warning">SYNTHETIC-MSME-REG-2026</Badge>
            </div>
            <p className="text-xs text-ink-muted">{copy.disclaimerBody}</p>
          </div>
        </div>
      </Alert>

      {caseError && <Alert variant="danger">{caseError.message}</Alert>}
      {localStatus && (
        <Alert variant="satisfied" data-testid="escalation-local-status">
          {localStatus}
        </Alert>
      )}

      {/* Case Escalation Overview & Manual Escalation Request */}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>{copy.title}</CardTitle>
              <CardDescription>
                {activeCase.business_name} ({activeCase.case_code}) • Case Revision{" "}
                {activeCase.case_revision}
              </CardDescription>
            </div>
            <Badge variant="neutral">{escalations.length} escalation(s)</Badge>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          {escalations.length === 0 ? (
            <div className="rounded-lg border border-dashed border-hairline bg-ivory p-4 text-sm text-ink-muted">
              <p className="font-medium text-ink">{copy.noEscalationTitle}</p>
              <p className="mt-1 text-xs">
                Automatic escalations trigger on ambiguous clauses, or you can request a human
                clarification review below.
              </p>
            </div>
          ) : escalations.length > 1 ? (
            <div className="flex flex-wrap gap-2">
              {escalations.map((esc, idx) => {
                const key = esc.escalation_id || `${esc.trigger_reason}-${idx}`;
                const picked = esc === activeEscalation;
                return (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setSelectedEscId(esc.escalation_id || null)}
                    className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-xs transition-colors ${
                      picked
                        ? "border-forest bg-ivory font-semibold text-ink"
                        : "border-hairline bg-paper text-ink-muted hover:bg-ivory"
                    }`}
                  >
                    <span>{esc.trigger_reason}</span>
                    <Badge
                      variant={
                        esc.status === "resolved"
                          ? "satisfied"
                          : esc.status === "returned_to_user"
                            ? "danger"
                            : "warning"
                      }
                    >
                      {esc.status}
                    </Badge>
                  </button>
                );
              })}
            </div>
          ) : null}

          {/* Request Human Help Form when no open/returned escalation of that trigger */}
          {(!activeEscalation || activeEscalation.status === "resolved") && (
            <div className="rounded-lg border border-hairline bg-paper p-4 space-y-3">
              <p className="flex items-center gap-2 text-sm font-semibold text-ink">
                <MessageSquarePlus className="h-4 w-4 text-forest" />
                {copy.requestBtn}
              </p>
              <div className="grid gap-3 md:grid-cols-2">
                <label className="block space-y-1 text-xs font-medium text-ink-muted">
                  <span>Escalation Reason</span>
                  <select
                    value={requestReason}
                    onChange={(e) => setRequestReason(e.target.value)}
                    className="h-9 w-full rounded-md border border-hairline bg-ivory px-3 text-sm text-ink"
                  >
                    <option value="user_requested">user_requested</option>
                    <option value="ambiguous_requirement">ambiguous_requirement</option>
                    <option value="conflicting_evidence">conflicting_evidence</option>
                    <option value="missing_evidence">missing_evidence</option>
                    <option value="unmet_condition">unmet_condition</option>
                  </select>
                </label>
              </div>
              <Textarea
                value={requestSummary}
                onChange={(e) => setRequestSummary(e.target.value)}
                placeholder="Describe what regulatory question, document conflict, or clarification you need help with..."
                rows={2}
                data-testid="request-escalation-summary"
              />
              <Button
                disabled={caseLoading || requestSummary.trim().length < 3}
                data-testid="request-escalation-btn"
                onClick={async () => {
                  const res = await requestEscalation({
                    trigger_reason: requestReason,
                    summary: requestSummary.trim(),
                  });
                  if (res) {
                    setRequestSummary("");
                    setLocalStatus("Escalation opened for simulated reviewer triage.");
                  }
                }}
              >
                {copy.requestBtn}
              </Button>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Active Escalation Detail & Applicant Action Flow */}
      {activeEscalation && (
        <div className="space-y-6" data-testid="active-escalation-card">
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <CardTitle className="text-base">
                  Escalation Status: {activeEscalation.trigger_reason}
                </CardTitle>
                <div className="flex flex-wrap gap-2">
                  <Badge
                    data-testid="applicant-escalation-status"
                    variant={
                      activeEscalation.status === "resolved"
                        ? "satisfied"
                        : activeEscalation.status === "returned_to_user"
                          ? "danger"
                          : "warning"
                    }
                  >
                    {activeEscalation.status}
                  </Badge>
                  {activeEscalation.assigned_reviewer_id && (
                    <Badge variant="neutral">
                      Assigned Reviewer: {activeEscalation.assigned_reviewer_id.slice(0, 8)}...
                    </Badge>
                  )}
                </div>
              </div>
              <CardDescription>{activeEscalation.summary}</CardDescription>
              {activeEscalation.unresolved_items.some(
                (itemCode) => !unresolvedLedgerItems.some((u) => u.requirement_code === itemCode),
              ) && (
                <div className="flex flex-wrap gap-1.5 pt-2">
                  {activeEscalation.unresolved_items
                    .filter(
                      (itemCode) =>
                        !unresolvedLedgerItems.some((u) => u.requirement_code === itemCode),
                    )
                    .map((itemCode) => (
                      <Badge key={itemCode} variant="neutral">
                        {itemCode}
                      </Badge>
                    ))}
                </div>
              )}
            </CardHeader>
            <CardContent className="space-y-4">
              {unresolvedLedgerItems.length > 0 && (
                <div className="space-y-2">
                  <p className="flex items-center gap-1.5 text-xs font-semibold text-ink">
                    <AlertTriangle className="h-3.5 w-3.5 text-forest" />
                    Unresolved / Unmet Requirements Linked to Case
                  </p>
                  <div className="grid gap-2 md:grid-cols-2">
                    {unresolvedLedgerItems.map((item) => (
                      <div
                        key={item.requirement_code}
                        className="rounded border border-hairline bg-ivory p-2.5 text-xs"
                      >
                        <div className="flex items-center justify-between gap-1">
                          <span className="font-semibold text-ink">
                            {item.requirement_code}: {item.title}
                          </span>
                          <Badge variant="warning">{item.fulfilment_status}</Badge>
                        </div>
                        <p className="mt-1 text-ink-muted">{item.rationale}</p>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Reviewer Clarification Questions */}
              {activeEscalation.requested_questions &&
                activeEscalation.requested_questions.length > 0 && (
                  <Alert variant="warning">
                    <p className="font-semibold">{copy.respondTitle}</p>
                    {activeEscalation.reviewer_notes && (
                      <p className="mt-1 text-xs">{activeEscalation.reviewer_notes}</p>
                    )}
                    <ul className="mt-2 list-disc space-y-1 pl-5 text-xs">
                      {activeEscalation.requested_questions.map((q) => (
                        <li key={q}>{q}</li>
                      ))}
                    </ul>
                  </Alert>
                )}

              {/* Applicant Clarification Response Controls when returned_to_user */}
              {activeEscalation.status === "returned_to_user" &&
                activeEscalation.escalation_id && (
                  <div
                    className="rounded-lg border border-forest/30 bg-ivory p-4 space-y-4"
                    data-testid="applicant-clarification-form"
                  >
                    <label className="block space-y-1 text-xs font-medium text-ink">
                      <span>Your Written Clarification Response</span>
                      <Textarea
                        value={clarificationText}
                        onChange={(e) => setClarificationText(e.target.value)}
                        placeholder="Provide factual clarification regarding premises, annex equipment, or uploaded document discrepancy..."
                        rows={3}
                        data-testid="applicant-clarification-input"
                      />
                    </label>
                    <div className="flex flex-wrap gap-2">
                      <Button
                        disabled={caseLoading || clarificationText.trim().length < 2}
                        data-testid="submit-clarification-response-btn"
                        onClick={async () => {
                          const updated = await respondToEscalation({
                            escalationId: activeEscalation.escalation_id!,
                            clarificationResponse: clarificationText.trim(),
                          });
                          if (updated) {
                            setClarificationText("");
                            setLocalStatus(
                              "Clarification response submitted and rules deterministically re-evaluated.",
                            );
                          }
                        }}
                      >
                        {copy.respondBtn}
                      </Button>
                      <Button variant="outline" asChild>
                        <Link to="/facts">Confirm / Correct Business Facts</Link>
                      </Button>
                    </div>

                    {/* Optional Voice Clarification Turn */}
                    <div className="border-t border-hairline pt-3">
                      <p className="mb-2 text-xs font-semibold text-ink">
                        Or Respond by Voice (VaaniEngine / Sarvam STT)
                      </p>
                      <AudioRecorderPanel
                        disabled={!authToken || caseLoading}
                        isUploading={voiceBusy}
                        maxDurationSeconds={providerStatus?.max_audio_duration_seconds ?? 30}
                        selectedLanguage={selectedLanguage}
                        onSubmitAudio={async (blob, filename, durationSeconds) => {
                          setVoiceBusy(true);
                          try {
                            const res = await runWorkflowVoiceTurn({
                              audioBlob: blob,
                              filename,
                              languageCode: selectedLanguage,
                              durationSeconds,
                              synthesizeReply: false,
                              verbalizeWithLlm: false,
                            });
                            const transcriptText = res?.turn_record?.raw_transcription;
                            if (transcriptText) {
                              setClarificationText((prev) =>
                                prev ? `${prev}\n${transcriptText}` : transcriptText,
                              );
                            }
                          } finally {
                            setVoiceBusy(false);
                          }
                        }}
                        onCancelInFlight={() => setVoiceBusy(false)}
                      />
                    </div>

                    {/* Quick Supporting Document Upload */}
                    <div className="border-t border-hairline pt-3 space-y-2">
                      <p className="flex items-center gap-1.5 text-xs font-semibold text-ink">
                        <FileUp className="h-3.5 w-3.5 text-forest" />
                        {copy.uploadPrompt}
                      </p>
                      <div className="flex flex-wrap items-center gap-2">
                        <select
                          value={docType}
                          onChange={(e) => setDocType(e.target.value)}
                          className="h-9 rounded-md border border-hairline bg-paper px-3 text-xs text-ink"
                        >
                          <option value="synthetic_udyam_registration">
                            synthetic_udyam_registration
                          </option>
                          <option value="synthetic_turnover_ledger">
                            synthetic_turnover_ledger
                          </option>
                          <option value="synthetic_food_safety_self_check">
                            synthetic_food_safety_self_check
                          </option>
                        </select>
                        <input
                          type="file"
                          onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
                          className="text-xs text-ink-muted"
                        />
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={caseLoading || !uploadFile}
                          onClick={async () => {
                            if (!uploadFile) return;
                            const out = await uploadAndExtractDocument({
                              file: uploadFile,
                              documentType: docType,
                            });
                            if (out) {
                              setUploadFile(null);
                              setLocalStatus(
                                "Supporting document uploaded and extracted cleanly.",
                              );
                            }
                          }}
                        >
                          Upload & Extract
                        </Button>
                      </div>
                    </div>
                  </div>
                )}

              {/* Resolution Summary & LangGraph Resume CTA */}
              {activeEscalation.status === "resolved" && (
                <div
                  className="rounded-lg border border-forest/30 bg-ivory p-4 space-y-3"
                  data-testid="applicant-resolution-summary"
                >
                  <div className="flex items-center gap-2 text-sm font-semibold text-ink">
                    <CheckCircle2 className="h-4 w-4 text-forest" />
                    {copy.resolvedTitle}
                  </div>
                  {activeEscalation.reviewer_notes && (
                    <p className="text-sm text-ink">{activeEscalation.reviewer_notes}</p>
                  )}
                  {activeEscalation.decision_json && (
                    <div className="space-y-1 text-xs text-ink-muted">
                      <p>
                        Outcome:{" "}
                        <span className="font-mono text-ink">
                          {String(activeEscalation.decision_json.outcome || "resolved")}
                        </span>
                      </p>
                      {Array.isArray(activeEscalation.decision_json.recommended_next_steps) &&
                        activeEscalation.decision_json.recommended_next_steps.length > 0 && (
                          <ul className="list-disc pl-5">
                            {activeEscalation.decision_json.recommended_next_steps.map(
                              (step: unknown, idx: number) => (
                                <li key={idx}>{String(step)}</li>
                              ),
                            )}
                          </ul>
                        )}
                    </div>
                  )}
                  <div className="flex flex-wrap gap-2 pt-1">
                    {(workflowState?.checkpoint?.workflow_status === "interrupted" ||
                      (workflowState?.checkpoint?.pending_interrupts?.length ?? 0) > 0) && (
                      <Button
                        size="sm"
                        disabled={caseLoading}
                        onClick={async () => {
                          await resumeWorkflow({
                            items: [],
                            synthesizeReply: false,
                            verbalizeWithLlm: false,
                          });
                          setLocalStatus("LangGraph workflow resumed after escalation review.");
                        }}
                      >
                        <Play className="mr-1.5 h-3.5 w-3.5" />
                        {copy.resumeWorkflowBtn}
                      </Button>
                    )}
                    <Button size="sm" variant="outline" asChild>
                      <Link to="/readiness">Inspect Updated Readiness Report</Link>
                    </Button>
                  </div>
                </div>
              )}

              {/* Watermarked Escalation Dossier PDF Controls (Phase 5 + 6 Artifact Continuity) */}
              {escalationPack && (
                <div className="rounded-lg border border-hairline bg-paper p-3.5 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="flex items-center gap-1.5 text-xs font-semibold text-ink">
                      <FileText className="h-3.5 w-3.5 text-forest" />
                      Escalation Summary Dossier PDF (Pack v{escalationPack.version_no})
                    </span>
                    <Badge variant={escalationPack.status === "current" ? "satisfied" : "warning"}>
                      {escalationPack.status}
                    </Badge>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {escalationPack.status === "current" && !escalationPack.artifact && (
                      <Button
                        size="sm"
                        disabled={caseLoading}
                        onClick={() => void generateReadinessPdf(escalationPack.pack_id, selectedLanguage)}
                      >
                        <FileText className="mr-1.5 h-3.5 w-3.5" />
                        Generate Escalation Summary PDF
                      </Button>
                    )}
                    {escalationPack.artifact && (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={caseLoading}
                        onClick={() =>
                          void downloadReadinessPdf(
                            escalationPack.pack_id,
                            escalationPack.status === "invalidated",
                          )
                        }
                      >
                        <Download className="mr-1.5 h-3.5 w-3.5" />
                        Download Escalation PDF
                      </Button>
                    )}
                  </div>
                </div>
              )}

              {/* Escalation Decision Timeline */}
              {activeEscalation.decision_history &&
                activeEscalation.decision_history.length > 0 && (
                  <div className="space-y-2 pt-2">
                    <p className="flex items-center gap-1.5 text-xs font-semibold text-ink">
                      <History className="h-3.5 w-3.5 text-forest" />
                      Escalation Decision Timeline
                    </p>
                    <div className="space-y-1.5">
                      {activeEscalation.decision_history.map((dec) => (
                        <div
                          key={dec.decision_id}
                          className="rounded border border-hairline bg-paper px-3 py-2 text-xs"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-semibold text-ink">{dec.action_type}</span>
                            <span className="text-[11px] text-ink-muted">
                              {dec.from_status || "new"} → {dec.to_status || dec.from_status} • rev{" "}
                              {dec.case_revision}
                            </span>
                          </div>
                          <p className="mt-0.5 text-ink-muted">{dec.summary}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}

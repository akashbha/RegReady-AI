import { Link } from "react-router-dom";
import { AssistantWelcome } from "@/components/AssistantWelcome";
import { CaseContextBar } from "@/components/CaseContextBar";
import { useRef, useState } from "react";
import { AlertTriangle, Check, Edit3, GitBranch, Loader2, RefreshCw, Volume2, XCircle } from "lucide-react";
import { AudioRecorderPanel } from "@/components/AudioRecorderPanel";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { useAppState } from "@/context/AppStateContext";

export function VoiceWorkspacePage() {
  const {
    selectedLanguage,
    languages,
    providerStatus,
    servicesHealth,
    backendReachable,
    activeCase,
    authToken,
    caseLoading,
    switchLanguage,
    runWorkflowVoiceTurn,
    runWorkflowTextTurn,
    resumeWorkflow,
    confirmCandidates,
    speakText,
    probeLiveProviders,
    workflowState,
    lastWorkflowStep,
    lastVoiceTurn,
    lastConfirmationTurn,
    lastSpokenAudioUrl,
    lastSpokenText,
  } = useAppState();

  const [textInput, setTextInput] = useState("");
  const [languageMode, setLanguageMode] = useState<string>("selected");
  const [synthesizeReply, setSynthesizeReply] = useState(true);
  const [editingCandidateId, setEditingCandidateId] = useState<string | null>(null);
  const [correctedDraft, setCorrectedDraft] = useState("");
  const [correctionNote, setCorrectionNote] = useState("");
  const abortControllerRef = useRef<AbortController | null>(null);
  const audioPlayerRef = useRef<HTMLAudioElement | null>(null);

  const activeLang = languages.find((l) => l.code === selectedLanguage);
  const speechSvc =
    providerStatus?.speech || servicesHealth?.services.find((s) => s.service_name === "speech");
  const llmSvc =
    providerStatus?.llm || servicesHealth?.services.find((s) => s.service_name === "llm");
  const isSpeechReady =
    speechSvc?.status !== undefined && speechSvc.status !== "unconfigured";

  const sttLanguage = languageMode === "auto" ? "unknown" : selectedLanguage;
  const checkpoint = workflowState?.checkpoint;
  const rulesChanged = checkpoint && checkpoint.ruleset_version !== workflowState?.ruleset_version;
  const historical = Boolean(activeCase && checkpoint && (
    checkpoint.stale ||
    checkpoint.case_id !== activeCase.case_id ||
    checkpoint.case_revision !== activeCase.case_revision ||
    rulesChanged
  ));
  const pending = (activeCase?.pending_candidates || []).filter(
    (c) => c.confirmation_state === "unconfirmed",
  );
  // Never send earlier suggestions to the legacy confirmation endpoint.
  const unconfirmedCandidates = pending.filter(
    (c) => !historical && c.source_case_revision === activeCase?.case_revision,
  );
  const outdatedCount = pending.length - unconfirmedCandidates.length;
  const confirmableGroup = unconfirmedCandidates.filter(
    (c) =>
      c.extraction_status !== "ambiguous_needs_clarification" &&
      c.normalized_value !== null,
  );
  const nextQuestion = activeCase?.latest_question_plan?.next_question ?? null;
  const latestTurn =
    (!historical && lastVoiceTurn?.turn_record) ||
    (activeCase?.conversation_turns.length
      ? activeCase.conversation_turns[activeCase.conversation_turns.length - 1]
      : null);

  const handleSubmitAudio = async (blob: Blob, filename: string, durationSec: number) => {
    abortControllerRef.current?.abort();
    const ctrl = new AbortController();
    abortControllerRef.current = ctrl;
    await runWorkflowVoiceTurn({
      audioBlob: blob,
      filename,
      languageCode: sttLanguage,
      durationSeconds: durationSec,
      synthesizeReply,
      signal: ctrl.signal,
    });
  };

  const handleSubmitText = async () => {
    if (!textInput.trim()) return;
    const res = await runWorkflowTextTurn({
      text: textInput.trim(),
      languageCode: selectedLanguage,
      synthesizeReply,
    });
    if (res) {
      setTextInput("");
    }
  };

  const canResumeCheckpoint = Boolean(
    workflowState?.has_checkpoint &&
      workflowState.checkpoint &&
      !workflowState.checkpoint.stale &&
      workflowState.checkpoint.workflow_status === "awaiting_confirmation",
  );

  const handleConfirmAction = async (payload: {
    items: Array<{
      candidate_id: string;
      action: "confirm" | "correct" | "reject";
      corrected_value?: unknown;
      correction_reason?: string | null;
    }>;
    presentedCandidateIds?: string[];
    synthesizeReply: boolean;
  }) => {
    if (historical || caseLoading) return;
    if (canResumeCheckpoint) {
      return resumeWorkflow(payload);
    }
    return confirmCandidates(payload);
  };

  const handleRepeatAudio = async () => {
    if (lastSpokenAudioUrl && audioPlayerRef.current) {
      audioPlayerRef.current.currentTime = 0;
      void audioPlayerRef.current.play().catch(() => {});
      return;
    }
    if (lastSpokenText) {
      await speakText(lastSpokenText, selectedLanguage);
    }
  };

  const statusBadgeVariant = (status?: string) => {
    if (status === "reachable" || status === "configured") return "satisfied" as const;
    if (status === "failing") return "danger" as const;
    return "warning" as const;
  };

  return (
    <div className="space-y-6">
      <div className="rr-tools">
        <h1>Voice workspace</h1>
            <div className="flex flex-wrap gap-1.5">
              {["en-IN", "hi-IN", "kn-IN"].map((code) => {
                const label =
                  code === "en-IN" ? "English" : code === "hi-IN" ? "हिन्दी (Hindi)" : "ಕನ್ನಡ (Kannada)";
                return (
                  <Button
                    key={code}
                    type="button"
                    size="sm" aria-pressed={selectedLanguage === code}
                    variant={selectedLanguage === code ? "default" : "outline"}
                    onClick={() => void switchLanguage(code)}
                  >
                    {label}
                  </Button>
                );
              })}
            </div>
      </div>
      {!activeCase ? (
        <>
          <AssistantWelcome language={selectedLanguage} signedIn={!!authToken} />
          {!authToken && <CaseContextBar />}
        </>
      ) : (
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle>Tell me about your business</CardTitle>
              {workflowState?.has_checkpoint && workflowState.checkpoint && (
                <Badge
                  variant={historical ? "neutral" : "satisfied"}
                  data-testid="lg-checkpoint-badge"
                >
                  <GitBranch className="mr-1 h-3 w-3" />
                  {historical ? "Assessment updated" : `Session: ${workflowState.checkpoint.workflow_status}`}
                </Badge>
              )}
          </div>
          <CardDescription>
            Active language:{" "}
            {activeLang
              ? `${activeLang.display_name} (${activeLang.native_name})`
              : selectedLanguage}
            . Switch languages mid-session without losing confirmed facts.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
            <div className="flex flex-wrap items-center gap-3 text-xs text-ink">
              <label className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  id="detect-language" checked={languageMode === "auto"}
                  onChange={(e) => setLanguageMode(e.target.checked ? "auto" : "selected")}
                />
                <span>Auto-detect language</span>
              </label>
              <label className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  id="read-reply" checked={synthesizeReply}
                  onChange={(e) => setSynthesizeReply(e.target.checked)}
                />
                <span>Read replies aloud</span>
              </label>
            </div>
            <AudioRecorderPanel
              disabled={!isSpeechReady}
              isUploading={caseLoading}
              maxDurationSeconds={providerStatus?.max_audio_duration_seconds || 30}
              selectedLanguage={sttLanguage}
              onSubmitAudio={handleSubmitAudio}
              onCancelInFlight={() => abortControllerRef.current?.abort()}
            />

          {rulesChanged && (
            <Alert variant="warning">
              The rules have changed since this conversation.{" "}
              <Link to="/pathway" className="underline">Review requirements</Link> and
              select “Re-run full evaluation” if you haven’t already.
            </Alert>
          )}
          {activeCase && ((historical && !rulesChanged) || outdatedCount > 0) && (
            <Alert variant={outdatedCount ? "warning" : "neutral"} data-testid="assessment-update">
              {outdatedCount
                ? "Earlier suggestions can no longer be confirmed. Speak or type any details you still want to add."
                : "Your assessment has changed since this conversation. To update it, tell us only what changed."}
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="ml-2"
                onClick={() => document.getElementById("transcript-draft")?.focus()}
              >
                Type an update
              </Button>
            </Alert>
          )}

          {/* Text fallback */}
          {activeCase && (
            <div className="space-y-2 border-t border-hairline pt-4">
              <div className="flex items-center justify-between">
                <label htmlFor="transcript-draft" className="text-sm font-semibold text-ink">
                  Or type your business details
                </label>
                <span className="font-mono text-xs text-ink-muted">{selectedLanguage}</span>
              </div>
              <Textarea
                id="transcript-draft"
                value={textInput}
                onChange={(e) => setTextInput(e.target.value)}
                placeholder="Example: Our manufacturing unit turnover is 42 lakh and we have 8 workers."
              />
              <div className="flex flex-wrap justify-end gap-2">
                <Button
                  type="button"
                  disabled={caseLoading || !textInput.trim()}
                  onClick={() => void handleSubmitText()}
                >
                  {caseLoading && <Loader2 className="h-4 w-4 animate-spin" />}
                  <span>Extract candidate facts</span>
                </Button>
              </div>
            </div>
          )}
        </CardContent>
      </Card>
      )}

      {/* Spoken Response & Repeat Playback */}
      {!historical && (lastSpokenText ||
        lastVoiceTurn?.tts_status === "failed" ||
        lastConfirmationTurn?.tts_status === "failed" ||
        lastWorkflowStep?.tts_status === "failed" ||
        Boolean(lastWorkflowStep?.recoverable_error) ||
        Boolean(workflowState?.checkpoint?.recoverable_error)) && (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <CardTitle>Assistant response & speech playback</CardTitle>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={!lastSpokenText || caseLoading}
                onClick={() => void handleRepeatAudio()}
              >
                <Volume2 className="h-4 w-4" />
                <span>Repeat response</span>
              </Button>
            </div>
          </CardHeader>
          <CardContent className="space-y-3">
            {(lastWorkflowStep?.recoverable_error || workflowState?.checkpoint?.recoverable_error) && (
              <Alert variant="warning" data-testid="workflow-recoverable-alert">
                {lastWorkflowStep?.recoverable_error || workflowState?.checkpoint?.recoverable_error}
              </Alert>
            )}
            {lastSpokenText && <p className="text-sm text-ink">{lastSpokenText}</p>}
            {(lastVoiceTurn?.tts_status === "failed" ||
              lastConfirmationTurn?.tts_status === "failed" ||
              lastWorkflowStep?.tts_status === "failed") && (
              <Alert variant="warning">
                Speech playback failed (
                {lastVoiceTurn?.tts_error ||
                  lastConfirmationTurn?.tts_error ||
                  lastWorkflowStep?.tts_error}
                ); text response and any confirmed case updates were preserved safely.
              </Alert>
            )}
            {lastSpokenAudioUrl && (
              <audio ref={audioPlayerRef} controls src={lastSpokenAudioUrl} className="w-full" />
            )}
          </CardContent>
        </Card>
      )}

      {/* Real Transcript Display */}
      {latestTurn && (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <CardTitle>Latest transcript record</CardTitle>
              <div className="flex flex-wrap gap-1.5">
                <Badge variant="neutral" className="font-mono">
                  {latestTurn.provider_model}
                </Badge>
                {latestTurn.detected_language && (
                  <Badge variant="satisfied" className="font-mono">
                    Detected: {latestTurn.detected_language}
                  </Badge>
                )}
                <Badge variant="neutral" className="font-mono">
                  {latestTurn.channel === "text"
                    ? "Typed input"
                    : `${latestTurn.processing_latency_ms} ms`}
                </Badge>
              </div>
            </div>
          </CardHeader>
          <CardContent className="space-y-2 text-sm">
            <p className="rounded-md border border-hairline bg-ivory p-3 font-medium text-ink">
              {latestTurn.raw_transcription}
            </p>
            {latestTurn.provider_request_id && (
              <p className="font-mono text-xs text-ink-muted">
                Provider request ID: {latestTurn.provider_request_id}
              </p>
            )}
          </CardContent>
        </Card>
      )}

      {/* Candidate Fact Cards requiring explicit confirmation */}
      {activeCase && (!outdatedCount || unconfirmedCandidates.length > 0) && (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle>
                  Pending candidate facts ({unconfirmedCandidates.length})
                </CardTitle>
                <CardDescription>
                  Extracted candidates never update regulatory pathways until explicitly confirmed or
                  corrected below.
                </CardDescription>
              </div>
              {confirmableGroup.length > 1 && (
                <Button
                  type="button"
                  size="sm"
                  disabled={caseLoading}
                  onClick={() =>
                    void handleConfirmAction({
                      items: confirmableGroup.map((c) => ({
                        candidate_id: c.candidate_id,
                        action: "confirm",
                      })),
                      presentedCandidateIds: confirmableGroup.map((c) => c.candidate_id),
                      synthesizeReply,
                    })
                  }
                >
                  Confirm all {confirmableGroup.length} presented values
                </Button>
              )}
            </div>
          </CardHeader>
          <CardContent className="space-y-3">
            {unconfirmedCandidates.length === 0 ? (
              <p className="text-sm text-ink-muted">
                No unconfirmed candidate facts pending.
              </p>
            ) : (
              unconfirmedCandidates.map((cand) => {
                const isAmbiguous =
                  cand.extraction_status === "ambiguous_needs_clarification" ||
                  cand.normalized_value === null;
                const isEditing = editingCandidateId === cand.candidate_id;

                return (
                  <div
                    key={cand.candidate_id}
                    className="rounded-lg border border-hairline bg-ivory p-4 space-y-3"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div>
                        <p className="font-mono text-sm font-semibold text-forest">
                          {cand.field_id}
                        </p>
                        <p className="mt-0.5 text-sm text-ink">
                          Extracted:{" "}
                          <span className="font-mono font-semibold">
                            {cand.normalized_value !== null
                              ? `${String(cand.normalized_value)}${cand.units ? ` ${cand.units}` : ""}`
                              : "Clarification needed"}
                          </span>{" "}
                          <span className="text-xs text-ink-muted">
                            (raw: &ldquo;{cand.raw_extracted_value}&rdquo;)
                          </span>
                        </p>
                        <p className="mt-1 text-xs text-ink-muted">
                          Transcript span: &ldquo;{cand.transcript_evidence_span}&rdquo;
                        </p>
                        {cand.clarification_reason && (
                          <p className="mt-1 text-xs font-medium text-[#8C4F0E]">
                            {cand.clarification_reason}
                          </p>
                        )}
                      </div>
                      <Badge variant={isAmbiguous ? "warning" : "neutral"}>
                        {cand.extraction_status}
                      </Badge>
                    </div>

                    {isEditing ? (
                      <div className="space-y-2 border-t border-hairline pt-3">
                        <div className="grid gap-2 sm:grid-cols-2">
                          <input
                            type="text"
                            aria-label={`Corrected value for ${cand.field_id}`}
                            value={correctedDraft}
                            onChange={(e) => setCorrectedDraft(e.target.value)}
                            placeholder="Exact corrected value"
                            className="min-h-[40px] rounded-md border border-hairline bg-paper px-3 text-sm text-ink"
                          />
                          <input
                            type="text"
                            aria-label="Correction note"
                            value={correctionNote}
                            onChange={(e) => setCorrectionNote(e.target.value)}
                            placeholder="Reason for correction"
                            className="min-h-[40px] rounded-md border border-hairline bg-paper px-3 text-sm text-ink"
                          />
                        </div>
                        <div className="flex flex-wrap gap-2">
                          <Button
                            type="button"
                            size="sm"
                            disabled={caseLoading || !correctedDraft.trim()}
                            onClick={async () => {
                              const ok = await handleConfirmAction({
                                items: [
                                  {
                                    candidate_id: cand.candidate_id,
                                    action: "correct",
                                    corrected_value: correctedDraft.trim(),
                                    correction_reason: correctionNote.trim() || null,
                                  },
                                ],
                                synthesizeReply,
                              });
                              if (ok) {
                                setEditingCandidateId(null);
                                setCorrectedDraft("");
                                setCorrectionNote("");
                              }
                            }}
                          >
                            Save corrected value
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            variant="ghost"
                            onClick={() => setEditingCandidateId(null)}
                          >
                            Cancel edit
                          </Button>
                        </div>
                      </div>
                    ) : (
                      <div className="flex flex-wrap gap-2">
                        {!isAmbiguous && (
                          <Button
                            type="button"
                            size="sm"
                            disabled={caseLoading}
                            onClick={() =>
                              void handleConfirmAction({
                                items: [
                                  { candidate_id: cand.candidate_id, action: "confirm" },
                                ],
                                synthesizeReply,
                              })
                            }
                          >
                            <Check className="h-3.5 w-3.5" />
                            <span>Confirm value</span>
                          </Button>
                        )}
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          disabled={caseLoading}
                          onClick={() => {
                            setEditingCandidateId(cand.candidate_id);
                            setCorrectedDraft(
                              cand.normalized_value !== null ? String(cand.normalized_value) : "",
                            );
                          }}
                        >
                          <Edit3 className="h-3.5 w-3.5" />
                          <span>Edit & confirm</span>
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          disabled={caseLoading}
                          onClick={() =>
                            void handleConfirmAction({
                              items: [{ candidate_id: cand.candidate_id, action: "reject" }],
                              synthesizeReply: false,
                            })
                          }
                        >
                          <XCircle className="h-3.5 w-3.5" />
                          <span>Reject</span>
                        </Button>
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </CardContent>
        </Card>
      )}

      {/* Next Minimum Question / Escalation prompt */}
      {activeCase && (
        <Card>
          <CardHeader>
            <CardTitle>Minimum Question Engine next step</CardTitle>
          </CardHeader>
          <CardContent>
            {nextQuestion?.requires_human_escalation ? (
              <Alert variant="danger">
                <div className="flex items-start gap-2">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                  <div>
                    <p className="font-semibold">Human clarification required (AuthorityBridge)</p>
                    <p className="mt-1 text-xs">
                      {nextQuestion.escalation_reason || nextQuestion.prompt_text}
                    </p>
                  </div>
                </div>
              </Alert>
            ) : nextQuestion?.fact_key ? (
              <div className="rounded-md border border-hairline bg-ivory p-3.5 text-sm">
                <span className="font-mono text-xs font-semibold text-forest">
                  {nextQuestion.fact_key}
                </span>
                <p className="mt-1 font-medium text-ink">{nextQuestion.prompt_text}</p>
              </div>
            ) : (
              <Alert variant="satisfied">
                All required business facts for the active pathway are answered.
              </Alert>
            )}
          </CardContent>
        </Card>
      )}

      <details className="rr-diagnostics">
        <summary>Technical details</summary>
        <div className="my-3 flex flex-wrap items-center gap-2">
          {servicesHealth && <span>{servicesHealth.services.filter(item => item.status === "unconfigured").length} external services unconfigured</span>}
              <Badge variant={statusBadgeVariant(speechSvc?.status)}>
                Speech: {speechSvc?.status || "checking"}
              </Badge>
              <Badge variant={statusBadgeVariant(llmSvc?.status)}>
                LLM: {llmSvc?.status || "checking"}
              </Badge>
        </div>
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>Transparent backend service state</CardTitle>
              <CardDescription>
                Distinguishes unconfigured, configured-unverified, live reachable, and failing
                providers.
              </CardDescription>
            </div>
            {authToken && (
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={caseLoading}
                onClick={() => void probeLiveProviders()}
              >
                <RefreshCw className="h-3.5 w-3.5" />
                <span>Verify live providers</span>
              </Button>
            )}
          </div>
        </CardHeader>
        <CardContent>
          {backendReachable && (providerStatus || servicesHealth) ? (
            <ul className="divide-y divide-hairline">
              {(providerStatus
                ? [
                    providerStatus.supabase_platform,
                    providerStatus.supabase_auth_jwt,
                    providerStatus.speech,
                    providerStatus.llm,
                  ]
                : servicesHealth!.services
              ).map((svc) => (
                <li
                  key={svc.service_name}
                  className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div>
                    <p className="text-sm font-semibold text-ink">
                      {svc.service_name}{" "}
                      <span className="font-mono text-xs font-normal text-ink-muted">
                        ({svc.provider}
                        {svc.model ? ` · ${svc.model}` : ""})
                      </span>
                    </p>
                    <p className="text-xs text-ink-muted">{svc.detail}</p>
                  </div>
                  <Badge variant={statusBadgeVariant(svc.status)}>{svc.status}</Badge>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-ink-muted">
              Waiting for backend connection on{" "}
              <span className="font-mono">/api/v1/health/providers</span>.
            </p>
          )}
        </CardContent>
      </Card>
      </details>
    </div>
  );
}

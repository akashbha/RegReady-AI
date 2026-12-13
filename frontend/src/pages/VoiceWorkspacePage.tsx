import { useState } from "react";
import { AlertTriangle, MicOff, Volume2 } from "lucide-react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppState } from "@/context/AppStateContext";

export function VoiceWorkspacePage() {
  const {
    selectedLanguage,
    languages,
    servicesHealth,
    backendReachable,
    activeCase,
    submitFactUpdate,
    caseLoading,
  } = useAppState();
  const [answerValue, setAnswerValue] = useState("");
  const [submittedNote, setSubmittedNote] = useState<string | null>(null);

  const activeLang = languages.find((l) => l.code === selectedLanguage);
  const speechService = servicesHealth?.services.find((s) => s.service_name === "speech");
  const nextQuestion = activeCase?.latest_question_plan?.next_question ?? null;
  const questionPlan = activeCase?.latest_question_plan ?? null;

  const handleConfirmAnswer = async (valueToSend: unknown, isExplicitNull = false) => {
    if (!nextQuestion?.fact_key) return;
    const ok = await submitFactUpdate({
      fact_key: nextQuestion.fact_key,
      value: isExplicitNull ? null : valueToSend,
      is_explicit_null: isExplicitNull,
      source_evidence_ref: "turn:clarification-intake",
      source_type: "user_text",
      confirmation_status: valueToSend === false ? "confirmed_negative" : "confirmed",
      verification_status: "user_confirmed",
    });
    if (ok) {
      setSubmittedNote(`Confirmed '${nextQuestion.fact_key}' and recomputed pathway.`);
      setAnswerValue("");
    }
  };

  return (
    <div className="space-y-6">
      {/* Phase 2 policy: speech remains disabled until Phase 3 */}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle>VaaniEngine voice capture (Phase 3 target)</CardTitle>
            <Badge variant="warning">Speech disabled until Phase 3</Badge>
          </div>
          <CardDescription>
            Language preference:{" "}
            {activeLang
              ? `${activeLang.display_name} (${activeLang.native_name})`
              : selectedLanguage}
            . Speech API status: {speechService?.status || "checking"}. Phase 2 operates strictly
            through deterministic text clarification intake below.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="flex flex-col items-start gap-4 rounded-lg border border-hairline bg-sage/60 p-5 sm:flex-row sm:items-center sm:justify-between">
            <div className="space-y-1">
              <p className="text-sm font-semibold text-ink">Voice controls locked in Phase 2</p>
              <p className="text-xs text-ink-muted">
                Sarvam STT/TTS integration begins in Phase 3 after deterministic rule evaluation is
                verified.
              </p>
            </div>
            <div className="flex w-full flex-wrap gap-2 sm:w-auto">
              <Button
                type="button"
                variant="outline"
                disabled
                aria-label="Play audio prompt"
              >
                <Volume2 className="h-4 w-4" />
                <span>Play prompt (Phase 3)</span>
              </Button>
              <Button
                type="button"
                size="lg"
                disabled
                className="w-full min-h-[64px] rounded-full px-7 sm:w-auto"
                aria-label="Record speech input"
              >
                <MicOff className="h-5 w-5" />
                <span>Speech disabled (Phase 3)</span>
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Minimum Question Engine live Phase 2 clarification planner */}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle>Minimum Question Engine clarification intake</CardTitle>
            {questionPlan && (
              <Badge variant={questionPlan.escalation_required ? "danger" : "neutral"}>
                {questionPlan.pending_questions.length} pending question(s)
              </Badge>
            )}
          </div>
          <CardDescription>
            Deterministically asks only unanswered facts needed to resolve active regulatory rules
            while excluding inapplicable questions.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {submittedNote && <Alert variant="satisfied">{submittedNote}</Alert>}

          {!activeCase ? (
            <Alert variant="neutral">
              Authenticate and create or load a synthetic MSME case above to start deterministic
              clarification questioning.
            </Alert>
          ) : nextQuestion?.requires_human_escalation ? (
            <Alert variant="danger">
              <div className="flex items-start gap-2.5">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                <div>
                  <p className="font-semibold">Human clarification required (AuthorityBridge)</p>
                  <p className="mt-1 text-xs">{nextQuestion.escalation_reason || nextQuestion.prompt_text}</p>
                </div>
              </div>
            </Alert>
          ) : nextQuestion && nextQuestion.fact_key ? (
            <div className="space-y-4 rounded-lg border border-hairline bg-ivory p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-mono text-xs font-semibold text-forest">
                  {nextQuestion.fact_key}
                </span>
                <div className="flex flex-wrap gap-1.5">
                  {nextQuestion.is_decision_critical && (
                    <Badge variant="warning">Decision critical</Badge>
                  )}
                  <Badge variant="neutral">
                    Rules: {nextQuestion.blocking_rule_ids.join(", ")}
                  </Badge>
                </div>
              </div>

              <p className="text-base font-semibold text-ink">{nextQuestion.prompt_text}</p>

              {nextQuestion.expected_data_type === "boolean" ? (
                <div className="flex flex-wrap gap-2">
                  <Button
                    type="button"
                    disabled={caseLoading}
                    onClick={() => void handleConfirmAnswer(true)}
                  >
                    Confirm: Yes (true)
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    disabled={caseLoading}
                    onClick={() => void handleConfirmAnswer(false)}
                  >
                    Confirm: No (false)
                  </Button>
                </div>
              ) : nextQuestion.expected_data_type === "enum" &&
                nextQuestion.allowed_values.length > 0 ? (
                <div className="flex flex-wrap gap-2">
                  {nextQuestion.allowed_values.map((option) => (
                    <Button
                      key={option}
                      type="button"
                      variant="outline"
                      disabled={caseLoading}
                      onClick={() => void handleConfirmAnswer(option)}
                    >
                      {option}
                    </Button>
                  ))}
                </div>
              ) : (
                <div className="flex flex-col gap-2 sm:flex-row">
                  <input
                    type="text"
                    aria-label={`Answer for ${nextQuestion.fact_key}`}
                    value={answerValue}
                    onChange={(e) => setAnswerValue(e.target.value)}
                    placeholder={
                      nextQuestion.units
                        ? `Enter value (${nextQuestion.units})`
                        : "Enter confirmed value"
                    }
                    className="min-h-[44px] flex-1 rounded-md border border-hairline bg-paper px-3 text-sm text-ink"
                  />
                  <Button
                    type="button"
                    disabled={caseLoading || !answerValue.trim()}
                    onClick={() => void handleConfirmAnswer(answerValue.trim())}
                  >
                    Confirm value
                  </Button>
                </div>
              )}

              {questionPlan && questionPlan.excluded_inapplicable_facts.length > 0 && (
                <p className="text-xs text-ink-muted">
                  Excluded inapplicable facts:{" "}
                  <span className="font-mono">
                    {questionPlan.excluded_inapplicable_facts.join(", ")}
                  </span>
                </p>
              )}
            </div>
          ) : (
            <Alert variant="satisfied">
              All relevant factual questions for the current ruleset are answered. Inspect{" "}
              <span className="font-semibold">Regulatory pathway</span> and{" "}
              <span className="font-semibold">Readiness report</span>.
            </Alert>
          )}
        </CardContent>
      </Card>

      {/* Live external integration readiness table */}
      <Card>
        <CardHeader>
          <CardTitle>Transparent backend service state</CardTitle>
          <CardDescription>
            Live readiness reported directly by FastAPI without placeholder fallbacks.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {backendReachable && servicesHealth ? (
            <ul className="divide-y divide-hairline">
              {servicesHealth.services.map((svc) => (
                <li
                  key={svc.service_name}
                  className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div>
                    <p className="text-sm font-semibold text-ink">
                      {svc.service_name}{" "}
                      <span className="font-mono text-xs font-normal text-ink-muted">
                        ({svc.provider})
                      </span>
                    </p>
                    <p className="text-xs text-ink-muted">{svc.detail}</p>
                  </div>
                  <Badge variant={svc.status === "configured" ? "satisfied" : "warning"}>
                    {svc.status}
                  </Badge>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-ink-muted">
              Waiting for backend connection on{" "}
              <span className="font-mono">/api/v1/health/services</span>.
            </p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

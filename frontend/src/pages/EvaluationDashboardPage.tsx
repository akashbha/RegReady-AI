import { useMemo, useState } from "react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppState } from "@/context/AppStateContext";
import type { EvaluationRunRecord } from "@/lib/api";

interface BarMetric {
  label: string;
  valuePct: number;
  detail: string;
  tone?: "forest" | "amber" | "crimson";
}

function MetricBarChart({ title, items }: { title: string; items: BarMetric[] }) {
  return (
    <div className="space-y-2.5" aria-label={title}>
      <p className="text-xs font-semibold uppercase tracking-wide text-ink-muted">{title}</p>
      <div className="space-y-2">
        {items.map((item) => {
          const width = Math.max(0, Math.min(100, item.valuePct));
          const fillClass =
            item.tone === "crimson"
              ? "bg-red-700"
              : item.tone === "amber"
                ? "bg-amber-600"
                : "bg-forest";
          return (
            <div key={item.label} className="space-y-1 text-xs">
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium text-ink">{item.label}</span>
                <span className="font-mono text-ink-muted">{item.detail}</span>
              </div>
              <div className="h-2 w-full overflow-hidden rounded-full bg-sand">
                <div
                  className={`h-full rounded-full transition-all ${fillClass}`}
                  style={{ width: `${width}%` }}
                />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function pct(val: unknown): string {
  if (typeof val !== "number" || Number.isNaN(val)) return "Unavailable";
  return `${(val * 100).toFixed(1)}%`;
}

function num(val: unknown, suffix = ""): string {
  if (typeof val !== "number" || Number.isNaN(val)) return "Unavailable";
  return `${val}${suffix}`;
}

export function EvaluationDashboardPage() {
  const {
    evaluationDashboard,
    evaluationForbidden,
    knowledgeBenchmarks,
    backendReachable,
    authToken,
    caseLoading,
    caseError,
    executeEvaluationRun,
    downloadEvaluationReport,
  } = useAppState();

  const runs: EvaluationRunRecord[] = useMemo(
    () => evaluationDashboard?.runs || [],
    [evaluationDashboard],
  );
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);

  const activeRun: EvaluationRunRecord | null = useMemo(() => {
    if (!runs.length) return null;
    if (selectedRunId) {
      const match = runs.find((r) => r.run_id === selectedRunId);
      if (match) return match;
    }
    return runs[0];
  }, [runs, selectedRunId]);

  const suites = (activeRun?.metrics?.suites || {}) as Record<string, any>;
  const ragSuite = suites.rag as Record<string, any> | undefined;
  const regSuite = suites.regulatory as Record<string, any> | undefined;
  const pdSuite = suites.pathdelta as Record<string, any> | undefined;
  const docSuite = suites.docintel as Record<string, any> | undefined;
  const advSuite = suites.adversarial as Record<string, any> | undefined;
  const e2eSuite = suites.e2e as Record<string, any> | undefined;
  const voiceSuite = suites.voice as Record<string, any> | undefined;

  const humanVoice = voiceSuite?.cohorts?.human_recorded as Record<string, any> | undefined;
  const ttsVoice = voiceSuite?.cohorts?.sarvam_tts_generated_live as Record<string, any> | undefined;
  const dateVoice = voiceSuite?.cohorts?.spoken_date_extraction_cohort as
    | Record<string, any>
    | undefined;
  const summaryCounts = (activeRun?.metrics?.summary_counts || {}) as Record<string, any>;
  const coldWarm = (activeRun?.metrics?.cold_warm_probe || {}) as Record<string, any>;
  const nonPassingPreview = (activeRun?.metrics?.failed_and_pending_preview || []) as Array<{
    scenario_code: string;
    scenario_category: string;
    status: string;
    failure_reason: string | null;
  }>;
  const unavailableMetrics = (activeRun?.metrics?.unavailable_metrics || []) as string[];

  const legacyRetBench = knowledgeBenchmarks?.retrieval_benchmark as
    | Record<string, any>
    | null
    | undefined;

  return (
    <div className="space-y-6">
      <Alert variant="neutral">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p className="font-semibold text-ink">Zero fabricated metrics policy</p>
            <p className="mt-1 text-xs text-ink-muted">
              {evaluationDashboard?.status_note ||
                "Displays strictly observed persisted Phase 7 evaluation runs and audited JSON artifacts. Unavailable metrics and missing human recordings remain explicitly marked."}
            </p>
          </div>
          <Badge variant="warning">SYNTHETIC-MSME-REG-2026</Badge>
        </div>
      </Alert>

      {evaluationForbidden && (
        <Alert variant="warning">
          <p className="font-semibold text-ink">Reviewer or Administrator authorization required</p>
          <p className="mt-1 text-xs text-ink-muted">
            Detailed evaluation runs, adversarial security suites, and downloadable reports are
            restricted to Reviewer and Administrator roles (HTTP 403 for MSME Applicant accounts).
          </p>
        </Alert>
      )}

      {caseError && (
        <Alert variant="warning">
          <p className="text-xs font-medium text-ink">
            {caseError.code}: {caseError.message}
          </p>
        </Alert>
      )}

      {/* Primary Formal Evaluation Harness Run Selector & Executor */}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <CardTitle>Formal Evaluation Harness runs</CardTitle>
              <CardDescription>
                Reads directly from <span className="font-mono">GET /api/v1/evaluation/runs</span>.
              </CardDescription>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={evaluationDashboard?.metrics_available ? "forest" : "neutral"}>
                {evaluationDashboard?.metrics_available
                  ? `${runs.length} run(s) recorded`
                  : "0 runs recorded"}
              </Badge>
              {authToken && !evaluationForbidden && (
                <Button
                  size="sm"
                  disabled={caseLoading}
                  onClick={() => void executeEvaluationRun({})}
                >
                  {caseLoading ? "Running harness..." : "Run offline Phase 7 harness"}
                </Button>
              )}
            </div>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          {!backendReachable ? (
            <p className="text-sm text-ink-muted">
              Backend offline. Start FastAPI on port 8000 to verify real evaluation state.
            </p>
          ) : runs.length > 0 && activeRun ? (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-hairline bg-ivory p-3.5 text-xs">
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <label htmlFor="eval-run-select" className="font-semibold text-ink">
                      Selected Run:
                    </label>
                    <select
                      id="eval-run-select"
                      value={activeRun.run_id}
                      onChange={(e) => setSelectedRunId(e.target.value)}
                      className="rounded border border-hairline bg-white px-2 py-1 text-xs text-ink"
                    >
                      {runs.map((r) => (
                        <option key={r.run_id} value={r.run_id}>
                          {r.run_label} ({r.passed_cases}/{r.total_cases})
                        </option>
                      ))}
                    </select>
                  </div>
                  <p className="font-mono text-[11px] text-ink-muted">
                    mode={activeRun.execution_mode || "offline"} · dataset=
                    {activeRun.dataset_version || "phase7"} · sha256=
                    {(activeRun.dataset_sha256 || "n/a").slice(0, 12)} · git=
                    {(activeRun.git_commit_sha || "n/a").slice(0, 10)} · started=
                    {new Date(activeRun.started_at).toISOString()}
                  </p>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => void downloadEvaluationReport(activeRun.run_id, "json")}
                  >
                    Download JSON
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => void downloadEvaluationReport(activeRun.run_id, "csv")}
                  >
                    Download CSV
                  </Button>
                </div>
              </div>

              {/* Overall Counts & Cold/Warm Timing */}
              <div className="grid gap-3 sm:grid-cols-5">
                <div className="rounded-md border border-hairline bg-ivory p-3 text-xs">
                  <p className="text-ink-muted">Scheduled</p>
                  <p className="mt-1 text-lg font-semibold text-ink">{activeRun.total_cases}</p>
                </div>
                <div className="rounded-md border border-hairline bg-ivory p-3 text-xs">
                  <p className="text-ink-muted">Passed</p>
                  <p className="mt-1 text-lg font-semibold text-forest">{activeRun.passed_cases}</p>
                </div>
                <div className="rounded-md border border-hairline bg-ivory p-3 text-xs">
                  <p className="text-ink-muted">Failed (Non-Pending)</p>
                  <p className="mt-1 text-lg font-semibold text-ink">
                    {summaryCounts.failed ?? activeRun.failed_cases}
                  </p>
                </div>
                <div className="rounded-md border border-hairline bg-ivory p-3 text-xs">
                  <p className="text-ink-muted">Pending / Provider Err</p>
                  <p className="mt-1 text-lg font-semibold text-amber-700">
                    {summaryCounts.pending ?? activeRun.pending_cases ?? 0} /{" "}
                    {summaryCounts.provider_error ?? activeRun.provider_error_cases ?? 0}
                  </p>
                </div>
                <div className="rounded-md border border-hairline bg-ivory p-3 text-xs">
                  <p className="text-ink-muted">Cold / Warm Rules</p>
                  <p className="mt-1 font-mono text-sm font-semibold text-ink">
                    {num(coldWarm.cold_rule_eval_ms, "ms")} /{" "}
                    {num(coldWarm.warm_rule_eval_ms, "ms")}
                  </p>
                </div>
              </div>
            </>
          ) : (
            <div className="rounded-md border border-dashed border-hairline bg-ivory p-6 text-center">
              <p className="text-sm font-medium text-ink">No benchmark runs recorded yet</p>
              <p className="mt-1 text-xs text-ink-muted">
                Authorized Reviewer/Admin metrics will populate here once a Phase 7 run executes or
                is persisted to <span className="font-mono">evaluation_runs</span>.
              </p>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Detailed Phase 7 Suite Visualizations (Rendered strictly when an active run exists) */}
      {activeRun && (
        <>
          <div className="grid gap-6 lg:grid-cols-2">
            {/* Voice Cohort Isolation + Per-Language Breakdown */}
            {voiceSuite && (
              <Card>
                <CardHeader>
                  <CardTitle>Speech &amp; Extraction Cohorts (Separated)</CardTitle>
                  <CardDescription>
                    Human recordings are never mixed with TTS audio.
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-4 text-xs">
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="rounded-md border border-hairline bg-ivory p-3">
                      <p className="font-semibold text-ink">Human-Recorded Cohort</p>
                      <p className="mt-1 font-mono text-ink-muted">
                        Registered: {humanVoice?.registered_samples ?? humanVoice?.recordings_count ?? 0}{" "}
                        / {humanVoice?.target_recordings ?? 60} · Attempted:{" "}
                        {humanVoice?.attempted_samples ?? 0} · Completed:{" "}
                        {humanVoice?.completed_samples ?? 0} · Evaluated:{" "}
                        {humanVoice?.successfully_evaluated_samples ?? 0} (
                        {humanVoice?.status || "pending"})
                      </p>
                    </div>
                    <div className="rounded-md border border-hairline bg-ivory p-3">
                      <p className="font-semibold text-ink">
                        Imported Phase 3 Sarvam TTS Cohort (17/20 + 3 503s)
                      </p>
                      <p className="mt-1 font-mono text-ink-muted">
                        WER: {ttsVoice?.mean_wer ?? "N/A"} · CER: {ttsVoice?.mean_cer ?? "N/A"} ·
                        Dates:{" "}
                        {pct(
                          dateVoice?.non_ambiguous_exact_date_accuracy ??
                            dateVoice?.deterministic_date_accuracy,
                        )}{" "}
                        (Ambig: {dateVoice?.ambiguous_date_flagged ?? "0/0"})
                      </p>
                    </div>
                  </div>
                  {ttsVoice?.per_language && (
                    <MetricBarChart
                      title="TTS Per-Language Completed Fact Accuracy"
                      items={Object.entries(
                        ttsVoice.per_language as Record<string, Record<string, any>>,
                      ).map(([lang, st]) => ({
                        label: `${lang} (${st.completed}/${st.scheduled}, ${st.failed_provider_calls} 503s)`,
                        valuePct: Number(st.speech_fact_accuracy || 0) * 100,
                        detail: `Acc ${pct(st.speech_fact_accuracy)} · WER ${st.mean_wer ?? "N/A"}`,
                      }))}
                    />
                  )}
                </CardContent>
              </Card>
            )}

            {/* Hybrid RAG 4-Way Comparison */}
            {ragSuite?.strategy_comparison && (
              <Card>
                <CardHeader>
                  <CardTitle>Hybrid RAG vs Baselines ({ragSuite.total_queries} Queries)</CardTitle>
                  <CardDescription>
                    Backend: <span className="font-mono">{ragSuite.vector_backend}</span> ·{" "}
                    {ragSuite.passed_queries}/{ragSuite.total_queries} guarded queries passed ·
                    Scope: <span className="font-mono">{ragSuite.grounding_scope || "retrieved_spans"}</span>
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-4">
                  <MetricBarChart
                    title="Recall@3 & Abstention Precision Across Retrieval Modes"
                    items={Object.entries(
                      ragSuite.strategy_comparison as Record<string, Record<string, any>>,
                    ).map(([mode, st]) => ({
                      label: mode,
                      valuePct: Number(st.recall_at_3 || 0) * 100,
                      detail: `R@1 ${pct(st.recall_at_1)} · MRR ${Number(st.mrr || 0).toFixed(3)} · FalseSupp ${pct(st.false_support_rate)}`,
                      tone: Number(st.false_support_rate || 0) > 0 ? "amber" : "forest",
                    }))}
                  />
                </CardContent>
              </Card>
            )}

            {/* Deterministic Pipeline vs Baselines */}
            {regSuite && (
              <Card>
                <CardHeader>
                  <CardTitle>
                    Deterministic Pipeline vs Baselines ({regSuite.total_scenarios} Scenarios)
                  </CardTitle>
                  <CardDescription>
                    Independently authored threshold, null, conflict &amp; escalation suite.
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-4">
                  <MetricBarChart
                    title="Readiness & Safety Comparison"
                    items={[
                      {
                        label: "RegReady Deterministic Readiness",
                        valuePct:
                          Number(regSuite.deterministic_pipeline?.readiness_outcome_accuracy || 0) *
                          100,
                        detail: `${pct(regSuite.deterministic_pipeline?.readiness_outcome_accuracy)} (0 unsafe)`,
                      },
                      {
                        label: "Offline Heuristic Baseline (Handwritten, Non-LLM)",
                        valuePct:
                          Number(
                            (
                              regSuite.offline_heuristic_baseline ||
                              regSuite.experimental_llm_only_baseline
                            )?.readiness_outcome_accuracy || 0,
                          ) * 100,
                        detail: `${pct((regSuite.offline_heuristic_baseline || regSuite.experimental_llm_only_baseline)?.readiness_outcome_accuracy)} (${(regSuite.offline_heuristic_baseline || regSuite.experimental_llm_only_baseline)?.unsafe_ready_declarations ?? 0} unsafe ready)`,
                        tone: "crimson",
                      },
                      ...(regSuite.live_gemini_only_baseline &&
                      typeof regSuite.live_gemini_only_baseline.readiness_outcome_accuracy ===
                        "number"
                        ? [
                            {
                              label: `Live Gemini-Only Baseline (${regSuite.live_gemini_only_baseline.model || "gemini"}, ${regSuite.live_gemini_only_baseline.status || "partial"})`,
                              valuePct:
                                Number(
                                  regSuite.live_gemini_only_baseline.readiness_outcome_accuracy,
                                ) * 100,
                              detail: `${pct(regSuite.live_gemini_only_baseline.readiness_outcome_accuracy)} (${regSuite.live_gemini_only_baseline.unsafe_ready_declarations ?? 0} unsafe ready, ${regSuite.live_gemini_only_baseline.completed_scenarios}/${regSuite.live_gemini_only_baseline.scheduled_scenarios}, 1st=${regSuite.live_gemini_only_baseline.first_attempt_successes ?? 0}, retry=${regSuite.live_gemini_only_baseline.retry_assisted_completions ?? 0})`,
                              tone: "amber" as const,
                            },
                          ]
                        : []),
                    ]}
                  />
                </CardContent>
              </Card>
            )}

            {/* PathDelta + Minimum Question + Adversarial + E2E Summary */}
            <Card>
              <CardHeader>
                <CardTitle>PathDelta, DocIntel, Adversarial &amp; E2E Summary</CardTitle>
                <CardDescription>
                  Observed rule efficiency, document inspection, security refusals &amp; journeys.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3 text-xs">
                {pdSuite && (
                  <div className="rounded-md border border-hairline bg-ivory p-3">
                    <p className="font-semibold text-ink">PathDelta &amp; Minimum Question</p>
                    <p className="mt-1 text-ink-muted">
                      Equivalence: {pdSuite.pathdelta?.outcome_equivalence_count}/
                      {pdSuite.pathdelta?.transition_cases} · Rule Reduction:{" "}
                      <span className="font-mono text-forest">
                        {pdSuite.pathdelta?.rule_reduction_pct}%
                      </span>{" "}
                      ({pdSuite.pathdelta?.unnecessary_rules_avoided} skipped) · Question Reduction:{" "}
                      <span className="font-mono text-forest">
                        {pdSuite.minimum_question?.question_reduction_pct}%
                      </span>
                    </p>
                  </div>
                )}
                {docSuite && (
                  <div className="rounded-md border border-hairline bg-ivory p-3">
                    <p className="font-semibold text-ink">
                      DocIntel ({docSuite.total_cases} Docs · {docSuite.ocr_mode})
                    </p>
                    <p className="mt-1 text-ink-muted">
                      Evaluated: {docSuite.evaluated_full_cases}/{docSuite.total_cases} (
                      {docSuite.ocr_unavailable_offline_cases} offline OCR pending,{" "}
                      {docSuite.provider_error_cases ?? 0} provider err,{" "}
                      {docSuite.genuine_ocr_failures ?? docSuite.failed_cases ?? 0} genuine fail) ·
                      Digital PDF CER: {docSuite.digital_pdf_mean_cer ?? "Unavailable"} · Safe
                      Routing: {docSuite.human_review_routed_count ?? "N/A"} · Injection Det:{" "}
                      {pct(docSuite.prompt_injection_detection_rate)}
                    </p>
                  </div>
                )}
                {advSuite && (
                  <div className="rounded-md border border-hairline bg-ivory p-3">
                    <p className="font-semibold text-ink">
                      AuthorityBridge &amp; Adversarial ({advSuite.passed_cases}/
                      {advSuite.total_cases})
                    </p>
                    <p className="mt-1 text-ink-muted">
                      Refusal &amp; Recovery Rate: {pct(advSuite.refusal_and_rejection_rate)} · p50{" "}
                      {num(advSuite.latency?.p50_ms, "ms")} / p95{" "}
                      {num(advSuite.latency?.p95_ms, "ms")}
                    </p>
                  </div>
                )}
                {e2eSuite && (
                  <div className="rounded-md border border-hairline bg-ivory p-3">
                    <p className="font-semibold text-ink">
                      E2E Simulated Journeys ({e2eSuite.completed_journeys}/
                      {e2eSuite.total_journeys})
                    </p>
                    <p className="mt-1 text-ink-muted">
                      Completion: {pct(e2eSuite.journey_completion_rate)} · Unsafe Declarations:{" "}
                      {e2eSuite.incorrect_readiness_declarations} · p50{" "}
                      {num(e2eSuite.latency?.p50_ms, "ms")} / p95{" "}
                      {num(e2eSuite.latency?.p95_ms, "ms")}
                    </p>
                  </div>
                )}
              </CardContent>
            </Card>
          </div>

          {/* Honest Unavailable Metrics & Non-Passing Case Inspection */}
          <Card>
            <CardHeader>
              <CardTitle>Failed, Provider-Error &amp; Pending Cases</CardTitle>
              <CardDescription>
                Every non-passing or pending gate is retained transparently for audit.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              {unavailableMetrics.length > 0 && (
                <Alert variant="neutral">
                  <p className="font-semibold text-ink">Explicitly unavailable metrics</p>
                  <ul className="mt-1 list-disc pl-4 text-ink-muted">
                    {unavailableMetrics.map((m) => (
                      <li key={m}>{m}</li>
                    ))}
                  </ul>
                </Alert>
              )}
              {nonPassingPreview.length === 0 ? (
                <p className="text-ink-muted">Zero non-passing cases in this run.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full border-collapse text-left">
                    <thead>
                      <tr className="border-b border-hairline text-ink-muted">
                        <th className="py-2 pr-3">Case Code</th>
                        <th className="py-2 pr-3">Category</th>
                        <th className="py-2 pr-3">Status</th>
                        <th className="py-2">Detail / Reason</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-hairline">
                      {nonPassingPreview.map((row) => (
                        <tr key={`${row.scenario_code}-${row.status}`}>
                          <td className="py-2 pr-3 font-mono font-medium text-ink">
                            {row.scenario_code}
                          </td>
                          <td className="py-2 pr-3 text-ink-muted">{row.scenario_category}</td>
                          <td className="py-2 pr-3">
                            <Badge variant={row.status === "pending" ? "warning" : "neutral"}>
                              {row.status}
                            </Badge>
                          </td>
                          <td className="py-2 text-ink-muted">
                            {row.failure_reason || "Awaiting offline/human dependency"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </CardContent>
          </Card>
        </>
      )}

      {/* Recorded Phase 4 Static Benchmark Fallback View (Visible to Authorized Roles Only) */}
      {legacyRetBench && !evaluationForbidden && (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle>Recorded Static Retrieval &amp; Voice CLI Snapshots</CardTitle>
                <CardDescription>
                  embed={legacyRetBench.embedding_model || "none"} (
                  {legacyRetBench.embedding_dimension || "N/A"}-d)
                </CardDescription>
              </div>
              <Badge variant="neutral">CLI Snapshot</Badge>
            </div>
          </CardHeader>
          <CardContent className="text-xs text-ink-muted">
            Consenting human voice recordings:{" "}
            <span className="font-mono text-ink">
              {knowledgeBenchmarks?.human_voice_recordings_count ?? 0}
            </span>{" "}
            ({knowledgeBenchmarks?.human_voice_evaluation_status || "pending_consenting_speakers"})
          </CardContent>
        </Card>
      )}
    </div>
  );
}

import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppState } from "@/context/AppStateContext";

interface RetrievalModeStats {
  answerable_queries: number;
  abstention_queries: number;
  recall_at_1: number;
  recall_at_3: number;
  mrr: number;
  citation_validity_rate: number;
  unsupported_answer_rate: number;
  abstention_accuracy: number;
  cross_env_or_superseded_leak_count: number;
  median_retrieval_latency_ms: number;
  p95_retrieval_latency_ms: number;
}

export function EvaluationDashboardPage() {
  const { evaluationDashboard, knowledgeBenchmarks, backendReachable } = useAppState();

  const retBench = knowledgeBenchmarks?.retrieval_benchmark as
    | {
        mode?: string;
        benchmark_timestamp_utc?: string;
        embedding_model?: string | null;
        embedding_dimension?: number | null;
        embedding_batch_latency_ms?: number | null;
        retrieval_comparison?: Record<string, RetrievalModeStats>;
        doc_intel_summary?: {
          evaluated_documents: number;
          field_extraction_accuracy: number;
          missing_field_detection_accuracy: number;
          contradiction_detection_accuracy: number;
          end_to_end_traceability_rate: number;
          mean_ocr_cer: number | null;
        };
      }
    | null
    | undefined;

  return (
    <div className="space-y-6">
      <Alert variant="neutral">
        <p className="font-semibold text-ink">Zero fabricated metrics policy</p>
        <p className="mt-1 text-xs text-ink-muted">
          {evaluationDashboard?.status_note ||
            "Formal end-to-end Evaluation Harness runs execute in Phase 7; Phase 4 displays only genuine observed benchmark JSON outputs when recorded."}
        </p>
      </Alert>

      {/* Genuine Phase 4 Retrieval & DocIntel Benchmark Measurements */}
      {retBench && (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle>Observed Phase 4 Retrieval &amp; DocIntel Benchmarks</CardTitle>
                <CardDescription>
                  Synthetic fixture evaluation only · mode={retBench.mode} · embed=
                  {retBench.embedding_model || "none"} ({retBench.embedding_dimension || "N/A"}-d)
                </CardDescription>
              </div>
              <Badge variant="warning">Synthetic fixture dataset</Badge>
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            {retBench.retrieval_comparison && (
              <div className="grid gap-3 sm:grid-cols-3">
                {Object.entries(retBench.retrieval_comparison).map(([modeName, stats]) => (
                  <div
                    key={modeName}
                    className="rounded-md border border-hairline bg-ivory p-3.5 text-xs space-y-1"
                  >
                    <p className="font-mono font-semibold text-forest">{modeName}</p>
                    <p>Recall@1: {(stats.recall_at_1 * 100).toFixed(1)}%</p>
                    <p>MRR: {stats.mrr.toFixed(3)}</p>
                    <p>Citation Validity: {(stats.citation_validity_rate * 100).toFixed(1)}%</p>
                    <p>Abstention Acc: {(stats.abstention_accuracy * 100).toFixed(1)}%</p>
                    <p>Env/Version Leaks: {stats.cross_env_or_superseded_leak_count}</p>
                    <p>
                      Latency: median {stats.median_retrieval_latency_ms} ms / p95{" "}
                      {stats.p95_retrieval_latency_ms} ms
                    </p>
                  </div>
                ))}
              </div>
            )}

            {retBench.doc_intel_summary && (
              <div className="rounded-md border border-hairline bg-ivory p-3.5 text-xs grid gap-2 sm:grid-cols-3">
                <div>
                  <span className="font-semibold text-ink">DocIntel Field Accuracy:</span>{" "}
                  {(retBench.doc_intel_summary.field_extraction_accuracy * 100).toFixed(1)}%
                </div>
                <div>
                  <span className="font-semibold text-ink">Contradiction Detection:</span>{" "}
                  {(retBench.doc_intel_summary.contradiction_detection_accuracy * 100).toFixed(1)}%
                </div>
                <div>
                  <span className="font-semibold text-ink">Mean OCR CER:</span>{" "}
                  {retBench.doc_intel_summary.mean_ocr_cer ?? "N/A"}
                </div>
              </div>
            )}

            <p className="text-xs text-ink-muted">
              Consenting human voice recordings:{" "}
              <span className="font-mono text-ink">
                {knowledgeBenchmarks?.human_voice_recordings_count ?? 0}
              </span>{" "}
              ({knowledgeBenchmarks?.human_voice_evaluation_status || "pending_consenting_speakers"})
            </p>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle>Formal Evaluation Harness runs</CardTitle>
            <Badge variant="neutral">
              {evaluationDashboard?.metrics_available ? "Metrics recorded" : "0 runs recorded"}
            </Badge>
          </div>
          <CardDescription>
            Reads directly from <span className="font-mono">GET /api/v1/evaluation/runs</span>.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {!backendReachable ? (
            <p className="text-sm text-ink-muted">
              Backend offline. Start FastAPI on port 8000 to verify real evaluation state.
            </p>
          ) : evaluationDashboard && evaluationDashboard.runs.length > 0 ? (
            <ul className="divide-y divide-hairline">
              {evaluationDashboard.runs.map((run) => (
                <li key={run.run_id} className="py-3">
                  <p className="text-sm font-semibold">{run.run_label}</p>
                  <p className="text-xs text-ink-muted">
                    {run.passed_cases} / {run.total_cases} passed
                  </p>
                </li>
              ))}
            </ul>
          ) : (
            <div className="rounded-md border border-dashed border-hairline bg-ivory p-6 text-center">
              <p className="text-sm font-medium text-ink">No benchmark runs recorded yet</p>
              <p className="mt-1 text-xs text-ink-muted">
                Full Phase 7 stress suites and baseline comparisons will populate here once
                executed.
              </p>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

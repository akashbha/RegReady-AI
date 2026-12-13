import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppState } from "@/context/AppStateContext";

export function EvaluationDashboardPage() {
  const { evaluationDashboard, backendReachable } = useAppState();

  return (
    <div className="space-y-6">
      <Alert variant="neutral">
        <p className="font-semibold text-ink">Zero fabricated metrics policy</p>
        <p className="mt-1 text-xs text-ink-muted">
          {evaluationDashboard?.status_note ||
            "Evaluation metrics appear only after real Evaluation Harness benchmark suites run in Phase 7."}
        </p>
      </Alert>

      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle>Recorded evaluation runs</CardTitle>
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
                Accuracy, citation validity, latency, token usage, and failure reports will populate
                here once Phase 7 benchmark execution begins.
              </p>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

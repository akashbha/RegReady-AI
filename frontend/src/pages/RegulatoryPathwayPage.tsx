import { Link } from "react-router-dom";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppState } from "@/context/AppStateContext";

export function RegulatoryPathwayPage() {
  const { activeCase, evaluateActiveCase, caseLoading } = useAppState();

  if (!activeCase) {
    return (
      <Alert variant="neutral">
        Authenticate and select or load a synthetic MSME case above to inspect deterministic rule
        evaluation, the Requirement State Ledger, and EvidenceGraph provenance.
      </Alert>
    );
  }

  const evaluation = activeCase.latest_evaluation;
  const ledger = evaluation?.ledger_items || [];
  const explanations = activeCase.latest_evidence_graph?.explanations || [];
  const explanationByCode = Object.fromEntries(explanations.map((e) => [e.requirement_code, e]));

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>Evaluated synthetic pathway</CardTitle>
              <CardDescription>
                Journey <span className="font-mono">{activeCase.journey_id}</span> ·{" "}
                {evaluation
                  ? `Last execution (${evaluation.evaluation_mode}) at rev ${evaluation.case_revision}`
                  : "Not evaluated yet"}
              </CardDescription>
            </div>
            <div className="flex items-center gap-2">
              <Badge variant={activeCase.evaluated_pathway ? "satisfied" : "warning"}>
                {activeCase.evaluated_pathway || "PATHWAY_UNRESOLVED"}
              </Badge>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={caseLoading}
                onClick={() => void evaluateActiveCase()}
              >
                Re-run full evaluation
              </Button>
            </div>
          </div>
        </CardHeader>
      </Card>

      {/* Dual-axis Requirement State Ledger */}
      <Card>
        <CardHeader>
          <CardTitle>Regulatory State Ledger ({ledger.length} requirements)</CardTitle>
          <CardDescription>
            Applicability and fulfilment are evaluated independently so applicable obligations are
            never confused with satisfied evidence.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="space-y-3">
            {ledger.map((item) => {
              const exp = explanationByCode[item.requirement_code];
              return (
                <div
                  key={item.requirement_code}
                  className="rounded-lg border border-hairline bg-ivory p-4 space-y-2"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <p className="text-sm font-semibold text-ink">
                        <span className="font-mono text-xs text-forest">
                          {item.requirement_code}
                        </span>{" "}
                        {item.title}
                      </p>
                      <p className="mt-0.5 text-xs text-ink-muted">{item.rationale}</p>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      <Badge
                        variant={
                          item.applicability === "applicable"
                            ? "satisfied"
                            : item.applicability === "inapplicable"
                              ? "neutral"
                              : "warning"
                        }
                      >
                        Applicability: {item.applicability}
                      </Badge>
                      <Badge
                        variant={
                          item.fulfilment_status === "satisfied"
                            ? "satisfied"
                            : item.fulfilment_status === "unmet" ||
                                item.fulfilment_status === "conflicting"
                              ? "danger"
                              : item.fulfilment_status === "not_required"
                                ? "neutral"
                                : "warning"
                        }
                      >
                        Fulfilment: {item.fulfilment_status}
                      </Badge>
                    </div>
                  </div>

                  <div className="flex flex-wrap gap-3 text-xs text-ink-muted">
                    <span>
                      Source:{" "}
                      <Link
                        to="/sources"
                        className="font-mono text-forest underline underline-offset-2"
                      >
                        {item.source_reference} [{item.clause_reference}]
                      </Link>
                    </span>
                    <span>
                      Rule:{" "}
                      <span className="font-mono text-ink">
                        {item.rule_id}@{item.rule_version}
                      </span>
                    </span>
                    {exp && (
                      <span>
                        Evidence support:{" "}
                        <span
                          className={
                            exp.is_fully_supported
                              ? "font-semibold text-[#1A5E3E]"
                              : "font-semibold text-[#8C4F0E]"
                          }
                        >
                          {exp.is_fully_supported ? "Fully supported" : "Incomplete / unresolved"}
                        </span>
                      </span>
                    )}
                  </div>

                  {exp && exp.supporting_evidence_refs.length > 0 && (
                    <p className="font-mono text-xs text-ink-muted">
                      Evidence refs:{" "}
                      <Link to="/documents" className="text-forest underline underline-offset-2">
                        {exp.supporting_evidence_refs.join(", ")}
                      </Link>
                    </p>
                  )}

                  {exp && exp.unresolved_issues.length > 0 && (
                    <p className="text-xs text-[#992626]">
                      Unresolved issues: {exp.unresolved_issues.join(" | ")}
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        </CardContent>
      </Card>

      {/* EvidenceGraph summary */}
      {activeCase.latest_evidence_graph && (
        <Card>
          <CardHeader>
            <CardTitle>EvidenceGraph provenance snapshot</CardTitle>
            <CardDescription>
              Machine-readable graph links connecting fact versions, uploaded documents, source
              clauses, rule executions, and ledger decisions.
            </CardDescription>
          </CardHeader>
          <CardContent className="text-xs text-ink-muted space-y-2">
            <p>
              Graph size:{" "}
              <span className="font-mono text-ink">
                {activeCase.latest_evidence_graph.nodes.length} nodes
              </span>{" "}
              and{" "}
              <span className="font-mono text-ink">
                {activeCase.latest_evidence_graph.edges.length} directed edges
              </span>{" "}
              at revision {activeCase.latest_evidence_graph.case_revision}.
            </p>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

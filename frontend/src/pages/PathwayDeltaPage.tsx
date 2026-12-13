import { PhaseBoundaryNotice } from "@/components/PhaseBoundaryNotice";

export function PathwayDeltaPage() {
  return (
    <PhaseBoundaryNotice
      title="PathDelta Requirement Comparison"
      targetPhase="Phase 5"
      summary="Compares consecutive deterministic rule executions whenever a business fact changes."
      plannedCapabilities={[
        "Highlight added, removed, and status-changed regulatory requirements side-by-side.",
        "Automatically invalidate outdated readiness reports and mock application drafts.",
        "Record trigger fact version ID and delta summary inside path_deltas and audit_logs.",
      ]}
      guardrailNote="Draft invalidation prevents stale assessments from appearing valid after turnover, headcount, or activity edits."
    />
  );
}

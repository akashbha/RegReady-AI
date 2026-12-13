import { PhaseBoundaryNotice } from "@/components/PhaseBoundaryNotice";

export function EscalationPage() {
  return (
    <PhaseBoundaryNotice
      title="AuthorityBridge Mock Escalation"
      targetPhase="Phase 6"
      summary="Produces structured escalation packets when requirements are ambiguous, unmet, or conflicting."
      plannedCapabilities={[
        "Deterministic triggers for ambiguous clauses, conflicting evidence, unmet conditions, or prompt-injection detection.",
        "Package unresolved items, fact versions, and citations for Reviewer Workspace inspection.",
        "Prevent silent fallback guesses when official guidance does not clearly resolve a branch.",
      ]}
      guardrailNote="No live government authority endpoints are contacted; escalation stays strictly inside the prototype reviewer queue."
    />
  );
}

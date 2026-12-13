import { PhaseBoundaryNotice } from "@/components/PhaseBoundaryNotice";
import { Alert } from "@/components/ui/alert";

export function ReviewerWorkspacePage() {
  return (
    <div className="space-y-6">
      <Alert variant="warning">
        <p className="font-semibold">Role-restricted workspace (reviewer / admin only)</p>
        <p className="mt-1 text-xs">
          Backend endpoint <span className="font-mono">GET /api/v1/reviewer/queue</span> enforces
          Supabase JWT Bearer verification and rejects <span className="font-mono">msme_applicant</span>{" "}
          callers with HTTP 403 (or 503 when auth secret is unconfigured).
        </p>
      </Alert>

      <PhaseBoundaryNotice
        title="Human Reviewer Escalation Queue"
        targetPhase="Phase 6"
        summary="Allows authorized reviewers to inspect escalated cases, review conflicting evidence, and record audited resolutions."
        plannedCapabilities={[
          "Inspect EvidenceGraph links and raw vs. edited user transcripts for escalated cases.",
          "Approve clarification notes or return cases to the applicant with targeted questions.",
          "Record immutable reviewer decision entries in escalation_cases and audit_logs.",
        ]}
        guardrailNote="Supabase RLS policies deny applicant access to other users' cases and block reviewer queue modification by applicants."
      />
    </div>
  );
}

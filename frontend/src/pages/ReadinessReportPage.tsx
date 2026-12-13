import { PhaseBoundaryNotice } from "@/components/PhaseBoundaryNotice";
import { Alert } from "@/components/ui/alert";
import { useAppState } from "@/context/AppStateContext";

export function ReadinessReportPage() {
  const { manifest } = useAppState();
  const watermark = manifest?.watermark_text || "SYNTHETIC PROTOTYPE - NOT FOR OFFICIAL SUBMISSION";

  return (
    <div className="space-y-6">
      <Alert variant="danger">
        <p className="font-semibold">Non-submission watermark</p>
        <p className="mt-1 font-mono text-xs">{watermark}</p>
        <p className="mt-1 text-xs">
          RegReady AI never performs live government portal submissions and never issues official
          compliance certifications or eligibility approvals.
        </p>
      </Alert>

      <PhaseBoundaryNotice
        title="Readiness Report & Watermarked Mock Pack"
        targetPhase="Phase 5"
        summary="Generates source-grounded decision packs and watermarked mock application packets."
        plannedCapabilities={[
          "Compile confirmed business facts, EvidenceGraph links, and validated clause citations.",
          "Include explicit missing-evidence blockers whenever fulfilment is incomplete.",
          "Stamp every generated artifact with server-enforced watermark and disclaimer metadata.",
        ]}
        guardrailNote="Generated mock packs are automatically marked invalidated if underlying facts or rulesets change."
      />
    </div>
  );
}

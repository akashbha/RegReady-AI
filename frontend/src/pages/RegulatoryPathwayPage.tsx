import { PhaseBoundaryNotice } from "@/components/PhaseBoundaryNotice";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export function RegulatoryPathwayPage() {
  return (
    <div className="space-y-6">
      <PhaseBoundaryNotice
        title="Deterministic Regulatory State Ledger"
        targetPhase="Phase 2"
        summary="Evaluates reviewed Python rules over confirmed facts without LLM guesswork."
        plannedCapabilities={[
          "Evaluate applicability separately from fulfilment status across every requirement.",
          "Identify minimal unanswered facts via Minimum Question Engine when branches remain unresolved.",
          "Cite verified clause IDs from source_clauses for every requirement outcome.",
        ]}
        guardrailNote="Organizer-prescribed regulatory rules are pending confirmation; Phase 2 runs exclusively on labeled SYNTHETIC fixtures."
      />

      <Card>
        <CardHeader>
          <CardTitle>Dual-axis ledger schema</CardTitle>
          <CardDescription>
            Applicability and evidence fulfilment are stored independently to prevent misleading
            readiness claims.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4 sm:grid-cols-2">
          <div className="rounded-md border border-hairline bg-ivory p-4">
            <p className="text-sm font-semibold text-ink">Applicability states</p>
            <div className="mt-2.5 flex flex-wrap gap-2">
              <Badge variant="satisfied">applicable</Badge>
              <Badge variant="warning">conditional</Badge>
              <Badge variant="neutral">inapplicable</Badge>
              <Badge variant="danger">unresolved</Badge>
            </div>
          </div>
          <div className="rounded-md border border-hairline bg-ivory p-4">
            <p className="text-sm font-semibold text-ink">Fulfilment states</p>
            <div className="mt-2.5 flex flex-wrap gap-2">
              <Badge variant="neutral">not_started</Badge>
              <Badge variant="warning">missing_evidence</Badge>
              <Badge variant="danger">conflicting_evidence</Badge>
              <Badge variant="satisfied">satisfied</Badge>
              <Badge variant="danger">escalated</Badge>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

import { PhaseBoundaryNotice } from "@/components/PhaseBoundaryNotice";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

const VERIFICATION_STATES = [
  { state: "extracted_candidate", variant: "warning" as const, note: "Proposed by speech/LLM; not yet trusted by rules engine." },
  { state: "user_confirmed", variant: "satisfied" as const, note: "Explicitly verified by MSME user after transcript review." },
  { state: "document_supported", variant: "satisfied" as const, note: "Corroborated by an extracted supporting document." },
  { state: "conflicting", variant: "danger" as const, note: "Contradicts an earlier confirmed fact or uploaded document." },
  { state: "superseded", variant: "neutral" as const, note: "Preserved in version history after a newer value replaced it." },
];

export function BusinessFactsPage() {
  return (
    <div className="space-y-6">
      <PhaseBoundaryNotice
        title="Business Context Manager"
        targetPhase="Phase 2 & Phase 3"
        summary="Tracks immutable fact versions, verification states, evidence links, and contradictions."
        plannedCapabilities={[
          "Immutable versioned storage in business_fact_versions with provenance links to turn or document ID.",
          "Decision-critical gate blocking unconfirmed numeric or threshold facts from entering rules evaluation.",
          "Automated contradiction flagging when voice input conflicts with uploaded document fields.",
        ]}
        guardrailNote="Fictional business profiles are only introduced as explicitly labeled synthetic test cases in Phase 2."
      />

      <Card>
        <CardHeader>
          <CardTitle>Fact verification lifecycle</CardTitle>
          <CardDescription>
            Every captured attribute carries one of the database-enforced verification statuses below.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <ul className="divide-y divide-hairline">
            {VERIFICATION_STATES.map((item) => (
              <li
                key={item.state}
                className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between"
              >
                <span className="font-mono text-xs font-medium text-ink">{item.state}</span>
                <div className="flex flex-wrap items-center gap-3">
                  <span className="text-xs text-ink-muted">{item.note}</span>
                  <Badge variant={item.variant}>{item.state}</Badge>
                </div>
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
    </div>
  );
}

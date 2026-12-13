import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppState } from "@/context/AppStateContext";

export function EscalationPage() {
  const { activeCase } = useAppState();

  if (!activeCase) {
    return (
      <Alert variant="neutral">
        Authenticate and select a synthetic MSME case above to inspect AuthorityBridge escalation
        triggers (such as ambiguous clause SYN-CL-07).
      </Alert>
    );
  }

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle>AuthorityBridge escalation packets ({activeCase.escalations.length})</CardTitle>
          <CardDescription>
            Deterministic escalations triggered when regulatory ambiguity or unresolved conflicts
            cannot be settled by additional applicant questions.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {activeCase.escalations.length === 0 ? (
            <p className="text-sm text-ink-muted">
              No human escalation triggered for {activeCase.case_code}. Load{" "}
              <span className="font-mono">SCN-05-AMBIGUOUS-CONDITION</span> to inspect an ambiguous
              clause escalation.
            </p>
          ) : (
            <ul className="space-y-3">
              {activeCase.escalations.map((esc, idx) => (
                <li
                  key={`${esc.trigger_reason}-${idx}`}
                  className="rounded-lg border border-[#EABABA] bg-[#FCEEEE] p-4 space-y-2"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <Badge variant="danger">{esc.trigger_reason}</Badge>
                    <Badge variant="neutral">{esc.status}</Badge>
                  </div>
                  <p className="text-sm font-medium text-[#7D1D1D]">{esc.summary}</p>
                  {esc.unresolved_items.length > 0 && (
                    <p className="font-mono text-xs text-[#7D1D1D]">
                      Unresolved requirements: {esc.unresolved_items.join(", ")}
                    </p>
                  )}
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

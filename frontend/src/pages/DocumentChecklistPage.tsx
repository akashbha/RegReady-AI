import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppState } from "@/context/AppStateContext";

export function DocumentChecklistPage() {
  const { activeCase } = useAppState();

  if (!activeCase) {
    return (
      <Alert variant="neutral">
        Authenticate and select a synthetic MSME case above to view its personalized document
        checklist derived from applicable regulatory rules.
      </Alert>
    );
  }

  const ledger = activeCase.latest_evaluation?.ledger_items || [];
  const docRequirements = ledger.filter((item) => item.required_evidence_types.length > 0);
  const applicableDocs = docRequirements.filter((item) => item.applicability !== "inapplicable");
  const excludedDocs = docRequirements.filter((item) => item.applicability === "inapplicable");

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle>Applicable supporting document checklist ({applicableDocs.length})</CardTitle>
          <CardDescription>
            Derived deterministically from {activeCase.case_code} (rev {activeCase.case_revision}).
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {applicableDocs.length === 0 ? (
            <p className="text-sm text-ink-muted">
              No supporting documents are currently applicable for the active facts.
            </p>
          ) : (
            applicableDocs.map((item) => (
              <div
                key={item.requirement_code}
                className="flex flex-col gap-2 rounded-lg border border-hairline bg-ivory p-4 sm:flex-row sm:items-center sm:justify-between"
              >
                <div>
                  <p className="text-sm font-semibold text-ink">
                    <span className="font-mono text-xs text-forest">{item.requirement_code}</span>{" "}
                    {item.title}
                  </p>
                  <p className="mt-1 font-mono text-xs text-ink-muted">
                    Required types: {item.required_evidence_types.join(", ")}
                  </p>
                  {item.missing_evidence_types.length > 0 && (
                    <p className="mt-0.5 text-xs text-[#992626]">
                      Missing: {item.missing_evidence_types.join(", ")}
                    </p>
                  )}
                </div>
                <div className="flex gap-1.5">
                  <Badge variant="neutral">{item.applicability}</Badge>
                  <Badge
                    variant={
                      item.fulfilment_status === "satisfied"
                        ? "satisfied"
                        : item.fulfilment_status === "conflicting"
                          ? "danger"
                          : "warning"
                    }
                  >
                    {item.fulfilment_status}
                  </Badge>
                </div>
              </div>
            ))
          )}
        </CardContent>
      </Card>

      {excludedDocs.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Excluded inapplicable document rules ({excludedDocs.length})</CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="space-y-1.5 text-xs text-ink-muted">
              {excludedDocs.map((item) => (
                <li key={item.requirement_code}>
                  <span className="font-mono text-ink">{item.requirement_code}</span> — {item.title}{" "}
                  (inapplicable / not required)
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

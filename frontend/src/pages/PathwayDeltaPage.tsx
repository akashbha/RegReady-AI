import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppState } from "@/context/AppStateContext";

export function PathwayDeltaPage() {
  const { activeCase } = useAppState();

  if (!activeCase) {
    return (
      <Alert variant="neutral">
        Authenticate and select a synthetic MSME case above to inspect before-and-after PathDelta
        comparisons and stale draft invalidation history.
      </Alert>
    );
  }

  const deltas = [...activeCase.delta_history].reverse();

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle>PathDelta change log ({deltas.length} transitions)</CardTitle>
          <CardDescription>
            Shows affected vs. preserved rule IDs, requirement diffs, and automatically invalidated
            readiness drafts whenever facts or evidence change.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {deltas.length === 0 ? (
            <p className="text-sm text-ink-muted">
              Only the initial evaluation exists so far. Update or correct a business fact in{" "}
              <span className="font-semibold">Business facts</span> to observe incremental PathDelta
              recomputation.
            </p>
          ) : (
            deltas.map((delta) => (
              <div
                key={delta.delta_id}
                className="rounded-lg border border-hairline bg-ivory p-4 space-y-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="text-sm font-semibold text-ink">{delta.trigger_reason}</p>
                    <p className="font-mono text-xs text-ink-muted">
                      Pathway: {delta.previous_pathway || "NONE"} → {delta.new_pathway || "NONE"}
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {delta.pathway_changed && <Badge variant="warning">Pathway changed</Badge>}
                    {delta.invalidated_pack_ids.length > 0 && (
                      <Badge variant="danger">
                        Invalidated {delta.invalidated_pack_ids.length} draft(s)
                      </Badge>
                    )}
                  </div>
                </div>

                <div className="grid gap-2 text-xs text-ink-muted sm:grid-cols-2">
                  <p>
                    Recomputed rules:{" "}
                    <span className="font-mono text-ink">
                      {delta.affected_rule_ids.join(", ") || "none"}
                    </span>
                  </p>
                  <p>
                    Preserved rules:{" "}
                    <span className="font-mono text-ink">
                      {delta.preserved_rule_ids.join(", ") || "none"}
                    </span>
                  </p>
                </div>

                {delta.changes.length === 0 ? (
                  <p className="text-xs text-ink-muted">
                    No requirement status transitions triggered by this update.
                  </p>
                ) : (
                  <ul className="divide-y divide-hairline rounded-md border border-hairline bg-paper px-3">
                    {delta.changes.map((chg) => (
                      <li
                        key={`${chg.requirement_code}-${chg.change_type}`}
                        className="flex flex-wrap items-center justify-between gap-2 py-2 text-xs"
                      >
                        <span className="font-mono font-semibold text-ink">
                          {chg.requirement_code} ({chg.change_type})
                        </span>
                        <span className="font-mono text-ink-muted">
                          {chg.previous_state || "none"} → {chg.new_state || "none"}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ))
          )}
        </CardContent>
      </Card>
    </div>
  );
}

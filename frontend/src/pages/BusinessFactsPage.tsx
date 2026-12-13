import { useState } from "react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppState } from "@/context/AppStateContext";

const FACT_OPTIONS = [
  "enterprise_sector",
  "annual_turnover_inr",
  "employee_count",
  "premises_ownership_type",
  "in_prohibited_heritage_zone",
  "uses_hazardous_solvents",
  "uses_automated_machinery",
  "prior_provisional_code",
];

export function BusinessFactsPage() {
  const { activeCase, rulesetSummary, submitFactUpdate, caseLoading } = useAppState();
  const [factKey, setFactKey] = useState("annual_turnover_inr");
  const [factValue, setFactValue] = useState("");
  const [isExplicitNull, setIsExplicitNull] = useState(false);
  const [correctionReason, setCorrectionReason] = useState("");
  const [recordAsConflict, setRecordAsConflict] = useState(false);

  const schemaKeys = rulesetSummary ? Object.keys(rulesetSummary.fact_schemas) : FACT_OPTIONS;
  const selectedSchema = rulesetSummary?.fact_schemas[factKey];

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeCase) return;

    let parsedValue: unknown = factValue.trim();
    if (isExplicitNull) {
      parsedValue = null;
    } else if (selectedSchema?.data_type === "boolean") {
      parsedValue = factValue.trim().toLowerCase() === "true";
    } else if (selectedSchema?.data_type === "integer") {
      parsedValue = Number.parseInt(factValue.trim(), 10);
    }

    const ok = await submitFactUpdate({
      fact_key: factKey,
      value: parsedValue,
      is_explicit_null: isExplicitNull,
      source_evidence_ref: recordAsConflict
        ? "doc:manual-conflict-check"
        : "turn:business-facts-editor",
      source_type: recordAsConflict ? "document" : "user_edit",
      confirmation_status:
        parsedValue === false ? "confirmed_negative" : "confirmed",
      verification_status: recordAsConflict ? "evidence_supported" : "user_confirmed",
      correction_reason: correctionReason.trim() || null,
      record_as_conflict_if_different: recordAsConflict,
    });
    if (ok) {
      setFactValue("");
      setCorrectionReason("");
      setIsExplicitNull(false);
    }
  };

  if (!activeCase) {
    return (
      <Alert variant="neutral">
        Authenticate and select or create a synthetic MSME case above to inspect and confirm
        business facts.
      </Alert>
    );
  }

  const factEntries = Object.values(activeCase.facts);

  return (
    <div className="space-y-6">
      {/* Add / Confirm / Correct form */}
      <Card>
        <CardHeader>
          <CardTitle>Confirm or correct business fact</CardTitle>
          <CardDescription>
            Every edit creates a new immutable version and triggers PathDelta dependency
            recomputation using optimistic revision{" "}
            <span className="font-mono">rev {activeCase.case_revision}</span>. User confirmation
            never promotes a fact to documentary <span className="font-mono">evidence_supported</span>.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="fact-key-select" className="block text-xs font-semibold text-ink">
                  Fact key
                </label>
                <select
                  id="fact-key-select"
                  value={factKey}
                  onChange={(e) => setFactKey(e.target.value)}
                  className="mt-1 min-h-[42px] w-full rounded-md border border-hairline bg-ivory px-3 text-sm text-ink"
                >
                  {schemaKeys.map((k) => (
                    <option key={k} value={k}>
                      {k}
                    </option>
                  ))}
                </select>
                {selectedSchema && (
                  <p className="mt-1 text-xs text-ink-muted">
                    Type: <span className="font-mono">{selectedSchema.data_type}</span>
                    {selectedSchema.units ? ` (${selectedSchema.units})` : ""}
                  </p>
                )}
              </div>

              <div>
                <label htmlFor="fact-value-input" className="block text-xs font-semibold text-ink">
                  Normalized value
                </label>
                {selectedSchema?.allowed_values && selectedSchema.allowed_values.length > 0 ? (
                  <select
                    id="fact-value-input"
                    disabled={isExplicitNull}
                    value={factValue}
                    onChange={(e) => setFactValue(e.target.value)}
                    className="mt-1 min-h-[42px] w-full rounded-md border border-hairline bg-ivory px-3 text-sm text-ink"
                  >
                    <option value="">Choose option...</option>
                    {selectedSchema.allowed_values.map((v) => (
                      <option key={v} value={v}>
                        {v}
                      </option>
                    ))}
                  </select>
                ) : selectedSchema?.data_type === "boolean" ? (
                  <select
                    id="fact-value-input"
                    disabled={isExplicitNull}
                    value={factValue}
                    onChange={(e) => setFactValue(e.target.value)}
                    className="mt-1 min-h-[42px] w-full rounded-md border border-hairline bg-ivory px-3 text-sm text-ink"
                  >
                    <option value="">Choose yes / no...</option>
                    <option value="true">true (Yes)</option>
                    <option value="false">false (No)</option>
                  </select>
                ) : (
                  <input
                    id="fact-value-input"
                    type="text"
                    disabled={isExplicitNull}
                    value={factValue}
                    onChange={(e) => setFactValue(e.target.value)}
                    placeholder={
                      selectedSchema?.data_type === "decimal_inr"
                        ? "e.g. 5500000.00"
                        : "Enter exact value"
                    }
                    className="mt-1 min-h-[42px] w-full rounded-md border border-hairline bg-ivory px-3 text-sm text-ink"
                  />
                )}
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="correction-reason" className="block text-xs font-semibold text-ink">
                  Correction or confirmation note (optional)
                </label>
                <input
                  id="correction-reason"
                  type="text"
                  value={correctionReason}
                  onChange={(e) => setCorrectionReason(e.target.value)}
                  placeholder="Why this value is confirmed or corrected"
                  className="mt-1 min-h-[40px] w-full rounded-md border border-hairline bg-ivory px-3 text-sm text-ink"
                />
              </div>
              <div className="flex flex-col justify-end gap-2 text-xs text-ink">
                <label className="inline-flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={isExplicitNull}
                    onChange={(e) => setIsExplicitNull(e.target.checked)}
                  />
                  <span>Explicit null / not applicable</span>
                </label>
                <label className="inline-flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={recordAsConflict}
                    onChange={(e) => setRecordAsConflict(e.target.checked)}
                  />
                  <span>Preserve as contradiction if different from active confirmed value</span>
                </label>
              </div>
            </div>

            <Button
              type="submit"
              disabled={caseLoading || (!isExplicitNull && !factValue.trim())}
            >
              Confirm fact and recompute pathway
            </Button>
          </form>
        </CardContent>
      </Card>

      {/* Immutable fact history */}
      <Card>
        <CardHeader>
          <CardTitle>Recorded business facts ({factEntries.length})</CardTitle>
          <CardDescription>
            Full version history and open contradictions for {activeCase.case_code}.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {factEntries.length === 0 ? (
            <p className="text-sm text-ink-muted">No business facts recorded for this case yet.</p>
          ) : (
            <div className="space-y-4">
              {factEntries.map((fact) => {
                const head =
                  fact.versions.find((v) => v.version_id === fact.current_version_id) ||
                  fact.versions[fact.versions.length - 1];
                return (
                  <div
                    key={fact.fact_id}
                    className="rounded-lg border border-hairline bg-ivory p-4 space-y-2.5"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <span className="font-mono text-sm font-semibold text-ink">
                          {fact.fact_key}
                        </span>
                        <span className="ml-2 font-mono text-xs text-ink-muted">
                          ({fact.data_type})
                        </span>
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {fact.is_decision_critical && (
                          <Badge variant="warning">Decision critical</Badge>
                        )}
                        <Badge
                          variant={
                            fact.verification_status === "conflicting"
                              ? "danger"
                              : fact.verification_status === "evidence_supported" ||
                                  fact.verification_status === "user_confirmed"
                                ? "satisfied"
                                : "neutral"
                          }
                        >
                          {fact.verification_status}
                        </Badge>
                      </div>
                    </div>

                    {head && (
                      <p className="text-sm text-ink">
                        Active value:{" "}
                        <span className="font-mono font-semibold">
                          {head.is_explicit_null
                            ? "NULL (explicitly declared absent)"
                            : String(head.normalized_value)}
                        </span>
                        {head.units ? ` ${head.units}` : ""} · confirmed as{" "}
                        <span className="font-mono text-xs">{head.confirmation_status}</span>
                      </p>
                    )}

                    {fact.open_contradictions.length > 0 && (
                      <Alert variant="danger">
                        {fact.open_contradictions.map((c) => (
                          <p key={c.contradiction_id} className="text-xs">
                            Contradiction ({c.resolution_status}): {c.conflict_description}
                          </p>
                        ))}
                      </Alert>
                    )}

                    <div className="border-t border-hairline pt-2">
                      <p className="text-xs font-semibold text-ink-muted">
                        Immutable version history ({fact.versions.length})
                      </p>
                      <ul className="mt-1 space-y-1 text-xs text-ink-muted">
                        {fact.versions.map((ver) => (
                          <li key={ver.version_id} className="font-mono">
                            v{ver.version_no}:{" "}
                            {ver.is_explicit_null ? "NULL" : JSON.stringify(ver.normalized_value)} |{" "}
                            {ver.verification_status} | src={ver.source_evidence_ref}
                            {ver.superseded_version_id ? " | supersedes prior" : ""}
                            {ver.correction_reason ? ` | note="${ver.correction_reason}"` : ""}
                          </li>
                        ))}
                      </ul>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

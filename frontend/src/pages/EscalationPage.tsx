import { Download, FileText } from "lucide-react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppState } from "@/context/AppStateContext";

export function EscalationPage() {
  const { activeCase, caseLoading, generateReadinessPdf, downloadReadinessPdf } = useAppState();

  if (!activeCase) {
    return (
      <Alert variant="neutral">
        Authenticate and select a synthetic MSME case above to inspect AuthorityBridge escalation
        triggers (such as ambiguous clause SYN-CL-07).
      </Alert>
    );
  }

  const currentPack =
    [...activeCase.packs].reverse().find((p) => p.status === "current") ||
    activeCase.packs[activeCase.packs.length - 1] ||
    null;

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>
                AuthorityBridge escalation packets ({activeCase.escalations.length})
              </CardTitle>
              <CardDescription>
                Deterministic escalations triggered when regulatory ambiguity or unresolved
                conflicts cannot be settled by additional applicant questions.
              </CardDescription>
            </div>
            {currentPack && activeCase.escalations.length > 0 && (
              <div className="flex flex-wrap gap-2">
                {currentPack.artifact ? (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={caseLoading}
                    onClick={() => void downloadReadinessPdf(currentPack.pack_id)}
                  >
                    <Download className="h-4 w-4" />
                    <span>Download Escalation PDF</span>
                  </Button>
                ) : (
                  <Button
                    type="button"
                    size="sm"
                    disabled={caseLoading}
                    onClick={() => void generateReadinessPdf(currentPack.pack_id)}
                  >
                    <FileText className="h-4 w-4" />
                    <span>Generate Escalation Summary PDF</span>
                  </Button>
                )}
              </div>
            )}
          </div>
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

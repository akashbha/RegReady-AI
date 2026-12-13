import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

interface PhaseBoundaryNoticeProps {
  title: string;
  targetPhase: string;
  summary: string;
  plannedCapabilities: string[];
  guardrailNote: string;
}

export function PhaseBoundaryNotice({
  title,
  targetPhase,
  summary,
  plannedCapabilities,
  guardrailNote,
}: PhaseBoundaryNoticeProps) {
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle>{title}</CardTitle>
          <Badge variant="warning">{targetPhase}</Badge>
        </div>
        <CardDescription>{summary}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <Alert variant="neutral">
          <p className="font-medium text-ink">Phase 1 baseline notice</p>
          <p className="mt-1 text-ink-muted">
            Interactive business case evaluation is intentionally held back until{" "}
            <span className="font-medium text-ink">{targetPhase}</span> so no synthetic placeholder
            actions pretend to execute rules or certifications.
          </p>
        </Alert>

        <div>
          <h3 className="text-sm font-semibold text-ink">Planned capabilities</h3>
          <ul className="mt-2 list-disc space-y-1.5 pl-5 text-sm text-ink-muted">
            {plannedCapabilities.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>

        <div className="rounded-md border border-hairline bg-ivory px-3.5 py-2.5 text-xs text-ink-muted">
          <span className="font-semibold text-ink">Governance boundary: </span>
          {guardrailNote}
        </div>
      </CardContent>
    </Card>
  );
}

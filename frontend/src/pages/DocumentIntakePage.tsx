import { PhaseBoundaryNotice } from "@/components/PhaseBoundaryNotice";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export function DocumentIntakePage() {
  return (
    <div className="space-y-6">
      <PhaseBoundaryNotice
        title="Private Document Intake & Extraction"
        targetPhase="Phase 4"
        summary="Uploads permitted synthetic/test documents into private Supabase Storage and extracts structured fields."
        plannedCapabilities={[
          "Server-side MIME allowlist, file magic-byte inspection, and 10 MB size cap.",
          "SHA-256 content checksum and isolated private bucket storage (msme-documents).",
          "Structured extraction reviewed against confirmed Business Context facts for contradictions.",
        ]}
        guardrailNote="Do not upload real personal PAN, Aadhaar, bank statements, or unredacted customer PII."
      />

      <Card>
        <CardHeader>
          <CardTitle>Enforced Phase 1 upload boundaries</CardTitle>
          <CardDescription>
            Database constraints and backend security validators already enforce these limits.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3 text-sm sm:grid-cols-3">
          <div className="rounded-md border border-hairline bg-ivory p-3.5">
            <p className="font-semibold text-ink">Allowed MIME types</p>
            <p className="mt-1 font-mono text-xs text-ink-muted">PDF, JPEG, PNG only</p>
          </div>
          <div className="rounded-md border border-hairline bg-ivory p-3.5">
            <p className="font-semibold text-ink">Maximum file size</p>
            <p className="mt-1 font-mono text-xs text-ink-muted">10 MB (10,485,760 bytes)</p>
          </div>
          <div className="rounded-md border border-hairline bg-ivory p-3.5">
            <p className="font-semibold text-ink">Storage visibility</p>
            <p className="mt-1 font-mono text-xs text-ink-muted">Private bucket + RLS</p>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

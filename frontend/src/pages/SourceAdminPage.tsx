import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppState } from "@/context/AppStateContext";

export function SourceAdminPage() {
  const { manifest, backendReachable } = useAppState();

  return (
    <div className="space-y-6">
      <Alert variant="warning">
        <p className="font-semibold">Organizer journey confirmation pending</p>
        <p className="mt-1 text-xs">
          Until EY Techathon 7.0 confirms the prescribed Indian MSME journey, official rules are not
          invented. Development uses explicitly flagged synthetic fixtures only.
        </p>
      </Alert>

      <Card>
        <CardHeader>
          <CardTitle>Regulatory source manifest</CardTitle>
          <CardDescription>
            Live manifest reported by <span className="font-mono">GET /api/v1/system/manifest</span>.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {backendReachable && manifest ? (
            <ul className="divide-y divide-hairline">
              {manifest.source_manifest.map((src) => (
                <li
                  key={src.source_code}
                  className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div>
                    <p className="font-mono text-xs font-semibold text-ink">{src.source_code}</p>
                    <p className="text-sm font-medium text-ink">{src.title}</p>
                    <p className="text-xs text-ink-muted">
                      Authority: {src.issuing_authority} (version {src.version_label})
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Badge variant={src.is_synthetic ? "warning" : "neutral"}>
                      {src.is_synthetic ? "Synthetic fixture" : "Official target"}
                    </Badge>
                    <Badge variant="neutral">{src.ingestion_status}</Badge>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-ink-muted">
              Connect the FastAPI backend to view the source manifest and module catalog.
            </p>
          )}
        </CardContent>
      </Card>

      {backendReachable && manifest && (
        <Card>
          <CardHeader>
            <CardTitle>Core module registry ({manifest.modules.length} modules)</CardTitle>
            <CardDescription>
              Bounded LangGraph nodes: {manifest.workflow_nodes.join(" -> ")}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="divide-y divide-hairline">
              {manifest.modules.map((mod) => (
                <li
                  key={mod.module_id}
                  className="flex flex-col gap-1.5 py-2.5 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div>
                    <p className="text-sm font-semibold text-ink">
                      <span className="font-mono text-xs text-ink-muted">{mod.module_id}</span>{" "}
                      {mod.name}
                    </p>
                    <p className="text-xs text-ink-muted">{mod.responsibility}</p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge variant="satisfied">{mod.phase1_state}</Badge>
                    <Badge variant="neutral">{mod.target_phase}</Badge>
                  </div>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

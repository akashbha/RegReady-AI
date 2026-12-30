import { useState } from "react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppState } from "@/context/AppStateContext";
import {
  regreadyApi,
  type KnowledgeQueryResponse,
  type SourceSupersedeResponse,
  type SourceWithClausesResponse,
} from "@/lib/api";

export function SourceAdminPage() {
  const {
    authToken,
    staffRole,
    manifest,
    backendReachable,
    rulesetSummary,
    sources,
    refreshSources,
    queryKnowledge,
    caseLoading,
    lastSpokenAudioUrl,
  } = useAppState();

  const [selectedSource, setSelectedSource] = useState<SourceWithClausesResponse | null>(null);
  const [sourceError, setSourceError] = useState<string | null>(null);
  const [canonicalBusy, setCanonicalBusy] = useState(false);
  const [canonicalMessage, setCanonicalMessage] = useState<string | null>(null);
  const canonicalSources = sources.filter(
    (source) => source.source_code === "SYNTHETIC-DOC-MANIFESTO-2026",
  );


  // Hybrid RAG & CitationGuard tester
  const [ragQuery, setRagQuery] = useState(
    "What is the turnover threshold for PATHWAY_MICRO_EXEMPT_FILING?",
  );
  const [ragMode, setRagMode] = useState<"hybrid" | "vector_only" | "keyword_only">("hybrid");
  const [speakAnswer, setSpeakAnswer] = useState(false);
  const [ragResult, setRagResult] = useState<KnowledgeQueryResponse | null>(null);

  // Reviewer/Admin source ingestion & supersede state
  const [newSourceCode, setNewSourceCode] = useState("SYNTHETIC-MSME-ADDENDUM");
  const [newTitle, setNewTitle] = useState("Synthetic Environmental Safety Addendum");
  const [newAuthority, setNewAuthority] = useState("RegReady Synthetic Fixture Board (NOT GOVT)");
  const [newVersion, setNewVersion] = useState("1.0.0-synthetic");
  const [newRawText, setNewRawText] = useState(
    "SYN-CL-08: Green Battery Exemption\nCondition: Units using solar battery backup under 50 kW require standard wiring declaration.",
  );
  const [supersedeVersion] = useState("2.0.0-synthetic");
  const [supersedeResult, setSupersedeResult] = useState<SourceSupersedeResponse | null>(null);

  const handleInspectSource = async (sourceId: string) => {
    if (!authToken) return;
    setSourceError(null);
    try {
      const detail = await regreadyApi.getSourceDetail(authToken, sourceId);
      setSelectedSource(detail);
    } catch (err) {
      setSourceError(err instanceof Error ? err.message : "Could not load source clauses.");
    }
  };

  const handleRegisterCanonicalManifest = async () => {
    if (!authToken || !staffRole || canonicalBusy) return;
    setSourceError(null);
    setCanonicalMessage(null);
    setCanonicalBusy(true);
    try {
      const result = await regreadyApi.registerCanonicalManifestDraft(authToken);
      setSelectedSource(result);
      await refreshSources();
      setCanonicalMessage(
        result.source.review_status === "draft"
          ? "Canonical draft registered. Inspect its clauses, then approve and activate separately."
          : `Existing canonical source loaded (${result.source.review_status}). No duplicate created.`,
      );
    } catch (err) {
      setSourceError(err instanceof Error ? err.message : "Could not register the canonical draft.");
    } finally {
      setCanonicalBusy(false);
    }
  };

  const handleRagSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!ragQuery.trim()) return;
    const res = await queryKnowledge({
      query: ragQuery.trim(),
      mode: ragMode,
      speakExplanation: speakAnswer,
    });
    if (res) {
      setRagResult(res);
    }
  };

  const handleIngestSource = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!authToken) return;
    setSourceError(null);
    try {
      const form = new FormData();
      form.append("source_code", newSourceCode.trim());
      form.append("title", newTitle.trim());
      form.append("issuing_authority", newAuthority.trim());
      form.append("version_label", newVersion.trim());
      form.append("raw_text", newRawText.trim());
      form.append("permitted_use", "synthetic_dev");
      form.append("is_synthetic", "true");
      const created = await regreadyApi.ingestSource(authToken, form);
      setSelectedSource(created);
      await refreshSources();
    } catch (err) {
      setSourceError(
        err instanceof Error ? err.message : "Reviewer/Admin role required to register sources.",
      );
    }
  };

  const handleReviewOrActivate = async (
    sourceId: string,
    op: "approve" | "reject" | "activate",
  ) => {
    if (!authToken) return;
    setSourceError(null);
    try {
      if (op === "activate") {
        await regreadyApi.activateSource(authToken, sourceId);
      } else {
        await regreadyApi.reviewSource(authToken, sourceId, {
          approve: op === "approve",
          review_notes: `Reviewer disposition: ${op}`,
        });
      }
      await refreshSources();
      await handleInspectSource(sourceId);
    } catch (err) {
      setSourceError(err instanceof Error ? err.message : "Source governance transition failed.");
    }
  };

  const handleSupersede = async (sourceId: string) => {
    if (!authToken) return;
    setSourceError(null);
    try {
      const form = new FormData();
      form.append("new_version_label", supersedeVersion);
      form.append(
        "new_raw_text",
        "SYN-CL-02: Annual Turnover Pathway Split (Updated)\nCondition: Units with annual turnover <= INR 4,500,000.00 require updated review.",
      );
      form.append("activate_new_source", "true");
      const res = await regreadyApi.supersedeSource(authToken, sourceId, form);
      setSupersedeResult(res);
      await refreshSources();
    } catch (err) {
      setSourceError(err instanceof Error ? err.message : "Could not supersede source.");
    }
  };

  return (
    <div className="space-y-6">
      <Alert variant="warning">
        <p className="font-semibold">Organizer journey confirmation pending</p>
        <p className="mt-1 text-xs">
          Until EY Techathon 7.0 confirms the prescribed Indian MSME journey, official rules are not
          invented. SourceVault isolates synthetic development fixtures from official production
          decisions and never auto-converts retrieved text into active rules.
        </p>
      </Alert>

      {sourceError && <Alert variant="danger">{sourceError}</Alert>}

      {/* Hybrid RAG & CitationGuard Workbench */}
      <Card>
        <CardHeader>
          <CardTitle>Hybrid RAG &amp; CitationGuard verification console</CardTitle>
          <CardDescription>
            Compare Keyword-only vs Vector-only (gemini-embedding-2, 1536-d) vs Hybrid RRF over
            active permitted clauses with page, clause, version &amp; span checks.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {!authToken ? (
            <p className="text-sm text-ink-muted">
              Sign in above to query SourceVault clauses and inspect CitationGuard provenance.
            </p>
          ) : (
            <>
              <form onSubmit={(e) => void handleRagSubmit(e)} className="space-y-3">
                <div className="grid gap-3 sm:grid-cols-3">
                  <div className="sm:col-span-2">
                    <label htmlFor="rag-query-input" className="block text-xs font-semibold text-ink">
                      Regulatory question (English, Hindi, Kannada, or code-mixed)
                    </label>
                    <input
                      id="rag-query-input"
                      data-testid="rag-query-input"
                      type="text"
                      value={ragQuery}
                      onChange={(e) => setRagQuery(e.target.value)}
                      className="mt-1 min-h-[44px] w-full rounded-md border border-hairline bg-ivory px-3 text-sm text-ink"
                    />
                  </div>
                  <div>
                    <label htmlFor="rag-mode-select" className="block text-xs font-semibold text-ink">
                      Retrieval strategy
                    </label>
                    <select
                      id="rag-mode-select"
                      data-testid="rag-mode-select"
                      value={ragMode}
                      onChange={(e) =>
                        setRagMode(e.target.value as "hybrid" | "vector_only" | "keyword_only")
                      }
                      className="mt-1 min-h-[44px] w-full rounded-md border border-hairline bg-ivory px-3 text-xs text-ink"
                    >
                      <option value="hybrid">hybrid (FTS + pgvector RRF)</option>
                      <option value="vector_only">vector_only (semantic 1536-d)</option>
                      <option value="keyword_only">keyword_only (lexical BM25/FTS)</option>
                    </select>
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label className="flex items-center gap-2 text-xs text-ink">
                    <input
                      type="checkbox"
                      checked={speakAnswer}
                      onChange={(e) => setSpeakAnswer(e.target.checked)}
                    />
                    Generate spoken explanation (Sarvam Bulbul v4 Flash)
                  </label>
                  <Button type="submit" data-testid="rag-query-submit" disabled={caseLoading}>
                    {caseLoading ? "Retrieving & validating..." : "Query & verify citations"}
                  </Button>
                </div>
              </form>

              {ragResult && (
                <div
                  data-testid="rag-result-panel"
                  className="rounded-lg border border-hairline bg-ivory p-4 space-y-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap gap-1.5">
                      <Badge variant={ragResult.citation_guard.suppressed ? "warning" : "satisfied"}>
                        {ragResult.citation_guard.suppressed ? "Abstained / Suppressed" : "CitationGuard Verified"}
                      </Badge>
                      <Badge variant="warning">{ragResult.environment_classification}</Badge>
                      <Badge variant="neutral">
                        mode={ragResult.retrieval.mode} · {ragResult.retrieval.retrieval_latency_ms} ms
                      </Badge>
                      {ragResult.embedding_model_used && (
                        <Badge variant="neutral">embed={ragResult.embedding_model_used}</Badge>
                      )}
                    </div>
                  </div>

                  <p className="text-sm text-ink leading-relaxed">{ragResult.answer_text}</p>

                  {lastSpokenAudioUrl && (
                    <audio controls src={lastSpokenAudioUrl} className="w-full" />
                  )}

                  {ragResult.citation_guard.source_conflicts.length > 0 && (
                    <Alert variant="danger">
                      {ragResult.citation_guard.source_conflicts.map((c) => c.description).join(" | ")}
                    </Alert>
                  )}

                  {ragResult.citation_guard.valid_citations.length > 0 && (
                    <div className="space-y-1.5">
                      <p className="text-xs font-semibold text-ink">
                        Validated source citations ({ragResult.citation_guard.valid_citations.length})
                      </p>
                      <ul className="space-y-1.5 text-xs">
                        {ragResult.citation_guard.valid_citations.map((c, idx) => (
                          <li
                            key={`${c.clause_ref}-${idx}`}
                            className="rounded border border-hairline bg-paper p-2.5"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-1">
                              <span className="font-mono font-semibold text-forest">
                                {c.clause_ref} · Page {c.page_number} · v{c.source_version}
                              </span>
                              <Badge variant="neutral">{c.classification}</Badge>
                            </div>
                            <p className="mt-1 text-ink-muted">&ldquo;{c.supporting_span}&rdquo;</p>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {ragResult.citation_guard.rejected_citations.length > 0 && (
                    <Alert variant="warning">
                      Blocked ungrounded citations:{" "}
                      {ragResult.citation_guard.rejected_citations.map((r) => r.reason).join("; ")}
                    </Alert>
                  )}
                </div>
              )}
            </>
          )}
        </CardContent>
      </Card>

      {/* SourceVault Governance Registry */}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>SourceVault governed sources ({sources.length})</CardTitle>
              <CardDescription>
                Draft -&gt; Reviewed -&gt; Active / Superseded lifecycle with SHA-256 content hashes.
              </CardDescription>
            </div>
            {authToken && (
              <Button type="button" size="sm" variant="outline" onClick={() => void refreshSources()}>
                Refresh sources
              </Button>
            )}
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          {authToken && staffRole && (
            <section className="space-y-3 rounded-lg border border-hairline bg-ivory p-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <p className="text-sm font-semibold text-ink">Canonical deterministic manifest</p>
                  <p className="mt-1 text-xs text-ink-muted">
                    SYNTHETIC-DOC-MANIFESTO-2026 · 1.0.0-synthetic
                  </p>
                </div>
                <Badge variant={canonicalSources.length === 0 ? "warning" : "neutral"}>
                  {canonicalSources.length === 0
                    ? "Not registered"
                    : canonicalSources.length === 1
                      ? canonicalSources[0].review_status
                      : "Multiple records — inspect"}
                </Badge>
              </div>
              <p className="text-xs text-ink-muted">
                Required for exact rule citations in the synthetic readiness workflow.
                Registration creates only a draft from the built-in manifest, without AI calls.
              </p>
              {canonicalSources.length === 0 ? (
                <Button
                  type="button"
                  size="sm"
                  data-testid="register-canonical-manifest"
                  disabled={canonicalBusy}
                  onClick={() => void handleRegisterCanonicalManifest()}
                >
                  {canonicalBusy ? "Registering…" : "Register canonical draft"}
                </Button>
              ) : (
                <p className="text-xs text-ink-muted">
                  Use the existing record below to inspect its clauses and complete review or
                  activation. Do not create another version.
                </p>
              )}
              {canonicalMessage && <p role="status" className="text-xs text-forest">{canonicalMessage}</p>}
            </section>
          )}
          {!authToken ? (
            <p className="text-sm text-ink-muted">Authenticate above to inspect governed sources.</p>
          ) : sources.length === 0 ? (
            <p className="text-sm text-ink-muted">No sources loaded yet.</p>
          ) : (
            <ul className="divide-y divide-hairline">
              {sources.map((src) => (
                <li key={src.source_id} className="py-3 first:pt-0 last:pb-0 space-y-2">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <p className="font-mono text-xs font-semibold text-ink">
                        {src.source_code} · v{src.version_label}
                      </p>
                      <p className="text-sm font-medium text-ink">{src.title}</p>
                      <p className="font-mono text-xs text-ink-muted">
                        sha256 {src.checksum_sha256.slice(0, 14)}... · use={src.permitted_use}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge
                        variant={
                          src.review_status === "active"
                            ? "satisfied"
                            : src.review_status === "superseded" ||
                                src.review_status === "rejected"
                              ? "danger"
                              : "warning"
                        }
                      >
                        {src.review_status}
                      </Badge>
                      <Badge variant={src.is_synthetic ? "warning" : "neutral"}>
                        {src.environment_classification}
                      </Badge>
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => void handleInspectSource(src.source_id)}
                    >
                      Inspect clauses
                    </Button>
                    {src.review_status === "draft" && (
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={() => void handleReviewOrActivate(src.source_id, "approve")}
                      >
                        Reviewer: Approve
                      </Button>
                    )}
                    {src.review_status === "reviewed" && (
                      <Button
                        type="button"
                        size="sm"
                        onClick={() => void handleReviewOrActivate(src.source_id, "activate")}
                      >
                        Reviewer: Activate
                      </Button>
                    )}
                    {src.review_status === "active" &&
                      src.source_code !== "SYNTHETIC-DOC-MANIFESTO-2026" && (
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={() => void handleSupersede(src.source_id)}
                      >
                        Supersede -&gt; {supersedeVersion}
                      </Button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}

          {supersedeResult && (
            <Alert variant="warning">
              <p className="font-semibold">{supersedeResult.impact_report.audit_note}</p>
              <p className="mt-1 font-mono text-xs">
                Impacted rules flagged for review:{" "}
                {supersedeResult.impact_report.impacted_rule_ids.join(", ") || "None"} · Affected
                cases: {supersedeResult.impact_report.impacted_case_ids.length}
              </p>
            </Alert>
          )}

          {selectedSource && (
            <div className="rounded-lg border border-hairline bg-ivory p-4 space-y-2">
              <p className="text-xs font-semibold text-ink">
                Clauses for {selectedSource.source.source_code} ({selectedSource.chunk_count} chunks ·{" "}
                {selectedSource.embedded_chunk_count} embedded)
              </p>
              <ul className="divide-y divide-hairline text-xs">
                {selectedSource.clauses.map((ch) => (
                  <li key={ch.clause_id} className="py-2">
                    <p className="font-mono font-semibold text-forest">
                      {ch.clause_ref} ({ch.clause_type}) · Page {ch.page_number}
                      {ch.embedding_dimension ? ` · vector(${ch.embedding_dimension})` : ""}
                    </p>
                    <p className="mt-0.5 text-ink-muted">{ch.clause_text}</p>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Reviewer/Admin Register Synthetic Source */}
      {authToken && (
        <Card>
          <CardHeader>
            <CardTitle>Register new SourceVault synthetic fixture (Reviewer/Admin)</CardTitle>
            <CardDescription>
              Applicants receive HTTP 403 Forbidden; reviewers register draft sources that require
              explicit review + activation before entering RAG.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={(e) => void handleIngestSource(e)} className="space-y-3">
              <div className="grid gap-3 sm:grid-cols-4">
                <input
                  type="text"
                  value={newSourceCode}
                  onChange={(e) => setNewSourceCode(e.target.value)}
                  placeholder="Source code"
                  className="min-h-[40px] rounded border border-hairline bg-ivory px-3 text-xs text-ink"
                />
                <input
                  type="text"
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="Title"
                  className="min-h-[40px] rounded border border-hairline bg-ivory px-3 text-xs text-ink sm:col-span-2"
                />
                <input
                  type="text"
                  value={newVersion}
                  onChange={(e) => setNewVersion(e.target.value)}
                  placeholder="Version"
                  className="min-h-[40px] rounded border border-hairline bg-ivory px-3 text-xs text-ink"
                />
              </div>
              <input
                type="text"
                value={newAuthority}
                onChange={(e) => setNewAuthority(e.target.value)}
                placeholder="Issuing authority"
                className="min-h-[40px] w-full rounded border border-hairline bg-ivory px-3 text-xs text-ink"
              />
              <textarea
                rows={3}
                value={newRawText}
                onChange={(e) => setNewRawText(e.target.value)}
                className="w-full rounded border border-hairline bg-ivory p-3 font-mono text-xs text-ink"
              />
              <Button type="submit" size="sm" variant="outline" disabled={caseLoading}>
                Register &amp; chunk draft source
              </Button>
            </form>
          </CardContent>
        </Card>
      )}

      {/* Phase 1 Regulatory Source Manifest & Core Module Registry (Preserved) */}
      {backendReachable && manifest && (
        <>
          <Card>
            <CardHeader>
              <CardTitle>Regulatory source manifest</CardTitle>
              <CardDescription>
                Live manifest reported by{" "}
                <span className="font-mono">GET /api/v1/system/manifest</span>.
              </CardDescription>
            </CardHeader>
            <CardContent>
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
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Core module registry ({manifest.modules.length} modules)</CardTitle>
              <CardDescription>
                Bounded LangGraph nodes: {manifest.workflow_nodes.join(" -> ")}
              </CardDescription>
            </CardHeader>
            <CardContent>
              <ul className="divide-y divide-hairline">
                {manifest.modules.map((mod) => {
                  const stateLabel = mod.current_state || mod.phase1_state;
                  return (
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
                        <Badge variant="satisfied">{stateLabel}</Badge>
                        <Badge variant="neutral">{mod.target_phase}</Badge>
                      </div>
                    </li>
                  );
                })}
              </ul>
            </CardContent>
          </Card>
        </>
      )}

      {/* Existing Synthetic Ruleset Clauses */}
      {backendReachable && manifest && rulesetSummary && (
        <Card>
          <CardHeader>
            <CardTitle>
              Active ruleset {rulesetSummary.ruleset_id} (v{rulesetSummary.ruleset_version})
            </CardTitle>
            <CardDescription>
              Bounded LangGraph nodes: {manifest.workflow_nodes.join(" -> ")}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="divide-y divide-hairline text-xs">
              {Object.entries(rulesetSummary.source_clauses).map(([clauseRef, text]) => (
                <li key={clauseRef} className="py-2 first:pt-0 last:pb-0">
                  <span className="font-mono font-semibold text-forest">{clauseRef}</span>{" "}
                  <span className="text-ink-muted">{text}</span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

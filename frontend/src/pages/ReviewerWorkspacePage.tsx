import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  ClipboardCheck,
  FileSearch,
  History,
  Loader2,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldAlert,
  UserCheck,
} from "lucide-react";
import { EvidenceGraphViewer } from "@/components/EvidenceGraphViewer";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { useAppState } from "@/context/AppStateContext";
import {
  ApiRequestError,
  type EscalationDossierPacket,
  type EscalationSummary,
  type ReviewerCaseWorkspaceResponse,
  type ReviewerQueueResponse,
  regreadyApi,
} from "@/lib/api";

const STATUS_BADGE_VARIANT: Record<string, "forest" | "neutral" | "satisfied" | "warning" | "danger"> = {
  open: "warning",
  in_review: "forest",
  returned_to_user: "danger",
  resolved: "satisfied",
};

const RESOLUTION_OUTCOMES = [
  {
    value: "clarification_provided_re_evaluate",
    label: "Clarification Provided — Re-Evaluate",
  },
  {
    value: "mandatory_condition_remains_unmet",
    label: "Mandatory Prescribed Condition Remains Unmet (Cannot Certify)",
  },
  {
    value: "evidence_discrepancy_confirmed",
    label: "Evidence Discrepancy Confirmed — Applicant Must Correct",
  },
  {
    value: "evidence_accepted_continue",
    label: "Document Evidence Reviewed & Accepted — Continue",
  },
  {
    value: "manual_expert_guidance_issued",
    label: "Manual Source-Grounded Expert Guidance Issued",
  },
];

export function ReviewerWorkspacePage() {
  const { authToken, sources, staffRole } = useAppState();

  const [queueData, setQueueData] = useState<ReviewerQueueResponse | null>(null);
  const [queueLoading, setQueueLoading] = useState(false);
  const [queueError, setQueueError] = useState<string | null>(null);
  const [forbiddenRole, setForbiddenRole] = useState(false);

  const [statusFilter, setStatusFilter] = useState<string>("");
  const [triggerFilter, setTriggerFilter] = useState<string>("");
  const [searchQuery, setSearchQuery] = useState<string>("");

  const [inspectionId, setInspectionId] = useState<string | null>(null);
  // A case that left this user's queue must not retain an actionable dossier.
  const selected = queueData?.items.find(item => item.escalation_id === inspectionId)
    ?? queueData?.items[0];
  const selectedCaseId = selected?.case_id;
  const selectedEscalationId = selected?.escalation_id;
  const [detail, setDetail] = useState<ReviewerCaseWorkspaceResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  // Action form state
  const [assigneeInput, setAssigneeInput] = useState("");
  const [assignmentNote, setAssignmentNote] = useState("");
  const [startReviewNotes, setStartReviewNotes] = useState("");
  const [clarificationQuestionsText, setClarificationQuestionsText] = useState("");
  const [clarificationNotes, setClarificationNotes] = useState("");
  const [resolutionOutcome, setResolutionOutcome] = useState("clarification_provided_re_evaluate");
  const [resolutionNotes, setResolutionNotes] = useState("");
  const [nextStepsText, setNextStepsText] = useState("");
  const [selectedSourceIds, setSelectedSourceIds] = useState<string[]>([]);
  const [citedClauseRefsText, setCitedClauseRefsText] = useState("");
  const [reopenReason, setReopenReason] = useState("");
  const [evidenceNotesMap, setEvidenceNotesMap] = useState<Record<string, string>>({});

  const queueRequest = useRef(0);
  const detailRequest = useRef(0);
  const [searchInput, setSearchInput] = useState("");
  useEffect(() => {
    const timer = window.setTimeout(() => setSearchQuery(searchInput.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  const loadQueue = useCallback(async () => {
    const request = ++queueRequest.current;
    if (!authToken || !staffRole) {
      setQueueData(null);
      setDetail(null);
      setForbiddenRole(false);
      return;
    }
    setQueueLoading(true);
    setQueueError(null);
    setForbiddenRole(false);
    try {
      const resp = await regreadyApi.listReviewerQueue(authToken, {
        status: statusFilter || undefined,
        trigger_reason: triggerFilter || undefined,
        search: searchQuery || undefined,
      });
      if (request !== queueRequest.current) return;
      setQueueData(resp);
      return resp;
    } catch (err) {
      if (request !== queueRequest.current) return;
      setQueueData(null);
      setDetail(null);
      ++detailRequest.current;
      setDetailLoading(false);
      setInspectionId(null);
      if (err instanceof ApiRequestError && err.status === 403) {
        setForbiddenRole(true);
        setQueueError(err.message);
      } else {
        setQueueError("Queue unavailable. Select Refresh Queue to try again.");
      }
    } finally {
      if (request === queueRequest.current) setQueueLoading(false);
    }
  }, [authToken, staffRole, statusFilter, triggerFilter, searchQuery]);

  const loadDetail = useCallback(
    async (caseId: string) => {
      if (!authToken) return;
      const request = ++detailRequest.current;
      setDetailLoading(true);
      setActionError(null);
      try {
        const resp = await regreadyApi.getReviewerCaseDetail(authToken, caseId);
        if (request !== detailRequest.current) return;
        setDetail(resp);
        if (resp.escalations.length > 0) {
          const matching = resp.escalations.find(
            (e) => e.escalation_id === selectedEscalationId,
          );
          setAssigneeInput(matching?.assigned_reviewer_id || "");
        }
      } catch (err) {
        if (request !== detailRequest.current) return;
        setDetail(null);
        setActionError(err instanceof Error ? err.message : "Failed to load reviewer dossier.");
      } finally {
        if (request === detailRequest.current) setDetailLoading(false);
      }
    },
    [authToken, selectedEscalationId],
  );

  useEffect(() => {
    const start = window.setTimeout(() => void loadQueue(), 0);
    return () => {
      window.clearTimeout(start);
      ++queueRequest.current;
    };
  }, [loadQueue]);

  useEffect(() => {
    setDetail(null);
    setDetailLoading(false);
    if (authToken && staffRole && selectedCaseId && !forbiddenRole) {
      void loadDetail(selectedCaseId);
      return () => { ++detailRequest.current; };
    }
  }, [authToken, staffRole, selectedCaseId, forbiddenRole, loadDetail]);

  const activeEscalation: EscalationSummary | null = useMemo(() => {
    if (!detail || detail.case_id !== selectedCaseId) return null;
    return detail.escalations.find(e => e.escalation_id === selectedEscalationId) ?? null;
  }, [detail, selectedCaseId, selectedEscalationId]);

  const activeDossier: EscalationDossierPacket | null = useMemo(() => {
    if (!detail || !activeEscalation) return null;
    return (
      activeEscalation.dossier ||
      detail.dossiers.find((d) => d.escalation_id === activeEscalation.escalation_id) ||
      null
    );
  }, [detail, activeEscalation]);

  const activeRuntimeSources = useMemo(
    () =>
      sources.filter(
        (s) =>
          s.review_status === "active" && s.permitted_use !== "external_research_non_runtime",
      ),
    [sources],
  );

  const toggleSourceSelection = (sourceId: string) => {
    setSelectedSourceIds((prev) =>
      prev.includes(sourceId) ? prev.filter((id) => id !== sourceId) : [...prev, sourceId],
    );
  };

  const runAction = async (fn: () => Promise<void>, successMessage: string) => {
    setActionBusy(true);
    setActionError(null);
    setActionNotice(null);
    try {
      await fn();
      setActionNotice(successMessage);
      const refreshed = await loadQueue();
      if (selectedCaseId && refreshed?.items.some(item => item.escalation_id === selectedEscalationId)) {
        await loadDetail(selectedCaseId);
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Reviewer action failed.");
    } finally {
      setActionBusy(false);
    }
  };

  if (!authToken) {
    return (
      <div className="space-y-4">
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between gap-2">
              <CardTitle>AuthorityBridge Reviewer Workspace</CardTitle>
              <Badge variant="warning">Authentication Required</Badge>
            </div>
            <CardDescription>
              SYNTHETIC-MSME-REG-2026: Sign in with a Reviewer or Administrator Bearer token in the
              top case bar to access assigned escalation dossiers.
            </CardDescription>
          </CardHeader>
        </Card>
      </div>
    );
  }

  if (!staffRole || forbiddenRole) {
    return (
      <div className="space-y-4" data-testid="reviewer-forbidden-panel">
        <Alert variant="danger">
          <div className="flex items-start gap-2.5">
            <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0" />
            <div>
              <p className="font-semibold">Reviewer or administrator access required</p>
              <p className="mt-1 text-sm">
                {queueError ||
                  "Applicant tokens cannot inspect the reviewer escalation queue or other MSME cases."}
              </p>
            </div>
          </div>
        </Alert>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Authority & Synthetic Boundary Notice */}
      <Alert variant="neutral">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-semibold text-ink">
                AuthorityBridge Human-in-the-Loop Reviewer Workspace
              </span>
              <Badge variant="warning">SYNTHETIC-MSME-REG-2026</Badge>
              {queueData && (
                <Badge variant="neutral">
                  Signed in: {queueData.actor_role.toUpperCase()}
                </Badge>
              )}
            </div>
            <p className="text-xs text-ink-muted">
              Simulated expert clarification and evidence disposition only. Reviewers are NOT
              government authorities and cannot override deterministic unmet rules, mutate confirmed
              applicant facts, issue compliance certification, or submit live applications.
            </p>
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void loadQueue()}
            disabled={queueLoading}
          >
            {queueLoading ? (
              <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
            ) : (
              <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
            )}
            Refresh Queue
          </Button>
        </div>
      </Alert>

      {queueError && <Alert variant="danger">{queueError}</Alert>}
      {actionError && (
        <Alert variant="danger" data-testid="reviewer-action-error">
          {actionError}
        </Alert>
      )}
      {actionNotice && (
        <Alert variant="satisfied" data-testid="reviewer-action-notice">
          {actionNotice}
        </Alert>
      )}

      {/* Filters & Escalation Queue */}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>Escalation Queue</CardTitle>
              <CardDescription>
                {!queueData ? "Your queue will appear after access is verified." : queueData.actor_role === "admin"
                  ? "Administrator scope: all escalated synthetic cases."
                  : "Reviewer scope: strictly cases currently assigned to your reviewer identity."}
              </CardDescription>
            </div>
            {queueData && (
              <Badge variant="neutral" data-testid="reviewer-queue-count">
                {queueData.total_count} escalation(s)
              </Badge>
            )}
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid gap-3 md:grid-cols-3">
            <label className="block space-y-1 text-xs font-medium text-ink-muted">
              <span>Search case code, business, or summary</span>
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-ink-muted" />
                <input
                  type="text"
                  value={searchInput}
                  onChange={(e) => setSearchInput(e.target.value)}
                  placeholder="Search queue..."
                  className="h-9 w-full rounded-md border border-hairline bg-paper pl-8 pr-3 text-sm text-ink focus:border-forest focus:outline-none"
                />
              </div>
            </label>

            <label className="block space-y-1 text-xs font-medium text-ink-muted">
              <span>Status Filter</span>
              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                aria-label="Filter escalations by status"
                className="h-9 w-full rounded-md border border-hairline bg-paper px-3 text-sm text-ink focus:border-forest focus:outline-none"
              >
                <option value="">All statuses</option>
                <option value="open">open</option>
                <option value="in_review">in_review</option>
                <option value="returned_to_user">returned_to_user</option>
                <option value="resolved">resolved</option>
              </select>
            </label>

            <label className="block space-y-1 text-xs font-medium text-ink-muted">
              <span>Trigger Filter</span>
              <select
                value={triggerFilter}
                onChange={(e) => setTriggerFilter(e.target.value)}
                aria-label="Filter escalations by trigger reason"
                className="h-9 w-full rounded-md border border-hairline bg-paper px-3 text-sm text-ink focus:border-forest focus:outline-none"
              >
                <option value="">All triggers</option>
                <option value="ambiguous_requirement">ambiguous_requirement</option>
                <option value="conflicting_evidence">conflicting_evidence</option>
                <option value="unmet_condition">unmet_condition</option>
                <option value="missing_evidence">missing_evidence</option>
                <option value="user_requested">user_requested</option>
              </select>
            </label>
          </div>

          {queueLoading && !queueData ? (
            <div className="flex items-center gap-2 py-6 text-sm text-ink-muted">
              <Loader2 className="h-4 w-4 animate-spin" />
              Loading scoped escalations...
            </div>
          ) : queueData && queueData.items.length === 0 ? (
            <div
              className="rounded-lg border border-dashed border-hairline bg-ivory p-6 text-center text-sm text-ink-muted"
              data-testid="reviewer-queue-empty"
            >
              No escalations match your current filter and assignment scope.
            </div>
          ) : (
            <div className="space-y-2.5">
              {queueData?.items.map((item) => {
                const selected = item.escalation_id === selectedEscalationId;
                return (
                  <div
                    key={item.escalation_id}
                    className={`flex flex-wrap items-center justify-between gap-3 rounded-lg border p-3.5 transition-colors ${
                      selected
                        ? "border-forest bg-ivory"
                        : "border-hairline bg-paper hover:bg-ivory/70"
                    }`}
                  >
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-ink">{item.business_name}</span>
                        <span className="font-mono text-xs text-ink-muted">{item.case_code}</span>
                        <Badge variant={STATUS_BADGE_VARIANT[item.status] || "neutral"}>
                          {item.status}
                        </Badge>
                        <Badge variant="neutral">{item.trigger_reason}</Badge>
                        <Badge variant="neutral">Rev {item.case_revision}</Badge>
                      </div>
                      <p className="text-xs text-ink-muted">{item.summary}</p>
                      <div className="flex flex-wrap gap-3 text-[11px] text-ink-muted">
                        <span>Pathway: {item.evaluated_pathway || "UNRESOLVED"}</span>
                        <span>
                          Reviewer:{" "}
                          {item.assigned_reviewer_id
                            ? item.assigned_reviewer_id.slice(0, 8) + "..."
                            : "Unassigned"}
                        </span>
                      </div>
                    </div>
                    <Button
                      size="sm"
                      variant={selected ? "default" : "outline"}
                      data-testid={`inspect-esc-${item.escalation_id}`}
                      onClick={() => {
                        setInspectionId(item.escalation_id);
                        setActionNotice(null);
                        setActionError(null);
                      }}
                    >
                      Inspect Case
                    </Button>
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Case Inspection & Action Workspace */}
      {detailLoading && (
        <Card>
          <CardContent className="flex items-center gap-2 py-8 text-sm text-ink-muted">
            <Loader2 className="h-4 w-4 animate-spin" />
            Loading structured escalation dossier...
          </CardContent>
        </Card>
      )}

      {detail && activeEscalation && !detailLoading && (
        <div className="space-y-6" data-testid="reviewer-dossier-workspace">
          {/* Header Dossier Card */}
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <CardTitle>
                    {detail.business_name} ({detail.case_code})
                  </CardTitle>
                  <CardDescription>
                    Escalation {activeEscalation.escalation_id?.slice(0, 8)} • Case Revision{" "}
                    {detail.case_revision} • Pathway: {detail.evaluated_pathway || "UNRESOLVED"}
                  </CardDescription>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant={STATUS_BADGE_VARIANT[activeEscalation.status] || "neutral"}>
                    {activeEscalation.status}
                  </Badge>
                  <Badge variant="neutral">{activeEscalation.trigger_reason}</Badge>
                </div>
              </div>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="rounded-lg border border-hairline bg-ivory p-3.5 text-sm">
                <p className="font-semibold text-ink">Escalation Reason & Scope</p>
                <p className="mt-1 text-ink-muted">{activeEscalation.summary}</p>
                {activeEscalation.unresolved_items.length > 0 && (
                  <p className="mt-1.5 text-xs text-ink-muted">
                    Unresolved items: {activeEscalation.unresolved_items.join(", ")}
                  </p>
                )}
              </div>

              {activeEscalation.clarification_response && (
                <Alert variant="satisfied">
                  <p className="font-semibold">Latest Applicant Clarification Response</p>
                  <p className="mt-1 text-sm">{activeEscalation.clarification_response}</p>
                </Alert>
              )}

              {activeDossier && activeDossier.permitted_next_actions.length > 0 && (
                <div className="rounded-lg border border-hairline bg-paper p-3 text-xs">
                  <span className="font-semibold text-ink">Permitted Next Actions: </span>
                  <span className="text-ink-muted">
                    {activeDossier.permitted_next_actions.join(" • ")}
                  </span>
                </div>
              )}

              {/* Admin-only Assignment Controls */}
              {queueData?.actor_role === "admin" && activeEscalation.status !== "resolved" && (
                <div className="rounded-lg border border-hairline bg-ivory/60 p-4 space-y-3">
                  <div className="flex items-center gap-2 text-sm font-semibold text-ink">
                    <UserCheck className="h-4 w-4 text-forest" />
                    Administrator Assignment Control
                  </div>
                  <div className="grid gap-3 md:grid-cols-2">
                    <label className="block space-y-1 text-xs font-medium text-ink-muted">
                      <span>Reviewer User UUID</span>
                      <input
                        type="text"
                        value={assigneeInput}
                        onChange={(e) => setAssigneeInput(e.target.value)}
                        placeholder="00000000-0000-0000-0000-000000000000"
                        className="h-9 w-full rounded-md border border-hairline bg-paper px-3 font-mono text-xs text-ink"
                      />
                    </label>
                    <label className="block space-y-1 text-xs font-medium text-ink-muted">
                      <span>Assignment Note</span>
                      <input
                        type="text"
                        value={assignmentNote}
                        onChange={(e) => setAssignmentNote(e.target.value)}
                        placeholder="Reason for assignment or reassignment"
                        className="h-9 w-full rounded-md border border-hairline bg-paper px-3 text-xs text-ink"
                      />
                    </label>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      size="sm"
                      disabled={actionBusy || assigneeInput.trim().length < 36}
                      onClick={() =>
                        void runAction(async () => {
                          await regreadyApi.assignEscalationReviewer(
                            authToken,
                            detail.case_id,
                            {
                              assigned_reviewer_id: assigneeInput.trim(),
                              escalation_id: activeEscalation.escalation_id,
                              expected_revision: detail.case_revision,
                              assignment_note: assignmentNote || null,
                            },
                          );
                        }, "Reviewer assignment updated.")
                      }
                    >
                      Assign / Reassign Reviewer
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={actionBusy || !activeEscalation.assigned_reviewer_id}
                      onClick={() =>
                        void runAction(async () => {
                          await regreadyApi.assignEscalationReviewer(
                            authToken,
                            detail.case_id,
                            {
                              assigned_reviewer_id: null,
                              escalation_id: activeEscalation.escalation_id,
                              expected_revision: detail.case_revision,
                              assignment_note: assignmentNote || "Administrator revoked assignment.",
                            },
                          );
                        }, "Reviewer unassigned; access revoked.")
                      }
                    >
                      Unassign Reviewer
                    </Button>
                  </div>
                </div>
              )}
            </CardContent>
          </Card>

          {/* Sanitized Confirmed Facts & Applicable Requirements */}
          <div className="grid gap-6 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <ClipboardCheck className="h-4 w-4 text-forest" />
                  Confirmed Facts & Unconfirmed Keys
                </CardTitle>
                <CardDescription>
                  Raw conversation transcripts are intentionally withheld from reviewer dossiers.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3 text-sm">
                {activeDossier && activeDossier.confirmed_facts.length > 0 ? (
                  <div className="space-y-2">
                    {activeDossier.confirmed_facts.map((f) => (
                      <div
                        key={f.version_id}
                        className="flex items-center justify-between gap-2 rounded border border-hairline bg-ivory px-3 py-2 text-xs"
                      >
                        <div>
                          <p className="font-semibold text-ink">{f.fact_key}</p>
                          <p className="text-ink-muted">
                            v{f.version_no} • {f.verification_status} • ref {f.source_evidence_ref}
                          </p>
                        </div>
                        <span className="font-mono font-semibold text-ink">
                          {String(f.normalized_value)} {f.units || f.currency || ""}
                        </span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-ink-muted">No confirmed facts recorded yet.</p>
                )}

                {activeDossier && activeDossier.unconfirmed_fact_keys.length > 0 && (
                  <div className="rounded border border-hairline bg-paper p-2.5 text-xs text-ink-muted">
                    <span className="font-semibold text-ink">Unconfirmed / Missing Keys: </span>
                    {activeDossier.unconfirmed_fact_keys.join(", ")}
                  </div>
                )}

                {activeDossier && activeDossier.missing_documents.length > 0 && (
                  <Alert variant="warning">
                    <span className="font-semibold">Missing Documents: </span>
                    {activeDossier.missing_documents.join(", ")}
                  </Alert>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <AlertTriangle className="h-4 w-4 text-forest" />
                  Requirements & Conflicts
                </CardTitle>
                <CardDescription>
                  Deterministic ledger applicability/fulfilment and unresolved discrepancies.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3 text-xs">
                {activeDossier?.applicable_requirements.map((req) => (
                  <div
                    key={req.requirement_code}
                    className="rounded border border-hairline bg-paper p-2.5 space-y-1"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <span className="font-semibold text-ink">
                        {req.requirement_code}: {req.title}
                      </span>
                      <Badge
                        variant={
                          req.fulfilment === "satisfied"
                            ? "satisfied"
                            : req.fulfilment === "unmet"
                              ? "danger"
                              : "warning"
                        }
                      >
                        {req.applicability} / {req.fulfilment}
                      </Badge>
                    </div>
                    <p className="text-ink-muted">{req.reason}</p>
                    <p className="font-mono text-[11px] text-ink-muted">
                      {req.source_reference} ({req.clause_reference})
                    </p>
                  </div>
                ))}

                {activeDossier && activeDossier.conflicting_evidence.length > 0 && (
                  <div className="space-y-1.5 pt-2">
                    <p className="font-semibold text-ink">Active Discrepancies</p>
                    {activeDossier.conflicting_evidence.map((c, idx) => (
                      <Alert key={`${c.field_key}-${idx}`} variant="danger">
                        <span className="font-semibold">{c.field_key}</span>: existing={" "}
                        {c.existing_value || "n/a"} vs {c.conflicting_value || "n/a"} —{" "}
                        {c.description}
                      </Alert>
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>
          </div>

          {/* Document Extraction Review */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <FileSearch className="h-4 w-4 text-forest" />
                Document Extractions & Evidence Disposition
              </CardTitle>
              <CardDescription>
                Review extracted facts and discrepancies without modifying applicant raw documents.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              {detail.document_extractions.length === 0 ? (
                <p className="text-xs text-ink-muted">
                  No document extractions submitted for this case yet.
                </p>
              ) : (
                detail.document_extractions.map((ext) => {
                  const notesVal =
                    evidenceNotesMap[ext.extraction_id] ??
                    ext.confidence_notes ??
                    "";
                  return (
                    <div
                      key={ext.extraction_id}
                      className="rounded-lg border border-hairline bg-paper p-3.5 space-y-2.5 text-xs"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-semibold text-ink">{ext.document_type}</span>
                          <Badge
                            variant={
                              ext.reviewed_status === "accepted"
                                ? "satisfied"
                                : ext.reviewed_status === "disputed"
                                  ? "danger"
                                  : "warning"
                            }
                          >
                            {ext.reviewed_status}
                          </Badge>
                          <span className="text-ink-muted">
                            OCR: {ext.quality?.ocr_backend_used || "native"}
                          </span>
                        </div>
                        <span className="font-mono text-[11px] text-ink-muted">
                          {ext.extraction_id.slice(0, 8)}
                        </span>
                      </div>

                      {ext.discrepancies.length > 0 && (
                        <div className="space-y-1">
                          {ext.discrepancies.map((d, i) => (
                            <Alert key={`${d.field_key}-${i}`} variant="warning">
                              {d.field_key}: spoken={String(d.spoken_value)} vs doc=
                              {String(d.document_value)} — {d.description}
                            </Alert>
                          ))}
                        </div>
                      )}

                      <div className="grid gap-2 md:grid-cols-[1fr_auto_auto_auto] items-end">
                        <label className="block space-y-1 text-[11px] font-medium text-ink-muted">
                          <span>Disposition Note</span>
                          <input
                            type="text"
                            value={notesVal}
                            onChange={(e) =>
                              setEvidenceNotesMap((prev) => ({
                                ...prev,
                                [ext.extraction_id]: e.target.value,
                              }))
                            }
                            placeholder="Record evidence review observation"
                            className="h-9 w-full rounded-md border border-hairline bg-ivory px-3 text-xs text-ink"
                          />
                        </label>
                        {(["accepted", "disputed", "dismissed"] as const).map((disp) => (
                          <Button
                            key={disp}
                            size="sm"
                            variant="outline"
                            disabled={
                              actionBusy ||
                              notesVal.trim().length < 3 ||
                              !activeEscalation.escalation_id
                            }
                            onClick={() =>
                              void runAction(async () => {
                                await regreadyApi.reviewEscalationEvidence(
                                  authToken,
                                  detail.case_id,
                                  activeEscalation.escalation_id!,
                                  {
                                    expected_revision: detail.case_revision,
                                    extraction_id: ext.extraction_id,
                                    disposition: disp,
                                    notes: notesVal.trim(),
                                  },
                                );
                              }, `Extraction disposition recorded: ${disp}.`)
                            }
                          >
                            Mark {disp}
                          </Button>
                        ))}
                      </div>
                    </div>
                  );
                })
              )}
            </CardContent>
          </Card>

          {/* EvidenceGraph Provenance Inspection */}
          <EvidenceGraphViewer
            graph={detail.latest_evidence_graph}
            ledgerItems={detail.latest_evaluation?.ledger_items}
            latestDelta={detail.delta_history.at(-1) ?? null}
          />

          {/* Reviewer Lifecycle Actions */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <BookOpen className="h-4 w-4 text-forest" />
                Reviewer Decision, Clarification & Resolution Controls
              </CardTitle>
              <CardDescription>
                Grounded guidance must cite active SourceVault records and respects deterministic
                unmet requirements.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-6">
              {/* 1. Start Review */}
              {activeEscalation.status === "open" && activeEscalation.escalation_id && (
                <div className="rounded-lg border border-hairline bg-ivory p-4 space-y-3">
                  <p className="text-sm font-semibold text-ink">Begin Active Review</p>
                  <Textarea
                    value={startReviewNotes}
                    onChange={(e) => setStartReviewNotes(e.target.value)}
                    placeholder="Optional initial triage notes..."
                    rows={2}
                  />
                  <Button
                    disabled={actionBusy}
                    data-testid="start-review-btn"
                    onClick={() =>
                      void runAction(async () => {
                        await regreadyApi.startEscalationReview(
                          authToken,
                          detail.case_id,
                          activeEscalation.escalation_id!,
                          {
                            expected_revision: detail.case_revision,
                            reviewer_notes: startReviewNotes.trim() || null,
                          },
                        );
                      }, "Escalation moved to in_review.")
                    }
                  >
                    Start Review
                  </Button>
                </div>
              )}

              {/* 2. Request Clarification (returned_to_user) */}
              {(activeEscalation.status === "open" ||
                activeEscalation.status === "in_review") &&
                activeEscalation.escalation_id && (
                  <div className="rounded-lg border border-hairline bg-paper p-4 space-y-3">
                    <p className="text-sm font-semibold text-ink">
                      Request Applicant Clarification or Missing Documents
                    </p>
                    <label className="block space-y-1 text-xs font-medium text-ink-muted">
                      <span>Specific Clarification Questions (one per line)</span>
                      <Textarea
                        value={clarificationQuestionsText}
                        onChange={(e) => setClarificationQuestionsText(e.target.value)}
                        placeholder={
                          "Please clarify whether processing occurs inside factory premises.\nUpload notarized lease schedule if operating from a second annex."
                        }
                        rows={3}
                        data-testid="clarification-questions-input"
                      />
                    </label>
                    <label className="block space-y-1 text-xs font-medium text-ink-muted">
                      <span>Reviewer Clarification Note</span>
                      <Textarea
                        value={clarificationNotes}
                        onChange={(e) => setClarificationNotes(e.target.value)}
                        placeholder="Explain specifically what missing fact or evidence is required."
                        rows={2}
                        data-testid="clarification-notes-input"
                      />
                    </label>
                    <Button
                      variant="outline"
                      disabled={
                        actionBusy ||
                        !clarificationQuestionsText.trim() ||
                        clarificationNotes.trim().length < 3
                      }
                      data-testid="request-clarification-btn"
                      onClick={() =>
                        void runAction(async () => {
                          const questions = clarificationQuestionsText
                            .split("\n")
                            .map((line) => line.trim())
                            .filter(Boolean);
                          await regreadyApi.requestEscalationClarification(
                            authToken,
                            detail.case_id,
                            activeEscalation.escalation_id!,
                            {
                              expected_revision: detail.case_revision,
                              requested_questions: questions,
                              reviewer_notes: clarificationNotes.trim(),
                            },
                          );
                        }, "Escalation returned to applicant for clarification.")
                      }
                    >
                      Return Case to Applicant for Clarification
                    </Button>
                  </div>
                )}

              {/* 3. Resolve Escalation */}
              {activeEscalation.status === "in_review" && activeEscalation.escalation_id && (
                <div className="rounded-lg border border-forest/30 bg-ivory p-4 space-y-4">
                  <div className="flex items-center gap-2 text-sm font-semibold text-ink">
                    <CheckCircle2 className="h-4 w-4 text-forest" />
                    Record Reviewer Resolution & Re-Evaluate
                  </div>

                  <label className="block space-y-1 text-xs font-medium text-ink-muted">
                    <span>Permitted Resolution Outcome</span>
                    <select
                      value={resolutionOutcome}
                      onChange={(e) => setResolutionOutcome(e.target.value)}
                      data-testid="resolution-outcome-select"
                      className="h-9 w-full rounded-md border border-hairline bg-paper px-3 text-sm text-ink"
                    >
                      {RESOLUTION_OUTCOMES.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </label>

                  <div className="space-y-2">
                    <p className="text-xs font-medium text-ink-muted">
                      Active SourceVault Citations ({activeRuntimeSources.length} available)
                    </p>
                    {activeRuntimeSources.length === 0 ? (
                      <p className="text-xs text-ink-muted">
                        No active SourceVault citations loaded. Positive clarification outcomes
                        require active SourceVault citations.
                      </p>
                    ) : (
                      <div className="flex flex-wrap gap-2">
                        {activeRuntimeSources.map((src) => {
                          const picked = selectedSourceIds.includes(src.source_id);
                          return (
                            <button
                              key={src.source_id}
                              type="button"
                              onClick={() => toggleSourceSelection(src.source_id)}
                              className={`rounded-md border px-2.5 py-1.5 text-left text-xs transition-colors ${
                                picked
                                  ? "border-forest bg-forest text-white"
                                  : "border-hairline bg-paper text-ink hover:bg-ivory"
                              }`}
                            >
                              {src.source_code} ({src.version_label})
                            </button>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  <div className="grid gap-3 md:grid-cols-2">
                    <label className="block space-y-1 text-xs font-medium text-ink-muted">
                      <span>Clause References (comma-separated, optional)</span>
                      <input
                        type="text"
                        value={citedClauseRefsText}
                        onChange={(e) => setCitedClauseRefsText(e.target.value)}
                        placeholder="Clause 5.1, Clause 5.2"
                        className="h-9 w-full rounded-md border border-hairline bg-paper px-3 text-xs text-ink"
                      />
                    </label>
                    <label className="block space-y-1 text-xs font-medium text-ink-muted">
                      <span>Recommended Next Steps (one per line)</span>
                      <Textarea
                        value={nextStepsText}
                        onChange={(e) => setNextStepsText(e.target.value)}
                        placeholder="Inspect updated readiness pack."
                        rows={2}
                      />
                    </label>
                  </div>

                  <label className="block space-y-1 text-xs font-medium text-ink-muted">
                    <span>Source-Grounded Reviewer Resolution Notes</span>
                    <Textarea
                      value={resolutionNotes}
                      onChange={(e) => setResolutionNotes(e.target.value)}
                      placeholder="Document clarification anchored in cited clauses without claiming official certification..."
                      rows={3}
                      data-testid="resolution-notes-input"
                    />
                  </label>

                  <Button
                    disabled={actionBusy || resolutionNotes.trim().length < 3}
                    data-testid="resolve-escalation-btn"
                    onClick={() =>
                      void runAction(async () => {
                        const clauses = citedClauseRefsText
                          .split(",")
                          .map((c) => c.trim())
                          .filter(Boolean);
                        const steps = nextStepsText
                          .split("\n")
                          .map((s) => s.trim())
                          .filter(Boolean);
                        await regreadyApi.resolveEscalation(
                          authToken,
                          detail.case_id,
                          activeEscalation.escalation_id!,
                          {
                            expected_revision: detail.case_revision,
                            outcome: resolutionOutcome,
                            reviewer_notes: resolutionNotes.trim(),
                            cited_source_ids: selectedSourceIds,
                            cited_clause_refs: clauses,
                            recommended_next_steps: steps,
                          },
                        );
                      }, "Escalation resolved and case deterministically re-evaluated.")
                    }
                  >
                    Resolve Escalation & Re-Evaluate Case
                  </Button>
                </div>
              )}

              {/* 4. Admin Reopen */}
              {queueData?.actor_role === "admin" &&
                activeEscalation.status === "resolved" &&
                activeEscalation.escalation_id && (
                  <div className="rounded-lg border border-hairline bg-paper p-4 space-y-3">
                    <div className="flex items-center gap-2 text-sm font-semibold text-ink">
                      <RotateCcw className="h-4 w-4 text-forest" />
                      Administrator Reopen Escalation
                    </div>
                    <Textarea
                      value={reopenReason}
                      onChange={(e) => setReopenReason(e.target.value)}
                      placeholder="Audit-logged reason for reopening this resolved escalation..."
                      rows={2}
                    />
                    <Button
                      variant="outline"
                      disabled={actionBusy || reopenReason.trim().length < 3}
                      onClick={() =>
                        void runAction(async () => {
                          await regreadyApi.reopenEscalation(
                            authToken,
                            detail.case_id,
                            activeEscalation.escalation_id!,
                            {
                              expected_revision: detail.case_revision,
                              reason: reopenReason.trim(),
                            },
                          );
                        }, "Escalation reopened to in_review.")
                      }
                    >
                      Reopen Escalation (Admin Only)
                    </Button>
                  </div>
                )}
            </CardContent>
          </Card>

          {/* Decision History & Audit Timeline */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <History className="h-4 w-4 text-forest" />
                Escalation Decision History & Case Audit Timeline
              </CardTitle>
            </CardHeader>
            <CardContent className="grid gap-6 md:grid-cols-2 text-xs">
              <div className="space-y-2">
                <p className="font-semibold text-ink">
                  Escalation Decisions ({activeEscalation.decision_history?.length || 0})
                </p>
                {activeEscalation.decision_history &&
                activeEscalation.decision_history.length > 0 ? (
                  activeEscalation.decision_history.map((dec) => (
                    <div
                      key={dec.decision_id}
                      className="rounded border border-hairline bg-ivory p-2.5 space-y-1"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1">
                        <Badge variant="neutral">{dec.action_type}</Badge>
                        <span className="text-[11px] text-ink-muted">
                          {dec.from_status || "new"} → {dec.to_status || dec.from_status} • rev{" "}
                          {dec.case_revision}
                        </span>
                      </div>
                      <p className="text-ink">{dec.summary}</p>
                      <p className="text-[11px] text-ink-muted">
                        Actor: {dec.actor_role} ({dec.actor_user_id.slice(0, 8)}...)
                      </p>
                    </div>
                  ))
                ) : (
                  <p className="text-ink-muted">No append-only decision events yet.</p>
                )}
              </div>

              <div className="space-y-2">
                <p className="font-semibold text-ink">
                  Recent Audit Events ({detail.audit_logs.length})
                </p>
                <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
                  {detail.audit_logs
                    .slice()
                    .reverse()
                    .slice(0, 12)
                    .map((ev) => (
                      <div
                        key={ev.audit_id}
                        className="rounded border border-hairline bg-paper p-2 space-y-0.5"
                      >
                        <div className="flex items-center justify-between gap-1">
                          <span className="font-semibold text-ink">{ev.action}</span>
                          <span className="text-[11px] text-ink-muted">rev {ev.case_revision}</span>
                        </div>
                        <p className="text-[11px] text-ink-muted">
                          {ev.event_type} • {ev.actor_role}
                        </p>
                      </div>
                    ))}
                </div>
              </div>
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}

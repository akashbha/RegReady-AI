export interface ServiceStatusItem {
  service_name: string;
  provider: string;
  status: "configured" | "unconfigured" | "degraded";
  detail: string;
  required_env_vars: string[];
}

export interface ServicesHealthSummary {
  overall_mode: string;
  synthetic_fixtures_enabled: boolean;
  organizer_journey_confirmed: boolean;
  services: ServiceStatusItem[];
}

export interface LanguageOption {
  code: string;
  display_name: string;
  native_name: string;
  sarvam_supported: boolean;
}

export interface ModuleStatusEntry {
  module_id: string;
  name: string;
  package: string;
  phase1_state: string;
  current_state?: string;
  target_phase: string;
  responsibility: string;
}

export interface SourceManifestEntry {
  source_code: string;
  title: string;
  issuing_authority: string;
  version_label: string;
  is_synthetic: boolean;
  ingestion_status: string;
}

export interface SystemManifestResponse {
  phase: string;
  watermark_text: string;
  workflow_nodes: string[];
  modules: ModuleStatusEntry[];
  source_manifest: SourceManifestEntry[];
}

export interface EvaluationRunRecord {
  run_id: string;
  run_label: string;
  suite_name: string;
  total_cases: number;
  passed_cases: number;
  failed_cases: number;
  metrics: Record<string, unknown>;
  started_at: string;
  completed_at: string | null;
}

export interface EvaluationDashboardResponse {
  metrics_available: boolean;
  status_note: string;
  runs: EvaluationRunRecord[];
}

// ============================================================================
// Phase 2 Deterministic Engine Types
// ============================================================================

export interface BusinessFactVersion {
  version_id: string;
  fact_id: string;
  case_id: string;
  fact_key: string;
  data_type: string;
  version_no: number;
  normalized_value: unknown;
  raw_value: unknown;
  minor_units_paise: number | null;
  units: string | null;
  currency: string | null;
  is_explicit_null: boolean;
  source_evidence_ref: string;
  source_type: string;
  confirmation_status: string;
  verification_status: string;
  is_decision_critical: boolean;
  superseded_version_id: string | null;
  correction_reason: string | null;
  idempotency_key: string | null;
  timestamp: string;
}

export interface FactContradiction {
  contradiction_id: string;
  case_id: string;
  fact_key: string;
  version_a_id: string;
  version_b_id: string;
  conflict_description: string;
  resolution_status: "open" | "resolved";
  resolved_by_version_id: string | null;
  created_at: string;
  resolved_at: string | null;
}

export interface BusinessFactRecord {
  fact_id: string;
  case_id: string;
  fact_key: string;
  data_type: string;
  current_version_id: string | null;
  is_decision_critical: boolean;
  verification_status: string;
  versions: BusinessFactVersion[];
  open_contradictions: FactContradiction[];
}

export interface EvidenceSubmissionRecord {
  evidence_id: string;
  case_id: string;
  evidence_type: string;
  title: string;
  status: "verified" | "conflicting" | "rejected";
  sha256_hash: string | null;
  created_at: string;
}

export interface LedgerRequirementState {
  requirement_code: string;
  rule_id: string;
  rule_version: string;
  title: string;
  mandatory: boolean;
  applicability: "applicable" | "conditional" | "inapplicable" | "unresolved";
  fulfilment_status:
    | "satisfied"
    | "missing"
    | "unmet"
    | "conflicting"
    | "not_assessed"
    | "not_required";
  depends_on_facts: string[];
  required_evidence_types: string[];
  evidence_references: string[];
  missing_evidence_types: string[];
  citation_clause_refs: string[];
  source_reference: string;
  clause_reference: string;
  case_revision: number;
  is_ambiguous: boolean;
  rationale: string;
}

export interface RuleEvaluationResult {
  rule_id: string;
  rule_version: string;
  applicability_result: "true" | "false" | "unknown" | "conflict";
  condition_result: "true" | "false" | "unknown" | "conflict";
  dependency_blocked_by: string[];
  supporting_fact_versions: Record<string, string>;
  missing_facts: string[];
  unconfirmed_facts: string[];
  conflicting_facts: string[];
  source_reference: string;
  clause_reference: string;
  explanation: string;
}

export interface RequirementDiffItem {
  requirement_code: string;
  title: string;
  change_type: "added" | "removed" | "applicability_changed" | "fulfilment_changed";
  previous_state: string | null;
  new_state: string | null;
}

export interface PathDeltaSummary {
  delta_id: string;
  previous_execution_id: string | null;
  current_execution_id: string;
  trigger_reason: string;
  trigger_fact_key: string;
  trigger_version_id: string | null;
  previous_pathway: string | null;
  new_pathway: string | null;
  pathway_changed: boolean;
  affected_rule_ids: string[];
  preserved_rule_ids: string[];
  changes: RequirementDiffItem[];
  invalidated_pack_ids: string[];
  created_at: string;
}

export interface EvaluationSnapshot {
  execution_id: string;
  case_id: string;
  case_revision: number;
  ruleset_id: string;
  ruleset_version: string;
  evaluation_mode: "full" | "incremental";
  evaluated_pathway: string | null;
  rule_results: Record<string, RuleEvaluationResult>;
  ledger_items: LedgerRequirementState[];
  delta: PathDeltaSummary | null;
  executed_at: string;
}

export interface NextQuestionPrompt {
  fact_key: string | null;
  prompt_text: string;
  translation_key: string | null;
  reason_requirement_codes: string[];
  blocking_rule_ids: string[];
  is_decision_critical: boolean;
  language_code: string;
  expected_data_type: string | null;
  allowed_values: string[];
  units: string | null;
  currency: string | null;
  requires_human_escalation: boolean;
  escalation_reason: string | null;
}

export interface QuestionPlanResult {
  next_question: NextQuestionPrompt | null;
  pending_questions: NextQuestionPrompt[];
  excluded_inapplicable_facts: string[];
  already_confirmed_facts: string[];
  escalation_required: boolean;
  escalation_reason: string | null;
}

export interface EvidenceNode {
  node_id: string;
  node_type: string;
  label: string;
  metadata: Record<string, string>;
}

export interface EvidenceEdge {
  edge_id: string;
  from_type: string;
  from_id: string;
  relationship: string;
  to_type: string;
  to_id: string;
}

export interface RequirementExplanation {
  requirement_code: string;
  rule_id: string;
  rule_version: string;
  rule_result: string;
  supporting_facts: Record<string, Record<string, unknown>>;
  supporting_evidence_refs: string[];
  missing_inputs: string[];
  missing_evidence_types: string[];
  source_references: string[];
  unresolved_issues: string[];
  is_fully_supported: boolean;
}

export interface EvidenceGraphSnapshot {
  case_id: string;
  case_revision: number;
  nodes: EvidenceNode[];
  edges: EvidenceEdge[];
  explanations: RequirementExplanation[];
}

export interface ConfirmedFactSummary {
  fact_key: string;
  value: unknown;
  units: string | null;
  currency: string | null;
  verification_status: string;
  version_no: number;
  source_evidence_ref: string;
}

export interface StructuredDecisionPack {
  pack_id: string;
  case_id: string;
  case_revision: number;
  version_no: number;
  pack_type: "readiness_report" | "mock_application" | "escalation_dossier";
  status: "current" | "invalidated";
  readiness_outcome:
    | "needs_clarification"
    | "missing_information"
    | "missing_documents"
    | "prescribed_requirement_unmet"
    | "conflicting_evidence"
    | "human_clarification_required"
    | "ready_for_mock_preparation";
  evaluated_pathway: string | null;
  confirmed_facts: ConfirmedFactSummary[];
  requirement_ledger: LedgerRequirementState[];
  missing_information: string[];
  missing_evidence: string[];
  unmet_requirements: string[];
  conflicting_items: string[];
  source_references: string[];
  recommended_next_action: string;
  audit_references: string[];
  is_synthetic: boolean;
  synthetic_watermark: string;
  disclaimer: string;
  invalidated_reason: string | null;
  invalidated_at: string | null;
  created_at: string;
}

export interface EscalationSummary {
  case_id: string;
  trigger_reason: string;
  summary: string;
  unresolved_items: string[];
  status: string;
}

export interface AuditEventRecord {
  audit_id: string;
  case_id: string;
  actor_user_id: string;
  actor_role: string;
  event_type: string;
  action: string;
  case_revision: number;
  detail: Record<string, unknown>;
  created_at: string;
}

export interface BusinessCaseAggregate {
  case_id: string;
  case_code: string;
  owner_user_id: string;
  business_name: string;
  journey_id: string;
  journey_version: string;
  is_synthetic: boolean;
  preferred_language: string;
  case_revision: number;
  status: string;
  evaluated_pathway: string | null;
  facts: Record<string, BusinessFactRecord>;
  evidence_items: EvidenceSubmissionRecord[];
  latest_evaluation: EvaluationSnapshot | null;
  evaluation_history: EvaluationSnapshot[];
  delta_history: PathDeltaSummary[];
  latest_question_plan: QuestionPlanResult | null;
  latest_evidence_graph: EvidenceGraphSnapshot | null;
  packs: StructuredDecisionPack[];
  escalations: EscalationSummary[];
  audit_logs: AuditEventRecord[];
  created_at: string;
  updated_at: string;
}

export interface CaseSummaryResponse {
  case_id: string;
  case_code: string;
  business_name: string;
  journey_id: string;
  journey_version: string;
  is_synthetic: boolean;
  preferred_language: string;
  case_revision: number;
  status: string;
  evaluated_pathway: string | null;
  readiness_outcome: string | null;
}

export interface SyntheticScenarioBrief {
  scenario_id: string;
  title: string;
  category: string;
  business_name: string;
  description: string;
  expected_outcome: string;
  expected_pathway: string | null;
}

export interface FactSchemaDefinition {
  fact_key: string;
  label: string;
  data_type: string;
  units: string | null;
  currency: string | null;
  allowed_values: string[];
  is_decision_critical: boolean;
  description: string;
}

export interface SyntheticRulesetSummary {
  ruleset_id: string;
  ruleset_version: string;
  journey_id: string;
  is_synthetic: boolean;
  watermark_text: string;
  fact_schemas: Record<string, FactSchemaDefinition>;
  rules_count: number;
  source_clauses: Record<string, string>;
}

export class ApiRequestError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

const API_BASE = import.meta.env.VITE_API_BASE_URL || "";

async function requestJson<T>(
  path: string,
  options: {
    method?: string;
    token?: string | null;
    body?: unknown;
  } = {},
): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.token) {
    headers.Authorization = `Bearer ${options.token}`;
  }
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  const response = await fetch(`${API_BASE}${path}`, {
    method: options.method || "GET",
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });

  if (!response.ok) {
    let code = `http_${response.status}`;
    let message = `Backend request to ${path} failed with HTTP ${response.status}`;
    try {
      const payload = (await response.json()) as {
        detail?: string;
        error?: { code?: string; message?: string };
      };
      if (payload.error?.message) {
        code = payload.error.code || code;
        message = payload.error.message;
      } else if (payload.detail) {
        message = payload.detail;
      }
    } catch {
      // keep default HTTP status message
    }
    throw new ApiRequestError(response.status, code, message);
  }

  return (await response.json()) as T;
}

export const regreadyApi = {
  getServicesHealth: () => requestJson<ServicesHealthSummary>("/api/v1/health/services"),
  getLanguages: () => requestJson<LanguageOption[]>("/api/v1/languages"),
  getSystemManifest: () => requestJson<SystemManifestResponse>("/api/v1/system/manifest"),
  getEvaluationRuns: () => requestJson<EvaluationDashboardResponse>("/api/v1/evaluation/runs"),

  listCases: (token: string) => requestJson<CaseSummaryResponse[]>("/api/v1/cases", { token }),
  createCase: (token: string, business_name: string, preferred_language: string) =>
    requestJson<BusinessCaseAggregate>("/api/v1/cases", {
      method: "POST",
      token,
      body: { business_name, preferred_language },
    }),
  getCase: (token: string, caseId: string) =>
    requestJson<BusinessCaseAggregate>(`/api/v1/cases/${caseId}`, { token }),
  updateFact: (
    token: string,
    caseId: string,
    payload: {
      expected_revision: number;
      fact_key: string;
      value: unknown;
      is_explicit_null?: boolean;
      source_evidence_ref?: string;
      source_type?: string;
      confirmation_status?: string;
      verification_status?: string;
      correction_reason?: string | null;
      idempotency_key?: string | null;
      record_as_conflict_if_different?: boolean;
    },
  ) =>
    requestJson<BusinessCaseAggregate>(`/api/v1/cases/${caseId}/facts`, {
      method: "POST",
      token,
      body: payload,
    }),
  registerEvidence: (
    token: string,
    caseId: string,
    payload: {
      expected_revision: number;
      evidence_type: string;
      title: string;
      status: "verified" | "conflicting" | "rejected";
      idempotency_key?: string | null;
    },
  ) =>
    requestJson<BusinessCaseAggregate>(`/api/v1/cases/${caseId}/documents`, {
      method: "POST",
      token,
      body: payload,
    }),
  evaluateCase: (token: string, caseId: string, expected_revision: number) =>
    requestJson<BusinessCaseAggregate>(`/api/v1/cases/${caseId}/evaluate`, {
      method: "POST",
      token,
      body: { expected_revision },
    }),
  listSyntheticScenarios: (token: string) =>
    requestJson<SyntheticScenarioBrief[]>("/api/v1/synthetic/scenarios", { token }),
  getSyntheticRuleset: (token: string) =>
    requestJson<SyntheticRulesetSummary>("/api/v1/synthetic/ruleset", { token }),
  instantiateScenario: (token: string, scenarioId: string, apply_follow_up = true) =>
    requestJson<BusinessCaseAggregate>(
      `/api/v1/synthetic/scenarios/${scenarioId}/instantiate`,
      {
        method: "POST",
        token,
        body: { apply_follow_up },
      },
    ),
};

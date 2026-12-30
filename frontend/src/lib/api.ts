export interface ServiceStatusItem {
  service_name: string;
  provider: string;
  status:
    | "configured"
    | "unconfigured"
    | "degraded"
    | "configured_unverified"
    | "reachable"
    | "failing";
  detail: string;
  model?: string | null;
  last_checked_at?: string | null;
  last_latency_ms?: number | null;
  required_env_vars: string[];
}

export interface ProviderStatusReport {
  speech: ServiceStatusItem;
  llm: ServiceStatusItem;
  supabase_platform: ServiceStatusItem;
  supabase_auth_jwt: ServiceStatusItem;
  voice_streaming_enabled: boolean;
  ffmpeg_installed: boolean;
  max_audio_bytes: number;
  max_audio_duration_seconds: number;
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

export interface EvaluationCaseOutcome {
  case_result_id?: string | null;
  scenario_code: string;
  scenario_category: string;
  passed: boolean;
  status: "passed" | "failed" | "skipped" | "pending" | "provider_error";
  latency_ms: number | null;
  token_usage: Record<string, unknown>;
  estimated_cost_usd?: number | null;
  actual_output: Record<string, unknown>;
  failure_reason?: string | null;
}

export interface EvaluationRunRecord {
  run_id: string;
  run_label: string;
  suite_name: string;
  execution_mode?: string;
  dataset_version?: string | null;
  dataset_sha256?: string | null;
  git_commit_sha?: string | null;
  provider_config?: Record<string, unknown>;
  total_cases: number;
  passed_cases: number;
  failed_cases: number;
  skipped_cases?: number;
  pending_cases?: number;
  provider_error_cases?: number;
  metrics: Record<string, unknown>;
  case_results?: EvaluationCaseOutcome[];
  started_at: string;
  completed_at: string | null;
  triggered_by?: string | null;
}

export interface EvaluationDashboardResponse {
  metrics_available: boolean;
  environment?: string;
  organizer_journey_confirmed?: boolean;
  human_voice_recordings_count?: number;
  human_voice_evaluation_status?: string;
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

export interface ReadinessPdfArtifactMeta {
  storage_bucket: string;
  storage_object_path: string;
  filename: string;
  mime_type: string;
  sha256_hash: string;
  size_bytes: number;
  generated_at: string;
  case_revision: number;
  language_code: string;
}

export interface StructuredSourceCitation {
  source_id: string;
  clause_id: string | null;
  source_code: string;
  source_version: string;
  clause_ref: string;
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
  business_name?: string | null;
  journey_id?: string;
  journey_version?: string;
  ruleset_id?: string | null;
  ruleset_version?: string | null;
  pack_version_label?: string;
  is_complete_mock_package?: boolean;
  evaluated_pathway: string | null;
  confirmed_facts: ConfirmedFactSummary[];
  requirement_ledger: LedgerRequirementState[];
  missing_information: string[];
  missing_evidence: string[];
  unmet_requirements: string[];
  conflicting_items: string[];
  source_references: string[];
  cited_sources?: StructuredSourceCitation[];
  conditional_or_unmet_reasons?: string[];
  document_contradiction_summary?: string[];
  delta_summary?: string | null;
  escalation_reasons?: string[];
  permissible_next_actions?: string[];
  recommended_next_action: string;
  audit_references: string[];
  is_synthetic: boolean;
  synthetic_watermark: string;
  disclaimer: string;
  artifact?: ReadinessPdfArtifactMeta | null;
  invalidated_reason: string | null;
  invalidated_at: string | null;
  created_at: string;
}

export interface EscalationDecisionRecord {
  decision_id: string;
  escalation_id: string;
  case_id: string;
  action_type: string;
  from_status: string | null;
  to_status: string | null;
  actor_user_id: string;
  actor_role: string;
  assigned_reviewer_id: string | null;
  summary: string;
  details: Record<string, unknown>;
  case_revision: number;
  ruleset_version: string;
  created_at: string;
}

export interface EscalationDossierFactItem {
  fact_key: string;
  normalized_value: unknown;
  units: string | null;
  currency: string | null;
  version_no: number;
  version_id: string;
  verification_status: string;
  source_evidence_ref: string;
}

export interface EscalationDossierConflictItem {
  source: string;
  field_key: string;
  existing_value: string | null;
  conflicting_value: string | null;
  description: string;
}

export interface EscalationDossierRequirementItem {
  requirement_code: string;
  title: string;
  applicability: string;
  fulfilment: string;
  reason: string;
  source_reference: string;
  clause_reference: string;
}

export interface EscalationDossierCitationItem {
  source_id: string;
  source_code: string;
  source_version: string;
  clause_ref: string;
  excerpt?: string;
}

export interface EscalationDossierEdgeItem {
  edge_id: string;
  from_type: string;
  from_id: string;
  relationship: string;
  to_type: string;
  to_id: string;
}

export interface EscalationDossierPacket {
  dossier_id: string;
  escalation_id: string;
  case_id: string;
  case_code: string;
  business_name: string;
  journey_id: string;
  ruleset_version: string;
  case_revision: number;
  trigger_reason: string;
  summary: string;
  status: string;
  assigned_reviewer_id: string | null;
  confirmed_facts: EscalationDossierFactItem[];
  unconfirmed_fact_keys: string[];
  conflicting_evidence: EscalationDossierConflictItem[];
  applicable_requirements: EscalationDossierRequirementItem[];
  supporting_citations: EscalationDossierCitationItem[];
  missing_documents: string[];
  previous_decisions: EscalationDecisionRecord[];
  evidence_graph_links: EscalationDossierEdgeItem[];
  requested_questions: string[];
  clarification_response: string | null;
  permitted_next_actions: string[];
  is_synthetic: boolean;
  watermark_text: string;
  disclaimer: string;
  assembled_at: string;
}

export interface EscalationSummary {
  escalation_id?: string;
  case_id: string;
  trigger_reason: string;
  summary: string;
  unresolved_items: string[];
  status: string;
  assigned_reviewer_id?: string | null;
  reviewer_notes?: string | null;
  decision_json?: Record<string, unknown> | null;
  requested_questions?: string[];
  clarification_response?: string | null;
  dossier?: EscalationDossierPacket | null;
  decision_history?: EscalationDecisionRecord[];
  case_revision?: number;
  ruleset_version?: string;
  resolved_by?: string | null;
  resolved_at?: string | null;
  last_action_by?: string | null;
  last_action_at?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface ReviewerQueueItem {
  escalation_id: string;
  case_id: string;
  case_code: string;
  business_name: string;
  journey_id: string;
  preferred_language: string;
  case_status: string;
  case_revision: number;
  evaluated_pathway: string | null;
  trigger_reason: string;
  summary: string;
  unresolved_items: string[];
  status: string;
  assigned_reviewer_id: string | null;
  reviewer_notes: string | null;
  requested_questions: string[];
  clarification_response: string | null;
  resolved_by: string | null;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ReviewerQueueResponse {
  actor_user_id: string;
  actor_role: string;
  items: ReviewerQueueItem[];
  total_count: number;
  note: string;
}

export interface SanitizedReviewerDocumentMeta {
  document_id: string;
  document_type: string;
  original_filename: string;
  mime_type: string;
  file_size_bytes: number;
  sha256_hash: string;
  intake_status: string;
  rejection_reason: string | null;
  page_count: number | null;
  is_scanned: boolean;
  created_at: string;
}

export interface ReviewerCaseWorkspaceResponse {
  actor_user_id: string;
  actor_role: string;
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
  facts: Record<string, BusinessFactRecord>;
  evidence_items: EvidenceSubmissionRecord[];
  documents: SanitizedReviewerDocumentMeta[];
  document_extractions: DocumentExtractionRecord[];
  latest_evaluation: EvaluationSnapshot | null;
  delta_history: PathDeltaSummary[];
  latest_evidence_graph: EvidenceGraphSnapshot | null;
  packs: StructuredDecisionPack[];
  escalations: EscalationSummary[];
  dossiers: EscalationDossierPacket[];
  audit_logs: AuditEventRecord[];
  updated_at: string;
}

export interface EscalationActionResponse {
  case: BusinessCaseAggregate;
  escalation: EscalationSummary;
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

export interface SpeechEvidenceRecord {
  turn_id: string;
  case_id: string;
  case_revision: number;
  channel: "voice" | "text";
  provider_name: string;
  provider_model: string;
  requested_language: string;
  detected_language: string | null;
  language_detection_probability: number | null;
  raw_transcription: string;
  normalized_transcription: string | null;
  audio_duration_seconds: number | null;
  processing_latency_ms: number;
  provider_request_id: string | null;
  confidence_metadata: Record<string, number> | null;
  processing_status: string;
  timestamp: string;
}

export interface CandidateFactRecord {
  candidate_id: string;
  field_id: string;
  raw_extracted_value: string;
  normalized_value: unknown;
  minor_units_paise: number | null;
  value_type: string;
  currency: string | null;
  units: string | null;
  transcript_evidence_span: string;
  extraction_status: string;
  ambiguity_flags: string[];
  correction_target: string | null;
  requires_confirmation: boolean;
  clarification_reason: string | null;
  source_turn_id: string;
  source_case_revision: number;
  confirmation_state: string;
  created_at: string;
}

export interface VoiceProcessingMetric {
  metric_id: string;
  turn_id: string;
  channel: string;
  stt_status: string;
  llm_status: string;
  tts_status: string;
  stt_latency_ms: number | null;
  llm_latency_ms: number | null;
  rule_latency_ms: number | null;
  tts_latency_ms: number | null;
  end_to_end_latency_ms: number | null;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  stt_model: string | null;
  llm_model: string | null;
  tts_model: string | null;
  created_at: string;
}

export interface VoiceTurnResponse {
  case: BusinessCaseAggregate;
  turn_record: SpeechEvidenceRecord;
  intent: string;
  candidates: CandidateFactRecord[];
  discarded_candidates: Array<Record<string, string>>;
  requires_confirmation: boolean;
  response_text: string;
  response_language: string;
  tts_status: string;
  tts_error: string | null;
  audio_base64: string | null;
  audio_mime_type: string | null;
  metrics: VoiceProcessingMetric;
}

export interface ConfirmationTurnResponse {
  case: BusinessCaseAggregate;
  confirmed_fact_keys: string[];
  corrected_fact_keys: string[];
  rejected_candidate_ids: string[];
  response_text: string;
  response_language: string;
  tts_status: string;
  tts_error: string | null;
  audio_base64: string | null;
  audio_mime_type: string | null;
  metrics: VoiceProcessingMetric;
}

export interface SpeakResponse {
  audio_base64: string;
  mime_type: string;
  language_code: string;
  model: string;
  speaker: string;
  request_id: string | null;
  latency_ms: number;
}

export interface CaseDocumentRecord {
  document_id: string;
  case_id: string;
  uploaded_by: string;
  document_type: string;
  original_filename: string;
  mime_type: string;
  file_size_bytes: number;
  storage_bucket: string;
  storage_object_path: string;
  sha256_hash: string;
  intake_status: string;
  rejection_reason: string | null;
  created_at: string;
}

export interface DocumentQualityInspection {
  page_count: number;
  image_width: number | null;
  image_height: number | null;
  blur_laplacian_score: number | null;
  contrast_std: number | null;
  is_blurry: boolean;
  is_low_contrast: boolean;
  is_scanned: boolean;
  unreadable_pages: number[];
  wrong_category_warning: string | null;
  missing_required_fields: string[];
  quality_warnings: string[];
  ocr_backend_used: string | null;
}

export interface ExtractedDocumentField {
  field_id: string;
  raw_text: string;
  normalized_value: unknown;
  minor_units_paise: number | null;
  value_type: string;
  currency: string | null;
  units: string | null;
  document_id: string;
  page_number: number;
  bounding_box: number[] | null;
  extraction_note: string;
  confidence_metric: number | null;
  confidence_explanation: string | null;
}

export interface SpeechDocumentDiscrepancy {
  discrepancy_id: string;
  field_key: string;
  spoken_value: unknown;
  document_value: unknown;
  document_id: string;
  page_number: number;
  description: string;
}

export interface DocumentExtractionRecord {
  extraction_id: string;
  document_id: string;
  case_id: string;
  document_type: string;
  extractor_provider: string;
  extracted_text: string;
  quality: DocumentQualityInspection;
  extracted_fields: ExtractedDocumentField[];
  validation_errors: string[];
  discrepancies: SpeechDocumentDiscrepancy[];
  prompt_injection_flagged: boolean;
  reviewed_status: string;
  reviewed_by: string | null;
  confidence_notes?: string | null;
  created_at: string;
}

export interface DocumentExtractionActionResponse {
  case: BusinessCaseAggregate;
  extraction: DocumentExtractionRecord;
  voice_summary_text: string | null;
  audio_base64: string | null;
  audio_mime_type: string | null;
  tts_error: string | null;
}

export interface SignedDownloadUrl {
  signed_url: string;
  expires_in_seconds: number;
  bucket: string;
  object_path: string;
}

export interface RegulatorySourceRecord {
  source_id: string;
  source_code: string;
  title: string;
  issuing_authority: string;
  official_url: string | null;
  document_type: string;
  jurisdiction: string;
  publication_date: string | null;
  effective_date: string | null;
  retrieval_date: string;
  version_label: string;
  checksum_sha256: string;
  language: string;
  permitted_use: string;
  review_status: string;
  journey_code: string;
  environment_classification: string;
  is_synthetic: boolean;
  superseded_source_id: string | null;
  ingestion_status: string;
  created_by: string;
  reviewed_by: string | null;
  activated_by: string | null;
  activated_at: string | null;
  review_notes: string | null;
  created_at: string;
}

export interface SourceClauseChunk {
  clause_id: string;
  source_id: string;
  source_code: string;
  source_version: string;
  clause_ref: string;
  parent_clause_ref: string | null;
  section_title: string;
  clause_type: string;
  page_number: number;
  clause_text: string;
  clause_hash: string;
  preserved_tables: string[];
  cross_references: string[];
  embedding_model: string | null;
  embedding_version: string | null;
  embedding_dimension: number | null;
}

export interface SourceWithClausesResponse {
  source: RegulatorySourceRecord;
  clauses: SourceClauseChunk[];
  chunk_count: number;
  embedded_chunk_count: number;
  extraction_failures: string[];
}

export interface SourceUpdateImpactReport {
  source_id: string;
  source_code: string;
  new_version_label: string;
  affected_clause_refs: string[];
  impacted_rule_ids: string[];
  impacted_case_ids: string[];
  rules_marked_for_review: boolean;
  audit_note: string;
  created_at: string;
}

export interface SourceSupersedeResponse {
  superseded_source: RegulatorySourceRecord;
  new_source: RegulatorySourceRecord;
  impact_report: SourceUpdateImpactReport;
}

export interface RetrievedClauseItem {
  chunk: SourceClauseChunk;
  source: RegulatorySourceRecord;
  keyword_score: number;
  vector_score: number;
  fused_score: number;
  rank: number;
  retrieval_method: string;
}

export interface RetrievalResponse {
  query_original: string;
  query_normalized: string;
  numeric_tokens_preserved: boolean;
  mode: string;
  results: RetrievedClauseItem[];
  abstained: boolean;
  abstention_reason: string | null;
  filtered_out_count: number;
  candidate_pool_size: number;
  retrieval_latency_ms: number;
}

export interface CitationClaim {
  claim_text: string;
  classification: string;
  source_id: string;
  source_version: string;
  page_number: number;
  clause_ref: string;
  supporting_span: string;
}

export interface CitationGuardResult {
  valid_citations: CitationClaim[];
  rejected_citations: Array<{ citation: CitationClaim; reason: string }>;
  source_conflicts: Array<{
    topic_key: string;
    clause_a_ref: string;
    clause_b_ref: string;
    description: string;
  }>;
  source_conflict_detected: boolean;
  suppressed: boolean;
  suppression_reason: string | null;
  verified_explanation: string;
}

export interface KnowledgeQueryResponse {
  retrieval: RetrievalResponse;
  citation_guard: CitationGuardResult;
  answer_text: string;
  embedding_model_used: string | null;
  embedding_latency_ms: number;
  llm_model_used: string | null;
  llm_latency_ms: number;
  llm_total_tokens: number;
  audio_base64: string | null;
  audio_mime_type: string | null;
  tts_error: string | null;
  environment_classification: string;
  is_synthetic_environment: boolean;
}

export interface OCRCapabilityReport {
  tesseract_installed: boolean;
  tesseract_languages: string[];
  gemini_vision_configured: boolean;
  recommended_backend: string;
  notes: string;
}

export interface KnowledgeBenchmarksResponse {
  metrics_available: boolean;
  retrieval_benchmark: Record<string, unknown> | null;
  voice_benchmark: Record<string, unknown> | null;
  human_voice_recordings_count: number;
  human_voice_evaluation_status: string;
}

export interface WorkflowCheckpointRecord {
  checkpoint_id: string;
  thread_id: string;
  case_id: string;
  owner_user_id: string;
  schema_version: string;
  workflow_name: string;
  workflow_status: string;
  case_revision: number;
  ruleset_version: string;
  stale: boolean;
  stale_reason: string | null;
  pending_interrupts: unknown[];
  recoverable_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkflowStateResponse {
  case_id: string;
  case_revision: number;
  ruleset_version: string;
  has_checkpoint: boolean;
  checkpoint: WorkflowCheckpointRecord | null;
  pending_candidates: CandidateFactRecord[];
  next_question: NextQuestionPrompt | null;
}

export interface WorkflowStepResult {
  case: BusinessCaseAggregate;
  workflow_status: string;
  interrupted: boolean;
  interrupt_payload: Record<string, unknown> | null;
  checkpoint: WorkflowCheckpointRecord | null;
  turn_record: SpeechEvidenceRecord | null;
  intent: string;
  candidates: CandidateFactRecord[];
  confirmed_fact_keys: string[];
  corrected_fact_keys: string[];
  rejected_candidate_ids: string[];
  response_text: string;
  response_language: string;
  tts_status: string;
  tts_error: string | null;
  audio_base64: string | null;
  audio_mime_type: string | null;
  recoverable_error: string | null;
  metrics: VoiceProcessingMetric | null;
}

export interface GenerateReadinessPdfResponse {
  case: BusinessCaseAggregate;
  pack: StructuredDecisionPack;
  artifact: ReadinessPdfArtifactMeta;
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
  documents?: CaseDocumentRecord[];
  document_extractions?: DocumentExtractionRecord[];
  latest_evaluation: EvaluationSnapshot | null;
  evaluation_history: EvaluationSnapshot[];
  delta_history: PathDeltaSummary[];
  latest_question_plan: QuestionPlanResult | null;
  latest_evidence_graph: EvidenceGraphSnapshot | null;
  packs: StructuredDecisionPack[];
  escalations: EscalationSummary[];
  audit_logs: AuditEventRecord[];
  conversation_turns: SpeechEvidenceRecord[];
  pending_candidates: CandidateFactRecord[];
  processing_metrics: VoiceProcessingMetric[];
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
    timeoutMs?: number;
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
    signal: options.timeoutMs ? AbortSignal.timeout(options.timeoutMs) : undefined,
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
  getHealth: () => requestJson<{ status: string }>("/api/v1/health", { timeoutMs: 10000 }),
  getServicesHealth: () => requestJson<ServicesHealthSummary>("/api/v1/health/services"),
  getProviderStatus: () => requestJson<ProviderStatusReport>("/api/v1/health/providers"),
  probeLiveProviders: (token: string) =>
    requestJson<ProviderStatusReport>("/api/v1/health/providers/probe", {
      method: "POST",
      token,
    }),
  getLanguages: () => requestJson<LanguageOption[]>("/api/v1/languages"),
  getSystemManifest: () => requestJson<SystemManifestResponse>("/api/v1/system/manifest"),
  getEvaluationRuns: (token?: string) =>
    requestJson<EvaluationDashboardResponse>("/api/v1/evaluation/runs", { token }),
  getEvaluationRunDetail: (token: string, runId: string) =>
    requestJson<EvaluationRunRecord>(`/api/v1/evaluation/runs/${runId}`, { token }),
  executeEvaluationRun: (
    token: string,
    payload: { run_label?: string; suites?: string[] } = {},
  ) =>
    requestJson<EvaluationRunRecord>("/api/v1/evaluation/runs/execute", {
      method: "POST",
      token,
      body: payload,
    }),
  exportEvaluationRunBlob: async (
    token: string,
    runId: string,
    format: "json" | "csv",
  ): Promise<Blob> => {
    const res = await fetch(`${API_BASE}/api/v1/evaluation/runs/${runId}/export?format=${format}`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!res.ok) {
      throw new ApiRequestError(res.status, `http_${res.status}`, `Export failed (${res.status})`);
    }
    return res.blob();
  },

  listCases: (token: string) => requestJson<CaseSummaryResponse[]>("/api/v1/cases", { token, timeoutMs: 30000 }),
  createCase: (token: string, business_name: string, preferred_language: string) =>
    requestJson<BusinessCaseAggregate>("/api/v1/cases", {
      method: "POST",
      token,
      body: { business_name, preferred_language },
    }),
  getCase: (token: string, caseId: string) =>
    requestJson<BusinessCaseAggregate>(`/api/v1/cases/${caseId}`, { token, timeoutMs: 30000 }),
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
  evaluateCase: (token: string, caseId: string, expected_revision: number) =>
    requestJson<BusinessCaseAggregate>(`/api/v1/cases/${caseId}/evaluate`, {
      method: "POST",
      token,
      body: { expected_revision },
    }),
  listSyntheticScenarios: (token: string) =>
    requestJson<SyntheticScenarioBrief[]>("/api/v1/synthetic/scenarios", { token, timeoutMs: 30000 }),
  getSyntheticRuleset: (token: string) =>
    requestJson<SyntheticRulesetSummary>("/api/v1/synthetic/ruleset", { token, timeoutMs: 30000 }),
  instantiateScenario: (token: string, scenarioId: string, apply_follow_up = true) =>
    requestJson<BusinessCaseAggregate>(
      `/api/v1/synthetic/scenarios/${scenarioId}/instantiate`,
      {
        method: "POST",
        token,
        body: { apply_follow_up },
      },
    ),

  // Phase 3 Voice & Confirmation APIs
  submitVoiceTurn: async (
    token: string,
    caseId: string,
    form: FormData,
    signal?: AbortSignal,
  ): Promise<VoiceTurnResponse> => {
    const response = await fetch(`${API_BASE}/api/v1/cases/${caseId}/voice/turn`, {
      method: "POST",
      headers: {
        Accept: "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: form,
      signal,
    });
    if (!response.ok) {
      let code = `http_${response.status}`;
      let message = `Voice turn failed with HTTP ${response.status}`;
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
        // ignore JSON parse errors
      }
      throw new ApiRequestError(response.status, code, message);
    }
    return (await response.json()) as VoiceTurnResponse;
  },

  submitTextTurn: (
    token: string,
    caseId: string,
    payload: {
      expected_revision: number;
      text: string;
      language_code: string;
      idempotency_key?: string;
      synthesize_reply?: boolean;
    },
  ) =>
    requestJson<VoiceTurnResponse>(`/api/v1/cases/${caseId}/voice/text-turn`, {
      method: "POST",
      token,
      body: payload,
    }),

  confirmCandidates: (
    token: string,
    caseId: string,
    payload: {
      expected_revision: number;
      items: Array<{
        candidate_id: string;
        action: "confirm" | "correct" | "reject";
        corrected_value?: unknown;
        correction_reason?: string | null;
      }>;
      presented_candidate_ids?: string[];
      idempotency_key?: string;
      synthesize_reply?: boolean;
      verbalize_with_llm?: boolean;
    },
  ) =>
    requestJson<ConfirmationTurnResponse>(`/api/v1/cases/${caseId}/candidates/confirm`, {
      method: "POST",
      token,
      body: payload,
    }),

  speakText: (
    token: string,
    caseId: string,
    payload: { text: string; language_code: string; speaker?: string },
  ) =>
    requestJson<SpeakResponse>(`/api/v1/cases/${caseId}/voice/speak`, {
      method: "POST",
      token,
      body: payload,
    }),

  switchCaseLanguage: (
    token: string,
    caseId: string,
    expected_revision: number,
    language_code: string,
  ) =>
    requestJson<BusinessCaseAggregate>(`/api/v1/cases/${caseId}/language`, {
      method: "PATCH",
      token,
      body: { expected_revision, language_code },
    }),

  // Phase 4 Private Storage, DocIntel & SourceVault RAG APIs
  uploadCaseFile: async (
    token: string,
    caseId: string,
    form: FormData,
  ): Promise<{ case: BusinessCaseAggregate; document: CaseDocumentRecord }> => {
    const response = await fetch(`${API_BASE}/api/v1/cases/${caseId}/files/upload`, {
      method: "POST",
      headers: {
        Accept: "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: form,
    });
    if (!response.ok) {
      let code = `http_${response.status}`;
      let message = `Document upload failed with HTTP ${response.status}`;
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
        // ignore JSON parse failure
      }
      throw new ApiRequestError(response.status, code, message);
    }
    return (await response.json()) as {
      case: BusinessCaseAggregate;
      document: CaseDocumentRecord;
    };
  },

  extractCaseDocument: (token: string, caseId: string, documentId: string) =>
    requestJson<DocumentExtractionActionResponse>(
      `/api/v1/cases/${caseId}/files/${documentId}/extract`,
      {
        method: "POST",
        token,
      },
    ),

  resolveDocumentExtraction: (
    token: string,
    caseId: string,
    extractionId: string,
    payload: {
      expected_revision: number;
      action: "accept_document_facts" | "flag_conflict" | "reject_extraction";
      accepted_field_keys?: string[];
      override_conflicting_fields?: boolean;
      resolution_notes?: string;
      language_code?: string;
      synthesize_reply?: boolean;
      idempotency_key?: string;
    },
  ) =>
    requestJson<DocumentExtractionActionResponse>(
      `/api/v1/cases/${caseId}/extractions/${extractionId}/resolve`,
      {
        method: "POST",
        token,
        body: payload,
      },
    ),

  issueSignedDownloadUrl: (token: string, caseId: string, documentId: string) =>
    requestJson<SignedDownloadUrl>(
      `/api/v1/cases/${caseId}/files/${documentId}/signed-url`,
      {
        method: "POST",
        token,
        body: { expires_in_seconds: 30 },
      },
    ),

  listSources: (token: string) =>
    requestJson<RegulatorySourceRecord[]>("/api/v1/sources", { token, timeoutMs: 30000 }),

  getSourceDetail: (token: string, sourceId: string) =>
    requestJson<SourceWithClausesResponse>(`/api/v1/sources/${sourceId}`, { token }),

  registerCanonicalManifestDraft: (token: string) =>
    requestJson<SourceWithClausesResponse>("/api/v1/sources/canonical-manifest/draft", {
      method: "POST",
      token,
    }),

  ingestSource: async (token: string, form: FormData): Promise<SourceWithClausesResponse> => {
    const response = await fetch(`${API_BASE}/api/v1/sources/ingest`, {
      method: "POST",
      headers: {
        Accept: "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: form,
    });
    if (!response.ok) {
      let code = `http_${response.status}`;
      let message = `Source ingestion failed with HTTP ${response.status}`;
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
        // ignore JSON parse failure
      }
      throw new ApiRequestError(response.status, code, message);
    }
    return (await response.json()) as SourceWithClausesResponse;
  },

  reviewSource: (
    token: string,
    sourceId: string,
    payload: { approve: boolean; review_notes?: string },
  ) =>
    requestJson<RegulatorySourceRecord>(`/api/v1/sources/${sourceId}/review`, {
      method: "POST",
      token,
      body: payload,
    }),

  activateSource: (token: string, sourceId: string) =>
    requestJson<RegulatorySourceRecord>(`/api/v1/sources/${sourceId}/activate`, {
      method: "POST",
      token,
    }),

  supersedeSource: async (
    token: string,
    sourceId: string,
    form: FormData,
  ): Promise<SourceSupersedeResponse> => {
    const response = await fetch(`${API_BASE}/api/v1/sources/${sourceId}/supersede`, {
      method: "POST",
      headers: {
        Accept: "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: form,
    });
    if (!response.ok) {
      throw new ApiRequestError(
        response.status,
        `http_${response.status}`,
        `Source supersede failed with HTTP ${response.status}`,
      );
    }
    return (await response.json()) as SourceSupersedeResponse;
  },

  queryKnowledge: (
    token: string,
    payload: {
      query: string;
      journey_code?: string;
      case_id?: string | null;
      mode?: "keyword_only" | "vector_only" | "hybrid";
      top_k?: number;
      language_code?: string;
      speak_explanation?: boolean;
      synthesize_with_llm?: boolean;
    },
  ) =>
    requestJson<KnowledgeQueryResponse>("/api/v1/knowledge/query", {
      method: "POST",
      token,
      body: payload,
    }),

  getOcrCapabilities: (token: string) =>
    requestJson<OCRCapabilityReport>("/api/v1/ocr/capabilities", { token, timeoutMs: 30000 }),

  getKnowledgeBenchmarks: (token: string) =>
    requestJson<KnowledgeBenchmarksResponse>("/api/v1/evaluation/knowledge-benchmarks", {
      token,
    }),

  // Phase 5 Bounded LangGraph Workflow & Readiness PDF APIs
  getWorkflowState: (token: string, caseId: string) =>
    requestJson<WorkflowStateResponse>(`/api/v1/cases/${caseId}/workflow/state`, { token, timeoutMs: 30000 }),

  runWorkflowTextTurn: (
    token: string,
    caseId: string,
    payload: {
      expected_revision: number;
      text: string;
      language_code: string;
      idempotency_key?: string;
      synthesize_reply?: boolean;
      verbalize_with_llm?: boolean;
    },
  ) =>
    requestJson<WorkflowStepResult>(`/api/v1/cases/${caseId}/workflow/text-turn`, {
      method: "POST",
      token,
      body: payload,
    }),

  runWorkflowVoiceTurn: async (
    token: string,
    caseId: string,
    form: FormData,
    signal?: AbortSignal,
  ): Promise<WorkflowStepResult> => {
    const response = await fetch(`${API_BASE}/api/v1/cases/${caseId}/workflow/turn`, {
      method: "POST",
      headers: {
        Accept: "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: form,
      signal,
    });
    if (!response.ok) {
      let code = `http_${response.status}`;
      let message = `Workflow voice turn failed with HTTP ${response.status}`;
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
        // ignore JSON parse errors
      }
      throw new ApiRequestError(response.status, code, message);
    }
    return (await response.json()) as WorkflowStepResult;
  },

  resumeWorkflow: (
    token: string,
    caseId: string,
    payload: {
      expected_revision: number;
      items?: Array<{
        candidate_id: string;
        action: "confirm" | "correct" | "reject";
        corrected_value?: unknown;
        correction_reason?: string | null;
      }>;
      presented_candidate_ids?: string[];
      fact_key?: string | null;
      value?: unknown;
      is_explicit_null?: boolean;
      correction_reason?: string | null;
      idempotency_key?: string;
      synthesize_reply?: boolean;
      verbalize_with_llm?: boolean;
    },
  ) =>
    requestJson<WorkflowStepResult>(`/api/v1/cases/${caseId}/workflow/resume`, {
      method: "POST",
      token,
      body: payload,
    }),

  generateReadinessPdf: (
    token: string,
    caseId: string,
    packId: string,
    languageCode?: string,
  ) =>
    requestJson<GenerateReadinessPdfResponse>(
      `/api/v1/cases/${caseId}/readiness/${packId}/pdf`,
      {
        method: "POST",
        token,
        body: languageCode ? { language_code: languageCode } : undefined,
      },
    ),

  downloadEscalationPdf: async (
    token: string, caseId: string, escalationId: string, revision: number,
  ): Promise<Blob> => {
    const url = `${API_BASE}/api/v1/cases/${encodeURIComponent(caseId)}/escalations/${encodeURIComponent(escalationId)}/pdf?expected_revision=${revision}`;
    const response = await fetch(url, {
      headers: { Authorization: `Bearer ${token}`, Accept: "application/pdf" },
      cache: "no-store",
    });
    if (!response.ok || response.headers.get("content-type")?.split(";")[0] !== "application/pdf") {
      throw new Error("Review PDF unavailable");
    }
    return response.blob();
  },

  downloadReadinessPdfBlob: async (
    token: string,
    caseId: string,
    packId: string,
    historical = false,
  ): Promise<{ blob: Blob; filename: string }> => {
    const query = historical ? "?historical=true" : "";
    const response = await fetch(
      `${API_BASE}/api/v1/cases/${caseId}/readiness/${packId}/pdf/download${query}`,
      {
        method: "GET",
        headers: {
          Accept: "application/pdf",
          Authorization: `Bearer ${token}`,
        },
      },
    );
    if (!response.ok) {
      throw new ApiRequestError(
        response.status,
        `http_${response.status}`,
        `PDF download failed with HTTP ${response.status}`,
      );
    }
    const cd = response.headers.get("content-disposition") || "";
    const match = cd.match(/filename="?([^";]+)"?/i);
    const filename = match?.[1] || `RegReady-${packId.slice(0, 8)}.pdf`;
    const blob = await response.blob();
    return { blob, filename };
  },

  listReviewerQueue: (
    token: string,
    filters?: { status?: string; trigger_reason?: string; search?: string },
  ) => {
    const params = new URLSearchParams();
    if (filters?.status) params.set("status", filters.status);
    if (filters?.trigger_reason) params.set("trigger_reason", filters.trigger_reason);
    if (filters?.search) params.set("search", filters.search);
    const qs = params.toString();
    return requestJson<ReviewerQueueResponse>(
      `/api/v1/reviewer/queue${qs ? `?${qs}` : ""}`,
      { token, timeoutMs: 30000 },
    );
  },

  getReviewerCaseDetail: (token: string, caseId: string) =>
    requestJson<ReviewerCaseWorkspaceResponse>(`/api/v1/reviewer/cases/${caseId}`, { token, timeoutMs: 30000 }),

  requestEscalation: (
    token: string,
    caseId: string,
    payload: {
      expected_revision: number;
      trigger_reason?: string;
      summary: string;
      unresolved_items?: string[];
      idempotency_key?: string;
    },
  ) =>
    requestJson<EscalationActionResponse>(`/api/v1/cases/${caseId}/escalations/request`, {
      method: "POST",
      token,
      body: payload,
    }),

  assignEscalationReviewer: (
    token: string,
    caseId: string,
    payload: {
      assigned_reviewer_id: string | null;
      escalation_id?: string | null;
      expected_revision?: number | null;
      assignment_note?: string | null;
      idempotency_key?: string;
    },
  ) =>
    requestJson<BusinessCaseAggregate>(`/api/v1/cases/${caseId}/escalations/assign`, {
      method: "POST",
      token,
      body: payload,
    }),

  startEscalationReview: (
    token: string,
    caseId: string,
    escalationId: string,
    payload: {
      expected_revision: number;
      reviewer_notes?: string | null;
      idempotency_key?: string;
    },
  ) =>
    requestJson<EscalationActionResponse>(
      `/api/v1/cases/${caseId}/escalations/${escalationId}/start-review`,
      {
        method: "POST",
        token,
        body: payload,
      },
    ),

  requestEscalationClarification: (
    token: string,
    caseId: string,
    escalationId: string,
    payload: {
      expected_revision: number;
      requested_questions: string[];
      reviewer_notes: string;
      idempotency_key?: string;
    },
  ) =>
    requestJson<EscalationActionResponse>(
      `/api/v1/cases/${caseId}/escalations/${escalationId}/request-clarification`,
      {
        method: "POST",
        token,
        body: payload,
      },
    ),

  respondToEscalation: (
    token: string,
    caseId: string,
    escalationId: string,
    payload: {
      expected_revision: number;
      clarification_response: string;
      idempotency_key?: string;
    },
  ) =>
    requestJson<EscalationActionResponse>(
      `/api/v1/cases/${caseId}/escalations/${escalationId}/respond`,
      {
        method: "POST",
        token,
        body: payload,
      },
    ),

  reviewEscalationEvidence: (
    token: string,
    caseId: string,
    escalationId: string,
    payload: {
      expected_revision: number;
      extraction_id: string;
      disposition: "accepted" | "disputed" | "dismissed" | "pending_review";
      notes: string;
      idempotency_key?: string;
    },
  ) =>
    requestJson<BusinessCaseAggregate>(
      `/api/v1/cases/${caseId}/escalations/${escalationId}/evidence-review`,
      {
        method: "POST",
        token,
        body: payload,
      },
    ),

  resolveEscalation: (
    token: string,
    caseId: string,
    escalationId: string,
    payload: {
      expected_revision: number;
      outcome: string;
      reviewer_notes: string;
      cited_source_ids?: string[];
      cited_clause_refs?: string[];
      recommended_next_steps?: string[];
      idempotency_key?: string;
    },
  ) =>
    requestJson<EscalationActionResponse>(
      `/api/v1/cases/${caseId}/escalations/${escalationId}/resolve`,
      {
        method: "POST",
        token,
        body: payload,
      },
    ),

  reopenEscalation: (
    token: string,
    caseId: string,
    escalationId: string,
    payload: {
      expected_revision: number;
      reason: string;
      idempotency_key?: string;
    },
  ) =>
    requestJson<EscalationActionResponse>(
      `/api/v1/cases/${caseId}/escalations/${escalationId}/reopen`,
      {
        method: "POST",
        token,
        body: payload,
      },
    ),
};

-- RegReady AI — Phase 1 Initial PostgreSQL + pgvector Schema
-- Target: Supabase PostgreSQL 15/16
-- Note: Synthetic vs. official separation is enforced via explicit `is_synthetic` flags.

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- ============================================================================
-- Domain Enums
-- ============================================================================
DO $$ BEGIN
    CREATE TYPE public.user_role AS ENUM ('msme_applicant', 'reviewer', 'admin');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE public.case_status AS ENUM (
        'draft',
        'active',
        'awaiting_confirmation',
        'awaiting_documents',
        'escalated',
        'ready_for_mock_pack',
        'archived'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE public.fact_verification_status AS ENUM (
        'extracted_candidate',
        'user_confirmed',
        'document_supported',
        'conflicting',
        'superseded',
        'rejected'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE public.requirement_applicability AS ENUM (
        'applicable',
        'conditional',
        'inapplicable',
        'unresolved'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE public.requirement_fulfilment AS ENUM (
        'not_started',
        'missing_evidence',
        'conflicting_evidence',
        'satisfied',
        'unresolved_condition',
        'escalated'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE public.pack_status AS ENUM (
        'draft',
        'current',
        'invalidated',
        'exported'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- ============================================================================
-- Shared Timestamp Trigger
-- ============================================================================
CREATE OR REPLACE FUNCTION public.set_updated_at()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at = timezone('utc', now());
    RETURN NEW;
END;
$$;

-- ============================================================================
-- 1. User Profiles & RBAC Role Mapping
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.user_profiles (
    id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    role public.user_role NOT NULL DEFAULT 'msme_applicant',
    display_name text NOT NULL CHECK (char_length(display_name) BETWEEN 1 AND 120),
    preferred_language text NOT NULL DEFAULT 'en-IN',
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT timezone('utc', now())
);

DROP TRIGGER IF EXISTS trg_user_profiles_updated_at ON public.user_profiles;
CREATE TRIGGER trg_user_profiles_updated_at
BEFORE UPDATE ON public.user_profiles
FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- ============================================================================
-- 2. Regulatory Sources & Clause-Aware Knowledge Store
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.regulatory_sources (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source_code text NOT NULL,
    title text NOT NULL,
    issuing_authority text NOT NULL,
    jurisdiction text NOT NULL DEFAULT 'India',
    document_url text,
    version_label text NOT NULL,
    effective_date date,
    is_synthetic boolean NOT NULL DEFAULT true,
    checksum_sha256 text NOT NULL CHECK (checksum_sha256 ~ '^[a-f0-9]{64}$'),
    ingestion_status text NOT NULL DEFAULT 'pending' CHECK (ingestion_status IN ('pending', 'ingested', 'superseded', 'failed')),
    ingested_by uuid REFERENCES public.user_profiles(id),
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    UNIQUE (source_code, version_label)
);

CREATE TABLE IF NOT EXISTS public.source_clauses (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id uuid NOT NULL REFERENCES public.regulatory_sources(id) ON DELETE CASCADE,
    clause_ref text NOT NULL,
    section_title text NOT NULL DEFAULT '',
    clause_text text NOT NULL,
    clause_hash text NOT NULL CHECK (clause_hash ~ '^[a-f0-9]{64}$'),
    metadata_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    search_tsv tsvector GENERATED ALWAYS AS (
        to_tsvector('english', coalesce(section_title, '') || ' ' || clause_text)
    ) STORED,
    embedding vector(1536),
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    UNIQUE (source_id, clause_ref)
);

CREATE INDEX IF NOT EXISTS idx_source_clauses_tsv ON public.source_clauses USING GIN (search_tsv);
CREATE INDEX IF NOT EXISTS idx_source_clauses_source ON public.source_clauses (source_id);

-- ============================================================================
-- 3. Deterministic Rulesets
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.rulesets (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    ruleset_code text NOT NULL,
    version_label text NOT NULL,
    journey_code text NOT NULL,
    is_synthetic boolean NOT NULL DEFAULT true,
    review_status text NOT NULL DEFAULT 'draft' CHECK (review_status IN ('draft', 'reviewed', 'active', 'deprecated')),
    reviewed_by uuid REFERENCES public.user_profiles(id),
    reviewed_at timestamptz,
    rule_manifest_json jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    UNIQUE (ruleset_code, version_label)
);

-- ============================================================================
-- 4. Business Cases & Voice/Text Conversation Turns
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.business_cases (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_user_id uuid NOT NULL REFERENCES public.user_profiles(id) ON DELETE CASCADE,
    case_code text NOT NULL UNIQUE,
    business_name text NOT NULL CHECK (char_length(business_name) BETWEEN 1 AND 200),
    is_synthetic boolean NOT NULL DEFAULT true,
    journey_code text NOT NULL,
    preferred_language text NOT NULL DEFAULT 'en-IN',
    status public.case_status NOT NULL DEFAULT 'draft',
    active_ruleset_id uuid REFERENCES public.rulesets(id),
    langgraph_thread_id text,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_business_cases_owner ON public.business_cases (owner_user_id, updated_at DESC);

DROP TRIGGER IF EXISTS trg_business_cases_updated_at ON public.business_cases;
CREATE TRIGGER trg_business_cases_updated_at
BEFORE UPDATE ON public.business_cases
FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

CREATE TABLE IF NOT EXISTS public.conversation_turns (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id uuid NOT NULL REFERENCES public.business_cases(id) ON DELETE CASCADE,
    sequence_no integer NOT NULL CHECK (sequence_no >= 1),
    channel text NOT NULL CHECK (channel IN ('voice', 'text')),
    input_language text NOT NULL,
    raw_transcript text NOT NULL,
    edited_transcript text,
    stt_provider text,
    stt_latency_ms integer CHECK (stt_latency_ms IS NULL OR stt_latency_ms >= 0),
    prompt_injection_flagged boolean NOT NULL DEFAULT false,
    created_by uuid NOT NULL REFERENCES public.user_profiles(id),
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    UNIQUE (case_id, sequence_no)
);

-- ============================================================================
-- 5. Documents & Extractions (Created before Fact Versions for FK references)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.documents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id uuid NOT NULL REFERENCES public.business_cases(id) ON DELETE CASCADE,
    uploaded_by uuid NOT NULL REFERENCES public.user_profiles(id),
    document_type text NOT NULL,
    original_filename text NOT NULL CHECK (char_length(original_filename) BETWEEN 1 AND 255),
    mime_type text NOT NULL CHECK (mime_type IN ('application/pdf', 'image/jpeg', 'image/png')),
    file_size_bytes bigint NOT NULL CHECK (file_size_bytes > 0 AND file_size_bytes <= 10485760),
    storage_bucket text NOT NULL DEFAULT 'msme-documents',
    storage_object_path text NOT NULL UNIQUE,
    sha256_hash text NOT NULL CHECK (sha256_hash ~ '^[a-f0-9]{64}$'),
    intake_status text NOT NULL DEFAULT 'uploaded' CHECK (intake_status IN ('uploaded', 'scanning', 'extracted', 'rejected', 'failed')),
    rejection_reason text,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_documents_case ON public.documents (case_id, created_at DESC);

CREATE TABLE IF NOT EXISTS public.document_extractions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id uuid NOT NULL REFERENCES public.documents(id) ON DELETE CASCADE,
    case_id uuid NOT NULL REFERENCES public.business_cases(id) ON DELETE CASCADE,
    extractor_provider text NOT NULL,
    extracted_fields_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    validation_errors_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    reviewed_status text NOT NULL DEFAULT 'pending' CHECK (reviewed_status IN ('pending', 'accepted', 'conflicting', 'rejected')),
    reviewed_by uuid REFERENCES public.user_profiles(id),
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now())
);

-- ============================================================================
-- 6. Business Context Facts, Versions & Contradictions
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.business_facts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id uuid NOT NULL REFERENCES public.business_cases(id) ON DELETE CASCADE,
    fact_key text NOT NULL CHECK (fact_key ~ '^[a-z0-9_]+$'),
    current_version_id uuid,
    is_decision_critical boolean NOT NULL DEFAULT false,
    verification_status public.fact_verification_status NOT NULL DEFAULT 'extracted_candidate',
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    UNIQUE (case_id, fact_key)
);

DROP TRIGGER IF EXISTS trg_business_facts_updated_at ON public.business_facts;
CREATE TRIGGER trg_business_facts_updated_at
BEFORE UPDATE ON public.business_facts
FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

CREATE TABLE IF NOT EXISTS public.business_fact_versions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    fact_id uuid NOT NULL REFERENCES public.business_facts(id) ON DELETE CASCADE,
    case_id uuid NOT NULL REFERENCES public.business_cases(id) ON DELETE CASCADE,
    version_no integer NOT NULL CHECK (version_no >= 1),
    fact_value_json jsonb NOT NULL,
    value_type text NOT NULL CHECK (value_type IN ('string', 'number', 'boolean', 'date', 'array', 'object')),
    source_type text NOT NULL CHECK (source_type IN ('user_voice', 'user_text', 'user_edit', 'document', 'system')),
    source_turn_id uuid REFERENCES public.conversation_turns(id),
    source_document_id uuid REFERENCES public.documents(id),
    verification_status public.fact_verification_status NOT NULL,
    confirmed_by uuid REFERENCES public.user_profiles(id),
    confirmed_at timestamptz,
    superseded_by_version_id uuid REFERENCES public.business_fact_versions(id),
    change_reason text,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    UNIQUE (fact_id, version_no)
);

ALTER TABLE public.business_facts
    DROP CONSTRAINT IF EXISTS fk_business_facts_current_version,
    ADD CONSTRAINT fk_business_facts_current_version
    FOREIGN KEY (current_version_id) REFERENCES public.business_fact_versions(id) DEFERRABLE INITIALLY DEFERRED;

CREATE TABLE IF NOT EXISTS public.fact_contradictions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id uuid NOT NULL REFERENCES public.business_cases(id) ON DELETE CASCADE,
    fact_key text NOT NULL,
    version_a_id uuid NOT NULL REFERENCES public.business_fact_versions(id),
    version_b_id uuid NOT NULL REFERENCES public.business_fact_versions(id),
    conflict_description text NOT NULL,
    resolution_status text NOT NULL DEFAULT 'open' CHECK (resolution_status IN ('open', 'resolved', 'escalated')),
    resolved_by uuid REFERENCES public.user_profiles(id),
    resolution_note text,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    resolved_at timestamptz
);

CREATE INDEX IF NOT EXISTS idx_fact_contradictions_case_status ON public.fact_contradictions (case_id, resolution_status);

-- ============================================================================
-- 7. Rule Executions, Regulatory State Ledger, PathDelta & EvidenceGraph
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.rule_executions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id uuid NOT NULL REFERENCES public.business_cases(id) ON DELETE CASCADE,
    ruleset_id uuid NOT NULL REFERENCES public.rulesets(id),
    trigger_reason text NOT NULL,
    input_fact_snapshot_json jsonb NOT NULL,
    rule_id_list_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    outcome_summary_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    executed_at timestamptz NOT NULL DEFAULT timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_rule_executions_case ON public.rule_executions (case_id, executed_at DESC);

CREATE TABLE IF NOT EXISTS public.regulatory_state_ledger (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id uuid NOT NULL REFERENCES public.business_cases(id) ON DELETE CASCADE,
    requirement_code text NOT NULL,
    title text NOT NULL,
    applicability public.requirement_applicability NOT NULL,
    fulfilment_status public.requirement_fulfilment NOT NULL,
    depends_on_facts_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    citation_clause_ids_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    last_rule_execution_id uuid REFERENCES public.rule_executions(id),
    rationale text NOT NULL DEFAULT '',
    updated_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    UNIQUE (case_id, requirement_code)
);

DROP TRIGGER IF EXISTS trg_regulatory_state_ledger_updated_at ON public.regulatory_state_ledger;
CREATE TRIGGER trg_regulatory_state_ledger_updated_at
BEFORE UPDATE ON public.regulatory_state_ledger
FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

CREATE TABLE IF NOT EXISTS public.readiness_packs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id uuid NOT NULL REFERENCES public.business_cases(id) ON DELETE CASCADE,
    pack_type text NOT NULL CHECK (pack_type IN ('readiness_report', 'mock_application', 'escalation_dossier')),
    version_no integer NOT NULL CHECK (version_no >= 1),
    status public.pack_status NOT NULL DEFAULT 'draft',
    watermark_text text NOT NULL DEFAULT 'SYNTHETIC PROTOTYPE - NOT FOR OFFICIAL SUBMISSION',
    payload_json jsonb NOT NULL,
    rendered_artifact_path text,
    invalidated_reason text,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    invalidated_at timestamptz,
    UNIQUE (case_id, pack_type, version_no)
);

CREATE TABLE IF NOT EXISTS public.path_deltas (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id uuid NOT NULL REFERENCES public.business_cases(id) ON DELETE CASCADE,
    previous_execution_id uuid REFERENCES public.rule_executions(id),
    current_execution_id uuid NOT NULL REFERENCES public.rule_executions(id),
    trigger_fact_key text,
    trigger_version_id uuid REFERENCES public.business_fact_versions(id),
    delta_summary_json jsonb NOT NULL,
    invalidated_pack_ids_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_path_deltas_case ON public.path_deltas (case_id, created_at DESC);

CREATE TABLE IF NOT EXISTS public.evidence_edges (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id uuid NOT NULL REFERENCES public.business_cases(id) ON DELETE CASCADE,
    from_node_type text NOT NULL CHECK (from_node_type IN ('fact_version', 'document', 'source_clause', 'rule_execution', 'ledger_item')),
    from_node_id uuid NOT NULL,
    relationship_type text NOT NULL CHECK (relationship_type IN ('supports', 'contradicts', 'cites', 'evaluates', 'derives', 'invalidates')),
    to_node_type text NOT NULL CHECK (to_node_type IN ('fact_version', 'document', 'source_clause', 'rule_execution', 'ledger_item')),
    to_node_id uuid NOT NULL,
    metadata_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_evidence_edges_from ON public.evidence_edges (case_id, from_node_id);
CREATE INDEX IF NOT EXISTS idx_evidence_edges_to ON public.evidence_edges (case_id, to_node_id);

-- ============================================================================
-- 8. AuthorityBridge Escalations
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.escalation_cases (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id uuid NOT NULL REFERENCES public.business_cases(id) ON DELETE CASCADE,
    trigger_reason text NOT NULL CHECK (trigger_reason IN (
        'ambiguous_requirement',
        'conflicting_evidence',
        'unmet_condition',
        'prompt_injection_or_policy',
        'user_requested'
    )),
    summary text NOT NULL,
    unresolved_items_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'in_review', 'resolved', 'returned_to_user')),
    assigned_reviewer_id uuid REFERENCES public.user_profiles(id),
    reviewer_notes text,
    decision_json jsonb,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_escalation_cases_status ON public.escalation_cases (status, created_at);

DROP TRIGGER IF EXISTS trg_escalation_cases_updated_at ON public.escalation_cases;
CREATE TRIGGER trg_escalation_cases_updated_at
BEFORE UPDATE ON public.escalation_cases
FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- ============================================================================
-- 9. Evaluation Harness (Real Observed Benchmark Logs Only)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.evaluation_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_label text NOT NULL,
    suite_name text NOT NULL,
    provider_config_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    total_cases integer NOT NULL CHECK (total_cases >= 0),
    passed_cases integer NOT NULL CHECK (passed_cases >= 0),
    failed_cases integer NOT NULL CHECK (failed_cases >= 0),
    metrics_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    started_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    completed_at timestamptz,
    triggered_by uuid REFERENCES public.user_profiles(id)
);

CREATE TABLE IF NOT EXISTS public.evaluation_case_results (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES public.evaluation_runs(id) ON DELETE CASCADE,
    scenario_code text NOT NULL,
    scenario_category text NOT NULL,
    passed boolean NOT NULL,
    latency_ms integer CHECK (latency_ms IS NULL OR latency_ms >= 0),
    token_usage_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    estimated_cost_usd numeric(12, 6),
    actual_output_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    failure_reason text,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now())
);

-- ============================================================================
-- 10. Tamper-Resistant Append-Only Audit Log
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.audit_logs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    actor_user_id uuid REFERENCES public.user_profiles(id),
    actor_role text NOT NULL,
    case_id uuid REFERENCES public.business_cases(id) ON DELETE SET NULL,
    event_type text NOT NULL,
    entity_type text NOT NULL,
    entity_id uuid,
    action text NOT NULL,
    before_state_json jsonb,
    after_state_json jsonb,
    request_id text,
    ip_hash text,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_audit_logs_case ON public.audit_logs (case_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_logs_event ON public.audit_logs (event_type, created_at DESC);

CREATE OR REPLACE FUNCTION public.prevent_audit_log_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'audit_logs is append-only; UPDATE and DELETE are prohibited';
END;
$$;

DROP TRIGGER IF EXISTS trg_audit_logs_immutable ON public.audit_logs;
CREATE TRIGGER trg_audit_logs_immutable
BEFORE UPDATE OR DELETE ON public.audit_logs
FOR EACH ROW EXECUTE FUNCTION public.prevent_audit_log_mutation();

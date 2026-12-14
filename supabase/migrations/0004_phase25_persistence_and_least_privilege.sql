-- RegReady AI — Phase 2.5 Persistence Completion, Enum Parity & Least-Privilege Grants
-- Addresses findings from Stage A preflight review of 0001-0003:
-- 1. Aligns enum & CHECK constraints with Phase 2/3 domain models
-- 2. Adds Phase 2/3 persistence tables (case_evidence_submissions, case_candidate_facts, voice_processing_metrics)
-- 3. Extends conversation_turns, business_cases, business_fact_versions, audit_logs
-- 4. Revokes default TRUNCATE/TRIGGER/MAINTAIN ACLs from PUBLIC/anon and grants strict minimum per-table privileges to authenticated
-- 5. Adds owner-scoped INSERT/UPDATE RLS policies for deterministic engine tables (without using postgres BYPASSRLS)
-- 6. Adds least-privilege reviewer helper update & read protections

-- ============================================================================
-- 1. Enum & CHECK Constraint Parity with Phase 2/3 Domain Models
-- ============================================================================
ALTER TYPE public.fact_verification_status ADD VALUE IF NOT EXISTS 'unknown';
ALTER TYPE public.fact_verification_status ADD VALUE IF NOT EXISTS 'extracted';
ALTER TYPE public.fact_verification_status ADD VALUE IF NOT EXISTS 'evidence_supported';

ALTER TABLE public.business_fact_versions
    ADD COLUMN IF NOT EXISTS raw_value_json jsonb,
    ADD COLUMN IF NOT EXISTS minor_units_paise bigint,
    ADD COLUMN IF NOT EXISTS source_evidence_ref text NOT NULL DEFAULT 'turn:legacy',
    ADD COLUMN IF NOT EXISTS is_decision_critical boolean NOT NULL DEFAULT false;

ALTER TABLE public.business_fact_versions
    DROP CONSTRAINT IF EXISTS business_fact_versions_value_type_check,
    ADD CONSTRAINT business_fact_versions_value_type_check CHECK (
        value_type IN (
            'decimal_inr',
            'integer',
            'boolean',
            'date',
            'enum',
            'string',
            'number',
            'array',
            'object'
        )
    );

ALTER TABLE public.business_fact_versions
    DROP CONSTRAINT IF EXISTS business_fact_versions_source_type_check,
    ADD CONSTRAINT business_fact_versions_source_type_check CHECK (
        source_type IN (
            'user_voice',
            'user_text',
            'user_edit',
            'document',
            'system',
            'synthetic_fixture'
        )
    );

ALTER TABLE public.escalation_cases
    DROP CONSTRAINT IF EXISTS escalation_cases_trigger_reason_check,
    ADD CONSTRAINT escalation_cases_trigger_reason_check CHECK (
        trigger_reason IN (
            'ambiguous_requirement',
            'conflicting_evidence',
            'unmet_condition',
            'unmet_prescribed_condition',
            'unresolved_classification',
            'prohibited_certification_attempt',
            'prompt_injection_or_policy',
            'user_requested',
            'manual_reviewer_requested'
        )
    );

-- ============================================================================
-- 2. Extend Case, Conversation & Audit Tables for Full Aggregate Persistence
-- ============================================================================
ALTER TABLE public.business_cases
    ADD COLUMN IF NOT EXISTS journey_version text NOT NULL DEFAULT '1.0.0-synthetic',
    ADD COLUMN IF NOT EXISTS latest_question_plan_json jsonb,
    ADD COLUMN IF NOT EXISTS latest_evidence_graph_json jsonb,
    ADD COLUMN IF NOT EXISTS idempotency_keys_seen_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS idempotency_payloads_json jsonb NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE public.business_facts
    ADD COLUMN IF NOT EXISTS data_type text NOT NULL DEFAULT 'string';

ALTER TABLE public.conversation_turns
    ADD COLUMN IF NOT EXISTS provider_name text NOT NULL DEFAULT 'sarvam',
    ADD COLUMN IF NOT EXISTS provider_model text NOT NULL DEFAULT 'unknown',
    ADD COLUMN IF NOT EXISTS detected_language text,
    ADD COLUMN IF NOT EXISTS language_detection_probability double precision,
    ADD COLUMN IF NOT EXISTS normalized_transcription text,
    ADD COLUMN IF NOT EXISTS audio_duration_seconds double precision,
    ADD COLUMN IF NOT EXISTS provider_request_id text,
    ADD COLUMN IF NOT EXISTS confidence_metadata_json jsonb,
    ADD COLUMN IF NOT EXISTS processing_status text NOT NULL DEFAULT 'completed'
        CHECK (processing_status IN ('completed', 'failed', 'rejected_audio'));

ALTER TABLE public.audit_logs
    ADD COLUMN IF NOT EXISTS case_revision integer NOT NULL DEFAULT 0 CHECK (case_revision >= 0);

-- ============================================================================
-- 3. Phase 2.5 / 3 Supporting Case-Scoped Tables
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.case_evidence_submissions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id uuid NOT NULL REFERENCES public.business_cases(id) ON DELETE CASCADE,
    evidence_key text NOT NULL,
    evidence_type text NOT NULL,
    title text NOT NULL,
    status text NOT NULL DEFAULT 'verified' CHECK (status IN ('verified', 'conflicting', 'rejected')),
    storage_document_id uuid REFERENCES public.documents(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    UNIQUE (case_id, evidence_key)
);

CREATE INDEX IF NOT EXISTS idx_case_evidence_submissions_case
    ON public.case_evidence_submissions (case_id, created_at);

CREATE TABLE IF NOT EXISTS public.case_candidate_facts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id uuid NOT NULL REFERENCES public.business_cases(id) ON DELETE CASCADE,
    source_turn_id uuid REFERENCES public.conversation_turns(id) ON DELETE SET NULL,
    field_id text NOT NULL,
    raw_extracted_value text NOT NULL,
    normalized_value_json jsonb,
    minor_units_paise bigint,
    value_type text NOT NULL,
    currency text,
    units text,
    transcript_evidence_span text NOT NULL,
    extraction_status text NOT NULL,
    ambiguity_flags_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    correction_target text,
    requires_confirmation boolean NOT NULL DEFAULT true,
    clarification_reason text,
    source_case_revision integer NOT NULL DEFAULT 0 CHECK (source_case_revision >= 0),
    confirmation_state text NOT NULL DEFAULT 'unconfirmed'
        CHECK (confirmation_state IN ('unconfirmed', 'confirmed', 'corrected', 'rejected', 'stale')),
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_case_candidate_facts_case
    ON public.case_candidate_facts (case_id, confirmation_state);

CREATE TABLE IF NOT EXISTS public.voice_processing_metrics (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id uuid NOT NULL REFERENCES public.business_cases(id) ON DELETE CASCADE,
    turn_id text NOT NULL,
    channel text NOT NULL,
    stt_status text NOT NULL DEFAULT 'not_run',
    llm_status text NOT NULL DEFAULT 'not_run',
    tts_status text NOT NULL DEFAULT 'not_run',
    stt_latency_ms integer,
    llm_latency_ms integer,
    rule_latency_ms integer,
    tts_latency_ms integer,
    end_to_end_latency_ms integer,
    prompt_tokens integer NOT NULL DEFAULT 0 CHECK (prompt_tokens >= 0),
    completion_tokens integer NOT NULL DEFAULT 0 CHECK (completion_tokens >= 0),
    total_tokens integer NOT NULL DEFAULT 0 CHECK (total_tokens >= 0),
    stt_model text,
    llm_model text,
    tts_model text,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_voice_processing_metrics_case
    ON public.voice_processing_metrics (case_id, created_at);

ALTER TABLE public.case_evidence_submissions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.case_candidate_facts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.voice_processing_metrics ENABLE ROW LEVEL SECURITY;

-- ============================================================================
-- 4. Strict Reviewer Scoping & Protected Workflow Policies (TO regready_app_runtime)
-- ============================================================================
-- Scope reviewer visibility strictly to cases assigned to that reviewer (unassigned reviewers see 0 cases).
CREATE OR REPLACE FUNCTION public.can_review_case(target_case_id uuid)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, auth
AS $$
    SELECT (
        public.current_user_role() = 'admin'
        OR (
            public.current_user_role() = 'reviewer'
            AND EXISTS (
                SELECT 1
                FROM public.escalation_cases ec
                WHERE ec.case_id = target_case_id
                  AND ec.assigned_reviewer_id = auth.uid()
            )
        )
    );
$$;

-- Create restricted non-admin runtime role before referencing in GRANTS or policies
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'regready_app_runtime') THEN
        CREATE ROLE regready_app_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION;
    END IF;
END $$;

GRANT regready_app_runtime TO postgres;

REVOKE ALL ON FUNCTION public.can_review_case(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.can_review_case(uuid) TO authenticated, service_role, regready_app_runtime;
GRANT EXECUTE ON FUNCTION public.current_user_role() TO regready_app_runtime;
GRANT EXECUTE ON FUNCTION public.owns_case(uuid) TO regready_app_runtime;

-- Restrict direct Data API (authenticated) writes on workflow/decision tables by scoping writes to regready_app_runtime
DROP POLICY IF EXISTS business_cases_insert_owner ON public.business_cases;
CREATE POLICY business_cases_insert_owner
    ON public.business_cases FOR INSERT TO regready_app_runtime
    WITH CHECK (owner_user_id = auth.uid());

DROP POLICY IF EXISTS business_cases_update_owner ON public.business_cases;
CREATE POLICY business_cases_update_owner
    ON public.business_cases FOR UPDATE TO regready_app_runtime
    USING (owner_user_id = auth.uid())
    WITH CHECK (owner_user_id = auth.uid());

DROP POLICY IF EXISTS conversation_turns_owner_insert ON public.conversation_turns;
CREATE POLICY conversation_turns_owner_insert
    ON public.conversation_turns FOR INSERT TO regready_app_runtime
    WITH CHECK (public.owns_case(case_id) AND created_by = auth.uid());

DROP POLICY IF EXISTS documents_owner_insert ON public.documents;
CREATE POLICY documents_owner_insert
    ON public.documents FOR INSERT TO regready_app_runtime
    WITH CHECK (public.owns_case(case_id) AND uploaded_by = auth.uid());

DROP POLICY IF EXISTS business_facts_owner_write ON public.business_facts;
DROP POLICY IF EXISTS business_facts_owner_insert ON public.business_facts;
CREATE POLICY business_facts_owner_insert
    ON public.business_facts FOR INSERT TO regready_app_runtime
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS business_facts_owner_update ON public.business_facts;
CREATE POLICY business_facts_owner_update
    ON public.business_facts FOR UPDATE TO regready_app_runtime
    USING (public.owns_case(case_id))
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS business_fact_versions_owner_insert ON public.business_fact_versions;
CREATE POLICY business_fact_versions_owner_insert
    ON public.business_fact_versions FOR INSERT TO regready_app_runtime
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS escalation_cases_select ON public.escalation_cases;
CREATE POLICY escalation_cases_select
    ON public.escalation_cases FOR SELECT
    USING (
        public.owns_case(case_id)
        OR public.current_user_role() = 'admin'
        OR (public.current_user_role() = 'reviewer' AND assigned_reviewer_id = auth.uid())
    );

DROP POLICY IF EXISTS escalation_cases_owner_insert ON public.escalation_cases;
CREATE POLICY escalation_cases_owner_insert
    ON public.escalation_cases FOR INSERT TO regready_app_runtime
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS escalation_cases_reviewer_update ON public.escalation_cases;
CREATE POLICY escalation_cases_reviewer_update
    ON public.escalation_cases FOR UPDATE TO regready_app_runtime
    USING (
        public.current_user_role() = 'admin'
        OR (public.current_user_role() = 'reviewer' AND assigned_reviewer_id = auth.uid())
    )
    WITH CHECK (
        public.current_user_role() = 'admin'
        OR (public.current_user_role() = 'reviewer' AND assigned_reviewer_id = auth.uid())
    );

DROP POLICY IF EXISTS evaluation_runs_admin_insert ON public.evaluation_runs;
CREATE POLICY evaluation_runs_admin_insert
    ON public.evaluation_runs FOR INSERT TO regready_app_runtime
    WITH CHECK (public.current_user_role() = 'admin');

DROP POLICY IF EXISTS audit_logs_insert_auth ON public.audit_logs;
CREATE POLICY audit_logs_insert_auth
    ON public.audit_logs FOR INSERT TO regready_app_runtime
    WITH CHECK (auth.uid() IS NOT NULL AND actor_user_id = auth.uid());

-- Phase 2.5 tables + deterministic engine outputs: SELECT for owner/assigned-reviewer; INSERT/UPDATE strictly regready_app_runtime
DROP POLICY IF EXISTS case_evidence_submissions_select ON public.case_evidence_submissions;
CREATE POLICY case_evidence_submissions_select
    ON public.case_evidence_submissions FOR SELECT
    USING (public.owns_case(case_id) OR public.can_review_case(case_id));

DROP POLICY IF EXISTS case_evidence_submissions_owner_write ON public.case_evidence_submissions;
CREATE POLICY case_evidence_submissions_owner_write
    ON public.case_evidence_submissions FOR INSERT TO regready_app_runtime
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS case_evidence_submissions_owner_update ON public.case_evidence_submissions;
CREATE POLICY case_evidence_submissions_owner_update
    ON public.case_evidence_submissions FOR UPDATE TO regready_app_runtime
    USING (public.owns_case(case_id))
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS case_candidate_facts_select ON public.case_candidate_facts;
CREATE POLICY case_candidate_facts_select
    ON public.case_candidate_facts FOR SELECT
    USING (public.owns_case(case_id) OR public.can_review_case(case_id));

DROP POLICY IF EXISTS case_candidate_facts_owner_write ON public.case_candidate_facts;
CREATE POLICY case_candidate_facts_owner_write
    ON public.case_candidate_facts FOR INSERT TO regready_app_runtime
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS case_candidate_facts_owner_update ON public.case_candidate_facts;
CREATE POLICY case_candidate_facts_owner_update
    ON public.case_candidate_facts FOR UPDATE TO regready_app_runtime
    USING (public.owns_case(case_id))
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS voice_processing_metrics_select ON public.voice_processing_metrics;
CREATE POLICY voice_processing_metrics_select
    ON public.voice_processing_metrics FOR SELECT
    USING (public.owns_case(case_id) OR public.can_review_case(case_id));

DROP POLICY IF EXISTS voice_processing_metrics_owner_insert ON public.voice_processing_metrics;
CREATE POLICY voice_processing_metrics_owner_insert
    ON public.voice_processing_metrics FOR INSERT TO regready_app_runtime
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS rule_executions_owner_insert ON public.rule_executions;
CREATE POLICY rule_executions_owner_insert
    ON public.rule_executions FOR INSERT TO regready_app_runtime
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS regulatory_state_ledger_owner_insert ON public.regulatory_state_ledger;
CREATE POLICY regulatory_state_ledger_owner_insert
    ON public.regulatory_state_ledger FOR INSERT TO regready_app_runtime
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS regulatory_state_ledger_owner_update ON public.regulatory_state_ledger;
CREATE POLICY regulatory_state_ledger_owner_update
    ON public.regulatory_state_ledger FOR UPDATE TO regready_app_runtime
    USING (public.owns_case(case_id))
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS readiness_packs_owner_insert ON public.readiness_packs;
CREATE POLICY readiness_packs_owner_insert
    ON public.readiness_packs FOR INSERT TO regready_app_runtime
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS readiness_packs_owner_update ON public.readiness_packs;
CREATE POLICY readiness_packs_owner_update
    ON public.readiness_packs FOR UPDATE TO regready_app_runtime
    USING (public.owns_case(case_id))
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS path_deltas_owner_insert ON public.path_deltas;
CREATE POLICY path_deltas_owner_insert
    ON public.path_deltas FOR INSERT TO regready_app_runtime
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS evidence_edges_owner_insert ON public.evidence_edges;
CREATE POLICY evidence_edges_owner_insert
    ON public.evidence_edges FOR INSERT TO regready_app_runtime
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS fact_contradictions_owner_insert ON public.fact_contradictions;
CREATE POLICY fact_contradictions_owner_insert
    ON public.fact_contradictions FOR INSERT TO regready_app_runtime
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS fact_contradictions_owner_update ON public.fact_contradictions;
CREATE POLICY fact_contradictions_owner_update
    ON public.fact_contradictions FOR UPDATE TO regready_app_runtime
    USING (public.owns_case(case_id))
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS business_facts_admin_select ON public.business_facts;
CREATE POLICY business_facts_admin_select
    ON public.business_facts FOR SELECT
    USING (public.current_user_role() = 'admin');

-- ============================================================================
-- 5. Strict Least-Privilege Table & Schema Grants (Zero Data API Bypass)
-- ============================================================================
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    REVOKE ALL ON TABLES FROM PUBLIC, anon, authenticated, service_role, regready_app_runtime;

REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC, anon, authenticated, service_role, regready_app_runtime;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC, anon, authenticated, regready_app_runtime;

GRANT USAGE ON SCHEMA public TO authenticated, service_role, regready_app_runtime;
GRANT USAGE ON SCHEMA extensions TO authenticated, service_role, regready_app_runtime;

-- authenticated (PostgREST Data API users): READ-ONLY on owned/assigned rows; zero direct mutations on workflow outputs
GRANT SELECT ON ALL TABLES IN SCHEMA public TO authenticated;
GRANT INSERT, UPDATE ON public.user_profiles TO authenticated;

-- regready_app_runtime (FastAPI restricted NOBYPASSRLS runtime role): minimum table rights only
GRANT SELECT, INSERT, UPDATE ON
    public.user_profiles,
    public.business_cases,
    public.business_facts,
    public.fact_contradictions,
    public.regulatory_state_ledger,
    public.readiness_packs,
    public.documents,
    public.document_extractions,
    public.escalation_cases,
    public.case_evidence_submissions,
    public.case_candidate_facts,
    public.regulatory_sources,
    public.source_clauses,
    public.rulesets
    TO regready_app_runtime;

-- Append-only tables: SELECT + INSERT strictly (never UPDATE, DELETE, or TRUNCATE)
GRANT SELECT, INSERT ON
    public.conversation_turns,
    public.business_fact_versions,
    public.rule_executions,
    public.path_deltas,
    public.evidence_edges,
    public.voice_processing_metrics,
    public.evaluation_runs,
    public.evaluation_case_results,
    public.audit_logs
    TO regready_app_runtime;

-- Migration tracking table strictly blocked from all runtime/API roles
CREATE TABLE IF NOT EXISTS public.schema_migrations (
    version text PRIMARY KEY,
    filename text NOT NULL UNIQUE,
    checksum_sha256 text NOT NULL CHECK (checksum_sha256 ~ '^[a-f0-9]{64}$'),
    applied_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    applied_by text NOT NULL DEFAULT current_user
);

REVOKE ALL ON TABLE public.schema_migrations FROM PUBLIC, anon, authenticated, service_role, regready_app_runtime;

-- service_role retains minimum non-destructive admin-proxy access (never UPDATE/DELETE/TRUNCATE immutable tables)
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO service_role;
REVOKE ALL ON TABLE public.schema_migrations FROM service_role;
REVOKE UPDATE, DELETE, TRUNCATE ON public.audit_logs FROM service_role;
REVOKE UPDATE, DELETE, TRUNCATE ON public.business_fact_versions FROM service_role;

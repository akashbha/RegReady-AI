-- RegReady AI — Phase 2 Database Hardening & Deterministic Engine Columns
-- Adds:
-- 1. Optimistic case_revision concurrency column & idempotency keys
-- 2. Immutable business_fact_versions trigger + normalized fact metadata columns
-- 3. Ruleset environment_classification isolation constraint
-- 4. Extended requirement_fulfilment ledger enum values & readiness_packs decision outcomes
-- 5. Hardened SECURITY DEFINER search_path & explicit REVOKE/GRANT privileges

-- ============================================================================
-- 1. Extend Fulfilment Enum for Deterministic Ledger Axes
-- ============================================================================
ALTER TYPE public.requirement_fulfilment ADD VALUE IF NOT EXISTS 'missing';
ALTER TYPE public.requirement_fulfilment ADD VALUE IF NOT EXISTS 'unmet';
ALTER TYPE public.requirement_fulfilment ADD VALUE IF NOT EXISTS 'conflicting';
ALTER TYPE public.requirement_fulfilment ADD VALUE IF NOT EXISTS 'not_assessed';
ALTER TYPE public.requirement_fulfilment ADD VALUE IF NOT EXISTS 'not_required';

-- ============================================================================
-- 2. Ruleset Environment Classification Guard
-- ============================================================================
ALTER TABLE public.rulesets
    ADD COLUMN IF NOT EXISTS environment_classification text NOT NULL DEFAULT 'synthetic_dev'
        CHECK (environment_classification IN ('synthetic_dev', 'official_production')),
    ADD COLUMN IF NOT EXISTS schema_version text NOT NULL DEFAULT '2.0.0';

ALTER TABLE public.rulesets
    DROP CONSTRAINT IF EXISTS chk_rulesets_synthetic_env_match,
    ADD CONSTRAINT chk_rulesets_synthetic_env_match CHECK (
        (is_synthetic = true AND environment_classification = 'synthetic_dev')
        OR (is_synthetic = false AND environment_classification = 'official_production')
    );

-- ============================================================================
-- 3. Optimistic Concurrency & Idempotency Columns
-- ============================================================================
ALTER TABLE public.business_cases
    ADD COLUMN IF NOT EXISTS case_revision integer NOT NULL DEFAULT 0 CHECK (case_revision >= 0),
    ADD COLUMN IF NOT EXISTS evaluated_pathway_code text;

ALTER TABLE public.business_fact_versions
    ADD COLUMN IF NOT EXISTS units text,
    ADD COLUMN IF NOT EXISTS currency text,
    ADD COLUMN IF NOT EXISTS is_explicit_null boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS confirmation_status text NOT NULL DEFAULT 'unconfirmed'
        CHECK (confirmation_status IN ('unconfirmed', 'confirmed', 'confirmed_negative', 'rejected')),
    ADD COLUMN IF NOT EXISTS idempotency_key text;

CREATE UNIQUE INDEX IF NOT EXISTS idx_fact_versions_idempotency
    ON public.business_fact_versions (case_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

ALTER TABLE public.rule_executions
    ADD COLUMN IF NOT EXISTS case_revision integer NOT NULL DEFAULT 0 CHECK (case_revision >= 0),
    ADD COLUMN IF NOT EXISTS idempotency_key text,
    ADD COLUMN IF NOT EXISTS evaluation_mode text NOT NULL DEFAULT 'full'
        CHECK (evaluation_mode IN ('full', 'incremental'));

CREATE UNIQUE INDEX IF NOT EXISTS idx_rule_executions_idempotency
    ON public.rule_executions (case_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

ALTER TABLE public.regulatory_state_ledger
    ADD COLUMN IF NOT EXISTS case_revision integer NOT NULL DEFAULT 0 CHECK (case_revision >= 0),
    ADD COLUMN IF NOT EXISTS source_reference text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS clause_reference text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS evidence_references_json jsonb NOT NULL DEFAULT '[]'::jsonb;

ALTER TABLE public.readiness_packs
    ADD COLUMN IF NOT EXISTS case_revision integer NOT NULL DEFAULT 0 CHECK (case_revision >= 0),
    ADD COLUMN IF NOT EXISTS readiness_outcome text NOT NULL DEFAULT 'needs_clarification'
        CHECK (readiness_outcome IN (
            'needs_clarification',
            'missing_information',
            'missing_documents',
            'prescribed_requirement_unmet',
            'conflicting_evidence',
            'human_clarification_required',
            'ready_for_mock_preparation'
        ));

-- ============================================================================
-- 4. Immutable business_fact_versions Trigger & Safe Function Search Paths
-- ============================================================================
CREATE OR REPLACE FUNCTION public.set_updated_at()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public
AS $$
BEGIN
    NEW.updated_at = timezone('utc', now());
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION public.prevent_audit_log_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public
AS $$
BEGIN
    RAISE EXCEPTION 'audit_logs is append-only; UPDATE and DELETE are prohibited';
END;
$$;

CREATE OR REPLACE FUNCTION public.prevent_fact_version_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public
AS $$
BEGIN
    RAISE EXCEPTION 'business_fact_versions is immutable; append a new version instead';
END;
$$;

DROP TRIGGER IF EXISTS trg_business_fact_versions_immutable ON public.business_fact_versions;
CREATE TRIGGER trg_business_fact_versions_immutable
BEFORE UPDATE OR DELETE ON public.business_fact_versions
FOR EACH ROW EXECUTE FUNCTION public.prevent_fact_version_mutation();

-- ============================================================================
-- 5. Lock Down SECURITY DEFINER Function Execute Grants
-- ============================================================================
REVOKE ALL ON FUNCTION public.current_user_role() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.owns_case(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.can_review_case(uuid) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.current_user_role() TO authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.owns_case(uuid) TO authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.can_review_case(uuid) TO authenticated, service_role;

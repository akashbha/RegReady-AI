-- RegReady AI — Phase 5 Schema: Bounded LangGraph Checkpoints & Readiness PDF Artifacts
-- REQUIRES EXPLICIT PREFLIGHT REVIEW AND APPROVAL BEFORE REMOTE EXECUTION.
-- Preserves 0001-0006 immutability, least-privilege regready_app_runtime, & private buckets.

-- ============================================================================
-- 1. Bounded LangGraph Workflow Checkpoints (No audio, secrets, or JWTs)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.workflow_checkpoints (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id text NOT NULL,
    checkpoint_ns text NOT NULL DEFAULT '',
    checkpoint_id text NOT NULL,
    parent_checkpoint_id text,
    case_id uuid NOT NULL REFERENCES public.business_cases(id) ON DELETE CASCADE,
    owner_user_id uuid NOT NULL REFERENCES public.user_profiles(id),
    schema_version text NOT NULL DEFAULT 'regready_lg_v1'
        CHECK (btrim(schema_version) <> ''),
    workflow_name text NOT NULL DEFAULT 'regready_case_navigator',
    workflow_status text NOT NULL CHECK (
        workflow_status IN (
            'running',
            'awaiting_confirmation',
            'awaiting_clarification',
            'awaiting_documents',
            'conflicting_evidence',
            'escalated',
            'ready_for_mock_preparation',
            'stale_checkpoint',
            'completed',
            'failed_recoverable'
        )
    ),
    case_revision integer NOT NULL CHECK (case_revision >= 0),
    ruleset_version text NOT NULL,
    checkpoint_json jsonb NOT NULL,
    metadata_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    writes_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    UNIQUE (thread_id, checkpoint_ns, checkpoint_id)
);

CREATE INDEX IF NOT EXISTS idx_workflow_checkpoints_case_latest
    ON public.workflow_checkpoints (case_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_workflow_checkpoints_thread_ns
    ON public.workflow_checkpoints (thread_id, checkpoint_ns, created_at DESC);

DROP TRIGGER IF EXISTS trg_workflow_checkpoints_updated_at ON public.workflow_checkpoints;
CREATE TRIGGER trg_workflow_checkpoints_updated_at
BEFORE UPDATE ON public.workflow_checkpoints
FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE public.workflow_checkpoints ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS workflow_checkpoints_select ON public.workflow_checkpoints;
CREATE POLICY workflow_checkpoints_select
    ON public.workflow_checkpoints FOR SELECT
    USING (public.owns_case(case_id) OR public.can_review_case(case_id));

DROP POLICY IF EXISTS workflow_checkpoints_owner_insert ON public.workflow_checkpoints;
CREATE POLICY workflow_checkpoints_owner_insert
    ON public.workflow_checkpoints FOR INSERT TO regready_app_runtime
    WITH CHECK (
        public.owns_case(case_id)
        AND owner_user_id = auth.uid()
    );

DROP POLICY IF EXISTS workflow_checkpoints_owner_update ON public.workflow_checkpoints;
CREATE POLICY workflow_checkpoints_owner_update
    ON public.workflow_checkpoints FOR UPDATE TO regready_app_runtime
    USING (
        public.owns_case(case_id)
        AND owner_user_id = auth.uid()
    )
    WITH CHECK (
        public.owns_case(case_id)
        AND owner_user_id = auth.uid()
    );

GRANT SELECT ON public.workflow_checkpoints TO authenticated;
GRANT SELECT, INSERT, UPDATE ON public.workflow_checkpoints TO regready_app_runtime;
GRANT SELECT, INSERT, UPDATE ON public.workflow_checkpoints TO service_role;

-- ============================================================================
-- 2. Readiness Pack Private PDF Artifact Metadata & Provenance
-- ============================================================================
ALTER TABLE public.readiness_packs
    ADD COLUMN IF NOT EXISTS artifact_storage_bucket text,
    ADD COLUMN IF NOT EXISTS artifact_storage_path text,
    ADD COLUMN IF NOT EXISTS artifact_filename text,
    ADD COLUMN IF NOT EXISTS artifact_mime_type text,
    ADD COLUMN IF NOT EXISTS artifact_sha256 text,
    ADD COLUMN IF NOT EXISTS artifact_size_bytes bigint,
    ADD COLUMN IF NOT EXISTS artifact_generated_at timestamptz,
    ADD COLUMN IF NOT EXISTS artifact_case_revision integer,
    ADD COLUMN IF NOT EXISTS artifact_language text;

ALTER TABLE public.readiness_packs
    DROP CONSTRAINT IF EXISTS chk_readiness_packs_artifact_bucket,
    ADD CONSTRAINT chk_readiness_packs_artifact_bucket CHECK (
        artifact_storage_bucket IS NULL
        OR artifact_storage_bucket = 'readiness-artifacts'
    ),
    DROP CONSTRAINT IF EXISTS chk_readiness_packs_artifact_mime,
    ADD CONSTRAINT chk_readiness_packs_artifact_mime CHECK (
        artifact_mime_type IS NULL
        OR artifact_mime_type = 'application/pdf'
    ),
    DROP CONSTRAINT IF EXISTS chk_readiness_packs_artifact_sha256,
    ADD CONSTRAINT chk_readiness_packs_artifact_sha256 CHECK (
        artifact_sha256 IS NULL
        OR artifact_sha256 ~ '^[a-f0-9]{64}$'
    ),
    DROP CONSTRAINT IF EXISTS chk_readiness_packs_artifact_size,
    ADD CONSTRAINT chk_readiness_packs_artifact_size CHECK (
        artifact_size_bytes IS NULL
        OR artifact_size_bytes > 0
    ),
    DROP CONSTRAINT IF EXISTS chk_readiness_packs_artifact_completeness,
    ADD CONSTRAINT chk_readiness_packs_artifact_completeness CHECK (
        (
            artifact_storage_path IS NULL
            AND artifact_sha256 IS NULL
            AND artifact_size_bytes IS NULL
        )
        OR (
            artifact_storage_bucket = 'readiness-artifacts'
            AND artifact_storage_path IS NOT NULL
            AND btrim(artifact_storage_path) <> ''
            AND artifact_filename IS NOT NULL
            AND artifact_mime_type = 'application/pdf'
            AND artifact_sha256 IS NOT NULL
            AND artifact_size_bytes IS NOT NULL
            AND artifact_generated_at IS NOT NULL
            AND artifact_case_revision IS NOT NULL
        )
    );

CREATE OR REPLACE FUNCTION public.protect_readiness_pack_artifact_invalidation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public
AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF OLD.status = 'invalidated' AND NEW.status <> 'invalidated' THEN
            RAISE EXCEPTION 'Invalidated readiness packs cannot be restored as current';
        END IF;
        IF OLD.artifact_sha256 IS NOT NULL
           AND NEW.artifact_sha256 IS DISTINCT FROM OLD.artifact_sha256 THEN
            RAISE EXCEPTION 'Existing readiness PDF artifact SHA-256 cannot be overwritten; generate a new pack version';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_readiness_packs_protect_artifacts ON public.readiness_packs;
CREATE TRIGGER trg_readiness_packs_protect_artifacts
BEFORE UPDATE ON public.readiness_packs
FOR EACH ROW EXECUTE FUNCTION public.protect_readiness_pack_artifact_invalidation();

REVOKE ALL ON FUNCTION public.protect_readiness_pack_artifact_invalidation() FROM PUBLIC;

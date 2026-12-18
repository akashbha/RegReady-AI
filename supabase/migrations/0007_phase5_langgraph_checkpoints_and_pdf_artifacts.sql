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
    UNIQUE (thread_id, checkpoint_ns, checkpoint_id),
    CONSTRAINT chk_workflow_checkpoints_thread_matches_case CHECK (thread_id = case_id::text)
);

CREATE OR REPLACE FUNCTION public.enforce_workflow_checkpoint_integrity()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public
AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM public.business_cases bc
        WHERE bc.id = NEW.case_id
          AND bc.owner_user_id = NEW.owner_user_id
    ) THEN
        RAISE EXCEPTION 'Workflow checkpoint owner_user_id must match business_cases.owner_user_id';
    END IF;

    IF TG_OP = 'UPDATE' THEN
        IF NEW.thread_id IS DISTINCT FROM OLD.thread_id
           OR NEW.checkpoint_ns IS DISTINCT FROM OLD.checkpoint_ns
           OR NEW.checkpoint_id IS DISTINCT FROM OLD.checkpoint_id
           OR NEW.case_id IS DISTINCT FROM OLD.case_id
           OR NEW.owner_user_id IS DISTINCT FROM OLD.owner_user_id THEN
            RAISE EXCEPTION 'Workflow checkpoint identity fields cannot be reassigned';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_workflow_checkpoints_integrity ON public.workflow_checkpoints;
CREATE TRIGGER trg_workflow_checkpoints_integrity
BEFORE INSERT OR UPDATE ON public.workflow_checkpoints
FOR EACH ROW EXECUTE FUNCTION public.enforce_workflow_checkpoint_integrity();

REVOKE ALL ON FUNCTION public.enforce_workflow_checkpoint_integrity() FROM PUBLIC;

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
            artifact_storage_bucket IS NULL
            AND artifact_storage_path IS NULL
            AND artifact_filename IS NULL
            AND artifact_mime_type IS NULL
            AND artifact_sha256 IS NULL
            AND artifact_size_bytes IS NULL
            AND artifact_generated_at IS NULL
            AND artifact_case_revision IS NULL
            AND artifact_language IS NULL
        )
        OR (
            artifact_storage_bucket IS NOT NULL
            AND artifact_storage_bucket = 'readiness-artifacts'
            AND artifact_storage_path IS NOT NULL
            AND artifact_storage_path ~ '^[^/]+/[^/]+/[^/]+/[^/]+\.pdf$'
            AND artifact_filename IS NOT NULL
            AND btrim(artifact_filename) <> ''
            AND artifact_mime_type IS NOT NULL
            AND artifact_mime_type = 'application/pdf'
            AND artifact_sha256 IS NOT NULL
            AND artifact_sha256 ~ '^[a-f0-9]{64}$'
            AND artifact_size_bytes IS NOT NULL
            AND artifact_size_bytes > 0
            AND artifact_generated_at IS NOT NULL
            AND artifact_case_revision IS NOT NULL
            AND artifact_case_revision >= 0
            AND artifact_language IS NOT NULL
            AND btrim(artifact_language) <> ''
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
        IF OLD.status = 'invalidated'
           AND OLD.artifact_sha256 IS NULL
           AND NEW.artifact_sha256 IS NOT NULL THEN
            RAISE EXCEPTION 'Cannot attach a new current PDF artifact to an invalidated readiness pack';
        END IF;
        IF OLD.artifact_sha256 IS NOT NULL THEN
            IF NEW.case_id IS DISTINCT FROM OLD.case_id
               OR NEW.pack_type IS DISTINCT FROM OLD.pack_type
               OR NEW.version_no IS DISTINCT FROM OLD.version_no
               OR NEW.case_revision IS DISTINCT FROM OLD.case_revision
               OR NEW.artifact_storage_bucket IS DISTINCT FROM OLD.artifact_storage_bucket
               OR NEW.artifact_storage_path IS DISTINCT FROM OLD.artifact_storage_path
               OR NEW.artifact_filename IS DISTINCT FROM OLD.artifact_filename
               OR NEW.artifact_mime_type IS DISTINCT FROM OLD.artifact_mime_type
               OR NEW.artifact_sha256 IS DISTINCT FROM OLD.artifact_sha256
               OR NEW.artifact_size_bytes IS DISTINCT FROM OLD.artifact_size_bytes
               OR NEW.artifact_generated_at IS DISTINCT FROM OLD.artifact_generated_at
               OR NEW.artifact_case_revision IS DISTINCT FROM OLD.artifact_case_revision
               OR NEW.artifact_language IS DISTINCT FROM OLD.artifact_language THEN
                RAISE EXCEPTION 'Existing readiness PDF artifact SHA-256 and identity metadata cannot be overwritten; generate a new pack version';
            END IF;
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

-- RegReady AI — Migration 0008: Narrowly Scoped auth.uid() Compatibility Helper for Triggers
-- Preserves applied migrations 0001-0007 unmodified, does not grant schema auth USAGE
-- to regready_app_runtime, and does not touch auth.users or RLS ownership boundaries.

-- 1. Narrowly scoped SECURITY DEFINER helper returning only auth.uid()
CREATE OR REPLACE FUNCTION public.current_auth_uid()
RETURNS uuid
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, auth
AS $$
    SELECT auth.uid();
$$;

REVOKE ALL ON FUNCTION public.current_auth_uid() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.current_auth_uid() FROM anon;
REVOKE ALL ON FUNCTION public.current_auth_uid() FROM authenticated;
GRANT EXECUTE ON FUNCTION public.current_auth_uid() TO regready_app_runtime, service_role;

-- 2. Update SECURITY INVOKER trigger functions from 0006 to call public.current_auth_uid()
--    while preserving every immutability, lifecycle, provenance, and authorization rule.
CREATE OR REPLACE FUNCTION public.preserve_document_extraction_provenance()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'document_extractions provenance records cannot be deleted directly';
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.document_id IS DISTINCT FROM OLD.document_id
       OR NEW.case_id IS DISTINCT FROM OLD.case_id
       OR NEW.extractor_provider IS DISTINCT FROM OLD.extractor_provider
       OR NEW.extracted_text IS DISTINCT FROM OLD.extracted_text
       OR NEW.extracted_fields_json IS DISTINCT FROM OLD.extracted_fields_json
       OR NEW.validation_errors_json IS DISTINCT FROM OLD.validation_errors_json
       OR NEW.ocr_backend_used IS DISTINCT FROM OLD.ocr_backend_used
       OR NEW.quality_warnings_json IS DISTINCT FROM OLD.quality_warnings_json
       OR NEW.discrepancies_json IS DISTINCT FROM OLD.discrepancies_json
       OR NEW.prompt_injection_flagged IS DISTINCT FROM OLD.prompt_injection_flagged
       OR NEW.source_facts_json IS DISTINCT FROM OLD.source_facts_json
       OR NEW.page_numbers_json IS DISTINCT FROM OLD.page_numbers_json
       OR NEW.bounding_boxes_json IS DISTINCT FROM OLD.bounding_boxes_json
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Original extracted document evidence and provenance cannot be overwritten or reassigned across cases';
    END IF;
    IF NOT public.owns_case(OLD.case_id) THEN
        IF NEW.reviewed_by IS NULL OR NEW.reviewed_by IS DISTINCT FROM public.current_auth_uid() THEN
            RAISE EXCEPTION 'Reviewer extraction disposition must record authenticated reviewer identity';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION public.enforce_regulatory_source_governance()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public
AS $$
DECLARE
    v_target_env text;
    v_target_journey text;
    v_target_synth boolean;
    v_has_cycle boolean := false;
    v_actor_uid uuid;
    v_actor_role public.user_role;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'regulatory_sources cannot be deleted; mark draft rejected or active superseded';
    END IF;

    IF NEW.superseded_source_id IS NOT NULL THEN
        IF NEW.superseded_source_id = NEW.id THEN
            RAISE EXCEPTION 'Self-referencing source supersession is prohibited';
        END IF;

        SELECT environment_classification, journey_code, is_synthetic
          INTO v_target_env, v_target_journey, v_target_synth
        FROM public.regulatory_sources
        WHERE id = NEW.superseded_source_id;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Referenced superseded_source_id does not exist';
        END IF;

        IF v_target_env IS DISTINCT FROM NEW.environment_classification
           OR v_target_journey IS DISTINCT FROM NEW.journey_code
           OR v_target_synth IS DISTINCT FROM NEW.is_synthetic THEN
            RAISE EXCEPTION 'Cross-environment or cross-journey source supersession is prohibited';
        END IF;

        WITH RECURSIVE ancestor_chain AS (
            SELECT rs.id, rs.superseded_source_id, 1 AS depth
            FROM public.regulatory_sources rs
            WHERE rs.id = NEW.superseded_source_id
            UNION ALL
            SELECT p.id, p.superseded_source_id, ac.depth + 1
            FROM public.regulatory_sources p
            JOIN ancestor_chain ac ON p.id = ac.superseded_source_id
            WHERE ac.depth < 128
        )
        SELECT EXISTS (SELECT 1 FROM ancestor_chain WHERE id = NEW.id) INTO v_has_cycle;

        IF v_has_cycle THEN
            RAISE EXCEPTION 'Cyclic regulatory source supersession is prohibited';
        END IF;
    END IF;

    IF TG_OP = 'INSERT' THEN
        IF NEW.review_status <> 'draft' THEN
            RAISE EXCEPTION 'New regulatory sources must enter SourceVault in draft status before review and activation';
        END IF;
        RETURN NEW;
    END IF;

    -- Core identifying/content fields are immutable after creation; material edits require successor version
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.source_code IS DISTINCT FROM OLD.source_code
       OR NEW.title IS DISTINCT FROM OLD.title
       OR NEW.issuing_authority IS DISTINCT FROM OLD.issuing_authority
       OR NEW.jurisdiction IS DISTINCT FROM OLD.jurisdiction
       OR NEW.document_url IS DISTINCT FROM OLD.document_url
       OR NEW.version_label IS DISTINCT FROM OLD.version_label
       OR NEW.effective_date IS DISTINCT FROM OLD.effective_date
       OR NEW.publication_date IS DISTINCT FROM OLD.publication_date
       OR NEW.is_synthetic IS DISTINCT FROM OLD.is_synthetic
       OR NEW.checksum_sha256 IS DISTINCT FROM OLD.checksum_sha256
       OR NEW.document_type IS DISTINCT FROM OLD.document_type
       OR NEW.language IS DISTINCT FROM OLD.language
       OR NEW.permitted_use IS DISTINCT FROM OLD.permitted_use
       OR NEW.journey_code IS DISTINCT FROM OLD.journey_code
       OR NEW.environment_classification IS DISTINCT FROM OLD.environment_classification
       OR NEW.ingested_by IS DISTINCT FROM OLD.ingested_by
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Regulatory source content hash, version, environment, and metadata are immutable; ingest a successor version instead';
    END IF;

    IF OLD.review_status <> 'draft' AND NEW.superseded_source_id IS DISTINCT FROM OLD.superseded_source_id THEN
        RAISE EXCEPTION 'superseded_source_id cannot be reassigned after source leaves draft';
    END IF;

    IF OLD.reviewed_by IS NOT NULL AND NEW.reviewed_by IS DISTINCT FROM OLD.reviewed_by THEN
        RAISE EXCEPTION 'reviewed_by provenance cannot be overwritten once recorded';
    END IF;

    IF OLD.activated_by IS NOT NULL AND (
        NEW.activated_by IS DISTINCT FROM OLD.activated_by
        OR NEW.activated_at IS DISTINCT FROM OLD.activated_at
    ) THEN
        RAISE EXCEPTION 'Activation provenance cannot be overwritten once activated';
    END IF;

    IF NEW.review_status IS DISTINCT FROM OLD.review_status THEN
        v_actor_uid := public.current_auth_uid();
        v_actor_role := public.current_user_role();
        IF v_actor_uid IS NULL OR v_actor_role IS NULL OR v_actor_role NOT IN ('reviewer', 'admin') THEN
            RAISE EXCEPTION 'Authenticated reviewer or admin identity required for SourceVault lifecycle transitions';
        END IF;

        IF OLD.review_status = 'draft' AND NEW.review_status IN ('reviewed', 'rejected') THEN
            IF NEW.reviewed_by IS NULL OR NEW.reviewed_by IS DISTINCT FROM v_actor_uid THEN
                RAISE EXCEPTION 'reviewed_by provenance must equal authenticated caller when reviewing or rejecting';
            END IF;
        ELSIF OLD.review_status = 'reviewed' AND NEW.review_status IN ('active', 'rejected', 'superseded') THEN
            IF NEW.review_status = 'active' THEN
                IF NEW.permitted_use = 'external_research_non_runtime' THEN
                    RAISE EXCEPTION 'external_research_non_runtime sources cannot be activated for runtime decisions';
                END IF;
                IF NEW.reviewed_by IS NULL
                   OR NEW.activated_by IS NULL
                   OR NEW.activated_by IS DISTINCT FROM v_actor_uid
                   OR NEW.activated_at IS NULL THEN
                    RAISE EXCEPTION 'reviewed_by and authenticated activated_by/activated_at are required to activate a source';
                END IF;
            END IF;
        ELSIF OLD.review_status = 'active' AND NEW.review_status = 'superseded' THEN
            NULL;
        ELSE
            RAISE EXCEPTION 'Invalid regulatory source lifecycle transition from % to %', OLD.review_status, NEW.review_status;
        END IF;
    ELSIF OLD.review_status IN ('active', 'superseded', 'rejected') THEN
        IF NEW.review_notes IS DISTINCT FROM OLD.review_notes
           OR NEW.ingestion_status IS DISTINCT FROM OLD.ingestion_status THEN
            RAISE EXCEPTION 'Active, superseded, and rejected regulatory sources are immutable';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

-- RegReady AI — Phase 4 Stage C Schema: SourceVault Governance, Hybrid RAG & DocIntel
-- REQUIRES EXPLICIT PREFLIGHT REVIEW AND APPROVAL BEFORE REMOTE EXECUTION.
-- Preserves vector(1536) verified against gemini-embedding-2 outputDimensionality=1536 (l2_norm=1.0).

-- ============================================================================
-- 1. SourceVault Metadata Governance & Strict Environment Isolation
-- ============================================================================
ALTER TABLE public.regulatory_sources
    ADD COLUMN IF NOT EXISTS document_type text NOT NULL DEFAULT 'regulatory_guideline',
    ADD COLUMN IF NOT EXISTS publication_date date,
    ADD COLUMN IF NOT EXISTS retrieval_date timestamptz,
    ADD COLUMN IF NOT EXISTS language text NOT NULL DEFAULT 'en-IN',
    ADD COLUMN IF NOT EXISTS permitted_use text NOT NULL DEFAULT 'synthetic_dev',
    ADD COLUMN IF NOT EXISTS review_status text NOT NULL DEFAULT 'draft',
    ADD COLUMN IF NOT EXISTS journey_code text NOT NULL DEFAULT 'SYNTHETIC-MSME-REG-2026',
    ADD COLUMN IF NOT EXISTS environment_classification text NOT NULL DEFAULT 'synthetic_dev',
    ADD COLUMN IF NOT EXISTS superseded_source_id uuid REFERENCES public.regulatory_sources(id),
    ADD COLUMN IF NOT EXISTS reviewed_by uuid REFERENCES public.user_profiles(id),
    ADD COLUMN IF NOT EXISTS review_notes text,
    ADD COLUMN IF NOT EXISTS activated_by uuid REFERENCES public.user_profiles(id),
    ADD COLUMN IF NOT EXISTS activated_at timestamptz;

ALTER TABLE public.regulatory_sources
    DROP CONSTRAINT IF EXISTS chk_regulatory_sources_permitted_use,
    ADD CONSTRAINT chk_regulatory_sources_permitted_use CHECK (
        permitted_use IN ('runtime_decision', 'external_research_non_runtime', 'synthetic_dev')
    );

ALTER TABLE public.regulatory_sources
    DROP CONSTRAINT IF EXISTS chk_regulatory_sources_review_status,
    ADD CONSTRAINT chk_regulatory_sources_review_status CHECK (
        review_status IN ('draft', 'reviewed', 'active', 'superseded', 'rejected')
    );

ALTER TABLE public.regulatory_sources
    DROP CONSTRAINT IF EXISTS chk_regulatory_sources_env_classification,
    ADD CONSTRAINT chk_regulatory_sources_env_classification CHECK (
        environment_classification IN ('synthetic_dev', 'official_prod')
    );

ALTER TABLE public.regulatory_sources
    DROP CONSTRAINT IF EXISTS chk_regulatory_sources_synthetic_isolation,
    ADD CONSTRAINT chk_regulatory_sources_synthetic_isolation CHECK (
        (
            is_synthetic = true
            AND environment_classification = 'synthetic_dev'
            AND permitted_use = 'synthetic_dev'
        )
        OR (
            is_synthetic = false
            AND environment_classification = 'official_prod'
            AND permitted_use <> 'synthetic_dev'
        )
    );

ALTER TABLE public.regulatory_sources
    DROP CONSTRAINT IF EXISTS chk_regulatory_sources_superseded_not_self,
    ADD CONSTRAINT chk_regulatory_sources_superseded_not_self CHECK (
        superseded_source_id IS NULL OR superseded_source_id <> id
    ),
    DROP CONSTRAINT IF EXISTS chk_regulatory_sources_active_provenance,
    ADD CONSTRAINT chk_regulatory_sources_active_provenance CHECK (
        review_status <> 'active'
        OR (
            reviewed_by IS NOT NULL
            AND activated_by IS NOT NULL
            AND activated_at IS NOT NULL
            AND permitted_use <> 'external_research_non_runtime'
        )
    );

CREATE INDEX IF NOT EXISTS idx_regulatory_sources_active_filter
    ON public.regulatory_sources (journey_code, environment_classification, review_status, effective_date);

-- ============================================================================
-- 2. Clause-Aware Chunks, Multilingual FTS & Embedding Provenance (1536-dim)
-- ============================================================================
ALTER TABLE public.source_clauses
    ADD COLUMN IF NOT EXISTS page_number integer CHECK (page_number IS NULL OR page_number >= 1),
    ADD COLUMN IF NOT EXISTS parent_clause_ref text,
    ADD COLUMN IF NOT EXISTS clause_type text NOT NULL DEFAULT 'section',
    ADD COLUMN IF NOT EXISTS embedding_model text,
    ADD COLUMN IF NOT EXISTS embedding_version text,
    ADD COLUMN IF NOT EXISTS embedding_dimension integer CHECK (embedding_dimension IS NULL OR embedding_dimension = 1536),
    ADD COLUMN IF NOT EXISTS content_hash text CHECK (content_hash IS NULL OR content_hash ~ '^[a-f0-9]{64}$');

ALTER TABLE public.source_clauses
    DROP CONSTRAINT IF EXISTS chk_source_clauses_clause_type,
    ADD CONSTRAINT chk_source_clauses_clause_type CHECK (
        clause_type IN ('section', 'definition', 'condition', 'exception', 'table', 'cross_reference', 'footnote')
    ),
    DROP CONSTRAINT IF EXISTS chk_source_clauses_embedding_provenance,
    ADD CONSTRAINT chk_source_clauses_embedding_provenance CHECK (
        embedding IS NULL
        OR (
            embedding_dimension IS NOT NULL
            AND embedding_dimension = 1536
            AND embedding_model IS NOT NULL
            AND btrim(embedding_model) <> ''
            AND embedding_version IS NOT NULL
            AND btrim(embedding_version) <> ''
            AND content_hash IS NOT NULL
            AND content_hash ~ '^[a-f0-9]{64}$'
        )
    );

ALTER TABLE public.source_clauses
    ADD COLUMN IF NOT EXISTS search_tsv_simple tsvector GENERATED ALWAYS AS (
        to_tsvector('simple', coalesce(section_title, '') || ' ' || coalesce(clause_ref, '') || ' ' || clause_text)
    ) STORED;

CREATE INDEX IF NOT EXISTS idx_source_clauses_tsv_simple
    ON public.source_clauses USING GIN (search_tsv_simple);

CREATE INDEX IF NOT EXISTS idx_source_clauses_embedding_hnsw
    ON public.source_clauses USING hnsw (embedding vector_cosine_ops);

-- ============================================================================
-- 3. DocIntel Composite Case Integrity, Provenance Triggers & Policies
-- ============================================================================
ALTER TABLE public.documents
    ADD COLUMN IF NOT EXISTS page_count integer CHECK (page_count IS NULL OR page_count >= 1),
    ADD COLUMN IF NOT EXISTS image_width integer,
    ADD COLUMN IF NOT EXISTS image_height integer,
    ADD COLUMN IF NOT EXISTS is_scanned boolean NOT NULL DEFAULT false;

ALTER TABLE public.documents
    DROP CONSTRAINT IF EXISTS uq_documents_id_case,
    ADD CONSTRAINT uq_documents_id_case UNIQUE (id, case_id);

ALTER TABLE public.documents
    DROP CONSTRAINT IF EXISTS documents_intake_status_check,
    ADD CONSTRAINT documents_intake_status_check CHECK (
        intake_status IN (
            'uploaded',
            'scanning',
            'extracted',
            'extracted_pending_review',
            'conflict_detected',
            'accepted',
            'rejected',
            'failed',
            'extraction_failed'
        )
    );

ALTER TABLE public.document_extractions
    ADD COLUMN IF NOT EXISTS extracted_text text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS ocr_backend_used text,
    ADD COLUMN IF NOT EXISTS quality_warnings_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS discrepancies_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS prompt_injection_flagged boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS source_facts_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS page_numbers_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS bounding_boxes_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS confidence_notes text;

ALTER TABLE public.document_extractions
    DROP CONSTRAINT IF EXISTS document_extractions_document_id_fkey,
    DROP CONSTRAINT IF EXISTS fk_document_extractions_doc_case,
    ADD CONSTRAINT fk_document_extractions_doc_case
        FOREIGN KEY (document_id, case_id) REFERENCES public.documents (id, case_id) ON DELETE CASCADE;

ALTER TABLE public.case_evidence_submissions
    DROP CONSTRAINT IF EXISTS case_evidence_submissions_storage_document_id_fkey,
    DROP CONSTRAINT IF EXISTS fk_case_evidence_submissions_doc_case,
    ADD CONSTRAINT fk_case_evidence_submissions_doc_case
        FOREIGN KEY (storage_document_id, case_id) REFERENCES public.documents (id, case_id)
        ON DELETE SET NULL (storage_document_id);

ALTER TABLE public.business_fact_versions
    DROP CONSTRAINT IF EXISTS business_fact_versions_source_document_id_fkey,
    DROP CONSTRAINT IF EXISTS fk_fact_versions_doc_case,
    ADD CONSTRAINT fk_fact_versions_doc_case
        FOREIGN KEY (source_document_id, case_id) REFERENCES public.documents (id, case_id);

CREATE OR REPLACE FUNCTION public.prevent_document_identity_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public
AS $$
BEGIN
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.case_id IS DISTINCT FROM OLD.case_id
       OR NEW.uploaded_by IS DISTINCT FROM OLD.uploaded_by
       OR NEW.storage_bucket IS DISTINCT FROM OLD.storage_bucket
       OR NEW.storage_object_path IS DISTINCT FROM OLD.storage_object_path
       OR NEW.sha256_hash IS DISTINCT FROM OLD.sha256_hash
       OR NEW.mime_type IS DISTINCT FROM OLD.mime_type
       OR NEW.file_size_bytes IS DISTINCT FROM OLD.file_size_bytes
       OR NEW.original_filename IS DISTINCT FROM OLD.original_filename
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Document ownership, storage path, hash, and file identity columns are immutable';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_documents_immutable_identity ON public.documents;
CREATE TRIGGER trg_documents_immutable_identity
BEFORE UPDATE ON public.documents
FOR EACH ROW EXECUTE FUNCTION public.prevent_document_identity_mutation();

CREATE OR REPLACE FUNCTION public.prevent_evidence_submission_reassignment()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public
AS $$
BEGIN
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.case_id IS DISTINCT FROM OLD.case_id
       OR NEW.evidence_key IS DISTINCT FROM OLD.evidence_key
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
       OR (OLD.storage_document_id IS NOT NULL AND NEW.storage_document_id IS DISTINCT FROM OLD.storage_document_id) THEN
        RAISE EXCEPTION 'Evidence submission case identity and linked document reference are immutable';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_case_evidence_immutable_identity ON public.case_evidence_submissions;
CREATE TRIGGER trg_case_evidence_immutable_identity
BEFORE UPDATE ON public.case_evidence_submissions
FOR EACH ROW EXECUTE FUNCTION public.prevent_evidence_submission_reassignment();

CREATE OR REPLACE FUNCTION public.preserve_document_extraction_provenance()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, auth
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
        IF NEW.reviewed_by IS NULL OR NEW.reviewed_by IS DISTINCT FROM auth.uid() THEN
            RAISE EXCEPTION 'Reviewer extraction disposition must record authenticated reviewer identity';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_document_extractions_preserve_provenance ON public.document_extractions;
CREATE TRIGGER trg_document_extractions_preserve_provenance
BEFORE UPDATE OR DELETE ON public.document_extractions
FOR EACH ROW EXECUTE FUNCTION public.preserve_document_extraction_provenance();

DROP POLICY IF EXISTS documents_owner_update ON public.documents;
CREATE POLICY documents_owner_update
    ON public.documents FOR UPDATE TO regready_app_runtime
    USING (public.owns_case(case_id))
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS document_extractions_owner_insert ON public.document_extractions;
CREATE POLICY document_extractions_owner_insert
    ON public.document_extractions FOR INSERT TO regready_app_runtime
    WITH CHECK (public.owns_case(case_id));

DROP POLICY IF EXISTS document_extractions_owner_update ON public.document_extractions;
CREATE POLICY document_extractions_owner_update
    ON public.document_extractions FOR UPDATE TO regready_app_runtime
    USING (public.owns_case(case_id) OR public.can_review_case(case_id))
    WITH CHECK (public.owns_case(case_id) OR public.can_review_case(case_id));

-- ============================================================================
-- 3b. Structured Readiness Pack Source Citations (Exact Relational History)
-- ============================================================================
ALTER TABLE public.readiness_packs
    DROP CONSTRAINT IF EXISTS uq_readiness_packs_id_case,
    ADD CONSTRAINT uq_readiness_packs_id_case UNIQUE (id, case_id);

CREATE TABLE IF NOT EXISTS public.readiness_pack_source_citations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id uuid NOT NULL REFERENCES public.business_cases(id) ON DELETE CASCADE,
    pack_id uuid NOT NULL,
    source_id uuid NOT NULL REFERENCES public.regulatory_sources(id),
    clause_id uuid REFERENCES public.source_clauses(id),
    source_code text NOT NULL,
    source_version text NOT NULL,
    clause_ref text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    UNIQUE (pack_id, source_id, clause_ref),
    CONSTRAINT fk_readiness_pack_citations_pack_case
        FOREIGN KEY (pack_id, case_id) REFERENCES public.readiness_packs (id, case_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_readiness_pack_source_citations_source
    ON public.readiness_pack_source_citations (source_id, case_id);

ALTER TABLE public.readiness_pack_source_citations ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS readiness_pack_citations_select ON public.readiness_pack_source_citations;
CREATE POLICY readiness_pack_citations_select
    ON public.readiness_pack_source_citations FOR SELECT
    USING (public.owns_case(case_id) OR public.can_review_case(case_id));

DROP POLICY IF EXISTS readiness_pack_citations_owner_insert ON public.readiness_pack_source_citations;
CREATE POLICY readiness_pack_citations_owner_insert
    ON public.readiness_pack_source_citations FOR INSERT TO regready_app_runtime
    WITH CHECK (public.owns_case(case_id));

CREATE OR REPLACE FUNCTION public.prevent_readiness_pack_citation_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public
AS $$
BEGIN
    RAISE EXCEPTION 'readiness_pack_source_citations is append-only; historical citation links are immutable';
END;
$$;

DROP TRIGGER IF EXISTS trg_readiness_pack_citations_immutable ON public.readiness_pack_source_citations;
CREATE TRIGGER trg_readiness_pack_citations_immutable
BEFORE UPDATE OR DELETE ON public.readiness_pack_source_citations
FOR EACH ROW EXECUTE FUNCTION public.prevent_readiness_pack_citation_mutation();

GRANT SELECT, INSERT ON public.readiness_pack_source_citations TO regready_app_runtime;
GRANT SELECT ON public.readiness_pack_source_citations TO authenticated;

-- ============================================================================
-- 4. SourceVault Lifecycle Immutability, Scoped Visibility & Ruleset Protection
-- ============================================================================
ALTER TABLE public.rulesets
    ADD COLUMN IF NOT EXISTS source_change_review_required boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS impacted_by_source_id uuid REFERENCES public.regulatory_sources(id);

ALTER TABLE public.voice_processing_metrics
    ADD COLUMN IF NOT EXISTS confirmation_latency_ms double precision,
    ADD COLUMN IF NOT EXISTS db_latency_ms double precision,
    ADD COLUMN IF NOT EXISTS provider_retry_count integer NOT NULL DEFAULT 0 CHECK (provider_retry_count >= 0),
    ALTER COLUMN rule_latency_ms TYPE double precision USING rule_latency_ms::double precision,
    ALTER COLUMN stt_latency_ms TYPE double precision USING stt_latency_ms::double precision,
    ALTER COLUMN llm_latency_ms TYPE double precision USING llm_latency_ms::double precision,
    ALTER COLUMN tts_latency_ms TYPE double precision USING tts_latency_ms::double precision,
    ALTER COLUMN end_to_end_latency_ms TYPE double precision USING end_to_end_latency_ms::double precision;

CREATE OR REPLACE FUNCTION public.enforce_regulatory_source_governance()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, auth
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
        v_actor_uid := auth.uid();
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

DROP TRIGGER IF EXISTS trg_regulatory_sources_governance ON public.regulatory_sources;
CREATE TRIGGER trg_regulatory_sources_governance
BEFORE INSERT OR UPDATE OR DELETE ON public.regulatory_sources
FOR EACH ROW EXECUTE FUNCTION public.enforce_regulatory_source_governance();

CREATE OR REPLACE FUNCTION public.preserve_source_clauses_immutability()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public
AS $$
DECLARE
    v_parent_status text;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'source_clauses cannot be deleted; supersede the parent regulatory source';
    END IF;

    SELECT review_status INTO v_parent_status
    FROM public.regulatory_sources
    WHERE id = NEW.source_id;

    IF NOT FOUND OR v_parent_status <> 'draft' THEN
        RAISE EXCEPTION 'source_clauses may only be written or updated while parent regulatory source is in draft';
    END IF;

    IF TG_OP = 'UPDATE' THEN
        IF NEW.id IS DISTINCT FROM OLD.id
           OR NEW.source_id IS DISTINCT FROM OLD.source_id
           OR NEW.clause_ref IS DISTINCT FROM OLD.clause_ref
           OR NEW.clause_text IS DISTINCT FROM OLD.clause_text
           OR NEW.clause_hash IS DISTINCT FROM OLD.clause_hash
           OR NEW.page_number IS DISTINCT FROM OLD.page_number
           OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION 'Historical clause text and hashes are immutable; create a successor source version';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_source_clauses_immutability ON public.source_clauses;
CREATE TRIGGER trg_source_clauses_immutability
BEFORE INSERT OR UPDATE OR DELETE ON public.source_clauses
FOR EACH ROW EXECUTE FUNCTION public.preserve_source_clauses_immutability();

CREATE OR REPLACE FUNCTION public.has_historical_source_access(target_source_id uuid)
RETURNS boolean
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = public, auth
AS $$
DECLARE
    v_uid uuid;
    v_source_code text;
BEGIN
    v_uid := auth.uid();
    IF v_uid IS NULL OR target_source_id IS NULL THEN
        RETURN false;
    END IF;

    SELECT rs.source_code INTO v_source_code
    FROM public.regulatory_sources rs
    WHERE rs.id = target_source_id;

    IF NOT FOUND THEN
        RETURN false;
    END IF;

    RETURN (
        EXISTS (
            SELECT 1
            FROM public.readiness_pack_source_citations rpsc
            WHERE rpsc.source_id = target_source_id
              AND (public.owns_case(rpsc.case_id) OR public.can_review_case(rpsc.case_id))
        )
        OR EXISTS (
            SELECT 1
            FROM public.evidence_edges ee
            JOIN public.source_clauses sc
              ON ((ee.from_node_type = 'source_clause' AND ee.from_node_id = sc.id)
                  OR (ee.to_node_type = 'source_clause' AND ee.to_node_id = sc.id))
            WHERE sc.source_id = target_source_id
              AND (public.owns_case(ee.case_id) OR public.can_review_case(ee.case_id))
        )
        OR EXISTS (
            SELECT 1
            FROM public.regulatory_state_ledger rsl
            WHERE (public.owns_case(rsl.case_id) OR public.can_review_case(rsl.case_id))
              AND rsl.source_reference = v_source_code
              AND EXISTS (
                  SELECT 1
                  FROM public.source_clauses sc
                  WHERE sc.source_id = target_source_id
                    AND (
                        rsl.citation_clause_ids_json @> jsonb_build_array(sc.id::text)
                        OR rsl.citation_clause_ids_json @> jsonb_build_array(sc.clause_ref)
                    )
              )
        )
    );
END;
$$;

REVOKE ALL ON FUNCTION public.has_historical_source_access(uuid) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.has_historical_source_access(uuid)
    TO authenticated, service_role, regready_app_runtime;

CREATE OR REPLACE FUNCTION public.flag_ruleset_source_impact(p_source_id uuid)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, auth
AS $$
DECLARE
    v_uid uuid;
    v_role public.user_role;
    v_source_code text;
    v_version_label text;
    v_journey text;
    v_env text;
    v_synth boolean;
    v_status text;
    v_use text;
    v_updated integer := 0;
    v_inv_count integer := 0;
    v_reason text;
    v_now timestamptz := timezone('utc', now());
    v_pack_row record;
BEGIN
    v_uid := auth.uid();
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Authenticated identity required to flag rulesets for source-change review';
    END IF;

    SELECT up.role INTO v_role
    FROM public.user_profiles up
    WHERE up.id = v_uid;

    IF v_role IS NULL OR v_role NOT IN ('reviewer', 'admin') THEN
        RAISE EXCEPTION 'Only reviewers or administrators may mark ruleset source-change impact';
    END IF;

    SELECT source_code, version_label, journey_code, environment_classification,
           is_synthetic, review_status, permitted_use
      INTO v_source_code, v_version_label, v_journey, v_env, v_synth, v_status, v_use
    FROM public.regulatory_sources
    WHERE id = p_source_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Impacted regulatory source % does not exist', p_source_id;
    END IF;

    IF v_use = 'external_research_non_runtime' OR v_status IN ('draft', 'rejected') THEN
        RAISE EXCEPTION 'Non-runtime, draft, or rejected sources cannot flag active rulesets';
    END IF;

    UPDATE public.rulesets r
    SET source_change_review_required = true,
        impacted_by_source_id = p_source_id
    WHERE r.journey_code = v_journey
      AND r.is_synthetic = v_synth
      AND (
          (v_env = 'synthetic_dev' AND r.is_synthetic = true)
          OR (v_env = 'official_prod' AND r.is_synthetic = false)
      );

    GET DIAGNOSTICS v_updated = ROW_COUNT;

    v_reason := format(
        'Source %s (%s) updated/superseded; affected rulesets require re-review.',
        v_source_code,
        v_version_label
    );

    -- Atomically invalidate current/draft readiness packs in the same transaction
    FOR v_pack_row IN
        UPDATE public.readiness_packs rp
        SET status = 'invalidated',
            invalidated_reason = v_reason,
            invalidated_at = v_now,
            payload_json = jsonb_set(
                jsonb_set(
                    jsonb_set(rp.payload_json, '{status}', '"invalidated"'::jsonb, true),
                    '{invalidated_reason}',
                    to_jsonb(v_reason),
                    true
                ),
                '{invalidated_at}',
                to_jsonb(v_now),
                true
            )
        FROM public.business_cases bc
        WHERE bc.id = rp.case_id
          AND bc.journey_code = v_journey
          AND bc.is_synthetic = v_synth
          AND rp.status IN ('current', 'draft')
        RETURNING rp.id AS pack_id, rp.case_id AS case_id, bc.case_revision AS case_revision
    LOOP
        v_inv_count := v_inv_count + 1;
        INSERT INTO public.audit_logs (
            actor_user_id,
            actor_role,
            case_id,
            event_type,
            entity_type,
            entity_id,
            action,
            case_revision,
            after_state_json
        )
        VALUES (
            v_uid,
            v_role::text,
            v_pack_row.case_id,
            'source_updated',
            'readiness_pack',
            v_pack_row.pack_id,
            'readiness_pack_invalidated_on_source_change',
            v_pack_row.case_revision,
            jsonb_build_object(
                'invalidated_pack_id', v_pack_row.pack_id,
                'impacted_by_source_id', p_source_id,
                'source_code', v_source_code,
                'version_label', v_version_label,
                'reason', v_reason
            )
        );
    END LOOP;

    INSERT INTO public.audit_logs (
        actor_user_id,
        actor_role,
        case_id,
        event_type,
        entity_type,
        entity_id,
        action,
        after_state_json
    )
    VALUES (
        v_uid,
        v_role::text,
        NULL,
        'source_updated',
        'ruleset',
        p_source_id,
        'flag_ruleset_source_impact',
        jsonb_build_object(
            'impacted_by_source_id', p_source_id,
            'journey_code', v_journey,
            'environment_classification', v_env,
            'rulesets_flagged_count', v_updated,
            'packs_invalidated_count', v_inv_count
        )
    );

    RETURN v_updated;
END;
$$;

REVOKE ALL ON FUNCTION public.flag_ruleset_source_impact(uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.flag_ruleset_source_impact(uuid) TO regready_app_runtime, service_role;

-- Replace broad 0002 read policies and FOR ALL policies with operation-specific policies
DROP POLICY IF EXISTS regulatory_sources_read_auth ON public.regulatory_sources;
CREATE POLICY regulatory_sources_read_auth
    ON public.regulatory_sources FOR SELECT
    USING (
        public.current_user_role() IN ('reviewer', 'admin')
        OR (
            auth.uid() IS NOT NULL
            AND environment_classification = 'synthetic_dev'
            AND is_synthetic = true
            AND permitted_use = 'synthetic_dev'
            AND (
                journey_code = 'SYNTHETIC-MSME-REG-2026'
                OR EXISTS (
                    SELECT 1
                    FROM public.business_cases bc
                    WHERE bc.owner_user_id = auth.uid()
                      AND bc.journey_code = regulatory_sources.journey_code
                      AND bc.is_synthetic = regulatory_sources.is_synthetic
                )
            )
            AND (
                review_status = 'active'
                OR (
                    review_status = 'superseded'
                    AND public.has_historical_source_access(id)
                )
            )
        )
    );

DROP POLICY IF EXISTS regulatory_sources_admin_write ON public.regulatory_sources;
DROP POLICY IF EXISTS regulatory_sources_admin_insert ON public.regulatory_sources;
CREATE POLICY regulatory_sources_admin_insert
    ON public.regulatory_sources FOR INSERT TO regready_app_runtime
    WITH CHECK (public.current_user_role() IN ('reviewer', 'admin'));

DROP POLICY IF EXISTS regulatory_sources_admin_update ON public.regulatory_sources;
CREATE POLICY regulatory_sources_admin_update
    ON public.regulatory_sources FOR UPDATE TO regready_app_runtime
    USING (public.current_user_role() IN ('reviewer', 'admin'))
    WITH CHECK (public.current_user_role() IN ('reviewer', 'admin'));

DROP POLICY IF EXISTS source_clauses_read_auth ON public.source_clauses;
CREATE POLICY source_clauses_read_auth
    ON public.source_clauses FOR SELECT
    USING (
        public.current_user_role() IN ('reviewer', 'admin')
        OR EXISTS (
            SELECT 1
            FROM public.regulatory_sources rs
            WHERE rs.id = source_clauses.source_id
              AND auth.uid() IS NOT NULL
              AND rs.environment_classification = 'synthetic_dev'
              AND rs.is_synthetic = true
              AND rs.permitted_use = 'synthetic_dev'
              AND (
                  rs.journey_code = 'SYNTHETIC-MSME-REG-2026'
                  OR EXISTS (
                      SELECT 1
                      FROM public.business_cases bc
                      WHERE bc.owner_user_id = auth.uid()
                        AND bc.journey_code = rs.journey_code
                        AND bc.is_synthetic = rs.is_synthetic
                  )
              )
              AND (
                  rs.review_status = 'active'
                  OR (
                      rs.review_status = 'superseded'
                      AND public.has_historical_source_access(rs.id)
                  )
              )
        )
    );

DROP POLICY IF EXISTS source_clauses_admin_write ON public.source_clauses;
DROP POLICY IF EXISTS source_clauses_admin_insert ON public.source_clauses;
CREATE POLICY source_clauses_admin_insert
    ON public.source_clauses FOR INSERT TO regready_app_runtime
    WITH CHECK (public.current_user_role() IN ('reviewer', 'admin'));

DROP POLICY IF EXISTS source_clauses_admin_update ON public.source_clauses;
CREATE POLICY source_clauses_admin_update
    ON public.source_clauses FOR UPDATE TO regready_app_runtime
    USING (public.current_user_role() IN ('reviewer', 'admin'))
    WITH CHECK (public.current_user_role() IN ('reviewer', 'admin'));

DROP POLICY IF EXISTS rulesets_admin_write ON public.rulesets;
DROP POLICY IF EXISTS rulesets_reviewer_admin_update ON public.rulesets;
DROP POLICY IF EXISTS rulesets_admin_insert ON public.rulesets;
CREATE POLICY rulesets_admin_insert
    ON public.rulesets FOR INSERT TO regready_app_runtime
    WITH CHECK (public.current_user_role() = 'admin');

DROP POLICY IF EXISTS rulesets_admin_update ON public.rulesets;
CREATE POLICY rulesets_admin_update
    ON public.rulesets FOR UPDATE TO regready_app_runtime
    USING (public.current_user_role() = 'admin')
    WITH CHECK (public.current_user_role() = 'admin');

DROP POLICY IF EXISTS evaluation_runs_admin_insert ON public.evaluation_runs;
CREATE POLICY evaluation_runs_admin_insert
    ON public.evaluation_runs FOR INSERT TO regready_app_runtime
    WITH CHECK (public.current_user_role() = 'admin');

DROP POLICY IF EXISTS evaluation_case_results_admin_insert ON public.evaluation_case_results;
CREATE POLICY evaluation_case_results_admin_insert
    ON public.evaluation_case_results FOR INSERT TO regready_app_runtime
    WITH CHECK (public.current_user_role() = 'admin');

GRANT SELECT, INSERT ON public.evaluation_runs, public.evaluation_case_results TO regready_app_runtime;
GRANT SELECT ON public.evaluation_runs, public.evaluation_case_results TO authenticated;

REVOKE ALL ON FUNCTION public.prevent_document_identity_mutation() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.prevent_evidence_submission_reassignment() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.preserve_document_extraction_provenance() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.prevent_readiness_pack_citation_mutation() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.enforce_regulatory_source_governance() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.preserve_source_clauses_immutability() FROM PUBLIC;

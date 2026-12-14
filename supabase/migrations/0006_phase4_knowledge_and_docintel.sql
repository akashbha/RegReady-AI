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
        embedding IS NULL OR (embedding_dimension = 1536 AND embedding_model IS NOT NULL)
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
-- 3. DocIntel Document Metadata, Extraction Records & Missing RLS Policies
-- ============================================================================
ALTER TABLE public.documents
    ADD COLUMN IF NOT EXISTS page_count integer CHECK (page_count IS NULL OR page_count >= 1),
    ADD COLUMN IF NOT EXISTS image_width integer,
    ADD COLUMN IF NOT EXISTS image_height integer,
    ADD COLUMN IF NOT EXISTS is_scanned boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS ocr_backend text,
    ADD COLUMN IF NOT EXISTS quality_warnings_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS extracted_text text;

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
    ADD COLUMN IF NOT EXISTS source_facts_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS page_numbers_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS bounding_boxes_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS confidence_notes text;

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
-- 4. Source-to-Rule Staleness Tracking & Sub-ms Voice Telemetry Precision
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

-- Enforce regready_app_runtime privileges cleanly on SourceVault / Evaluation tables
DROP POLICY IF EXISTS regulatory_sources_admin_write ON public.regulatory_sources;
CREATE POLICY regulatory_sources_admin_write
    ON public.regulatory_sources FOR ALL TO regready_app_runtime
    USING (public.current_user_role() IN ('reviewer', 'admin'))
    WITH CHECK (public.current_user_role() IN ('reviewer', 'admin'));

DROP POLICY IF EXISTS source_clauses_admin_write ON public.source_clauses;
CREATE POLICY source_clauses_admin_write
    ON public.source_clauses FOR ALL TO regready_app_runtime
    USING (public.current_user_role() IN ('reviewer', 'admin'))
    WITH CHECK (public.current_user_role() IN ('reviewer', 'admin'));

DROP POLICY IF EXISTS rulesets_admin_write ON public.rulesets;
DROP POLICY IF EXISTS rulesets_admin_insert ON public.rulesets;
CREATE POLICY rulesets_admin_insert
    ON public.rulesets FOR INSERT TO regready_app_runtime
    WITH CHECK (public.current_user_role() = 'admin');

DROP POLICY IF EXISTS rulesets_reviewer_admin_update ON public.rulesets;
CREATE POLICY rulesets_reviewer_admin_update
    ON public.rulesets FOR UPDATE TO regready_app_runtime
    USING (public.current_user_role() IN ('reviewer', 'admin'))
    WITH CHECK (public.current_user_role() IN ('reviewer', 'admin'));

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

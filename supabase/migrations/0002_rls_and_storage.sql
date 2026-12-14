-- RegReady AI — Phase 1 Row-Level Security (RLS) & Private Storage Buckets

-- ============================================================================
-- Helper Security Functions
-- ============================================================================
CREATE OR REPLACE FUNCTION public.current_user_role()
RETURNS public.user_role
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, auth
AS $$
    SELECT role FROM public.user_profiles WHERE id = auth.uid();
$$;

CREATE OR REPLACE FUNCTION public.owns_case(target_case_id uuid)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, auth
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.business_cases bc
        WHERE bc.id = target_case_id
          AND bc.owner_user_id = auth.uid()
    );
$$;

CREATE OR REPLACE FUNCTION public.can_review_case(target_case_id uuid)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, auth
AS $$
    SELECT (
        public.current_user_role() IN ('reviewer', 'admin')
        AND EXISTS (
            SELECT 1
            FROM public.escalation_cases ec
            WHERE ec.case_id = target_case_id
        )
    );
$$;

-- ============================================================================
-- Enable RLS Across All Public Tables
-- ============================================================================
ALTER TABLE public.user_profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.regulatory_sources ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.source_clauses ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rulesets ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.business_cases ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.conversation_turns ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_extractions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.business_facts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.business_fact_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.fact_contradictions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rule_executions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.regulatory_state_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.readiness_packs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.path_deltas ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.evidence_edges ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.escalation_cases ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.evaluation_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.evaluation_case_results ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.audit_logs ENABLE ROW LEVEL SECURITY;

-- ============================================================================
-- 1. User Profiles Policies
-- ============================================================================
CREATE POLICY user_profiles_select_self_or_admin
    ON public.user_profiles FOR SELECT
    USING (id = auth.uid() OR public.current_user_role() = 'admin');

CREATE POLICY user_profiles_insert_self
    ON public.user_profiles FOR INSERT
    WITH CHECK (id = auth.uid() AND role = 'msme_applicant');

CREATE POLICY user_profiles_update_self_non_role
    ON public.user_profiles FOR UPDATE
    USING (id = auth.uid())
    WITH CHECK (id = auth.uid() AND role = (SELECT up.role FROM public.user_profiles up WHERE up.id = auth.uid()));

-- ============================================================================
-- 2. Regulatory Sources, Clauses & Rulesets (Read for authenticated; Admin write)
-- ============================================================================
CREATE POLICY regulatory_sources_read_auth
    ON public.regulatory_sources FOR SELECT
    USING (auth.uid() IS NOT NULL);

CREATE POLICY regulatory_sources_admin_write
    ON public.regulatory_sources FOR ALL
    USING (public.current_user_role() = 'admin')
    WITH CHECK (public.current_user_role() = 'admin');

CREATE POLICY source_clauses_read_auth
    ON public.source_clauses FOR SELECT
    USING (auth.uid() IS NOT NULL);

CREATE POLICY source_clauses_admin_write
    ON public.source_clauses FOR ALL
    USING (public.current_user_role() = 'admin')
    WITH CHECK (public.current_user_role() = 'admin');

CREATE POLICY rulesets_read_auth
    ON public.rulesets FOR SELECT
    USING (auth.uid() IS NOT NULL);

CREATE POLICY rulesets_admin_write
    ON public.rulesets FOR ALL
    USING (public.current_user_role() = 'admin')
    WITH CHECK (public.current_user_role() = 'admin');

-- ============================================================================
-- 3. Case-Scoped Tables (Owner full access; Reviewer read on escalated cases)
-- ============================================================================
CREATE POLICY business_cases_select_owner_or_reviewer
    ON public.business_cases FOR SELECT
    USING (owner_user_id = auth.uid() OR public.can_review_case(id) OR public.current_user_role() = 'admin');

CREATE POLICY business_cases_insert_owner
    ON public.business_cases FOR INSERT
    WITH CHECK (owner_user_id = auth.uid());

CREATE POLICY business_cases_update_owner
    ON public.business_cases FOR UPDATE
    USING (owner_user_id = auth.uid())
    WITH CHECK (owner_user_id = auth.uid());

CREATE POLICY conversation_turns_case_access
    ON public.conversation_turns FOR SELECT
    USING (public.owns_case(case_id) OR public.can_review_case(case_id));

CREATE POLICY conversation_turns_owner_insert
    ON public.conversation_turns FOR INSERT
    WITH CHECK (public.owns_case(case_id) AND created_by = auth.uid());

CREATE POLICY documents_case_access
    ON public.documents FOR SELECT
    USING (public.owns_case(case_id) OR public.can_review_case(case_id));

CREATE POLICY documents_owner_insert
    ON public.documents FOR INSERT
    WITH CHECK (public.owns_case(case_id) AND uploaded_by = auth.uid());

CREATE POLICY document_extractions_case_access
    ON public.document_extractions FOR SELECT
    USING (public.owns_case(case_id) OR public.can_review_case(case_id));

CREATE POLICY business_facts_case_access
    ON public.business_facts FOR SELECT
    USING (public.owns_case(case_id) OR public.can_review_case(case_id));

CREATE POLICY business_facts_owner_write
    ON public.business_facts FOR ALL
    USING (public.owns_case(case_id))
    WITH CHECK (public.owns_case(case_id));

CREATE POLICY business_fact_versions_case_access
    ON public.business_fact_versions FOR SELECT
    USING (public.owns_case(case_id) OR public.can_review_case(case_id));

CREATE POLICY business_fact_versions_owner_insert
    ON public.business_fact_versions FOR INSERT
    WITH CHECK (public.owns_case(case_id));

CREATE POLICY fact_contradictions_case_access
    ON public.fact_contradictions FOR SELECT
    USING (public.owns_case(case_id) OR public.can_review_case(case_id));

CREATE POLICY rule_executions_case_access
    ON public.rule_executions FOR SELECT
    USING (public.owns_case(case_id) OR public.can_review_case(case_id));

CREATE POLICY regulatory_state_ledger_case_access
    ON public.regulatory_state_ledger FOR SELECT
    USING (public.owns_case(case_id) OR public.can_review_case(case_id));

CREATE POLICY readiness_packs_case_access
    ON public.readiness_packs FOR SELECT
    USING (public.owns_case(case_id) OR public.can_review_case(case_id));

CREATE POLICY path_deltas_case_access
    ON public.path_deltas FOR SELECT
    USING (public.owns_case(case_id) OR public.can_review_case(case_id));

CREATE POLICY evidence_edges_case_access
    ON public.evidence_edges FOR SELECT
    USING (public.owns_case(case_id) OR public.can_review_case(case_id));

-- ============================================================================
-- 4. Escalations, Evaluations & Audit Logs
-- ============================================================================
CREATE POLICY escalation_cases_select
    ON public.escalation_cases FOR SELECT
    USING (public.owns_case(case_id) OR public.current_user_role() IN ('reviewer', 'admin'));

CREATE POLICY escalation_cases_owner_insert
    ON public.escalation_cases FOR INSERT
    WITH CHECK (public.owns_case(case_id));

CREATE POLICY escalation_cases_reviewer_update
    ON public.escalation_cases FOR UPDATE
    USING (public.current_user_role() IN ('reviewer', 'admin'))
    WITH CHECK (public.current_user_role() IN ('reviewer', 'admin'));

CREATE POLICY evaluation_runs_reviewer_admin_select
    ON public.evaluation_runs FOR SELECT
    USING (public.current_user_role() IN ('reviewer', 'admin'));

CREATE POLICY evaluation_runs_admin_insert
    ON public.evaluation_runs FOR INSERT
    WITH CHECK (public.current_user_role() = 'admin');

CREATE POLICY evaluation_case_results_select
    ON public.evaluation_case_results FOR SELECT
    USING (public.current_user_role() IN ('reviewer', 'admin'));

CREATE POLICY audit_logs_select_scoped
    ON public.audit_logs FOR SELECT
    USING (
        public.current_user_role() = 'admin'
        OR (case_id IS NOT NULL AND (public.owns_case(case_id) OR public.can_review_case(case_id)))
    );

CREATE POLICY audit_logs_insert_auth
    ON public.audit_logs FOR INSERT
    WITH CHECK (auth.uid() IS NOT NULL AND actor_user_id = auth.uid());

-- ============================================================================
-- 5. Private Storage Buckets & Object Policies
-- ============================================================================
INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES
    (
        'msme-documents',
        'msme-documents',
        false,
        10485760,
        ARRAY['application/pdf', 'image/jpeg', 'image/png']
    ),
    (
        'readiness-artifacts',
        'readiness-artifacts',
        false,
        10485760,
        ARRAY['application/pdf', 'application/json']
    )
ON CONFLICT (id) DO UPDATE SET
    public = EXCLUDED.public,
    file_size_limit = EXCLUDED.file_size_limit,
    allowed_mime_types = EXCLUDED.allowed_mime_types;

DO $$
BEGIN
    IF pg_has_role(current_user, 'supabase_storage_admin', 'MEMBER') THEN
        EXECUTE $pol$
            DROP POLICY IF EXISTS storage_msme_docs_owner_read ON storage.objects;
            CREATE POLICY storage_msme_docs_owner_read
                ON storage.objects FOR SELECT
                USING (
                    bucket_id = 'msme-documents'
                    AND auth.uid() IS NOT NULL
                    AND (
                        (storage.foldername(name))[1] = auth.uid()::text
                        OR public.current_user_role() IN ('reviewer', 'admin')
                    )
                );

            DROP POLICY IF EXISTS storage_msme_docs_owner_insert ON storage.objects;
            CREATE POLICY storage_msme_docs_owner_insert
                ON storage.objects FOR INSERT
                WITH CHECK (
                    bucket_id = 'msme-documents'
                    AND auth.uid() IS NOT NULL
                    AND (storage.foldername(name))[1] = auth.uid()::text
                );

            DROP POLICY IF EXISTS storage_readiness_artifacts_read ON storage.objects;
            CREATE POLICY storage_readiness_artifacts_read
                ON storage.objects FOR SELECT
                USING (
                    bucket_id = 'readiness-artifacts'
                    AND auth.uid() IS NOT NULL
                    AND (
                        (storage.foldername(name))[1] = auth.uid()::text
                        OR public.current_user_role() IN ('reviewer', 'admin')
                    )
                );
        $pol$;
    ELSE
        RAISE NOTICE 'Deferred storage.objects RLS policies: role % is not a member of supabase_storage_admin. Private buckets remain default-deny (RLS on, zero public policies) until policies are applied via Supabase Dashboard SQL Editor or CLI.', current_user;
    END IF;
END $$;

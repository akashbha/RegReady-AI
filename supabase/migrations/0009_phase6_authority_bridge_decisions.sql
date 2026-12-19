-- RegReady AI — Migration 0009: Phase 6 AuthorityBridge Lifecycle & Append-Only Decisions
-- Preserves applied migrations 0001-0008 unmodified.
-- Uses public.current_auth_uid() (never raw auth.uid() inside SECURITY INVOKER triggers).

-- ============================================================================
-- 1. Extend public.escalation_cases for Bounded Lifecycle, Dossier & Provenance
-- ============================================================================
ALTER TABLE public.escalation_cases
    ADD COLUMN IF NOT EXISTS case_revision integer NOT NULL DEFAULT 0 CHECK (case_revision >= 0),
    ADD COLUMN IF NOT EXISTS ruleset_version text NOT NULL DEFAULT '1.0.0-synthetic',
    ADD COLUMN IF NOT EXISTS requested_questions_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS clarification_response text,
    ADD COLUMN IF NOT EXISTS dossier_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS resolved_by uuid REFERENCES public.user_profiles(id),
    ADD COLUMN IF NOT EXISTS resolved_at timestamptz,
    ADD COLUMN IF NOT EXISTS last_action_by uuid REFERENCES public.user_profiles(id),
    ADD COLUMN IF NOT EXISTS last_action_at timestamptz;

ALTER TABLE public.escalation_cases
    DROP CONSTRAINT IF EXISTS uq_escalation_cases_id_case,
    ADD CONSTRAINT uq_escalation_cases_id_case UNIQUE (id, case_id);

-- Prevent duplicate active escalations for the same case and trigger reason
CREATE UNIQUE INDEX IF NOT EXISTS uq_escalation_cases_active_trigger
    ON public.escalation_cases (case_id, trigger_reason)
    WHERE status IN ('open', 'in_review', 'returned_to_user');

CREATE INDEX IF NOT EXISTS idx_escalation_cases_assigned_reviewer
    ON public.escalation_cases (assigned_reviewer_id, status, updated_at DESC);

-- ============================================================================
-- 2. Escalation Governance Trigger & Owner Response Policy
-- ============================================================================
CREATE OR REPLACE FUNCTION public.enforce_escalation_governance()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public
AS $$
DECLARE
    v_actor_uid uuid;
    v_actor_role public.user_role;
    v_target_role public.user_role;
    v_is_owner boolean;
    v_is_assigned_reviewer boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'escalation_cases cannot be deleted; maintain complete escalation history';
    END IF;

    v_actor_uid := public.current_auth_uid();
    v_actor_role := public.current_user_role();

    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'open' THEN
            RAISE EXCEPTION 'New escalations must be created in open status';
        END IF;
        IF NEW.resolved_by IS NOT NULL OR NEW.resolved_at IS NOT NULL THEN
            RAISE EXCEPTION 'New escalations cannot be inserted with resolved provenance';
        END IF;
        IF NEW.last_action_by IS NOT NULL AND NEW.last_action_by IS DISTINCT FROM v_actor_uid THEN
            RAISE EXCEPTION 'last_action_by must match authenticated actor';
        END IF;
        IF NEW.assigned_reviewer_id IS NOT NULL THEN
            IF v_actor_role IS DISTINCT FROM 'admin' THEN
                RAISE EXCEPTION 'Only administrators may assign reviewers on escalation creation';
            END IF;
            SELECT up.role INTO v_target_role
            FROM public.user_profiles up
            WHERE up.id = NEW.assigned_reviewer_id;
            IF NOT FOUND OR v_target_role NOT IN ('reviewer', 'admin') THEN
                RAISE EXCEPTION 'Assigned reviewer must have reviewer or admin role';
            END IF;
        END IF;
        RETURN NEW;
    END IF;

    -- Immutable core identity
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.case_id IS DISTINCT FROM OLD.case_id
       OR NEW.trigger_reason IS DISTINCT FROM OLD.trigger_reason
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Escalation identity and trigger_reason are immutable';
    END IF;

    IF v_actor_uid IS NULL OR v_actor_role IS NULL THEN
        RAISE EXCEPTION 'Authenticated actor identity required for escalation transitions';
    END IF;

    IF NEW.last_action_by IS NOT NULL AND NEW.last_action_by IS DISTINCT FROM v_actor_uid THEN
        RAISE EXCEPTION 'last_action_by must match authenticated actor';
    END IF;

    v_is_owner := public.owns_case(OLD.case_id);
    v_is_assigned_reviewer := (
        v_actor_role = 'reviewer' AND OLD.assigned_reviewer_id = v_actor_uid
    );

    -- Assignment changes restricted strictly to admins, targeting reviewer/admin accounts only
    IF NEW.assigned_reviewer_id IS DISTINCT FROM OLD.assigned_reviewer_id THEN
        IF v_actor_role <> 'admin' THEN
            RAISE EXCEPTION 'Only administrators may assign or reassign escalation reviewers';
        END IF;
        IF NEW.assigned_reviewer_id IS NOT NULL THEN
            SELECT up.role INTO v_target_role
            FROM public.user_profiles up
            WHERE up.id = NEW.assigned_reviewer_id;
            IF NOT FOUND OR v_target_role NOT IN ('reviewer', 'admin') THEN
                RAISE EXCEPTION 'Assigned reviewer must have reviewer or admin role';
            END IF;
        END IF;
    END IF;

    -- Owner permissions are strictly bounded to responding when returned_to_user
    IF v_is_owner AND v_actor_role = 'msme_applicant' THEN
        IF OLD.status <> 'returned_to_user' THEN
            RAISE EXCEPTION 'Applicants can only update escalations in returned_to_user status';
        END IF;
        IF NEW.summary IS DISTINCT FROM OLD.summary
           OR NEW.unresolved_items_json IS DISTINCT FROM OLD.unresolved_items_json
           OR NEW.ruleset_version IS DISTINCT FROM OLD.ruleset_version
           OR NEW.reviewer_notes IS DISTINCT FROM OLD.reviewer_notes
           OR NEW.decision_json IS DISTINCT FROM OLD.decision_json
           OR NEW.requested_questions_json IS DISTINCT FROM OLD.requested_questions_json
           OR NEW.resolved_by IS DISTINCT FROM OLD.resolved_by
           OR NEW.resolved_at IS DISTINCT FROM OLD.resolved_at THEN
            RAISE EXCEPTION 'Applicants cannot modify reviewer notes, decisions, or resolution metadata';
        END IF;
        IF NEW.status NOT IN ('open', 'in_review') THEN
            RAISE EXCEPTION 'Applicant clarification response must return escalation to open or in_review';
        END IF;
        RETURN NEW;
    END IF;

    IF v_actor_role <> 'admin' AND NOT v_is_assigned_reviewer THEN
        RAISE EXCEPTION 'Caller is not authorized to update this escalation';
    END IF;

    -- Enforce valid deterministic state machine transitions
    IF OLD.status = 'open' AND NEW.status NOT IN ('open', 'in_review', 'returned_to_user') THEN
        RAISE EXCEPTION 'Invalid escalation transition from open to %', NEW.status;
    ELSIF OLD.status = 'in_review' AND NEW.status NOT IN ('open', 'in_review', 'returned_to_user', 'resolved') THEN
        RAISE EXCEPTION 'Invalid escalation transition from in_review to %', NEW.status;
    ELSIF OLD.status = 'returned_to_user' AND NEW.status NOT IN ('open', 'in_review', 'returned_to_user') THEN
        RAISE EXCEPTION 'Invalid escalation transition from returned_to_user to %', NEW.status;
    ELSIF OLD.status = 'resolved' THEN
        IF NEW.status <> 'in_review' OR v_actor_role <> 'admin' THEN
            RAISE EXCEPTION 'Resolved escalations are immutable (only admin reopen to in_review is permitted)';
        END IF;
        IF NEW.resolved_by IS NOT NULL OR NEW.resolved_at IS NOT NULL THEN
            RAISE EXCEPTION 'Reopening a resolved escalation must clear active resolved_by and resolved_at while preserving decision history';
        END IF;
    END IF;

    IF OLD.status <> 'resolved' AND NEW.status <> 'resolved' THEN
        IF NEW.resolved_by IS DISTINCT FROM OLD.resolved_by
           OR NEW.resolved_at IS DISTINCT FROM OLD.resolved_at THEN
            RAISE EXCEPTION 'Resolution provenance can only change during resolution or admin reopen';
        END IF;
    END IF;

    IF NEW.status = 'resolved' AND OLD.status <> 'resolved' THEN
        IF NEW.resolved_by IS NULL
           OR NEW.resolved_by IS DISTINCT FROM v_actor_uid
           OR NEW.resolved_at IS NULL THEN
            RAISE EXCEPTION 'Resolved escalations must record authenticated resolved_by and resolved_at';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.enforce_escalation_governance() FROM PUBLIC;

DROP TRIGGER IF EXISTS trg_escalation_cases_governance ON public.escalation_cases;
CREATE TRIGGER trg_escalation_cases_governance
BEFORE INSERT OR UPDATE OR DELETE ON public.escalation_cases
FOR EACH ROW EXECUTE FUNCTION public.enforce_escalation_governance();

DROP POLICY IF EXISTS escalation_cases_reviewer_admin_insert ON public.escalation_cases;
CREATE POLICY escalation_cases_reviewer_admin_insert
    ON public.escalation_cases FOR INSERT TO regready_app_runtime
    WITH CHECK (public.current_user_role() = 'admin' OR public.can_review_case(case_id));

DROP POLICY IF EXISTS escalation_cases_owner_respond_update ON public.escalation_cases;
CREATE POLICY escalation_cases_owner_respond_update
    ON public.escalation_cases FOR UPDATE TO regready_app_runtime
    USING (public.owns_case(case_id) AND status = 'returned_to_user')
    WITH CHECK (public.owns_case(case_id) AND status IN ('open', 'in_review'));

-- ============================================================================
-- 3. Append-Only Escalation Decision, Clarification & Response Log
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.escalation_decisions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    escalation_id uuid NOT NULL,
    case_id uuid NOT NULL,
    action_type text NOT NULL CHECK (
        action_type IN (
            'escalated',
            'assigned',
            'reassigned',
            'unassigned',
            'review_started',
            'clarification_requested',
            'applicant_responded',
            'evidence_disposition',
            'resolved',
            'reopened'
        )
    ),
    from_status text,
    to_status text,
    actor_user_id uuid NOT NULL REFERENCES public.user_profiles(id),
    actor_role public.user_role NOT NULL,
    assigned_reviewer_id uuid REFERENCES public.user_profiles(id),
    summary text NOT NULL CHECK (char_length(btrim(summary)) >= 1),
    details_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    case_revision integer NOT NULL CHECK (case_revision >= 0),
    ruleset_version text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT fk_escalation_decisions_esc_case
        FOREIGN KEY (escalation_id, case_id)
        REFERENCES public.escalation_cases (id, case_id)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_escalation_decisions_esc_created
    ON public.escalation_decisions (escalation_id, created_at ASC);

CREATE INDEX IF NOT EXISTS idx_escalation_decisions_case_created
    ON public.escalation_decisions (case_id, created_at ASC);

CREATE OR REPLACE FUNCTION public.prevent_escalation_decision_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public
AS $$
BEGIN
    RAISE EXCEPTION 'escalation_decisions is append-only; UPDATE and DELETE are prohibited';
END;
$$;

REVOKE ALL ON FUNCTION public.prevent_escalation_decision_mutation() FROM PUBLIC;

DROP TRIGGER IF EXISTS trg_escalation_decisions_immutable ON public.escalation_decisions;
CREATE TRIGGER trg_escalation_decisions_immutable
BEFORE UPDATE OR DELETE ON public.escalation_decisions
FOR EACH ROW EXECUTE FUNCTION public.prevent_escalation_decision_mutation();

CREATE OR REPLACE FUNCTION public.enforce_escalation_decision_provenance()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public
AS $$
DECLARE
    v_actor_uid uuid;
    v_actor_role public.user_role;
    v_assigned_reviewer uuid;
BEGIN
    v_actor_uid := public.current_auth_uid();
    v_actor_role := public.current_user_role();

    IF v_actor_uid IS NULL OR v_actor_role IS NULL THEN
        RAISE EXCEPTION 'Authenticated actor provenance required for escalation_decisions';
    END IF;
    IF NEW.actor_user_id IS DISTINCT FROM v_actor_uid THEN
        RAISE EXCEPTION 'Decision actor_user_id must match authenticated caller';
    END IF;
    IF NEW.actor_role IS DISTINCT FROM v_actor_role THEN
        RAISE EXCEPTION 'Decision actor_role must match authenticated caller profile role';
    END IF;

    IF v_actor_role = 'reviewer' THEN
        SELECT ec.assigned_reviewer_id INTO v_assigned_reviewer
        FROM public.escalation_cases ec
        WHERE ec.id = NEW.escalation_id
          AND ec.case_id = NEW.case_id;
        IF NOT FOUND OR v_assigned_reviewer IS DISTINCT FROM v_actor_uid THEN
            RAISE EXCEPTION 'Reviewers can only record decisions for escalations specifically assigned to them';
        END IF;
        IF NEW.action_type NOT IN (
            'review_started', 'clarification_requested', 'evidence_disposition', 'resolved'
        ) THEN
            RAISE EXCEPTION 'Action type % is not permitted for reviewer role', NEW.action_type;
        END IF;
    ELSIF v_actor_role = 'msme_applicant' THEN
        IF NOT public.owns_case(NEW.case_id)
           OR NEW.action_type NOT IN ('escalated', 'applicant_responded') THEN
            RAISE EXCEPTION 'Applicants can only record owner escalation or clarification responses';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.enforce_escalation_decision_provenance() FROM PUBLIC;

DROP TRIGGER IF EXISTS trg_escalation_decisions_provenance ON public.escalation_decisions;
CREATE TRIGGER trg_escalation_decisions_provenance
BEFORE INSERT ON public.escalation_decisions
FOR EACH ROW EXECUTE FUNCTION public.enforce_escalation_decision_provenance();

ALTER TABLE public.escalation_decisions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS escalation_decisions_select ON public.escalation_decisions;
CREATE POLICY escalation_decisions_select
    ON public.escalation_decisions FOR SELECT
    USING (public.owns_case(case_id) OR public.can_review_case(case_id));

DROP POLICY IF EXISTS escalation_decisions_insert ON public.escalation_decisions;
CREATE POLICY escalation_decisions_insert
    ON public.escalation_decisions FOR INSERT TO regready_app_runtime
    WITH CHECK (
        actor_user_id = public.current_auth_uid()
        AND actor_role = public.current_user_role()
        AND (
            public.current_user_role() = 'admin'
            OR (
                public.current_user_role() = 'reviewer'
                AND EXISTS (
                    SELECT 1
                    FROM public.escalation_cases ec
                    WHERE ec.id = escalation_id
                      AND ec.case_id = escalation_decisions.case_id
                      AND ec.assigned_reviewer_id = public.current_auth_uid()
                )
                AND action_type IN (
                    'review_started',
                    'clarification_requested',
                    'evidence_disposition',
                    'resolved'
                )
            )
            OR (
                public.owns_case(case_id)
                AND public.current_user_role() = 'msme_applicant'
                AND action_type IN ('escalated', 'applicant_responded')
            )
        )
    );

GRANT SELECT ON public.escalation_decisions TO authenticated;
GRANT SELECT, INSERT ON public.escalation_decisions TO regready_app_runtime;
GRANT SELECT, INSERT ON public.escalation_decisions TO service_role;

-- ============================================================================
-- 4. Bounded Assigned-Reviewer Deterministic Re-Evaluation Scope
--    (Confirmed applicant facts, versions, documents & transcripts stay owner-only)
-- ============================================================================
CREATE OR REPLACE FUNCTION public.protect_business_case_reviewer_reeval()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public
AS $$
BEGIN
    IF NOT public.owns_case(OLD.id) THEN
        IF NEW.id IS DISTINCT FROM OLD.id
           OR NEW.case_code IS DISTINCT FROM OLD.case_code
           OR NEW.owner_user_id IS DISTINCT FROM OLD.owner_user_id
           OR NEW.journey_code IS DISTINCT FROM OLD.journey_code
           OR NEW.business_name IS DISTINCT FROM OLD.business_name
           OR NEW.preferred_language IS DISTINCT FROM OLD.preferred_language
           OR NEW.is_synthetic IS DISTINCT FROM OLD.is_synthetic
           OR NEW.active_ruleset_id IS DISTINCT FROM OLD.active_ruleset_id
           OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION 'Reviewers and admins cannot modify case ownership or identity fields during re-evaluation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.protect_business_case_reviewer_reeval() FROM PUBLIC;

DROP TRIGGER IF EXISTS trg_business_cases_protect_reviewer_reeval ON public.business_cases;
CREATE TRIGGER trg_business_cases_protect_reviewer_reeval
BEFORE UPDATE ON public.business_cases
FOR EACH ROW EXECUTE FUNCTION public.protect_business_case_reviewer_reeval();

DROP POLICY IF EXISTS business_cases_reviewer_reeval_update ON public.business_cases;
CREATE POLICY business_cases_reviewer_reeval_update
    ON public.business_cases FOR UPDATE TO regready_app_runtime
    USING (public.can_review_case(id))
    WITH CHECK (public.can_review_case(id));

DROP POLICY IF EXISTS rule_executions_reviewer_reeval_insert ON public.rule_executions;
CREATE POLICY rule_executions_reviewer_reeval_insert
    ON public.rule_executions FOR INSERT TO regready_app_runtime
    WITH CHECK (public.can_review_case(case_id));

DROP POLICY IF EXISTS regulatory_state_ledger_reviewer_reeval_insert ON public.regulatory_state_ledger;
CREATE POLICY regulatory_state_ledger_reviewer_reeval_insert
    ON public.regulatory_state_ledger FOR INSERT TO regready_app_runtime
    WITH CHECK (public.can_review_case(case_id));

DROP POLICY IF EXISTS regulatory_state_ledger_reviewer_reeval_update ON public.regulatory_state_ledger;
CREATE POLICY regulatory_state_ledger_reviewer_reeval_update
    ON public.regulatory_state_ledger FOR UPDATE TO regready_app_runtime
    USING (public.can_review_case(case_id))
    WITH CHECK (public.can_review_case(case_id));

DROP POLICY IF EXISTS path_deltas_reviewer_reeval_insert ON public.path_deltas;
CREATE POLICY path_deltas_reviewer_reeval_insert
    ON public.path_deltas FOR INSERT TO regready_app_runtime
    WITH CHECK (public.can_review_case(case_id));

DROP POLICY IF EXISTS evidence_edges_reviewer_reeval_insert ON public.evidence_edges;
CREATE POLICY evidence_edges_reviewer_reeval_insert
    ON public.evidence_edges FOR INSERT TO regready_app_runtime
    WITH CHECK (public.can_review_case(case_id));

DROP POLICY IF EXISTS readiness_packs_reviewer_reeval_insert ON public.readiness_packs;
CREATE POLICY readiness_packs_reviewer_reeval_insert
    ON public.readiness_packs FOR INSERT TO regready_app_runtime
    WITH CHECK (public.can_review_case(case_id));

DROP POLICY IF EXISTS readiness_packs_reviewer_reeval_update ON public.readiness_packs;
CREATE POLICY readiness_packs_reviewer_reeval_update
    ON public.readiness_packs FOR UPDATE TO regready_app_runtime
    USING (public.can_review_case(case_id))
    WITH CHECK (public.can_review_case(case_id));

DROP POLICY IF EXISTS readiness_pack_citations_reviewer_reeval_insert ON public.readiness_pack_source_citations;
CREATE POLICY readiness_pack_citations_reviewer_reeval_insert
    ON public.readiness_pack_source_citations FOR INSERT TO regready_app_runtime
    WITH CHECK (public.can_review_case(case_id));


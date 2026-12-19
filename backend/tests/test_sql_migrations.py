"""Static verification of Supabase PostgreSQL + pgvector + RLS SQL migrations."""

from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "supabase" / "migrations"

EXPECTED_TABLES = [
    "user_profiles",
    "regulatory_sources",
    "source_clauses",
    "rulesets",
    "business_cases",
    "conversation_turns",
    "documents",
    "document_extractions",
    "business_facts",
    "business_fact_versions",
    "fact_contradictions",
    "rule_executions",
    "regulatory_state_ledger",
    "readiness_packs",
    "path_deltas",
    "evidence_edges",
    "escalation_cases",
    "evaluation_runs",
    "evaluation_case_results",
    "audit_logs",
]


def test_schema_migration_defines_all_tables_pgvector_and_immutability() -> None:
    schema_sql = (MIGRATIONS_DIR / "0001_initial_schema.sql").read_text(encoding="utf-8")
    assert "CREATE EXTENSION IF NOT EXISTS vector;" in schema_sql
    for table in EXPECTED_TABLES:
        assert f"CREATE TABLE IF NOT EXISTS public.{table}" in schema_sql
    assert "prevent_audit_log_mutation()" in schema_sql
    assert "BEFORE UPDATE OR DELETE ON public.audit_logs" in schema_sql


def test_rls_migration_protects_every_table_and_private_buckets() -> None:
    rls_sql = (MIGRATIONS_DIR / "0002_rls_and_storage.sql").read_text(encoding="utf-8")
    for table in EXPECTED_TABLES:
        assert f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;" in rls_sql
    assert "'msme-documents'" in rls_sql
    assert "'readiness-artifacts'" in rls_sql
    assert "false," in rls_sql


def test_phase2_hardening_migration_adds_immutability_revision_and_grants() -> None:
    p2_sql = (MIGRATIONS_DIR / "0003_phase2_hardening.sql").read_text(encoding="utf-8")
    assert "prevent_fact_version_mutation()" in p2_sql
    assert "BEFORE UPDATE OR DELETE ON public.business_fact_versions" in p2_sql
    assert "ADD COLUMN IF NOT EXISTS case_revision integer NOT NULL DEFAULT 0" in p2_sql
    assert "chk_rulesets_synthetic_env_match" in p2_sql
    assert "REVOKE ALL ON FUNCTION public.current_user_role() FROM PUBLIC;" in p2_sql
    assert "SET search_path = public" in p2_sql


def test_phase4_migration_0006_adds_rag_docintel_rls_and_vector_constraints() -> None:
    p4_sql = (MIGRATIONS_DIR / "0006_phase4_knowledge_and_docintel.sql").read_text(
        encoding="utf-8"
    )
    assert "chk_regulatory_sources_synthetic_isolation" in p4_sql
    assert "chk_regulatory_sources_active_provenance" in p4_sql
    assert "chk_regulatory_sources_superseded_not_self" in p4_sql
    assert "embedding_dimension IS NOT NULL" in p4_sql
    assert "embedding_dimension = 1536" in p4_sql
    assert "embedding_model IS NOT NULL" in p4_sql
    assert "btrim(embedding_model) <> ''" in p4_sql
    assert "embedding_version IS NOT NULL" in p4_sql
    assert "btrim(embedding_version) <> ''" in p4_sql
    assert "content_hash IS NOT NULL" in p4_sql
    assert "content_hash ~ '^[a-f0-9]{64}$'" in p4_sql
    assert "search_tsv_simple" in p4_sql
    assert "USING hnsw (embedding vector_cosine_ops)" in p4_sql
    assert "uq_documents_id_case UNIQUE (id, case_id)" in p4_sql
    assert "fk_document_extractions_doc_case" in p4_sql
    assert "fk_case_evidence_submissions_doc_case" in p4_sql
    assert "fk_fact_versions_doc_case" in p4_sql
    assert "trg_documents_immutable_identity" in p4_sql
    assert "trg_document_extractions_preserve_provenance" in p4_sql
    assert "trg_regulatory_sources_governance" in p4_sql
    assert "trg_source_clauses_immutability" in p4_sql
    assert "public.flag_ruleset_source_impact(p_source_id uuid)" in p4_sql
    assert "public.has_historical_source_access(target_source_id uuid)" in p4_sql
    assert "payload_json::text LIKE" not in p4_sql
    assert "jsonb_build_array(sc.clause_ref)" not in p4_sql
    assert "readiness_pack_source_citations" in p4_sql
    assert "uq_readiness_packs_id_case UNIQUE (id, case_id)" in p4_sql
    assert "ocr_backend_used text" in p4_sql
    assert "quality_warnings_json jsonb" in p4_sql
    assert "discrepancies_json jsonb" in p4_sql
    assert "prompt_injection_flagged boolean" in p4_sql
    assert "source_facts_json jsonb" in p4_sql
    assert "page_numbers_json jsonb" in p4_sql
    assert "bounding_boxes_json jsonb" in p4_sql
    assert "confidence_notes text" in p4_sql
    assert "v_actor_uid := auth.uid();" in p4_sql
    assert "rulesets_reviewer_admin_update" in p4_sql
    assert "CREATE POLICY rulesets_admin_update" in p4_sql
    assert "FOR ALL TO regready_app_runtime" not in p4_sql
    assert "regulatory_sources_admin_insert" in p4_sql
    assert "regulatory_sources_admin_update" in p4_sql
    assert "source_clauses_admin_insert" in p4_sql
    assert "source_clauses_admin_update" in p4_sql
    assert "documents_owner_update" in p4_sql
    assert "document_extractions_owner_insert" in p4_sql
    assert "document_extractions_owner_update" in p4_sql
    assert "source_change_review_required" in p4_sql
    assert "GRANT SELECT, INSERT ON public.evaluation_runs" in p4_sql
    assert (
        "REVOKE ALL ON FUNCTION public.flag_ruleset_source_impact(uuid) "
        "FROM PUBLIC, anon, authenticated;"
    ) in p4_sql
    assert "regready_app_runtime" in p4_sql


def test_phase5_migration_0007_adds_checkpoints_pdf_artifacts_and_triggers() -> None:
    p5_sql = (MIGRATIONS_DIR / "0007_phase5_langgraph_checkpoints_and_pdf_artifacts.sql").read_text(
        encoding="utf-8"
    )
    assert "CREATE TABLE IF NOT EXISTS public.workflow_checkpoints" in p5_sql
    assert "ALTER TABLE public.workflow_checkpoints ENABLE ROW LEVEL SECURITY;" in p5_sql
    assert "workflow_checkpoints_select" in p5_sql
    assert "workflow_checkpoints_owner_insert" in p5_sql
    assert "workflow_checkpoints_owner_update" in p5_sql
    assert (
        "GRANT SELECT, INSERT, UPDATE ON public.workflow_checkpoints "
        "TO regready_app_runtime" in p5_sql
    )
    assert "trg_workflow_checkpoints_updated_at" in p5_sql
    assert "chk_workflow_checkpoints_thread_matches_case" in p5_sql
    assert "enforce_workflow_checkpoint_integrity()" in p5_sql
    assert "trg_workflow_checkpoints_integrity" in p5_sql
    assert "ADD COLUMN IF NOT EXISTS artifact_storage_bucket text" in p5_sql
    assert "ADD COLUMN IF NOT EXISTS artifact_sha256 text" in p5_sql
    assert "chk_readiness_packs_artifact_sha256" in p5_sql
    assert "chk_readiness_packs_artifact_bucket" in p5_sql
    assert "chk_readiness_packs_artifact_completeness" in p5_sql
    assert "artifact_storage_bucket IS NOT NULL" in p5_sql
    assert "artifact_mime_type IS NOT NULL" in p5_sql
    assert "artifact_language IS NULL" in p5_sql
    assert "protect_readiness_pack_artifact_invalidation()" in p5_sql
    assert "NEW.artifact_storage_path IS DISTINCT FROM OLD.artifact_storage_path" in p5_sql
    assert "trg_readiness_packs_protect_artifacts" in p5_sql
    # Never weaken audit or historical immutability
    assert "DELETE FROM" not in p5_sql
    assert "DROP TABLE" not in p5_sql


def test_migration_0008_provides_scoped_security_definer_auth_uid_helper() -> None:
    p8_sql = (MIGRATIONS_DIR / "0008_scoped_auth_uid_helper_for_triggers.sql").read_text(
        encoding="utf-8"
    )
    assert "CREATE OR REPLACE FUNCTION public.current_auth_uid()" in p8_sql
    assert "SECURITY DEFINER" in p8_sql
    assert "SET search_path = pg_catalog, auth" in p8_sql
    assert "SELECT auth.uid();" in p8_sql
    assert "REVOKE ALL ON FUNCTION public.current_auth_uid() FROM PUBLIC;" in p8_sql
    assert "REVOKE ALL ON FUNCTION public.current_auth_uid() FROM anon;" in p8_sql
    assert "REVOKE ALL ON FUNCTION public.current_auth_uid() FROM authenticated;" in p8_sql
    assert (
        "GRANT EXECUTE ON FUNCTION public.current_auth_uid() "
        "TO regready_app_runtime, service_role;" in p8_sql
    )
    assert "GRANT USAGE ON SCHEMA auth" not in p8_sql
    p8_code = "\n".join(
        line for line in p8_sql.splitlines() if not line.lstrip().startswith("--")
    )
    assert "auth.users" not in p8_code
    assert "EXECUTE " not in p8_code.replace("GRANT EXECUTE", "")
    assert "public.preserve_document_extraction_provenance()" in p8_sql
    assert "public.enforce_regulatory_source_governance()" in p8_sql
    assert "public.current_auth_uid()" in p8_sql


def test_phase6_migration_0009_enforces_authority_bridge_and_uses_current_auth_uid() -> None:
    p9_sql = (MIGRATIONS_DIR / "0009_phase6_authority_bridge_decisions.sql").read_text(
        encoding="utf-8"
    )
    p9_code = "\n".join(
        line for line in p9_sql.splitlines() if not line.lstrip().startswith("--")
    )
    # Never invoke raw auth.uid() inside SECURITY INVOKER triggers/policies on 0009
    assert "auth.uid()" not in p9_code
    assert "public.current_auth_uid()" in p9_code
    assert "uq_escalation_cases_active_trigger" in p9_code
    assert "CREATE TABLE IF NOT EXISTS public.escalation_decisions" in p9_code
    assert "prevent_escalation_decision_mutation()" in p9_code
    assert "enforce_escalation_decision_provenance()" in p9_code
    assert "actor_role = public.current_user_role()" in p9_code
    assert "ec.assigned_reviewer_id = public.current_auth_uid()" in p9_code
    assert "protect_business_case_reviewer_reeval()" in p9_code
    assert "escalation_cases_owner_respond_update" in p9_code
    assert "GRANT SELECT, INSERT ON public.escalation_decisions TO regready_app_runtime;" in p9_code


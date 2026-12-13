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

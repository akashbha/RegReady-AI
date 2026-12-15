"""Seed representative synthetic records under migrations 0001-0005 before upgrading to 0006."""

from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path

from psycopg.types.json import Jsonb
from pydantic import SecretStr

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.core.config import Settings  # noqa: E402
from app.db import open_tls_connection  # noqa: E402


def main() -> None:
    upgrade_url = os.environ["TEST_PG17_UPGRADE_URL"]
    sslroot = os.getenv("SUPABASE_PG_SSLROOTCERT", "")
    settings = Settings(
        _env_file=None,
        app_env="development",
        database_url=SecretStr(upgrade_url),
        supabase_pg_sslrootcert=sslroot,
    )
    uid = "11111111-1111-4111-8111-111111111111"
    case_id = str(uuid.uuid4())
    doc_id = str(uuid.uuid4())
    fact_id = str(uuid.uuid4())
    ver_id = str(uuid.uuid4())
    pack_id = str(uuid.uuid4())
    ext_id = str(uuid.uuid4())
    ev_id = str(uuid.uuid4())
    rule_exec_id = str(uuid.uuid4())
    ruleset_id = "00000000-0000-4000-8000-202600000001"
    sha_dummy = "a" * 64

    conn = open_tls_connection(settings, use_app_runtime=False)
    try:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO auth.users (id, email) "
                    "VALUES (%s, %s) ON CONFLICT (id) DO NOTHING",
                    (uid, "upgrade-applicant@synthetic.example"),
                )
                cur.execute(
                    "INSERT INTO public.user_profiles (id, role, display_name, preferred_language) "
                    "VALUES (%s, 'msme_applicant', 'Pre-0006 Applicant', 'en-IN') "
                    "ON CONFLICT (id) DO NOTHING",
                    (uid,),
                )
                cur.execute(
                    "INSERT INTO public.business_cases ("
                    "id, owner_user_id, case_code, business_name, is_synthetic, journey_code, "
                    "status, active_ruleset_id, evaluated_pathway_code, case_revision"
                    ") VALUES (%s, %s, 'SYN-UPGRADE-PRE0006', 'Pre-0006 Synthetic Mill', true, "
                    "'SYNTHETIC-MSME-REG-2026', 'active', %s, 'PATHWAY_MICRO_EXEMPT_FILING', 1)",
                    (case_id, uid, ruleset_id),
                )
                cur.execute(
                    "INSERT INTO public.documents ("
                    "id, case_id, uploaded_by, document_type, original_filename, mime_type, "
                    "file_size_bytes, storage_bucket, storage_object_path, sha256_hash, "
                    "intake_status"
                    ") VALUES (%s, %s, %s, 'synthetic_turnover_ledger', 'pre0006.pdf', "
                    "'application/pdf', 2048, 'msme-documents', %s, %s, 'extracted')",
                    (doc_id, case_id, uid, f"{uid}/{case_id}/{doc_id}/pre0006.pdf", sha_dummy),
                )
                cur.execute(
                    "INSERT INTO public.document_extractions ("
                    "id, document_id, case_id, extractor_provider, extracted_fields_json, "
                    "reviewed_status"
                    ") VALUES (%s, %s, %s, 'pymupdf+deterministic', %s, 'accepted')",
                    (ext_id, doc_id, case_id, Jsonb([{"field_id": "annual_turnover_inr"}])),
                )
                cur.execute(
                    "INSERT INTO public.case_evidence_submissions ("
                    "id, case_id, evidence_key, evidence_type, title, status, "
                    "storage_document_id"
                    ") VALUES (%s, %s, %s, 'synthetic_turnover_ledger', 'pre0006.pdf', "
                    "'verified', %s)",
                    (ev_id, case_id, doc_id, doc_id),
                )
                cur.execute(
                    "INSERT INTO public.business_facts ("
                    "id, case_id, fact_key, data_type, is_decision_critical, "
                    "verification_status"
                    ") VALUES (%s, %s, 'annual_turnover_inr', 'decimal_inr', true, "
                    "'evidence_supported')",
                    (fact_id, case_id),
                )
                cur.execute(
                    "INSERT INTO public.business_fact_versions ("
                    "id, fact_id, case_id, version_no, fact_value_json, value_type, "
                    "source_type, source_document_id, source_evidence_ref, "
                    "verification_status, confirmation_status"
                    ") VALUES (%s, %s, %s, 1, %s, 'decimal_inr', 'document', %s, %s, "
                    "'evidence_supported', 'confirmed')",
                    (
                        ver_id,
                        fact_id,
                        case_id,
                        Jsonb({"value": "4200000.00"}),
                        doc_id,
                        f"doc:{doc_id}",
                    ),
                )
                cur.execute(
                    "UPDATE public.business_facts SET current_version_id = %s WHERE id = %s",
                    (ver_id, fact_id),
                )
                cur.execute(
                    "INSERT INTO public.rule_executions ("
                    "id, case_id, ruleset_id, trigger_reason, input_fact_snapshot_json, "
                    "outcome_summary_json"
                    ") VALUES (%s, %s, %s, 'initial', '{}'::jsonb, '{}'::jsonb)",
                    (rule_exec_id, case_id, ruleset_id),
                )
                pack_payload = {
                    "pack_id": pack_id,
                    "case_id": case_id,
                    "case_revision": 1,
                    "version_no": 1,
                    "pack_type": "readiness_report",
                    "status": "current",
                    "readiness_outcome": "ready_for_mock_preparation",
                    "recommended_next_action": "Synthetic pre-0006 fixture",
                }
                cur.execute(
                    "INSERT INTO public.readiness_packs ("
                    "id, case_id, pack_type, version_no, status, payload_json, case_revision"
                    ") VALUES (%s, %s, 'readiness_report', 1, 'current', %s, 1)",
                    (pack_id, case_id, Jsonb(pack_payload)),
                )
        print(json.dumps({"seeded_upgrade_case_id": case_id, "document_id": doc_id}))
    finally:
        conn.close()


if __name__ == "__main__":
    main()

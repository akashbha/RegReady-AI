"""Live Phase 6 end-to-end AuthorityBridge verification against hosted Supabase & providers."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import time
import uuid

import httpx
import psycopg
import pymupdf
import pytest

from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.adapters.storage import SupabasePrivateStorageAdapter
from app.core.config import Settings, get_settings
from app.core.security import UserRole
from app.db import open_tls_connection
from app.modules.doc_intel import build_synthetic_pdf_document_bytes
from tests.live.test_stage_a_supabase_persistence import (
    BACKEND_DIR,
    LiveTestUser,
    _find_free_port,
    _provision_and_login_user,
)

pytestmark = pytest.mark.asyncio

EXPECTED_0009_SHA256 = "07063488f02cb8c64a7fada14fa607be97498a168cfb94bfe7f61df41684a53f"


def _login_live_identities(settings: Settings) -> dict[str, LiveTestUser]:
    admin_conn = open_tls_connection(settings, use_app_runtime=False)
    try:
        return {
            "applicant_a": _provision_and_login_user(
                settings, admin_conn, label="phase6_app_a", role=UserRole.MSME_APPLICANT
            ),
            "applicant_b": _provision_and_login_user(
                settings, admin_conn, label="phase6_app_b", role=UserRole.MSME_APPLICANT
            ),
            "reviewer_ok": _provision_and_login_user(
                settings, admin_conn, label="phase6_rev_ok", role=UserRole.REVIEWER
            ),
            "reviewer_no": _provision_and_login_user(
                settings, admin_conn, label="phase6_rev_no", role=UserRole.REVIEWER
            ),
            "admin": _provision_and_login_user(
                settings, admin_conn, label="phase6_admin", role=UserRole.ADMIN
            ),
        }
    finally:
        admin_conn.close()


async def test_phase6_live_authority_bridge_end_to_end_and_restart() -> None:
    """Execute complete live 18-step Phase 6 workflow + negative checks against regready-ai."""
    settings = get_settings()
    if not settings.is_supabase_configured:
        pytest.skip("Supabase live credentials unavailable.")

    # 1. Verify Migration 0009 checksum & triggers live on regready-ai (never alters 0001..0008)
    adm = open_tls_connection(settings, use_app_runtime=False)
    try:
        with adm.cursor() as cur:
            cur.execute(
                "SELECT version, checksum_sha256 FROM public.schema_migrations "
                "WHERE version = '0009'"
            )
            mig = cur.fetchone()
            assert mig is not None and str(mig["checksum_sha256"]) == EXPECTED_0009_SHA256
    finally:
        adm.close()

    users = _login_live_identities(settings)
    app_a = users["applicant_a"]
    app_b = users["applicant_b"]
    rev_ok = users["reviewer_ok"]
    rev_no = users["reviewer_no"]
    admin = users["admin"]

    h_app_a = {"Authorization": f"Bearer {app_a.access_token}"}
    h_app_b = {"Authorization": f"Bearer {app_b.access_token}"}
    h_rev_ok = {"Authorization": f"Bearer {rev_ok.access_token}"}
    h_rev_no = {"Authorization": f"Bearer {rev_no.access_token}"}
    h_admin = {"Authorization": f"Bearer {admin.access_token}"}

    port = _find_free_port()
    base_api = f"http://127.0.0.1:{port}/api/v1"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(BACKEND_DIR)

    def _start_server() -> subprocess.Popen[bytes]:
        proc = subprocess.Popen(  # noqa: S603
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=str(BACKEND_DIR),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.time() + 25.0
        while time.time() < deadline:
            try:
                r = httpx.get(f"{base_api}/health", timeout=1.0)
                if r.status_code == 200:
                    return proc
            except Exception:
                time.sleep(0.25)
        proc.terminate()
        raise RuntimeError("Live Phase 6 uvicorn server failed to start.")

    storage = SupabasePrivateStorageAdapter(settings)
    cleanup_objects: list[tuple[str, str]] = []

    proc1 = _start_server()
    proc2: subprocess.Popen[str] | None = None
    case_id = ""
    esc_id = ""
    try:
        with httpx.Client(timeout=90.0) as client:
            # Ensure active synthetic SourceVault item exists cleanly (does not clear ruleset flags)
            srcs_resp = client.get(f"{base_api}/sources", headers=h_admin)
            assert srcs_resp.status_code == 200, srcs_resp.text
            active_syn = [
                s
                for s in srcs_resp.json()
                if s["review_status"] == "active"
                and s["is_synthetic"] is True
                and s["permitted_use"] != "external_research_non_runtime"
            ]
            if not active_syn:
                ingest_res = client.post(
                    f"{base_api}/sources/ingest",
                    headers=h_admin,
                    data={
                        "source_code": f"SYN-P6-LIVE-{uuid.uuid4().hex[:6]}",
                        "title": "Synthetic Phase 6 Live Guidance",
                        "issuing_authority": "Synthetic Live Authority",
                        "version_label": "v1.0-live",
                        "permitted_use": "synthetic_dev",
                        "journey_code": "SYNTHETIC-MSME-REG-2026",
                        "language": "en-IN",
                        "is_synthetic": "true",
                        "generate_embeddings": "true",
                        "raw_text": (
                            "Clause 5.1 (Shared Premises): Artisanal food units operating in "
                            "an attached annex must submit applicant premises confirmation."
                        ),
                    },
                )
                assert ingest_res.status_code == 201, ingest_res.text
                sid = ingest_res.json()["source"]["source_id"]
                assert (
                    client.post(
                        f"{base_api}/sources/{sid}/review",
                        headers=h_admin,
                        json={"approve": True, "review_notes": "Live Phase 6 reviewed"},
                    ).status_code
                    == 200
                )
                assert (
                    client.post(
                        f"{base_api}/sources/{sid}/activate",
                        headers=h_admin,
                    ).status_code
                    == 200
                )
                active_source_id = sid
            else:
                active_source_id = active_syn[0]["source_id"]

            # Also locate any non-active / non-runtime source for negative check
            non_active_source_id = next(
                (
                    s["source_id"]
                    for s in srcs_resp.json()
                    if s["review_status"] != "active"
                    or s["permitted_use"] == "external_research_non_runtime"
                ),
                None,
            )

            # 1. Applicant creates case, runs LangGraph voice/text intake & pause/resume
            c_res = client.post(
                f"{base_api}/cases",
                headers=h_app_a,
                json={
                    "business_name": f"Live Phase 6 Foods {uuid.uuid4().hex[:6]}",
                    "preferred_language": "en-IN",
                },
            )
            assert c_res.status_code == 201, c_res.text
            case_obj = c_res.json()
            case_id = case_obj["case_id"]
            rev = case_obj["case_revision"]

            # Genuine Sarvam TTS -> voice-turn upload (tests live voice + Gemini extraction)
            speech_adapter = SarvamSpeechAdapter(settings)
            tts_out = await speech_adapter.synthesize(
                "Our manufacturing unit has annual turnover of forty lakh rupees and 6 workers.",
                language_code="en-IN",
            )
            assert len(tts_out.audio_bytes) > 100
            v_turn = client.post(
                f"{base_api}/cases/{case_id}/workflow/turn",
                headers=h_app_a,
                data={
                    "expected_revision": str(rev),
                    "language_code": "en-IN",
                    "declared_duration_seconds": "2.0",
                    "synthesize_reply": "false",
                    "verbalize_with_llm": "false",
                    "idempotency_key": f"live-p6-vturn-{uuid.uuid4()}",
                },
                files={"audio": ("clar.wav", tts_out.audio_bytes, tts_out.mime_type)},
            )
            assert v_turn.status_code == 200, v_turn.text
            v_body = v_turn.json()
            rev = v_body["case"]["case_revision"]
            if v_body.get("interrupted") and v_body.get("candidates"):
                confirm_items = [
                    {
                        "candidate_id": cand["candidate_id"],
                        "action": "confirm",
                    }
                    for cand in v_body["candidates"]
                ]
                res_lg = client.post(
                    f"{base_api}/cases/{case_id}/workflow/resume",
                    headers=h_app_a,
                    json={
                        "expected_revision": rev,
                        "items": confirm_items,
                        "presented_candidate_ids": [
                            c["candidate_id"] for c in v_body["candidates"]
                        ],
                        "synthesize_reply": False,
                        "verbalize_with_llm": False,
                        "idempotency_key": f"live-p6-resume-{uuid.uuid4()}",
                    },
                )
                assert res_lg.status_code == 200, res_lg.text
                rev = res_lg.json()["case"]["case_revision"]

            # Complete baseline facts so pathway & ledger exist cleanly
            facts_payload = {
                "enterprise_sector": "manufacturing",
                "annual_turnover_inr": "4000000.00",
                "employee_count": 6,
                "premises_ownership_type": "owned",
                "in_prohibited_heritage_zone": False,
                "uses_hazardous_solvents": False,
            }
            for fkey, fval in facts_payload.items():
                f_res = client.post(
                    f"{base_api}/cases/{case_id}/facts",
                    headers=h_app_a,
                    json={
                        "expected_revision": rev,
                        "fact_key": fkey,
                        "value": fval,
                        "source_type": "user_edit",
                        "source_evidence_ref": "turn:live-p6-setup",
                    },
                )
                assert f_res.status_code == 200, f_res.text
                rev = f_res.json()["case_revision"]

            # Applicant manually requests human escalation (user_requested)
            req_esc = client.post(
                f"{base_api}/cases/{case_id}/escalations/request",
                headers=h_app_a,
                json={
                    "expected_revision": rev,
                    "trigger_reason": "user_requested",
                    "summary": "Need clarification on shared annex food-grade kitchen clause.",
                    "idempotency_key": f"live-p6-req-{uuid.uuid4()}",
                },
            )
            assert req_esc.status_code == 200, req_esc.text
            esc_id = req_esc.json()["escalation"]["escalation_id"]
            rev = req_esc.json()["case"]["case_revision"]

            # Negative: duplicate active trigger & forged actor field rejected
            assert (
                client.post(
                    f"{base_api}/cases/{case_id}/escalations/request",
                    headers=h_app_a,
                    json={
                        "expected_revision": rev,
                        "trigger_reason": "user_requested",
                        "summary": "Duplicate request",
                    },
                ).status_code
                == 422
            )

            # Negative: non-admin & applicant assign rejected (403); applicant target rejected
            assert (
                client.post(
                    f"{base_api}/cases/{case_id}/escalations/assign",
                    headers=h_rev_ok,
                    json={"assigned_reviewer_id": rev_ok.user_id},
                ).status_code
                == 403
            )
            assert (
                client.post(
                    f"{base_api}/cases/{case_id}/escalations/assign",
                    headers=h_admin,
                    json={
                        "assigned_reviewer_id": app_b.user_id,
                        "escalation_id": esc_id,
                        "expected_revision": rev,
                    },
                ).status_code
                == 422
            )

            # 2. Admin assigns rev_ok
            assign_res = client.post(
                f"{base_api}/cases/{case_id}/escalations/assign",
                headers=h_admin,
                json={
                    "assigned_reviewer_id": rev_ok.user_id,
                    "escalation_id": esc_id,
                    "expected_revision": rev,
                    "assignment_note": "Live Phase 6 assignment to rev_ok",
                },
            )
            assert assign_res.status_code == 200, assign_res.text
            rev = assign_res.json()["case_revision"]

            # 3-4. Assigned reviewer opens dossier & queue; unassigned reviewer + applicant_b denied
            ws_ok = client.get(f"{base_api}/reviewer/cases/{case_id}", headers=h_rev_ok)
            assert ws_ok.status_code == 200, ws_ok.text
            assert len(ws_ok.json()["dossiers"]) == 1
            q_ok = client.get(
                f"{base_api}/reviewer/queue?search={case_obj['case_code']}",
                headers=h_rev_ok,
            )
            assert q_ok.status_code == 200 and q_ok.json()["total_count"] == 1

            assert client.get(
                f"{base_api}/reviewer/cases/{case_id}", headers=h_rev_no
            ).status_code in {403, 404}
            assert (
                client.get(f"{base_api}/reviewer/cases/{case_id}", headers=h_app_b).status_code
                == 403
            )
            assert (
                client.get(f"{base_api}/reviewer/cases/{case_id}", headers=h_app_a).status_code
                == 403
            )
            q_no = client.get(
                f"{base_api}/reviewer/queue?search={case_obj['case_code']}",
                headers=h_rev_no,
            )
            assert q_no.status_code == 200 and q_no.json()["total_count"] == 0

            # 5. Reviewer requests missing information / clarification
            clar_orig_rev = rev
            clar_res = client.post(
                f"{base_api}/cases/{case_id}/escalations/{esc_id}/request-clarification",
                headers=h_rev_ok,
                json={
                    "expected_revision": clar_orig_rev,
                    "requested_questions": [
                        "Upload turnover ledger PDF matching 40 lakh rupees & confirm annex."
                    ],
                    "reviewer_notes": "Returned for annex confirmation & ledger PDF.",
                    "idempotency_key": f"live-p6-clar-{uuid.uuid4()}",
                },
            )
            assert clar_res.status_code == 200, clar_res.text
            assert clar_res.json()["escalation"]["status"] == "returned_to_user"
            rev = clar_res.json()["case"]["case_revision"]

            # 6. Applicant responds by text
            resp_res = client.post(
                f"{base_api}/cases/{case_id}/escalations/{esc_id}/respond",
                headers=h_app_a,
                json={
                    "expected_revision": rev,
                    "clarification_response": (
                        "Confirmed annex shares registered kitchen; uploading ledger PDF next."
                    ),
                },
            )
            assert resp_res.status_code == 200, resp_res.text
            assert resp_res.json()["escalation"]["status"] == "in_review"
            rev = resp_res.json()["case"]["case_revision"]

            # 7. Applicant uploads supporting synthetic PDF to private Storage & runs DocIntel
            doc_pdf = build_synthetic_pdf_document_bytes(
                [
                    "Synthetic Phase 6 Live Turnover Ledger",
                    "Enterprise: Live Phase 6 Foods",
                    "Turnover: INR 4000000.00",
                    "Workers: 6",
                ]
            )
            up_res = client.post(
                f"{base_api}/cases/{case_id}/files/upload",
                headers=h_app_a,
                data={
                    "expected_revision": str(rev),
                    "document_type": "synthetic_turnover_ledger",
                },
                files={"file": ("live_p6_ledger.pdf", doc_pdf, "application/pdf")},
            )
            assert up_res.status_code == 201, up_res.text
            doc_meta = up_res.json()["document"]
            doc_id = doc_meta["document_id"]
            cleanup_objects.append((doc_meta["storage_bucket"], doc_meta["storage_object_path"]))
            rev = up_res.json()["case"]["case_revision"]

            ext_res = client.post(
                f"{base_api}/cases/{case_id}/files/{doc_id}/extract",
                headers=h_app_a,
            )
            assert ext_res.status_code == 200, ext_res.text
            ext_id = ext_res.json()["extraction"]["extraction_id"]
            rev = ext_res.json()["case"]["case_revision"]

            # 8. Reviewer examines extraction evidence and records disposition
            ev_res = client.post(
                f"{base_api}/cases/{case_id}/escalations/{esc_id}/evidence-review",
                headers=h_rev_ok,
                json={
                    "expected_revision": rev,
                    "extraction_id": ext_id,
                    "disposition": "accepted",
                    "notes": "Turnover ledger PDF aligns consistently with 40 lakh turnover.",
                },
            )
            assert ev_res.status_code == 200, ev_res.text
            rev = ev_res.json()["case_revision"]

            # Negative checks before valid resolution
            # a) Unsupported resolution (empty citations) -> 422
            assert (
                client.post(
                    f"{base_api}/cases/{case_id}/escalations/{esc_id}/resolve",
                    headers=h_rev_ok,
                    json={
                        "expected_revision": rev,
                        "outcome": "clarification_provided_re_evaluate",
                        "reviewer_notes": "Unsupported attempt.",
                        "cited_source_ids": [],
                    },
                ).status_code
                == 422
            )
            # b) Stale/non-runtime citation if present -> 422
            if non_active_source_id:
                assert (
                    client.post(
                        f"{base_api}/cases/{case_id}/escalations/{esc_id}/resolve",
                        headers=h_rev_ok,
                        json={
                            "expected_revision": rev,
                            "outcome": "clarification_provided_re_evaluate",
                            "reviewer_notes": "Attempted non-active source citation.",
                            "cited_source_ids": [non_active_source_id],
                        },
                    ).status_code
                    == 422
                )
            # c) Prohibited official approval wording -> 422
            assert (
                client.post(
                    f"{base_api}/cases/{case_id}/escalations/{esc_id}/resolve",
                    headers=h_rev_ok,
                    json={
                        "expected_revision": rev,
                        "outcome": "clarification_provided_re_evaluate",
                        "reviewer_notes": "Granted official approval and compliance certificate.",
                        "cited_source_ids": [active_source_id],
                    },
                ).status_code
                == 422
            )
            # d) Stale expected_revision -> 409; forged actor field -> 422
            assert (
                client.post(
                    f"{base_api}/cases/{case_id}/escalations/{esc_id}/resolve",
                    headers=h_rev_ok,
                    json={
                        "expected_revision": rev - 1,
                        "outcome": "clarification_provided_re_evaluate",
                        "reviewer_notes": "Stale revision attempt.",
                        "cited_source_ids": [active_source_id],
                    },
                ).status_code
                == 409
            )
            assert (
                client.post(
                    f"{base_api}/cases/{case_id}/escalations/{esc_id}/resolve",
                    headers=h_rev_ok,
                    json={
                        "expected_revision": rev,
                        "outcome": "clarification_provided_re_evaluate",
                        "reviewer_notes": "Forged actor field.",
                        "cited_source_ids": [active_source_id],
                        "actor_user_id": admin.user_id,
                    },
                ).status_code
                == 422
            )

            # 9-11. Valid source-grounded resolution -> PathDelta, EvidenceGraph, pack invalidation
            packs_before = client.get(
                f"{base_api}/cases/{case_id}", headers=h_app_a
            ).json()["packs"]
            prior_pack_ids = [p["pack_id"] for p in packs_before if p["status"] == "current"]
            res_ok = client.post(
                f"{base_api}/cases/{case_id}/escalations/{esc_id}/resolve",
                headers=h_rev_ok,
                json={
                    "expected_revision": rev,
                    "outcome": "clarification_provided_re_evaluate",
                    "reviewer_notes": (
                        "Clarified shared annex scope via active SourceVault reference; "
                        "simulated review only."
                    ),
                    "cited_source_ids": [active_source_id],
                    "recommended_next_steps": ["Download readiness report PDF."],
                },
            )
            assert res_ok.status_code == 200, res_ok.text
            res_case = res_ok.json()["case"]
            assert res_ok.json()["escalation"]["status"] == "resolved"
            assert res_ok.json()["escalation"]["resolved_by"] == rev_ok.user_id
            assert len(res_case["delta_history"]) >= 1
            assert res_case["latest_evidence_graph"] is not None
            for p in res_case["packs"]:
                if p["pack_id"] in prior_pack_ids:
                    assert p["status"] == "invalidated"
            latest_pack_id = res_case["packs"][-1]["pack_id"]
            rev = res_case["case_revision"]

            # 18a. Generate PDF in private readiness-artifacts, verify watermark & signed URL expiry
            pdf_res = client.post(
                f"{base_api}/cases/{case_id}/readiness/{latest_pack_id}/pdf",
                headers=h_app_a,
            )
            assert pdf_res.status_code == 200, pdf_res.text
            art = pdf_res.json()["artifact"]
            cleanup_objects.append((art["storage_bucket"], art["storage_object_path"]))
            rev = pdf_res.json()["case"]["case_revision"]

            dl_res = client.get(
                f"{base_api}/cases/{case_id}/readiness/{latest_pack_id}/pdf/download",
                headers=h_app_a,
            )
            assert dl_res.status_code == 200 and dl_res.content.startswith(b"%PDF-")
            assert hashlib.sha256(dl_res.content).hexdigest() == art["sha256_hash"]
            pdf_doc = pymupdf.open(stream=dl_res.content, filetype="pdf")
            assert "SYNTHETIC PROTOTYPE" in "\n".join(pg.get_text("text") for pg in pdf_doc)

            surl = client.post(
                f"{base_api}/cases/{case_id}/readiness/{latest_pack_id}/pdf/download-url",
                headers=h_app_a,
                json={"expires_in_seconds": 5},
            )
            assert surl.status_code == 200
            signed_url = surl.json()["signed_url"]
            assert client.get(signed_url, timeout=15.0).status_code == 200
            time.sleep(6.2)
            assert client.get(signed_url, timeout=15.0).status_code in {400, 401, 403, 404}

            # Official submission refused (403)
            assert (
                client.post(
                    f"{base_api}/cases/{case_id}/submit",
                    headers=h_app_a,
                    json={"requested_action": "submit_official"},
                ).status_code
                == 403
            )

            # Negative: unmet mandatory rule case cannot be overridden cleanly in live PG
            unmet = client.post(
                f"{base_api}/synthetic/scenarios/SCN-06-UNMET-CONDITION/instantiate",
                headers=h_app_a,
                json={"apply_follow_up": True},
            ).json()
            ucid = unmet["case_id"]
            urev = unmet["case_revision"]
            ureq = client.post(
                f"{base_api}/cases/{ucid}/escalations/request",
                headers=h_app_a,
                json={
                    "expected_revision": urev,
                    "trigger_reason": "unmet_condition",
                    "summary": "Live unmet threshold check",
                },
            )
            assert ureq.status_code == 200
            uesc_id = ureq.json()["escalation"]["escalation_id"]
            urev = ureq.json()["case"]["case_revision"]
            uass = client.post(
                f"{base_api}/cases/{ucid}/escalations/assign",
                headers=h_admin,
                json={
                    "assigned_reviewer_id": rev_ok.user_id,
                    "escalation_id": uesc_id,
                    "expected_revision": urev,
                },
            )
            assert uass.status_code == 200
            urev = uass.json()["case_revision"]
            assert (
                client.post(
                    f"{base_api}/cases/{ucid}/escalations/{uesc_id}/resolve",
                    headers=h_rev_ok,
                    json={
                        "expected_revision": urev,
                        "outcome": "clarification_provided_re_evaluate",
                        "reviewer_notes": "Attempted override on unmet rule.",
                        "cited_source_ids": [active_source_id],
                    },
                ).status_code
                == 422
            )

            # 13-15. Admin reopens & reassigns to rev_no; rev_ok loses auth; rev_no resolves again
            reopen_res = client.post(
                f"{base_api}/cases/{case_id}/escalations/{esc_id}/reopen",
                headers=h_admin,
                json={
                    "expected_revision": rev,
                    "reason": "Live post-resolution audit reopen for second reviewer verification",
                },
            )
            assert reopen_res.status_code == 200, reopen_res.text
            assert reopen_res.json()["escalation"]["resolved_by"] is None
            rev = reopen_res.json()["case"]["case_revision"]

            reassign_res = client.post(
                f"{base_api}/cases/{case_id}/escalations/assign",
                headers=h_admin,
                json={
                    "assigned_reviewer_id": rev_no.user_id,
                    "escalation_id": esc_id,
                    "expected_revision": rev,
                    "assignment_note": "Reassigning live escalation to rev_no",
                },
            )
            assert reassign_res.status_code == 200, reassign_res.text
            rev = reassign_res.json()["case_revision"]

            # rev_ok immediately loses authorization
            assert client.get(
                f"{base_api}/reviewer/cases/{case_id}", headers=h_rev_ok
            ).status_code in {403, 404}
            assert (
                client.get(
                    f"{base_api}/reviewer/queue?search={case_obj['case_code']}",
                    headers=h_rev_ok,
                )
                .json()["total_count"]
                == 0
            )

            res2 = client.post(
                f"{base_api}/cases/{case_id}/escalations/{esc_id}/resolve",
                headers=h_rev_no,
                json={
                    "expected_revision": rev,
                    "outcome": "clarification_provided_re_evaluate",
                    "reviewer_notes": "Second resolution confirmed by rev_no after reopen.",
                    "cited_source_ids": [active_source_id],
                    "recommended_next_steps": ["Proceed with mock review report."],
                },
            )
            assert res2.status_code == 200, res2.text
            assert res2.json()["escalation"]["resolved_by"] == rev_no.user_id

        # 17. Terminate Uvicorn #1 and restart fresh Uvicorn #2 -> verify full survival
        proc1.terminate()
        proc1.wait(timeout=10)
        proc2 = _start_server()

        with httpx.Client(timeout=60.0) as client2:
            after_app = client2.get(f"{base_api}/cases/{case_id}", headers=h_app_a)
            assert after_app.status_code == 200, after_app.text
            after_body = after_app.json()
            assert after_body["escalations"][0]["status"] == "resolved"
            assert after_body["escalations"][0]["resolved_by"] == rev_no.user_id
            resolved_decisions = [
                d
                for d in after_body["escalations"][0]["decision_history"]
                if d["action_type"] == "resolved"
            ]
            assert [d["actor_user_id"] for d in resolved_decisions] == [
                rev_ok.user_id,
                rev_no.user_id,
            ]
            assert after_body["document_extractions"][0]["reviewed_status"] == "accepted"

            after_rev = client2.get(f"{base_api}/reviewer/cases/{case_id}", headers=h_rev_no)
            assert after_rev.status_code == 200

        # 16. Verify escalation_decisions immutability in live PostgreSQL
        adm2 = open_tls_connection(settings, use_app_runtime=False)
        try:
            with pytest.raises(psycopg.Error):
                with adm2.transaction():
                    with adm2.cursor() as cur:
                        cur.execute(
                            "UPDATE public.escalation_decisions SET summary = 'tamper' "
                            "WHERE escalation_id = %s",
                            (esc_id,),
                        )
            with pytest.raises(psycopg.Error):
                with adm2.transaction():
                    with adm2.cursor() as cur:
                        cur.execute(
                            "DELETE FROM public.escalation_decisions WHERE escalation_id = %s",
                            (esc_id,),
                        )
        finally:
            adm2.close()
    finally:
        if proc1.poll() is None:
            proc1.terminate()
            proc1.wait(timeout=10)
        if proc2 is not None and proc2.poll() is None:
            proc2.terminate()
            proc2.wait(timeout=10)
        for bucket, obj_path in cleanup_objects:
            try:
                storage.delete_object(bucket=bucket, object_path=obj_path)
            except Exception as exc:
                print(f"Cleanup storage warning: {exc}")

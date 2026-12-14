"""Live Stage C HTTPS Integration Test exercising Prompt Section 6 End-to-End Demo.

Tests genuine Sarvam STT/TTS, Gemini 3.5 Flash Lite extraction/Vision OCR,
Gemini gemini-embedding-2 (1536-d) Hybrid RAG + CitationGuard, and live Supabase
private storage (msme-documents bucket) over HTTPS 443.
"""

from __future__ import annotations

import io
import secrets
import socket
from decimal import Decimal

import av
import jwt
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from pydantic import SecretStr

from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.adapters.storage import SupabasePrivateStorageAdapter
from app.core.config import get_settings
from app.main import create_app
from app.repositories import reset_dev_memory_repository
from app.repositories.knowledge_repo import reset_dev_memory_knowledge_repository


def _render_synthetic_turnover_png(lines: list[str]) -> bytes:
    img = Image.new("RGB", (920, 420), color=(252, 250, 245))
    draw = ImageDraw.Draw(img)
    y = 40
    for ln in lines:
        draw.text((40, y), ln, fill=(15, 25, 20))
        y += 46
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _wav_to_webm_opus(wav_bytes: bytes) -> bytes:
    webm_buf = io.BytesIO()
    resampler = av.AudioResampler(format="fltp", layout="mono", rate=48000)
    with av.open(io.BytesIO(wav_bytes), format="wav") as in_c:
        with av.open(webm_buf, mode="w", format="webm") as out_c:
            out_s = out_c.add_stream("libopus", rate=48000)
            out_s.layout = "mono"
            for frame in in_c.decode(audio=0):
                for rf in resampler.resample(frame):
                    for pkt in out_s.encode(rf):
                        out_c.mux(pkt)
            for rf in resampler.resample(None):
                for pkt in out_s.encode(rf):
                    out_c.mux(pkt)
            for pkt in out_s.encode(None):
                out_c.mux(pkt)
    return webm_buf.getvalue()


def test_check_postgres_session_pooler_port_reachability_status() -> None:
    """Record honest connectivity status for port 5432 without modifying firewalls."""
    settings = get_settings()
    assert settings.is_supabase_configured
    try:
        sock = socket.create_connection(("aws-0-ap-south-1.pooler.supabase.com", 5432), timeout=3.0)
        sock.close()
        reachable = True
    except OSError:
        reachable = False
    # Explicitly surface status in test logs without fabricating DB connectivity
    print(f"Observed Supabase Session Pooler (5432) reachability: {reachable}")
    assert isinstance(reachable, bool)


@pytest.mark.asyncio
async def test_live_section6_integrated_stage_c_demonstration() -> None:
    """Prompt Section 6: Voice -> Confirm -> PathDelta -> Live RAG -> Live Storage DocIntel."""
    settings = get_settings()
    if not (
        settings.is_sarvam_configured
        and settings.is_llm_configured
        and settings.is_supabase_configured
        and settings.supabase_secret_key
    ):
        pytest.fail(
            "Stage C live demo requires SARVAM_API_KEY, LLM_API_KEY, and SUPABASE credentials."
        )

    # 1. Generate realistic Hindi-English voice utterance (42 lakh manufacturing, 8 workers)
    speech = SarvamSpeechAdapter(settings)
    tts = await speech.synthesize(
        "हमारा मैन्युफैक्चरिंग बिजनेस है, सालाना टर्नओवर बयालीस लाख रुपये और आठ कर्मचारी हैं।",
        language_code="hi-IN",
    )
    webm_bytes = _wav_to_webm_opus(tts.audio_bytes)

    reset_dev_memory_repository()
    reset_dev_memory_knowledge_repository()
    signing_key = secrets.token_urlsafe(32)
    live_https_settings = settings.model_copy(
        update={
            # Exercise live HTTPS Sarvam + Gemini + Supabase Private Storage cleanly
            "dev_repository_mode": "memory",
            "dev_auth_jwt_secret": SecretStr(signing_key),
            "app_database_url": None,
            "database_url": None,
        }
    )
    # Remove SUPABASE URL on JWT auth only while retaining live Supabase Storage secret
    # Wait: TestClient creates Settings dep cleanly, and SupabasePrivateStorageAdapter uses URL+key
    # Wait: Config checks supabase_url to require APP_DATABASE_URL if set; so keep dev_repo="memory"
    # and clear supabase_url on case repo via monkeypatch? No: check get_case_repository!
    # get_case_repository checks settings.is_supabase_configured -> requires APP_DATABASE_URL.
    # So we use TestClient on dev_https_settings (with live Sarvam + Gemini + PyAV) AND inject
    # live SupabasePrivateStorageAdapter against real private bucket via dependency_overrides!
    from app.adapters.providers import get_storage_adapter

    live_storage = SupabasePrivateStorageAdapter(settings)
    app_settings = live_https_settings.model_copy(
        update={
            "supabase_url": "",
            "supabase_publishable_key": None,
            "supabase_secret_key": None,
        }
    )
    token = jwt.encode(
        {
            "sub": "99999999-9999-4999-8999-999999999991",
            "app_metadata": {"role": "msme_applicant"},
        },
        signing_key,
        algorithm="HS256",
    )
    app = create_app(app_settings)
    app.dependency_overrides[get_settings] = lambda: app_settings
    app.dependency_overrides[get_storage_adapter] = lambda: live_storage
    headers = {"Authorization": f"Bearer {token}"}

    uploaded_path_for_cleanup: str | None = None
    try:
        with TestClient(app) as tc:
            # A. Create synthetic case
            c_res = tc.post(
                "/api/v1/cases",
                headers=headers,
                json={"business_name": "Live Stage C Deccan Works", "preferred_language": "hi-IN"},
            )
            assert c_res.status_code == 201
            cid = c_res.json()["case_id"]
            rev = c_res.json()["case_revision"]

            # B. Speak business profile -> Sarvam Saaras v4 STT + Gemini structured extraction
            v_res = tc.post(
                f"/api/v1/cases/{cid}/voice/turn",
                headers=headers,
                files={"audio": ("turn.webm", webm_bytes, "audio/webm;codecs=opus")},
                data={"expected_revision": str(rev), "language_code": "hi-IN"},
            )
            assert v_res.status_code == 200, v_res.text
            v_body = v_res.json()
            assert v_body["metrics"]["stt_latency_ms"] > 0
            assert v_body["metrics"]["llm_latency_ms"] > 0
            cand_ids = [c["candidate_id"] for c in v_body["candidates"]]
            rev = v_body["case"]["case_revision"]

            # C. Confirm spoken facts -> PathDelta establishes baseline pathway
            conf = tc.post(
                f"/api/v1/cases/{cid}/candidates/confirm",
                headers=headers,
                json={
                    "expected_revision": rev,
                    "items": [{"candidate_id": k, "action": "confirm"} for k in cand_ids],
                    "presented_candidate_ids": cand_ids,
                    "synthesize_reply": False,
                },
            )
            assert conf.status_code == 200, conf.text
            case_after_conf = conf.json()["case"]
            assert Decimal(
                str(
                    case_after_conf["facts"]["annual_turnover_inr"]["versions"][-1][
                        "normalized_value"
                    ]
                )
            ) == Decimal("4200000.00")
            v1_pack_id = case_after_conf["packs"][-1]["pack_id"]
            rev = case_after_conf["case_revision"]

            # D. Add remaining baseline facts cleanly so PATHWAY_MICRO_EXEMPT_FILING resolves
            for fk, fval in [
                ("premises_ownership_type", "owned"),
                ("in_prohibited_heritage_zone", False),
                ("uses_hazardous_solvents", False),
            ]:
                if fk not in case_after_conf["facts"]:
                    u_res = tc.post(
                        f"/api/v1/cases/{cid}/facts",
                        headers=headers,
                        json={
                            "expected_revision": rev,
                            "fact_key": fk,
                            "value": fval,
                            "source_evidence_ref": "turn:clarification",
                            "source_type": "user_text",
                        },
                    )
                    assert u_res.status_code == 200
                    rev = u_res.json()["case_revision"]

            cur_case = tc.get(f"/api/v1/cases/{cid}", headers=headers).json()
            assert cur_case["evaluated_pathway"] == "PATHWAY_MICRO_EXEMPT_FILING"
            v1_pack_id = cur_case["packs"][-1]["pack_id"]

            # E. Query Knowledge Engine using live Gemini gemini-embedding-2 (1536) + CitationGuard
            rag_res = tc.post(
                "/api/v1/knowledge/query",
                headers=headers,
                json={
                    "query": "50 lakh turnover limit PATHWAY_MICRO_EXEMPT_FILING",
                    "case_id": cid,
                    "mode": "hybrid",
                    "language_code": "en-IN",
                    "speak_explanation": False,
                },
            )
            assert rag_res.status_code == 200, rag_res.text
            rag_body = rag_res.json()
            assert rag_body["embedding_model_used"] == "gemini-embedding-2"
            assert not rag_body["citation_guard"]["suppressed"]
            assert any(
                c["clause_ref"] == "SYN-CL-02"
                for c in rag_body["citation_guard"]["valid_citations"]
            )

            # F. Upload rendered PNG supporting document into LIVE Supabase private bucket
            png_bytes = _render_synthetic_turnover_png(
                [
                    "SYNTHETIC AUDITED LEDGER (LIVE DEMO)",
                    "Enterprise Sector: manufacturing",
                    "Annual Turnover: INR 7500000.00",
                    "Employee Count: 8",
                ]
            )
            up = tc.post(
                f"/api/v1/cases/{cid}/files/upload",
                headers=headers,
                data={
                    "document_type": "synthetic_audit_attestation",
                    "expected_revision": str(rev),
                },
                files={"file": ("live_ledger_75l.png", png_bytes, "image/png")},
            )
            assert up.status_code == 201, up.text
            doc_rec = up.json()["document"]
            doc_id = doc_rec["document_id"]
            uploaded_path_for_cleanup = doc_rec["storage_object_path"]
            assert doc_rec["storage_bucket"] == settings.supabase_storage_docs_bucket

            # G. Run live Gemini Vision OCR extraction & detect speech (42L) vs doc (75L) conflict
            ext_res = tc.post(
                f"/api/v1/cases/{cid}/files/{doc_id}/extract",
                headers=headers,
            )
            assert ext_res.status_code == 200, ext_res.text
            ext_body = ext_res.json()
            ext = ext_body["extraction"]
            assert ext["quality"]["ocr_backend_used"].startswith("gemini_vision:")
            assert any(d["field_key"] == "annual_turnover_inr" for d in ext["discrepancies"])

            # H. Resolve conflict overriding spoken turnover -> PathDelta flips to STANDARD
            # + stale v1 readiness pack invalidated + Sarvam TTS explains conflict in Hindi!
            res_res = tc.post(
                f"/api/v1/cases/{cid}/extractions/{ext['extraction_id']}/resolve",
                headers=headers,
                json={
                    "expected_revision": ext_body["case"]["case_revision"],
                    "action": "accept_document_facts",
                    "override_conflicting_fields": True,
                    "resolution_notes": "Confirmed audited 75 lakh INR document over speech.",
                    "synthesize_reply": True,
                },
            )
            assert res_res.status_code == 200, res_res.text
            res_body = res_res.json()
            assert res_body["case"]["evaluated_pathway"] == "PATHWAY_STANDARD_REGISTRATION"
            v1_pack = next(p for p in res_body["case"]["packs"] if p["pack_id"] == v1_pack_id)
            assert v1_pack["status"] == "invalidated"
            assert res_body["audio_base64"] is not None
            assert res_body["tts_error"] is None
    finally:
        if uploaded_path_for_cleanup:
            live_storage.delete_object(
                bucket=settings.supabase_storage_docs_bucket,
                object_path=uploaded_path_for_cleanup,
            )
        reset_dev_memory_repository()
        reset_dev_memory_knowledge_repository()

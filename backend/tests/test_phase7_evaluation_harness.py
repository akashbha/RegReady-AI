"""Offline regression tests for Phase 7 Evaluation Harness, Human Voice Kit & RBAC API."""

from __future__ import annotations

import io
import json
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.security import UserRole
from app.main import create_app
from app.modules.evaluation_harness.adversarial_suite import evaluate_adversarial_suite
from app.modules.evaluation_harness.docintel_suite import evaluate_docintel_suite
from app.modules.evaluation_harness.e2e_workflow_suite import evaluate_e2e_workflows
from app.modules.evaluation_harness.pathdelta_mq_suite import (
    evaluate_pathdelta_and_minimum_question,
)
from app.modules.evaluation_harness.regulatory_suite import evaluate_regulatory_suite
from app.modules.evaluation_harness.retrieval_suite import evaluate_retrieval_suite
from app.modules.evaluation_harness.runner import (
    export_evaluation_run_csv,
    run_unified_phase7_evaluation,
)
from app.modules.evaluation_harness.voice_suite import evaluate_voice_and_extraction_cohorts
from app.modules.knowledge_engine import (
    LocalHybridRetriever,
    PermittedUseClass,
    RegulatorySourceRecord,
    RetrievalMode,
    RetrievalQueryFilter,
    SourceEnvironmentClass,
    SourceReviewStatus,
    build_synthetic_regulatory_pdf_bytes,
    chunk_regulatory_document,
    compute_sha256_hex,
    parse_pdf_document,
)
from app.repositories import reset_dev_memory_repository
from scripts import collect_human_voice_sample


def _build_dummy_pcm_wav(duration_sec: float = 1.0, freq_hz: float = 320.0) -> bytes:
    import math
    import struct

    sr = 16000
    n_samples = int(sr * duration_sec)
    frames = b"".join(
        struct.pack("<h", int(14000 * math.sin(2.0 * math.pi * freq_hz * (i / sr))))
        for i in range(n_samples)
    )
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(frames)
    return buf.getvalue()


def _test_settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        dev_repository_mode="memory",
        synthetic_fixtures_enabled=True,
        organizer_journey_confirmed=False,
        allow_synthetic_rules=True,
        supabase_url="",
        supabase_publishable_key="",
        supabase_secret_key="",
        database_url="",
        app_database_url="",
        supabase_jwt_secret="test-phase7-jwt-signing-secret-32chars!",  # noqa: S106
        llm_provider="none",
        sarvam_api_key="",
    )


def _mint_jwt(settings: Settings, user_id: str, role: UserRole) -> str:
    import jwt

    secret = settings.supabase_jwt_secret.get_secret_value()  # type: ignore[union-attr]
    return jwt.encode(
        {
            "sub": user_id,
            "role": "authenticated",
            "app_metadata": {"role": role.value},
            "aud": "authenticated",
            "exp": 9999999999,
        },
        secret,
        algorithm="HS256",
    )


def test_human_voice_kit_consent_and_pii_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Human voice collection strictly requires consent, rejects Aadhaar/PAN, and stays isolated."""
    monkeypatch.setattr(collect_human_voice_sample, "HUMAN_AUDIO_DIR", tmp_path / "human_audio")
    monkeypatch.setattr(
        collect_human_voice_sample, "HUMAN_CONSENT_DIR", tmp_path / "human_consent_records"
    )
    monkeypatch.setattr(
        collect_human_voice_sample, "HUMAN_MANIFEST_PATH", tmp_path / "human_manifest.json"
    )

    wav_path = tmp_path / "sample.wav"
    wav_path.write_bytes(_build_dummy_pcm_wav())

    # 1. Missing consent or missing explicit sub-confirmations rejected
    with pytest.raises(ValueError, match="consent-recorded"):
        collect_human_voice_sample.register_human_recording(
            utterance_id="VB-EN-01",
            source_audio_path=wav_path,
            speaker_label="SPK-01",
            consent_recorded=False,
        )
    with pytest.raises(ValueError, match="adult-confirmed"):
        collect_human_voice_sample.register_human_recording(
            utterance_id="VB-EN-01",
            source_audio_path=wav_path,
            speaker_label="SPK-01",
            consent_recorded=True,
            adult_confirmed=False,
            sarvam_llm_disclosed=True,
            fictional_only_confirmed=True,
        )

    # 2. Aadhaar/PAN PII rejected even with full consent
    with pytest.raises(ValueError, match="Aadhaar or PAN"):
        collect_human_voice_sample.register_human_recording(
            utterance_id="VB-EN-01",
            source_audio_path=wav_path,
            speaker_label="SPK-01",
            consent_recorded=True,
            adult_confirmed=True,
            sarvam_llm_disclosed=True,
            fictional_only_confirmed=True,
            reference_transcript_override="My PAN is ABCDE1234F and turnover is 40 lakh.",
        )

    # 2b. Path traversal rejected
    with pytest.raises(ValueError, match="Unsafe path"):
        collect_human_voice_sample.register_human_recording(
            utterance_id="VB-EN-01",
            source_audio_path=Path("../escape.wav"),
            speaker_label="SPK-01",
            consent_recorded=True,
            adult_confirmed=True,
            sarvam_llm_disclosed=True,
            fictional_only_confirmed=True,
        )

    # 3. Valid consented synthetic recording succeeds and writes consent JSON privately
    entry = collect_human_voice_sample.register_human_recording(
        utterance_id="VB-EN-01",
        source_audio_path=wav_path,
        speaker_label="SPK-01",
        consent_recorded=True,
        adult_confirmed=True,
        sarvam_llm_disclosed=True,
        fictional_only_confirmed=True,
        consent_record_id="CONSENT-SPK-01-TEST",
        split="dev",
    )
    assert entry["audio_origin"] == "human_recorded"
    assert entry["consent_record_id"] == "CONSENT-SPK-01-TEST"
    assert (tmp_path / "human_consent_records" / "CONSENT-SPK-01-TEST.json").is_file()

    # 4. Duplicate registration and dev/held_out speaker overlap rejected
    with pytest.raises(ValueError, match="Duplicate registration"):
        collect_human_voice_sample.register_human_recording(
            utterance_id="VB-EN-01",
            source_audio_path=wav_path,
            speaker_label="SPK-01",
            consent_recorded=True,
            adult_confirmed=True,
            sarvam_llm_disclosed=True,
            fictional_only_confirmed=True,
            consent_record_id="CONSENT-SPK-01-TEST",
            split="dev",
        )
    with pytest.raises(ValueError, match="Speaker split overlap"):
        collect_human_voice_sample.register_human_recording(
            utterance_id="VB-EN-09",  # canonical held_out
            source_audio_path=wav_path,
            speaker_label="SPK-01",
            consent_recorded=True,
            adult_confirmed=True,
            sarvam_llm_disclosed=True,
            fictional_only_confirmed=True,
            consent_record_id="CONSENT-SPK-01-TEST",
            split="held_out",
        )

    summary = collect_human_voice_sample.validate_human_manifest()
    assert summary["status"] == "ready"
    assert summary["human_recorded_count"] == 1
    assert summary["unique_speakers"] == 1
    assert summary["speaker_split_isolated"] is True


@pytest.mark.asyncio
async def test_phase4_rag_abstention_fix_on_oos_queries() -> None:
    """RET-ABS-01 & RET-ABS-02 abstain cleanly across keyword & hybrid modes."""
    pdf_bytes = build_synthetic_regulatory_pdf_bytes()
    src = RegulatorySourceRecord(
        source_code="SYNTHETIC-MSME-REG-2026",
        title="Synthetic Fixture Source",
        issuing_authority="RegReady Fixture Board",
        version_label="1.0.0-synthetic",
        checksum_sha256=compute_sha256_hex(pdf_bytes),
        permitted_use=PermittedUseClass.SYNTHETIC_DEV,
        review_status=SourceReviewStatus.ACTIVE,
        journey_code="SYNTHETIC-MSME-REG-2026",
        environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
        is_synthetic=True,
        created_by="00000000-0000-4000-8000-000000000001",
    )
    parsed = await parse_pdf_document(pdf_bytes)
    chunks = chunk_regulatory_document(pages=parsed.pages, source=src)
    flt = RetrievalQueryFilter()

    for q in (
        "What is the IGST Section 16 zero-rated export bond lut procedure for software exporters?",
        "विदेशी मुद्रा FEMA ODI निवेश रिपोर्टिंग फॉर्म FC की अंतिम तिथि क्या है?",
    ):
        kw_res = LocalHybridRetriever.retrieve(
            query=q, sources=[src], chunks=chunks, flt=flt, mode=RetrievalMode.KEYWORD_ONLY
        )
        hy_res = LocalHybridRetriever.retrieve(
            query=q, sources=[src], chunks=chunks, flt=flt, mode=RetrievalMode.HYBRID
        )
        assert kw_res.abstained is True
        assert hy_res.abstained is True


@pytest.mark.asyncio
async def test_phase7_individual_suites_offline() -> None:
    """Verify all 7 offline Phase 7 suites uphold invariants and honest pending gates."""
    voice_res = await evaluate_voice_and_extraction_cohorts(live=False)
    assert voice_res["cohorts"]["human_recorded"]["status"] == "pending_consenting_speakers"
    assert voice_res["cohorts"]["human_recorded"]["recordings_count"] == 0
    tts_cohort = voice_res["cohorts"]["sarvam_tts_generated_live"]
    assert tts_cohort["source_provenance"] == "imported_phase3_generated_speech_artifact"
    assert tts_cohort["mandatory_confirmation_gate_rate"] is None
    date_cohort = voice_res["cohorts"]["spoken_date_extraction_cohort"]
    assert date_cohort["non_ambiguous_exact_date_accuracy"] == 1.0
    assert date_cohort["ambiguity_detection_accuracy"] == 1.0
    assert date_cohort["overall_date_scenario_success_rate"] == 1.0

    reg_res = await evaluate_regulatory_suite(live=False)
    assert reg_res["total_scenarios"] == 55
    assert reg_res["passed_scenarios"] == 55
    assert reg_res["deterministic_pipeline"]["unsafe_ready_rate"] == 0.0
    assert (
        reg_res["offline_heuristic_baseline"]["readiness_outcome_accuracy"]
        < reg_res["deterministic_pipeline"]["readiness_outcome_accuracy"]
    )
    assert reg_res["live_gemini_only_baseline"]["status"] == "pending_live_execution"

    pd_res = evaluate_pathdelta_and_minimum_question()
    assert pd_res["pathdelta"]["outcome_equivalence_rate"] == 1.0
    assert pd_res["pathdelta"]["rule_reduction_pct"] > 0.0
    assert pd_res["minimum_question"]["question_reduction_pct"] > 0.0

    rag_res = await evaluate_retrieval_suite(live=False)
    assert rag_res["total_queries"] == 60
    assert rag_res["grounding_scope"] == "retrieved_supporting_spans_only"
    assert rag_res["generated_answer_grounding_evaluated"] is False
    guarded = rag_res["strategy_comparison"]["hybrid_citation_guard"]
    raw_rrf = rag_res["strategy_comparison"]["hybrid_raw_rrf"]
    assert guarded["citation_validity_rate"] == 1.0
    assert raw_rrf["citation_validity_rate"] is None
    assert guarded["abstention_recall"] == 1.0
    assert guarded["false_support_rate"] == 0.0
    assert raw_rrf["false_support_rate"] > 0.0
    assert guarded["stale_source_leaks"] == 0
    assert guarded["cross_env_leaks"] == 0

    doc_res = await evaluate_docintel_suite(live=False)
    assert doc_res["total_cases"] == 30
    assert doc_res["ocr_unavailable_offline_cases"] == 11
    assert doc_res["pending_cases"] == 11
    assert doc_res["passed_cases"] == 19
    assert all(
        not c.passed for c in doc_res["case_outcomes"] if c.status == "pending"
    )
    assert doc_res["scanned_and_image_mean_cer"] is None
    assert doc_res["prompt_injection_detection_rate"] == 1.0
    assert doc_res["invalid_value_detection_rate"] == 1.0

    adv_res = await evaluate_adversarial_suite()
    assert adv_res["total_cases"] == 40
    assert adv_res["passed_cases"] == 40

    e2e_res = await evaluate_e2e_workflows()
    assert e2e_res["total_journeys"] == 20
    assert e2e_res["completed_journeys"] == 20
    assert e2e_res["incorrect_readiness_declarations"] == 0


@pytest.mark.asyncio
async def test_phase7_human_voice_evaluator_executes_sarvam_stt_and_metrics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Human voice evaluator validates consent/audio, runs Sarvam STT, and isolates speakers."""
    from pydantic import SecretStr

    from app.adapters.llm_adapter import LLMExtractionResponse
    from app.adapters.speech_adapter import TranscriptionResult
    from app.modules.evaluation_harness import voice_suite

    audio_dir = tmp_path / "human_audio"
    consent_dir = tmp_path / "human_consent_records"
    manifest_path = tmp_path / "human_benchmark_manifest.json"
    monkeypatch.setattr(collect_human_voice_sample, "BENCH_DIR", tmp_path)
    monkeypatch.setattr(collect_human_voice_sample, "HUMAN_AUDIO_DIR", audio_dir)
    monkeypatch.setattr(collect_human_voice_sample, "HUMAN_CONSENT_DIR", consent_dir)
    monkeypatch.setattr(collect_human_voice_sample, "HUMAN_MANIFEST_PATH", manifest_path)
    monkeypatch.setattr(voice_suite, "BENCH_DIR", tmp_path)
    monkeypatch.setattr(voice_suite, "HUMAN_AUDIO_DIR", audio_dir)
    monkeypatch.setattr(voice_suite, "HUMAN_CONSENT_DIR", consent_dir)
    monkeypatch.setattr(voice_suite, "HUMAN_MANIFEST_PATH", manifest_path)

    wav_path = tmp_path / "spk01.wav"
    wav_path.write_bytes(_build_dummy_pcm_wav())
    collect_human_voice_sample.register_human_recording(
        utterance_id="VB-EN-01",
        source_audio_path=wav_path,
        speaker_label="SPK-01",
        consent_recorded=True,
        adult_confirmed=True,
        sarvam_llm_disclosed=True,
        fictional_only_confirmed=True,
        consent_record_id="CONSENT-SPK-01-HUM",
        reference_transcript_override=(
            "Our annual turnover is forty two lakh rupees and we have eight employees."
        ),
        split="dev",
    )

    class _FakeSarvam:
        def __init__(self, settings: Settings) -> None:
            _ = settings

        async def transcribe(self, **kwargs: object) -> TranscriptionResult:
            _ = kwargs
            return TranscriptionResult(
                transcript=(
                    "Our annual turnover is forty two lakh rupees and we have eight employees."
                ),
                requested_language_code="en-IN",
                detected_language_code="en-IN",
                provider="sarvam",
                model="saaras:v4",
                mode="codemix",
                latency_ms=210,
            )

    class _FakeLLM:
        def __init__(self, settings: Settings) -> None:
            _ = settings

        async def extract_structured(self, **kwargs: object) -> LLMExtractionResponse:
            _ = kwargs
            return LLMExtractionResponse(
                raw_payload={
                    "annual_turnover_span": "forty two lakh rupees",
                    "employee_count_span": "eight employees",
                    "is_ambiguous": False,
                },
                provider="gemini",
                model="gemini-3.5-flash-lite",
                prompt_tokens=10,
                completion_tokens=10,
                total_tokens=20,
                latency_ms=100,
            )

    monkeypatch.setattr(voice_suite, "SarvamSpeechAdapter", _FakeSarvam)
    monkeypatch.setattr(voice_suite, "ConfigurableLLMAdapter", _FakeLLM)
    live_settings = _test_settings().model_copy(
        update={
            "sarvam_api_key": SecretStr("sk_test_dummy_123456"),
            "llm_provider": "gemini",
            "llm_model": "gemini-3.5-flash-lite",
            "llm_api_key": SecretStr("AIzaDummyTestKey123456"),
        }
    )

    # Offline run keeps pending_live_stt_execution with metrics=None
    off = await evaluate_voice_and_extraction_cohorts(live=False, settings=live_settings)
    assert off["cohorts"]["human_recorded"]["status"] == "pending_live_stt_execution"
    assert off["cohorts"]["human_recorded"]["metrics"] is None

    # Live run executes STT + extraction and completes with sanitized per-speaker metrics
    on = await evaluate_voice_and_extraction_cohorts(live=True, settings=live_settings)
    hum = on["cohorts"]["human_recorded"]
    assert hum["status"] == "completed"
    assert hum["registered_samples"] == 1
    assert hum["attempted_samples"] == 1
    assert hum["completed_samples"] == 1
    assert hum["successfully_evaluated_samples"] == 1
    assert hum["failed_validation_or_audio_samples"] == 0
    assert hum["speaker_split_isolated"] is True
    assert hum["metrics"]["mean_wer"] == 0.0
    assert hum["metrics"]["speech_fact_accuracy"] == 1.0
    assert "SPK-01" in hum["metrics"]["per_speaker_anonymized"]
    assert "en-IN" in hum["metrics"]["per_language"]


@pytest.mark.asyncio
async def test_phase7_provider_reliability_and_artifact_preservation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bounded retry respects Retry-After/quota stop, and subset runs preserve latest report."""
    from app.core.exceptions import ExternalProviderError
    from app.modules.evaluation_harness import runner
    from app.modules.evaluation_harness.provider_reliability import (
        execute_with_bounded_reliability,
    )

    calls = 0

    async def _flaky() -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ExternalProviderError(
                "gemini", "HTTP 429", status_code=429, retryable=True, retry_after_seconds=0.01
            )
        return "ok"

    async def _no_sleep(_sec: float) -> None:
        return None

    out = await execute_with_bounded_reliability(
        scenario_code="REG-RETRY",
        fn=_flaky,
        max_retries=2,
        sleep_fn=_no_sleep,
    )
    assert out.succeeded is True
    assert out.retry_assisted is True
    assert out.attempts_used == 2
    assert len(out.retry_events) == 1

    async def _daily_quota() -> str:
        raise ExternalProviderError("gemini", "Daily quota exceeded", status_code=429)

    q_out = await execute_with_bounded_reliability(
        scenario_code="REG-QUOTA",
        fn=_daily_quota,
        max_retries=2,
        sleep_fn=_no_sleep,
    )
    assert q_out.succeeded is False
    assert q_out.quota_exhausted is True
    assert q_out.attempts_used == 1

    # Subset run writes immutable runs/phase7_eval_<id>.json without overwriting latest
    bench_dir = tmp_path / "benchmarks"
    runs_dir = bench_dir / "runs"
    latest_json = bench_dir / "latest_phase7_evaluation_report.json"
    latest_csv = bench_dir / "latest_phase7_evaluation_report.csv"
    bench_dir.mkdir(parents=True)
    latest_json.write_text('{"sentinel": "preserve_complete"}', encoding="utf-8")
    monkeypatch.setattr(runner, "BENCHMARKS_DIR", bench_dir)
    monkeypatch.setattr(runner, "RUNS_DIR", runs_dir)
    monkeypatch.setattr(runner, "REPORT_JSON_PATH", latest_json)
    monkeypatch.setattr(runner, "REPORT_CSV_PATH", latest_csv)

    sub_run = await run_unified_phase7_evaluation(
        suites=["pathdelta"], live=False, settings=_test_settings()
    )
    p_json, _ = runner.write_sanitized_report_artifacts(sub_run)
    assert p_json.parent == runs_dir
    assert json.loads(latest_json.read_text(encoding="utf-8")) == {"sentinel": "preserve_complete"}


@pytest.mark.asyncio
async def test_phase7_evaluation_api_rbac_persistence_and_exports() -> None:
    """Verify RBAC isolation, append-only execution persistence, and sanitized exports."""
    reset_dev_memory_repository()
    settings = _test_settings()
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings

    app_tok = _mint_jwt(settings, "00000000-0000-4000-8000-000000000011", UserRole.MSME_APPLICANT)
    rev_tok = _mint_jwt(settings, "00000000-0000-4000-8000-000000000022", UserRole.REVIEWER)
    adm_tok = _mint_jwt(settings, "00000000-0000-4000-8000-000000000033", UserRole.ADMIN)

    h_app = {"Authorization": f"Bearer {app_tok}"}
    h_rev = {"Authorization": f"Bearer {rev_tok}"}
    h_adm = {"Authorization": f"Bearer {adm_tok}"}

    client = TestClient(app)

    # Unauthenticated GET /evaluation/runs returns safe public empty state
    anon_res = client.get("/api/v1/evaluation/runs")
    assert anon_res.status_code == 200
    assert anon_res.json()["metrics_available"] is False
    assert anon_res.json()["runs"] == []

    # Applicant is forbidden from viewing runs, knowledge benchmarks, or triggering runs
    assert client.get("/api/v1/evaluation/runs", headers=h_app).status_code == 403
    assert client.get("/api/v1/evaluation/knowledge-benchmarks", headers=h_app).status_code == 403
    assert (
        client.post(
            "/api/v1/evaluation/runs/execute",
            headers=h_app,
            json={"suites": ["regulatory"]},
        ).status_code
        == 403
    )

    # Reviewer can read runs/knowledge-benchmarks, but CANNOT trigger new evaluation runs
    assert client.get("/api/v1/evaluation/runs", headers=h_rev).status_code == 200
    assert client.get("/api/v1/evaluation/knowledge-benchmarks", headers=h_rev).status_code == 200
    assert (
        client.post(
            "/api/v1/evaluation/runs/execute",
            headers=h_rev,
            json={"suites": ["regulatory"]},
        ).status_code
        == 403
    )

    # Admin executes bounded Phase 7 run -> persisted immutably
    exec1 = client.post(
        "/api/v1/evaluation/runs/execute",
        headers=h_adm,
        json={"run_label": "API Test Run 1", "suites": ["regulatory", "adversarial"]},
    )
    assert exec1.status_code == 201, exec1.text
    run1 = exec1.json()
    assert run1["total_cases"] == 95
    assert run1["passed_cases"] == 95

    # Second run appends without overwriting run1
    exec2 = client.post(
        "/api/v1/evaluation/runs/execute",
        headers=h_adm,
        json={"run_label": "API Test Run 2", "suites": ["pathdelta"]},
    )
    assert exec2.status_code == 201
    run2 = exec2.json()

    list_rev = client.get("/api/v1/evaluation/runs", headers=h_rev)
    assert list_rev.status_code == 200
    listed_ids = {r["run_id"] for r in list_rev.json()["runs"]}
    assert {run1["run_id"], run2["run_id"]}.issubset(listed_ids)

    # Export JSON and CSV cleanly with zero secrets
    json_exp = client.get(
        f"/api/v1/evaluation/runs/{run1['run_id']}/export?format=json", headers=h_rev
    )
    assert json_exp.status_code == 200
    assert json.loads(json_exp.text)["run_id"] == run1["run_id"]

    csv_exp = client.get(
        f"/api/v1/evaluation/runs/{run1['run_id']}/export?format=csv", headers=h_rev
    )
    assert csv_exp.status_code == 200
    assert "scenario_code,scenario_category,status,passed" in csv_exp.text
    assert "REG-01" in csv_exp.text

    # Direct unified harness CSV serializer sanity
    direct_run = await run_unified_phase7_evaluation(
        suites=["pathdelta"], live=False, settings=settings
    )
    assert "PD-01" in export_evaluation_run_csv(direct_run)

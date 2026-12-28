"""Stage A (Phase 7.1.1) regression tests for canonical 66 prompts, allocation & statuses."""

from __future__ import annotations

import io
import math
import struct
import wave
from pathlib import Path

import pytest
from pydantic import SecretStr

from app.adapters.speech_adapter import TranscriptionResult
from app.core.config import Settings
from app.modules.evaluation_harness import voice_suite
from app.modules.evaluation_harness.human_prompts import (
    load_canonical_human_prompts,
    load_canonical_prompt_dicts,
)
from app.modules.evaluation_harness.voice_suite import evaluate_human_recorded_cohort
from app.modules.synthetic_journey import build_synthetic_fact_schemas
from scripts import collect_human_voice_sample
from scripts.generate_human_allocation import (
    build_speaker_allocation,
    verify_allocation_invariants,
)


def _dummy_wav(duration_sec: float = 0.8) -> bytes:
    sr = 16000
    n = int(sr * duration_sec)
    frames = b"".join(
        struct.pack("<h", int(12000 * math.sin(2.0 * math.pi * 300.0 * (i / sr))))
        for i in range(n)
    )
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(frames)
    return buf.getvalue()


def _live_settings() -> Settings:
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
        supabase_jwt_secret="test-phase711-secret-32-chars-minimum!",  # noqa: S106
        sarvam_api_key=SecretStr("sk_test_dummy_123456"),
        llm_provider="none",
    )


def test_canonical_66_prompts_and_six_date_prompts() -> None:
    manifest = load_canonical_human_prompts()
    assert manifest.total_prompts == 66
    assert manifest.dev_count == 52
    assert manifest.held_out_count == 14
    for i in range(1, 7):
        assert f"VB-DATE-0{i}" in manifest.by_id


def test_allocation_plan_invariants_exact_66_and_zero_overlap() -> None:
    rows = build_speaker_allocation()
    stats = verify_allocation_invariants(rows)
    assert stats["total_assignments"] == 66
    assert stats["unique_prompts"] == 66
    assert stats["dev_assignments"] == 52
    assert stats["held_out_assignments"] == 14
    assert stats["unique_speakers"] == 12


def test_collector_rejects_split_mismatch_and_unknown_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(collect_human_voice_sample, "BENCH_DIR", tmp_path)
    monkeypatch.setattr(collect_human_voice_sample, "HUMAN_AUDIO_DIR", tmp_path / "human_audio")
    monkeypatch.setattr(
        collect_human_voice_sample, "HUMAN_CONSENT_DIR", tmp_path / "human_consent_records"
    )
    monkeypatch.setattr(
        collect_human_voice_sample, "HUMAN_MANIFEST_PATH", tmp_path / "human_manifest.json"
    )
    wav_path = tmp_path / "s.wav"
    wav_path.write_bytes(_dummy_wav())

    with pytest.raises(ValueError, match="Canonical split mismatch"):
        collect_human_voice_sample.register_human_recording(
            utterance_id="VB-EN-01",  # canonical split = dev
            source_audio_path=wav_path,
            speaker_label="SPK-01",
            split="held_out",
            consent_recorded=True,
            adult_confirmed=True,
            sarvam_llm_disclosed=True,
            fictional_only_confirmed=True,
        )

    with pytest.raises(KeyError, match="Unknown manifest utterance_id"):
        collect_human_voice_sample.register_human_recording(
            utterance_id="VB-DOES-NOT-EXIST",
            source_audio_path=wav_path,
            speaker_label="SPK-01",
            split="dev",
            consent_recorded=True,
            adult_confirmed=True,
            sarvam_llm_disclosed=True,
            fictional_only_confirmed=True,
        )


@pytest.mark.asyncio
async def test_human_evaluator_statuses_and_sanitized_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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

    wav_path = tmp_path / "spk.wav"
    wav_path.write_bytes(_dummy_wav())
    schemas = build_synthetic_fact_schemas()
    specs = load_canonical_prompt_dicts()
    settings = _live_settings()

    # 1. Speaker overlap rejected BEFORE invoking provider
    overlap_entries = [
        {"utterance_id": "VB-EN-01", "speaker_label": "SPK-01", "split": "dev"},
        {"utterance_id": "VB-EN-09", "speaker_label": "SPK-01", "split": "held_out"},
    ]
    res_ov, _ = await evaluate_human_recorded_cohort(
        human_utterances=overlap_entries,
        manifest_specs=specs,
        schemas=schemas,
        live=True,
        settings=settings,
    )
    assert res_ov["status"] == "validation_failed"
    assert res_ov["error_code"] == "speaker_split_overlap"

    # 2. All validation failures -> validation_failed (never completed)
    res_vf, _ = await evaluate_human_recorded_cohort(
        human_utterances=[
            {
                "utterance_id": "VB-EN-01",
                "speaker_label": "SPK-01",
                "split": "dev",
                "audio_origin": "human_recorded",
            }
        ],
        manifest_specs=specs,
        schemas=schemas,
        live=True,
        settings=settings,
    )
    assert res_vf["status"] == "validation_failed"
    assert res_vf["rejected_samples"] == 1

    # Register valid entry for provider_failed and extraction_mismatch checks
    entry = collect_human_voice_sample.register_human_recording(
        utterance_id="VB-EN-01",
        source_audio_path=wav_path,
        speaker_label="SPK-01",
        split="dev",
        consent_recorded=True,
        adult_confirmed=True,
        sarvam_llm_disclosed=True,
        fictional_only_confirmed=True,
        consent_record_id="CONSENT-SPK-01-711",
    )

    class _FailSarvam:
        def __init__(self, _s: Settings) -> None:
            pass

        async def transcribe(self, **_k: object) -> TranscriptionResult:
            raise RuntimeError("Simulated 503 provider outage")

    monkeypatch.setattr(voice_suite, "SarvamSpeechAdapter", _FailSarvam)
    res_pf, _ = await evaluate_human_recorded_cohort(
        human_utterances=[entry],
        manifest_specs=specs,
        schemas=schemas,
        live=True,
        settings=settings,
    )
    assert res_pf["status"] == "provider_failed"
    assert res_pf["provider_error_samples"] == 1
    assert res_pf["completed_evaluations"] == 0

    class _WrongTranscriptSarvam:
        def __init__(self, _s: Settings) -> None:
            pass

        async def transcribe(self, **_k: object) -> TranscriptionResult:
            return TranscriptionResult(
                transcript="completely wrong transcript with 99 lakh",
                requested_language_code="en-IN",
                detected_language_code="en-IN",
                provider="sarvam",
                model="saaras:v4",
                mode="codemix",
                latency_ms=100,
            )

    monkeypatch.setattr(voice_suite, "SarvamSpeechAdapter", _WrongTranscriptSarvam)
    res_mm, out_mm = await evaluate_human_recorded_cohort(
        human_utterances=[entry],
        manifest_specs=specs,
        schemas=schemas,
        live=True,
        settings=settings,
    )
    assert res_mm["status"] == "completed"
    assert res_mm["completed_evaluations"] == 1
    assert res_mm["correct_extractions"] == 0
    assert res_mm["incorrect_extractions"] == 1
    assert out_mm[0].failure_reason == "extraction_mismatch"

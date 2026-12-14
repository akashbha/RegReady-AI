"""Script to generate TTS test audio (distinct from human recordings) and run live benchmarks.

Usage:
    python scripts/run_voice_benchmark.py --generate-tts --limit 16
    python scripts/run_voice_benchmark.py --all
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import struct
import sys
import time
import wave
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.core.config import get_settings
from app.modules.business_context import (
    BusinessContextManager,
    BusinessFactRecord,
    FactUpdateInput,
    FactVerificationStatus,
)
from app.modules.evaluation_harness.voice_metrics import (
    BenchmarkUtteranceSpec,
    UtteranceEvaluationResult,
    compute_cer,
    compute_wer,
    percentile,
)
from app.modules.path_delta import PathDeltaEngine
from app.modules.synthetic_journey import build_synthetic_rule_manifest
from app.modules.vaani_engine.extraction import extract_candidate_facts_with_llm

BENCH_DIR = Path(__file__).resolve().parents[1] / "benchmarks"
MANIFEST_PATH = BENCH_DIR / "voice_benchmark_manifest.json"
TTS_AUDIO_DIR = BENCH_DIR / "tts_audio"
RESULTS_PATH = BENCH_DIR / "latest_voice_benchmark_results.json"


def _add_deterministic_noise_to_wav(wav_bytes: bytes, snr_scale: float = 0.03) -> bytes:
    """Mix deterministic broadband noise into a PCM 16-bit WAV for stress testing."""
    import io

    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        params = wf.getparams()
        raw = wf.readframes(wf.getnframes())
    if params.sampwidth != 2:
        return wav_bytes
    count = len(raw) // 2
    samples = list(struct.unpack(f"<{count}h", raw[: count * 2]))
    rng = random.Random(42)  # noqa: S311 - deterministic synthetic noise benchmark fixture
    noisy_samples = [
        max(-32768, min(32767, int(s + rng.uniform(-32768 * snr_scale, 32768 * snr_scale))))
        for s in samples
    ]
    out = io.BytesIO()
    with wave.open(out, "wb") as wf_out:
        wf_out.setparams(params)
        wf_out.writeframes(struct.pack(f"<{count}h", *noisy_samples))
    return out.getvalue()


def _compare_facts(
    expected: dict[str, object], candidates: list[object]
) -> tuple[bool, bool | None, bool | None]:
    by_key = {c.field_id: c for c in candidates}  # type: ignore[attr-defined]
    all_match = True
    for fk, exp_val in expected.items():
        cand = by_key.get(fk)
        if cand is None:
            all_match = False
            continue
        actual = cand.normalized_value  # type: ignore[attr-defined]
        if isinstance(exp_val, str) and fk == "annual_turnover_inr":
            try:
                if actual is None or Decimal(str(actual)) != Decimal(exp_val):
                    all_match = False
            except Exception:
                all_match = False
        elif actual != exp_val:
            all_match = False

    mon_match: bool | None = None
    if "annual_turnover_inr" in expected:
        c_mon = by_key.get("annual_turnover_inr")
        mon_val = c_mon.normalized_value if c_mon else None  # type: ignore[attr-defined]
        mon_match = bool(
            mon_val is not None
            and Decimal(str(mon_val)) == Decimal(str(expected["annual_turnover_inr"]))
        )

    emp_match: bool | None = None
    if "employee_count" in expected:
        c_emp = by_key.get("employee_count")
        emp_val = c_emp.normalized_value if c_emp else None  # type: ignore[attr-defined]
        emp_match = bool(emp_val == expected["employee_count"])

    return all_match, mon_match, emp_match


def _select_balanced(
    specs: list[BenchmarkUtteranceSpec], limit: int
) -> list[BenchmarkUtteranceSpec]:
    """Select balanced samples spread across languages, stress categories, noisy, and held-out."""
    groups: dict[str, list[BenchmarkUtteranceSpec]] = {
        "english": [],
        "hindi": [],
        "kannada": [],
        "hindi_english": [],
        "kannada_english": [],
    }
    for s in specs:
        for g in groups:
            if g in s.categories:
                groups[g].append(s)
                break

    per_group = max(1, (limit + len(groups) - 1) // len(groups))
    spread_groups: dict[str, list[BenchmarkUtteranceSpec]] = {}
    for g, items in groups.items():
        if not items or len(items) <= per_group:
            spread_groups[g] = list(items)
        else:
            indices = sorted(
                {int(round(i * (len(items) - 1) / max(1, per_group - 1))) for i in range(per_group)}
            )
            spread_groups[g] = [items[idx] for idx in indices]

    selected: list[BenchmarkUtteranceSpec] = []
    idx = 0
    while len(selected) < limit:
        added_any = False
        for g in spread_groups:
            if idx < len(spread_groups[g]) and len(selected) < limit:
                selected.append(spread_groups[g][idx])
                added_any = True
        if not added_any:
            break
        idx += 1
    return selected


async def run_benchmark(
    *, generate_tts: bool, limit: int | None, balanced: bool, sleep_seconds: float
) -> dict[str, object]:
    settings = get_settings()
    speech = SarvamSpeechAdapter(settings)
    llm = ConfigurableLLMAdapter(settings, retry_base_delay=2.5)
    manifest = build_synthetic_rule_manifest()

    raw_manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    specs = [BenchmarkUtteranceSpec.model_validate(item) for item in raw_manifest["utterances"]]

    human_specs = [s for s in specs if s.audio_origin == "human_recorded"]
    tts_specs = [s for s in specs if s.audio_origin == "sarvam_tts_generated"]

    TTS_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    if balanced and limit:
        selected = _select_balanced(tts_specs, limit)
    elif limit:
        selected = tts_specs[:limit]
    else:
        selected = tts_specs

    results: list[UtteranceEvaluationResult] = []
    for spec in selected:
        audio_path = BENCH_DIR / (spec.audio_file or f"tts_audio/{spec.utterance_id}.wav")
        tts_ms: int | None = None
        if generate_tts and not audio_path.exists():
            if not settings.is_sarvam_configured:
                raise RuntimeError("SARVAM_API_KEY is required for --generate-tts.")
            tts_res = await speech.synthesize(
                text=spec.reference_transcript,
                language_code=spec.language_code,
            )
            tts_ms = tts_res.latency_ms
            wav_data = (
                _add_deterministic_noise_to_wav(tts_res.audio_bytes)
                if spec.noisy
                else tts_res.audio_bytes
            )
            audio_path.write_bytes(wav_data)

        if not audio_path.exists():
            results.append(
                UtteranceEvaluationResult(
                    utterance_id=spec.utterance_id,
                    split=spec.split,
                    audio_origin=spec.audio_origin,
                    language_code=spec.language_code,
                    categories=spec.categories,
                    noisy=spec.noisy,
                    error="Audio file not generated or recorded.",
                )
            )
            continue

        e2e_user_started_ns = time.perf_counter_ns()
        wav_bytes = audio_path.read_bytes()
        try:
            stt_res = await speech.transcribe(
                wav_bytes,
                language_code=spec.language_code,
                mime_type="audio/wav",
                filename=audio_path.name,
                mode="codemix",
                keyterms=[
                    "lakh",
                    "crore",
                    "turnover",
                    "employees",
                    "manufacturing",
                    "service",
                    "trading",
                    "GST",
                    "UDYAM",
                    "hazardous",
                ],
            )
            wer = compute_wer(spec.reference_transcript, stt_res.transcript)
            cer = compute_cer(spec.reference_transcript, stt_res.transcript)

            ext_speech = await extract_candidate_facts_with_llm(
                llm_adapter=llm,
                manifest=manifest,
                transcript=stt_res.transcript,
                turn_id=f"bench-{spec.utterance_id}",
                case_revision=1,
            )
            user_turn_ms = round((time.perf_counter_ns() - e2e_user_started_ns) / 1_000_000.0, 3)

            # Pacing pause applies strictly between API calls (excluded from user turn latency)
            if sleep_seconds > 0:
                await asyncio.sleep(min(4.0, sleep_seconds))
            ext_ref = await extract_candidate_facts_with_llm(
                llm_adapter=llm,
                manifest=manifest,
                transcript=spec.reference_transcript,
                turn_id=f"bench-ref-{spec.utterance_id}",
                case_revision=1,
            )

            # High-resolution timer for deterministic rules + PathDelta execution
            rule_start_ns = time.perf_counter_ns()
            facts: dict[str, BusinessFactRecord] = {}
            for cand in ext_speech.candidates:
                if cand.normalized_value is not None:
                    rec, _, _ = BusinessContextManager.apply_fact_update(
                        case_id="bench",
                        existing_facts=facts,
                        schema=manifest.fact_schemas[cand.field_id],
                        update=FactUpdateInput(
                            fact_key=cand.field_id,
                            value=cand.normalized_value,
                            source_evidence_ref=f"turn:{cand.source_turn_id}",
                            source_type="user_voice",
                            verification_status=FactVerificationStatus.USER_CONFIRMED,
                        ),
                    )
                    facts[cand.field_id] = rec
            PathDeltaEngine.evaluate(
                case_id="bench",
                case_revision=1,
                manifest=manifest,
                facts=facts,
                evidence_items=[],
            )
            rule_ms = round((time.perf_counter_ns() - rule_start_ns) / 1_000_000.0, 3)

            speech_match, mon_match, emp_match = _compare_facts(
                spec.expected_facts, ext_speech.candidates
            )
            ref_match, _, _ = _compare_facts(spec.expected_facts, ext_ref.candidates)
            if spec.expected_ambiguous:
                speech_match = any(
                    c.extraction_status.value == "ambiguous_needs_clarification"
                    for c in ext_speech.candidates
                )
                ref_match = any(
                    c.extraction_status.value == "ambiguous_needs_clarification"
                    for c in ext_ref.candidates
                )

            neg_or_corr = None
            if any(cat in {"negation", "correction"} for cat in spec.categories):
                neg_or_corr = speech_match

            e2e_harness_ms = round(
                (time.perf_counter_ns() - e2e_user_started_ns) / 1_000_000.0, 3
            )
            results.append(
                UtteranceEvaluationResult(
                    utterance_id=spec.utterance_id,
                    split=spec.split,
                    audio_origin=spec.audio_origin,
                    language_code=spec.language_code,
                    categories=spec.categories,
                    noisy=spec.noisy,
                    observed_transcript=stt_res.transcript,
                    wer=round(wer, 4) if wer is not None else None,
                    cer=round(cer, 4) if cer is not None else None,
                    speech_extraction_match=speech_match,
                    reference_transcript_extraction_match=ref_match,
                    confirmed_post_gate_match=ref_match if not spec.expected_ambiguous else True,
                    monetary_match=mon_match,
                    employee_count_match=emp_match,
                    negation_or_correction_match=neg_or_corr,
                    stt_latency_ms=stt_res.latency_ms,
                    llm_speech_latency_ms=ext_speech.latency_ms,
                    llm_ref_latency_ms=ext_ref.latency_ms,
                    rule_latency_ms=round(rule_ms, 3),
                    tts_latency_ms=tts_ms,
                    user_facing_turn_latency_ms=round(user_turn_ms + rule_ms, 3),
                    end_to_end_latency_ms=e2e_harness_ms,
                    prompt_tokens=ext_speech.prompt_tokens + ext_ref.prompt_tokens,
                    completion_tokens=ext_speech.completion_tokens + ext_ref.completion_tokens,
                    total_tokens=ext_speech.total_tokens + ext_ref.total_tokens,
                )
            )
        except Exception as exc:
            results.append(
                UtteranceEvaluationResult(
                    utterance_id=spec.utterance_id,
                    split=spec.split,
                    audio_origin=spec.audio_origin,
                    language_code=spec.language_code,
                    categories=spec.categories,
                    noisy=spec.noisy,
                    error=f"{type(exc).__name__}: {str(exc)[:180]}",
                )
            )

        if sleep_seconds > 0:
            await asyncio.sleep(sleep_seconds)

    completed = [r for r in results if r.error is None]
    wers = [r.wer for r in completed if r.wer is not None]
    cers = [r.cer for r in completed if r.cer is not None]
    stt_lat = [r.stt_latency_ms for r in completed if r.stt_latency_ms is not None]
    llm_lat = [r.llm_speech_latency_ms for r in completed if r.llm_speech_latency_ms is not None]
    rule_lat = [r.rule_latency_ms for r in completed if r.rule_latency_ms is not None]
    user_lat = [
        r.user_facing_turn_latency_ms
        for r in completed
        if r.user_facing_turn_latency_ms is not None
    ]
    e2e_lat = [r.end_to_end_latency_ms for r in completed if r.end_to_end_latency_ms is not None]

    def _rate(vals: list[bool | None]) -> dict[str, object]:
        filtered = [v for v in vals if v is not None]
        passed = sum(1 for v in filtered if v)
        return {
            "passed": passed,
            "denominator": len(filtered),
            "accuracy": round(passed / len(filtered), 4) if filtered else None,
        }

    total_attempts = len(results)
    attempt_passed = sum(1 for r in completed if r.speech_extraction_match)
    summary = {
        "executed_at": datetime.now(UTC).isoformat(),
        "providers": {
            "stt_model": settings.sarvam_stt_model,
            "tts_model": settings.sarvam_tts_model,
            "llm_provider": settings.llm_provider,
            "llm_model": settings.llm_model,
        },
        "sample_counts": {
            "manifest_total": len(specs),
            "human_recorded_available": sum(1 for s in human_specs if s.audio_file),
            "human_recorded_evaluated": 0,
            "tts_synthesized_attempted": total_attempts,
            "completed_without_error": len(completed),
            "failed_samples": total_attempts - len(completed),
            "held_out_evaluated": sum(1 for r in completed if r.split == "held_out"),
        },
        "metrics": {
            "mean_wer": round(sum(wers) / len(wers), 4) if wers else None,
            "mean_cer": round(sum(cers) / len(cers), 4) if cers else None,
            "attempt_end_to_end_accuracy_including_failures": {
                "passed": attempt_passed,
                "denominator": total_attempts,
                "accuracy": round(attempt_passed / total_attempts, 4) if total_attempts else None,
            },
            "speech_fact_accuracy_completed_only": _rate(
                [r.speech_extraction_match for r in completed]
            ),
            "reference_transcript_fact_accuracy": _rate(
                [r.reference_transcript_extraction_match for r in completed]
            ),
            "monetary_accuracy": _rate([r.monetary_match for r in completed]),
            "employee_count_accuracy": _rate([r.employee_count_match for r in completed]),
            "negation_correction_accuracy": _rate(
                [r.negation_or_correction_match for r in completed]
            ),
            "noisy_speech_fact_accuracy": _rate(
                [r.speech_extraction_match for r in completed if r.noisy]
            ),
            "latency_ms": {
                "stt_median": percentile(stt_lat, 50),
                "stt_p95": percentile(stt_lat, 95),
                "llm_median": percentile(llm_lat, 50),
                "llm_p95": percentile(llm_lat, 95),
                "rule_median": percentile(rule_lat, 50),
                "user_facing_turn_median": percentile(user_lat, 50),
                "user_facing_turn_p95": percentile(user_lat, 95),
                "harness_e2e_median": percentile(e2e_lat, 50),
                "harness_e2e_p95": percentile(e2e_lat, 95),
            },
            "token_usage": {
                "prompt_tokens": sum(r.prompt_tokens for r in completed),
                "completion_tokens": sum(r.completion_tokens for r in completed),
                "total_tokens": sum(r.total_tokens for r in completed),
                "billed_cost_note": (
                    "Actual provider billing requires checking Sarvam/Google AI invoices; "
                    "token counts above are directly observed from usageMetadata."
                ),
            },
        },
        "results": [r.model_dump() for r in results],
    }

    RESULTS_PATH.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Run RegReady AI Phase 3 voice benchmark.")
    parser.add_argument("--generate-tts", action="store_true")
    parser.add_argument("--balanced", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--sleep", type=float, default=1.0)
    args = parser.parse_args()
    summary = asyncio.run(
        run_benchmark(
            generate_tts=args.generate_tts,
            limit=args.limit,
            balanced=args.balanced,
            sleep_seconds=args.sleep,
        )
    )
    print(json.dumps({k: v for k, v in summary.items() if k != "results"}, indent=2))


if __name__ == "__main__":
    main()

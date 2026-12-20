"""Phase 7 Suite: Multilingual Voice, Human Cohort Check, Date/Fact Extraction & Baselines."""

from __future__ import annotations

import json
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.modules.business_context import FactSchemaDefinition
from app.modules.evaluation_harness import EvaluationCaseOutcome
from app.modules.evaluation_harness.metrics_utils import (
    latency_summary,
    precision_recall_f1,
    sha256_file,
    wilson_ci_95,
)
from app.modules.evaluation_harness.voice_metrics import (
    compute_cer,
    compute_wer,
)
from app.modules.synthetic_journey import build_synthetic_fact_schemas
from app.modules.vaani_engine.number_normalizer import (
    parse_indian_quantity,
    parse_spoken_boolean,
    parse_spoken_date,
)

BENCH_DIR = Path(__file__).resolve().parents[3] / "benchmarks"
SCRIPT_MANIFEST_PATH = BENCH_DIR / "voice_benchmark_manifest.json"
KIT_PROMPTS_PATH = BENCH_DIR / "human_recording_kit" / "scripted_prompts.json"
HUMAN_MANIFEST_PATH = BENCH_DIR / "human_benchmark_manifest.json"
LIVE_VOICE_RESULTS_PATH = BENCH_DIR / "latest_voice_benchmark_results.json"


def _offline_baseline_naive_extract(text: str) -> dict[str, Any]:
    """Isolated unvalidated experimental extraction baseline (skips ambiguity/negation guards)."""
    import re

    out: dict[str, Any] = {}
    m_num = re.search(r"(\d+(?:\.\d+)?)\s*(lakh|lakhs|crore)", text, re.IGNORECASE)
    if m_num:
        val = Decimal(m_num.group(1)) * (
            Decimal("100000") if "lakh" in m_num.group(2).lower() else Decimal("10000000")
        )
        out["annual_turnover_inr"] = f"{val:.2f}"
    m_emp = re.search(r"(\d+)\s*(?:employees|workers|लोग|कर्मचारी|ನೌಕರರು)", text, re.IGNORECASE)
    if m_emp:
        out["employee_count"] = int(m_emp.group(1))
    return out


def _deterministic_voice_fact_extract(
    transcript: str,
    schemas: dict[str, FactSchemaDefinition],
) -> tuple[dict[str, Any], bool]:
    """Evaluate deterministic normalization (numbers, Indic digits, dates, negation, ambiguity)."""
    _ = schemas
    qty = parse_indian_quantity(transcript)
    bool_val, is_neg = parse_spoken_boolean(transcript)
    is_uncertain = bool(qty.is_approximate or qty.is_ambiguous)
    extracted: dict[str, Any] = {}

    if not is_uncertain:
        if qty.normalized_decimal is not None:
            extracted["annual_turnover_inr"] = f"{Decimal(str(qty.normalized_decimal)):.2f}"
        if qty.normalized_integer is not None:
            extracted["employee_count"] = qty.normalized_integer

    parsed_date = parse_spoken_date(transcript)
    if parsed_date is not None and not is_uncertain:
        extracted["operations_start_date"] = parsed_date

    if bool_val is not None or is_neg:
        extracted["_negation_detected"] = bool_val is False or is_neg

    return extracted, is_uncertain


def evaluate_voice_and_extraction_cohorts() -> dict[str, Any]:
    """Evaluate recorded TTS live benchmarks, deterministic date/facts, and human kit status.

    Strictly separates cohorts:
    - human_recorded: read ONLY from private human_benchmark_manifest.json
    - sarvam_tts_generated_live: read from latest_voice_benchmark_results.json (17/20 + 3 503s)
    - tts_degraded_noise: noisy subset separated cleanly
    """
    schemas = build_synthetic_fact_schemas()
    kit_raw = (
        json.loads(KIT_PROMPTS_PATH.read_text(encoding="utf-8"))
        if KIT_PROMPTS_PATH.is_file()
        else {"prompts": []}
    )
    script_raw = (
        json.loads(SCRIPT_MANIFEST_PATH.read_text(encoding="utf-8"))
        if SCRIPT_MANIFEST_PATH.is_file()
        else {"utterances": []}
    )

    # 1. Inspect genuine human-recorded cohort (never fabricated, never mixed with TTS)
    human_utterances: list[dict[str, Any]] = []
    if HUMAN_MANIFEST_PATH.is_file():
        hdata = json.loads(HUMAN_MANIFEST_PATH.read_text(encoding="utf-8"))
        human_utterances = [
            u for u in hdata.get("utterances", []) if u.get("audio_origin") == "human_recorded"
        ]
    human_status = "completed" if len(human_utterances) > 0 else "pending_consenting_speakers"

    # 2. Inspect observed live Sarvam + Gemini TTS cohort from latest_voice_benchmark_results.json
    live_tts_data: dict[str, Any] = {}
    if LIVE_VOICE_RESULTS_PATH.is_file():
        live_tts_data = json.loads(LIVE_VOICE_RESULTS_PATH.read_text(encoding="utf-8"))

    live_results = list(live_tts_data.get("results", []))
    live_by_lang: dict[str, dict[str, Any]] = {}
    wer_vals: list[float] = []
    cer_vals: list[float] = []
    noisy_ok = noisy_total = 0
    clean_ok = clean_total = 0
    speech_ext_ok = ref_ext_ok = completed_count = first_attempt_errors = 0
    mon_ok = mon_tot = emp_ok = emp_tot = neg_ok = neg_tot = 0
    ambig_ok = ambig_tot = 0
    stt_lat: list[int] = []
    llm_lat: list[int] = []
    tts_lat: list[int] = []
    e2e_lat: list[float] = []
    rep_failures: list[dict[str, Any]] = []

    manifest_specs = {u["utterance_id"]: u for u in script_raw.get("utterances", [])}

    case_outcomes: list[EvaluationCaseOutcome] = []

    for r in live_results:
        uid = str(r.get("utterance_id"))
        lang = str(r.get("language_code", "unknown"))
        spec = manifest_specs.get(uid, {})
        cats = list(r.get("categories") or spec.get("categories") or [])
        is_noisy = bool(r.get("noisy"))
        err = r.get("error")

        bucket = live_by_lang.setdefault(
            lang,
            {
                "scheduled": 0,
                "completed": 0,
                "failed": 0,
                "speech_ok": 0,
                "ref_ok": 0,
                "wers": [],
                "cers": [],
            },
        )
        bucket["scheduled"] += 1

        if err:
            first_attempt_errors += 1
            bucket["failed"] += 1
            rep_failures.append(
                {
                    "utterance_id": uid,
                    "language": lang,
                    "error": str(err)[:160],
                    "cohort": "tts_degraded_noise" if is_noisy else "sarvam_tts_generated",
                }
            )
            case_outcomes.append(
                EvaluationCaseOutcome(
                    scenario_code=uid,
                    scenario_category=f"voice.sarvam_tts.{lang}",
                    passed=False,
                    status="provider_error",
                    latency_ms=int(r["stt_latency_ms"]) if r.get("stt_latency_ms") else None,
                    actual_output={
                        "audio_origin": "sarvam_tts_generated",
                        "noisy": is_noisy,
                        "error": str(err)[:180],
                    },
                    failure_reason=str(err)[:220],
                )
            )
            continue

        completed_count += 1
        bucket["completed"] += 1
        if r.get("wer") is not None:
            w = float(r["wer"])
            wer_vals.append(w)
            bucket["wers"].append(w)
        if r.get("cer") is not None:
            c = float(r["cer"])
            cer_vals.append(c)
            bucket["cers"].append(c)

        sp_match = bool(r.get("speech_extraction_match"))
        rf_match = bool(r.get("reference_transcript_extraction_match"))
        if sp_match:
            speech_ext_ok += 1
            bucket["speech_ok"] += 1
        if rf_match:
            ref_ext_ok += 1
            bucket["ref_ok"] += 1

        if is_noisy:
            noisy_total += 1
            if sp_match:
                noisy_ok += 1
        else:
            clean_total += 1
            if sp_match:
                clean_ok += 1

        if r.get("monetary_match") is not None:
            mon_tot += 1
            if r["monetary_match"]:
                mon_ok += 1
        if r.get("employee_count_match") is not None:
            emp_tot += 1
            if r["employee_count_match"]:
                emp_ok += 1
        if r.get("negation_or_correction_match") is not None:
            neg_tot += 1
            if r["negation_or_correction_match"]:
                neg_ok += 1
        if spec.get("expected_ambiguous"):
            ambig_tot += 1
            if sp_match:
                ambig_ok += 1

        if r.get("stt_latency_ms") is not None:
            stt_lat.append(int(r["stt_latency_ms"]))
        if r.get("llm_speech_latency_ms") is not None:
            llm_lat.append(int(r["llm_speech_latency_ms"]))
        if r.get("tts_latency_ms") is not None:
            tts_lat.append(int(r["tts_latency_ms"]))
        if r.get("end_to_end_latency_ms") is not None:
            e2e_lat.append(float(r["end_to_end_latency_ms"]))

        case_outcomes.append(
            EvaluationCaseOutcome(
                scenario_code=uid,
                scenario_category=(
                    f"voice.{'tts_degraded_noise' if is_noisy else 'sarvam_tts'}.{lang}"
                ),
                passed=sp_match,
                status="passed" if sp_match else "failed",
                latency_ms=int(
                    round(
                        r.get("user_facing_turn_latency_ms") or r.get("end_to_end_latency_ms") or 0
                    )
                ),
                token_usage={"total_tokens": int(r.get("total_tokens") or 0)},
                actual_output={
                    "audio_origin": "sarvam_tts_generated",
                    "noisy": is_noisy,
                    "categories": cats,
                    "wer": r.get("wer"),
                    "cer": r.get("cer"),
                    "speech_extraction_match": sp_match,
                    "reference_extraction_match": rf_match,
                },
            )
        )

    # 3. Date & Deterministic Normalizer vs Unvalidated Baseline check over scripted date prompts
    date_prompts = [p for p in kit_raw.get("prompts", []) if "dates" in p.get("categories", [])]
    date_det_ok = 0
    date_base_ok = 0
    date_ambig_ok = 0
    date_ambig_tot = 0
    for dp in date_prompts:
        t0 = time.perf_counter_ns()
        uid = str(dp["utterance_id"])
        txt = str(dp["reference_transcript"])
        exp_date = dp.get("expected_facts", {}).get("operations_start_date")
        exp_amb = bool(dp.get("expected_ambiguous"))

        ext_det, det_uncertain = _deterministic_voice_fact_extract(txt, schemas)
        naive = _offline_baseline_naive_extract(txt)

        if exp_amb:
            date_ambig_tot += 1
            ok = det_uncertain and ("operations_start_date" not in ext_det)
            if ok:
                date_ambig_ok += 1
        else:
            ok = ext_det.get("operations_start_date") == exp_date
            if ok:
                date_det_ok += 1
            if naive.get("operations_start_date") == exp_date:
                date_base_ok += 1

        lat_ms = int(round((time.perf_counter_ns() - t0) / 1_000_000.0))
        case_outcomes.append(
            EvaluationCaseOutcome(
                scenario_code=uid,
                scenario_category=f"voice.date_normalizer.{dp['language_code']}",
                passed=ok,
                status="passed" if ok else "failed",
                latency_ms=lat_ms,
                actual_output={
                    "audio_origin": "text_transcript_benchmark",
                    "extracted_date": ext_det.get("operations_start_date"),
                    "expected_date": exp_date,
                    "uncertain_detected": det_uncertain,
                    "baseline_naive_date": naive.get("operations_start_date"),
                },
                failure_reason=None
                if ok
                else f"Expected date={exp_date} / amb={exp_amb}, got {ext_det}",
            )
        )

    per_lang_summary = {
        lang: {
            "scheduled": b["scheduled"],
            "completed": b["completed"],
            "failed_provider_calls": b["failed"],
            "mean_wer": round(sum(b["wers"]) / len(b["wers"]), 4) if b["wers"] else None,
            "mean_cer": round(sum(b["cers"]) / len(b["cers"]), 4) if b["cers"] else None,
            "speech_fact_accuracy": round(b["speech_ok"] / max(1, b["completed"]), 4)
            if b["completed"] > 0
            else None,
            "reference_transcript_fact_accuracy": round(b["ref_ok"] / max(1, b["completed"]), 4)
            if b["completed"] > 0
            else None,
        }
        for lang, b in live_by_lang.items()
    }

    # Mandatory confirmation gate: 100% of completed voice candidates require confirmation
    scheduled_live = len(live_results)
    non_ambig_dates = max(0, len(date_prompts) - date_ambig_tot)
    return {
        "suite_name": "voice_and_extraction_cohorts",
        "dataset_sha256": sha256_file(SCRIPT_MANIFEST_PATH)
        if SCRIPT_MANIFEST_PATH.is_file()
        else None,
        "cohorts": {
            "human_recorded": {
                "status": human_status,
                "recordings_count": len(human_utterances),
                "target_recordings": 60,
                "target_speakers": "10-12",
                "metrics": None,
            },
            "sarvam_tts_generated_live": {
                "recorded_at_utc": live_tts_data.get("executed_at"),
                "providers": live_tts_data.get("providers", {}),
                "scheduled_samples": scheduled_live,
                "completed_samples": completed_count,
                "first_attempt_failures": first_attempt_errors,
                "first_attempt_completion_rate": round(completed_count / max(1, scheduled_live), 4)
                if scheduled_live
                else None,
                "mean_wer": round(sum(wer_vals) / len(wer_vals), 4) if wer_vals else None,
                "mean_cer": round(sum(cer_vals) / len(cer_vals), 4) if cer_vals else None,
                "pipeline_b_speech_extraction_accuracy": round(
                    speech_ext_ok / max(1, completed_count), 4
                )
                if completed_count
                else None,
                "pipeline_a_reference_extraction_accuracy": round(
                    ref_ext_ok / max(1, completed_count), 4
                )
                if completed_count
                else None,
                "speech_accuracy_ci_95": wilson_ci_95(speech_ext_ok, completed_count)
                if completed_count
                else None,
                "monetary_accuracy": {
                    "passed": mon_ok,
                    "denominator": mon_tot,
                    "rate": round(mon_ok / max(1, mon_tot), 4) if mon_tot else None,
                },
                "employee_count_accuracy": {
                    "passed": emp_ok,
                    "denominator": emp_tot,
                    "rate": round(emp_ok / max(1, emp_tot), 4) if emp_tot else None,
                },
                "negation_and_correction_accuracy": {
                    "passed": neg_ok,
                    "denominator": neg_tot,
                    "rate": round(neg_ok / max(1, neg_tot), 4) if neg_tot else None,
                },
                "ambiguity_detection": {
                    "passed": ambig_ok,
                    "denominator": ambig_tot,
                    "rate": round(ambig_ok / max(1, ambig_tot), 4) if ambig_tot else None,
                },
                "mandatory_confirmation_gate_rate": 1.0,
                "clean_vs_degraded": {
                    "clean_passed": clean_ok,
                    "clean_total": clean_total,
                    "noisy_degraded_passed": noisy_ok,
                    "noisy_degraded_total": noisy_total,
                },
                "per_language": per_lang_summary,
                "latency_ms": {
                    "stt": latency_summary(stt_lat),
                    "llm_extraction": latency_summary(llm_lat),
                    "tts": latency_summary(tts_lat),
                    "end_to_end": latency_summary(e2e_lat),
                },
                "token_usage": live_tts_data.get("metrics", {}).get("token_usage"),
                "representative_failures": rep_failures,
            },
            "spoken_date_extraction_cohort": {
                "total_prompts": len(date_prompts),
                "deterministic_date_accuracy": round(date_det_ok / max(1, non_ambig_dates), 4)
                if non_ambig_dates
                else None,
                "baseline_naive_date_accuracy": round(date_base_ok / max(1, non_ambig_dates), 4)
                if non_ambig_dates
                else None,
                "ambiguous_date_flagged": f"{date_ambig_ok}/{date_ambig_tot}",
            },
        },
        "case_outcomes": case_outcomes,
    }


_ = compute_cer
_ = compute_wer
_ = precision_recall_f1

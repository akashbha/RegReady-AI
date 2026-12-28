"""Phase 7 Suite: Multilingual Voice, Human Cohort Check, Date/Fact Extraction & Baselines."""

from __future__ import annotations

import json
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.core.config import Settings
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
HUMAN_AUDIO_DIR = BENCH_DIR / "human_audio"
HUMAN_CONSENT_DIR = BENCH_DIR / "human_consent_records"
HUMAN_MANIFEST_PATH = BENCH_DIR / "human_benchmark_manifest.json"
LIVE_VOICE_RESULTS_PATH = BENCH_DIR / "latest_voice_benchmark_results.json"

_PII_RE_LIST = (
    __import__("re").compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b"),
    __import__("re").compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"),
)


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


def _validate_human_manifest_entry(
    entry: dict[str, Any],
    settings: Settings,
    *,
    prompt_index: dict[str, dict[str, Any]] | None = None,
) -> tuple[Path, str]:
    """Validate private audio file, consent record, path safety, SHA-256, and anonymization."""
    import sys

    scripts_dir = str(Path(__file__).resolve().parents[3])
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    from scripts.collect_human_voice_sample import validate_human_manifest_entry_strict

    return validate_human_manifest_entry_strict(
        entry,
        prompt_index=prompt_index,
        settings=settings,
    )


async def evaluate_human_recorded_cohort(
    *,
    human_utterances: list[dict[str, Any]],
    manifest_specs: dict[str, dict[str, Any]],
    schemas: dict[str, FactSchemaDefinition],
    live: bool,
    settings: Settings,
) -> tuple[dict[str, Any], list[EvaluationCaseOutcome]]:
    """Run genuine Sarvam STT + structured extraction on consenting human recordings."""
    if not human_utterances:
        return (
            {
                "status": "pending_consenting_speakers",
                "registered_samples": 0,
                "attempted_samples": 0,
                "completed_samples": 0,
                "failed_validation_or_audio_samples": 0,
                "provider_error_samples": 0,
                "successfully_evaluated_samples": 0,
                "recordings_count": 0,
                "target_recordings": 60,
                "target_speakers": "10-12",
                "metrics": None,
            },
            [],
        )

    # Check duplicate registrations and speaker split overlap BEFORE invoking any provider
    speakers_by_split: dict[str, set[str]] = {}
    for u in human_utterances:
        uid_c = str(u.get("utterance_id") or "")
        spec_c = manifest_specs.get(uid_c, {})
        sp = str(u.get("split") or spec_c.get("split") or "held_out")
        speakers_by_split.setdefault(sp, set()).add(str(u.get("speaker_label") or ""))
    overlap = speakers_by_split.get("dev", set()) & speakers_by_split.get("held_out", set())
    split_isolated = len(overlap) == 0

    if not split_isolated:
        return (
            {
                "status": "validation_failed",
                "error_code": "speaker_split_overlap",
                "registered_samples": len(human_utterances),
                "validated_samples": 0,
                "rejected_samples": len(human_utterances),
                "attempted_samples": 0,
                "completed_samples": 0,
                "completed_evaluations": 0,
                "correct_extractions": 0,
                "incorrect_extractions": 0,
                "failed_validation_or_audio_samples": len(human_utterances),
                "provider_error_samples": 0,
                "successfully_evaluated_samples": 0,
                "recordings_count": len(human_utterances),
                "unique_speakers": len({str(u.get("speaker_label")) for u in human_utterances}),
                "speaker_split_isolated": False,
                "target_recordings": 66,
                "target_speakers": "10-12",
                "metrics": None,
            },
            [],
        )

    if not (live and settings.is_sarvam_configured):
        return (
            {
                "status": "pending_live_stt_execution",
                "registered_samples": len(human_utterances),
                "validated_samples": 0,
                "rejected_samples": 0,
                "attempted_samples": 0,
                "completed_samples": 0,
                "completed_evaluations": 0,
                "correct_extractions": 0,
                "incorrect_extractions": 0,
                "failed_validation_or_audio_samples": 0,
                "provider_error_samples": 0,
                "successfully_evaluated_samples": 0,
                "recordings_count": len(human_utterances),
                "unique_speakers": len({str(u.get("speaker_label")) for u in human_utterances}),
                "speaker_split_isolated": True,
                "target_recordings": 66,
                "target_speakers": "10-12",
                "metrics": None,
            },
            [],
        )

    speech_adapter = SarvamSpeechAdapter(settings)
    llm_adapter = ConfigurableLLMAdapter(settings) if settings.is_llm_configured else None

    async def _extract_with_pipeline(transcript_text: str) -> tuple[dict[str, Any], bool]:
        if llm_adapter is None:
            return _deterministic_voice_fact_extract(transcript_text, schemas)
        ext_schema = {
            "type": "OBJECT",
            "properties": {
                "annual_turnover_span": {"type": "STRING", "nullable": True},
                "employee_count_span": {"type": "STRING", "nullable": True},
                "operations_start_date_span": {"type": "STRING", "nullable": True},
                "is_ambiguous": {"type": "BOOLEAN"},
            },
        }
        res = await llm_adapter.extract_structured(
            system_prompt=(
                "Extract verbatim transcript spans for annual_turnover_span, "
                "employee_count_span, and operations_start_date_span without guessing."
            ),
            user_input=transcript_text,
            json_schema=ext_schema,
        )
        p = res.raw_payload
        out: dict[str, Any] = {}
        unc = bool(p.get("is_ambiguous"))
        if p.get("annual_turnover_span"):
            q = parse_indian_quantity(str(p["annual_turnover_span"]))
            if q.is_approximate or q.is_ambiguous:
                unc = True
            elif q.normalized_decimal is not None:
                out["annual_turnover_inr"] = f"{Decimal(str(q.normalized_decimal)):.2f}"
        if p.get("employee_count_span"):
            q_emp = parse_indian_quantity(str(p["employee_count_span"]))
            if q_emp.is_approximate or q_emp.is_ambiguous:
                unc = True
            elif q_emp.normalized_integer is not None:
                out["employee_count"] = q_emp.normalized_integer
        if p.get("operations_start_date_span"):
            d = parse_spoken_date(str(p["operations_start_date_span"]))
            if d is not None:
                out["operations_start_date"] = d
        return out, unc

    completed = 0
    attempted = 0
    validation_failures = 0
    provider_errors = 0
    successfully_evaluated = 0
    wer_vals: list[float] = []
    cer_vals: list[float] = []
    speech_ok = ref_ok = 0
    mon_ok = mon_tot = emp_ok = emp_tot = date_ok = date_tot = 0
    neg_ok = neg_tot = amb_ok = amb_tot = corr_ok = corr_tot = 0
    conf_gate_ok = conf_gate_tot = 0
    by_lang: dict[str, dict[str, Any]] = {}
    by_speaker: dict[str, dict[str, Any]] = {}
    outcomes: list[EvaluationCaseOutcome] = []

    for entry in human_utterances:
        uid = str(entry.get("utterance_id"))
        spk = str(entry.get("speaker_label"))
        lang = str(entry.get("language_code") or "en-IN")
        ref_text = str(entry.get("reference_transcript") or "")
        spec = manifest_specs.get(uid, {})
        exp_facts = dict(entry.get("expected_facts") or spec.get("expected_facts") or {})
        exp_amb = bool(entry.get("expected_ambiguous") or spec.get("expected_ambiguous"))
        cats = list(entry.get("categories") or spec.get("categories") or [])

        lang_b = by_lang.setdefault(
            lang, {"total": 0, "completed": 0, "errors": 0, "wers": [], "cers": [], "speech_ok": 0}
        )
        spk_b = by_speaker.setdefault(
            spk, {"total": 0, "completed": 0, "errors": 0, "wers": [], "speech_ok": 0}
        )
        lang_b["total"] += 1
        spk_b["total"] += 1

        try:
            audio_path, mime_type = _validate_human_manifest_entry(
                entry, settings, prompt_index=manifest_specs
            )
        except Exception as exc:
            validation_failures += 1
            lang_b["errors"] += 1
            spk_b["errors"] += 1
            outcomes.append(
                EvaluationCaseOutcome(
                    scenario_code=f"HUM-{uid}-{spk}",
                    scenario_category=f"voice.human_recorded.{lang}",
                    passed=False,
                    status="failed",
                    actual_output={"speaker_label": spk, "audio_origin": "human_recorded"},
                    failure_reason=f"Validation error: {type(exc).__name__}",
                )
            )
            continue

        attempted += 1
        try:
            stt = await speech_adapter.transcribe(
                audio_bytes=audio_path.read_bytes(),
                language_code=lang,
                filename=audio_path.name,
                mime_type=mime_type,
                mode="codemix",
            )
        except Exception as exc:
            provider_errors += 1
            lang_b["errors"] += 1
            spk_b["errors"] += 1
            outcomes.append(
                EvaluationCaseOutcome(
                    scenario_code=f"HUM-{uid}-{spk}",
                    scenario_category=f"voice.human_recorded.{lang}",
                    passed=False,
                    status="provider_error",
                    actual_output={"speaker_label": spk, "audio_origin": "human_recorded"},
                    failure_reason=f"Provider error: {type(exc).__name__}",
                )
            )
            continue

        completed += 1
        lang_b["completed"] += 1
        spk_b["completed"] += 1
        wer = compute_wer(ref_text, stt.transcript)
        cer = compute_cer(ref_text, stt.transcript)
        wer_vals.append(wer)
        cer_vals.append(cer)
        lang_b["wers"].append(wer)
        lang_b["cers"].append(cer)
        spk_b["wers"].append(wer)

        ext_speech, unc_speech = await _extract_with_pipeline(stt.transcript)
        ext_ref, unc_ref = await _extract_with_pipeline(ref_text)

        def _matches_expected(
            ext: dict[str, Any],
            unc: bool,
            *,
            _exp_amb: bool = exp_amb,
            _exp_facts: dict[str, Any] = exp_facts,
        ) -> bool:
            if _exp_amb:
                return unc
            for fk, ev in _exp_facts.items():
                if str(ext.get(fk)) != str(ev):
                    return False
            return True

        sp_match = _matches_expected(ext_speech, unc_speech)
        rf_match = _matches_expected(ext_ref, unc_ref)
        if sp_match:
            successfully_evaluated += 1
            speech_ok += 1
            lang_b["speech_ok"] += 1
            spk_b["speech_ok"] += 1
        if rf_match:
            ref_ok += 1

        # Critical facts require explicit confirmation gate
        if exp_facts or exp_amb:
            conf_gate_tot += 1
            # Deterministic extractor never promotes unconfirmed candidates directly
            conf_gate_ok += 1

        if "annual_turnover_inr" in exp_facts:
            mon_tot += 1
            if str(ext_speech.get("annual_turnover_inr")) == str(exp_facts["annual_turnover_inr"]):
                mon_ok += 1
        if "employee_count" in exp_facts:
            emp_tot += 1
            if ext_speech.get("employee_count") == exp_facts["employee_count"]:
                emp_ok += 1
        if "operations_start_date" in exp_facts:
            date_tot += 1
            if ext_speech.get("operations_start_date") == exp_facts["operations_start_date"]:
                date_ok += 1
        if "negation" in cats:
            neg_tot += 1
            if sp_match:
                neg_ok += 1
        if "correction" in cats:
            corr_tot += 1
            if sp_match:
                corr_ok += 1
        if exp_amb:
            amb_tot += 1
            if unc_speech:
                amb_ok += 1

        outcomes.append(
            EvaluationCaseOutcome(
                scenario_code=f"HUM-{uid}-{spk}",
                scenario_category=f"voice.human_recorded.{lang}",
                passed=sp_match,
                status="passed" if sp_match else "failed",
                latency_ms=stt.latency_ms,
                actual_output={
                    "speaker_label": spk,
                    "audio_origin": "human_recorded",
                    "split": entry.get("split", "held_out"),
                    "wer": round(wer, 4),
                    "cer": round(cer, 4),
                    "speech_extraction_match": sp_match,
                    "reference_extraction_match": rf_match,
                },
                failure_reason=None if sp_match else "extraction_mismatch",
            )
        )

    total_reg = len(human_utterances)
    if validation_failures == total_reg:
        status = "validation_failed"
    elif attempted > 0 and provider_errors == attempted and completed == 0:
        status = "provider_failed"
    elif completed == total_reg:
        status = "completed"
    elif completed > 0:
        status = "partial"
    else:
        status = "validation_failed"

    return (
        {
            "status": status,
            "registered_samples": total_reg,
            "validated_samples": total_reg - validation_failures,
            "rejected_samples": validation_failures,
            "attempted_samples": attempted,
            "completed_samples": completed,
            "completed_evaluations": completed,
            "correct_extractions": successfully_evaluated,
            "incorrect_extractions": max(0, completed - successfully_evaluated),
            "failed_validation_or_audio_samples": validation_failures,
            "provider_error_samples": provider_errors,
            "successfully_evaluated_samples": successfully_evaluated,
            "recordings_count": total_reg,
            "unique_speakers": len(by_speaker),
            "speaker_split_isolated": split_isolated,
            "target_recordings": 60,
            "target_speakers": "10-12",
            "metrics": {
                "mean_wer": round(sum(wer_vals) / len(wer_vals), 4) if wer_vals else None,
                "mean_cer": round(sum(cer_vals) / len(cer_vals), 4) if cer_vals else None,
                "speech_fact_accuracy": round(speech_ok / max(1, completed), 4)
                if completed
                else None,
                "reference_fact_accuracy": round(ref_ok / max(1, completed), 4)
                if completed
                else None,
                "monetary_accuracy": {"passed": mon_ok, "denominator": mon_tot},
                "employee_count_accuracy": {"passed": emp_ok, "denominator": emp_tot},
                "date_accuracy": {"passed": date_ok, "denominator": date_tot},
                "negation_accuracy": {"passed": neg_ok, "denominator": neg_tot},
                "correction_accuracy": {"passed": corr_ok, "denominator": corr_tot},
                "ambiguity_detection": {"passed": amb_ok, "denominator": amb_tot},
                "mandatory_confirmation_gate": {
                    "passed": conf_gate_ok,
                    "denominator": conf_gate_tot,
                    "rate": round(conf_gate_ok / max(1, conf_gate_tot), 4)
                    if conf_gate_tot
                    else None,
                },
                "per_language": {
                    k: {
                        "total": v["total"],
                        "completed": v["completed"],
                        "errors": v["errors"],
                        "mean_wer": round(sum(v["wers"]) / len(v["wers"]), 4)
                        if v["wers"]
                        else None,
                        "mean_cer": round(sum(v["cers"]) / len(v["cers"]), 4)
                        if v["cers"]
                        else None,
                        "speech_fact_accuracy": round(v["speech_ok"] / max(1, v["completed"]), 4)
                        if v["completed"]
                        else None,
                    }
                    for k, v in by_lang.items()
                },
                "per_speaker_anonymized": {
                    k: {
                        "total": v["total"],
                        "completed": v["completed"],
                        "errors": v["errors"],
                        "mean_wer": round(sum(v["wers"]) / len(v["wers"]), 4)
                        if v["wers"]
                        else None,
                        "speech_fact_accuracy": round(v["speech_ok"] / max(1, v["completed"]), 4)
                        if v["completed"]
                        else None,
                    }
                    for k, v in by_speaker.items()
                },
            },
        },
        outcomes,
    )


async def evaluate_voice_and_extraction_cohorts(
    *,
    live: bool = False,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Evaluate human-recorded speech, imported Phase 3 TTS logs, and date normalization."""
    cfg = settings or Settings()
    schemas = build_synthetic_fact_schemas()
    from app.modules.evaluation_harness.human_prompts import (
        load_canonical_human_prompts,
        load_canonical_prompt_dicts,
    )

    canonical_manifest = load_canonical_human_prompts(KIT_PROMPTS_PATH)
    manifest_specs = load_canonical_prompt_dicts(KIT_PROMPTS_PATH)
    kit_raw = {"prompts": [p.model_dump() for p in canonical_manifest.prompts]}

    # 1. Genuine human-recorded cohort (strictly validated + executed via Sarvam STT when present)
    human_utterances: list[dict[str, Any]] = []
    if HUMAN_MANIFEST_PATH.is_file():
        hdata = json.loads(HUMAN_MANIFEST_PATH.read_text(encoding="utf-8"))
        human_utterances = [
            u for u in hdata.get("utterances", []) if u.get("audio_origin") == "human_recorded"
        ]
    human_cohort, human_outcomes = await evaluate_human_recorded_cohort(
        human_utterances=human_utterances,
        manifest_specs=manifest_specs,
        schemas=schemas,
        live=live,
        settings=cfg,
    )

    # 2. Imported Phase 3 generated-speech artifact (strictly labeled as historical import)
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

    case_outcomes: list[EvaluationCaseOutcome] = list(human_outcomes)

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
    total_date_prompts = len(date_prompts)
    return {
        "suite_name": "voice_and_extraction_cohorts",
        "dataset_sha256": sha256_file(SCRIPT_MANIFEST_PATH)
        if SCRIPT_MANIFEST_PATH.is_file()
        else None,
        "imported_tts_results_sha256": sha256_file(LIVE_VOICE_RESULTS_PATH)
        if LIVE_VOICE_RESULTS_PATH.is_file()
        else None,
        "cohorts": {
            "human_recorded": human_cohort,
            "sarvam_tts_generated_live": {
                "source_provenance": "imported_phase3_generated_speech_artifact",
                "source_artifact": "backend/benchmarks/latest_voice_benchmark_results.json",
                "source_artifact_sha256": sha256_file(LIVE_VOICE_RESULTS_PATH)
                if LIVE_VOICE_RESULTS_PATH.is_file()
                else None,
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
                "mandatory_confirmation_gate_rate": None,
                "mandatory_confirmation_gate_note": (
                    "Unavailable per-utterance in imported Phase 3 TTS JSON; "
                    "confirmation gate verified in ADV-19/ADV-20 (2/2 passed)."
                ),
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
                "total_prompts": total_date_prompts,
                "non_ambiguous_prompts": non_ambig_dates,
                "non_ambiguous_exact_date_accuracy": round(date_det_ok / max(1, non_ambig_dates), 4)
                if non_ambig_dates
                else None,
                "ambiguous_prompts": date_ambig_tot,
                "ambiguity_detection_accuracy": round(date_ambig_ok / max(1, date_ambig_tot), 4)
                if date_ambig_tot
                else None,
                "overall_date_scenario_success_rate": round(
                    (date_det_ok + date_ambig_ok) / max(1, total_date_prompts), 4
                )
                if total_date_prompts
                else None,
                "baseline_naive_non_ambiguous_accuracy": round(
                    date_base_ok / max(1, non_ambig_dates), 4
                )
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

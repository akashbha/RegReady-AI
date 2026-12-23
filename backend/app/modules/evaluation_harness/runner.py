"""Unified Phase 7 Evaluation Harness runner coordinating all 7 suites cleanly."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.config import Settings, get_settings
from app.modules.evaluation_harness import EvaluationCaseOutcome, EvaluationRunRecord
from app.modules.evaluation_harness.adversarial_suite import evaluate_adversarial_suite
from app.modules.evaluation_harness.docintel_suite import evaluate_docintel_suite
from app.modules.evaluation_harness.e2e_workflow_suite import evaluate_e2e_workflows
from app.modules.evaluation_harness.metrics_utils import (
    current_git_commit_sha,
    git_worktree_provenance,
)
from app.modules.evaluation_harness.pathdelta_mq_suite import (
    evaluate_pathdelta_and_minimum_question,
)
from app.modules.evaluation_harness.regulatory_suite import evaluate_regulatory_suite
from app.modules.evaluation_harness.retrieval_suite import evaluate_retrieval_suite
from app.modules.evaluation_harness.voice_suite import evaluate_voice_and_extraction_cohorts
from app.modules.path_delta import PathDeltaEngine
from app.modules.synthetic_journey import build_synthetic_rule_manifest

ALL_PHASE7_SUITES: tuple[str, ...] = (
    "voice",
    "regulatory",
    "pathdelta",
    "rag",
    "docintel",
    "adversarial",
    "e2e",
)

BENCHMARKS_DIR = Path(__file__).resolve().parents[3] / "benchmarks"
RUNS_DIR = BENCHMARKS_DIR / "runs"
REPORT_JSON_PATH = BENCHMARKS_DIR / "latest_phase7_evaluation_report.json"
REPORT_CSV_PATH = BENCHMARKS_DIR / "latest_phase7_evaluation_report.csv"
EVALUATION_PROMPT_VERSION = "phase7-v1.1-reliability"


def _measure_cold_vs_warm_rule_latency() -> dict[str, float]:
    """Measure isolated cold manifest+evaluation latency vs subsequent warm pass."""
    t_cold = time.perf_counter_ns()
    manifest_cold = build_synthetic_rule_manifest()
    _ = PathDeltaEngine.evaluate(
        case_id="cold-probe",
        case_revision=1,
        manifest=manifest_cold,
        facts={},
        evidence_items=[],
    )
    cold_ms = round((time.perf_counter_ns() - t_cold) / 1_000_000.0, 3)

    t_warm = time.perf_counter_ns()
    _ = PathDeltaEngine.evaluate(
        case_id="warm-probe",
        case_revision=1,
        manifest=manifest_cold,
        facts={},
        evidence_items=[],
    )
    warm_ms = round((time.perf_counter_ns() - t_warm) / 1_000_000.0, 3)
    return {"cold_rule_eval_ms": cold_ms, "warm_rule_eval_ms": warm_ms}


async def run_unified_phase7_evaluation(
    *,
    suites: list[str] | None = None,
    live: bool = False,
    run_label: str | None = None,
    settings: Settings | None = None,
    triggered_by: str | None = None,
) -> EvaluationRunRecord:
    """Execute requested Phase 7 evaluation suites and return an immutable EvaluationRunRecord."""
    cfg = settings or get_settings()
    selected = tuple(s for s in (suites or ALL_PHASE7_SUITES) if s in ALL_PHASE7_SUITES)
    if not selected:
        selected = ALL_PHASE7_SUITES

    started_at = datetime.now(UTC)
    cold_warm = _measure_cold_vs_warm_rule_latency()
    suite_summaries: dict[str, Any] = {}
    all_case_outcomes: list[EvaluationCaseOutcome] = []
    dataset_hashes: dict[str, str] = {}

    if "voice" in selected:
        res_v = await evaluate_voice_and_extraction_cohorts(live=live, settings=cfg)
        all_case_outcomes.extend(res_v.pop("case_outcomes", []))
        if res_v.get("dataset_sha256"):
            dataset_hashes["voice_manifest"] = str(res_v["dataset_sha256"])
        if res_v.get("imported_tts_results_sha256"):
            dataset_hashes["imported_phase3_tts_results"] = str(
                res_v["imported_tts_results_sha256"]
            )
        suite_summaries["voice"] = res_v

    if "regulatory" in selected:
        res_r = await evaluate_regulatory_suite(live=live, settings=cfg)
        all_case_outcomes.extend(res_r.pop("case_outcomes", []))
        if res_r.get("dataset_sha256"):
            dataset_hashes["regulatory_55"] = str(res_r["dataset_sha256"])
        suite_summaries["regulatory"] = res_r

    if "pathdelta" in selected:
        res_p = evaluate_pathdelta_and_minimum_question()
        all_case_outcomes.extend(res_p.pop("case_outcomes", []))
        suite_summaries["pathdelta"] = res_p

    if "rag" in selected:
        res_rag = await evaluate_retrieval_suite(live=live, settings=cfg)
        all_case_outcomes.extend(res_rag.pop("case_outcomes", []))
        if res_rag.get("dataset_sha256"):
            dataset_hashes["rag_60"] = str(res_rag["dataset_sha256"])
        suite_summaries["rag"] = res_rag

    if "docintel" in selected:
        res_doc = await evaluate_docintel_suite(live=live, settings=cfg)
        all_case_outcomes.extend(res_doc.pop("case_outcomes", []))
        if res_doc.get("dataset_sha256"):
            dataset_hashes["docintel_30"] = str(res_doc["dataset_sha256"])
        suite_summaries["docintel"] = res_doc

    if "adversarial" in selected:
        res_adv = await evaluate_adversarial_suite()
        all_case_outcomes.extend(res_adv.pop("case_outcomes", []))
        suite_summaries["adversarial"] = res_adv

    if "e2e" in selected:
        res_e2e = await evaluate_e2e_workflows()
        all_case_outcomes.extend(res_e2e.pop("case_outcomes", []))
        suite_summaries["e2e"] = res_e2e

    completed_at = datetime.now(UTC)

    passed_count = sum(1 for c in all_case_outcomes if c.status == "passed")
    failed_count = sum(1 for c in all_case_outcomes if c.status == "failed")
    pending_count = sum(1 for c in all_case_outcomes if c.status == "pending")
    skipped_count = sum(1 for c in all_case_outcomes if c.status == "skipped")
    provider_err_count = sum(1 for c in all_case_outcomes if c.status == "provider_error")
    # Strict DB total = passed + failed + pending + skipped + provider_error
    total_cases = len(all_case_outcomes)
    non_passing = total_cases - passed_count
    git_prov = git_worktree_provenance()
    git_sha_label = (
        f"{git_prov['commit_sha']}+dirty-{str(git_prov['dirty_snapshot_sha256'])[:8]}"
        if git_prov.get("is_dirty") and git_prov.get("dirty_snapshot_sha256")
        else str(git_prov.get("commit_sha") or current_git_commit_sha())
    )

    combined_hash = hashlib.sha256(
        json.dumps(dataset_hashes, sort_keys=True).encode("utf-8")
    ).hexdigest()

    exec_mode = "live_provider_hybrid" if live else "offline_deterministic_plus_recorded_voice"
    human_voice = suite_summaries.get("voice", {}).get("cohorts", {}).get("human_recorded", {})
    unavailable_metrics: list[str] = []
    if human_voice.get("recordings_count", 0) == 0:
        unavailable_metrics.append(
            "human_recorded_voice_metrics (0 consenting speaker files recorded)"
        )
    if not live:
        unavailable_metrics.append(
            "scanned_image_ocr_cer_live_suite "
            "(execute with --live to measure Gemini Vision OCR CER)"
        )
    unavailable_metrics.append(
        "actual_billed_cost_usd (provider billing invoices not queried via API)"
    )

    total_tokens = sum(int(c.token_usage.get("total_tokens", 0)) for c in all_case_outcomes)
    failed_or_pending_preview = [
        {
            "scenario_code": c.scenario_code,
            "scenario_category": c.scenario_category,
            "status": c.status,
            "failure_reason": c.failure_reason,
        }
        for c in all_case_outcomes
        if c.status != "passed"
    ]

    metrics_payload: dict[str, Any] = {
        "environment": "SYNTHETIC-MSME-REG-2026",
        "organizer_journey_confirmed": bool(cfg.organizer_journey_confirmed),
        "execution_mode": exec_mode,
        "prompt_version": EVALUATION_PROMPT_VERSION,
        "selected_suites": list(selected),
        "is_complete_unified_run": set(selected) == set(ALL_PHASE7_SUITES),
        "dataset_version": "phase7-v1.0-synthetic",
        "dataset_sha256": combined_hash,
        "dataset_component_hashes": dataset_hashes,
        "git_commit_sha": git_sha_label,
        "git_provenance": git_prov,
        "cold_warm_probe": cold_warm,
        "per_suite_denominators": {
            "voice": int(
                suite_summaries.get("voice", {})
                .get("cohorts", {})
                .get("sarvam_tts_generated_live", {})
                .get("scheduled_samples", 0)
            )
            + int(
                suite_summaries.get("voice", {})
                .get("cohorts", {})
                .get("spoken_date_extraction_cohort", {})
                .get("total_prompts", 0)
            )
            + int(
                suite_summaries.get("voice", {})
                .get("cohorts", {})
                .get("human_recorded", {})
                .get("registered_samples", 0)
            ),
            "regulatory": int(suite_summaries.get("regulatory", {}).get("total_scenarios", 0)),
            "pathdelta": int(
                suite_summaries.get("pathdelta", {}).get("pathdelta", {}).get("transition_cases", 0)
            )
            + int(
                suite_summaries.get("pathdelta", {})
                .get("minimum_question", {})
                .get("cases_evaluated", 0)
            ),
            "rag": int(suite_summaries.get("rag", {}).get("total_queries", 0)),
            "docintel": int(suite_summaries.get("docintel", {}).get("total_cases", 0)),
            "adversarial": int(suite_summaries.get("adversarial", {}).get("total_cases", 0)),
            "e2e": int(suite_summaries.get("e2e", {}).get("total_journeys", 0)),
        },
        "retry_history": (
            list(
                suite_summaries.get("regulatory", {})
                .get("live_gemini_only_baseline", {})
                .get("retry_history", [])
            )
            + list(suite_summaries.get("docintel", {}).get("retry_history", []))
        )[:40],
        "summary_counts": {
            "total_scheduled": total_cases,
            "passed": passed_count,
            "failed": failed_count,
            "pending": pending_count,
            "skipped": skipped_count,
            "provider_error": provider_err_count,
            "overall_pass_rate": round(passed_count / max(1, total_cases), 4),
        },
        "human_voice_evaluation_status": human_voice.get("status", "pending_consenting_speakers"),
        "human_voice_recordings_count": int(human_voice.get("recordings_count", 0)),
        "unavailable_metrics": unavailable_metrics,
        "cost_telemetry": {
            "actual_billed_cost_usd": None,
            "observed_tokens_recorded": total_tokens,
            "estimate_note": (
                "No billed invoice metrics queried; offline runs incur zero provider API cost."
            ),
        },
        "suites": suite_summaries,
        "failed_and_pending_preview": failed_or_pending_preview[:50],
    }

    return EvaluationRunRecord(
        run_id=str(uuid.uuid4()),
        run_label=run_label
        or (
            f"Phase 7 Unified Harness ({'live' if live else 'offline'}) "
            f"{started_at.strftime('%Y-%m-%d %H:%M UTC')}"
        ),
        suite_name="phase7_unified_evaluation",
        execution_mode=exec_mode,
        dataset_version="phase7-v1.0-synthetic",
        dataset_sha256=combined_hash,
        git_commit_sha=str(metrics_payload["git_commit_sha"]),
        provider_config={
            "llm_provider": cfg.llm_provider,
            "llm_model": cfg.llm_model if live else "offline_deterministic_harness",
            "stt_model": cfg.sarvam_stt_model,
            "tts_model": cfg.sarvam_tts_model,
            "live_providers_invoked": live,
            "synthetic_environment": "SYNTHETIC-MSME-REG-2026",
        },
        total_cases=total_cases,
        passed_cases=passed_count,
        failed_cases=non_passing,
        skipped_cases=skipped_count,
        pending_cases=pending_count,
        provider_error_cases=provider_err_count,
        metrics=metrics_payload,
        case_results=all_case_outcomes,
        started_at=started_at,
        completed_at=completed_at,
        triggered_by=triggered_by,
    )


def export_evaluation_run_csv(run: EvaluationRunRecord) -> str:
    """Serialize one EvaluationRunRecord's sanitized case outcomes to CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "run_id",
            "run_label",
            "execution_mode",
            "dataset_sha256",
            "scenario_code",
            "scenario_category",
            "status",
            "passed",
            "latency_ms",
            "total_tokens",
            "failure_reason",
        ]
    )
    for item in run.case_results:
        writer.writerow(
            [
                run.run_id,
                run.run_label,
                run.execution_mode,
                run.dataset_sha256 or "",
                item.scenario_code,
                item.scenario_category,
                item.status,
                str(item.passed),
                "" if item.latency_ms is None else str(item.latency_ms),
                str(item.token_usage.get("total_tokens", 0)),
                item.failure_reason or "",
            ]
        )
    return buf.getvalue()


def write_sanitized_report_artifacts(run: EvaluationRunRecord) -> tuple[Path, Path]:
    """Write immutable run-ID artifacts and update latest report ONLY for complete unified runs."""
    BENCHMARKS_DIR.mkdir(parents=True, exist_ok=True)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    json_str = json.dumps(run.model_dump(mode="json"), indent=2, ensure_ascii=False)
    csv_str = export_evaluation_run_csv(run)

    versioned_json = RUNS_DIR / f"phase7_eval_{run.run_id}.json"
    versioned_csv = RUNS_DIR / f"phase7_eval_{run.run_id}.csv"
    versioned_json.write_text(json_str, encoding="utf-8")
    versioned_csv.write_text(csv_str, encoding="utf-8")

    selected = set(run.metrics.get("selected_suites") or [])
    is_complete = bool(run.metrics.get("is_complete_unified_run")) or (
        selected == set(ALL_PHASE7_SUITES)
    )
    if is_complete:
        REPORT_JSON_PATH.write_text(json_str, encoding="utf-8")
        REPORT_CSV_PATH.write_text(csv_str, encoding="utf-8")
        return REPORT_JSON_PATH, REPORT_CSV_PATH
    return versioned_json, versioned_csv

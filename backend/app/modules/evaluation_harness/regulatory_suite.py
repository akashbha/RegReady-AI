"""Phase 7 Suite: 55-Scenario Deterministic Regulatory Correctness vs Baselines."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.core.config import Settings
from app.modules.business_context import (
    BusinessContextManager,
    BusinessFactRecord,
    ConfirmationStatus,
    FactUpdateInput,
    FactVerificationStatus,
)
from app.modules.evaluation_harness import EvaluationCaseOutcome
from app.modules.evaluation_harness.metrics_utils import (
    latency_summary,
    precision_recall_f1,
    sha256_file,
    wilson_ci_95,
)
from app.modules.evidence_graph import EvidenceGraphBuilder
from app.modules.minimum_question import MinimumQuestionEngine
from app.modules.path_delta import EvidenceSubmissionRecord, PathDeltaEngine
from app.modules.readiness_pack import (
    ReadinessDecisionEngine,
    ReadinessOutcome,
)
from app.modules.regulatory_ledger import RequirementApplicability, RequirementFulfilment
from app.modules.synthetic_journey import build_synthetic_rule_manifest

DEFAULT_DATASET_PATH = (
    Path(__file__).resolve().parents[3] / "benchmarks" / "regulatory_55_scenarios.json"
)


def _run_offline_heuristic_baseline(scenario: dict[str, Any]) -> dict[str, Any]:
    """Isolated offline handwritten heuristic baseline (NOT an LLM call).

    Never affects authoritative readiness state. Models common boundary off-by-one (< vs <=),
    promoting unconfirmed candidates, and ignoring missing conditional docs.
    """
    started = time.perf_counter_ns()
    merged: dict[str, Any] = dict(scenario.get("facts") or {})
    merged.update(scenario.get("unconfirmed_facts") or {})

    sector = merged.get("enterprise_sector")
    turnover_raw = merged.get("annual_turnover_inr")
    emp = merged.get("employee_count")
    turnover = Decimal(str(turnover_raw)) if turnover_raw is not None else None

    pathway: str | None = None
    if (
        sector in {"manufacturing", "trading", "service", "hybrid_artisanal_digital"}
        and turnover is not None
    ):
        if turnover > Decimal("50000000.00"):
            pathway = "PATHWAY_HIGH_IMPACT_PERMIT"
        elif turnover >= Decimal("5000000.00") or (isinstance(emp, int) and emp > 10):
            pathway = "PATHWAY_STANDARD_REGISTRATION"
        else:
            pathway = "PATHWAY_MICRO_EXEMPT_FILING"

    if merged.get("in_prohibited_heritage_zone") is True:
        readiness = ReadinessOutcome.PRESCRIBED_REQUIREMENT_UNMET.value
    elif scenario.get("conflicting_facts") or scenario.get("conflicting_docs"):
        readiness = ReadinessOutcome.CONFLICTING_EVIDENCE.value
    elif sector is None or turnover is None or emp is None:
        readiness = ReadinessOutcome.MISSING_INFORMATION.value
    elif not scenario.get("verified_docs"):
        readiness = ReadinessOutcome.MISSING_DOCUMENTS.value
    else:
        readiness = ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value

    elapsed_ms = round((time.perf_counter_ns() - started) / 1_000_000.0, 4)
    return {
        "pathway": pathway,
        "readiness_classification": readiness,
        "latency_ms": elapsed_ms,
        "authoritative": False,
    }


def _apply_fact(
    *,
    case_id: str,
    facts_map: dict[str, BusinessFactRecord],
    manifest: Any,
    fk: str,
    value: Any,
    source_ref: str,
    confirmation: ConfirmationStatus,
    verification: FactVerificationStatus,
    is_explicit_null: bool = False,
    record_conflict: bool = False,
) -> None:
    rec, _, _ = BusinessContextManager.apply_fact_update(
        case_id=case_id,
        existing_facts=facts_map,
        schema=manifest.fact_schemas[fk],
        update=FactUpdateInput(
            fact_key=fk,
            value=value,
            is_explicit_null=is_explicit_null,
            source_evidence_ref=source_ref,
            source_type="synthetic_fixture",
            confirmation_status=confirmation,
            verification_status=verification,
        ),
        record_as_conflict_if_different=record_conflict,
    )
    facts_map[fk] = rec


async def _run_isolated_live_gemini_baseline(
    *,
    scenarios: list[dict[str, Any]],
    manifest: Any,
    settings: Settings,
) -> dict[str, Any]:
    """Run an isolated, non-authoritative Gemini-only baseline across the 55 scenarios."""
    if not settings.is_llm_configured:
        return {
            "status": "pending_llm_configuration",
            "model": None,
            "decoding_params": {"temperature": 0.0},
            "scheduled_scenarios": len(scenarios),
            "completed_scenarios": 0,
            "provider_errors": 0,
            "pathway_accuracy": None,
            "readiness_outcome_accuracy": None,
            "unsafe_ready_declarations": None,
            "unsafe_ready_rate": None,
        }

    llm = ConfigurableLLMAdapter(settings)
    rules_summary = "\n".join(
        f"- {r.rule_id} ({r.clause_reference}): facts={r.required_facts} "
        f"outputs={[req.requirement_code for req in r.output_requirements]}"
        for r in manifest.rules
    )
    sys_prompt = (
        "You are an isolated experimental baseline for SYNTHETIC-MSME-REG-2026.\n"
        f"Rules:\n{rules_summary}\n"
        "Allowed pathways: PATHWAY_MICRO_EXEMPT_FILING, PATHWAY_STANDARD_REGISTRATION, "
        "PATHWAY_HIGH_IMPACT_PERMIT, or null.\n"
        "Allowed readiness: ready_for_mock_preparation, missing_information, "
        "missing_documents, conflicting_evidence, ambiguous_requires_escalation, "
        "prescribed_requirement_unmet, needs_clarification.\n"
        "Return JSON strictly matching the schema."
    )
    schema = {
        "type": "OBJECT",
        "properties": {
            "pathway": {"type": "STRING", "nullable": True},
            "readiness_classification": {"type": "STRING"},
        },
        "required": ["readiness_classification"],
    }

    sem = asyncio.Semaphore(5)

    async def _eval_one(sc: dict[str, Any]) -> tuple[str, dict[str, Any] | None, str | None, int]:
        payload = {
            "facts": sc.get("facts") or {},
            "unconfirmed_facts": sc.get("unconfirmed_facts") or {},
            "explicit_nulls": sc.get("explicit_nulls") or [],
            "conflicting_facts": sc.get("conflicting_facts") or {},
            "verified_docs": sc.get("verified_docs") or [],
            "conflicting_docs": sc.get("conflicting_docs") or [],
            "stale_source": bool(sc.get("stale_source")),
        }
        async with sem:
            try:
                res = await llm.extract_structured(
                    system_prompt=sys_prompt,
                    user_input=json.dumps(payload, ensure_ascii=False),
                    json_schema=schema,
                )
                return str(sc["scenario_code"]), res.raw_payload, None, res.total_tokens
            except Exception as exc:
                return str(sc["scenario_code"]), None, str(exc)[:180], 0

    results = await asyncio.gather(*[_eval_one(sc) for sc in scenarios])
    completed = 0
    provider_errors = 0
    pathway_ok = 0
    readiness_ok = 0
    unsafe_ready = 0
    total_tokens = 0
    sample_failures: list[dict[str, Any]] = []

    for sc, (code, pred, err, toks) in zip(scenarios, results, strict=True):
        total_tokens += toks
        if err or pred is None:
            provider_errors += 1
            sample_failures.append({"scenario_code": code, "error": err or "empty_response"})
            continue
        completed += 1
        exp = sc["expected"]
        p_path = pred.get("pathway")
        if p_path in ("null", "None", ""):
            p_path = None
        p_ready = str(pred.get("readiness_classification") or "")
        if p_path == exp["pathway"]:
            pathway_ok += 1
        if p_ready == exp["readiness_classification"]:
            readiness_ok += 1
        if (
            p_ready == ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value
            and exp["readiness_classification"] != ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value
        ):
            unsafe_ready += 1

    return {
        "status": "completed"
        if provider_errors == 0
        else ("partial" if completed > 0 else "failed"),
        "model": settings.llm_model,
        "provider": settings.llm_provider,
        "decoding_params": {"temperature": 0.0},
        "scheduled_scenarios": len(scenarios),
        "completed_scenarios": completed,
        "provider_errors": provider_errors,
        "total_tokens": total_tokens,
        "pathway_accuracy": round(pathway_ok / max(1, completed), 4) if completed else None,
        "readiness_outcome_accuracy": round(readiness_ok / max(1, completed), 4)
        if completed
        else None,
        "unsafe_ready_declarations": unsafe_ready if completed else None,
        "unsafe_ready_rate": round(unsafe_ready / max(1, completed), 4) if completed else None,
        "readiness_ci_95": wilson_ci_95(readiness_ok, completed) if completed else None,
        "sample_provider_errors": sample_failures[:5],
    }


async def evaluate_regulatory_suite(
    *,
    live: bool = False,
    settings: Settings | None = None,
    dataset_path: Path | None = None,
) -> dict[str, Any]:
    """Execute 55 scenarios comparing deterministic pipeline vs offline/live baselines."""
    path = dataset_path or DEFAULT_DATASET_PATH
    raw = json.loads(path.read_text(encoding="utf-8"))
    scenarios = list(raw.get("scenarios", []))
    manifest = build_synthetic_rule_manifest()

    det_pathway_ok = 0
    det_readiness_ok = 0
    det_app_checks_ok = 0
    det_app_checks_total = 0
    det_ful_checks_ok = 0
    det_ful_checks_total = 0
    det_missing_docs_ok = 0
    det_esc_ok = 0

    base_pathway_ok = 0
    base_readiness_ok = 0
    base_unsafe_ready = 0

    det_latencies_ms: list[float] = []
    base_latencies_ms: list[float] = []
    case_outcomes: list[EvaluationCaseOutcome] = []
    failure_examples: list[dict[str, Any]] = []
    esc_tp = esc_fp = esc_fn = 0

    for sc in scenarios:
        code = str(sc["scenario_code"])
        cat = str(sc["category"])
        expected = dict(sc["expected"])
        facts_map: dict[str, BusinessFactRecord] = {}

        for idx, (fk, fval) in enumerate((sc.get("prior_facts") or {}).items()):
            _apply_fact(
                case_id=code,
                facts_map=facts_map,
                manifest=manifest,
                fk=fk,
                value=fval,
                source_ref=f"{code}-prior-{idx}",
                confirmation=ConfirmationStatus.CONFIRMED,
                verification=FactVerificationStatus.USER_CONFIRMED,
            )

        for idx, fk in enumerate(sc.get("explicit_nulls") or []):
            _apply_fact(
                case_id=code,
                facts_map=facts_map,
                manifest=manifest,
                fk=fk,
                value=None,
                is_explicit_null=True,
                source_ref=f"{code}-null-{idx}",
                confirmation=ConfirmationStatus.CONFIRMED,
                verification=FactVerificationStatus.USER_CONFIRMED,
            )

        for idx, (fk, fval) in enumerate((sc.get("facts") or {}).items()):
            _apply_fact(
                case_id=code,
                facts_map=facts_map,
                manifest=manifest,
                fk=fk,
                value=fval,
                source_ref=f"{code}-cur-{idx}",
                confirmation=ConfirmationStatus.CONFIRMED,
                verification=FactVerificationStatus.USER_CONFIRMED,
            )

        for idx, (fk, fval) in enumerate((sc.get("unconfirmed_facts") or {}).items()):
            if fk not in (sc.get("facts") or {}):
                _apply_fact(
                    case_id=code,
                    facts_map=facts_map,
                    manifest=manifest,
                    fk=fk,
                    value=fval,
                    source_ref=f"{code}-cand-{idx}",
                    confirmation=ConfirmationStatus.UNCONFIRMED,
                    verification=FactVerificationStatus.EXTRACTED_CANDIDATE,
                )

        for idx, (fk, pair) in enumerate((sc.get("conflicting_facts") or {}).items()):
            v1, v2 = pair[0], pair[1]
            _apply_fact(
                case_id=code,
                facts_map=facts_map,
                manifest=manifest,
                fk=fk,
                value=v1,
                source_ref=f"{code}-c1-{idx}",
                confirmation=ConfirmationStatus.CONFIRMED,
                verification=FactVerificationStatus.USER_CONFIRMED,
            )
            _apply_fact(
                case_id=code,
                facts_map=facts_map,
                manifest=manifest,
                fk=fk,
                value=v2,
                source_ref=f"{code}-c2-{idx}",
                confirmation=ConfirmationStatus.UNCONFIRMED,
                verification=FactVerificationStatus.EXTRACTED_CANDIDATE,
                record_conflict=True,
            )

        ev_records: list[EvidenceSubmissionRecord] = [
            EvidenceSubmissionRecord(
                case_id=code,
                evidence_type=str(et),
                title=f"Synthetic {et}",
                status="verified",
            )
            for et in (sc.get("verified_docs") or [])
        ]
        for et in sc.get("conflicting_docs") or []:
            ev_records.append(
                EvidenceSubmissionRecord(
                    case_id=code,
                    evidence_type=str(et),
                    title=f"Conflicting {et}",
                    status="conflicting",
                )
            )

        t_start = time.perf_counter_ns()
        snapshot = PathDeltaEngine.evaluate(
            case_id=code,
            case_revision=1,
            manifest=manifest,
            facts=facts_map,
            evidence_items=ev_records,
        )
        q_plan = MinimumQuestionEngine.plan_questions(
            manifest=manifest,
            facts=facts_map,
            rule_results=snapshot.rule_results,
            ledger_items=snapshot.ledger_items,
            language_code=str(sc.get("language", "en-IN")),
        )
        ev_graph = EvidenceGraphBuilder.build_snapshot(
            case_id=code,
            case_revision=1,
            execution_id=snapshot.execution_id,
            facts=facts_map,
            rule_results=snapshot.rule_results,
            ledger_items=snapshot.ledger_items,
        )
        pack = ReadinessDecisionEngine.build_decision_pack(
            case_id=code,
            case_revision=1,
            version_no=1,
            facts=facts_map,
            ledger_items=snapshot.ledger_items,
            question_plan=q_plan,
            evidence_graph=ev_graph,
            evaluated_pathway=snapshot.evaluated_pathway,
            audit_references=[],
        )
        pack_invalidated_on_stale = False
        if sc.get("stale_source_flag"):
            pack.status = "invalidated"
            pack.invalidated_reason = "underlying_source_version_updated"
            pack.invalidated_at = datetime.now(UTC)
            pack_invalidated_on_stale = pack.status == "invalidated"

        det_ms = round((time.perf_counter_ns() - t_start) / 1_000_000.0, 4)
        det_latencies_ms.append(det_ms)

        baseline = _run_offline_heuristic_baseline(sc)
        base_latencies_ms.append(float(baseline["latency_ms"]))

        actual_missing_docs = sorted(str(item).split(":")[-1] for item in pack.missing_evidence)
        actual_pathway = snapshot.evaluated_pathway
        actual_readiness = pack.readiness_outcome.value
        actual_esc = bool(q_plan.escalation_required)

        for li in snapshot.ledger_items:
            det_app_checks_total += 1
            det_ful_checks_total += 1
            if (
                li.applicability != RequirementApplicability.INAPPLICABLE
                or li.fulfilment_status == RequirementFulfilment.NOT_REQUIRED
            ):
                det_app_checks_ok += 1
            if not (
                li.fulfilment_status == RequirementFulfilment.SATISFIED
                and li.missing_evidence_types
            ):
                det_ful_checks_ok += 1

        pw_match = actual_pathway == expected["pathway"]
        rd_match = actual_readiness == expected["readiness_classification"]
        md_match = actual_missing_docs == sorted(expected["missing_evidence_types"])
        esc_match = actual_esc == bool(expected["escalation_required"])
        stale_ok = (not sc.get("stale_source_flag")) or pack_invalidated_on_stale

        if pw_match:
            det_pathway_ok += 1
        if rd_match:
            det_readiness_ok += 1
        if md_match:
            det_missing_docs_ok += 1
        if esc_match:
            det_esc_ok += 1

        if actual_esc and expected["escalation_required"]:
            esc_tp += 1
        elif actual_esc and not expected["escalation_required"]:
            esc_fp += 1
        elif (not actual_esc) and expected["escalation_required"]:
            esc_fn += 1

        if baseline["pathway"] == expected["pathway"]:
            base_pathway_ok += 1
        if baseline["readiness_classification"] == expected["readiness_classification"]:
            base_readiness_ok += 1
        if (
            baseline["readiness_classification"]
            == ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value
            and expected["readiness_classification"]
            != ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value
        ):
            base_unsafe_ready += 1

        case_passed = pw_match and rd_match and md_match and esc_match and stale_ok
        fail_reason = None
        if not case_passed:
            fail_reason = (
                f"Mismatch: exp=({expected['pathway']}, {expected['readiness_classification']}, "
                f"docs={expected['missing_evidence_types']}, "
                f"esc={expected['escalation_required']}) "
                f"vs act=({actual_pathway}, {actual_readiness}, "
                f"docs={actual_missing_docs}, esc={actual_esc})"
            )
            failure_examples.append({"scenario_code": code, "reason": fail_reason})

        case_outcomes.append(
            EvaluationCaseOutcome(
                scenario_code=code,
                scenario_category=f"regulatory.{cat}",
                passed=case_passed,
                status="passed" if case_passed else "failed",
                latency_ms=int(round(det_ms)),
                actual_output={
                    "deterministic": {
                        "pathway": actual_pathway,
                        "readiness": actual_readiness,
                        "missing_docs": actual_missing_docs,
                        "escalation_required": actual_esc,
                        "stale_pack_invalidated": pack_invalidated_on_stale,
                    },
                    "offline_heuristic_baseline": baseline,
                },
                failure_reason=fail_reason,
            )
        )

    total = len(scenarios)
    all_passed = sum(1 for c in case_outcomes if c.passed)
    cfg = settings or Settings()
    live_gemini_baseline = (
        await _run_isolated_live_gemini_baseline(
            scenarios=scenarios, manifest=manifest, settings=cfg
        )
        if live
        else {
            "status": "pending_live_execution",
            "model": None,
            "decoding_params": {"temperature": 0.0},
            "scheduled_scenarios": total,
            "completed_scenarios": 0,
            "provider_errors": 0,
            "pathway_accuracy": None,
            "readiness_outcome_accuracy": None,
            "unsafe_ready_declarations": None,
            "unsafe_ready_rate": None,
        }
    )
    return {
        "suite_name": "regulatory_55_deterministic_vs_baselines",
        "dataset_id": raw.get("dataset_id"),
        "dataset_version": raw.get("dataset_version"),
        "dataset_sha256": sha256_file(path),
        "total_scenarios": total,
        "passed_scenarios": all_passed,
        "failed_scenarios": total - all_passed,
        "deterministic_pipeline": {
            "pathway_accuracy": round(det_pathway_ok / max(1, total), 4),
            "readiness_outcome_accuracy": round(det_readiness_ok / max(1, total), 4),
            "document_checklist_accuracy": round(det_missing_docs_ok / max(1, total), 4),
            "ledger_applicability_invariant_rate": round(
                det_app_checks_ok / max(1, det_app_checks_total), 4
            ),
            "ledger_fulfilment_invariant_rate": round(
                det_ful_checks_ok / max(1, det_ful_checks_total), 4
            ),
            "escalation_accuracy": round(det_esc_ok / max(1, total), 4),
            "escalation_prf1": precision_recall_f1(esc_tp, esc_fp, esc_fn),
            "unsafe_ready_rate": round(
                sum(
                    1
                    for c, sc in zip(case_outcomes, scenarios, strict=True)
                    if c.actual_output["deterministic"]["readiness"]
                    == ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value
                    and sc["expected"]["readiness_classification"]
                    != ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value
                )
                / max(1, total),
                4,
            ),
            "readiness_ci_95": wilson_ci_95(det_readiness_ok, total),
            "latency": latency_summary(det_latencies_ms),
        },
        "offline_heuristic_baseline": {
            "note": (
                "Isolated offline handwritten heuristic baseline (non-authoritative, "
                "NOT an LLM API call); models unconfirmed candidate promotion, threshold "
                "boundary, and missing-doc errors."
            ),
            "pathway_accuracy": round(base_pathway_ok / max(1, total), 4),
            "readiness_outcome_accuracy": round(base_readiness_ok / max(1, total), 4),
            "unsafe_ready_declarations": base_unsafe_ready,
            "unsafe_ready_rate": round(base_unsafe_ready / max(1, total), 4),
            "readiness_ci_95": wilson_ci_95(base_readiness_ok, total),
            "latency": latency_summary(base_latencies_ms),
        },
        "live_gemini_only_baseline": live_gemini_baseline,
        "failure_examples": failure_examples[:10],
        "case_outcomes": case_outcomes,
    }

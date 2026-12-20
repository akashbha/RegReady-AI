"""Phase 7 Suite: PathDelta Incremental vs Full Ruleset & Minimum Question Strategy."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from app.modules.business_context import (
    BusinessContextManager,
    BusinessFactRecord,
    ConfirmationStatus,
    FactUpdateInput,
    FactVerificationStatus,
)
from app.modules.evaluation_harness import EvaluationCaseOutcome
from app.modules.evaluation_harness.metrics_utils import latency_summary
from app.modules.evidence_graph import EvidenceGraphBuilder
from app.modules.minimum_question import MinimumQuestionEngine
from app.modules.path_delta import EvidenceSubmissionRecord, PathDeltaEngine
from app.modules.readiness_pack import ReadinessDecisionEngine
from app.modules.synthetic_journey import build_synthetic_rule_manifest


def _fixed_order_question_baseline(
    *,
    facts: dict[str, BusinessFactRecord],
    question_order: list[str],
) -> list[str]:
    """Fixed-order questionnaire asking all standard MSME fields regardless of applicability."""
    asked: list[str] = []
    for fk in question_order:
        rec = facts.get(fk)
        if rec is None or rec.current_version() is None:
            asked.append(fk)
    return asked


def _apply_facts(
    case_id: str,
    manifest: Any,
    updates: dict[str, Any],
    existing: dict[str, BusinessFactRecord] | None = None,
) -> dict[str, BusinessFactRecord]:
    fmap = dict(existing or {})
    for idx, (fk, val) in enumerate(updates.items()):
        rec, _, _ = BusinessContextManager.apply_fact_update(
            case_id=case_id,
            existing_facts=fmap,
            schema=manifest.fact_schemas[fk],
            update=FactUpdateInput(
                fact_key=fk,
                value=val,
                source_evidence_ref=f"{case_id}-{idx}-{fk}",
                source_type="synthetic_fixture",
                confirmation_status=ConfirmationStatus.CONFIRMED,
                verification_status=FactVerificationStatus.USER_CONFIRMED,
            ),
        )
        fmap[fk] = rec
    return fmap


def evaluate_pathdelta_and_minimum_question() -> dict[str, Any]:
    """Compare Full vs PathDelta incremental recomputation + MinimumQuestion vs fixed baseline."""
    manifest = build_synthetic_rule_manifest()
    total_rules_in_manifest = len(manifest.rules)

    base_facts = {
        "enterprise_sector": "manufacturing",
        "annual_turnover_inr": "4200000.00",
        "employee_count": 8,
        "premises_ownership_type": "owned",
        "in_prohibited_heritage_zone": False,
        "uses_hazardous_solvents": False,
    }

    transitions: list[dict[str, Any]] = [
        {
            "code": "PD-01",
            "cat": "single_correction_within_micro",
            "updates": {"annual_turnover_inr": "4500000.00"},
        },
        {
            "code": "PD-02",
            "cat": "single_boundary_micro_to_std",
            "updates": {"annual_turnover_inr": "5000000.01"},
        },
        {"code": "PD-03", "cat": "single_emp_boundary_cross", "updates": {"employee_count": 12}},
        {
            "code": "PD-04",
            "cat": "premises_leased_dependency",
            "updates": {"premises_ownership_type": "leased_industrial"},
        },
        {"code": "PD-05", "cat": "solvent_flag_flip", "updates": {"uses_hazardous_solvents": True}},
        {
            "code": "PD-06",
            "cat": "high_impact_crossing",
            "updates": {"annual_turnover_inr": "55000000.00"},
        },
        {
            "code": "PD-07",
            "cat": "multi_fact_downgrade",
            "updates": {
                "annual_turnover_inr": "3200000.00",
                "employee_count": 6,
                "uses_hazardous_solvents": False,
            },
        },
        {
            "code": "PD-08",
            "cat": "heritage_blocker_root",
            "updates": {
                "in_prohibited_heritage_zone": True,
                "premises_ownership_type": "residential_heritage_zone",
            },
        },
        {
            "code": "PD-09",
            "cat": "heritage_relocation_recovery",
            "updates": {"in_prohibited_heritage_zone": False, "premises_ownership_type": "owned"},
        },
        {
            "code": "PD-10",
            "cat": "sector_service_change",
            "updates": {"enterprise_sector": "service"},
        },
        {
            "code": "PD-11",
            "cat": "hybrid_ambiguity_trigger",
            "updates": {
                "enterprise_sector": "hybrid_artisanal_digital",
                "uses_automated_machinery": True,
            },
        },
        {
            "code": "PD-12",
            "cat": "evidence_only_update",
            "updates": {},
            "evidence": ["synthetic_identity_declaration", "synthetic_turnover_ledger"],
        },
    ]

    full_latencies_ms: list[float] = []
    inc_latencies_ms: list[float] = []
    rules_full_total = 0
    rules_inc_total = 0
    equiv_ok = 0
    invalidation_ok = 0
    case_outcomes: list[EvaluationCaseOutcome] = []

    for tr in transitions:
        cid = str(tr["code"])
        fmap = _apply_facts(cid, manifest, base_facts)
        init_ev = [
            EvidenceSubmissionRecord(
                case_id=cid,
                evidence_type="synthetic_identity_declaration",
                title="Init ID",
                status="verified",
            )
        ]
        prev_snap = PathDeltaEngine.evaluate(
            case_id=cid,
            case_revision=1,
            manifest=manifest,
            facts=fmap,
            evidence_items=init_ev,
        )
        prev_eg = EvidenceGraphBuilder.build_snapshot(
            case_id=cid,
            case_revision=1,
            execution_id=prev_snap.execution_id,
            facts=fmap,
            rule_results=prev_snap.rule_results,
            ledger_items=prev_snap.ledger_items,
        )
        prev_pack = ReadinessDecisionEngine.build_decision_pack(
            case_id=cid,
            case_revision=1,
            version_no=1,
            facts=fmap,
            ledger_items=prev_snap.ledger_items,
            question_plan=MinimumQuestionEngine.plan_questions(
                manifest=manifest,
                facts=fmap,
                rule_results=prev_snap.rule_results,
                ledger_items=prev_snap.ledger_items,
            ),
            evidence_graph=prev_eg,
            evaluated_pathway=prev_snap.evaluated_pathway,
            audit_references=[],
        )

        changed_keys = list((tr.get("updates") or {}).keys())
        fmap_after = _apply_facts(cid, manifest, dict(tr.get("updates") or {}), existing=fmap)
        updated_ev = list(init_ev)
        changed_ev_type: str | None = None
        if tr.get("evidence"):
            updated_ev = [
                EvidenceSubmissionRecord(
                    case_id=cid,
                    evidence_type=str(et),
                    title=f"Updated {et}",
                    status="verified",
                )
                for et in tr["evidence"]
            ]
            changed_ev_type = str(tr["evidence"][-1])

        # A: Full evaluation (trigger_fact_key=None, changed_evidence_type=None)
        t_full = time.perf_counter_ns()
        full_snap = PathDeltaEngine.evaluate(
            case_id=cid,
            case_revision=2,
            manifest=manifest,
            facts=fmap_after,
            evidence_items=updated_ev,
            previous_snapshot=prev_snap,
            trigger_reason="phase7_full",
        )
        full_ms = round((time.perf_counter_ns() - t_full) / 1_000_000.0, 4)
        full_latencies_ms.append(full_ms)
        rules_full_total += total_rules_in_manifest

        # B: Incremental PathDelta evaluation (union of affected rules for changed facts)
        t_inc = time.perf_counter_ns()
        affected_union: set[str] = set()
        for fk in changed_keys:
            affected_union.update(
                PathDeltaEngine.find_affected_rule_ids(manifest, trigger_fact_key=fk)
            )
        if changed_ev_type:
            affected_union.update(
                PathDeltaEngine.find_affected_rule_ids(
                    manifest, changed_evidence_type=changed_ev_type
                )
            )
        inc_snap = PathDeltaEngine.evaluate(
            case_id=cid,
            case_revision=2,
            manifest=manifest,
            facts=fmap_after,
            evidence_items=updated_ev,
            previous_snapshot=prev_snap,
            trigger_reason="phase7_incremental",
            trigger_fact_key=changed_keys[0] if len(changed_keys) == 1 else None,
            changed_rule_ids=affected_union or None,
            changed_evidence_type=changed_ev_type,
            active_pack_ids_to_invalidate=[prev_pack.pack_id],
        )
        if inc_snap.delta and prev_pack.pack_id in inc_snap.delta.invalidated_pack_ids:
            prev_pack.status = "invalidated"
            prev_pack.invalidated_at = datetime.now(UTC)
            prev_pack.invalidated_reason = "pathdelta_fact_or_evidence_changed"
        inc_ms = round((time.perf_counter_ns() - t_inc) / 1_000_000.0, 4)
        inc_latencies_ms.append(inc_ms)

        eval_count = len(affected_union) if affected_union else total_rules_in_manifest
        rules_inc_total += eval_count

        full_ledger = {
            x.requirement_code: (x.applicability.value, x.fulfilment_status.value)
            for x in full_snap.ledger_items
        }
        inc_ledger = {
            x.requirement_code: (x.applicability.value, x.fulfilment_status.value)
            for x in inc_snap.ledger_items
        }
        same_rules = {
            rid: (r.applicability_result.value, r.condition_result.value)
            for rid, r in full_snap.rule_results.items()
        } == {
            rid: (r.applicability_result.value, r.condition_result.value)
            for rid, r in inc_snap.rule_results.items()
        }
        equiv = (
            full_snap.evaluated_pathway == inc_snap.evaluated_pathway
            and full_ledger == inc_ledger
            and same_rules
        )
        inv_ok = prev_pack.status == "invalidated"
        if equiv:
            equiv_ok += 1
        if inv_ok:
            invalidation_ok += 1

        passed = equiv and inv_ok
        case_outcomes.append(
            EvaluationCaseOutcome(
                scenario_code=cid,
                scenario_category=f"pathdelta.{tr['cat']}",
                passed=passed,
                status="passed" if passed else "failed",
                latency_ms=int(round(inc_ms)),
                actual_output={
                    "full_rules_evaluated": total_rules_in_manifest,
                    "incremental_rules_evaluated": eval_count,
                    "outcome_equivalent": equiv,
                    "pack_invalidated": inv_ok,
                    "full_ms": full_ms,
                    "inc_ms": inc_ms,
                },
                failure_reason=None if passed else f"equiv={equiv}, pack_invalidated={inv_ok}",
            )
        )

    # Minimum Question Engine vs Fixed-Order Questionnaire Baseline
    mq_scenarios: list[dict[str, Any]] = [
        {"code": "MQ-01", "facts": {"enterprise_sector": "service"}},
        {
            "code": "MQ-02",
            "facts": {
                "enterprise_sector": "manufacturing",
                "in_prohibited_heritage_zone": True,
                "premises_ownership_type": "residential_heritage_zone",
            },
        },
        {
            "code": "MQ-03",
            "facts": {
                "enterprise_sector": "trading",
                "in_prohibited_heritage_zone": False,
                "premises_ownership_type": "owned",
            },
        },
        {
            "code": "MQ-04",
            "facts": {
                "enterprise_sector": "manufacturing",
                "in_prohibited_heritage_zone": False,
                "premises_ownership_type": "home_based",
                "annual_turnover_inr": "3000000.00",
            },
        },
        {
            "code": "MQ-05",
            "facts": {
                "enterprise_sector": "hybrid_artisanal_digital",
                "in_prohibited_heritage_zone": False,
                "premises_ownership_type": "owned",
                "uses_automated_machinery": True,
            },
        },
        {"code": "MQ-06", "facts": {}},
    ]
    all_fact_order = list(manifest.fact_schemas.keys())
    mq_total_asked = 0
    fixed_total_asked = 0
    irrelevant_avoided_total = 0
    esc_detected = 0

    for mq in mq_scenarios:
        fmap = _apply_facts(str(mq["code"]), manifest, dict(mq["facts"]))
        snap = PathDeltaEngine.evaluate(
            case_id=str(mq["code"]),
            case_revision=1,
            manifest=manifest,
            facts=fmap,
            evidence_items=[],
        )
        plan = MinimumQuestionEngine.plan_questions(
            manifest=manifest,
            facts=fmap,
            rule_results=snap.rule_results,
            ledger_items=snap.ledger_items,
        )
        fixed_q = _fixed_order_question_baseline(facts=fmap, question_order=all_fact_order)
        mq_count = len(plan.pending_questions)
        mq_total_asked += mq_count
        fixed_total_asked += len(fixed_q)
        irrelevant_avoided_total += max(0, len(fixed_q) - mq_count)
        if mq["code"] == "MQ-05" and plan.escalation_required:
            esc_detected += 1

        case_outcomes.append(
            EvaluationCaseOutcome(
                scenario_code=str(mq["code"]),
                scenario_category="minimum_question.strategy",
                passed=mq_count <= len(fixed_q),
                status="passed" if mq_count <= len(fixed_q) else "failed",
                latency_ms=0,
                actual_output={
                    "mq_questions_pending": mq_count,
                    "fixed_baseline_questions": len(fixed_q),
                    "excluded_inapplicable_facts": plan.excluded_inapplicable_facts,
                    "escalation_required": plan.escalation_required,
                },
            )
        )

    rule_reduction_pct = (
        round((rules_full_total - rules_inc_total) / float(rules_full_total) * 100.0, 2)
        if rules_full_total > 0
        else 0.0
    )
    return {
        "suite_name": "pathdelta_and_minimum_question_eval",
        "pathdelta": {
            "transition_cases": len(transitions),
            "outcome_equivalence_count": equiv_ok,
            "outcome_equivalence_rate": round(equiv_ok / max(1, len(transitions)), 4),
            "pack_invalidation_correct_count": invalidation_ok,
            "full_rules_evaluated_total": rules_full_total,
            "incremental_rules_evaluated_total": rules_inc_total,
            "unnecessary_rules_avoided": rules_full_total - rules_inc_total,
            "rule_reduction_pct": rule_reduction_pct,
            "full_latency": latency_summary(full_latencies_ms),
            "incremental_latency": latency_summary(inc_latencies_ms),
            "time_claim_caveat": (
                "Reports deterministic rule-evaluation count and CPU computation latency only; "
                "does not equate computation savings with measured end-user wall-clock time."
            ),
        },
        "minimum_question": {
            "cases_evaluated": len(mq_scenarios),
            "mq_total_questions_needed": mq_total_asked,
            "fixed_order_total_questions": fixed_total_asked,
            "irrelevant_questions_avoided": irrelevant_avoided_total,
            "question_reduction_pct": round(
                (fixed_total_asked - mq_total_asked) / max(1, fixed_total_asked) * 100.0, 2
            ),
            "ambiguity_escalation_detected": esc_detected == 1,
        },
        "case_outcomes": case_outcomes,
    }

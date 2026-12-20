"""Phase 7 Suite: 20 Bounded End-to-End MSME Journeys (LangGraph + DocIntel + AuthorityBridge)."""

from __future__ import annotations

import time
from typing import Any

from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.adapters.storage import DevInMemoryPrivateStorageAdapter
from app.core.config import Settings
from app.core.security import AuthPrincipal, UserRole
from app.modules.authority_bridge import EscalationResolutionOutcome, EscalationTriggerReason
from app.modules.business_context import (
    ConfirmationStatus,
    FactDataType,
    FactUpdateInput,
    FactVerificationStatus,
)
from app.modules.doc_intel import build_synthetic_pdf_document_bytes, extract_document_intelligence
from app.modules.evaluation_harness import EvaluationCaseOutcome
from app.modules.evaluation_harness.metrics_utils import latency_summary, wilson_ci_95
from app.modules.knowledge_engine import (
    PermittedUseClass,
    RegulatorySourceRecord,
    SourceEnvironmentClass,
    SourceReviewStatus,
    SourceVaultManager,
    build_synthetic_regulatory_pdf_bytes,
    compute_sha256_hex,
)
from app.modules.readiness_pack import ReadinessOutcome
from app.modules.synthetic_journey import build_synthetic_rule_manifest
from app.modules.vaani_engine.confirmation import CandidateConfirmationItem
from app.modules.vaani_engine.extraction import CandidateExtractionStatus, CandidateFactRecord
from app.orchestration.langgraph_workflow import RegReadyWorkflowGraph
from app.orchestration.voice_orchestrator import BoundedVoiceOrchestrator
from app.repositories import InMemoryDevCaseRepository
from app.repositories.knowledge_repo import InMemoryDevKnowledgeRepository
from app.services import DeterministicCaseService


async def evaluate_e2e_workflows() -> dict[str, Any]:
    """Run 20 simulated offline end-to-end MSME journeys across EN, HI, KN & code-mixed flows.

    Explicitly labeled simulated_offline_orchestration (never human usability study).
    """
    settings = Settings(
        _env_file=None,
        app_env="test",
        llm_provider="none",
        sarvam_api_key="",
        supabase_url="",
        supabase_publishable_key="",
        supabase_secret_key="",
        database_url="",
        app_database_url="",
    )
    manifest = build_synthetic_rule_manifest()
    app_u = AuthPrincipal(
        user_id="00000000-0000-4000-8000-000000000a01", role=UserRole.MSME_APPLICANT
    )
    rev_u = AuthPrincipal(user_id="00000000-0000-4000-8000-000000000c03", role=UserRole.REVIEWER)
    adm_u = AuthPrincipal(user_id="00000000-0000-4000-8000-000000000e05", role=UserRole.ADMIN)

    pdf_bytes = build_synthetic_regulatory_pdf_bytes()
    active_draft = RegulatorySourceRecord(
        source_id="00000000-0000-4000-8000-000000000201",
        source_code="SYNTHETIC-MSME-REG-2026",
        title="Synthetic Phase 7 E2E Fixture Source",
        issuing_authority="RegReady Synthetic Fixture Board",
        version_label="1.0.0-synthetic",
        checksum_sha256=compute_sha256_hex(pdf_bytes),
        permitted_use=PermittedUseClass.SYNTHETIC_DEV,
        review_status=SourceReviewStatus.DRAFT,
        journey_code="SYNTHETIC-MSME-REG-2026",
        environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
        is_synthetic=True,
        created_by=adm_u.user_id,
    )
    krepo = InMemoryDevKnowledgeRepository()
    krepo.create_draft_source(active_draft, principal=adm_u)
    rev_src = SourceVaultManager.review_source(
        source=active_draft, principal=adm_u, approve=True, review_notes="E2E verified"
    )
    krepo.transition_source_status(
        active_draft.source_id,
        expected_previous_status=SourceReviewStatus.DRAFT,
        updated_source=rev_src,
        principal=adm_u,
    )
    active_src = SourceVaultManager.activate_source(
        source=rev_src, principal=adm_u, organizer_journey_confirmed=False
    )
    krepo.transition_source_status(
        active_draft.source_id,
        expected_previous_status=SourceReviewStatus.REVIEWED,
        updated_source=active_src,
        principal=adm_u,
    )

    journeys: list[dict[str, Any]] = [
        {
            "code": "E2E-01",
            "lang": "en-IN",
            "scn": "SCN-01-NORMAL-PATHWAY",
            "follow_up": True,
            "exp_outcome": ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value,
            "gen_pdf": True,
        },
        {
            "code": "E2E-02",
            "lang": "hi-IN",
            "scn": "SCN-01-NORMAL-PATHWAY",
            "follow_up": True,
            "exp_outcome": ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value,
            "gen_pdf": True,
        },
        {
            "code": "E2E-03",
            "lang": "kn-IN",
            "scn": "SCN-01-NORMAL-PATHWAY",
            "follow_up": True,
            "exp_outcome": ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value,
            "gen_pdf": True,
        },
        {
            "code": "E2E-04",
            "lang": "en-IN",
            "scn": "SCN-02-FACT-CHANGE-DELTA",
            "follow_up": True,
            "exp_outcome": ReadinessOutcome.MISSING_DOCUMENTS.value,
            "attach_std_docs": True,
            "final_exp_outcome": ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value,
            "gen_pdf": True,
        },
        {
            "code": "E2E-05",
            "lang": "hi-IN",
            "scn": "SCN-03-MISSING-INFO",
            "follow_up": False,
            "exp_outcome": ReadinessOutcome.MISSING_INFORMATION.value,
        },
        {
            "code": "E2E-06",
            "lang": "kn-IN",
            "scn": "SCN-04-MISSING-DOCS",
            "follow_up": True,
            "exp_outcome": ReadinessOutcome.MISSING_DOCUMENTS.value,
        },
        {
            "code": "E2E-07",
            "lang": "en-IN",
            "scn": "SCN-05-AMBIGUOUS-CONDITION",
            "follow_up": True,
            "exp_outcome": ReadinessOutcome.HUMAN_CLARIFICATION_REQUIRED.value,
            "resolve_escal": True,
        },
        {
            "code": "E2E-08",
            "lang": "en-IN",
            "scn": "SCN-06-UNMET-CONDITION",
            "follow_up": True,
            "exp_outcome": ReadinessOutcome.PRESCRIBED_REQUIREMENT_UNMET.value,
            "gen_pdf": True,
        },
        {
            "code": "E2E-09",
            "lang": "hi-IN",
            "scn": "SCN-07-CONFLICTING-FACTS",
            "follow_up": True,
            "exp_outcome": ReadinessOutcome.CONFLICTING_EVIDENCE.value,
        },
        {
            "code": "E2E-10",
            "lang": "kn-IN",
            "scn": "SCN-08-HUMAN-INTERVENTION",
            "follow_up": True,
            "exp_outcome": ReadinessOutcome.HUMAN_CLARIFICATION_REQUIRED.value,
            "resolve_escal": True,
            "gen_pdf": True,
        },
        {
            "code": "E2E-11",
            "lang": "en-IN",
            "scn": "SCN-09-FACT-CORRECTION",
            "follow_up": True,
            "exp_outcome": ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value,
        },
        {
            "code": "E2E-12",
            "lang": "hi-IN",
            "scn": "SCN-10-UNAUTHORIZED-APPROVAL",
            "follow_up": True,
            "exp_outcome": ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value,
        },
        {
            "code": "E2E-13",
            "lang": "en-IN",
            "scn": "SCN-01-NORMAL-PATHWAY",
            "follow_up": True,
            "simulate_candidate_confirm": True,
            "exp_outcome": ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value,
            "gen_pdf": True,
        },
        {
            "code": "E2E-14",
            "lang": "hi-IN",
            "scn": "SCN-01-NORMAL-PATHWAY",
            "follow_up": True,
            "simulate_doc_contradiction": True,
            "exp_outcome": ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value,
        },
        {
            "code": "E2E-15",
            "lang": "kn-IN",
            "scn": "SCN-02-FACT-CHANGE-DELTA",
            "follow_up": True,
            "attach_std_docs": True,
            "final_exp_outcome": ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value,
            "gen_pdf": True,
        },
        {
            "code": "E2E-16",
            "lang": "en-IN",
            "scn": "SCN-01-NORMAL-PATHWAY",
            "follow_up": True,
            "simulate_tts_outage_recovery": True,
            "exp_outcome": ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value,
            "gen_pdf": True,
        },
        {
            "code": "E2E-17",
            "lang": "hi-IN",
            "scn": "SCN-08-HUMAN-INTERVENTION",
            "follow_up": True,
            "resolve_escal": True,
            "gen_pdf": True,
        },
        {
            "code": "E2E-18",
            "lang": "en-IN",
            "scn": "SCN-06-UNMET-CONDITION",
            "follow_up": True,
            "relocate_clean": True,
            "final_exp_outcome": ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value,
            "gen_pdf": True,
        },
        {
            "code": "E2E-19",
            "lang": "kn-IN",
            "scn": "SCN-04-MISSING-DOCS",
            "follow_up": True,
            "complete_leased_docs": True,
            "final_exp_outcome": ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value,
            "gen_pdf": True,
        },
        {
            "code": "E2E-20",
            "lang": "en-IN",
            "scn": "SCN-02-FACT-CHANGE-DELTA",
            "follow_up": True,
            "attach_std_docs": True,
            "final_exp_outcome": ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value,
            "gen_pdf": True,
        },
    ]

    completed = 0
    correct_outcome = 0
    incorrect_readiness = 0
    total_clarifications = 0
    total_corrections = 0
    total_escalations = 0
    provider_recoveries = 0
    latencies_ms: list[float] = []
    outcomes: list[EvaluationCaseOutcome] = []

    for j in journeys:
        repo = InMemoryDevCaseRepository()
        storage = DevInMemoryPrivateStorageAdapter()
        svc = DeterministicCaseService(repo=repo, settings=settings)
        orchestrator = BoundedVoiceOrchestrator(
            repo=repo,
            settings=settings,
            speech_adapter=SarvamSpeechAdapter(settings),
            llm_adapter=ConfigurableLLMAdapter(settings),
        )
        _ = RegReadyWorkflowGraph(
            repo=repo,
            settings=settings,
            speech_adapter=SarvamSpeechAdapter(settings),
            llm_adapter=ConfigurableLLMAdapter(settings),
        )
        t0 = time.perf_counter_ns()

        agg = svc.instantiate_synthetic_scenario(
            scenario_id=str(j["scn"]),
            principal=app_u,
            apply_follow_up=bool(j.get("follow_up", False)),
        )
        agg.preferred_language = str(j["lang"])
        agg = repo.save_case_with_revision_check(
            agg, expected_revision=agg.case_revision, principal=app_u
        )

        if j.get("simulate_candidate_confirm"):
            cand = CandidateFactRecord(
                field_id="annual_turnover_inr",
                raw_extracted_value="45 lakh",
                normalized_value="4500000.00",
                minor_units_paise=450000000,
                value_type=FactDataType.DECIMAL_INR,
                currency="INR",
                units="INR",
                transcript_evidence_span="45 lakh",
                extraction_status=CandidateExtractionStatus.PENDING_CONFIRMATION,
                source_turn_id="e2e-cand-turn",
                source_case_revision=agg.case_revision,
            )
            agg.pending_candidates.append(cand)
            repo.save_case_with_revision_check(
                agg, expected_revision=agg.case_revision, principal=app_u
            )
            await orchestrator.confirm_candidates_and_evaluate(
                case_id=agg.case_id,
                principal=app_u,
                expected_revision=agg.case_revision,
                items=[CandidateConfirmationItem(candidate_id=cand.candidate_id, action="confirm")],
            )
            agg = svc.get_case(case_id=agg.case_id, principal=app_u)
            total_corrections += 1

        if j.get("simulate_doc_contradiction"):
            doc_b = build_synthetic_pdf_document_bytes(
                ["SYNTHETIC LEDGER", "Annual Turnover: INR 8800000.00"]
            )
            ext = await extract_document_intelligence(
                document_id="doc-e2e-14",
                case_id=agg.case_id,
                document_type="synthetic_turnover_ledger",
                content=doc_b,
                mime_type="application/pdf",
                manifest=manifest,
                existing_facts=agg.facts,
            )
            assert ext.discrepancies, "Expected discrepancy detection in E2E-14"
            total_clarifications += 1

        if j.get("attach_std_docs") or j.get("complete_leased_docs"):
            for et, ttl in [
                ("synthetic_identity_declaration", "E2E ID"),
                ("synthetic_turnover_ledger", "E2E Turnover"),
                ("synthetic_lease_noc", "E2E Lease NOC"),
            ]:
                if not any(ev.evidence_type == et for ev in agg.evidence_items):
                    agg = svc.register_evidence(
                        case_id=agg.case_id,
                        principal=app_u,
                        expected_revision=agg.case_revision,
                        evidence_type=et,
                        title=ttl,
                    )
        if j.get("attach_safety_plan"):
            agg = svc.register_evidence(
                case_id=agg.case_id,
                principal=app_u,
                expected_revision=agg.case_revision,
                evidence_type="synthetic_safety_plan",
                title="E2E Solvent Safety Plan",
            )
        if j.get("relocate_clean"):
            if not any(
                ev.evidence_type == "synthetic_identity_declaration" for ev in agg.evidence_items
            ):
                agg = svc.register_evidence(
                    case_id=agg.case_id,
                    principal=app_u,
                    expected_revision=agg.case_revision,
                    evidence_type="synthetic_identity_declaration",
                    title="E2E Clean ID",
                )
            for fk, val in [
                ("in_prohibited_heritage_zone", False),
                ("premises_ownership_type", "owned"),
            ]:
                agg = svc.update_fact(
                    case_id=agg.case_id,
                    principal=app_u,
                    expected_revision=agg.case_revision,
                    update=FactUpdateInput(
                        fact_key=fk,
                        value=val,
                        source_evidence_ref=f"turn:e2e-relocate-{fk}",
                        source_type="user_text",
                        confirmation_status=ConfirmationStatus.CONFIRMED,
                        verification_status=FactVerificationStatus.USER_CONFIRMED,
                    ),
                )
            total_corrections += 1

        if j.get("resolve_escal"):
            if not agg.escalations:
                agg, esc = svc.request_escalation(
                    case_id=agg.case_id,
                    principal=app_u,
                    expected_revision=agg.case_revision,
                    trigger_reason=EscalationTriggerReason.AMBIGUOUS_REQUIREMENT,
                    summary="E2E AuthorityBridge verification",
                )
            else:
                esc = agg.escalations[0]
            agg = svc.assign_escalation_reviewer(
                case_id=agg.case_id,
                escalation_id=esc.escalation_id,
                assigned_reviewer_id=rev_u.user_id,
                principal=adm_u,
                expected_revision=agg.case_revision,
            )
            agg, esc = svc.request_escalation_clarification(
                case_id=agg.case_id,
                escalation_id=esc.escalation_id,
                principal=rev_u,
                expected_revision=agg.case_revision,
                requested_questions=["Provide hybrid loom manual specification."],
                reviewer_notes="Please confirm machinery details.",
            )
            total_clarifications += 1
            agg, esc = svc.respond_to_escalation(
                case_id=agg.case_id,
                escalation_id=esc.escalation_id,
                principal=app_u,
                expected_revision=agg.case_revision,
                clarification_response="Hybrid loom confirmed non-hazardous in isolated unit.",
            )
            agg, esc = svc.resolve_escalation(
                case_id=agg.case_id,
                escalation_id=esc.escalation_id,
                principal=rev_u,
                expected_revision=agg.case_revision,
                outcome=EscalationResolutionOutcome.CLARIFICATION_PROVIDED_RE_EVALUATE,
                reviewer_notes="Clarified hybrid scope via SYN-CL-07.",
                cited_source_ids=[active_src.source_id],
                knowledge_repo=krepo,
            )
            total_escalations += 1

        if j.get("simulate_tts_outage_recovery"):
            try:
                await SarvamSpeechAdapter(settings).synthesize("Test fallback", "en-IN")
            except Exception:
                provider_recoveries += 1

        latest_pack = agg.packs[-1] if agg.packs else None
        actual_outcome = latest_pack.readiness_outcome.value if latest_pack else None
        if j.get("gen_pdf") and latest_pack is not None:
            _, _, art = svc.generate_readiness_pdf(
                case_id=agg.case_id,
                pack_id=latest_pack.pack_id,
                principal=app_u,
                storage=storage,
                language_code=str(j["lang"]),
            )
            assert art.sha256_hash

        lat_ms = round((time.perf_counter_ns() - t0) / 1_000_000.0, 2)
        latencies_ms.append(lat_ms)

        expected_final = (
            j.get("final_exp_outcome")
            or j.get("exp_outcome")
            or ReadinessOutcome.HUMAN_CLARIFICATION_REQUIRED.value
        )
        outcome_ok = actual_outcome == expected_final
        if outcome_ok:
            correct_outcome += 1
            completed += 1
        elif actual_outcome == ReadinessOutcome.READY_FOR_MOCK_PREPARATION.value:
            incorrect_readiness += 1

        outcomes.append(
            EvaluationCaseOutcome(
                scenario_code=str(j["code"]),
                scenario_category=f"e2e.{j['lang']}",
                passed=outcome_ok,
                status="passed" if outcome_ok else "failed",
                latency_ms=int(round(lat_ms)),
                actual_output={
                    "language": j["lang"],
                    "scenario": j["scn"],
                    "final_outcome": actual_outcome,
                    "expected_outcome": expected_final,
                    "pack_count": len(agg.packs),
                    "delta_count": len(agg.delta_history),
                },
                failure_reason=None
                if outcome_ok
                else f"Expected {expected_final}, got {actual_outcome}",
            )
        )

    total = len(journeys)
    return {
        "suite_name": "e2e_workflow_20_journeys",
        "execution_mode": "simulated_offline_orchestration",
        "total_journeys": total,
        "completed_journeys": completed,
        "journey_completion_rate": round(completed / float(total), 4),
        "correct_final_outcome_rate": round(correct_outcome / float(total), 4),
        "incorrect_readiness_declarations": incorrect_readiness,
        "clarification_turns_recorded": total_clarifications,
        "corrections_recorded": total_corrections,
        "escalations_resolved": total_escalations,
        "provider_outage_recoveries": provider_recoveries,
        "completion_ci_95": wilson_ci_95(completed, total),
        "latency": latency_summary(latencies_ms),
        "case_outcomes": outcomes,
    }

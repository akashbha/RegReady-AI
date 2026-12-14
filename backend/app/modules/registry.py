"""Authoritative catalog of the 10 RegReady AI core modules and current states."""

from pydantic import BaseModel


class ModuleStatusEntry(BaseModel):
    """Module implementation status metadata."""

    module_id: str
    name: str
    package: str
    phase1_state: str
    current_state: str
    target_phase: str
    responsibility: str


CORE_MODULES_CATALOG: tuple[ModuleStatusEntry, ...] = (
    ModuleStatusEntry(
        module_id="MOD-01",
        name="VaaniEngine",
        package="app.modules.vaani_engine",
        phase1_state="contract_ready",
        current_state="phase3_implemented",
        target_phase="Phase 3",
        responsibility="Multilingual voice capture, Sarvam STT/TTS, transcript edit, confirmation.",
    ),
    ModuleStatusEntry(
        module_id="MOD-02",
        name="Business Context Manager",
        package="app.modules.business_context",
        phase1_state="contract_ready",
        current_state="phase2_implemented",
        target_phase="Phase 2",
        responsibility="Versioned business facts, verification status, contradiction management.",
    ),
    ModuleStatusEntry(
        module_id="MOD-03",
        name="Minimum Question Engine",
        package="app.modules.minimum_question",
        phase1_state="contract_ready",
        current_state="phase2_implemented",
        target_phase="Phase 2",
        responsibility=(
            "Identify minimal unanswered decision-critical facts from rule dependencies."
        ),
    ),
    ModuleStatusEntry(
        module_id="MOD-04",
        name="Knowledge Engine",
        package="app.modules.knowledge_engine",
        phase1_state="contract_ready",
        current_state="phase4_implemented",
        target_phase="Phase 4",
        responsibility="Official-source ingestion, clause chunking, hybrid retrieval, citations.",
    ),
    ModuleStatusEntry(
        module_id="MOD-05",
        name="PathDelta Engine",
        package="app.modules.path_delta",
        phase1_state="contract_ready",
        current_state="phase2_implemented",
        target_phase="Phase 2",
        responsibility="Dependency evaluation, pathway diffs, invalidation of stale drafts.",
    ),
    ModuleStatusEntry(
        module_id="MOD-06",
        name="EvidenceGraph",
        package="app.modules.evidence_graph",
        phase1_state="contract_ready",
        current_state="phase2_implemented",
        target_phase="Phase 2",
        responsibility="Traceability graph connecting facts, documents, clauses, and rules.",
    ),
    ModuleStatusEntry(
        module_id="MOD-07",
        name="Regulatory State Ledger",
        package="app.modules.regulatory_ledger",
        phase1_state="contract_ready",
        current_state="phase2_implemented",
        target_phase="Phase 2",
        responsibility="Separate applicability vs. fulfilment tracking for every requirement.",
    ),
    ModuleStatusEntry(
        module_id="MOD-08",
        name="AuthorityBridge",
        package="app.modules.authority_bridge",
        phase1_state="contract_ready",
        current_state="phase2_triggers_ready",
        target_phase="Phase 6",
        responsibility="Clarification, bounded refusal, and structured human escalation.",
    ),
    ModuleStatusEntry(
        module_id="MOD-09",
        name="Readiness Pack",
        package="app.modules.readiness_pack",
        phase1_state="contract_ready",
        current_state="phase2_decision_pack_ready",
        target_phase="Phase 2 / Phase 5 PDF",
        responsibility="Structured readiness decision pack and watermarked mock dossiers.",
    ),
    ModuleStatusEntry(
        module_id="MOD-10",
        name="Evaluation Harness",
        package="app.modules.evaluation_harness",
        phase1_state="contract_ready",
        current_state="contract_ready",
        target_phase="Phase 7",
        responsibility="Real benchmark execution, adversarial stress tests, observed metrics.",
    ),
)

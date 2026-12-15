"""PathDelta Engine: dependency-aware deterministic rule evaluation, diffs, and invalidation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from app.core.config import Settings
from app.modules.business_context import BusinessFactRecord
from app.modules.regulatory_ledger import (
    LedgerRequirementState,
    RequirementApplicability,
    RequirementFulfilment,
)
from app.modules.rules_engine import (
    DeterministicRule,
    LogicalValue,
    RuleEvaluationResult,
    RuleManifest,
    collect_condition_fact_keys,
    evaluate_rule,
    validate_rule_manifest,
)


class EvidenceSubmissionRecord(BaseModel):
    """Registered supporting evidence item (synthetic/test document metadata in Phase 2)."""

    evidence_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    case_id: str
    evidence_type: str
    title: str
    status: str = Field(default="verified", pattern="^(verified|conflicting|rejected)$")
    storage_document_id: str | None = None
    sha256_hash: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RequirementDiffType(StrEnum):
    """Types of change tracked across consecutive pathway evaluations."""

    ADDED = "added"
    REMOVED = "removed"
    APPLICABILITY_CHANGED = "applicability_changed"
    FULFILMENT_CHANGED = "fulfilment_changed"


class RequirementDiffItem(BaseModel):
    """Single requirement status change between two deterministic rule executions."""

    requirement_code: str
    title: str = ""
    change_type: str = Field(pattern="^(added|removed|applicability_changed|fulfilment_changed)$")
    previous_state: str | None = None
    new_state: str | None = None


class PathDeltaSummary(BaseModel):
    """Before-and-after decision diff plus affected rule subgraph and invalidated drafts."""

    delta_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    previous_execution_id: str | None = None
    current_execution_id: str = ""
    trigger_reason: str = ""
    trigger_fact_key: str = ""
    trigger_version_id: str | None = None
    previous_pathway: str | None = None
    new_pathway: str | None = None
    pathway_changed: bool = False
    affected_rule_ids: list[str] = Field(default_factory=list)
    preserved_rule_ids: list[str] = Field(default_factory=list)
    changes: list[RequirementDiffItem] = Field(default_factory=list)
    invalidated_pack_ids: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class EvaluationSnapshot(BaseModel):
    """Complete deterministic output from one PathDelta evaluation pass."""

    execution_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    case_id: str
    case_revision: int
    ruleset_id: str
    ruleset_version: str
    evaluation_mode: str = Field(pattern="^(full|incremental)$")
    evaluated_pathway: str | None = None
    rule_results: dict[str, RuleEvaluationResult]
    ledger_items: list[LedgerRequirementState]
    delta: PathDeltaSummary | None = None
    executed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


def _map_rule_to_ledger(
    *,
    rule: DeterministicRule,
    rule_res: RuleEvaluationResult,
    case_revision: int,
    evidence_items: list[EvidenceSubmissionRecord],
) -> tuple[list[LedgerRequirementState], str | None]:
    """Deterministically translate one RuleEvaluationResult + evidence into ledger items."""
    items: list[LedgerRequirementState] = []
    granted_pathway: str | None = None

    ev_by_type: dict[str, list[EvidenceSubmissionRecord]] = {}
    for ev in evidence_items:
        ev_by_type.setdefault(ev.evidence_type, []).append(ev)

    for req in rule.output_requirements:
        # Check evidence completeness & conflicts for this requirement
        matching_refs: list[str] = []
        missing_types: list[str] = []
        conflicting_ev = False

        for req_ev_type in req.required_evidence_types:
            recs = ev_by_type.get(req_ev_type, [])
            active_verified = [r for r in recs if r.status == "verified"]
            active_conflict = [r for r in recs if r.status == "conflicting"]
            if active_conflict:
                conflicting_ev = True
                matching_refs.extend([r.evidence_id for r in active_conflict])
            elif active_verified:
                matching_refs.extend([r.evidence_id for r in active_verified])
            else:
                missing_types.append(req_ev_type)

        # Case 1: Upstream dependency or rule itself is inapplicable / false applicability
        if rule_res.applicability_result == LogicalValue.FALSE:
            items.append(
                LedgerRequirementState(
                    requirement_code=req.requirement_code,
                    rule_id=rule.rule_id,
                    rule_version=rule.rule_version,
                    title=req.title,
                    mandatory=req.mandatory,
                    applicability=RequirementApplicability.INAPPLICABLE,
                    fulfilment_status=RequirementFulfilment.NOT_REQUIRED,
                    depends_on_facts=list(rule.required_facts),
                    required_evidence_types=list(req.required_evidence_types),
                    citation_clause_refs=[rule.clause_reference],
                    source_reference=rule.source_reference,
                    clause_reference=rule.clause_reference,
                    case_revision=case_revision,
                    is_ambiguous=False,
                    rationale=rule_res.explanation,
                )
            )
            continue

        # Case 2: Conflict on applicability or rule inputs
        if (
            rule_res.applicability_result == LogicalValue.CONFLICT
            or rule_res.condition_result == LogicalValue.CONFLICT
        ):
            app_state = (
                RequirementApplicability.APPLICABLE
                if rule_res.applicability_result == LogicalValue.TRUE and req.disqualifying_if_false
                else RequirementApplicability.UNRESOLVED
            )
            items.append(
                LedgerRequirementState(
                    requirement_code=req.requirement_code,
                    rule_id=rule.rule_id,
                    rule_version=rule.rule_version,
                    title=req.title,
                    mandatory=req.mandatory,
                    applicability=app_state,
                    fulfilment_status=RequirementFulfilment.CONFLICTING,
                    depends_on_facts=list(rule.required_facts),
                    required_evidence_types=list(req.required_evidence_types),
                    evidence_references=matching_refs,
                    missing_evidence_types=missing_types,
                    citation_clause_refs=[rule.clause_reference],
                    source_reference=rule.source_reference,
                    clause_reference=rule.clause_reference,
                    case_revision=case_revision,
                    is_ambiguous=req.is_ambiguous_clause,
                    rationale=(
                        f"Conflicting facts detected ({', '.join(rule_res.conflicting_facts)}). "
                        + rule_res.explanation
                    ),
                )
            )
            continue

        # Case 3: Ambiguous regulatory clause where factual answers cannot resolve interpretation
        if req.is_ambiguous_clause:
            if (
                not rule_res.missing_facts
                and not rule_res.unconfirmed_facts
                and rule_res.condition_result != LogicalValue.FALSE
            ):
                items.append(
                    LedgerRequirementState(
                        requirement_code=req.requirement_code,
                        rule_id=rule.rule_id,
                        rule_version=rule.rule_version,
                        title=req.title,
                        mandatory=req.mandatory,
                        applicability=RequirementApplicability.UNRESOLVED,
                        fulfilment_status=RequirementFulfilment.NOT_ASSESSED,
                        depends_on_facts=list(rule.required_facts),
                        required_evidence_types=list(req.required_evidence_types),
                        evidence_references=matching_refs,
                        missing_evidence_types=missing_types,
                        citation_clause_refs=[rule.clause_reference],
                        source_reference=rule.source_reference,
                        clause_reference=rule.clause_reference,
                        case_revision=case_revision,
                        is_ambiguous=True,
                        rationale=req.ambiguity_note
                        or "Ambiguous clause requires human reviewer interpretation.",
                    )
                )
                continue
            if rule_res.condition_result == LogicalValue.FALSE:
                items.append(
                    LedgerRequirementState(
                        requirement_code=req.requirement_code,
                        rule_id=rule.rule_id,
                        rule_version=rule.rule_version,
                        title=req.title,
                        mandatory=req.mandatory,
                        applicability=RequirementApplicability.INAPPLICABLE,
                        fulfilment_status=RequirementFulfilment.NOT_REQUIRED,
                        depends_on_facts=list(rule.required_facts),
                        required_evidence_types=list(req.required_evidence_types),
                        citation_clause_refs=[rule.clause_reference],
                        source_reference=rule.source_reference,
                        clause_reference=rule.clause_reference,
                        case_revision=case_revision,
                        is_ambiguous=False,
                        rationale="Ambiguous clause condition does not trigger for this business.",
                    )
                )
                continue

        # Case 4: Prescribed prerequisite rule (applicability=TRUE, condition FALSE => UNMET)
        if req.disqualifying_if_false:
            if rule_res.applicability_result == LogicalValue.UNKNOWN:
                items.append(
                    LedgerRequirementState(
                        requirement_code=req.requirement_code,
                        rule_id=rule.rule_id,
                        rule_version=rule.rule_version,
                        title=req.title,
                        mandatory=req.mandatory,
                        applicability=RequirementApplicability.UNRESOLVED,
                        fulfilment_status=RequirementFulfilment.NOT_ASSESSED,
                        depends_on_facts=list(rule.required_facts),
                        required_evidence_types=list(req.required_evidence_types),
                        citation_clause_refs=[rule.clause_reference],
                        source_reference=rule.source_reference,
                        clause_reference=rule.clause_reference,
                        case_revision=case_revision,
                        rationale="Prerequisite applicability awaits upstream or fact resolution.",
                    )
                )
                continue

            if rule_res.condition_result == LogicalValue.FALSE:
                items.append(
                    LedgerRequirementState(
                        requirement_code=req.requirement_code,
                        rule_id=rule.rule_id,
                        rule_version=rule.rule_version,
                        title=req.title,
                        mandatory=req.mandatory,
                        applicability=RequirementApplicability.APPLICABLE,
                        fulfilment_status=RequirementFulfilment.UNMET,
                        depends_on_facts=list(rule.required_facts),
                        required_evidence_types=list(req.required_evidence_types),
                        evidence_references=matching_refs,
                        missing_evidence_types=missing_types,
                        citation_clause_refs=[rule.clause_reference],
                        source_reference=rule.source_reference,
                        clause_reference=rule.clause_reference,
                        case_revision=case_revision,
                        rationale=(
                            f"Prescribed prerequisite condition unmet under "
                            f"{rule.clause_reference}."
                        ),
                    )
                )
                continue

            if rule_res.condition_result == LogicalValue.UNKNOWN:
                items.append(
                    LedgerRequirementState(
                        requirement_code=req.requirement_code,
                        rule_id=rule.rule_id,
                        rule_version=rule.rule_version,
                        title=req.title,
                        mandatory=req.mandatory,
                        applicability=RequirementApplicability.APPLICABLE,
                        fulfilment_status=RequirementFulfilment.NOT_ASSESSED,
                        depends_on_facts=list(rule.required_facts),
                        required_evidence_types=list(req.required_evidence_types),
                        citation_clause_refs=[rule.clause_reference],
                        source_reference=rule.source_reference,
                        clause_reference=rule.clause_reference,
                        case_revision=case_revision,
                        rationale="Prerequisite condition awaits confirmed business facts.",
                    )
                )
                continue

            # Prerequisite TRUE -> check required evidence
            fulfilment = (
                RequirementFulfilment.CONFLICTING
                if conflicting_ev
                else (
                    RequirementFulfilment.MISSING
                    if missing_types
                    else RequirementFulfilment.SATISFIED
                )
            )
            if fulfilment == RequirementFulfilment.SATISFIED and req.pathway_grant:
                granted_pathway = req.pathway_grant
            items.append(
                LedgerRequirementState(
                    requirement_code=req.requirement_code,
                    rule_id=rule.rule_id,
                    rule_version=rule.rule_version,
                    title=req.title,
                    mandatory=req.mandatory,
                    applicability=RequirementApplicability.APPLICABLE,
                    fulfilment_status=fulfilment,
                    depends_on_facts=list(rule.required_facts),
                    required_evidence_types=list(req.required_evidence_types),
                    evidence_references=matching_refs,
                    missing_evidence_types=missing_types,
                    citation_clause_refs=[rule.clause_reference],
                    source_reference=rule.source_reference,
                    clause_reference=rule.clause_reference,
                    case_revision=case_revision,
                    rationale=(
                        "Prerequisite met and supporting evidence verified."
                        if fulfilment == RequirementFulfilment.SATISFIED
                        else "Prerequisite met; supporting evidence pending or conflicting."
                    ),
                )
            )
            continue

        # Case 5: Standard pathway / conditional requirement
        if rule_res.applicability_result == LogicalValue.UNKNOWN:
            items.append(
                LedgerRequirementState(
                    requirement_code=req.requirement_code,
                    rule_id=rule.rule_id,
                    rule_version=rule.rule_version,
                    title=req.title,
                    mandatory=req.mandatory,
                    applicability=RequirementApplicability.UNRESOLVED,
                    fulfilment_status=RequirementFulfilment.NOT_ASSESSED,
                    depends_on_facts=list(rule.required_facts),
                    required_evidence_types=list(req.required_evidence_types),
                    citation_clause_refs=[rule.clause_reference],
                    source_reference=rule.source_reference,
                    clause_reference=rule.clause_reference,
                    case_revision=case_revision,
                    is_ambiguous=req.is_ambiguous_clause,
                    rationale=(
                        "Requirement applicability depends on unresolved upstream conditions."
                    ),
                )
            )
            continue

        if rule_res.condition_result == LogicalValue.FALSE:
            items.append(
                LedgerRequirementState(
                    requirement_code=req.requirement_code,
                    rule_id=rule.rule_id,
                    rule_version=rule.rule_version,
                    title=req.title,
                    mandatory=req.mandatory,
                    applicability=RequirementApplicability.INAPPLICABLE,
                    fulfilment_status=RequirementFulfilment.NOT_REQUIRED,
                    depends_on_facts=list(rule.required_facts),
                    required_evidence_types=list(req.required_evidence_types),
                    citation_clause_refs=[rule.clause_reference],
                    source_reference=rule.source_reference,
                    clause_reference=rule.clause_reference,
                    case_revision=case_revision,
                    rationale="Condition evaluated false; requirement not applicable.",
                )
            )
            continue

        if rule_res.condition_result == LogicalValue.UNKNOWN:
            items.append(
                LedgerRequirementState(
                    requirement_code=req.requirement_code,
                    rule_id=rule.rule_id,
                    rule_version=rule.rule_version,
                    title=req.title,
                    mandatory=req.mandatory,
                    applicability=RequirementApplicability.CONDITIONAL,
                    fulfilment_status=RequirementFulfilment.NOT_ASSESSED,
                    depends_on_facts=list(rule.required_facts),
                    required_evidence_types=list(req.required_evidence_types),
                    citation_clause_refs=[rule.clause_reference],
                    source_reference=rule.source_reference,
                    clause_reference=rule.clause_reference,
                    case_revision=case_revision,
                    is_ambiguous=req.is_ambiguous_clause,
                    rationale="Conditional requirement awaits missing or unconfirmed facts.",
                )
            )
            continue

        # Applicable & condition TRUE -> check documentary evidence independently
        fulfilment = (
            RequirementFulfilment.CONFLICTING
            if conflicting_ev
            else (
                RequirementFulfilment.MISSING if missing_types else RequirementFulfilment.SATISFIED
            )
        )
        if req.pathway_grant:
            granted_pathway = req.pathway_grant

        items.append(
            LedgerRequirementState(
                requirement_code=req.requirement_code,
                rule_id=rule.rule_id,
                rule_version=rule.rule_version,
                title=req.title,
                mandatory=req.mandatory,
                applicability=RequirementApplicability.APPLICABLE,
                fulfilment_status=fulfilment,
                depends_on_facts=list(rule.required_facts),
                required_evidence_types=list(req.required_evidence_types),
                evidence_references=matching_refs,
                missing_evidence_types=missing_types,
                citation_clause_refs=[rule.clause_reference],
                source_reference=rule.source_reference,
                clause_reference=rule.clause_reference,
                case_revision=case_revision,
                is_ambiguous=req.is_ambiguous_clause,
                rationale=(
                    "Applicable and supported by required documentary evidence."
                    if fulfilment == RequirementFulfilment.SATISFIED
                    else (
                        "Applicable, but supporting document(s) missing: "
                        + ", ".join(missing_types)
                        if fulfilment == RequirementFulfilment.MISSING
                        else "Applicable, with conflicting documentary evidence."
                    )
                ),
            )
        )

    return items, granted_pathway


class PathDeltaEngine:
    """Dependency-graph evaluator producing PathDelta diffs and draft invalidations."""

    @staticmethod
    def find_affected_rule_ids(
        manifest: RuleManifest,
        *,
        trigger_fact_key: str | None = None,
        changed_rule_ids: set[str] | None = None,
        changed_evidence_type: str | None = None,
    ) -> set[str]:
        """Compute direct & transitive rules affected by a fact, rule, or evidence change."""
        direct: set[str] = set(changed_rule_ids or set())
        children: dict[str, set[str]] = {r.rule_id: set() for r in manifest.rules}

        for rule in manifest.rules:
            for dep in rule.rule_dependencies:
                children[dep].add(rule.rule_id)

            if trigger_fact_key:
                refs = set(rule.required_facts)
                refs.update(collect_condition_fact_keys(rule.condition))
                if rule.applicability_constraints is not None:
                    refs.update(collect_condition_fact_keys(rule.applicability_constraints))
                if trigger_fact_key in refs:
                    direct.add(rule.rule_id)

            if changed_evidence_type:
                for req in rule.output_requirements:
                    if changed_evidence_type in req.required_evidence_types:
                        direct.add(rule.rule_id)

        closure: set[str] = set(direct)
        stack = list(direct)
        while stack:
            curr = stack.pop()
            for child in children.get(curr, set()):
                if child not in closure:
                    closure.add(child)
                    stack.append(child)

        return closure

    @staticmethod
    def compute_ledger_diff(
        *,
        previous_ledger: list[LedgerRequirementState],
        current_ledger: list[LedgerRequirementState],
    ) -> list[RequirementDiffItem]:
        """Compute sorted requirement-level diffs between two ledger snapshots."""
        prev_map = {item.requirement_code: item for item in previous_ledger}
        curr_map = {item.requirement_code: item for item in current_ledger}
        diffs: list[RequirementDiffItem] = []

        for code in sorted(set(prev_map.keys()) | set(curr_map.keys())):
            prev_item = prev_map.get(code)
            curr_item = curr_map.get(code)
            if prev_item is None and curr_item is not None:
                diffs.append(
                    RequirementDiffItem(
                        requirement_code=code,
                        title=curr_item.title,
                        change_type=RequirementDiffType.ADDED.value,
                        previous_state=None,
                        new_state=(
                            f"{curr_item.applicability.value}/{curr_item.fulfilment_status.value}"
                        ),
                    )
                )
            elif prev_item is not None and curr_item is None:
                diffs.append(
                    RequirementDiffItem(
                        requirement_code=code,
                        title=prev_item.title,
                        change_type=RequirementDiffType.REMOVED.value,
                        previous_state=(
                            f"{prev_item.applicability.value}/{prev_item.fulfilment_status.value}"
                        ),
                        new_state=None,
                    )
                )
            elif prev_item is not None and curr_item is not None:
                if prev_item.applicability != curr_item.applicability:
                    diffs.append(
                        RequirementDiffItem(
                            requirement_code=code,
                            title=curr_item.title,
                            change_type=RequirementDiffType.APPLICABILITY_CHANGED.value,
                            previous_state=(
                                f"{prev_item.applicability.value}/{prev_item.fulfilment_status.value}"
                            ),
                            new_state=(
                                f"{curr_item.applicability.value}/{curr_item.fulfilment_status.value}"
                            ),
                        )
                    )
                elif prev_item.fulfilment_status != curr_item.fulfilment_status:
                    diffs.append(
                        RequirementDiffItem(
                            requirement_code=code,
                            title=curr_item.title,
                            change_type=RequirementDiffType.FULFILMENT_CHANGED.value,
                            previous_state=(
                                f"{prev_item.applicability.value}/{prev_item.fulfilment_status.value}"
                            ),
                            new_state=(
                                f"{curr_item.applicability.value}/{curr_item.fulfilment_status.value}"
                            ),
                        )
                    )

        return diffs

    @classmethod
    def evaluate(
        cls,
        *,
        case_id: str,
        case_revision: int,
        manifest: RuleManifest,
        facts: dict[str, BusinessFactRecord],
        evidence_items: list[EvidenceSubmissionRecord],
        settings: Settings | None = None,
        previous_snapshot: EvaluationSnapshot | None = None,
        trigger_reason: str = "full_evaluation",
        trigger_fact_key: str | None = None,
        trigger_version_id: str | None = None,
        changed_rule_ids: set[str] | None = None,
        changed_evidence_type: str | None = None,
        active_pack_ids_to_invalidate: list[str] | None = None,
    ) -> EvaluationSnapshot:
        """Evaluate full graph or affected incremental subgraph and compute PathDelta."""
        ordered_rules = validate_rule_manifest(manifest, settings=settings)

        use_incremental = (
            previous_snapshot is not None
            and previous_snapshot.ruleset_id == manifest.ruleset_id
            and previous_snapshot.ruleset_version == manifest.ruleset_version
            and (trigger_fact_key is not None or changed_rule_ids or changed_evidence_type)
        )

        if use_incremental and previous_snapshot is not None:
            affected = cls.find_affected_rule_ids(
                manifest,
                trigger_fact_key=trigger_fact_key,
                changed_rule_ids=changed_rule_ids,
                changed_evidence_type=changed_evidence_type,
            )
            mode = "incremental"
        else:
            affected = {r.rule_id for r in ordered_rules}
            mode = "full"

        rule_results: dict[str, RuleEvaluationResult] = {}
        preserved: list[str] = []
        recomputed: list[str] = []

        for rule in ordered_rules:
            if (
                use_incremental
                and previous_snapshot is not None
                and rule.rule_id not in affected
                and rule.rule_id in previous_snapshot.rule_results
            ):
                rule_results[rule.rule_id] = previous_snapshot.rule_results[rule.rule_id]
                preserved.append(rule.rule_id)
            else:
                rule_results[rule.rule_id] = evaluate_rule(
                    rule=rule,
                    facts=facts,
                    fact_schemas=manifest.fact_schemas,
                    upstream_results=rule_results,
                )
                recomputed.append(rule.rule_id)

        ledger_items: list[LedgerRequirementState] = []
        evaluated_pathway: str | None = None
        for rule in ordered_rules:
            items, granted = _map_rule_to_ledger(
                rule=rule,
                rule_res=rule_results[rule.rule_id],
                case_revision=case_revision,
                evidence_items=evidence_items,
            )
            ledger_items.extend(items)
            if granted is not None:
                evaluated_pathway = granted

        execution_id = str(uuid.uuid4())
        delta: PathDeltaSummary | None = None
        if previous_snapshot is not None:
            diffs = cls.compute_ledger_diff(
                previous_ledger=previous_snapshot.ledger_items,
                current_ledger=ledger_items,
            )
            pathway_changed = previous_snapshot.evaluated_pathway != evaluated_pathway
            has_material_change = bool(
                diffs
                or pathway_changed
                or trigger_fact_key is not None
                or changed_evidence_type is not None
                or changed_rule_ids
            )
            invalidated_ids = (
                list(active_pack_ids_to_invalidate or []) if has_material_change else []
            )
            delta = PathDeltaSummary(
                previous_execution_id=previous_snapshot.execution_id,
                current_execution_id=execution_id,
                trigger_reason=trigger_reason,
                trigger_fact_key=trigger_fact_key or "",
                trigger_version_id=trigger_version_id,
                previous_pathway=previous_snapshot.evaluated_pathway,
                new_pathway=evaluated_pathway,
                pathway_changed=pathway_changed,
                affected_rule_ids=recomputed,
                preserved_rule_ids=preserved,
                changes=diffs,
                invalidated_pack_ids=invalidated_ids,
            )

        return EvaluationSnapshot(
            execution_id=execution_id,
            case_id=case_id,
            case_revision=case_revision,
            ruleset_id=manifest.ruleset_id,
            ruleset_version=manifest.ruleset_version,
            evaluation_mode=mode,
            evaluated_pathway=evaluated_pathway,
            rule_results=rule_results,
            ledger_items=ledger_items,
            delta=delta,
        )

"""EvidenceGraph: machine-readable provenance graph and completeness validation."""

from __future__ import annotations

import uuid
from enum import StrEnum

from pydantic import BaseModel, Field

from app.modules.business_context import BusinessFactRecord
from app.modules.regulatory_ledger import LedgerRequirementState
from app.modules.rules_engine import RuleEvaluationResult


class EvidenceNodeType(StrEnum):
    """Node categories in the regulatory evidence and decision provenance graph."""

    FACT_VERSION = "fact_version"
    DOCUMENT = "document"
    CONVERSATION_EVIDENCE = "conversation_evidence"
    SOURCE_CLAUSE = "source_clause"
    RULE_VERSION = "rule_version"
    RULE_EXECUTION = "rule_execution"
    LEDGER_ITEM = "ledger_item"
    PATH_DELTA = "path_delta"
    READINESS_OUTPUT = "readiness_output"


class EvidenceNode(BaseModel):
    """Typed node inside an EvidenceGraph export."""

    node_id: str
    node_type: EvidenceNodeType
    label: str
    metadata: dict[str, str] = Field(default_factory=dict)


class EvidenceEdge(BaseModel):
    """Directed traceability edge inside a business case."""

    edge_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    from_type: EvidenceNodeType
    from_id: str
    relationship: str = Field(
        pattern="^(supports|contradicts|cites|evaluates|derives|invalidates|triggers)$"
    )
    to_type: EvidenceNodeType
    to_id: str


class RequirementExplanation(BaseModel):
    """Machine-readable provenance summary for one regulatory requirement decision."""

    requirement_code: str
    rule_id: str
    rule_version: str
    rule_result: str
    supporting_facts: dict[str, object] = Field(default_factory=dict)
    supporting_evidence_refs: list[str] = Field(default_factory=list)
    missing_inputs: list[str] = Field(default_factory=list)
    missing_evidence_types: list[str] = Field(default_factory=list)
    source_references: list[str] = Field(default_factory=list)
    unresolved_issues: list[str] = Field(default_factory=list)
    is_fully_supported: bool


class EvidenceGraphSnapshot(BaseModel):
    """Full provenance graph and requirement explanations for a case revision."""

    case_id: str
    case_revision: int
    nodes: list[EvidenceNode] = Field(default_factory=list)
    edges: list[EvidenceEdge] = Field(default_factory=list)
    explanations: list[RequirementExplanation] = Field(default_factory=list)


class EvidenceGraphBuilder:
    """Constructs deterministic provenance graphs and checks evidence completeness."""

    @staticmethod
    def build_snapshot(
        *,
        case_id: str,
        case_revision: int,
        execution_id: str,
        facts: dict[str, BusinessFactRecord],
        rule_results: dict[str, RuleEvaluationResult],
        ledger_items: list[LedgerRequirementState],
        evidence_titles: dict[str, str] | None = None,
        delta_id: str | None = None,
        readiness_pack_id: str | None = None,
    ) -> EvidenceGraphSnapshot:
        """Assemble nodes, edges, and explanations linking facts, evidence, rules, and outcomes."""
        nodes: dict[tuple[EvidenceNodeType, str], EvidenceNode] = {}
        edges: list[EvidenceEdge] = []
        explanations: list[RequirementExplanation] = []
        ev_titles = evidence_titles or {}

        def add_node(node_type: EvidenceNodeType, node_id: str, label: str, **meta: str) -> None:
            key = (node_type, node_id)
            if key not in nodes:
                nodes[key] = EvidenceNode(
                    node_id=node_id,
                    node_type=node_type,
                    label=label,
                    metadata=meta,
                )

        add_node(
            EvidenceNodeType.RULE_EXECUTION,
            execution_id,
            f"Rule execution (rev {case_revision})",
            case_revision=str(case_revision),
        )

        for item in ledger_items:
            req_node_id = item.requirement_code
            add_node(
                EvidenceNodeType.LEDGER_ITEM,
                req_node_id,
                f"{item.requirement_code}: "
                f"{item.applicability.value}/{item.fulfilment_status.value}",
                applicability=item.applicability.value,
                fulfilment=item.fulfilment_status.value,
            )

            rule_res = rule_results.get(item.rule_id)
            rule_ver_id = f"{item.rule_id}@{item.rule_version}"
            add_node(
                EvidenceNodeType.RULE_VERSION,
                rule_ver_id,
                f"Rule {rule_ver_id}",
                source_reference=item.source_reference,
                clause_reference=item.clause_reference,
            )

            edges.append(
                EvidenceEdge(
                    from_type=EvidenceNodeType.RULE_VERSION,
                    from_id=rule_ver_id,
                    relationship="evaluates",
                    to_type=EvidenceNodeType.RULE_EXECUTION,
                    to_id=execution_id,
                )
            )
            edges.append(
                EvidenceEdge(
                    from_type=EvidenceNodeType.RULE_EXECUTION,
                    from_id=execution_id,
                    relationship="derives",
                    to_type=EvidenceNodeType.LEDGER_ITEM,
                    to_id=req_node_id,
                )
            )

            if item.clause_reference:
                clause_node_id = f"{item.source_reference}:{item.clause_reference}"
                add_node(
                    EvidenceNodeType.SOURCE_CLAUSE,
                    clause_node_id,
                    f"{item.source_reference} [{item.clause_reference}]",
                )
                edges.append(
                    EvidenceEdge(
                        from_type=EvidenceNodeType.RULE_VERSION,
                        from_id=rule_ver_id,
                        relationship="cites",
                        to_type=EvidenceNodeType.SOURCE_CLAUSE,
                        to_id=clause_node_id,
                    )
                )

            supporting_facts_detail: dict[str, object] = {}
            for fk in item.depends_on_facts:
                rec = facts.get(fk)
                if rec is None:
                    continue
                ver = rec.current_version()
                if ver is None:
                    continue
                add_node(
                    EvidenceNodeType.FACT_VERSION,
                    ver.version_id,
                    f"{fk}={ver.normalized_value!r} (v{ver.version_no})",
                    verification_status=ver.verification_status.value,
                )
                rel = "contradicts" if rec.has_open_contradictions() else "supports"
                edges.append(
                    EvidenceEdge(
                        from_type=EvidenceNodeType.FACT_VERSION,
                        from_id=ver.version_id,
                        relationship=rel,
                        to_type=EvidenceNodeType.RULE_EXECUTION,
                        to_id=execution_id,
                    )
                )
                supporting_facts_detail[fk] = {
                    "version_id": ver.version_id,
                    "version_no": ver.version_no,
                    "value": ver.normalized_value,
                    "verification_status": ver.verification_status.value,
                    "source_evidence_ref": ver.source_evidence_ref,
                }
                # Link fact version to its source evidence item (document or conversation)
                ev_type = (
                    EvidenceNodeType.DOCUMENT
                    if ver.source_evidence_ref.startswith("doc:")
                    else EvidenceNodeType.CONVERSATION_EVIDENCE
                )
                add_node(
                    ev_type,
                    ver.source_evidence_ref,
                    ev_titles.get(ver.source_evidence_ref, ver.source_evidence_ref),
                )
                edges.append(
                    EvidenceEdge(
                        from_type=ev_type,
                        from_id=ver.source_evidence_ref,
                        relationship="supports",
                        to_type=EvidenceNodeType.FACT_VERSION,
                        to_id=ver.version_id,
                    )
                )

            for ev_ref in item.evidence_references:
                ev_node_id = f"doc:{ev_ref}" if not ev_ref.startswith("doc:") else ev_ref
                add_node(
                    EvidenceNodeType.DOCUMENT,
                    ev_node_id,
                    ev_titles.get(ev_node_id, ev_node_id),
                )
                edges.append(
                    EvidenceEdge(
                        from_type=EvidenceNodeType.DOCUMENT,
                        from_id=ev_node_id,
                        relationship="supports",
                        to_type=EvidenceNodeType.LEDGER_ITEM,
                        to_id=req_node_id,
                    )
                )

            unresolved_issues: list[str] = []
            if rule_res:
                if rule_res.conflicting_facts:
                    unresolved_issues.append(
                        f"Conflicting facts: {', '.join(rule_res.conflicting_facts)}"
                    )
                if rule_res.unconfirmed_facts:
                    unresolved_issues.append(
                        f"Unconfirmed facts: {', '.join(rule_res.unconfirmed_facts)}"
                    )
            if item.missing_evidence_types:
                unresolved_issues.append(
                    f"Missing supporting documents: {', '.join(item.missing_evidence_types)}"
                )
            if item.is_ambiguous:
                unresolved_issues.append(
                    "Ambiguous regulatory clause requires human clarification."
                )
            if not item.source_reference or not item.clause_reference:
                unresolved_issues.append("Missing mandatory source or clause reference.")

            missing_inputs = list(rule_res.missing_facts) if rule_res else []
            has_all_required_evidence = len(item.missing_evidence_types) == 0 and (
                len(item.required_evidence_types) == 0 or len(item.evidence_references) > 0
            )
            has_source_refs = bool(item.source_reference and item.clause_reference)

            is_fully_supported = (
                len(missing_inputs) == 0
                and len(unresolved_issues) == 0
                and has_all_required_evidence
                and has_source_refs
            )

            explanations.append(
                RequirementExplanation(
                    requirement_code=item.requirement_code,
                    rule_id=item.rule_id,
                    rule_version=item.rule_version,
                    rule_result=(f"{item.applicability.value}/{item.fulfilment_status.value}"),
                    supporting_facts=supporting_facts_detail,
                    supporting_evidence_refs=list(item.evidence_references),
                    missing_inputs=missing_inputs,
                    missing_evidence_types=list(item.missing_evidence_types),
                    source_references=[f"{item.source_reference} ({item.clause_reference})"]
                    if has_source_refs
                    else [],
                    unresolved_issues=unresolved_issues,
                    is_fully_supported=is_fully_supported,
                )
            )

        if delta_id:
            add_node(EvidenceNodeType.PATH_DELTA, delta_id, f"PathDelta {delta_id}")
            edges.append(
                EvidenceEdge(
                    from_type=EvidenceNodeType.RULE_EXECUTION,
                    from_id=execution_id,
                    relationship="triggers",
                    to_type=EvidenceNodeType.PATH_DELTA,
                    to_id=delta_id,
                )
            )

        if readiness_pack_id:
            add_node(
                EvidenceNodeType.READINESS_OUTPUT,
                readiness_pack_id,
                f"Readiness decision pack {readiness_pack_id}",
            )
            edges.append(
                EvidenceEdge(
                    from_type=EvidenceNodeType.RULE_EXECUTION,
                    from_id=execution_id,
                    relationship="derives",
                    to_type=EvidenceNodeType.READINESS_OUTPUT,
                    to_id=readiness_pack_id,
                )
            )

        return EvidenceGraphSnapshot(
            case_id=case_id,
            case_revision=case_revision,
            nodes=list(nodes.values()),
            edges=edges,
            explanations=explanations,
        )

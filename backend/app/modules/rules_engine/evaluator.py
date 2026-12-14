"""Pure deterministic decision-table evaluation with three-valued logic & conflict propagation."""

from __future__ import annotations

from collections import deque
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings
from app.core.exceptions import DomainValidationError, EnvironmentIsolationError
from app.modules.business_context import (
    BusinessFactRecord,
    FactDataType,
    FactSchemaDefinition,
    FactVerificationStatus,
    normalize_fact_value,
)


class EnvironmentClassification(StrEnum):
    """Strict boundary isolating synthetic dev rules from official regulatory journeys."""

    SYNTHETIC_DEV = "synthetic_dev"
    OFFICIAL_PRODUCTION = "official_production"


class RuleReviewStatus(StrEnum):
    """Governance lifecycle for deterministic rule definitions."""

    DRAFT = "draft"
    REVIEWED = "reviewed"
    ACTIVE = "active"
    DEPRECATED = "deprecated"


class RuleOperator(StrEnum):
    """Closed allowlist of deterministic leaf operators."""

    EQ = "eq"
    NEQ = "neq"
    GT = "gt"
    LT = "lt"
    GTE = "gte"
    LTE = "lte"
    IN = "in"
    NOT_IN = "not_in"
    EXISTS = "exists"
    NOT_EXISTS = "not_exists"
    IS_TRUE = "is_true"
    IS_FALSE = "is_false"
    CONTAINS = "contains"
    NOT_CONTAINS = "not_contains"


class LogicalValue(StrEnum):
    """Three-valued Kleene logic extended with explicit CONFLICT propagation."""

    TRUE = "true"
    FALSE = "false"
    UNKNOWN = "unknown"
    CONFLICT = "conflict"


class LeafCondition(BaseModel):
    """Atomic predicate referencing a single typed business fact."""

    model_config = ConfigDict(extra="forbid")

    op: Literal[
        RuleOperator.EQ,
        RuleOperator.NEQ,
        RuleOperator.GT,
        RuleOperator.LT,
        RuleOperator.GTE,
        RuleOperator.LTE,
        RuleOperator.IN,
        RuleOperator.NOT_IN,
        RuleOperator.EXISTS,
        RuleOperator.NOT_EXISTS,
        RuleOperator.IS_TRUE,
        RuleOperator.IS_FALSE,
        RuleOperator.CONTAINS,
        RuleOperator.NOT_CONTAINS,
    ]
    fact_key: str = Field(pattern="^[a-z0-9_]+$")
    value: Any = None


class AndCondition(BaseModel):
    """Logical conjunction over child condition nodes."""

    model_config = ConfigDict(extra="forbid")

    op: Literal["and"] = "and"
    conditions: list[ConditionNode] = Field(min_length=1)


class OrCondition(BaseModel):
    """Logical disjunction over child condition nodes."""

    model_config = ConfigDict(extra="forbid")

    op: Literal["or"] = "or"
    conditions: list[ConditionNode] = Field(min_length=1)


class NotCondition(BaseModel):
    """Logical negation of one child condition node."""

    model_config = ConfigDict(extra="forbid")

    op: Literal["not"] = "not"
    condition: ConditionNode


ConditionNode = Annotated[
    AndCondition | OrCondition | NotCondition | LeafCondition,
    Field(discriminator="op"),
]

AndCondition.model_rebuild()
OrCondition.model_rebuild()
NotCondition.model_rebuild()


class RuleOutputRequirement(BaseModel):
    """Regulatory requirement emitted when a rule is applicable or conditional."""

    model_config = ConfigDict(extra="forbid")

    requirement_code: str = Field(pattern="^[A-Z0-9_-]+$")
    title: str = Field(min_length=3)
    mandatory: bool = True
    required_evidence_types: list[str] = Field(default_factory=list)
    pathway_grant: str | None = None
    disqualifying_if_false: bool = False
    is_ambiguous_clause: bool = False
    ambiguity_note: str | None = None


class DeterministicRule(BaseModel):
    """Schema-validated regulatory rule bound to a source clause."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(pattern="^[A-Z0-9_-]+$")
    rule_version: str = Field(min_length=1)
    journey_id: str = Field(min_length=1)
    journey_version: str = Field(min_length=1)
    environment_classification: EnvironmentClassification
    priority: int = Field(default=100, ge=1)
    required_facts: list[str] = Field(default_factory=list)
    applicability_constraints: ConditionNode | None = None
    condition: ConditionNode
    output_requirements: list[RuleOutputRequirement] = Field(min_length=1)
    rule_dependencies: list[str] = Field(default_factory=list)
    source_reference: str = Field(min_length=3)
    clause_reference: str = Field(min_length=2)
    review_status: RuleReviewStatus = RuleReviewStatus.REVIEWED


class RuleManifest(BaseModel):
    """Complete declarative decision-table manifest for a single regulatory journey."""

    model_config = ConfigDict(extra="forbid")

    ruleset_id: str = Field(min_length=3)
    ruleset_version: str = Field(min_length=1)
    journey_id: str = Field(min_length=1)
    journey_version: str = Field(min_length=1)
    title: str
    is_synthetic: bool
    environment_classification: EnvironmentClassification
    watermark_text: str = Field(min_length=10)
    fact_schemas: dict[str, FactSchemaDefinition]
    rules: list[DeterministicRule] = Field(min_length=1)


class RuleEvaluationResult(BaseModel):
    """Deterministic outcome for one rule execution against confirmed context."""

    rule_id: str
    rule_version: str
    applicability_result: LogicalValue
    condition_result: LogicalValue
    dependency_blocked_by: list[str] = Field(default_factory=list)
    supporting_fact_versions: dict[str, str] = Field(default_factory=dict)
    missing_facts: list[str] = Field(default_factory=list)
    unconfirmed_facts: list[str] = Field(default_factory=list)
    conflicting_facts: list[str] = Field(default_factory=list)
    source_reference: str
    clause_reference: str
    explanation: str


def collect_condition_fact_keys(node: ConditionNode) -> set[str]:
    """Recursively collect every fact_key referenced in a condition tree."""
    if isinstance(node, LeafCondition):
        return {node.fact_key}
    if isinstance(node, NotCondition):
        return collect_condition_fact_keys(node.condition)
    keys: set[str] = set()
    for child in node.conditions:
        keys.update(collect_condition_fact_keys(child))
    return keys


def _validate_leaf_operator(
    leaf: LeafCondition,
    schema: FactSchemaDefinition,
) -> None:
    dt = schema.data_type
    op = leaf.op

    if isinstance(leaf.value, float):
        raise DomainValidationError(
            f"Float literal rejected in rule leaf for '{leaf.fact_key}'; use string/Decimal/int."
        )

    if op in {RuleOperator.EXISTS, RuleOperator.NOT_EXISTS}:
        if leaf.value is not None:
            raise DomainValidationError(
                f"Operator '{op.value}' for '{leaf.fact_key}' must not specify a value."
            )
        return

    if op in {RuleOperator.IS_TRUE, RuleOperator.IS_FALSE}:
        if dt != FactDataType.BOOLEAN:
            raise DomainValidationError(
                f"Boolean operator '{op.value}' invalid for {dt.value} fact '{leaf.fact_key}'."
            )
        return

    if op in {RuleOperator.GT, RuleOperator.LT, RuleOperator.GTE, RuleOperator.LTE}:
        if dt not in {FactDataType.DECIMAL_INR, FactDataType.INTEGER, FactDataType.DATE}:
            raise DomainValidationError(
                f"Ordering operator '{op.value}' invalid for {dt.value} fact '{leaf.fact_key}'."
            )
        normalize_fact_value(schema, leaf.value)
        return

    if op in {RuleOperator.IN, RuleOperator.NOT_IN}:
        if not isinstance(leaf.value, list) or len(leaf.value) == 0:
            raise DomainValidationError(
                f"Membership operator '{op.value}' for '{leaf.fact_key}' requires a non-empty list."
            )
        for item in leaf.value:
            normalize_fact_value(schema, item)
        return

    if op in {RuleOperator.CONTAINS, RuleOperator.NOT_CONTAINS}:
        if dt not in {FactDataType.STRING_LIST, FactDataType.STRING}:
            raise DomainValidationError(
                f"Containment operator '{op.value}' invalid for {dt.value} fact '{leaf.fact_key}'."
            )
        if not isinstance(leaf.value, str) or not leaf.value.strip():
            raise DomainValidationError(
                f"Containment operator '{op.value}' requires a non-empty string operand."
            )
        return

    # EQ / NEQ
    normalize_fact_value(schema, leaf.value)


def _validate_condition_tree(
    node: ConditionNode,
    fact_schemas: dict[str, FactSchemaDefinition],
    declared_facts: set[str],
) -> None:
    if isinstance(node, LeafCondition):
        schema = fact_schemas.get(node.fact_key)
        if schema is None:
            raise DomainValidationError(
                f"Condition references undeclared fact_key '{node.fact_key}'."
            )
        if node.fact_key not in declared_facts:
            raise DomainValidationError(
                f"Fact '{node.fact_key}' used in condition must be listed in required_facts."
            )
        _validate_leaf_operator(node, schema)
        return

    if isinstance(node, NotCondition):
        _validate_condition_tree(node.condition, fact_schemas, declared_facts)
        return

    for child in node.conditions:
        _validate_condition_tree(child, fact_schemas, declared_facts)


def topological_sort_rules(rules: list[DeterministicRule]) -> list[DeterministicRule]:
    """Sort rules topologically by rule_dependencies and reject missing or cyclic dependencies."""
    by_id = {rule.rule_id: rule for rule in rules}
    in_degree: dict[str, int] = {rule.rule_id: 0 for rule in rules}
    dependents: dict[str, list[str]] = {rule.rule_id: [] for rule in rules}

    for rule in rules:
        seen_deps: set[str] = set()
        for dep_id in rule.rule_dependencies:
            if dep_id == rule.rule_id:
                raise DomainValidationError(f"Rule '{rule.rule_id}' cannot depend on itself.")
            if dep_id not in by_id:
                raise DomainValidationError(
                    f"Rule '{rule.rule_id}' declares missing dependency '{dep_id}'."
                )
            if dep_id not in seen_deps:
                seen_deps.add(dep_id)
                in_degree[rule.rule_id] += 1
                dependents[dep_id].append(rule.rule_id)

    queue: deque[str] = deque(
        sorted(
            (rid for rid, deg in in_degree.items() if deg == 0),
            key=lambda rid: (by_id[rid].priority, rid),
        )
    )
    ordered: list[DeterministicRule] = []
    while queue:
        rid = queue.popleft()
        ordered.append(by_id[rid])
        newly_ready: list[str] = []
        for child_id in dependents[rid]:
            in_degree[child_id] -= 1
            if in_degree[child_id] == 0:
                newly_ready.append(child_id)
        for child_id in sorted(newly_ready, key=lambda cid: (by_id[cid].priority, cid)):
            queue.append(child_id)

    if len(ordered) != len(rules):
        cyclic = sorted(set(by_id.keys()) - {r.rule_id for r in ordered})
        raise DomainValidationError(f"Cyclic dependency detected among rules: {', '.join(cyclic)}")

    return ordered


def validate_rule_manifest(
    manifest: RuleManifest,
    settings: Settings | None = None,
) -> list[DeterministicRule]:
    """Validate manifest integrity, environment isolation, operators, and dependency DAG."""
    if (
        manifest.is_synthetic
        and manifest.environment_classification != EnvironmentClassification.SYNTHETIC_DEV
    ):
        raise DomainValidationError(
            "Synthetic manifest must declare environment_classification='synthetic_dev'."
        )
    if (
        not manifest.is_synthetic
        and manifest.environment_classification != EnvironmentClassification.OFFICIAL_PRODUCTION
    ):
        raise DomainValidationError(
            "Official manifest must declare environment_classification='official_production'."
        )

    if settings is not None:
        if (
            manifest.environment_classification == EnvironmentClassification.SYNTHETIC_DEV
            and not settings.can_use_synthetic_rules
        ):
            raise EnvironmentIsolationError(
                "Synthetic rules cannot be activated in production or after official "
                "journey confirmation."
            )

    seen_rule_ids: set[str] = set()
    seen_req_codes: set[str] = set()

    for rule in manifest.rules:
        if rule.rule_id in seen_rule_ids:
            raise DomainValidationError(f"Duplicate rule_id '{rule.rule_id}' in manifest.")
        seen_rule_ids.add(rule.rule_id)

        if rule.environment_classification != manifest.environment_classification:
            raise DomainValidationError(
                f"Rule '{rule.rule_id}' environment mismatch with manifest."
            )
        if (
            rule.journey_id != manifest.journey_id
            or rule.journey_version != manifest.journey_version
        ):
            raise DomainValidationError(
                f"Rule '{rule.rule_id}' journey ID/version mismatch with manifest."
            )
        if rule.review_status not in {RuleReviewStatus.REVIEWED, RuleReviewStatus.ACTIVE}:
            raise DomainValidationError(
                f"Rule '{rule.rule_id}' has review_status='{rule.review_status.value}' "
                "and cannot execute."
            )

        for req in rule.output_requirements:
            if req.requirement_code in seen_req_codes:
                raise DomainValidationError(
                    f"Duplicate requirement_code '{req.requirement_code}' across rules."
                )
            seen_req_codes.add(req.requirement_code)

        declared = set(rule.required_facts)
        for fk in declared:
            if fk not in manifest.fact_schemas:
                raise DomainValidationError(
                    f"Rule '{rule.rule_id}' requires unknown fact_key '{fk}'."
                )

        if rule.applicability_constraints is not None:
            _validate_condition_tree(
                rule.applicability_constraints, manifest.fact_schemas, declared
            )
        _validate_condition_tree(rule.condition, manifest.fact_schemas, declared)

    return topological_sort_rules(manifest.rules)


def _to_comparable(data_type: FactDataType, normalized_value: Any) -> Any:
    if data_type == FactDataType.DECIMAL_INR:
        return Decimal(str(normalized_value))
    if data_type == FactDataType.DATE:
        return date.fromisoformat(str(normalized_value))
    return normalized_value


def _combine_and(values: list[LogicalValue]) -> LogicalValue:
    if LogicalValue.FALSE in values:
        return LogicalValue.FALSE
    if LogicalValue.CONFLICT in values:
        return LogicalValue.CONFLICT
    if LogicalValue.UNKNOWN in values:
        return LogicalValue.UNKNOWN
    return LogicalValue.TRUE


def _combine_or(values: list[LogicalValue]) -> LogicalValue:
    if LogicalValue.TRUE in values:
        return LogicalValue.TRUE
    if LogicalValue.CONFLICT in values:
        return LogicalValue.CONFLICT
    if LogicalValue.UNKNOWN in values:
        return LogicalValue.UNKNOWN
    return LogicalValue.FALSE


def _combine_not(value: LogicalValue) -> LogicalValue:
    if value == LogicalValue.TRUE:
        return LogicalValue.FALSE
    if value == LogicalValue.FALSE:
        return LogicalValue.TRUE
    return value


def _evaluate_leaf(
    leaf: LeafCondition,
    facts: dict[str, BusinessFactRecord],
    fact_schemas: dict[str, FactSchemaDefinition],
) -> LogicalValue:
    schema = fact_schemas[leaf.fact_key]
    record = facts.get(leaf.fact_key)

    if record is None or record.verification_status == FactVerificationStatus.UNKNOWN:
        return LogicalValue.UNKNOWN

    if (
        record.verification_status == FactVerificationStatus.CONFLICTING
        or record.has_open_contradictions()
    ):
        return LogicalValue.CONFLICT

    active = record.current_version()
    if active is None:
        return LogicalValue.UNKNOWN

    if active.verification_status in {
        FactVerificationStatus.EXTRACTED,
        FactVerificationStatus.EXTRACTED_CANDIDATE,
        FactVerificationStatus.REJECTED,
    }:
        return LogicalValue.UNKNOWN

    # Handle explicit null vs present value
    if leaf.op == RuleOperator.EXISTS:
        return LogicalValue.FALSE if active.is_explicit_null else LogicalValue.TRUE
    if leaf.op == RuleOperator.NOT_EXISTS:
        return LogicalValue.TRUE if active.is_explicit_null else LogicalValue.FALSE

    if active.is_explicit_null:
        return LogicalValue.FALSE

    lhs = _to_comparable(schema.data_type, active.normalized_value)

    if leaf.op == RuleOperator.IS_TRUE:
        return LogicalValue.TRUE if lhs is True else LogicalValue.FALSE
    if leaf.op == RuleOperator.IS_FALSE:
        return LogicalValue.TRUE if lhs is False else LogicalValue.FALSE

    if leaf.op in {RuleOperator.IN, RuleOperator.NOT_IN}:
        normalized_members = [
            _to_comparable(schema.data_type, normalize_fact_value(schema, m)[0]) for m in leaf.value
        ]
        matched = lhs in normalized_members
        if leaf.op == RuleOperator.IN:
            return LogicalValue.TRUE if matched else LogicalValue.FALSE
        return LogicalValue.FALSE if matched else LogicalValue.TRUE

    if leaf.op in {RuleOperator.CONTAINS, RuleOperator.NOT_CONTAINS}:
        needle = str(leaf.value).strip()
        if isinstance(lhs, list):
            matched = needle in lhs
        else:
            matched = needle in str(lhs)
        if leaf.op == RuleOperator.CONTAINS:
            return LogicalValue.TRUE if matched else LogicalValue.FALSE
        return LogicalValue.FALSE if matched else LogicalValue.TRUE

    rhs_norm, _ = normalize_fact_value(schema, leaf.value)
    rhs = _to_comparable(schema.data_type, rhs_norm)

    if leaf.op == RuleOperator.EQ:
        return LogicalValue.TRUE if lhs == rhs else LogicalValue.FALSE
    if leaf.op == RuleOperator.NEQ:
        return LogicalValue.TRUE if lhs != rhs else LogicalValue.FALSE
    if leaf.op == RuleOperator.GT:
        return LogicalValue.TRUE if lhs > rhs else LogicalValue.FALSE
    if leaf.op == RuleOperator.LT:
        return LogicalValue.TRUE if lhs < rhs else LogicalValue.FALSE
    if leaf.op == RuleOperator.GTE:
        return LogicalValue.TRUE if lhs >= rhs else LogicalValue.FALSE
    if leaf.op == RuleOperator.LTE:
        return LogicalValue.TRUE if lhs <= rhs else LogicalValue.FALSE

    raise DomainValidationError(f"Unsupported operator: {leaf.op}")


def evaluate_condition(
    node: ConditionNode,
    facts: dict[str, BusinessFactRecord],
    fact_schemas: dict[str, FactSchemaDefinition],
) -> LogicalValue:
    """Evaluate a ConditionNode AST deterministically under Kleene + Conflict logic."""
    if isinstance(node, LeafCondition):
        return _evaluate_leaf(node, facts, fact_schemas)
    if isinstance(node, NotCondition):
        return _combine_not(evaluate_condition(node.condition, facts, fact_schemas))
    child_values = [evaluate_condition(c, facts, fact_schemas) for c in node.conditions]
    if isinstance(node, AndCondition):
        return _combine_and(child_values)
    return _combine_or(child_values)


def evaluate_rule(
    rule: DeterministicRule,
    facts: dict[str, BusinessFactRecord],
    fact_schemas: dict[str, FactSchemaDefinition],
    upstream_results: dict[str, RuleEvaluationResult],
) -> RuleEvaluationResult:
    """Evaluate one rule deterministically including dependencies, applicability, and conditions."""
    supporting_versions: dict[str, str] = {}
    missing: list[str] = []
    unconfirmed: list[str] = []
    conflicting: list[str] = []

    for fk in rule.required_facts:
        rec = facts.get(fk)
        if rec is None or rec.verification_status == FactVerificationStatus.UNKNOWN:
            missing.append(fk)
            continue
        if rec.verification_status == FactVerificationStatus.CONFLICTING or (
            rec.has_open_contradictions()
        ):
            conflicting.append(fk)
            continue
        ver = rec.current_version()
        if ver is None:
            missing.append(fk)
        elif ver.verification_status in {
            FactVerificationStatus.EXTRACTED,
            FactVerificationStatus.EXTRACTED_CANDIDATE,
            FactVerificationStatus.REJECTED,
        }:
            unconfirmed.append(fk)
        else:
            supporting_versions[fk] = ver.version_id

    blocked_by: list[str] = []
    upstream_conflict = False
    upstream_false = False
    upstream_unknown = False

    for dep_id in rule.rule_dependencies:
        dep_res = upstream_results.get(dep_id)
        if dep_res is None:
            blocked_by.append(dep_id)
            upstream_unknown = True
            continue
        if (
            dep_res.applicability_result == LogicalValue.CONFLICT
            or dep_res.condition_result == LogicalValue.CONFLICT
        ):
            blocked_by.append(dep_id)
            upstream_conflict = True
        elif (
            dep_res.applicability_result == LogicalValue.FALSE
            or dep_res.condition_result == LogicalValue.FALSE
        ):
            blocked_by.append(dep_id)
            upstream_false = True
        elif (
            dep_res.applicability_result != LogicalValue.TRUE
            or dep_res.condition_result != LogicalValue.TRUE
        ):
            blocked_by.append(dep_id)
            upstream_unknown = True

    if upstream_false:
        return RuleEvaluationResult(
            rule_id=rule.rule_id,
            rule_version=rule.rule_version,
            applicability_result=LogicalValue.FALSE,
            condition_result=LogicalValue.FALSE,
            dependency_blocked_by=blocked_by,
            supporting_fact_versions=supporting_versions,
            missing_facts=missing,
            unconfirmed_facts=unconfirmed,
            conflicting_facts=conflicting,
            source_reference=rule.source_reference,
            clause_reference=rule.clause_reference,
            explanation=(
                f"Inapplicable because upstream dependency {', '.join(blocked_by)} is false."
            ),
        )

    if upstream_conflict:
        return RuleEvaluationResult(
            rule_id=rule.rule_id,
            rule_version=rule.rule_version,
            applicability_result=LogicalValue.CONFLICT,
            condition_result=LogicalValue.CONFLICT,
            dependency_blocked_by=blocked_by,
            supporting_fact_versions=supporting_versions,
            missing_facts=missing,
            unconfirmed_facts=unconfirmed,
            conflicting_facts=conflicting,
            source_reference=rule.source_reference,
            clause_reference=rule.clause_reference,
            explanation=f"Blocked by conflict in upstream rule(s): {', '.join(blocked_by)}.",
        )

    applicability = (
        evaluate_condition(rule.applicability_constraints, facts, fact_schemas)
        if rule.applicability_constraints is not None
        else LogicalValue.TRUE
    )

    if applicability == LogicalValue.FALSE:
        return RuleEvaluationResult(
            rule_id=rule.rule_id,
            rule_version=rule.rule_version,
            applicability_result=LogicalValue.FALSE,
            condition_result=LogicalValue.FALSE,
            dependency_blocked_by=blocked_by,
            supporting_fact_versions=supporting_versions,
            missing_facts=missing,
            unconfirmed_facts=unconfirmed,
            conflicting_facts=conflicting,
            source_reference=rule.source_reference,
            clause_reference=rule.clause_reference,
            explanation="Rule applicability constraints evaluated to false.",
        )

    if upstream_unknown and applicability == LogicalValue.TRUE:
        applicability = LogicalValue.UNKNOWN

    cond = evaluate_condition(rule.condition, facts, fact_schemas)
    if upstream_unknown and cond == LogicalValue.TRUE:
        cond = LogicalValue.UNKNOWN

    return RuleEvaluationResult(
        rule_id=rule.rule_id,
        rule_version=rule.rule_version,
        applicability_result=applicability,
        condition_result=cond,
        dependency_blocked_by=blocked_by,
        supporting_fact_versions=supporting_versions,
        missing_facts=missing,
        unconfirmed_facts=unconfirmed,
        conflicting_facts=conflicting,
        source_reference=rule.source_reference,
        clause_reference=rule.clause_reference,
        explanation=(
            f"Evaluated {rule.rule_id}@{rule.rule_version}: "
            f"applicability={applicability.value}, condition={cond.value}."
        ),
    )

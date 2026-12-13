"""Tests for declarative Rules Engine: all operators, boundaries, cycles, and Hypothesis."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.core.config import Settings
from app.core.exceptions import DomainValidationError, EnvironmentIsolationError
from app.modules.business_context import (
    BusinessContextManager,
    BusinessFactRecord,
    ConfirmationStatus,
    FactDataType,
    FactSchemaDefinition,
    FactUpdateInput,
    FactVerificationStatus,
)
from app.modules.path_delta import EvidenceSubmissionRecord, PathDeltaEngine
from app.modules.rules_engine import (
    AndCondition,
    DeterministicRule,
    EnvironmentClassification,
    LeafCondition,
    LogicalValue,
    NotCondition,
    OrCondition,
    RuleManifest,
    RuleOperator,
    RuleOutputRequirement,
    RuleReviewStatus,
    evaluate_condition,
    validate_rule_manifest,
)
from app.modules.synthetic_journey import build_synthetic_rule_manifest


def _all_operator_schemas() -> dict[str, FactSchemaDefinition]:
    return {
        "amount": FactSchemaDefinition(
            fact_key="amount",
            label="Amount",
            data_type=FactDataType.DECIMAL_INR,
        ),
        "count": FactSchemaDefinition(
            fact_key="count",
            label="Count",
            data_type=FactDataType.INTEGER,
        ),
        "active": FactSchemaDefinition(
            fact_key="active",
            label="Active",
            data_type=FactDataType.BOOLEAN,
        ),
        "sector": FactSchemaDefinition(
            fact_key="sector",
            label="Sector",
            data_type=FactDataType.ENUM,
            allowed_values=["mfg", "trade", "svc"],
        ),
        "tags": FactSchemaDefinition(
            fact_key="tags",
            label="Tags",
            data_type=FactDataType.STRING_LIST,
            allowed_values=["export", "iso", "craft"],
        ),
        "notes": FactSchemaDefinition(
            fact_key="notes",
            label="Notes",
            data_type=FactDataType.STRING,
        ),
    }


def _confirm_fact(
    facts: dict[str, BusinessFactRecord],
    schema: FactSchemaDefinition,
    value: object,
    *,
    is_null: bool = False,
) -> None:
    rec, _, _ = BusinessContextManager.apply_fact_update(
        case_id="c1",
        existing_facts=facts,
        schema=schema,
        update=FactUpdateInput(
            fact_key=schema.fact_key,
            value=value,
            is_explicit_null=is_null,
            source_evidence_ref="turn:test",
            confirmation_status=ConfirmationStatus.CONFIRMED,
            verification_status=FactVerificationStatus.USER_CONFIRMED,
        ),
    )
    facts[schema.fact_key] = rec


def test_every_supported_operator_and_nested_logic() -> None:
    schemas = _all_operator_schemas()
    facts: dict[str, BusinessFactRecord] = {}
    _confirm_fact(facts, schemas["amount"], "5000000.00")
    _confirm_fact(facts, schemas["count"], 10)
    _confirm_fact(facts, schemas["active"], True)
    _confirm_fact(facts, schemas["sector"], "mfg")
    _confirm_fact(facts, schemas["tags"], ["export", "iso"])
    _confirm_fact(facts, schemas["notes"], None, is_null=True)

    checks = [
        (LeafCondition(op=RuleOperator.EQ, fact_key="sector", value="mfg"), LogicalValue.TRUE),
        (LeafCondition(op=RuleOperator.NEQ, fact_key="sector", value="trade"), LogicalValue.TRUE),
        (LeafCondition(op=RuleOperator.GT, fact_key="count", value=9), LogicalValue.TRUE),
        (LeafCondition(op=RuleOperator.GT, fact_key="count", value=10), LogicalValue.FALSE),
        (LeafCondition(op=RuleOperator.GTE, fact_key="count", value=10), LogicalValue.TRUE),
        (
            LeafCondition(op=RuleOperator.LT, fact_key="amount", value="5000000.01"),
            LogicalValue.TRUE,
        ),
        (
            LeafCondition(op=RuleOperator.LTE, fact_key="amount", value="5000000.00"),
            LogicalValue.TRUE,
        ),
        (
            LeafCondition(op=RuleOperator.IN, fact_key="sector", value=["mfg", "svc"]),
            LogicalValue.TRUE,
        ),
        (
            LeafCondition(op=RuleOperator.NOT_IN, fact_key="sector", value=["trade"]),
            LogicalValue.TRUE,
        ),
        (LeafCondition(op=RuleOperator.IS_TRUE, fact_key="active"), LogicalValue.TRUE),
        (LeafCondition(op=RuleOperator.IS_FALSE, fact_key="active"), LogicalValue.FALSE),
        (
            LeafCondition(op=RuleOperator.CONTAINS, fact_key="tags", value="export"),
            LogicalValue.TRUE,
        ),
        (
            LeafCondition(op=RuleOperator.NOT_CONTAINS, fact_key="tags", value="craft"),
            LogicalValue.TRUE,
        ),
        (LeafCondition(op=RuleOperator.EXISTS, fact_key="notes"), LogicalValue.FALSE),
        (LeafCondition(op=RuleOperator.NOT_EXISTS, fact_key="notes"), LogicalValue.TRUE),
        (LeafCondition(op=RuleOperator.EXISTS, fact_key="sector"), LogicalValue.TRUE),
    ]
    for cond, expected in checks:
        assert evaluate_condition(cond, facts, schemas) == expected

    # Nested AND / OR / NOT expression with unknown short-circuiting
    nested = AndCondition(
        conditions=[
            OrCondition(
                conditions=[
                    LeafCondition(op=RuleOperator.EQ, fact_key="sector", value="mfg"),
                    LeafCondition(op=RuleOperator.EQ, fact_key="sector", value="trade"),
                ]
            ),
            NotCondition(condition=LeafCondition(op=RuleOperator.IS_FALSE, fact_key="active")),
        ]
    )
    assert evaluate_condition(nested, facts, schemas) == LogicalValue.TRUE


def test_exact_threshold_boundaries_with_decimal_precision() -> None:
    manifest = build_synthetic_rule_manifest()
    base_facts: dict[str, BusinessFactRecord] = {}
    schemas = manifest.fact_schemas
    _confirm_fact(base_facts, schemas["enterprise_sector"], "service")
    _confirm_fact(base_facts, schemas["premises_ownership_type"], "owned")
    _confirm_fact(base_facts, schemas["in_prohibited_heritage_zone"], False)
    _confirm_fact(base_facts, schemas["employee_count"], 10)

    # Exact boundary: 5000000.00 and 10 employees -> MICRO
    _confirm_fact(base_facts, schemas["annual_turnover_inr"], "5000000.00")
    snap_at_bound = PathDeltaEngine.evaluate(
        case_id="c-bound",
        case_revision=1,
        manifest=manifest,
        facts=base_facts,
        evidence_items=[],
    )
    assert snap_at_bound.evaluated_pathway == "PATHWAY_MICRO_EXEMPT_FILING"

    # 1 paisa above boundary: 5000000.01 -> STANDARD
    _confirm_fact(base_facts, schemas["annual_turnover_inr"], "5000000.01")
    snap_above = PathDeltaEngine.evaluate(
        case_id="c-bound",
        case_revision=2,
        manifest=manifest,
        facts=base_facts,
        evidence_items=[],
    )
    assert snap_above.evaluated_pathway == "PATHWAY_STANDARD_REGISTRATION"

    # Exact 50000000.00 -> STANDARD; 50000000.01 -> HIGH IMPACT
    _confirm_fact(base_facts, schemas["annual_turnover_inr"], "50000000.00")
    assert (
        PathDeltaEngine.evaluate(
            case_id="c-bound",
            case_revision=3,
            manifest=manifest,
            facts=base_facts,
            evidence_items=[],
        ).evaluated_pathway
        == "PATHWAY_STANDARD_REGISTRATION"
    )
    _confirm_fact(base_facts, schemas["annual_turnover_inr"], "50000000.01")
    assert (
        PathDeltaEngine.evaluate(
            case_id="c-bound",
            case_revision=4,
            manifest=manifest,
            facts=base_facts,
            evidence_items=[],
        ).evaluated_pathway
        == "PATHWAY_HIGH_IMPACT_PERMIT"
    )


def test_invalid_rule_schemas_cycles_and_synthetic_isolation() -> None:
    schemas = _all_operator_schemas()

    def make_rule(
        rule_id: str,
        deps: list[str] | None = None,
        op: RuleOperator = RuleOperator.EQ,
        fact_key: str = "sector",
        value: object = "mfg",
        req_code: str | None = None,
        review_status: RuleReviewStatus = RuleReviewStatus.ACTIVE,
        source_ref: str = "SYNTHETIC-SRC",
    ) -> DeterministicRule:
        return DeterministicRule(
            rule_id=rule_id,
            rule_version="1.0.0",
            journey_id="SYN-J",
            journey_version="1.0.0",
            environment_classification=EnvironmentClassification.SYNTHETIC_DEV,
            required_facts=[fact_key],
            condition=LeafCondition(op=op, fact_key=fact_key, value=value),
            output_requirements=[
                RuleOutputRequirement(
                    requirement_code=req_code or f"REQ-{rule_id}",
                    title="Synthetic Req",
                )
            ],
            rule_dependencies=deps or [],
            source_reference=source_ref,
            clause_reference="SYN-CL-1",
            review_status=review_status,
        )

    # 1. Cyclic dependency rejected
    cyclic_manifest = RuleManifest(
        ruleset_id="RS-CYC",
        ruleset_version="1.0.0",
        journey_id="SYN-J",
        journey_version="1.0.0",
        title="Cyclic",
        is_synthetic=True,
        environment_classification=EnvironmentClassification.SYNTHETIC_DEV,
        watermark_text="SYNTHETIC PROTOTYPE - TEST",
        fact_schemas=schemas,
        rules=[make_rule("R1", deps=["R2"]), make_rule("R2", deps=["R1"])],
    )
    with pytest.raises(DomainValidationError, match="Cyclic dependency"):
        validate_rule_manifest(cyclic_manifest)

    # 2. Invalid operator for data type rejected
    bad_op_manifest = cyclic_manifest.model_copy(
        update={
            "rules": [
                make_rule("R1", op=RuleOperator.GT, fact_key="sector", value="mfg"),
            ]
        }
    )
    with pytest.raises(DomainValidationError, match="Ordering operator"):
        validate_rule_manifest(bad_op_manifest)

    # 3. Draft rule refused at runtime validation
    draft_manifest = cyclic_manifest.model_copy(
        update={"rules": [make_rule("R1", review_status=RuleReviewStatus.DRAFT)]}
    )
    with pytest.raises(DomainValidationError, match="review_status='draft'"):
        validate_rule_manifest(draft_manifest)

    # 4. Synthetic rules blocked in production or official journey mode
    prod_settings = Settings(_env_file=None, app_env="production")
    with pytest.raises(EnvironmentIsolationError, match="Synthetic rules cannot be activated"):
        validate_rule_manifest(build_synthetic_rule_manifest(), settings=prod_settings)

    official_settings = Settings(
        _env_file=None,
        app_env="development",
        organizer_journey_confirmed=True,
    )
    with pytest.raises(EnvironmentIsolationError, match="Synthetic rules cannot be activated"):
        validate_rule_manifest(build_synthetic_rule_manifest(), settings=official_settings)


@given(
    sector=st.sampled_from(["manufacturing", "trading", "service", "hybrid_artisanal_digital"]),
    initial_turnover_paise=st.integers(min_value=100_000_00, max_value=80_000_000_00),
    updated_turnover_paise=st.integers(min_value=100_000_00, max_value=80_000_000_00),
    initial_employees=st.integers(min_value=1, max_value=50),
    updated_employees=st.integers(min_value=1, max_value=50),
    premises=st.sampled_from(["owned", "leased_industrial", "home_based"]),
    solvents=st.booleans(),
    automated=st.booleans(),
)
def test_property_incremental_equals_full_evaluation_and_deterministic(
    sector: str,
    initial_turnover_paise: int,
    updated_turnover_paise: int,
    initial_employees: int,
    updated_employees: int,
    premises: str,
    solvents: bool,
    automated: bool,
) -> None:
    """Property-based verification: incremental PathDelta == full evaluation on any transition."""
    manifest = build_synthetic_rule_manifest()
    schemas = manifest.fact_schemas
    facts: dict[str, BusinessFactRecord] = {}

    _confirm_fact(facts, schemas["enterprise_sector"], sector)
    _confirm_fact(facts, schemas["annual_turnover_inr"], f"{initial_turnover_paise / 100:.2f}")
    _confirm_fact(facts, schemas["employee_count"], initial_employees)
    _confirm_fact(facts, schemas["premises_ownership_type"], premises)
    _confirm_fact(facts, schemas["in_prohibited_heritage_zone"], False)
    _confirm_fact(facts, schemas["uses_hazardous_solvents"], solvents)
    _confirm_fact(facts, schemas["uses_automated_machinery"], automated)

    evidence = [
        EvidenceSubmissionRecord(
            case_id="prop-case",
            evidence_type="synthetic_identity_declaration",
            title="Synthetic ID",
            status="verified",
        )
    ]

    snap1 = PathDeltaEngine.evaluate(
        case_id="prop-case",
        case_revision=1,
        manifest=manifest,
        facts=facts,
        evidence_items=evidence,
    )

    # Mutate two facts sequentially and compare incremental vs full evaluation
    _confirm_fact(facts, schemas["annual_turnover_inr"], f"{updated_turnover_paise / 100:.2f}")
    snap_inc = PathDeltaEngine.evaluate(
        case_id="prop-case",
        case_revision=2,
        manifest=manifest,
        facts=facts,
        evidence_items=evidence,
        previous_snapshot=snap1,
        trigger_reason="fact_changed:annual_turnover_inr",
        trigger_fact_key="annual_turnover_inr",
    )

    _confirm_fact(facts, schemas["employee_count"], updated_employees)
    snap_inc_2 = PathDeltaEngine.evaluate(
        case_id="prop-case",
        case_revision=3,
        manifest=manifest,
        facts=facts,
        evidence_items=evidence,
        previous_snapshot=snap_inc,
        trigger_reason="fact_changed:employee_count",
        trigger_fact_key="employee_count",
    )

    snap_full = PathDeltaEngine.evaluate(
        case_id="prop-case",
        case_revision=3,
        manifest=manifest,
        facts=facts,
        evidence_items=evidence,
    )
    snap_full_repeat = PathDeltaEngine.evaluate(
        case_id="prop-case",
        case_revision=3,
        manifest=manifest,
        facts=facts,
        evidence_items=evidence,
    )

    assert snap_inc_2.evaluated_pathway == snap_full.evaluated_pathway
    assert snap_inc_2.ledger_items == snap_full.ledger_items
    assert snap_full.ledger_items == snap_full_repeat.ledger_items
    for rid, res in snap_full.rule_results.items():
        assert snap_inc_2.rule_results[rid].applicability_result == res.applicability_result
        assert snap_inc_2.rule_results[rid].condition_result == res.condition_result

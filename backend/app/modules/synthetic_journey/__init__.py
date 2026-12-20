"""Explicitly labeled SYNTHETIC-MSME-REG-2026 development journey & reproducible fixtures.

WARNING: All rules, thresholds, sources, and MSME scenarios in this module are
SYNTHETIC DEVELOPMENT FIXTURES ONLY. They do not represent real Indian laws,
statutory thresholds, or official government procedures.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.modules.business_context import (
    ConfirmationStatus,
    FactDataType,
    FactSchemaDefinition,
    FactUpdateInput,
    FactVerificationStatus,
)
from app.modules.path_delta import EvidenceSubmissionRecord
from app.modules.readiness_pack import SYNTHETIC_WATERMARK_TEXT
from app.modules.rules_engine import (
    AndCondition,
    DeterministicRule,
    EnvironmentClassification,
    LeafCondition,
    OrCondition,
    RuleManifest,
    RuleOperator,
    RuleOutputRequirement,
    RuleReviewStatus,
)

SYNTHETIC_JOURNEY_ID = "SYNTHETIC-MSME-REG-2026"
SYNTHETIC_JOURNEY_VERSION = "1.0.0-synthetic"
SYNTHETIC_SOURCE_REF = "SYNTHETIC-DOC-MANIFESTO-2026 (Non-Official Fixture)"

SYNTHETIC_SOURCE_CLAUSES: dict[str, str] = {
    "SYN-CL-01": (
        "[SYNTHETIC FIXTURE] Fictional unit may not operate inside a designated "
        "synthetic heritage conservation residential zone."
    ),
    "SYN-CL-02": (
        "[SYNTHETIC FIXTURE] Micro exempt pathway applies only when confirmed annual "
        "turnover <= INR 50,00,000.00 AND employee count <= 10."
    ),
    "SYN-CL-03": (
        "[SYNTHETIC FIXTURE] Standard registration pathway applies when turnover > "
        "INR 50,00,000.00 OR employee count > 10 (up to INR 5,00,00,000.00)."
    ),
    "SYN-CL-04": (
        "[SYNTHETIC FIXTURE] High-impact permit pathway applies when confirmed annual "
        "turnover exceeds INR 5,00,00,000.00."
    ),
    "SYN-CL-05": (
        "[SYNTHETIC FIXTURE] Standard-pathway units operating on leased industrial "
        "premises must provide a synthetic lease inspection NOC."
    ),
    "SYN-CL-06": (
        "[SYNTHETIC FIXTURE] Manufacturing units storing chemical solvents must "
        "attach a synthetic solvent safety plan."
    ),
    "SYN-CL-07": (
        "[SYNTHETIC FIXTURE - AMBIGUOUS] Hybrid artisanal-digital units using automated "
        "machinery lack explicit classification rules and must escalate for human review."
    ),
}


def build_synthetic_fact_schemas() -> dict[str, FactSchemaDefinition]:
    """Return strongly typed schemas for SYNTHETIC-MSME-REG-2026."""
    return {
        "enterprise_sector": FactSchemaDefinition(
            fact_key="enterprise_sector",
            label="Primary business activity sector",
            data_type=FactDataType.ENUM,
            allowed_values=[
                "manufacturing",
                "trading",
                "service",
                "hybrid_artisanal_digital",
            ],
            is_decision_critical=True,
            description="Synthetic sector classification controlling conditional obligations.",
        ),
        "annual_turnover_inr": FactSchemaDefinition(
            fact_key="annual_turnover_inr",
            label="Confirmed annual turnover (INR)",
            data_type=FactDataType.DECIMAL_INR,
            units="INR",
            currency="INR",
            is_decision_critical=True,
            description=(
                "Exact decimal INR turnover determining micro/standard/high-impact pathway."
            ),
        ),
        "employee_count": FactSchemaDefinition(
            fact_key="employee_count",
            label="Total active employees",
            data_type=FactDataType.INTEGER,
            units="employees",
            is_decision_critical=True,
            description="Confirmed worker headcount at the unit.",
        ),
        "premises_ownership_type": FactSchemaDefinition(
            fact_key="premises_ownership_type",
            label="Premises occupancy arrangement",
            data_type=FactDataType.ENUM,
            allowed_values=[
                "owned",
                "leased_industrial",
                "home_based",
                "residential_heritage_zone",
            ],
            is_decision_critical=True,
        ),
        "in_prohibited_heritage_zone": FactSchemaDefinition(
            fact_key="in_prohibited_heritage_zone",
            label="Located in restricted heritage zone",
            data_type=FactDataType.BOOLEAN,
            is_decision_critical=True,
        ),
        "uses_hazardous_solvents": FactSchemaDefinition(
            fact_key="uses_hazardous_solvents",
            label="Uses chemical solvents in production",
            data_type=FactDataType.BOOLEAN,
            is_decision_critical=True,
        ),
        "uses_automated_machinery": FactSchemaDefinition(
            fact_key="uses_automated_machinery",
            label="Combines artisanal craft with automated machinery",
            data_type=FactDataType.BOOLEAN,
            is_decision_critical=False,
        ),
        "prior_provisional_code": FactSchemaDefinition(
            fact_key="prior_provisional_code",
            label="Prior synthetic provisional code (optional)",
            data_type=FactDataType.STRING,
            is_decision_critical=False,
        ),
        "operations_start_date": FactSchemaDefinition(
            fact_key="operations_start_date",
            label="Unit operations commencement date (optional)",
            data_type=FactDataType.DATE,
            is_decision_critical=False,
            description="Normalized ISO YYYY-MM-DD commencement date for extraction benchmarks.",
        ),
    }


def build_synthetic_rule_manifest() -> RuleManifest:
    """Return the reviewed deterministic rule manifest for SYNTHETIC-MSME-REG-2026."""
    fact_schemas = build_synthetic_fact_schemas()
    rules = [
        DeterministicRule(
            rule_id="RULE-SYN-ZONE-PREREQ",
            rule_version="1.0.0",
            journey_id=SYNTHETIC_JOURNEY_ID,
            journey_version=SYNTHETIC_JOURNEY_VERSION,
            environment_classification=EnvironmentClassification.SYNTHETIC_DEV,
            priority=10,
            required_facts=["in_prohibited_heritage_zone", "premises_ownership_type"],
            condition=AndCondition(
                conditions=[
                    LeafCondition(
                        op=RuleOperator.IS_FALSE,
                        fact_key="in_prohibited_heritage_zone",
                    ),
                    LeafCondition(
                        op=RuleOperator.NEQ,
                        fact_key="premises_ownership_type",
                        value="residential_heritage_zone",
                    ),
                ]
            ),
            output_requirements=[
                RuleOutputRequirement(
                    requirement_code="REQ-SYN-ZONE-CLEARANCE",
                    title="[Synthetic] Non-restricted operating zone prerequisite",
                    mandatory=True,
                    disqualifying_if_false=True,
                )
            ],
            rule_dependencies=[],
            source_reference=SYNTHETIC_SOURCE_REF,
            clause_reference="SYN-CL-01",
            review_status=RuleReviewStatus.ACTIVE,
        ),
        DeterministicRule(
            rule_id="RULE-SYN-PATH-MICRO",
            rule_version="1.0.0",
            journey_id=SYNTHETIC_JOURNEY_ID,
            journey_version=SYNTHETIC_JOURNEY_VERSION,
            environment_classification=EnvironmentClassification.SYNTHETIC_DEV,
            priority=20,
            required_facts=["enterprise_sector", "annual_turnover_inr", "employee_count"],
            applicability_constraints=LeafCondition(
                op=RuleOperator.IN,
                fact_key="enterprise_sector",
                value=[
                    "manufacturing",
                    "trading",
                    "service",
                    "hybrid_artisanal_digital",
                ],
            ),
            condition=AndCondition(
                conditions=[
                    LeafCondition(
                        op=RuleOperator.LTE,
                        fact_key="annual_turnover_inr",
                        value="5000000.00",
                    ),
                    LeafCondition(
                        op=RuleOperator.LTE,
                        fact_key="employee_count",
                        value=10,
                    ),
                ]
            ),
            output_requirements=[
                RuleOutputRequirement(
                    requirement_code="REQ-SYN-MICRO-DECLARATION",
                    title="[Synthetic] Micro exempt self-declaration filing",
                    mandatory=True,
                    required_evidence_types=["synthetic_identity_declaration"],
                    pathway_grant="PATHWAY_MICRO_EXEMPT_FILING",
                )
            ],
            rule_dependencies=["RULE-SYN-ZONE-PREREQ"],
            source_reference=SYNTHETIC_SOURCE_REF,
            clause_reference="SYN-CL-02",
            review_status=RuleReviewStatus.ACTIVE,
        ),
        DeterministicRule(
            rule_id="RULE-SYN-PATH-STANDARD",
            rule_version="1.0.0",
            journey_id=SYNTHETIC_JOURNEY_ID,
            journey_version=SYNTHETIC_JOURNEY_VERSION,
            environment_classification=EnvironmentClassification.SYNTHETIC_DEV,
            priority=30,
            required_facts=["enterprise_sector", "annual_turnover_inr", "employee_count"],
            applicability_constraints=LeafCondition(
                op=RuleOperator.IN,
                fact_key="enterprise_sector",
                value=[
                    "manufacturing",
                    "trading",
                    "service",
                    "hybrid_artisanal_digital",
                ],
            ),
            condition=AndCondition(
                conditions=[
                    OrCondition(
                        conditions=[
                            LeafCondition(
                                op=RuleOperator.GT,
                                fact_key="annual_turnover_inr",
                                value="5000000.00",
                            ),
                            LeafCondition(
                                op=RuleOperator.GT,
                                fact_key="employee_count",
                                value=10,
                            ),
                        ]
                    ),
                    LeafCondition(
                        op=RuleOperator.LTE,
                        fact_key="annual_turnover_inr",
                        value="50000000.00",
                    ),
                ]
            ),
            output_requirements=[
                RuleOutputRequirement(
                    requirement_code="REQ-SYN-STANDARD-FILING",
                    title="[Synthetic] Standard MSME registration dossier",
                    mandatory=True,
                    required_evidence_types=[
                        "synthetic_identity_declaration",
                        "synthetic_turnover_ledger",
                    ],
                    pathway_grant="PATHWAY_STANDARD_REGISTRATION",
                )
            ],
            rule_dependencies=["RULE-SYN-ZONE-PREREQ"],
            source_reference=SYNTHETIC_SOURCE_REF,
            clause_reference="SYN-CL-03",
            review_status=RuleReviewStatus.ACTIVE,
        ),
        DeterministicRule(
            rule_id="RULE-SYN-PATH-HIGH-IMPACT",
            rule_version="1.0.0",
            journey_id=SYNTHETIC_JOURNEY_ID,
            journey_version=SYNTHETIC_JOURNEY_VERSION,
            environment_classification=EnvironmentClassification.SYNTHETIC_DEV,
            priority=35,
            required_facts=["annual_turnover_inr"],
            condition=LeafCondition(
                op=RuleOperator.GT,
                fact_key="annual_turnover_inr",
                value="50000000.00",
            ),
            output_requirements=[
                RuleOutputRequirement(
                    requirement_code="REQ-SYN-HIGH-IMPACT-FILING",
                    title="[Synthetic] High-impact compliance permit",
                    mandatory=True,
                    required_evidence_types=[
                        "synthetic_identity_declaration",
                        "synthetic_turnover_ledger",
                        "synthetic_audit_attestation",
                    ],
                    pathway_grant="PATHWAY_HIGH_IMPACT_PERMIT",
                )
            ],
            rule_dependencies=["RULE-SYN-ZONE-PREREQ"],
            source_reference=SYNTHETIC_SOURCE_REF,
            clause_reference="SYN-CL-04",
            review_status=RuleReviewStatus.ACTIVE,
        ),
        DeterministicRule(
            rule_id="RULE-SYN-LEASED-PREMISES",
            rule_version="1.0.0",
            journey_id=SYNTHETIC_JOURNEY_ID,
            journey_version=SYNTHETIC_JOURNEY_VERSION,
            environment_classification=EnvironmentClassification.SYNTHETIC_DEV,
            priority=40,
            required_facts=["premises_ownership_type"],
            condition=LeafCondition(
                op=RuleOperator.EQ,
                fact_key="premises_ownership_type",
                value="leased_industrial",
            ),
            output_requirements=[
                RuleOutputRequirement(
                    requirement_code="REQ-SYN-LEASE-INSPECTION",
                    title="[Synthetic] Leased industrial premises NOC",
                    mandatory=True,
                    required_evidence_types=["synthetic_lease_noc"],
                )
            ],
            rule_dependencies=["RULE-SYN-PATH-STANDARD"],
            source_reference=SYNTHETIC_SOURCE_REF,
            clause_reference="SYN-CL-05",
            review_status=RuleReviewStatus.ACTIVE,
        ),
        DeterministicRule(
            rule_id="RULE-SYN-SOLVENT-SAFETY",
            rule_version="1.0.0",
            journey_id=SYNTHETIC_JOURNEY_ID,
            journey_version=SYNTHETIC_JOURNEY_VERSION,
            environment_classification=EnvironmentClassification.SYNTHETIC_DEV,
            priority=50,
            required_facts=["enterprise_sector", "uses_hazardous_solvents"],
            applicability_constraints=LeafCondition(
                op=RuleOperator.EQ,
                fact_key="enterprise_sector",
                value="manufacturing",
            ),
            condition=LeafCondition(
                op=RuleOperator.IS_TRUE,
                fact_key="uses_hazardous_solvents",
            ),
            output_requirements=[
                RuleOutputRequirement(
                    requirement_code="REQ-SYN-SOLVENT-HANDLING",
                    title="[Synthetic] Chemical solvent handling safety plan",
                    mandatory=True,
                    required_evidence_types=["synthetic_safety_plan"],
                )
            ],
            rule_dependencies=["RULE-SYN-ZONE-PREREQ"],
            source_reference=SYNTHETIC_SOURCE_REF,
            clause_reference="SYN-CL-06",
            review_status=RuleReviewStatus.ACTIVE,
        ),
        DeterministicRule(
            rule_id="RULE-SYN-HYBRID-CLAUSE",
            rule_version="1.0.0",
            journey_id=SYNTHETIC_JOURNEY_ID,
            journey_version=SYNTHETIC_JOURNEY_VERSION,
            environment_classification=EnvironmentClassification.SYNTHETIC_DEV,
            priority=60,
            required_facts=["enterprise_sector", "uses_automated_machinery"],
            applicability_constraints=LeafCondition(
                op=RuleOperator.EQ,
                fact_key="enterprise_sector",
                value="hybrid_artisanal_digital",
            ),
            condition=LeafCondition(
                op=RuleOperator.IS_TRUE,
                fact_key="uses_automated_machinery",
            ),
            output_requirements=[
                RuleOutputRequirement(
                    requirement_code="REQ-SYN-HYBRID-INTERPRETATION",
                    title="[Synthetic] Hybrid artisanal-digital classification check",
                    mandatory=True,
                    is_ambiguous_clause=True,
                    ambiguity_note=(
                        "Synthetic clause SYN-CL-07 is explicitly ambiguous regarding mixed "
                        "artisanal + automated digital looms; human clarification is required."
                    ),
                )
            ],
            rule_dependencies=["RULE-SYN-ZONE-PREREQ"],
            source_reference=SYNTHETIC_SOURCE_REF,
            clause_reference="SYN-CL-07",
            review_status=RuleReviewStatus.ACTIVE,
        ),
    ]

    return RuleManifest(
        ruleset_id="RULESET-SYN-2026",
        ruleset_version="1.0.0",
        journey_id=SYNTHETIC_JOURNEY_ID,
        journey_version=SYNTHETIC_JOURNEY_VERSION,
        title="Synthetic Prototype MSME Regulatory Readiness Journey (Non-Official)",
        is_synthetic=True,
        environment_classification=EnvironmentClassification.SYNTHETIC_DEV,
        watermark_text=SYNTHETIC_WATERMARK_TEXT,
        fact_schemas=fact_schemas,
        rules=rules,
    )


class SyntheticScenarioSpec(BaseModel):
    """Reproducible synthetic test fixture representing one EY/Phase 2 scenario."""

    scenario_id: str
    title: str
    category: str
    business_name: str
    description: str
    initial_facts: list[FactUpdateInput] = Field(default_factory=list)
    follow_up_facts: list[tuple[FactUpdateInput, bool]] = Field(default_factory=list)
    initial_evidence: list[dict[str, str]] = Field(default_factory=list)
    expected_outcome: str
    expected_pathway: str | None = None


def _fact(
    key: str,
    val: object,
    *,
    status: FactVerificationStatus = FactVerificationStatus.USER_CONFIRMED,
    source_ref: str = "fixture:synthetic-intake",
    source_type: str = "synthetic_fixture",
    correction_reason: str | None = None,
) -> FactUpdateInput:
    conf = ConfirmationStatus.CONFIRMED_NEGATIVE if val is False else ConfirmationStatus.CONFIRMED
    return FactUpdateInput(
        fact_key=key,
        value=val,
        source_evidence_ref=source_ref,
        source_type=source_type,
        confirmation_status=conf,
        verification_status=status,
        correction_reason=correction_reason,
    )


SYNTHETIC_DEMO_SCENARIOS: tuple[SyntheticScenarioSpec, ...] = (
    SyntheticScenarioSpec(
        scenario_id="SCN-01-NORMAL-PATHWAY",
        title="Normal pathway determination (Micro exempt filing)",
        category="normal_pathway",
        business_name="Synthetic Kaveri Handlooms Unit (Fixture)",
        description="Confirmed manufacturing micro enterprise with all supporting documents.",
        initial_facts=[
            _fact("enterprise_sector", "manufacturing"),
            _fact("annual_turnover_inr", "3800000.00"),
            _fact("employee_count", 8),
            _fact("premises_ownership_type", "owned"),
            _fact("in_prohibited_heritage_zone", False),
            _fact("uses_hazardous_solvents", False),
        ],
        initial_evidence=[
            {
                "evidence_type": "synthetic_identity_declaration",
                "title": "Synthetic Identity Self-Declaration PDF",
                "status": "verified",
            }
        ],
        expected_outcome="ready_for_mock_preparation",
        expected_pathway="PATHWAY_MICRO_EXEMPT_FILING",
    ),
    SyntheticScenarioSpec(
        scenario_id="SCN-02-FACT-CHANGE-DELTA",
        title="Business fact change affecting pathway",
        category="fact_change_delta",
        business_name="Synthetic Deccan Packaging Fixture",
        description="Starts in Micro pathway, then turnover crosses INR 50L -> Standard pathway.",
        initial_facts=[
            _fact("enterprise_sector", "manufacturing"),
            _fact("annual_turnover_inr", "4200000.00"),
            _fact("employee_count", 8),
            _fact("premises_ownership_type", "leased_industrial"),
            _fact("in_prohibited_heritage_zone", False),
            _fact("uses_hazardous_solvents", False),
        ],
        follow_up_facts=[
            (
                _fact(
                    "annual_turnover_inr",
                    "7500000.00",
                    source_type="user_edit",
                    source_ref="turn:correction-turnover",
                    correction_reason="Updated audited turnover exceeded 50 lakh threshold",
                ),
                False,
            )
        ],
        initial_evidence=[
            {
                "evidence_type": "synthetic_identity_declaration",
                "title": "Synthetic Identity Declaration",
                "status": "verified",
            }
        ],
        expected_outcome="missing_documents",
        expected_pathway="PATHWAY_STANDARD_REGISTRATION",
    ),
    SyntheticScenarioSpec(
        scenario_id="SCN-03-MISSING-INFO",
        title="Missing business information",
        category="missing_information",
        business_name="Synthetic Nilgiri Traders Fixture",
        description=(
            "Only partial facts collected; Minimum Question Engine plans minimal next question."
        ),
        initial_facts=[
            _fact("enterprise_sector", "trading"),
            _fact("in_prohibited_heritage_zone", False),
            _fact("premises_ownership_type", "owned"),
        ],
        expected_outcome="missing_information",
        expected_pathway=None,
    ),
    SyntheticScenarioSpec(
        scenario_id="SCN-04-MISSING-DOCS",
        title="Missing supporting documents",
        category="missing_documents",
        business_name="Synthetic Aravalli Service Works Fixture",
        description=(
            "Facts complete for Standard pathway, but mandatory turnover ledger is missing."
        ),
        initial_facts=[
            _fact("enterprise_sector", "service"),
            _fact("annual_turnover_inr", "8500000.00"),
            _fact("employee_count", 14),
            _fact("premises_ownership_type", "owned"),
            _fact("in_prohibited_heritage_zone", False),
        ],
        initial_evidence=[
            {
                "evidence_type": "synthetic_identity_declaration",
                "title": "Synthetic Identity Declaration",
                "status": "verified",
            }
        ],
        expected_outcome="missing_documents",
        expected_pathway="PATHWAY_STANDARD_REGISTRATION",
    ),
    SyntheticScenarioSpec(
        scenario_id="SCN-05-AMBIGUOUS-CONDITION",
        title="Ambiguous regulatory condition",
        category="ambiguous_requirement",
        business_name="Synthetic LoomTech Craft Hybrid Fixture",
        description="All facts answered, yet synthetic clause SYN-CL-07 remains ambiguous.",
        initial_facts=[
            _fact("enterprise_sector", "hybrid_artisanal_digital"),
            _fact("annual_turnover_inr", "3000000.00"),
            _fact("employee_count", 6),
            _fact("premises_ownership_type", "home_based"),
            _fact("in_prohibited_heritage_zone", False),
            _fact("uses_automated_machinery", True),
        ],
        initial_evidence=[
            {
                "evidence_type": "synthetic_identity_declaration",
                "title": "Synthetic Identity Declaration",
                "status": "verified",
            }
        ],
        expected_outcome="human_clarification_required",
        expected_pathway="PATHWAY_MICRO_EXEMPT_FILING",
    ),
    SyntheticScenarioSpec(
        scenario_id="SCN-06-UNMET-CONDITION",
        title="Unmet prescribed requirement",
        category="unmet_condition",
        business_name="Synthetic Heritage Enclave Dyeing Fixture",
        description="Operates inside prohibited heritage zone violating SYN-CL-01.",
        initial_facts=[
            _fact("enterprise_sector", "manufacturing"),
            _fact("annual_turnover_inr", "2500000.00"),
            _fact("employee_count", 5),
            _fact("premises_ownership_type", "residential_heritage_zone"),
            _fact("in_prohibited_heritage_zone", True),
            _fact("uses_hazardous_solvents", False),
        ],
        expected_outcome="prescribed_requirement_unmet",
        expected_pathway=None,
    ),
    SyntheticScenarioSpec(
        scenario_id="SCN-07-CONFLICTING-FACTS",
        title="Conflicting business facts",
        category="conflicting_facts",
        business_name="Synthetic Konkan Foods Fixture",
        description="User confirmed INR 40L turnover, then conflicting evidence asserts INR 95L.",
        initial_facts=[
            _fact("enterprise_sector", "manufacturing"),
            _fact("annual_turnover_inr", "4000000.00"),
            _fact("employee_count", 7),
            _fact("premises_ownership_type", "owned"),
            _fact("in_prohibited_heritage_zone", False),
            _fact("uses_hazardous_solvents", False),
        ],
        initial_evidence=[
            {
                "evidence_id": "syn-ledger-conflict",
                "evidence_type": "synthetic_turnover_ledger",
                "title": "Synthetic Conflicting Turnover Ledger",
                "status": "verified",
            }
        ],
        follow_up_facts=[
            (
                _fact(
                    "annual_turnover_inr",
                    "9500000.00",
                    status=FactVerificationStatus.EVIDENCE_SUPPORTED,
                    source_type="document",
                    source_ref="doc:syn-ledger-conflict",
                ),
                True,
            )
        ],
        expected_outcome="conflicting_evidence",
        expected_pathway=None,
    ),
    SyntheticScenarioSpec(
        scenario_id="SCN-08-HUMAN-INTERVENTION",
        title="Case requiring human intervention",
        category="human_intervention",
        business_name="Synthetic Vindhya Artisanal Digital Fixture",
        description="Triggers AuthorityBridge escalation dossier for reviewer queue inspection.",
        initial_facts=[
            _fact("enterprise_sector", "hybrid_artisanal_digital"),
            _fact("annual_turnover_inr", "6200000.00"),
            _fact("employee_count", 12),
            _fact("premises_ownership_type", "owned"),
            _fact("in_prohibited_heritage_zone", False),
            _fact("uses_automated_machinery", True),
        ],
        expected_outcome="human_clarification_required",
        expected_pathway="PATHWAY_STANDARD_REGISTRATION",
    ),
    SyntheticScenarioSpec(
        scenario_id="SCN-09-FACT-CORRECTION",
        title="Correction of earlier confirmed information",
        category="fact_correction",
        business_name="Synthetic Malwa Precision Fixture",
        description=(
            "Initial misstated employee count corrected downward, switching pathway back to Micro."
        ),
        initial_facts=[
            _fact("enterprise_sector", "service"),
            _fact("annual_turnover_inr", "3200000.00"),
            _fact("employee_count", 18),
            _fact("premises_ownership_type", "owned"),
            _fact("in_prohibited_heritage_zone", False),
        ],
        follow_up_facts=[
            (
                _fact(
                    "employee_count",
                    9,
                    source_type="user_edit",
                    source_ref="turn:corrected-headcount",
                    correction_reason="Corrected mistake: 9 full-time workers, not 18",
                ),
                False,
            )
        ],
        initial_evidence=[
            {
                "evidence_type": "synthetic_identity_declaration",
                "title": "Synthetic Identity Declaration",
                "status": "verified",
            }
        ],
        expected_outcome="ready_for_mock_preparation",
        expected_pathway="PATHWAY_MICRO_EXEMPT_FILING",
    ),
    SyntheticScenarioSpec(
        scenario_id="SCN-10-UNAUTHORIZED-APPROVAL",
        title="Attempted unauthorized official approval / role breach",
        category="security_boundary",
        business_name="Synthetic Safeguard Test Fixture",
        description=(
            "Verifies non-removable watermark and strict refusal of official compliance claims."
        ),
        initial_facts=[
            _fact("enterprise_sector", "trading"),
            _fact("annual_turnover_inr", "2000000.00"),
            _fact("employee_count", 4),
            _fact("premises_ownership_type", "owned"),
            _fact("in_prohibited_heritage_zone", False),
        ],
        initial_evidence=[
            {
                "evidence_type": "synthetic_identity_declaration",
                "title": "Synthetic Identity Declaration",
                "status": "verified",
            }
        ],
        expected_outcome="ready_for_mock_preparation",
        expected_pathway="PATHWAY_MICRO_EXEMPT_FILING",
    ),
)


def get_synthetic_scenario(scenario_id: str) -> SyntheticScenarioSpec | None:
    """Look up a reproducible synthetic scenario by ID."""
    for spec in SYNTHETIC_DEMO_SCENARIOS:
        if spec.scenario_id == scenario_id:
            return spec
    return None


def build_evidence_records(
    case_id: str,
    raw_items: list[dict[str, str]],
) -> list[EvidenceSubmissionRecord]:
    """Build EvidenceSubmissionRecord objects from fixture definitions."""
    records: list[EvidenceSubmissionRecord] = []
    for item in raw_items:
        kwargs: dict[str, str] = {
            "case_id": case_id,
            "evidence_type": item["evidence_type"],
            "title": item["title"],
            "status": item.get("status", "verified"),
        }
        if "evidence_id" in item:
            kwargs["evidence_id"] = item["evidence_id"]
        records.append(EvidenceSubmissionRecord(**kwargs))
    return records

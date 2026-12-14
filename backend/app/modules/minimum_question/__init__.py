"""Minimum Question Engine: dependency-driven deterministic clarification planner."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.modules.business_context import (
    BusinessFactRecord,
    FactSchemaDefinition,
    FactVerificationStatus,
)
from app.modules.regulatory_ledger import (
    LedgerRequirementState,
    RequirementApplicability,
)
from app.modules.rules_engine import (
    LogicalValue,
    RuleEvaluationResult,
    RuleManifest,
    collect_condition_fact_keys,
)


class QuestionTemplate(BaseModel):
    """Translation-ready deterministic question template for missing or unconfirmed facts."""

    template_id: str
    fact_key: str
    translation_key: str
    prompt_text: str
    language_code: str = "en-IN"
    expected_data_type: str
    allowed_values: list[str] = Field(default_factory=list)
    units: str | None = None
    currency: str | None = None


class NextQuestionPrompt(BaseModel):
    """Prioritized clarification prompt or explicit escalation signal."""

    fact_key: str | None = None
    prompt_text: str
    translation_key: str | None = None
    reason_requirement_codes: list[str] = Field(default_factory=list)
    blocking_rule_ids: list[str] = Field(default_factory=list)
    is_decision_critical: bool = True
    language_code: str = "en-IN"
    expected_data_type: str | None = None
    allowed_values: list[str] = Field(default_factory=list)
    units: str | None = None
    currency: str | None = None
    requires_human_escalation: bool = False
    escalation_reason: str | None = None


class QuestionPlanResult(BaseModel):
    """Complete deterministic clarification queue and escalation indicator."""

    next_question: NextQuestionPrompt | None = None
    pending_questions: list[NextQuestionPrompt] = Field(default_factory=list)
    excluded_inapplicable_facts: list[str] = Field(default_factory=list)
    already_confirmed_facts: list[str] = Field(default_factory=list)
    escalation_required: bool = False
    escalation_reason: str | None = None


DEFAULT_QUESTION_TEMPLATES: dict[str, QuestionTemplate] = {
    "enterprise_sector": QuestionTemplate(
        template_id="QT-SYN-SECTOR",
        fact_key="enterprise_sector",
        translation_key="question.synthetic.enterprise_sector",
        prompt_text=(
            "What is the primary synthetic business activity sector "
            "(manufacturing, trading, service, or hybrid_artisanal_digital)?"
        ),
        expected_data_type="enum",
        allowed_values=["manufacturing", "trading", "service", "hybrid_artisanal_digital"],
    ),
    "annual_turnover_inr": QuestionTemplate(
        template_id="QT-SYN-TURNOVER",
        fact_key="annual_turnover_inr",
        translation_key="question.synthetic.annual_turnover_inr",
        prompt_text="What is the confirmed annual turnover in Indian Rupees (INR)?",
        expected_data_type="decimal_inr",
        units="INR",
        currency="INR",
    ),
    "employee_count": QuestionTemplate(
        template_id="QT-SYN-EMPLOYEES",
        fact_key="employee_count",
        translation_key="question.synthetic.employee_count",
        prompt_text="How many full-time or shift workers are employed at the business unit?",
        expected_data_type="integer",
        units="employees",
    ),
    "premises_ownership_type": QuestionTemplate(
        template_id="QT-SYN-PREMISES",
        fact_key="premises_ownership_type",
        translation_key="question.synthetic.premises_ownership_type",
        prompt_text=(
            "What is the premises arrangement (owned, leased_industrial, home_based, "
            "or residential_heritage_zone)?"
        ),
        expected_data_type="enum",
        allowed_values=[
            "owned",
            "leased_industrial",
            "home_based",
            "residential_heritage_zone",
        ],
    ),
    "uses_hazardous_solvents": QuestionTemplate(
        template_id="QT-SYN-SOLVENTS",
        fact_key="uses_hazardous_solvents",
        translation_key="question.synthetic.uses_hazardous_solvents",
        prompt_text="Does the unit store or use chemical solvents during operations? (yes/no)",
        expected_data_type="boolean",
    ),
    "in_prohibited_heritage_zone": QuestionTemplate(
        template_id="QT-SYN-HERITAGE-ZONE",
        fact_key="in_prohibited_heritage_zone",
        translation_key="question.synthetic.in_prohibited_heritage_zone",
        prompt_text="Is the unit located inside a restricted residential heritage zone? (yes/no)",
        expected_data_type="boolean",
    ),
    "uses_automated_machinery": QuestionTemplate(
        template_id="QT-SYN-AUTOMATED",
        fact_key="uses_automated_machinery",
        translation_key="question.synthetic.uses_automated_machinery",
        prompt_text=(
            "Does the unit combine handloom/artisanal work with automated digital "
            "machines? (yes/no)"
        ),
        expected_data_type="boolean",
    ),
}


def build_question_template(schema: FactSchemaDefinition) -> QuestionTemplate:
    """Return reviewed question template for ``schema.fact_key`` or derive one safely."""
    if schema.fact_key in DEFAULT_QUESTION_TEMPLATES:
        return DEFAULT_QUESTION_TEMPLATES[schema.fact_key]
    return QuestionTemplate(
        template_id=f"QT-{schema.fact_key.upper()}",
        fact_key=schema.fact_key,
        translation_key=f"question.synthetic.{schema.fact_key}",
        prompt_text=f"Please provide and confirm: {schema.label}.",
        expected_data_type=schema.data_type.value,
        allowed_values=list(schema.allowed_values),
        units=schema.units,
        currency=schema.currency,
    )


class MinimumQuestionEngine:
    """Transparent dependency- and relevance-based clarification planner."""

    @staticmethod
    def plan_questions(
        *,
        manifest: RuleManifest,
        facts: dict[str, BusinessFactRecord],
        rule_results: dict[str, RuleEvaluationResult],
        ledger_items: list[LedgerRequirementState],
        language_code: str = "en-IN",
    ) -> QuestionPlanResult:
        """Select minimal prioritized unanswered facts and detect unresolvable ambiguity."""
        reverse_deps: dict[str, set[str]] = {r.rule_id: set() for r in manifest.rules}
        for rule in manifest.rules:
            for dep in rule.rule_dependencies:
                reverse_deps[dep].add(rule.rule_id)

        def is_fact_confirmed(fk: str) -> bool:
            rec = facts.get(fk)
            if rec is None or rec.verification_status == FactVerificationStatus.UNKNOWN:
                return False
            if (
                rec.verification_status == FactVerificationStatus.CONFLICTING
                or rec.has_open_contradictions()
            ):
                return False
            ver = rec.current_version()
            if ver is None:
                return False
            return ver.verification_status in {
                FactVerificationStatus.USER_CONFIRMED,
                FactVerificationStatus.EVIDENCE_SUPPORTED,
                FactVerificationStatus.DOCUMENT_SUPPORTED,
            }

        already_confirmed = sorted(fk for fk in manifest.fact_schemas if is_fact_confirmed(fk))

        # Collect facts needed by unresolved/unknown active rules, excluding inapplicable ones.
        candidate_facts: dict[str, dict[str, object]] = {}
        active_needed_facts: set[str] = set()
        ambiguous_unresolvable: list[str] = []

        for rule in manifest.rules:
            res = rule_results.get(rule.rule_id)
            if res is None:
                continue

            # Exclude rules already deterministically inapplicable or dependency-blocked
            if res.applicability_result == LogicalValue.FALSE:
                continue

            # Detect ambiguous clauses where all required facts are confirmed yet ambiguity remains
            has_ambiguous_req = any(req.is_ambiguous_clause for req in rule.output_requirements)
            if (
                has_ambiguous_req
                and res.applicability_result != LogicalValue.FALSE
                and not res.missing_facts
                and not res.unconfirmed_facts
                and not res.conflicting_facts
                and res.condition_result != LogicalValue.FALSE
            ):
                ambiguous_unresolvable.append(rule.rule_id)

            # Determine which facts still block this rule from resolving
            if res.applicability_result in {LogicalValue.UNKNOWN, LogicalValue.TRUE} and (
                res.condition_result == LogicalValue.UNKNOWN
                or res.applicability_result == LogicalValue.UNKNOWN
            ):
                relevant_keys = set(rule.required_facts)
                if rule.applicability_constraints is not None:
                    relevant_keys.update(
                        collect_condition_fact_keys(rule.applicability_constraints)
                    )
                relevant_keys.update(collect_condition_fact_keys(rule.condition))

                for fk in relevant_keys:
                    active_needed_facts.add(fk)
                    if is_fact_confirmed(fk):
                        continue
                    # Do not ask via intake if fact is already in conflict; resolve explicitly
                    rec = facts.get(fk)
                    if rec and (
                        rec.verification_status == FactVerificationStatus.CONFLICTING
                        or rec.has_open_contradictions()
                    ):
                        continue

                    entry = candidate_facts.setdefault(
                        fk,
                        {
                            "req_codes": set(),
                            "rule_ids": set(),
                            "min_priority": rule.priority,
                            "downstream_count": 0,
                            "grants_pathway": False,
                        },
                    )
                    for req in rule.output_requirements:
                        entry["req_codes"].add(req.requirement_code)  # type: ignore[union-attr]
                        if req.pathway_grant:
                            entry["grants_pathway"] = True
                    entry["rule_ids"].add(rule.rule_id)  # type: ignore[union-attr]
                    entry["min_priority"] = min(int(entry["min_priority"]), rule.priority)  # type: ignore[arg-type]
                    entry["downstream_count"] = max(
                        int(entry["downstream_count"]),  # type: ignore[arg-type]
                        len(reverse_deps.get(rule.rule_id, set())),
                    )

        excluded_inapplicable = sorted(
            fk
            for fk in manifest.fact_schemas
            if fk not in active_needed_facts and fk not in already_confirmed
        )

        # Transparent deterministic prioritization:
        # 1. Decision-critical / pathway-branching facts first
        # 2. Higher downstream rule fan-out
        # 3. Lower rule priority number (earlier stage)
        # 4. Lexicographic fact_key tie-breaker
        ranked_keys = sorted(
            candidate_facts.keys(),
            key=lambda fk: (
                0 if candidate_facts[fk]["grants_pathway"] else 1,
                0 if manifest.fact_schemas[fk].is_decision_critical else 1,
                -int(candidate_facts[fk]["downstream_count"]),  # type: ignore[arg-type]
                int(candidate_facts[fk]["min_priority"]),  # type: ignore[arg-type]
                fk,
            ),
        )

        pending_prompts: list[NextQuestionPrompt] = []
        for fk in ranked_keys:
            schema = manifest.fact_schemas[fk]
            template = build_question_template(schema)
            meta = candidate_facts[fk]
            pending_prompts.append(
                NextQuestionPrompt(
                    fact_key=fk,
                    prompt_text=template.prompt_text,
                    translation_key=template.translation_key,
                    reason_requirement_codes=sorted(meta["req_codes"]),  # type: ignore[arg-type]
                    blocking_rule_ids=sorted(meta["rule_ids"]),  # type: ignore[arg-type]
                    is_decision_critical=schema.is_decision_critical,
                    language_code=language_code,
                    expected_data_type=schema.data_type.value,
                    allowed_values=list(schema.allowed_values),
                    units=schema.units,
                    currency=schema.currency,
                )
            )

        # Check unresolved ambiguity / unmet conditions in ledger
        has_open_ambiguous_ledger = any(
            item.is_ambiguous and item.applicability == RequirementApplicability.UNRESOLVED
            for item in ledger_items
        )

        escalation_required = bool(
            ambiguous_unresolvable or (not pending_prompts and has_open_ambiguous_ledger)
        )
        escalation_reason = (
            f"Regulatory ambiguity in rule(s) {', '.join(sorted(set(ambiguous_unresolvable)))} "
            "cannot be resolved by further applicant clarification."
            if ambiguous_unresolvable
            else None
        )

        next_q = pending_prompts[0] if pending_prompts else None
        if next_q is None and escalation_required:
            next_q = NextQuestionPrompt(
                fact_key=None,
                prompt_text=(
                    "Factual answers are complete, but an ambiguous synthetic regulatory clause "
                    "requires human reviewer interpretation via AuthorityBridge."
                ),
                blocking_rule_ids=sorted(set(ambiguous_unresolvable)),
                is_decision_critical=True,
                language_code=language_code,
                requires_human_escalation=True,
                escalation_reason=escalation_reason,
            )

        return QuestionPlanResult(
            next_question=next_q,
            pending_questions=pending_prompts,
            excluded_inapplicable_facts=excluded_inapplicable,
            already_confirmed_facts=already_confirmed,
            escalation_required=escalation_required,
            escalation_reason=escalation_reason,
        )

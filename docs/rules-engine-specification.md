# RegReady AI — Declarative Rules Engine & PathDelta Specification (Phase 2)

> **Module Paths**:  
> - [rules_engine/evaluator.py](file:///d:/EY-Hackathon/backend/app/modules/rules_engine/evaluator.py)  
> - [business_context/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/modules/business_context/__init__.py)  
> - [path_delta/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/modules/path_delta/__init__.py)  
> - [regulatory_ledger/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/modules/regulatory_ledger/__init__.py)  
> - [minimum_question/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/modules/minimum_question/__init__.py)  
> - [evidence_graph/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/modules/evidence_graph/__init__.py)  
> - [readiness_pack/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/modules/readiness_pack/__init__.py)

---

## 1. Design Boundaries & Safety Invariants

1. **Zero Arbitrary Code Execution**: Rules are defined exclusively as closed Pydantic v2 discriminated unions (`AndCondition | OrCondition | NotCondition | LeafCondition` with `extra="forbid"`). `eval`, `exec`, `compile`, and dynamic Python strings are never supported.
2. **Zero LLM Rule Execution**: Rule validation, fact comparison, three-valued logic, PathDelta recomputation, and readiness classification are 100% deterministic Python.
3. **Exact Monetary Arithmetic**: Monetary fields (`decimal_inr`) normalize via `decimal.Decimal` quantized to 2 decimal places (`minor_units_paise` integer minor units). Raw Python `float` values are explicitly rejected at both Business Context intake and Rule Manifest validation.
4. **Environment Isolation**: `validate_rule_manifest()` checks `environment_classification` (`synthetic_dev` vs. `official_production`). When `app_env` is `staging`/`production` or `organizer_journey_confirmed=True`, `Settings.can_use_synthetic_rules` returns `False` and synthetic rule activation raises `EnvironmentIsolationError` (HTTP `403`).

---

## 2. Supported Operators & Type Compatibility

| Operator | Valid Fact Data Types | Semantics & Boundary Handling |
|----------|----------------------|-------------------------------|
| `eq`, `neq` | All scalar & enum types | Exact normalized equality / inequality |
| `gt`, `lt`, `gte`, `lte` | `decimal_inr`, `integer`, `date` | Exact `Decimal` / `int` / ISO `date` comparison |
| `in`, `not_in` | All scalar & enum types | Non-empty typed membership list check |
| `exists`, `not_exists` | All types (`value=None`) | `UNKNOWN` when fact unrecorded/unconfirmed; `FALSE`/`TRUE` when `is_explicit_null=True` |
| `is_true`, `is_false` | `boolean` only | Distinguishes confirmed positive (`True`) from `CONFIRMED_NEGATIVE` (`False`) |
| `contains`, `not_contains` | `string_list`, `string` | Set/substring membership check |
| `and`, `or`, `not` | Nested `ConditionNode` | Arbitrarily nested Boolean AST |

---

## 3. Three-Valued Logic & Conflict Propagation

Leaf and boolean nodes evaluate over `{TRUE, FALSE, UNKNOWN, CONFLICT}`:

- **Missing / Unconfirmed (`EXTRACTED` / `REJECTED` / unrecorded)**: Evaluates to `UNKNOWN`.
- **Contradictory (`CONFLICTING` or open `FactContradiction`)**: Evaluates to `CONFLICT`.
- **Explicit Null (`is_explicit_null=True`)**:
  - `exists` -> `FALSE`
  - `not_exists` -> `TRUE`
  - Value comparisons (`eq`, `gt`, etc.) -> `FALSE`
- **Combinators**:
  - `AND`: Any `FALSE` -> `FALSE`; else any `CONFLICT` -> `CONFLICT`; else any `UNKNOWN` -> `UNKNOWN`; else `TRUE`.
  - `OR`: Any `TRUE` -> `TRUE`; else any `CONFLICT` -> `CONFLICT`; else any `UNKNOWN` -> `UNKNOWN`; else `FALSE`.
  - `NOT`: `TRUE -> FALSE`, `FALSE -> TRUE`, `UNKNOWN -> UNKNOWN`, `CONFLICT -> CONFLICT`.

---

## 4. Rule Validation & Cycle Rejection

On load, `validate_rule_manifest()` verifies:
- `review_status` is `reviewed` or `active` (`draft` and `deprecated` rules are rejected).
- Every `rule_id` and `requirement_code` is unique.
- Non-empty `source_reference` and `clause_reference` on every rule.
- Every `fact_key` in `required_facts`, `applicability_constraints`, and `condition` exists in `fact_schemas`, and every leaf operator is valid for that fact's `FactDataType`.
- `topological_sort_rules()` executes Kahn's algorithm over `rule_dependencies` and rejects missing dependencies, self-dependencies, and cycles of any length.

---

## 5. Dependency-Based PathDelta Recomputation Algorithm

When a fact, document, or rule version changes (`expected_revision` + `idempotency_key` validated first):

1. **Immutable Version Append**: `BusinessContextManager.apply_fact_update()` writes a new `BusinessFactVersion` pointing `superseded_version_id` to the prior version (or preserves both versions in `FactContradiction` if flagged as conflicting).
2. **Affected Subgraph Discovery**: `PathDeltaEngine.find_affected_rule_ids()` finds all rules referencing the changed `fact_key` (or `changed_evidence_type` / `changed_rule_ids`) and computes the transitive closure forward along `rule_dependencies`.
3. **Selective Topological Recomputation**: Iterates rules in topological order; rules outside the closure reuse their cached `RuleEvaluationResult`, while affected rules re-evaluate. (Tested via Hypothesis to be 100% equivalent to full graph recomputation.)
4. **Ledger Mapping**: Translates each `RuleEvaluationResult` + `EvidenceSubmissionRecord` list into independent `Applicability` (`applicable`, `conditional`, `inapplicable`, `unresolved`) and `Fulfilment` (`satisfied`, `missing`, `unmet`, `conflicting`, `not_assessed`, `not_required`) states enforced by `VALID_STATE_COMBINATIONS`.
5. **Diff & Stale Draft Invalidation**: `compute_ledger_diff()` records `added`, `removed`, `applicability_changed`, and `fulfilment_changed` transitions. Any material diff or pathway change invalidates active `StructuredDecisionPack` records (`status = 'invalidated'`).
6. **Clarification, Evidence & Readiness**: Runs `MinimumQuestionEngine.plan_questions()`, builds `EvidenceGraphSnapshot` (setting `is_fully_supported = False` if any evidence or source reference is missing), classifies `ReadinessOutcome`, and appends an `AuditEventRecord`.

---

## 6. Minimum Question Engine Prioritization

`MinimumQuestionEngine.plan_questions()` inspects only rules where `applicability_result != FALSE`:
- Excludes confirmed facts and facts belonging solely to deterministically inapplicable branches (e.g., `uses_hazardous_solvents` is excluded for non-manufacturing businesses).
- Ranks unanswered facts deterministically by:
  1. Grants/controls pathway branch (`grants_pathway`)
  2. `is_decision_critical` flag
  3. Downstream dependent rule count (`-downstream_count`)
  4. Rule `priority` ascending, then lexicographic `fact_key`
- **Ambiguity Escalation**: If an `is_ambiguous_clause` rule remains unresolved after all its factual inputs are confirmed, stops questioning and flags `escalation_required = True` for `AuthorityBridge`.

---

## 7. Persistence, Optimistic Concurrency & Idempotency

- `expected_revision`: Every mutation checks `aggregate.case_revision == expected_revision` and returns HTTP `409 Conflict` (`revision_conflict`) on stale revisions.
- `idempotency_key`: Repeated identical requests with the same key return the stored case aggregate without duplicating versions or incrementing `case_revision`.
- **Production Fail-Closed**: `get_case_repository()` blocks `InMemoryDevCaseRepository` in `staging`/`production` and refuses operations until live PostgreSQL persistence is configured.

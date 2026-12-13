# RegReady AI — Synthetic Journey Specification (`SYNTHETIC-MSME-REG-2026`)

> **CRITICAL DISCLAIMER**: `SYNTHETIC-MSME-REG-2026` is a **synthetic, non-official development fixture** created solely to test and demonstrate RegReady AI's deterministic reasoning while the EY Techathon 7.0 organizer-prescribed MSME journey is pending confirmation. None of the thresholds, rule IDs, clause references, or fictional MSME names represent actual Indian statutory compliance requirements.

---

## 1. Synthetic Source Clauses (`SYNTHETIC-DOC-MANIFESTO-2026`)

| Clause Ref | Synthetic Rule ID | Synthetic Summary |
|------------|-------------------|-------------------|
| `SYN-CL-01` | `RULE-SYN-ZONE-PREREQ` | Fictional prerequisite prohibiting units inside designated synthetic heritage residential zones (`disqualifying_if_false=True`). |
| `SYN-CL-02` | `RULE-SYN-PATH-MICRO` | Micro exempt pathway when confirmed `annual_turnover_inr <= 5000000.00` AND `employee_count <= 10`. |
| `SYN-CL-03` | `RULE-SYN-PATH-STANDARD` | Standard registration pathway when `(turnover > 5000000.00 OR employee_count > 10)` AND `turnover <= 50000000.00`. |
| `SYN-CL-04` | `RULE-SYN-PATH-HIGH-IMPACT` | High-impact permit pathway when `annual_turnover_inr > 50000000.00`. |
| `SYN-CL-05` | `RULE-SYN-LEASED-PREMISES` | Depends on `RULE-SYN-PATH-STANDARD`; requires `synthetic_lease_noc` when `premises_ownership_type == "leased_industrial"`. |
| `SYN-CL-06` | `RULE-SYN-SOLVENT-SAFETY` | Applies only when `enterprise_sector == "manufacturing"`; requires `synthetic_safety_plan` if `uses_hazardous_solvents == True`. |
| `SYN-CL-07` | `RULE-SYN-HYBRID-CLAUSE` | Explicitly ambiguous clause (`is_ambiguous_clause=True`) for `hybrid_artisanal_digital` units using automated digital machines. |

---

## 2. Dependency Graph

```mermaid
flowchart TD
    Z["RULE-SYN-ZONE-PREREQ (SYN-CL-01)"] --> M["RULE-SYN-PATH-MICRO (SYN-CL-02)"]
    Z --> S["RULE-SYN-PATH-STANDARD (SYN-CL-03)"]
    Z --> H["RULE-SYN-PATH-HIGH-IMPACT (SYN-CL-04)"]
    Z --> SOL["RULE-SYN-SOLVENT-SAFETY (SYN-CL-06)"]
    Z --> HYB["RULE-SYN-HYBRID-CLAUSE (SYN-CL-07 - Ambiguous)"]
    S --> LP["RULE-SYN-LEASED-PREMISES (SYN-CL-05)"]
```

---

## 3. Reproducible Demonstration Scenarios

| Scenario ID | Scenario Name | Trigger / Key Condition | Expected Outcome | Expected Pathway |
|-------------|---------------|-------------------------|------------------|------------------|
| `SCN-01-NORMAL-PATHWAY` | Normal pathway determination | Micro manufacturing, verified declaration | `ready_for_mock_preparation` | `PATHWAY_MICRO_EXEMPT_FILING` |
| `SCN-02-FACT-CHANGE-DELTA` | Fact change affecting pathway | Turnover INR 42L -> 75L | `missing_documents` (+ invalidates v1 pack) | `PATHWAY_STANDARD_REGISTRATION` |
| `SCN-03-MISSING-INFO` | Missing business info | Only sector/zone/premises provided | `missing_information` | `None` (unresolved) |
| `SCN-04-MISSING-DOCS` | Missing supporting docs | Standard facts complete, turnover ledger absent | `missing_documents` | `PATHWAY_STANDARD_REGISTRATION` |
| `SCN-05-AMBIGUOUS-CONDITION` | Ambiguous regulatory condition | `hybrid_artisanal_digital` + `uses_automated_machinery=True` | `human_clarification_required` | `PATHWAY_MICRO_EXEMPT_FILING` |
| `SCN-06-UNMET-CONDITION` | Unmet prescribed requirement | `in_prohibited_heritage_zone=True` | `prescribed_requirement_unmet` | `None` |
| `SCN-07-CONFLICTING-FACTS` | Conflicting business facts | Confirmed INR 40L vs conflicting doc INR 95L | `conflicting_evidence` | `None` |
| `SCN-08-HUMAN-INTERVENTION` | Human intervention required | Ambiguous clause escalated to AuthorityBridge | `human_clarification_required` | `PATHWAY_STANDARD_REGISTRATION` |
| `SCN-09-FACT-CORRECTION` | Correction of earlier info | Employee count 18 -> corrected to 9 | `ready_for_mock_preparation` | `PATHWAY_MICRO_EXEMPT_FILING` |
| `SCN-10-UNAUTHORIZED-APPROVAL` | Prohibited approval / RBAC check | Authority guard + watermark verification | `ready_for_mock_preparation` (watermarked) | `PATHWAY_MICRO_EXEMPT_FILING` |

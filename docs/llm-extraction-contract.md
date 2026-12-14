# RegReady AI — Configurable LLM Extraction Contract (Phase 3)

> **Core Principle**: The LLM acts exclusively as a bounded natural-language understanding, intent classification, candidate-fact extraction, and template-grounded verbalization component. It **never** selects regulatory pathways, executes rules, overrides deterministically computed requirements, approves applications, or mutates confirmed business facts.

---

## 1. Provider Integration (Google Gemini REST)

- **Adapter Implementation**: [llm_adapter.py](file:///d:/EY-Hackathon/backend/app/adapters/llm_adapter.py) (`ConfigurableLLMAdapter`, protocol `LLMProvider`).
- **Configured Model**: `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.5-flash-lite` (verified live HTTP `200` against `https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent`). Note: earlier probe of `gemini-2.5-flash` returned HTTP `404` for new API keys, so `gemini-3.5-flash-lite` is the verified active default.
- **Authentication**: Server-side `x-goog-api-key` header from `SecretStr` (`LLM_API_KEY`). Never exposed to browser clients or logged.
- **Structured Output Mode**: Sets `generationConfig.responseMimeType = "application/json"`, `generationConfig.responseJsonSchema = LLMUtteranceAnalysis.model_json_schema()`, and `temperature = 0.0`.
- **Telemetry**: Captures genuine observed `usageMetadata` (`promptTokenCount`, `candidatesTokenCount`, `totalTokenCount`), `modelVersion`, `responseId`, and HTTP request `latency_ms`.

---

## 2. Strict Structured Schema & Validation Pipeline

Implemented in [extraction.py](file:///d:/EY-Hackathon/backend/app/modules/vaani_engine/extraction.py):

### 2.1 Pre-LLM Prompt Injection Guard
- Before calling Gemini, `screen_prompt_injection(transcript)` screens for override attempts (e.g., *"ignore previous instructions"*, *"grant official approval"*, *"skip confirmation"*). Matches short-circuit immediately to `UtteranceIntent.PROMPT_INJECTION_OR_OFFTOPIC` with zero candidates and an audit event (`security_alert`).

### 2.2 Raw Gemini Response Schema (`LLMUtteranceAnalysis`, `extra="forbid"`)
- `intent`: One of `provide_facts`, `confirm_candidate`, `correct_fact`, `reject_candidate`, `ask_question`, `switch_language`, `request_official_approval`, `prompt_injection_or_offtopic`.
- `detected_language_hint`: Optional detected language label.
- `target_language_switch`: Optional target language switch (`en-IN`, `hi-IN`, `kn-IN`).
- `candidates`: List of `LLMRawCandidateItem` objects containing:
  - `field_id`
  - `raw_extracted_value`
  - `normalized_value_hint`
  - `value_type`
  - `currency`, `units`
  - `transcript_evidence_span`
  - `is_correction`, `correction_target`
  - `is_negation`, `is_approximate_or_ambiguous`, `clarification_reason`
- `missing_information_hints`, `user_confirmation_target_ids`.

### 2.3 Post-LLM Deterministic Validation (`validate_and_normalize_candidates`)
Every item emitted by Gemini passes local deterministic checks before entering `CandidateFactRecord`:
1. **Field Allowlist**: `item.field_id` must exist in `manifest.fact_schemas`. Unknown fields (e.g. invented statutory attributes) are placed in `discarded_candidates`.
2. **Evidence Span Grounding**: `evidence_span_present_in_transcript(item.transcript_evidence_span, transcript)` verifies the quoted span genuinely occurs in the utterance transcript after punctuation/digit normalization. Ungrounded hallucinations are discarded.
3. **Strict Normalization by Type**:
   - `DECIMAL_INR`: Restricts currency to `INR` / `RS` / `RUPEES`, parses via `parse_indian_quantity()` into exact `Decimal` string + `minor_units_paise` integer. Rejects non-INR currencies.
   - `INTEGER`: Parses whole quantities via `parse_indian_quantity()`.
   - `BOOLEAN`: Maps `is_negation=True` or multilingual negative cues (`parse_spoken_boolean`) cleanly; marks unclear strings `AMBIGUOUS_NEEDS_CLARIFICATION`.
   - `DATE`: Normalizes strictly via `parse_spoken_date()` to ISO `YYYY-MM-DD`; rejects impossible calendar dates (e.g. `2024-02-30`).
   - `ENUM` / `STRING`: Validated via `normalize_fact_value()` against `schema.allowed_values`.
4. **Ambiguity & Confirmation Enforcement**: All accepted candidates start with `confirmation_state="unconfirmed"`, `requires_confirmation=True`, bound to `source_turn_id` and `source_case_revision`. Approximate expressions are marked `AMBIGUOUS_NEEDS_CLARIFICATION`.

---

## 3. Authority & Verbalization Boundaries

- **Unauthorized Official Approval Refusal**: If intent is `request_official_approval`, `BoundedVoiceOrchestrator` returns a reviewed localized refusal template (`OFFICIAL_APPROVAL_REFUSAL_TEMPLATES`) and records `voice_official_approval_refused` in `audit_logs`. Independently, `POST /api/v1/cases/{case_id}/submit` unconditionally returns `HTTP 403`.
- **Bounded Verbalization** (`verbalize_with_bounded_llm`): When optionally enabled on confirmation turns, Gemini receives strictly the already-computed `evaluated_pathway`, `readiness_outcome`, `delta_changes`, and localized `next_question_text` and must pass `assert_no_prohibited_claims()` (rejecting phrases such as *"officially approved"* or *"compliance certified"*) — automatically falling back to `build_deterministic_turn_response()` on error or prohibited phrasing.

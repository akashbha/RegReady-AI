# RegReady AI — System Architecture

> **Project**: RegReady AI — EY Techathon 7.0 ("AI for Every Business")  
> **Status**: Phase 5 Complete (Bounded LangGraph `StateGraph` + Persistent `workflow_checkpoints`, Multi-Page Watermarked PyMuPDF Artifacts, Interactive `EvidenceGraphViewer`; Migration `0007` Staged — Pending Remote Approval; `ORGANIZER_JOURNEY_CONFIRMED = false`)  
> **Last Updated**: 2026-12-16

---

## 1. Mission, Boundaries, and Guardrails

RegReady AI is a multilingual, voice-first **Government Interface Navigator** designed to guide a fictional Indian MSME through one organizer-prescribed regulatory journey and produce a source-grounded regulatory-readiness decision pack, watermarked mock application, or structured human escalation report.

### Hard Architectural Boundaries
1. **No generic chatbot mode**: Every interaction advances a stateful regulatory workflow (fact capture -> confirmation -> deterministic rules evaluation -> document verification -> readiness or escalation).
2. **Strict separation of LLM vs. Deterministic Logic**:
   - **LLM / Speech layer**: Speech-to-text, text-to-speech, candidate fact extraction, document OCR/field extraction, and source-grounded plain-language explanations.
   - **Deterministic Python Rules Engine**: Eligibility evaluation, threshold checks, requirement applicability, fulfilment tracking, PathDelta diffing, draft invalidation, and escalation triggers.
   - An LLM output can **never** directly change requirement applicability, certify compliance, or bypass critical-value confirmation.
3. **Synthetic vs. Official Data Separation**:
   - Until the EY Techathon 7.0 organizer-prescribed regulatory journey is officially supplied, all rulesets, regulatory clauses, thresholds, and MSME profiles are explicitly tagged `is_synthetic = true` (`SYNTHETIC_DEV_FIXTURE`).
4. **No Real Submissions or Certifications**:
   - All mock applications carry an explicit non-removable watermark (`SYNTHETIC PROTOTYPE — NOT FOR OFFICIAL SUBMISSION`) and no external government portal APIs are invoked.
5. **Honest Service Integration**:
   - Supabase, Sarvam STT/TTS, and LLM providers sit behind strict adapter interfaces. When credentials are absent, `/api/v1/health/services` explicitly reports `unconfigured` and blocks provider-dependent operations cleanly rather than returning fabricated results.

---

## 2. High-Level System Architecture

```mermaid
flowchart TB
    subgraph Client["Frontend (React + TypeScript + Vite + Tailwind + shadcn/ui)"]
        UI_Voice["Voice & Language Workspace (Vaani UI)"]
        UI_Case["Business Facts, Pathway, Checklist, Delta Views"]
        UI_Docs["Document Intake & Readiness / Mock Pack Views"]
        UI_Admin["Reviewer Workspace, Source Admin & Eval Dashboard"]
    end

    subgraph API["Backend API (FastAPI + Pydantic v2)"]
        Auth["Auth & RBAC Middleware (Supabase JWT)"]
        Val["Input Validation, File Guard & Prompt-Injection Screen"]
        Orch["LangGraph Bounded Workflow Orchestrator"]
        
        subgraph Core["Core Domain Modules"]
            M1["1. VaaniEngine"]
            M2["2. Business Context Manager"]
            M3["3. Minimum Question Engine"]
            M4["4. Knowledge Engine"]
            M5["5. PathDelta Engine"]
            M6["6. EvidenceGraph"]
            M7["7. Regulatory State Ledger"]
            M8["8. AuthorityBridge"]
            M9["9. Readiness Pack Generator"]
            M10["10. Evaluation Harness"]
        end

        subgraph Adapters["Replaceable Provider Adapters"]
            A_Speech["Sarvam Speech Adapter (STT/TTS)"]
            A_LLM["Configurable LLM Adapter"]
            A_Supa["Supabase DB / Storage / pgvector Adapter"]
        end
    end

    subgraph Data["Supabase Platform"]
        PG["PostgreSQL + pgvector + RLS"]
        SAuth["Supabase Auth (applicant / reviewer / admin)"]
        SStore["Private Storage Bucket (MSME Docs & Packs)"]
    end

    Client -->|HTTPS + Bearer JWT| API
    Orch --> Core
    M1 --> A_Speech
    M2 --> PG
    M4 --> A_LLM
    M4 --> PG
    M5 --> M7
    M6 --> PG
    M9 --> SStore
    Adapters --> Data
```

---

## 3. Core Modules & Responsibilities

| # | Module | Location (`backend/app/modules/`) | Core Responsibility |
|---|--------|-----------------------------------|---------------------|
| 1 | **VaaniEngine** | `vaani_engine/` | Audio intake metadata validation, Sarvam STT/TTS adapter orchestration, runtime language switching, code-mixed normalization, decision-critical number/threshold confirmation prompts, and text fallback. |
| 2 | **Business Context Manager** | `business_context/` | Immutable versioned business facts (`business_fact_versions`), normalized `Decimal`/paise monetary precision, missing/null/negative/conflicting state distinction, and contradiction tracking. |
| 3 | **Minimum Question Engine** | `minimum_question/` | Deterministic clarification planner inspecting unresolved rules, excluding inapplicable/confirmed facts, ranking decision-critical questions, and flagging unresolvable ambiguity. |
| 4 | **Knowledge Engine** | `knowledge_engine/` + `doc_intel/` | **SourceVault** draft/reviewed/active/superseded governance, PyMuPDF clause-aware chunking + scanned OCR dispatch (`GeminiVisionOCRBackend` / `TesseractOCRBackend`), `gemini-embedding-2` (dim `1536`), Hybrid RRF (`tsvector` + `pgvector` `<=>` + abstention), **CitationGuard**, and **DocIntel** PDF/JPEG/PNG quality/blur checks & speech-vs-doc contradiction detection. |
| 5 | **PathDelta Engine** | `path_delta/` + `rules_engine/` | Declarative Pydantic decision-table evaluation (`eval`-free, 3-valued logic + `CONFLICT`), transitive dependency recomputation, before/after diffs, and stale draft invalidation. |
| 6 | **EvidenceGraph** | `evidence_graph/` | Builds typed provenance graphs (`EvidenceNode`/`EvidenceEdge`) and `RequirementExplanation` objects verifying evidence completeness (`is_fully_supported`). |
| 7 | **Regulatory State Ledger** | `regulatory_ledger/` | Separates **applicability** (`applicable`, `conditional`, `inapplicable`, `unresolved`) from **fulfilment** (`satisfied`, `missing`, `unmet`, `conflicting`, `not_assessed`, `not_required`) with strict state-combination validation. |
| 8 | **AuthorityBridge** | `authority_bridge/` | Deterministic escalation triggers for ambiguous clauses, conflicting evidence, unmet conditions, or unsafe inputs; produces structured reviewer handoff packets (`escalation_cases`). |
| 9 | **Readiness Pack** | `readiness_pack/` | Deterministic Readiness Decision Engine classifying all 7 outcomes (`needs_clarification`..`ready_for_mock_preparation`), generating watermarked `StructuredDecisionPack` artifacts, and blocking prohibited compliance claims. |
| 10 | **Evaluation Harness** | `evaluation_harness/` | Executes real benchmark scenarios (happy path, changed fact, missing info, ambiguous clause, unmet condition, escalation, code-mixed, noise, number misrecognition, prompt injection, auth failure, API failure) and logs observed metrics without fabrication. |

---

## 4. Bounded Workflow Orchestration (LangGraph)

LangGraph is used purely for **bounded, resumable state orchestration** between deterministic steps and confirmed I/O nodes (never open-ended autonomous agent loops):

1. `ingest_input`: Receive audio or text turn; screen for prompt injection / control attempts; persist `conversation_turns`.
2. `transcribe_if_audio`: Invoke `VaaniEngine` (Sarvam STT) if audio; store raw transcript and allow user transcript correction.
3. `extract_candidate_facts`: Invoke LLM structured extraction (strict Pydantic schema) producing `extracted_candidate` facts + provenance span.
4. `check_critical_confirmation`: Interrupt/pause if any extracted fact is `is_decision_critical` (monetary figures, employee counts, dates, entity types, turnover/investment thresholds) or conflicts with an existing fact.
5. `evaluate_deterministic_rules`: Execute Python rules engine on confirmed/supported facts; update `Regulatory State Ledger` and compute `PathDelta` (invalidating outdated packs if pathway changed).
6. `decide_next_step`:
   - If escalation trigger fired -> `AuthorityBridge` (`escalated`).
   - If unanswered decision-critical facts remain -> `Minimum Question Engine` selects next minimal question -> synthesize TTS/text prompt.
   - If all applicable requirements resolved -> enable `Readiness Pack` generation.
7. `persist_checkpoint`: Save workflow state for seamless session pause/resume after interruption.

---

## 5. Frontend Architecture & Visual Identity

- **Stack**: React 18+, TypeScript, Vite, Tailwind CSS, shadcn/ui component architecture, React Router.
- **Visual Identity**: Calm forest-green (`#183D32` primary, `#235344` hover), warm ivory/parchment canvas (`#F8F7F2` background, `#FFFFFF` elevated surfaces), slate-charcoal ink (`#1A2420` primary text, `#52605A` secondary text), crisp 1px borders (`#DCE2DD`), and semantic regulatory badges (amber for conditional/confirmation needed, terracotta-red for conflict/escalation, moss-green for satisfied).
- **Mobile-First & Accessibility**:
  - Single-column priority on `< 768px` with large >= 56px voice capture button, clear transcript correction editor before confirming facts, high-contrast typography (`Plus Jakarta Sans` / `Inter` + `IBM Plex Mono` for clause IDs/fact hashes), `aria-live` status announcements, and zero decorative clutter.
- **12 Required Views**:
  1. Language Selection (`/language`)
  2. Voice Workspace (`/workspace`)
  3. Business Facts (`/facts`)
  4. Regulatory Pathway (`/pathway`)
  5. Document Checklist (`/checklist`)
  6. Document Intake (`/documents`)
  7. Pathway Change Comparison (`/delta`)
  8. Readiness Report (`/readiness`)
  9. Mock Escalation (`/escalation`)
  10. Reviewer Workspace (`/reviewer`)
  11. Source Administration (`/sources`)
  12. Real Evaluation Dashboard (`/evaluation`)

---

## 6. Deployment & Environment Topology

- **Local Development**: Vite dev server (`:5173`) proxying `/api` to FastAPI (`:8000`), backed by Supabase Cloud or local Supabase PostgreSQL + Storage, orchestrated via `docker-compose.yml`.
- **CI/CD**: GitHub Actions running backend lint/pytest, frontend typecheck/build, Playwright E2E smoke tests, and SQL migration structural checks.
- **Environment Snapshot (Phase 4 Stage C)**:
  - Python `3.12.10`, Node `v24.21.0`, npm `11.19.0`, PyAV `16.1.0` (`ffmpeg 9.0.2`), PyMuPDF `1.28.2`, Pillow `12.3.0`, Docker CLI `29.8.0`.
  - Gitignored `backend/.env` configures live `SARVAM_API_KEY` (`saaras:v4`, `bulbul:v4-flash`), `LLM_PROVIDER=gemini` (`gemini-3.5-flash-lite` chat/vision + `gemini-embedding-2` dim `1536`), and `SUPABASE_URL` + Storage/Auth HTTPS `443` (`200 OK`).
  - TCP port `5432`/`6543` to `aws-0-ap-south-1.pooler.supabase.com` is currently network-blocked (`Reachability: False` from host), while `0001`–`0005` are previously applied and `0006_phase4_knowledge_and_docintel.sql` is staged offline awaiting preflight review & user approval.
- **Related Specifications**: See [voice-engine-specification.md](file:///d:/EY-Hackathon/docs/voice-engine-specification.md), [llm-extraction-contract.md](file:///d:/EY-Hackathon/docs/llm-extraction-contract.md), [knowledge-engine-specification.md](file:///d:/EY-Hackathon/docs/knowledge-engine-specification.md), [source-governance-specification.md](file:///d:/EY-Hackathon/docs/source-governance-specification.md), [document-intelligence-specification.md](file:///d:/EY-Hackathon/docs/document-intelligence-specification.md), [retrieval-evaluation-methodology.md](file:///d:/EY-Hackathon/docs/retrieval-evaluation-methodology.md), [phase5-workflow-specification.md](file:///d:/EY-Hackathon/docs/phase5-workflow-specification.md), and [phase6-authoritybridge-specification.md](file:///d:/EY-Hackathon/docs/phase6-authoritybridge-specification.md).

# RegReady AI — Requirements Traceability Matrix (RTM)

> **Purpose**: Maps every non-negotiable requirement, core module, workflow, demonstration scenario, UI view, and security control to concrete code modules, database tables, tests, and implementation phase.

## 1. Non-Negotiable Requirements

| ID | Requirement | Enforcing Component / Policy | Verification Method | Phase |
|----|-------------|------------------------------|---------------------|-------|
| NNR-01 | Do not build a generic government chatbot | Bounded LangGraph `StateGraph` (`orchestration/langgraph_workflow.py`) + `/workflow/*` interrupt/resume endpoints; no unconstrained open chat endpoint | LangGraph & workflow transition tests | Ph 5 Verified |
| NNR-02 | Do not invent regulatory requirements, sources, thresholds, or business profiles | `regulatory_sources.is_synthetic` / `rulesets.is_synthetic` flags; `SourceVaultManager` & `CitationGuard` strict citation span/page/version validation | SQL schema constraints, CitationGuard & SourceVault unit tests | Ph 0, Ph 2, Ph 4 Implemented |
| NNR-03 | Explicitly label synthetic fixtures until organizer journey is confirmed | `docs/source-manifest.md`, `SYNTHETIC_DEV_FIXTURE` metadata in rulesets/cases, UI synthetic-mode banner | UI smoke test + fixture schema assertions | Ph 1, Ph 2 |
| NNR-04 | Never perform real government submissions | No external portal connectors; `readiness_packs.watermark_text` enforced server-side | Unit tests + Readiness Pack export inspection | Ph 1, Ph 5 |
| NNR-05 | Never claim official approval or compliance certification | Fixed disclaimers in `readiness_pack` & UI templates; prohibited phrase check in output guard | Output guard unit tests + E2E check | Ph 1, Ph 5 |
| NNR-06 | Separate deterministic logic from LLM extraction/explanations | Deterministic `rules_engine` (`path_delta` + `regulatory_ledger`) accepts only typed, confirmed facts; LLM isolated in `adapters/llm_adapter.py` | Phase 2 rule tests executed with LLM disabled/unconfigured | Ph 2 |
| NNR-07 | Never fabricate evaluation metrics, research, confidence, or fake backend ops | `evaluation_harness` stores raw run results in `evaluation_runs`; UI displays "No runs recorded" until executed | Empty-state API/UI test + harness integration tests | Ph 1, Ph 7 |
| NNR-08 | Implement genuine integrations and identify unconfigured services | `/api/v1/health/services`, `/api/v1/health/providers`, and opt-in `POST /api/v1/health/providers/probe` probe live Sarvam, Gemini, and Supabase readiness (`unconfigured`, `configured_unverified`, `reachable`, `failing`) | Pytest contract + live probe tests + UI status matrix | Ph 1, Ph 3 |
| NNR-09 | Do not expose secrets or API credentials | `pydantic-settings` secret masking, `.gitignore` rules, zero secrets in logs/responses | Secret-leak test + log scrubbing unit tests | Ph 1, Ph 6 |
| NNR-10 | Maintain source references, fact versions, and audit history | `business_fact_versions`, `rule_executions`, `path_deltas`, append-only `audit_logs` | DB migration checks + integration audit assertions | Ph 1, Ph 2, Ph 6 |

## 2. Core Modules

| Module ID | Module Name | Backend Package | Primary DB Tables | Target Phase |
|-----------|-------------|-----------------|-------------------|--------------|
| MOD-01 | VaaniEngine | `backend/app/modules/vaani_engine/` | `conversation_turns` | Ph 3 Implemented (`saaras:v4`, `bulbul:v4-flash`, normalizer, confirmation) |
| MOD-02 | Business Context Manager | `backend/app/modules/business_context/` | `business_facts`, `business_fact_versions`, `fact_contradictions` | Ph 2 Implemented |
| MOD-03 | Minimum Question Engine | `backend/app/modules/minimum_question/` | `rulesets`, `regulatory_state_ledger` | Ph 2 Implemented |
| MOD-04 | Knowledge Engine | `backend/app/modules/knowledge_engine/` + `doc_intel/` | `regulatory_sources`, `source_clauses`, `document_extractions` | Ph 4 Stage C Implemented (`gemini-embedding-2` 1536, Hybrid RRF, CitationGuard, DocIntel) |
| MOD-05 | PathDelta Engine | `backend/app/modules/path_delta/`, `rules_engine/` | `rule_executions`, `path_deltas`, `readiness_packs` | Ph 2 Implemented |
| MOD-06 | EvidenceGraph | `backend/app/modules/evidence_graph/` | `evidence_edges` | Ph 2 Implemented |
| MOD-07 | Regulatory State Ledger | `backend/app/modules/regulatory_ledger/` | `regulatory_state_ledger` | Ph 2 Implemented |
| MOD-08 | AuthorityBridge | `backend/app/modules/authority_bridge/` | `escalation_cases` | Ph 2 triggers, Ph 6 queue |
| MOD-09 | Readiness Pack | `backend/app/modules/readiness_pack/` (`pdf_renderer.py`) | `readiness_packs` (`readiness-artifacts` bucket) | Ph 5 Verified (Extended pack + PyMuPDF multi-page watermarked PDF + ACL download) |
| MOD-10 | Evaluation Harness | `backend/app/modules/evaluation_harness/` (`runner.py`, `regulatory_suite.py`, `retrieval_suite.py`, `docintel_suite.py`, `adversarial_suite.py`, `voice_suite.py`, `pathdelta_mq_suite.py`, `e2e_workflow_suite.py`) | `evaluation_runs`, `evaluation_case_results` | Ph 7 Verified (`249` unified cases, human audio pending) |

## 3. Required Workflows & Demonstration Scenarios

| ID | Workflow / Scenario | Primary Modules | Planned Verification | Phase |
|----|---------------------|-----------------|----------------------|-------|
| WF-01 | Start or resume fictional business case | `business_context`, LangGraph checkpointer | Integration + interrupted-session resume test | Ph 2, Ph 5 |
| WF-02 | Speech or text input & transcript correction | `vaani_engine`, `speech_adapter.py` | Audio upload validation + Sarvam STT/TTS contract + UI text/audio tests | Ph 3 Implemented |
| WF-03 | Candidate fact extraction & critical value confirmation | `vaani_engine`, `llm_adapter.py`, `business_context` | Indian number normalization + Gemini schema/span tests + Confirmation gate tests | Ph 3 Implemented |
| WF-04 | Minimum clarification questioning | `minimum_question` | Dependency graph unit tests | Ph 2, Ph 5 |
| WF-05 | Execute reviewed rules & determine applicable/unresolved state | `path_delta`, `regulatory_ledger` | Deterministic rule unit tests | Ph 2 |
| WF-06 | Personalized checklist & document intake/extraction | `doc_intel`, `knowledge_engine`, `documents`, `document_extractions` | Private storage ACLs + blur/PDF quality + speech-vs-doc contradiction & PathDelta tests | Ph 4 Stage C Implemented, Ph 5 |
| WF-07 | Identify missing/conflicting evidence & recompute delta | `business_context`, `path_delta`, `evidence_graph` | Draft invalidation + delta test | Ph 2, Ph 5 |
| WF-08 | Generate watermarked mock submission or escalation | `readiness_pack`, `authority_bridge` | Artifact watermark & reviewer workflow tests | Ph 5, Ph 6 |
| SCN-01 | Changed business fact affecting pathway | `path_delta`, `business_context` | Deterministic scenario suite + Playwright E2E | Ph 2, Ph 5 |
| SCN-02 | Missing information or documentation | `minimum_question`, `regulatory_ledger` | Deterministic scenario suite | Ph 2, Ph 5 |
| SCN-03 | Ambiguous requirement | `knowledge_engine`, `authority_bridge` | Escalation trigger test | Ph 2, Ph 6 |
| SCN-04 | Unmet prescribed condition | `regulatory_ledger`, `authority_bridge` | Deterministic rule failure test | Ph 2 |
| SCN-05 | Case requiring human intervention | `authority_bridge`, Reviewer Workspace | RBAC + escalation resolution E2E | Ph 6 |
| ADV-01..07 | Stress tests: code-mixed speech, noise, number misrecognition, interrupted session, prompt injection, unauthorized actions, API failures | `vaani_engine`, `security`, `evaluation_harness` (`adversarial_suite.py`) | Real adversarial suite execution (`ADV-01..40`: `40/40`) | Ph 3, Ph 6, Ph 7 Verified |

## 4. UI Views Traceability

| View ID | View Name | Route | Primary Role(s) | Phase 1 Status | Full Implementation |
|---------|-----------|-------|-----------------|----------------|---------------------|
| UI-01 | Language Selection | `/language` | All | Interactive EN/HI/KN sync + `PATCH /language` | Ph 3 Implemented |
| UI-02 | Voice Workspace | `/workspace` | Applicant | Live MediaRecorder mic, visualizer, consent, candidates, playback | Ph 3 Implemented |
| UI-03 | Business Facts | `/facts` | Applicant, Reviewer | Shell + schema layout | Ph 3, Ph 5 |
| UI-04 | Regulatory Pathway | `/pathway` | Applicant, Reviewer | Dual-axis ledger + interactive `EvidenceGraphViewer` (SVG DAG + accessible list + PathDelta filter) | Ph 5 Implemented |
| UI-05 | Document Checklist | `/checklist` | Applicant | Shell + checklist layout | Ph 5 |
| UI-06 | Document Intake | `/documents` | Applicant | Binary PDF/JPEG/PNG private upload, DocIntel provenance, discrepancy voice/UI resolution -> PathDelta | Ph 4 Stage C Implemented |
| UI-07 | Pathway Change Comparison | `/delta` | Applicant, Reviewer | Shell + diff structure | Ph 5 |
| UI-08 | Readiness Report | `/readiness` | Applicant, Reviewer | Complete vs incomplete pack status, private PDF generate/download, SHA-256 + invalidated historical markers | Ph 5 Implemented |
| UI-09 | Mock Escalation | `/escalation` | Applicant, Reviewer | Shell + escalation view | Ph 6 |
| UI-10 | Reviewer Workspace | `/reviewer` | Reviewer, Admin | Shell + role-restricted badge | Ph 6 |
| UI-11 | Source Administration | `/sources` | Reviewer, Admin | SourceVault ingest/review/activate/supersede & Hybrid RAG + CitationGuard tester | Ph 4 Stage C Implemented |
| UI-12 | Real Evaluation Dashboard | `/evaluation` | Admin, Reviewer | Shell + explicit empty-run honest state | Ph 7 Verified (`EvaluationDashboardPage.tsx` + role-restricted JSON/CSV exports) |
| AB-01 | AuthorityBridge Lifecycle & Dossier | `authority_bridge/`, `0009` | Applicant, Reviewer, Admin | Implemented & verified (`open -> in_review -> returned_to_user -> resolved -> reopen`) | Ph 6 |
| UI-09 | Mock Escalation & Clarification Center | `/escalation` | MSME Applicant | Implemented (`en-IN`/`hi-IN`/`kn-IN`, voice/text response, docs, PDF, resume) | Ph 6 |
| UI-10 | Reviewer Workspace | `/reviewer` | Assigned Reviewer, Admin | Implemented (scoped queue, filters, dossier, EvidenceGraph, SourceVault resolution) | Ph 6 |

# RegReady AI — Phase 5 Bounded LangGraph Workflow Specification

> **Environment**: `SYNTHETIC-MSME-REG-2026` (`ORGANIZER_JOURNEY_CONFIRMED=false`)  
> **Schema Migration**: `0007_phase5_langgraph_checkpoints_and_pdf_artifacts.sql` & `0008_scoped_auth_uid_helper_for_triggers.sql` (Applied Remotely `2026-12-18`)

---

## 1. Bounded Graph Architecture (`RegReadyWorkflowGraph`)

`backend/app/orchestration/langgraph_workflow.py` implements an 8-node linear bounded `langgraph.graph.StateGraph(RegReadyGraphState)` compiled with `RegReadyCheckpointSaver(BaseCheckpointSaver)`.

```
START
  └─> ingest_input                 (Auth/RBAC, idempotency replay guard, optimistic expected_revision check)
  └─> transcribe_if_audio          (Voice byte/MIME/RMS validation, Sarvam Saaras v4 STT, ephemeral tempdir cleanup)
  └─> extract_candidate_facts      (Gemini structured extraction, transcript span grounding, injection/approval screening)
  └─> check_critical_confirmation  (Real LangGraph interrupt() for unconfirmed candidates / clarification -> Command(resume=...))
  └─> retrieve_grounded_citations  (Filtered active non-research SourceVault lookup matching environment)
  └─> evaluate_deterministic_rules (PathDelta incremental recomputation, Regulatory State Ledger, EvidenceGraph, StructuredDecisionPack)
  └─> decide_next_step             (7-outcome routing, Minimum Question priority, AuthorityBridge escalation, optional bounded verbalization)
  └─> persist_checkpoint           (Checkpoint metadata sync)
END
  └─> _try_tts()                   (Post-checkpoint Sarvam Bulbul v4 Flash playback; TTS failure never rolls back confirmed state)
```

---

## 2. Hard Governance & Safety Guarantees

1. **No Unconstrained Chatbot Loop**: No self-directed tool cycles; transitions advance monotonically through `NODE_ORDER`.
2. **LLM Isolation**: Gemini (`ConfigurableLLMAdapter`) never executes rules, never assigns pathways, never modifies confirmed facts, and cannot mark documentary evidence verified. Unconfirmed extraction items remain isolated in `pending_candidates`.
3. **Human Interrupt / Resume Gate**: `check_critical_confirmation` calls `langgraph.types.interrupt(...)` whenever unconfirmed candidate facts exist. State changes are committed only when an authenticated owner resumes via `Command(resume=...)` (`POST /api/v1/cases/{id}/workflow/resume`).
4. **Sanitized Checkpoints**: `RegReadyCheckpointSaver` strips binary audio (`_TRANSIENT_AUDIO` popped in `finally`), bearer JWTs, API keys, and DSNs before writing `checkpoint_json`, `metadata_json`, and `writes_json` to `public.workflow_checkpoints`.
5. **Staleness Detection**: `inspect_latest_summary()` compares stored `case_revision` and `ruleset_version` against live database state; stale checkpoints return `stale = true` and refuse stale `resume_workflow()` calls cleanly while allowing a new workflow turn to re-anchor state.
6. **Least-Privilege Persistence, Idempotency & RLS**: `_build_turn_idempotency_payload` binds voice request idempotency to `SHA-256(audio_bytes)`, `channel`, `language_code`, `text_input`, `stt_mode`, `synthesize_reply`, and `verbalize_with_llm` without persisting raw audio; `public.workflow_checkpoints` enforces `thread_id = case_id::text`, `enforce_workflow_checkpoint_integrity()`, owner/assigned-reviewer `SELECT`, and owner-only `regready_app_runtime` `INSERT`/`UPDATE`.
7. **Source-Grounded Citation & Abstention Gate**: `_node_retrieve_grounded_citations` executes genuine hybrid/keyword retrieval + `CitationGuard.validate(...)` filtered by `journey_code`, `environment`, and `review_status = 'active'` (zero unversioned clause guessing); when active sources are missing, abstained, or conflicting, `ready_for_mock_preparation` / `is_complete_mock_package` is blocked cleanly.

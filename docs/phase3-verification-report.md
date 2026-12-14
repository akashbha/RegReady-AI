# RegReady AI — Phase 3 Verification Report (Genuine Multilingual Voice & LLM Intelligence)

> **Environment Classification**: `SYNTHETIC-MSME-REG-2026` (`ORGANIZER_JOURNEY_CONFIRMED=false`)  
> **Scope Boundary**: Phase 3 complete only. Phase 4 (RAG knowledge ingestion, live SQL migration execution, document OCR) has **not** begun.  
> **Human Speaker Audio Note**: `0` consenting human speaker recordings were available locally; live voice benchmark results below reflect Sarvam `bulbul:v4-flash` TTS-synthesized audio (`sarvam_tts_generated`) and scripted noise fixtures only.

---

## 1. Features Genuinely Implemented

- **Pre-Voice Phase 2 Invariant Hardening**: Fixed same-pathway material fact/evidence invalidation of readiness packs, scoped idempotency conflict rejection (`HTTP 409`), real `EvidenceSubmissionRecord` verification for `doc:<id>` refs, and unconditional `HTTP 403` refusal on `POST /api/v1/cases/{case_id}/submit`.
- **Sarvam AI Speech Adapter** ([speech_adapter.py](file:///d:/EY-Hackathon/backend/app/adapters/speech_adapter.py)): Genuine REST integration for `saaras:v4` STT (`codemix`, trilingual `en-IN`/`hi-IN`/`kn-IN` + `unknown` auto-detection, JSON-serialized domain `keyterms`) and `bulbul:v4-flash` TTS (validated persona speakers `simran_en_customer`, `kavya_hi_conversational`, `shubh_enhi_ads`), bounded retries, cancellation pass-through, `SecretStr` masking, and `unconfigured`/`configured_unverified`/`reachable`/`failing` health states.
- **Browser Audio Capture & Backend Audio Validation** ([AudioRecorderPanel.tsx](file:///d:/EY-Hackathon/frontend/src/components/AudioRecorderPanel.tsx), [audio.py](file:///d:/EY-Hackathon/backend/app/modules/vaani_engine/audio.py)): Consent-gated `MediaRecorder`, Web Audio `AnalyserNode` energy bar, duration display, preview/cancel/abort, hardware stream teardown on unmount, bundled `ffmpeg` (`imageio-ffmpeg` `9.0.2`), and `PyAV` (`av 16.1.0`) decoding verifying actual PCM duration, sample rate, channels, and RMS silence across **all five formats** (`WAV`, `WebM`, `OGG`, `MP3`, `MP4/M4A`), plus `ephemeral_audio_file` automatic deletion.
- **Google Gemini Adapter, Indian Normalizer & Candidate Schema** ([llm_adapter.py](file:///d:/EY-Hackathon/backend/app/adapters/llm_adapter.py), [number_normalizer.py](file:///d:/EY-Hackathon/backend/app/modules/vaani_engine/number_normalizer.py), [extraction.py](file:///d:/EY-Hackathon/backend/app/modules/vaani_engine/extraction.py)): Live `gemini-3.5-flash-lite` structured JSON output (`responseJsonSchema`), `usageMetadata` telemetry, pre-LLM prompt-injection screening, deterministic EN/HI/KN numeral & compound word parsing (`Decimal` + integer paise), approximate/range ambiguity flagging, allowlist enforcement, and verbatim transcript evidence span checking.
- **Voice Fact Confirmation Engine & Bounded Orchestrator** ([confirmation.py](file:///d:/EY-Hackathon/backend/app/modules/vaani_engine/confirmation.py), [voice_orchestrator.py](file:///d:/EY-Hackathon/backend/app/orchestration/voice_orchestrator.py)): Enforces explicit readback and confirmation before promotion to `USER_CONFIRMED`, blocks blind confirmation of ambiguous candidates, guards multi-fact confirmation via `presented_candidate_ids`, passes multi-key updates into `PathDelta` cleanly, and persists confirmed case mutations **before** optional TTS synthesis.
- **Upgraded Voice Workspace & Voice APIs** ([voice.py](file:///d:/EY-Hackathon/backend/app/api/v1/voice.py), [VoiceWorkspacePage.tsx](file:///d:/EY-Hackathon/frontend/src/pages/VoiceWorkspacePage.tsx)): Full turn/text/confirmation/speak/conversation/language-switch/provider-probe endpoints paired with accessible (`>= 56px` control height) mobile-first UI cards, inline correction, `<audio>` playback + Repeat button, and text fallback.

---

## 2. Files Created & Modified

### Created
- Backend Modules & Orchestration: [providers.py](file:///d:/EY-Hackathon/backend/app/adapters/providers.py), [rate_limit.py](file:///d:/EY-Hackathon/backend/app/core/rate_limit.py), [voice.py](file:///d:/EY-Hackathon/backend/app/api/v1/voice.py), [audio.py](file:///d:/EY-Hackathon/backend/app/modules/vaani_engine/audio.py), [number_normalizer.py](file:///d:/EY-Hackathon/backend/app/modules/vaani_engine/number_normalizer.py), [extraction.py](file:///d:/EY-Hackathon/backend/app/modules/vaani_engine/extraction.py), [confirmation.py](file:///d:/EY-Hackathon/backend/app/modules/vaani_engine/confirmation.py), [responses.py](file:///d:/EY-Hackathon/backend/app/modules/vaani_engine/responses.py), [voice_orchestrator.py](file:///d:/EY-Hackathon/backend/app/orchestration/voice_orchestrator.py), [voice_metrics.py](file:///d:/EY-Hackathon/backend/app/modules/evaluation_harness/voice_metrics.py)
- Benchmarks & Scripts: [voice_benchmark_manifest.json](file:///d:/EY-Hackathon/backend/benchmarks/voice_benchmark_manifest.json), [latest_voice_benchmark_results.json](file:///d:/EY-Hackathon/backend/benchmarks/latest_voice_benchmark_results.json), [run_voice_benchmark.py](file:///d:/EY-Hackathon/backend/scripts/run_voice_benchmark.py)
- Backend & Frontend Tests: [test_audio_and_sarvam_adapter.py](file:///d:/EY-Hackathon/backend/tests/test_audio_and_sarvam_adapter.py), [test_llm_extraction_and_indian_numbers.py](file:///d:/EY-Hackathon/backend/tests/test_llm_extraction_and_indian_numbers.py), [test_voice_confirmation_and_orchestration.py](file:///d:/EY-Hackathon/backend/tests/test_voice_confirmation_and_orchestration.py), [test_live_providers.py](file:///d:/EY-Hackathon/backend/tests/live/test_live_providers.py), [AudioRecorderPanel.tsx](file:///d:/EY-Hackathon/frontend/src/components/AudioRecorderPanel.tsx), [phase3.spec.ts](file:///d:/EY-Hackathon/frontend/tests/phase3.spec.ts)
- Documentation: [voice-engine-specification.md](file:///d:/EY-Hackathon/docs/voice-engine-specification.md), [llm-extraction-contract.md](file:///d:/EY-Hackathon/docs/llm-extraction-contract.md), [multilingual-test-plan.md](file:///d:/EY-Hackathon/docs/multilingual-test-plan.md), [voice-benchmark-methodology.md](file:///d:/EY-Hackathon/docs/voice-benchmark-methodology.md), [phase3-verification-report.md](file:///d:/EY-Hackathon/docs/phase3-verification-report.md)

### Modified
- Backend: [config.py](file:///d:/EY-Hackathon/backend/app/core/config.py), [exceptions.py](file:///d:/EY-Hackathon/backend/app/core/exceptions.py), [base.py](file:///d:/EY-Hackathon/backend/app/adapters/base.py), [speech_adapter.py](file:///d:/EY-Hackathon/backend/app/adapters/speech_adapter.py), [llm_adapter.py](file:///d:/EY-Hackathon/backend/app/adapters/llm_adapter.py), [vaani_engine/__init__.py](file:///d:/EY-Hackathon/backend/app/modules/vaani_engine/__init__.py), [path_delta/__init__.py](file:///d:/EY-Hackathon/backend/app/modules/path_delta/__init__.py), [synthetic_journey/__init__.py](file:///d:/EY-Hackathon/backend/app/modules/synthetic_journey/__init__.py), [repositories/__init__.py](file:///d:/EY-Hackathon/backend/app/repositories/__init__.py), [services/__init__.py](file:///d:/EY-Hackathon/backend/app/services/__init__.py), [registry.py](file:///d:/EY-Hackathon/backend/app/modules/registry.py), [health.py](file:///d:/EY-Hackathon/backend/app/api/v1/health.py), [cases.py](file:///d:/EY-Hackathon/backend/app/api/v1/cases.py), [router.py](file:///d:/EY-Hackathon/backend/app/api/v1/router.py), [main.py](file:///d:/EY-Hackathon/backend/app/main.py), [test_phase2_api_and_scenarios.py](file:///d:/EY-Hackathon/backend/tests/test_phase2_api_and_scenarios.py)
- Frontend: [playwright.config.ts](file:///d:/EY-Hackathon/frontend/playwright.config.ts), [api.ts](file:///d:/EY-Hackathon/frontend/src/lib/api.ts), [navigation.ts](file:///d:/EY-Hackathon/frontend/src/lib/navigation.ts), [AppStateContext.tsx](file:///d:/EY-Hackathon/frontend/src/context/AppStateContext.tsx), [LanguagePage.tsx](file:///d:/EY-Hackathon/frontend/src/pages/LanguagePage.tsx), [BusinessFactsPage.tsx](file:///d:/EY-Hackathon/frontend/src/pages/BusinessFactsPage.tsx), [VoiceWorkspacePage.tsx](file:///d:/EY-Hackathon/frontend/src/pages/VoiceWorkspacePage.tsx), [phase1.spec.ts](file:///d:/EY-Hackathon/frontend/tests/phase1.spec.ts)
- Config & Docs: [.env.example](file:///d:/EY-Hackathon/.env.example), [.gitignore](file:///d:/EY-Hackathon/.gitignore), [README.md](file:///d:/EY-Hackathon/README.md), [architecture.md](file:///d:/EY-Hackathon/docs/architecture.md), [requirements-traceability.md](file:///d:/EY-Hackathon/docs/requirements-traceability.md), [database-schema.md](file:///d:/EY-Hackathon/docs/database-schema.md), [threat-model.md](file:///d:/EY-Hackathon/docs/threat-model.md), [implementation-tracker.md](file:///d:/EY-Hackathon/docs/implementation-tracker.md)

---

## 3. Actual Commands and Observed Results

| Check | Exact Command | Observed Output | Status |
|-------|---------------|-----------------|--------|
| Backend lint | `cd backend; .\.venv\Scripts\ruff check app tests scripts` | `All checks passed!` | Pass |
| Backend unit + integration tests (offline/mocked) | `cd backend; .\.venv\Scripts\pytest tests --ignore=tests/live -v` | `72 passed in 2.34s` (`0` skipped) | Pass |
| Live Sarvam + Gemini tests | `cd backend; .\.venv\Scripts\pytest tests/live -v` | `3 passed in 8.28s` (`test_live_sarvam_tts_to_stt_roundtrip_trilingual`, `test_live_gemini_structured_extraction`, `test_live_provider_health_probe_endpoint_never_leaks_secrets`) | Pass |
| Frontend typecheck & build | `cd frontend; npm run typecheck; npm run build` | `tsc --noEmit` & Vite `dist/` built cleanly (`2.54s`) | Pass |
| Playwright E2E (Desktop Chrome + Pixel 7 mobile) | `cd frontend; npx playwright test` | `18 passed (22.3s)` (`9` desktop + `9` mobile across `phase1.spec.ts`, `phase2.spec.ts`, `phase3.spec.ts`) | Pass |
| Live 20-sample balanced benchmark | `cd backend; .\.venv\Scripts\python scripts\run_voice_benchmark.py --generate-tts --balanced --limit 20 --sleep 4.5` | `17` completed (`4` held-out), `3` upstream Gemini `503` errors, `17/17` extracted accuracy | Partial (3 upstream 503s) |
| Docker Compose validation | `docker compose config -q` | `exit 0` | Pass |
| Audio Decoder & FFmpeg Stack (Stage B) | `PyAV` (`av 16.1.0`) + `imageio-ffmpeg` (`9.0.2`) + `test_audio_and_sarvam_adapter.py` | Genuine decoding & PCM silence validation across `WAV`, `WebM`, `OGG`, `MP3`, `MP4` | Pass |
| Local Docker / Supabase CLI / psql probe | `docker info`, `where.exe supabase psql` | Docker Desktop pipe unavailable; `supabase` and `psql` CLI tools not installed | Blocked locally |

---

## 4. Provider and Model Versions

- **Speech-to-Text**: Sarvam AI `saaras:v4` (`SARVAM_STT_MODE=codemix`, REST `/speech-to-text`).
- **Text-to-Speech**: Sarvam AI `bulbul:v4-flash` (speakers `simran_en_customer`, `kavya_hi_conversational`, `shubh_enhi_ads`; REST `/text-to-speech`). Legacy `bulbul:v3` short names blocked locally against v4.
- **Structured LLM**: Google Gemini `gemini-3.5-flash-lite` via REST `v1beta/models/gemini-3.5-flash-lite:generateContent` (live probe of `gemini-2.5-flash` returned HTTP `404` for new API keys).
- **Streaming Flag**: `ENABLE_VOICE_STREAMING=false`.
- **Supabase Platform**: Live JWKS discovery (`200 OK`, `1` key) verified; REST `/rest/v1/business_cases` returned `404 PGRST205` (remote schema unmigrated prior to Phase 4). Active local persistence uses `InMemoryDevCaseRepository`.

---

## 5. Actual Speech Transcription Examples (Live `saaras:v4` Output)

Measured verbatim in [latest_voice_benchmark_results.json](file:///d:/EY-Hackathon/backend/benchmarks/latest_voice_benchmark_results.json):
- **`VB-EN-01` (`en-IN`, WER `0.00`)**: *"Our annual turnover is forty two lakh rupees, and we have eight employees."* (`484–551 ms`)
- **`VB-HI-01` (`hi-IN`, WER `0.3846`)**: *"हमारा सालाना turnover 42,00,000 रुपये है और 8 कर्मचारी काम करते हैं।"* — note STT automatically formatted `"42,00,000"` and `"8"`.
- **`VB-HING-01` (`hi-IN`, WER `0.5385`)**: *"हमारा manufacturing unit का annual turnover 42,00,000 है और 8 workers हैं।"*
- **`VB-KANG-01` (`kn-IN`, WER `0.5455`)**: *"ನಮ್ಮ manufacturing unit turnover 42,00,000, ID ಮತ್ತು 8 employees ಇದ್ದಾರೆ."* — extraction still succeeded despite minor ASR insertion (`"ID"`).
- **`VB-KN-05` (`kn-IN`, WER `0.00`)**: *"ನಮ್ಮ ಘಟಕ ನಿಷೇಧಿತ ಪರಂಪರೆ ವಲಯದಲ್ಲಿಲ್ಲ ಮತ್ತು ಸ್ವಂತ ಸ್ಥಳದಲ್ಲಿದೆ."*
- **`VB-KN-12` (`kn-IN`, held-out, noisy, WER `0.00`)**: *"ಇಲ್ಲ ಇದು ಮನೆ ಆಧಾರಿತ ಘಟಕವಾಗಿದೆ ಮತ್ತು ರಾಸಾಯನಿಕ ದ್ರಾವಕಗಳು ಇಲ್ಲ."*
- **`VB-HING-13` (`hi-IN`, held-out, correction)**: *"गलत लिखा गया, 18 नहीं सिर्फ़ 9 employees हैं।"*
- **`VB-KANG-13` (`kn-IN`, held-out, correction)**: *"Wrong entry ಆಗದೆ, 18 ಅಲ್ಲ, only 9 employees ಇದ್ದಾರೆ."*

---

## 6. Actual Structured Extraction Examples

- Passing `"My manufacturing enterprise has annual turnover of forty-two lakh rupees and eight employees."` to live `gemini-3.5-flash-lite` in `test_live_gemini_structured_extraction` extracted:
  - `enterprise_sector = "manufacturing"` (`ENUM`)
  - `annual_turnover_inr = "4200000.00"` (`DECIMAL_INR`, `420,000,000` paise via `number_normalizer`)
  - `employee_count = 8` (`INTEGER`)
- Any hallucinated field (such as unknown keys), non-INR currency (`USD`), ungrounded evidence spans absent from the transcript, or invalid dates (`2024-02-30`) are discarded locally in `validate_and_normalize_candidates()`, while approximate expressions (`"around 40 lakh"`, `"lagbhag 75 lakh"`) stay `ambiguous_needs_clarification`.

---

## 7. Confirmation and Correction Behaviour

- Every extracted candidate enters `pending_candidates` with `confirmation_state="unconfirmed"`, leaving `facts` and `evaluated_pathway` unchanged.
- `VoiceConfirmationEngine.resolve_confirmations()` blocks blind confirmation of ambiguous candidates (`422`), rejects unpresented multi-fact group confirms (`422`), checks `expected_revision == case_revision` (`409` on mismatch), rejects duplicate confirmations (`422`), marks stale prior-turn candidates `"stale"`, and promotes confirmed values strictly as `USER_CONFIRMED` (never `EVIDENCE_SUPPORTED`).

---

## 8. PathDelta Integration

- Confirmed voice facts invoke `DeterministicCaseService._run_evaluation_pass()`.
- During implementation and testing of `test_section18_end_to_end_multilingual_voice_demo_and_refusals`, multi-fact confirmation originally passed only `changed_keys[-1]` as `trigger_fact_key`, causing `RULE-SYN-ZONE-PREREQ` to skip recomputation when confirming `in_prohibited_heritage_zone`, `premises_ownership_type`, and `uses_hazardous_solvents` together. Passing `trigger_fact_key=None` on multi-fact confirmation batches resolved this cleanly so incremental multi-fact confirmation matches full evaluation.
- Subsequent material edits automatically recompute transitive dependencies, update `Regulatory State Ledger`, mark prior `StructuredDecisionPack` drafts `status="invalidated"`, and record `PathDeltaSummary` + audit logs.

---

## 9. End-to-End Voice Demonstration (Section 18)

Verified automatically end-to-end in `test_section18_end_to_end_multilingual_voice_demo_and_refusals` (mocked STT/LLM/TTS wire payloads driving real FastAPI orchestration and PathDelta) and across Desktop Chrome & Pixel 7 in `phase3.spec.ts`:
1. Code-mixed Kanglish voice intake extracts `manufacturing`, `nalavattu eradu laksha` (`4200000.00` INR), and `entu` (`8` employees) -> Minimum Question Engine prompts for missing prerequisite zone/premises facts.
2. Second voice turn provides `in_prohibited_heritage_zone=false`, `premises_ownership_type="owned"`, `uses_hazardous_solvents=false` -> confirmed -> PathDelta determines `PATHWAY_MICRO_EXEMPT_FILING`.
3. Third voice turn corrects turnover to `75 lakh rupees` (`7500000.00` INR) -> PathDelta recomputes `PATHWAY_STANDARD_REGISTRATION`, invalidates the prior readiness pack (`status="invalidated"`), increments `annual_turnover_inr` to `version_no=2`, and synthesizes spoken TTS explanation.
4. Unauthorized official approval requests trigger localized Kannada refusal (`ಅಧಿಕೃತ ಅನುಮೋದನೆ`) + audit log, while `/submit` rejects `HTTP 403`.

---

## 10. Benchmark Sample Counts and Measured Metrics

From [latest_voice_benchmark_results.json](file:///d:/EY-Hackathon/backend/benchmarks/latest_voice_benchmark_results.json) (clearly distinguishing total attempts vs. completed subset vs. missing human speech):
- **Manifest total**: `60` scripted utterances
- **Human speaker audio available / evaluated**: **`0` / `0`** (**Pending consenting speaker recordings**; intake workflow ready in [collect_human_voice_sample.py](file:///d:/EY-Hackathon/backend/scripts/collect_human_voice_sample.py) & [HUMAN_RECORDING_GUIDE.md](file:///d:/EY-Hackathon/backend/benchmarks/HUMAN_RECORDING_GUIDE.md))
- **Sarvam TTS test utterances attempted**: `20`
  - **Completed without error**: **`17 / 20`** (`85.0%` attempt completion rate; `4` `held_out` samples completed)
  - **Failed samples**: **`3 / 20`** (`15.0%`, caused authentically by upstream Gemini `503` high-demand responses)
- **End-to-end sample accuracy across all `20` attempts (counting `3` provider failures as misses)**: **`17 / 20` (`85.0%`)**
- **Conditional speech-driven extraction accuracy on completed responses (`n=17`)**: `17 / 17` (`100.0%`, strictly generated TTS fixture audio, **not** claimed as real-world human speech accuracy)
- **Conditional reference-transcript extraction accuracy (`n=17`)**: `17 / 17` (`100.0%`)
- **Surface WER / CER (`n=17`)**: `mean_wer = 0.2735`, `mean_cer = 0.2332` (reflecting Devanagari/Kannada numeral & Roman vs. native script differences on code-mixed pairs)
- **Monetary quantity accuracy (`annual_turnover_inr`, `n=6` completed)**: `6 / 6` (`100.0%`)
- **Employee count accuracy (`n=8` completed)**: `8 / 8` (`100.0%`)
- **Negation & correction accuracy (`n=9` completed)**: `9 / 9` (`100.0%`)
- **Synthetic additive noise accuracy (`n=3` completed)**: `3 / 3` (`100.0%`)

---

## 11. Actual Latency and Cost Information

Measured across the `17` completed benchmark samples (Note: earlier benchmark run folded `<= 4s` pacing delay inside `end_to_end_latency_ms` and truncated sub-millisecond rule time to integer `0 ms`; Stage B instrumentation separates `user_facing_turn_latency_ms` from pacing sleep and measures `rule_latency_ms` with `time.perf_counter_ns()`):
- **Sarvam `saaras:v4` STT latency**: median **`484.0 ms`**, p95 **`798.8 ms`**
- **Gemini `gemini-3.5-flash-lite` structured extraction latency**: median **`1216.0 ms`**, p95 **`1663.0 ms`**
- **Python Deterministic Rules + PathDelta latency**: Stage A/3 benchmark truncated sub-ms execution to `0 ms`; Stage B uses `perf_counter_ns()` float milliseconds (offline Stage B measurement verified > `0.0 ms`, sub-millisecond resolution) plus explicit per-stage `db_latency_ms` and `confirmation_latency_ms` tracking
- **Sarvam `bulbul:v4-flash` TTS latency**: ~**`612–878 ms`** on newly synthesized samples
- **Previous mixed benchmark harness loop latency (included pacing sleep + 2 LLM calls)**: median **`11076.0 ms`**, p95 **`19768.0 ms`** (Stage B benchmark script now isolates `user_facing_turn_latency_ms` cleanly from `sleep_seconds`)
- **Observed Gemini `usageMetadata` tokens (17 samples x 2 calls = 34 calls)**: **`12,381`** prompt + **`9,966`** completion = **`22,347`** total tokens. Billed monetary charges are not estimated/fabricated and depend on Sarvam/Google billing invoices.

---

## 12. Security and Privacy Controls

- All provider keys (`SARVAM_API_KEY`, `LLM_API_KEY`, Supabase keys) live strictly in gitignored `backend/.env` as `SecretStr`, filtered via `redact_secrets()`.
- Upload validator checks byte length (`5 MB`), MIME allowlist, magic signatures, duration bounds (`0.25s..30s`), and RMS silence before processing inside self-deleting `ephemeral_audio_file()` temp directories.
- Pre-LLM `screen_prompt_injection()` short-circuits adversarial prompts; `voice_rate_limit_per_minute=30` limits per-user bursts; consent UI checkbox discloses external Sarvam/Gemini processing cleanly.
- `sessionStorage` JWT review documented in Section 4 of [threat-model.md](file:///d:/EY-Hackathon/docs/threat-model.md) with BFF `HttpOnly`/`Secure`/`SameSite=Lax` cookie + PKCE upgrade path prior to production deployment.

---

## 13. Provider Failure Handling

- Unconfigured providers return `ProviderState.UNCONFIGURED` and raise `ProviderUnconfiguredError` cleanly without fake fallbacks.
- Transient `429` rate limits and `502`/`503`/`504`/socket timeouts retry up to `max_retries` and otherwise surface sanitized `ExternalProviderError` (`429`/`502`/`504`) while marking provider health `FAILING` (observed authentically on 3 Gemini `503` high-demand benchmark responses).
- `asyncio.CancelledError` propagates directly on user abort.
- TTS outages occurring after valid candidate confirmation never undo persisted facts or `PathDelta` transitions (`tts_status="failed"` + text fallback alert verified in both Pytest and Playwright).

---

## 14. Mock-Tested vs. Live-Verified Functionality

| Capability | Offline Mock/Contract Verified | Live Provider Verified |
|-----------|-------------------------------|------------------------|
| Audio byte, magic-signature, duration, silence, tempdir cleanup | Yes (`test_audio_and_sarvam_adapter.py`) | Yes (WAV from live TTS validated in `test_live_providers.py`) |
| Sarvam `saaras:v4` STT & `bulbul:v4-flash` TTS | Yes (`httpx.MockTransport`: retries, timeout, v3 rejection, cancellation) | Yes (`en-IN`, `hi-IN`, `kn-IN` roundtrip + 20-sample benchmark) |
| Gemini `gemini-3.5-flash-lite` extraction & `usageMetadata` | Yes (`httpx.MockTransport`: 429 retry, malformed JSON, secret redaction) | Yes (`test_live_gemini_structured_extraction` + live benchmark) |
| Provider status matrix & `/health/providers/probe` | Yes (`unconfigured` in `phase1.spec.ts` / `test_health_and_services.py`) | Yes (`test_live_provider_health_probe_endpoint_never_leaks_secrets`) |
| Browser mic permission denial, unsupported MediaRecorder, UI flows | Yes (`phase3.spec.ts`: Desktop Chrome + Pixel 7 mobile) | Requires manual interactive browser mic session |

---

## 15. Remaining Bugs, Limitations, and Blockers

1. **Zero Human Speaker Recordings (`Pending`)**: All `20` live voice benchmark runs used Sarvam TTS test audio (`human_recorded_count = 0`). Real human accents, ambient noise, and browser mic hardware remain pending collection via [collect_human_voice_sample.py](file:///d:/EY-Hackathon/backend/scripts/collect_human_voice_sample.py).
2. **Audio Decoding & Remaining Local Tooling**: Stage B resolved compressed audio decoding via `PyAV` (`av 16.1.0`) + `imageio-ffmpeg` (`9.0.2`), enabling decoded duration/PCM RMS verification across `WAV`, `WebM`, `OGG`, `MP3`, and `MP4/M4A`; Docker Desktop engine, `supabase` CLI, and `psql` remain unavailable locally.
3. **Upstream Gemini Free-Tier Burst Limits**: Gemini `gemini-3.5-flash-lite` returned `503` transient demand errors on `3` of `20` benchmark attempts (`17/20 = 85.0%` attempt completion rate).
4. **Surface Script Mismatch in Code-Mixed WER**: Transliterated Roman reference strings vs. Devanagari/Kannada numeral STT output inflate WER/CER (`0.38–0.66`) even when extracted business facts match.

---

## 16. Phase 4 Readiness Assessment

- **Assessment**: **Ready to advance to Phase 4** (Knowledge Engine RAG, official source ingestion, citation validation, document extraction, and live PostgreSQL persistence via migrations `0001`–`0003`) once the user approves Phase 3 deliverables, confirms the `DATABASE_URL` credential format for applying SQL migrations safely, and schedules human speaker audio recording collection cleanly.
- **Compliance Check**: Organizer journey remains unconfirmed (`SYNTHETIC-MSME-REG-2026`); Phase 4 code has **not** been started.

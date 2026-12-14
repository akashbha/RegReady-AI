# RegReady AI — Multilingual Voice & Integration Test Plan (Phase 3)

## 1. Objectives & Verification Strategy

Phase 3 testing strictly separates:
1. **Deterministic Unit & Contract Tests (Offline, `0` skips)**: Mock HTTP transports (`httpx.MockTransport`) inject controlled provider payloads, transient HTTP `429`/`503`/timeouts, malformed JSON, and cancellation without consuming API quota or mutating live state.
2. **UI & Accessibility End-to-End Tests (`Playwright`)**: Executed across Desktop Chrome (`Desktop Chrome`) and Mobile Chrome (`Pixel 7`), testing real FastAPI Phase 2 persistence alongside controlled browser media stubs and route interception for voice turns.
3. **Opt-In Live Provider Integration Tests (`backend/tests/live/`)**: Executed separately with real `SARVAM_API_KEY` and `LLM_API_KEY` credentials from `backend/.env` to verify genuine wire compatibility and end-to-end extraction behavior.

---

## 2. Backend Automated Test Suites

### 2.1 Audio & Sarvam Adapter Contract Suite (`backend/tests/test_audio_and_sarvam_adapter.py`)
- Valid audio format acceptance (`wav`, `webm`, `ogg`, `mp3`, `mp4`) including MIME parameters (`audio/webm;codecs=opus`) and path sanitization.
- Rejection of empty (`0`-byte) uploads, silent WAV (`amplitude=0`, `rms < 0.002`), too-short (`0.1s < 0.25s`), too-long (`> 30s` / `> 5MB`), unsupported MIME, and mismatched magic signatures.
- Immediate cleanup of temporary audio directories via `ephemeral_audio_file`, even when downstream processing raises an exception.
- Unconfigured `SARVAM_API_KEY` behavior (`ProviderState.UNCONFIGURED` and `ProviderUnconfiguredError`).
- `saaras:v4` JSON-serialized `keyterms` array check, `bulbul:v4-flash` persona speaker validation, rejection of incompatible `bulbul:v3` speakers and `"unknown"` TTS language.
- Bounded `429` retries, HTTP `401` secret redaction (`redact_secrets`), `httpx.ReadTimeout` -> `ExternalProviderError(504)`, and `asyncio.CancelledError` propagation.

### 2.2 Indian Number Normalization & LLM Extraction Suite (`backend/tests/test_llm_extraction_and_indian_numbers.py`)
- Exact decimal INR and integer paise normalization across English (`forty-two lakh`, `1.5 crore`, `2.5 million`, `Rs. 12.75 lakh`), Hindi romanized & Devanagari (`bayalis lakh`, `pachhattar lakh`, `४२ लाख`, `pandrah employees`), and Kannada romanized & script (`nalavattu eradu laksha`, `eppattaidu laksha`, `೪೨ ಲಕ್ಷ`, `entu staff`, `ಹದಿನೈದು staff`).
- Approximate/range detection (`around`, `lagbhag`, `sumaru`, `40 to 50 lakh`, `maybe`).
- Multilingual boolean negation/affirmation (`illa`, `nahi`, `houdu`) and ISO/DMY/spoken/Indic date normalization including impossible calendar rejection (`2024-02-30`).
- Candidate allowlist filtering, non-INR rejection, ungrounded `transcript_evidence_span` rejection, ambiguous status tagging, and `unconfirmed` state lock.
- Gemini structured output JSON config verification, `usageMetadata` capture, `429` retries, malformed JSON error handling, `ReadTimeout` redaction, and pre-LLM prompt-injection interception.

### 2.3 Confirmation, Orchestration & Section 18 Workflow (`backend/tests/test_voice_confirmation_and_orchestration.py`)
- Unconfirmed candidates never mutate confirmed `facts` or `evaluated_pathway`.
- Group confirmation requires all confirmed IDs in `presented_candidate_ids`.
- Ambiguous candidates cannot be blindly confirmed (`confirm` -> `422`), requiring `correct` or `reject`.
- Optimistic concurrency (`expected_revision` mismatch -> `409`) and duplicate resolution blocking (`422`).
- Idempotent replay vs. conflicting payload rejection (`409`).
- Mid-session language switching (`en-IN` -> `kn-IN`) preserves confirmed facts and versions cleanly.
- TTS `503` outage after valid confirmation preserves confirmed facts and `PathDelta` state while surfacing `tts_status="failed"`.
- Full 12-step Section 18 multilingual workflow: Kanglish voice extraction -> multi-fact confirmation -> prerequisite turn (`PATHWAY_MICRO_EXEMPT_FILING`) -> fact-change correction to `75 lakh` -> `PathDelta` transition (`PATHWAY_STANDARD_REGISTRATION`) + stale readiness pack `status="invalidated"` + version increment + spoken TTS reply + Kannada official-approval refusal + `/submit` `403`.

### 2.4 Live Provider Verification Suite (`backend/tests/live/test_live_providers.py`)
- Live Sarvam TTS (`en-IN`, `hi-IN`, `kn-IN`) -> backend audio validator -> live Sarvam STT (`saaras:v4`, `codemix`) roundtrip.
- Live Gemini `gemini-3.5-flash-lite` structured candidate extraction with token usage verification.
- Live `POST /api/v1/health/providers/probe` returning `reachable` with zero credential exposure.

---

## 3. Frontend End-to-End Suite (`frontend/tests/phase3.spec.ts`)

Executed across **Desktop Chrome** and **Pixel 7 mobile**:
- Accessible microphone control height (`>= 56px`), initial consent gate (`disabled` until checked), `NotAllowedError` permission denial banner, unsupported `MediaRecorder` fallback allowing text input, and real backend `PATCH /language` persistence.
- Text fallback extraction -> candidate fact cards -> `"Edit & confirm"` correction (`4200000.00`) -> real backend `PathDelta` recomputation -> simulated TTS failure warning with facts preserved -> subsequent confirmation with playable `<audio>` element and `"Repeat response"` button.

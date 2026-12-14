# RegReady AI — VaaniEngine Multilingual Voice & Audio Specification (Phase 3)

> **Governance Scope**: Phase 3 activates turn-based multilingual speech transcription (`saaras:v4`), text-to-speech playback (`bulbul:v4-flash`), transient audio validation, Indian-language quantity normalization, and explicit candidate confirmation strictly within the `SYNTHETIC-MSME-REG-2026` prototype environment.

---

## 1. Speech Provider Integration (Sarvam AI)

- **Adapter Implementation**: [speech_adapter.py](file:///d:/EY-Hackathon/backend/app/adapters/speech_adapter.py) (`SarvamSpeechAdapter`, protocol `SpeechProvider`).
- **Base URL**: Configurable via `SARVAM_BASE_URL` (default `https://api.sarvam.ai`), authenticated server-side only via header `api-subscription-key`.

### 1.1 Speech-to-Text (`POST /speech-to-text`)
- **Model**: Configurable via `SARVAM_STT_MODEL` (default `saaras:v4`).
- **Default Mode**: `SARVAM_STT_MODE=codemix` (supported modes: `transcribe`, `translate`, `verbatim`, `translit`, `codemix`).
- **Language Support**: `en-IN`, `hi-IN`, `kn-IN`, `ta-IN`, `te-IN`, `bn-IN`, `mr-IN`, `gu-IN`, plus `unknown` for automatic language identification.
- **Keyterms**: Passed as JSON-serialized array of natural domain vocabulary terms (`["lakh", "crore", "turnover", "employees", "manufacturing", "service", "trading", "GST", "UDYAM", "hazardous"]`) rather than raw snake_case DB schema keys.
- **Turn Processing Model**: Synchronous turn-based REST upload. Real-time streaming remains gated behind `ENABLE_VOICE_STREAMING=false`.

### 1.2 Text-to-Speech (`POST /text-to-speech`)
- **Model**: Configurable via `SARVAM_TTS_MODEL` (default `bulbul:v4-flash`).
- **Speaker Compatibility Mapping** (`resolve_compatible_speaker`):
  - `en-IN`: `SARVAM_TTS_SPEAKER_EN=simran_en_customer`
  - `hi-IN`: `SARVAM_TTS_SPEAKER_HI=kavya_hi_conversational`
  - `kn-IN`: `SARVAM_TTS_SPEAKER_KN=shubh_enhi_ads`
  - Legacy `bulbul:v3` short persona names (`shubh`, `ritu`, `simran`, `priya`, `kavya`) are rejected locally (`DomainValidationError`) when targeting `bulbul:v4-flash`.
- **Output Format**: Base64-decoded audio returned with `audio/wav` MIME type and per-turn provider `request_id` and observed `latency_ms`.

### 1.3 Resilience, Retries, Cancellation & Health States
- **Timeouts & Retries**: `SARVAM_TIMEOUT_SECONDS=20.0`, `SARVAM_MAX_RETRIES=2` bounded exponential backoff on HTTP `429`, `502`, `503`, `504`, `httpx.TimeoutException`, and `httpx.HTTPError`.
- **Cancellation**: `asyncio.CancelledError` propagates immediately without retry.
- **Provider States** (`ProviderState`): Explicitly distinguishes `unconfigured`, `configured_unverified`, `reachable`, `failing`, and `degraded` on `GET /api/v1/health/providers` and opt-in `POST /api/v1/health/providers/probe`.
- **Secret Protection**: All error snippets pass through `redact_secrets()` before raising `ExternalProviderError`.

---

## 2. Browser Audio Capture & Backend Validation

- **Frontend Recorder**: [AudioRecorderPanel.tsx](file:///d:/EY-Hackathon/frontend/src/components/AudioRecorderPanel.tsx) using `navigator.mediaDevices.getUserMedia({ audio: true })`, `MediaRecorder` (`audio/webm;codecs=opus`, `audio/webm`, `audio/ogg;codecs=opus`, `audio/mp4`), and Web Audio `AnalyserNode` for real energy metering (explicitly labeled as signal energy, not ASR confidence).
- **Hardware Lifecycle**: Stops `MediaStream` tracks, animation frames, timers, and `AudioContext` when recording stops, cancels, or component unmounts. Canceling in-flight upload aborts the `AbortController` request.
- **Consent Gate & Disclosure**: Recording remains disabled until the user checks the explicit transient-recording consent notice disclosing Sarvam AI and Google Gemini processing.
- **Backend Validation** ([audio.py](file:///d:/EY-Hackathon/backend/app/modules/vaani_engine/audio.py)):
  - Non-empty check (rejects 0-byte files).
  - `MAX_AUDIO_BYTES=5242880` (5 MB turn limit).
  - Strict MIME allowlist (`wav`, `webm`, `ogg`, `mp3`, `mp4/m4a`) paired with magic-byte header signature verification (`RIFF..WAVE`, `\x1a\x45\xdf\xa3`, `OggS`, `ID3`/`\xff\xe0`, `ftyp`).
  - WAV PCM inspection using stdlib `wave` + `struct` (8-bit/16-bit PCM, `>= 8000 Hz`, duration bounds `0.25s..30.0s`, normalized RMS silence gate `rms >= 0.002`).
  - Compressed audio files require `>= 256` bytes and enforce declared duration bounds when supplied.
  - `ffmpeg_available()` accurately reports `False` when no FFmpeg binary is present (`audio/webm`, `ogg`, `mp3`, `mp4`, `wav` are sent directly to Sarvam `saaras:v4`).
- **Transient Retention**: `ephemeral_audio_file()` writes to `tempfile.TemporaryDirectory(prefix="regready_audio_")` and deletes the file and directory immediately upon exiting the context manager. Raw audio bytes are never retained in case storage.

---

## 3. Speech Evidence Contract & Confirmation Engine

- **Typed Record** (`SpeechEvidenceRecord` in [vaani_engine/__init__.py](file:///d:/EY-Hackathon/backend/app/modules/vaani_engine/__init__.py)):
  - Fields: `turn_id`, `case_id`, `case_revision`, `channel` (`voice` | `text`), `provider_name`, `provider_model`, `requested_language`, `detected_language`, `language_detection_probability`, `raw_transcription`, `normalized_transcription`, `audio_duration_seconds`, `processing_latency_ms`, `provider_request_id`, `confidence_metadata`, `processing_status`, `timestamp`.
  - `language_detection_probability` is never surfaced as ASR transcription accuracy; `confidence_metadata` remains `None` unless genuine provider ASR word/utterance confidence is returned.
- **Indian-Language Number Normalizer** ([number_normalizer.py](file:///d:/EY-Hackathon/backend/app/modules/vaani_engine/number_normalizer.py)):
  - Converts Devanagari (`०-९`) and Kannada (`೦-೯`) numerals cleanly.
  - Parses English, Hindi (romanized + Devanagari), Kannada (romanized + Kannada), and code-mixed compound quantities (`lakh`/`lakhs`/`lac`/`laksha`/`लाख`/`ಲಕ್ಷ`, `crore`/`karod`/`koti`/`करोड़`/`ಕೋಟಿ`, `million`, `dedh`, `dhai`), returning exact `Decimal` strings and integer paise minor units (`minor_units_paise`).
  - Flags range expressions (`40 to 50 lakh`) and approximate terms (`around`, `approx`, `lagbhag`, `sumaru`, `लगभग`, `ಸುಮಾರು`) as `is_approximate=True, is_ambiguous=True`.
- **Voice Confirmation Engine** ([confirmation.py](file:///d:/EY-Hackathon/backend/app/modules/vaani_engine/confirmation.py)):
  - `VoiceConfirmationEngine.resolve_confirmations()` enforces `expected_revision == case_revision`, rejects confirming ambiguous/null candidates directly (`ambiguous_candidate_requires_correction`), requires `presented_candidate_ids` coverage before confirming multiple facts together (`unpresented_group_confirmation`), and rejects stale or already-resolved candidate IDs.
  - Confirmed voice facts enter `BusinessContextManager` strictly as `FactVerificationStatus.USER_CONFIRMED` — never promoted automatically to `EVIDENCE_SUPPORTED`.
  - Localized readbacks (`en-IN`, `hi-IN`, `kn-IN`) are generated via reviewed templates (`format_readback_confirmation`).

---

## 4. Bounded Turn Orchestration & API Endpoints

- **Orchestrator** ([voice_orchestrator.py](file:///d:/EY-Hackathon/backend/app/orchestration/voice_orchestrator.py)):
  - `BoundedVoiceOrchestrator` executes steps 1–16 across `process_voice_or_text_turn()` (intake, validation, STT, LLM extraction, readback persistence) and `confirm_candidates_and_evaluate()` (confirmation/correction -> `BusinessContextManager` -> `PathDeltaEngine` -> `MinimumQuestionEngine` -> controlled reply -> independent TTS).
  - Case state and `PathDelta` updates persist **before** optional TTS synthesis; TTS outage (`tts_status="failed"`) preserves all valid business fact mutations and returns the deterministic text response without repeating mutations on playback retry.
  - Multi-fact confirmation passes `trigger_fact_key=None` when multiple keys confirm together so `PathDelta` evaluates the complete affected dependency graph.
- **API Endpoints** ([voice.py](file:///d:/EY-Hackathon/backend/app/api/v1/voice.py)):
  - `POST /api/v1/cases/{case_id}/voice/transcribe`
  - `POST /api/v1/cases/{case_id}/voice/turn`
  - `POST /api/v1/cases/{case_id}/voice/text-turn`
  - `GET /api/v1/cases/{case_id}/candidates`
  - `POST /api/v1/cases/{case_id}/candidates/confirm`
  - `POST /api/v1/cases/{case_id}/voice/speak`
  - `GET /api/v1/cases/{case_id}/conversation`
  - `PATCH /api/v1/cases/{case_id}/language`
  - Rate limited per authenticated user (`VOICE_RATE_LIMIT_PER_MINUTE=30`) with scoped `idempotency_key` payload SHA-256 verification.

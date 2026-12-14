# RegReady AI — Multilingual Voice Benchmark Methodology (Phase 3)

## 1. Benchmark Manifest & Honest Origin Separation

- **Manifest**: [voice_benchmark_manifest.json](file:///d:/EY-Hackathon/backend/benchmarks/voice_benchmark_manifest.json) (`60` scripted utterances across dev and held-out splits).
- **Audio Origin Policy**:
  - `sarvam_tts_generated`: Test WAV files synthesized via Sarvam `bulbul:v4-flash` from reference transcripts (optionally degraded with deterministic broadband noise `_add_deterministic_noise_to_wav(snr_scale=0.03)` for noise stress evaluation).
  - `human_recorded`: Reserved strictly for consenting human speakers (`human_recorded_count = 0` at Phase 3 close). Synthetic TTS audio is **never** counted or reported as human speaker speech.
- **Held-Out Discipline**: Utterances tagged `split="held_out"` were reserved for unbiased evaluation only and excluded from regex/vocabulary tuning during development.

### Manifest Distribution (60 Scripted Utterances)
- **Languages & Code-Mixing** (12–13 utterances per group):
  - English (`en-IN`)
  - Hindi (`hi-IN`)
  - Kannada (`kn-IN`)
  - Hindi-English code-mixed (`hi-IN`, `hindi_english`)
  - Kannada-English code-mixed (`kn-IN`, `kannada_english`)
- **Cross-Cutting Stress Categories**: Indian numeric quantities (`lakh`, `crore`, Devanagari/Kannada digits and number words), explicit negations, mid-utterance corrections, ambiguous/approximate figures (`around`, `lagbhag`, `sumaru`), and synthetic additive broadband noise (`noisy=true`).

---

## 2. Evaluation Pipeline & Metric Definitions

Implemented in [voice_metrics.py](file:///d:/EY-Hackathon/backend/app/modules/evaluation_harness/voice_metrics.py) and executed by [run_voice_benchmark.py](file:///d:/EY-Hackathon/backend/scripts/run_voice_benchmark.py):

1. **Text Normalization (`normalize_text_for_metrics`)**: Lowercases text, converts Devanagari (`०-९`) and Kannada (`೦-೯`) digits to ASCII, strips punctuation (including danda `।` and commas inside Indian numbers), and collapses whitespace.
2. **WER / CER (`compute_wer`, `compute_cer`)**: Levenshtein word error rate over whitespace-split normalized tokens and character error rate over normalized character sequences. Note: Script differences between transliterated reference text and native Devanagari/Kannada/numeral STT output (`42,00,000` vs `बयालीस लाख`) increase surface WER/CER even when extracted normalized values match 100%.
3. **ASR Error vs. LLM Extraction Attribution**: Each utterance runs extraction **twice**:
   - **Speech-driven extraction** (`ext_speech`): Uses `stt_res.transcript` from `saaras:v4`.
   - **Reference-transcript extraction** (`ext_ref`): Uses the ground-truth `reference_transcript` directly.
   - Comparing `speech_fact_accuracy` against `reference_transcript_fact_accuracy` cleanly separates ASR recognition errors from LLM extraction / normalizer errors.
4. **Domain Accuracy Metrics**:
   - `monetary_accuracy`: Exact `Decimal` equality (`Decimal(actual) == Decimal(expected)`) on `annual_turnover_inr`.
   - `employee_count_accuracy`: Exact integer equality on `employee_count`.
   - `negation_correction_accuracy`: Fact accuracy restricted to `negation` and `correction` categories.
   - `noisy_speech_fact_accuracy`: Speech-driven extraction accuracy on `noisy=true` samples.
   - Ambiguous samples (`expected_ambiguous=true`) pass only if at least one extracted candidate carries `extraction_status == "ambiguous_needs_clarification"`.
5. **Latency & Usage Reporting**:
   - Median (`p50`) and `p95` (nearest-rank linear interpolation via `percentile()`) for STT (`stt_latency_ms`), LLM (`llm_speech_latency_ms`), deterministic rules (`rule_latency_ms`), and loop turnaround (`end_to_end_latency_ms`).
   - Exact observed prompt, completion, and total tokens summed directly from Gemini `usageMetadata`. Billed currency costs are **never** fabricated and defer to official provider invoices.

---

## 3. Execution Constraints & Failures Handling

- Live benchmark execution catches upstream provider exceptions (`429` rate limits, `503` high-demand responses) per sample without fabricating placeholder success records, incrementing `failed_samples` transparently while excluding incomplete samples from accuracy denominators.

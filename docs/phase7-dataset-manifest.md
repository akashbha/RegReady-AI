# RegReady AI — Phase 7 Benchmark Dataset Manifest

All Phase 7 datasets contain **100% synthetic, fictional Indian MSME development data** built exclusively for `SYNTHETIC-MSME-REG-2026` (`ORGANIZER_JOURNEY_CONFIRMED=false`). Zero real Aadhaar, PAN, GSTIN, or private user PII records exist in version-controlled datasets.

**Composite Unified Dataset Version:** `phase7-v1.0-synthetic`  
**Composite SHA-256 Digest:** `b33662f1bfc25743b557210ffa0540e787e71306fab3bf3ceab62aa3a2ff88d7`

---

## 1. Version-Controlled Datasets

| Artifact Path | Dataset ID / Role | Version | Size (Bytes) | Exact SHA-256 Checksum | Cases / Splits |
| :--- | :--- | :---: | :---: | :--- | :--- |
| [voice_benchmark_manifest.json](../backend/benchmarks/voice_benchmark_manifest.json) | Voice TTS + Degraded Cohort Manifest | `1.0` | `41,400` | `71cfcbefcb67391b7163f4806ef456c357daae17faf5124c1413a7488194bcce` | `20` utterances (`4` en-IN, `8` hi-IN, `8` kn-IN; `14` clean TTS, `3` degraded noise, plus Phase 3 run results) + `6` spoken-date prompts via `voice_suite.py` |
| [human_recording_kit/scripted_prompts.json](../backend/benchmarks/human_recording_kit/scripted_prompts.json) | Consented Human Speaker Collection Prompts | `1.0` | `37,525` | `225e87106e9e024316c352b0afdbb82902279eb7bedeadda2dba987808878818` | `66` scripted prompts (60 core EN/HI/KN + code-mixed + `VB-DATE-01..06` dates) |
| [regulatory_55_scenarios.json](../backend/benchmarks/regulatory_55_scenarios.json) | `SYNTHETIC-MSME-REG-2026-REGULATORY-55` | `1.0.0-synthetic` | `55,952` | `4b226262f7e21c03948c8b93c624adcd87eacc593aafbda2ff3e44b87d874f22` | `55` independent synthetic scenarios (`REG-01..55`) covering all 7 rules and edge boundaries |
| [retrieval_eval_dataset.json](../backend/benchmarks/retrieval_eval_dataset.json) | Phase 4 Baseline Retrieval Regression Set | `1.0` | `6,323` | `eaf7446cc30f1745435f95bba2c0c3a9023b80c3f44a6f92f970186e7de55183` | `11` baseline queries (`RET-01..09`, `RET-ABS-01..02`) |
| [retrieval_eval_60_dataset.json](../backend/benchmarks/retrieval_eval_60_dataset.json) | `SYNTHETIC-MSME-REG-2026-RAG-EVAL-60` | `2.0.0-synthetic` | `21,864` | `7fd02f7134ab3fadfa3a21625ea2f53afb2098009a2047a890e46d494811c079` | `60` queries: **`dev`** (`14` answerable, `6` abstention) + **`held_out`** (`33` answerable, `7` abstention) |
| [docintel_30_dataset.json](../backend/benchmarks/docintel_30_dataset.json) | `SYNTHETIC-MSME-REG-2026-DOCINTEL-30` | `1.0.0-synthetic` | `33,526` | `8ed595c839a6503fcb910ea35ebe8545ec34b38872bc8b07053338113178a610` | `30` synthetic document cases (`19` digital PDF, `6` scanned PDF, `5` PNG variants) |

---

## 2. Human Recording Kit Files (Public Templates Only)

| Path | Purpose |
| :--- | :--- |
| [CONSENT_TEXT.md](../backend/benchmarks/human_recording_kit/CONSENT_TEXT.md) | Voluntary adult consent form disclosing third-party speech/LLM processing (Sarvam / Gemini) |
| [SPEAKER_INSTRUCTIONS.md](../backend/benchmarks/human_recording_kit/SPEAKER_INSTRUCTIONS.md) | Quiet & naturally noisy setup, fictional business guidance, and strict PII prohibition |
| [ANNOTATION_GUIDE.md](../backend/benchmarks/human_recording_kit/ANNOTATION_GUIDE.md) | Reference-transcript normalization & expected-fact tagging standard |
| [human_manifest_template.json](../backend/benchmarks/human_recording_kit/human_manifest_template.json) | Anonymized `SPK-XX` cohort manifest schema |
| [collect_human_voice_sample.py](../backend/scripts/collect_human_voice_sample.py) | CLI validator rejecting missing explicit consent flags, speaker split overlap, unsafe paths, duplicate registrations, Aadhaar/PAN PII regexes, or invalid audio containers |
| [phase7-human-recording-collection-plan.md](phase7-human-recording-collection-plan.md) | Practical 10–12 speaker (`dev` vs `held_out`) prompt allocation & PowerShell workflow |
| `backend/benchmarks/runs/phase7_eval_<run_id>.json` & `.csv` | Immutable versioned benchmark artifacts per run ID (`latest_phase7_evaluation_report.*` updated only on complete 7-suite runs) |

---

## 3. Private & Gitignored Paths (Never Committed)

Configured explicitly in [`.gitignore`](../.gitignore):

- `backend/benchmarks/human_audio/` (`0` recordings currently present)
- `backend/benchmarks/human_consent_records/` (`0` consent records currently present)
- `backend/benchmarks/human_benchmark_manifest.json`
- `backend/.env` / `.env.*`
